"""BAC Audio Control: local-only network player management."""
import ipaddress
import json
import mimetypes
import os
import socket
import struct
import re
import sqlite3
import time
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, asynccontextmanager
from pathlib import Path
from threading import RLock, Lock
from typing import Literal
from xml.sax.saxutils import escape

from fastapi import FastAPI, HTTPException, Request, Query
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

VERSION = "0.5.0-beta.13"
ROOT = Path(__file__).parent
DB = Path(os.getenv("DATA_DIR", "/data")) / "audio.sqlite3"
NETWORKS = [ipaddress.ip_network(n.strip()) for n in os.getenv(
    "ALLOWED_NETWORKS", "10.0.0.0/8,172.16.0.0/12,192.168.0.0/16").split(",") if n.strip()]
PRIVATE = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]
LOCK = RLock()
DISCOVERY_LOCK = Lock()
SERVICES = {
    "AV": ("urn:schemas-upnp-org:service:AVTransport:1", "/upnp/control/rendertransport1"),
    "RC": ("urn:schemas-upnp-org:service:RenderingControl:1", "/upnp/control/rendercontrol1"),
    "PQ": ("urn:schemas-wiimu-com:service:PlayQueue:1", "/upnp/control/PlayQueue1"),
}

# Arylic HTTP API: getStatusEx.plm_support bits and switchmode tokens.
# https://developer.arylic.com/httpapi/
INPUTS = {
    "line-in": (1, "AUX / Line-In", "40"),
    "bluetooth": (2, "Bluetooth", "41"),
    "udisk": (3, "USB-Speicher", "11"),
    "optical": (4, "Optisch", "43"),
    "co-axial": (6, "Koaxial", "45"),
    "line-in2": (8, "Line-In 2", "47"),
    "PCUSB": (15, "USB-DAC", "51"),
}
SOURCE_MODES = {mode: (key, label) for key, (_, label, mode) in INPUTS.items()}
SOURCE_MODES.update({
    "0": ("wifi", "Bereit"), "1": ("airplay", "AirPlay"),
    "2": ("wifi", "DLNA"), "10": ("wifi", "Netzwerk"),
    "20": ("wifi", "Netzwerk"), "31": ("spotify", "Spotify Connect"),
    "32": ("tidal", "TIDAL Connect"), "49": ("hdmi", "HDMI"),
    "99": ("multiroom", "Multiroom"),
})

def source_state(data):
    if data.get("station"):
        return {"id": "radio", "label": "Internetradio"}
    raw = str(data["mode"]) if data.get("mode") is not None else ""
    mode = (raw.lstrip("0") or "0") if raw.isdigit() else raw
    key, label = SOURCE_MODES.get(mode, ("unknown", "Audio" if not raw else f"Quelle {raw}"))
    return {"id": key, "label": label}

def mask_value(value):
    # Documented masks are hexadecimal strings; some firmware sends integers.
    if isinstance(value, bool): return None
    if isinstance(value, int): return value if value >= 0 else None
    if not isinstance(value, str) or not re.fullmatch(r"(?:0[xX])?[0-9a-fA-F]+", value.strip()):
        return None
    return int(value, 16)

def source_options(ip):
    try:
        meta = json.loads(http(ip, "getStatusEx", timeout=3))
        if not isinstance(meta, dict): meta = {}
    except (OSError, ValueError):
        meta = {}
    mask = mask_value(meta.get("plm_support"))
    streams = mask_value(meta.get("streams"))
    options = [
        {"id":"radio","label":"Internetradio","action":"radio"},
        {"id":"wifi","label":"Netzwerk / WLAN","action":"switch"},
    ]
    if streams is None or streams & 1:
        options.append({"id":"airplay","label":"Apple Music / AirPlay","action":"guide",
                        "hint":"In Apple Music die AirPlay-Ausgabe öffnen und diesen Player wählen." +
                        (" AirPlay-Unterstützung nicht bestätigt." if streams is None else "")})
    options.append({"id":"spotify","label":"Spotify Connect","action":"guide",
                    "hint":"In der Spotify-App verfügbare Geräte öffnen und diesen Player wählen, sofern er angeboten wird."})
    if mask is not None:
        for key,(bit,label,_) in INPUTS.items():
            if mask & (1 << bit):
                options.append({"id":key,"label":label,"action":"switch"})
    return {"sources":options,"inputs_detected":mask is not None}

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())

def local_ip(value):
    try:
        addr = ipaddress.IPv4Address(value)
    except ValueError:
        raise HTTPException(400, "Eine gültige lokale IPv4-Adresse ist erforderlich.")
    if not any(addr in n for n in PRIVATE) or not any(addr in n for n in NETWORKS):
        raise HTTPException(400, "IP-Adresse liegt außerhalb der erlaubten privaten Netze.")
    return str(addr)

@contextmanager
def db():
    DB.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        with conn:
            yield conn
    finally:
        conn.close()

def init_db():
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS devices (
          id TEXT PRIMARY KEY, ip TEXT UNIQUE NOT NULL, port INTEGER NOT NULL,
          name TEXT NOT NULL, model TEXT NOT NULL DEFAULT '', identity TEXT UNIQUE);
        CREATE TABLE IF NOT EXISTS device_stations (
          device_id TEXT NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
          slot INTEGER NOT NULL, name TEXT NOT NULL, url TEXT, logo TEXT, source TEXT,
          PRIMARY KEY(device_id,slot));
        CREATE TABLE IF NOT EXISTS favorites (
          id TEXT PRIMARY KEY, device_id TEXT NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
          name TEXT NOT NULL,url TEXT NOT NULL,logo TEXT);
        CREATE TABLE IF NOT EXISTS now_playing (
          device_id TEXT PRIMARY KEY REFERENCES devices(id) ON DELETE CASCADE,
          name TEXT NOT NULL, url TEXT, logo TEXT, selected_at REAL NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        """)
        configured = os.getenv("ARYLIC_IP", "").strip()
        if configured and not c.execute("SELECT 1 FROM settings WHERE key='legacy_migrated'").fetchone():
            try:
                ip = local_ip(configured)
                port = int(os.getenv("UPNP_PORT", "49152"))
                if not 1 <= port <= 65535: raise ValueError()
            except (HTTPException, ValueError):
                return
            existing = c.execute("SELECT id FROM devices WHERE ip=?", (ip,)).fetchone()
            did = existing["id"] if existing else uuid.uuid4().hex
            if not existing:
                c.execute("INSERT INTO devices(id,ip,port,name) VALUES(?,?,?,?)", (did,ip,port,"Mein Audio-Player"))
            if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='stations'").fetchone():
                c.execute("""INSERT OR IGNORE INTO device_stations
                    SELECT ?,slot,name,url,logo,source FROM stations""", (did,))
            c.execute("INSERT INTO settings VALUES('legacy_migrated','1')")

@asynccontextmanager
async def lifespan(app):
    init_db()
    yield

app = FastAPI(title="BAC Audio Control", version=VERSION, docs_url=None, redoc_url=None, lifespan=lifespan)
# Explicit image MIME types for minimal Docker images without system MIME tables.
mimetypes.add_type("image/webp", ".webp")
mimetypes.add_type("image/png", ".png")
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")

def read_url(url, timeout=4, data=None, headers=None):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    with OPENER.open(req, timeout=timeout) as response:
        payload = response.read(524289)
    if len(payload) > 524288: raise ValueError("Antwort zu groß")
    return payload

def http(ip, command, timeout=4):
    return read_url(f"http://{local_ip(ip)}/httpapi.asp?command=" + urllib.parse.quote(command,safe=":"),timeout).decode("utf-8","replace")

def soap(d, service, action, *, timeout=8, **args):
    urn,path = SERVICES[service]
    params = "".join(f"<{k}>{escape(str(v))}</{k}>" for k,v in args.items())
    body = f'<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body><u:{action} xmlns:u="{urn}">{params}</u:{action}></s:Body></s:Envelope>'
    data = read_url(f"http://{local_ip(d['ip'])}:{d['port']}{path}",timeout,body.encode(),
        {"Content-Type":"text/xml; charset=utf-8","SOAPACTION":f'"{urn}#{action}"'})
    root = ET.fromstring(data)
    return {e.tag.split("}")[-1]:e.text for e in root.iter() if len(e)==0}

def decode(v):
    try: return bytes.fromhex(v).decode("utf-8")
    except (ValueError,TypeError,UnicodeError): return str(v or "")

def status_data(ip):
    s = json.loads(http(ip,"getPlayerStatus"))
    if not isinstance(s,dict) or not 0 <= int(s["vol"]) <= 100:
        raise ValueError("Kein kompatibler Player")
    return {"online":True,"status":s.get("status"),"volume":int(s["vol"]),
            "mute":str(s.get("mute"))=="1","title":decode(s.get("Title")),
            "artist":decode(s.get("Artist")),"album":decode(s.get("Album")),
            "mode":s.get("mode"),"eq":s.get("eq"),"uri":next((v for v in (decode(s.get("uri")),decode(s.get("url")),decode(s.get("CurrentURI"))) if v.lower().startswith(("http://","https://"))),"")}

def probe(ip, port=49152):
    ip = local_ip(ip)
    status_data(ip)
    try: meta = json.loads(http(ip,"getStatusEx",timeout=2))
    except Exception: meta = {}
    if not isinstance(meta, dict): meta = {}
    raw_id = meta.get("uuid") or meta.get("UUID") or meta.get("MAC") or meta.get("mac")
    identity = str(raw_id).strip().lower()[:128] if raw_id else None
    return {"ip":ip,"port":port,"name":str(meta.get("DeviceName") or meta.get("name") or f"Player {ip}")[:80],
            "model":str(meta.get("project") or meta.get("model") or "Arylic / Linkplay")[:100],
            "identity":identity}

def discover_ips():
    found = {}
    query = ('M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\n'
             'MAN: "ssdp:discover"\r\nMX: 2\r\nST: urn:schemas-upnp-org:device:MediaRenderer:1\r\n\r\n').encode()
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM,socket.IPPROTO_UDP) as sock:
        sock.setsockopt(socket.IPPROTO_IP,socket.IP_MULTICAST_TTL,2)
        iface = os.getenv("DISCOVERY_INTERFACE")
        if iface: sock.setsockopt(socket.IPPROTO_IP,socket.IP_MULTICAST_IF,socket.inet_aton(local_ip(iface)))
        sock.bind(("",0))
        sock.sendto(query,("239.255.255.250",1900))
        deadline = time.monotonic()+3
        while len(found)<24:
            remaining=deadline-time.monotonic()
            if remaining<=0: break
            sock.settimeout(remaining)
            try: packet,addr=sock.recvfrom(8192)
            except socket.timeout: break
            try: ip=local_ip(addr[0])
            except HTTPException: continue
            if not packet.startswith(b"HTTP/1.1 200"): continue
            # Only contact the reply's private source IP; ignore arbitrary LOCATION destinations.
            port=49152
            for line in packet.decode("utf-8","replace").splitlines():
                if line.lower().startswith("location:"):
                    try:
                        loc=urllib.parse.urlsplit(line.split(":",1)[1].strip())
                        if loc.scheme=="http" and loc.hostname==ip and loc.port: port=loc.port
                    except ValueError: pass
            found[ip]=port
    return found

def get_device(did):
    with db() as c:
        row=c.execute("SELECT * FROM devices WHERE id=?",(did,)).fetchone()
    if not row: raise HTTPException(404,"Gerät nicht gefunden")
    return dict(row)

def device_call(fn):
    try:
        with LOCK: return fn()
    except HTTPException: raise
    except Exception as e:
        raise HTTPException(502,f"Player nicht erreichbar oder Befehl fehlgeschlagen: {type(e).__name__}") from e

@app.middleware("http")
async def local_guard(request: Request, call_next):
    if request.method not in ("GET","HEAD","OPTIONS"):
        origin=request.headers.get("origin")
        if (origin and urllib.parse.urlsplit(origin).netloc!=request.headers.get("host")) or request.headers.get("sec-fetch-site")=="cross-site":
            return JSONResponse({"detail":"Fremder Ursprung nicht erlaubt"},403)
        if not request.headers.get("content-type","").startswith("application/json"):
            return JSONResponse({"detail":"JSON erforderlich"},415)
    response=await call_next(request)
    response.headers["X-Content-Type-Options"]="nosniff"
    response.headers["Referrer-Policy"]="no-referrer"
    response.headers["X-Frame-Options"]="DENY"
    return response

class Address(BaseModel):
    ip:str=Field(max_length=45)
    port:int=Field(default=49152,ge=1,le=65535)
class Registration(Address):
    name:str|None=Field(default=None,max_length=80)
class Name(BaseModel):
    name:str=Field(min_length=1,max_length=80)
class Volume(BaseModel):
    value:int=Field(ge=0,le=100)
class VolumeStep(BaseModel):
    delta:Literal[-5,-2,2,5]
class Tone(BaseModel):
    band:Literal["bass","treble"]
    value:int=Field(ge=-5,le=5)
class SourceSelection(BaseModel):
    source:Literal["wifi","line-in","bluetooth","udisk","optical","co-axial","line-in2","PCUSB"]
class Mute(BaseModel):
    value:bool
class Stream(BaseModel):
    url:str=Field(max_length=2048)
    name:str|None=Field(default=None,max_length=100)
    logo:str|None=Field(default=None,max_length=2048)
class Favorite(Stream):
    name:str=Field(min_length=1,max_length=100)
    logo:str|None=Field(default=None,max_length=2048)

def clean_name(name):
    if not name.strip(): raise HTTPException(400,"Name erforderlich")
    return name.strip()

def stream_url(url):
    try: parsed=urllib.parse.urlsplit(url)
    except ValueError: raise HTTPException(400,"Ungültige Adresse")
    if parsed.scheme not in ("http","https") or not parsed.hostname or parsed.username or parsed.password:
        raise HTTPException(400,"HTTP(S)-Stream erforderlich")
    return url

# Arylic documented extended EQ protocol; firmware must respond with both bands.
EQ_MAGIC=b"\x18\x96\x18\x20"
def eq_packet(command):
    payload=command.encode("ascii")
    return struct.pack("<4sII8s",EQ_MAGIC,len(payload),sum(payload),b"\0"*8)+payload

def recv_exact(sock,length,deadline):
    result=bytearray()
    while len(result)<length:
        left=deadline-time.monotonic()
        if left<=0: raise TimeoutError("EQ response timeout")
        sock.settimeout(left)
        chunk=sock.recv(length-len(result))
        if not chunk: raise ConnectionError("EQ connection closed")
        result.extend(chunk)
    return bytes(result)

def read_eq(sock):
    deadline=time.monotonic()+3
    bands={}
    for _ in range(32):
        header=recv_exact(sock,20,deadline)
        magic,size,checksum,_=struct.unpack("<4sII8s",header)
        if magic!=EQ_MAGIC or not 1<=size<=65536: raise ValueError("Ungültiges EQ-Paket")
        payload=recv_exact(sock,size,deadline)
        if sum(payload)!=checksum: raise ValueError("Ungültige EQ-Prüfsumme")
        for band,value in re.findall(r"MCU\+PAS\+EQ:(bass|treble):(\d{1,2})&",payload.decode("ascii","replace")):
            if 0<=int(value)<=10: bands[band]=int(value)-5
        if len(bands)==2: return bands
    raise ValueError("Bass/Höhen nicht unterstützt")

def eq_query(sock):
    sock.sendall(eq_packet("MCU+PAS+EQGet&"))
    return read_eq(sock)

def eq_control(d,tone=None):
    with socket.create_connection((local_ip(d["ip"]),8899),timeout=3) as sock:
        try: state=eq_query(sock)
        except (OSError,ValueError) as e:
            raise HTTPException(502,"Bass/Höhen vom Gerät nicht bestätigt. Modell oder TCP-Port 8899 prüfen.") from e
        if tone and state[tone.band]!=tone.value:
            time.sleep(.25)
            sock.sendall(eq_packet(f"MCU+PAS+EQSet:{tone.band}:{tone.value+5:02d}&"))
            time.sleep(.25)
            confirmed=eq_query(sock)
            if confirmed[tone.band]!=tone.value:
                raise HTTPException(502,"Klangeinstellung wurde vom Player nicht bestätigt.")
            return confirmed
        return state

# Only the fixed public directory service is requested by the NAS.
RADIO_BASE="https://de1.api.radio-browser.info"
def radio_json(path,params=None):
    url=RADIO_BASE+path+("?" + urllib.parse.urlencode(params) if params else "")
    return json.loads(read_url(url,timeout=8,headers={"User-Agent":"BAC-Audio-Control/"+VERSION,"Accept":"application/json"}))

def catalog_url(url):
    url=stream_url(url)
    host=urllib.parse.urlsplit(url).hostname
    if host.lower().rstrip(".")=="localhost" or host.lower().endswith((".local",".internal",".localhost")):
        raise HTTPException(400,"Lokale Katalogadresse nicht erlaubt")
    try:
        addr=ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        if not addr.is_global: raise HTTPException(400,"Lokale Katalogadresse nicht erlaubt")
    return url

@app.get("/api/radio/search")
def radio_search(name:str=Query("",max_length=100),countrycode:str=Query("",max_length=2),
                 tag:str=Query("",max_length=50),offset:int=Query(0,ge=0,le=2000)):
    params={"name":name.strip(),"countrycode":countrycode.upper(),"tag":tag.strip(),
            "hidebroken":"true","order":"clickcount","reverse":"true","limit":40,"offset":offset}
    try:
        rows=radio_json("/json/stations/search",params)
        if not isinstance(rows,list): raise ValueError()
    except Exception as e:
        raise HTTPException(502,"Internetradio-Verzeichnis derzeit nicht erreichbar.") from e
    results=[]
    for row in rows[:40]:
        try:
            sid=str(uuid.UUID(row["stationuuid"]))
            url=catalog_url(row.get("url_resolved") or row["url"])
            logo=row.get("favicon") or None
            if logo:
                try: logo=catalog_url(logo)
                except (HTTPException,ValueError,TypeError): logo=None
            results.append({"id":sid,"name":str(row["name"])[:100],"url":url,"logo":logo,
                            "country":str(row.get("country") or "")[:60],"tags":str(row.get("tags") or "")[:140],
                            "codec":str(row.get("codec") or "")[:20],"bitrate":row.get("bitrate")})
        except (HTTPException,ValueError,KeyError,AttributeError,TypeError): continue
    return {"stations":results,"more":len(rows)>=40}

@app.post("/api/radio/click/{sid}")
def radio_click(sid:str):
    try: sid=str(uuid.UUID(sid))
    except ValueError: raise HTTPException(400,"Ungültige Sender-ID")
    try: radio_json("/json/url/"+sid)
    except Exception: return {"ok":False}
    return {"ok":True}

@app.get("/api/devices/{did}/equalizer")
def get_equalizer(did:str):
    d=get_device(did)
    return device_call(lambda:eq_control(d))

@app.post("/api/devices/{did}/equalizer")
def set_equalizer(did:str,body:Tone):
    d=get_device(did)
    return device_call(lambda:eq_control(d,body))

@app.get("/")
def index():
    page = (ROOT / "index.html").read_text(encoding="utf-8")
    if os.getenv("BAC_ENV", "prod").strip().lower() == "dev":
        page = page.replace('data-environment="prod"', 'data-environment="dev"', 1)
        page = page.replace('<title>BAC Audio Control</title>', '<title>BAC Audio Control – SANDBOX</title>', 1)
        page = page.replace('<!--SANDBOX_LABEL-->', '<span class="sandbox-label">SANDBOX</span>', 1)
        page = page.replace('/static/bac-logo.webp', '/static/bac-logo-dev.webp')
        page = page.replace('/static/bac-icon.png', '/static/bac-icon-dev.png')
    return HTMLResponse(page, headers={"Cache-Control": "no-store"})
@app.get("/health")
def health(): return {"ok":True,"version":VERSION}
@app.get("/api/devices")
def devices():
    with db() as c: return [dict(r) for r in c.execute("SELECT * FROM devices ORDER BY name,id")]
@app.post("/api/discover")
def discover():
    if not DISCOVERY_LOCK.acquire(blocking=False): raise HTTPException(409,"Gerätesuche läuft bereits")
    try:
        ips=discover_ips()
        def candidate(item):
            try: return probe(*item)
            except Exception: return None
        with ThreadPoolExecutor(max_workers=8) as pool:
            return [d for d in pool.map(candidate,ips.items()) if d]
    except OSError as e:
        raise HTTPException(502,"SSDP-Suche nicht verfügbar. Bitte IP manuell eingeben.") from e
    finally: DISCOVERY_LOCK.release()
@app.post("/api/devices/test")
def test_device(body:Address):
    return device_call(lambda:probe(body.ip,body.port))
@app.post("/api/devices")
def register(body:Registration):
    d=device_call(lambda:probe(body.ip,body.port))
    with db() as c:
        by_ip=c.execute("SELECT * FROM devices WHERE ip=?",(d["ip"],)).fetchone()
        by_id=c.execute("SELECT * FROM devices WHERE identity=?",(d["identity"],)).fetchone() if d["identity"] else None
        if by_ip and by_id and by_ip["id"]!=by_id["id"]: raise HTTPException(409,"IP wird bereits von einem anderen Player verwendet")
        if by_ip and by_ip["identity"] and d["identity"] and by_ip["identity"]!=d["identity"]:
            raise HTTPException(409,"An dieser IP ist ein anderes Gerät. Bitte alten Eintrag prüfen.")
        old=by_id or by_ip
        did=old["id"] if old else uuid.uuid4().hex
        name=clean_name(body.name) if body.name is not None else (old["name"] if old else d["name"])
        if old:
            c.execute("UPDATE devices SET ip=?,port=?,name=?,model=?,identity=COALESCE(?,identity) WHERE id=?",(d["ip"],d["port"],name,d["model"],d["identity"],did))
        else:
            c.execute("INSERT INTO devices VALUES(?,?,?,?,?,?)",(did,d["ip"],d["port"],name,d["model"],d["identity"]))
    return get_device(did)
@app.patch("/api/devices/{did}")
def rename(did:str,body:Name):
    get_device(did)
    with db() as c: c.execute("UPDATE devices SET name=? WHERE id=?",(clean_name(body.name),did))
    return get_device(did)
@app.delete("/api/devices/{did}")
def remove(did:str):
    get_device(did)
    with db() as c: c.execute("DELETE FROM devices WHERE id=?",(did,))
    return {"ok":True}
def optional_media_url(value):
    if not isinstance(value,str) or len(value)>2048: return None
    try: return stream_url(value)
    except (HTTPException,ValueError): return None

def station_record(name,url=None,logo=None):
    url=optional_media_url(url)
    logo=optional_media_url(logo)
    title=(name or "").strip()[:100]
    if not title or optional_media_url(title):
        title=urllib.parse.urlsplit(url).hostname if url else None
    return {"name":title or "Internetradio","url":url,"logo":logo}

def remember_station(did,station):
    with db() as c:
        if station:
            c.execute("""INSERT INTO now_playing(device_id,name,url,logo,selected_at) VALUES(?,?,?,?,?)
                         ON CONFLICT(device_id) DO UPDATE SET name=excluded.name,url=excluded.url,logo=excluded.logo,selected_at=excluded.selected_at""",
                      (did,station["name"],station["url"],station["logo"],time.time()))
        else:
            c.execute("DELETE FROM now_playing WHERE device_id=?",(did,))

def known_stations(did,connection):
    return [dict(row) for row in connection.execute(
        """SELECT name,url,logo FROM favorites WHERE device_id=?
           UNION ALL SELECT name,url,logo FROM device_stations WHERE device_id=?""",(did,did))]

def best_match(stations,url):
    # Preserve the URL path/query; do not identify unrelated stations by domain alone.
    matches=[row for row in stations if row.get("url") and row["url"].strip()==url.strip()]
    return next((row for row in matches if optional_media_url(row.get("logo"))),matches[0] if matches else None)

def playback_station(did,data):
    explicit=optional_media_url(data.get("uri")) or optional_media_url(data.get("title"))
    mode=str(data.get("mode") or "")
    with db() as c:
        row=c.execute("SELECT name,url,logo,selected_at FROM now_playing WHERE device_id=?",(did,)).fetchone()
        selected=dict(row) if row else None
        stations=known_stations(did,c)
    pending=bool(selected and time.time()-selected["selected_at"]<5)
    if pending and ((explicit and selected.get("url")!=explicit) or mode not in {"2","10","20"}):
        # Players can report the previous source briefly after accepting a new command.
        return station_record(selected["name"],selected.get("url"),selected.get("logo"))
    if mode and mode not in {"0","2","10","20"}:
        # Other sources, e.g. AirPlay/Bluetooth, must not inherit radio artwork.
        if selected: remember_station(did,None)
        return None
    if explicit:
        if selected and selected.get("url")==explicit:
            match=best_match(stations,explicit)
            return station_record(selected["name"],explicit,selected.get("logo") or (match or {}).get("logo"))
        match=best_match(stations,explicit)
        if selected and selected.get("url") and selected["url"]!=explicit:
            remember_station(did,None)
        if match: return station_record(match["name"],match["url"],match.get("logo"))
        return station_record(None,explicit)
    title=str(data.get("title") or "").strip()
    if title and title.casefold()!="unknown":
        named=next((x for x in stations if x["name"].strip().casefold()==title.casefold()),None)
        if named: return station_record(named["name"],named.get("url"),named.get("logo"))
    if mode in {"2","10","20"} and selected:
        # Some firmware reports song metadata but no transport URL.
        return station_record(selected["name"],selected.get("url"),selected.get("logo"))
    return None

# Power controls are separate from transport controls. A Linkplay playback
# status or an open network socket is not proof that its amplifier is on.
class PowerSelection(BaseModel):
    action:Literal["on","off"]

class PioneerAddress(BaseModel):
    ip:str
    port:int=Field(default=8102,ge=1,le=65535)
    name:str|None=Field(default=None,max_length=80)

def pioneer_config():
    with db() as c:
        row=c.execute("SELECT value FROM settings WHERE key='pioneer_receiver'").fetchone()
    return json.loads(row["value"]) if row else None

@app.get("/api/pioneer/config")
def get_pioneer_config():
    return pioneer_config()

@app.put("/api/pioneer/config")
def set_pioneer_config(body:PioneerAddress):
    config={"ip":local_ip(body.ip),"port":body.port}
    with db() as c:
        if body.name and body.name.strip():
            config["name"]=body.name.strip()
        elif body.name is None:
            row=c.execute("SELECT value FROM settings WHERE key='pioneer_receiver'").fetchone()
            if row and json.loads(row["value"]).get("name"):
                config["name"]=json.loads(row["value"])["name"]
        c.execute("INSERT INTO settings(key,value) VALUES('pioneer_receiver',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(json.dumps(config),))
    return config

@app.delete("/api/pioneer/config")
def delete_pioneer_config():
    with db() as c:
        c.execute("DELETE FROM settings WHERE key='pioneer_receiver'")
    return {"ok":True}

class PioneerSession:
    """One paced TCP session per operation, reconnecting after a socket failure."""
    def __init__(self,d):
        self.d=d
        self.sock=None
        self.last_command=0.0
        self.connected=False
        self.sent_commands=[]
        self.buffer=b""

    def close(self):
        if self.sock is not None:
            self.sock.close()
            self.sock=None
        self.buffer=b""

    def query(self,command,pattern,timeout):
        try:
            if self.sock is None:
                self.sock=socket.create_connection((local_ip(self.d["ip"]),self.d["port"]),timeout=5)
                self.connected=True
                # Match the successful VSX-921 hardware test.
                time.sleep(1)
            gap=0.5-(time.monotonic()-self.last_command)
            if gap>0: time.sleep(gap)
            self.sock.settimeout(timeout)
            self.sock.sendall((command+"\r").encode("ascii"))
            self.sent_commands.append(command)
            self.last_command=time.monotonic()
            deadline=self.last_command+timeout
            while time.monotonic()<deadline and len(self.buffer)<16384:
                # Read complete CR/LF-delimited records, ignore async updates
                # unrelated to this request. An isolated error may be stale.
                while True:
                    end=re.search(rb"[\r\n]",self.buffer)
                    if not end: break
                    line=self.buffer[:end.start()].strip()
                    self.buffer=self.buffer[end.end():]
                    match=re.fullmatch(pattern,line)
                    if match:
                        return match.group(1).decode("ascii")
                self.sock.settimeout(max(0.01,deadline-time.monotonic()))
                try: chunk=self.sock.recv(4096)
                except TimeoutError: return None
                if not chunk:
                    self.close()
                    return None
                self.buffer+=chunk
            return None
        except OSError:
            self.close()
            raise
        finally:
            # Pace the next command from the end of the previous response.
            self.last_command=time.monotonic()

def pioneer_value(d,command,pattern,timeout=3):
    session=d.get("_pioneer_session")
    if session is not None: return session.query(command,pattern,timeout)
    session=PioneerSession(d)
    try: return session.query(command,pattern,timeout)
    finally: session.close()

def pioneer_exchange(d,command):
    raw=pioneer_value(d,command,rb"PWR([012])")
    return None if raw is None else ("on" if raw=="0" else "off")

# Main zone only; direct selection codes, not cyclic source/mode buttons.
PIONEER_INPUTS={"01":"CD","02":"Tuner","04":"DVD","05":"TV/SAT","10":"VIDEO 1",
                "14":"VIDEO 2","15":"DVR/BDR","17":"iPod / USB","19":"HDMI 1",
                "20":"HDMI 2","21":"HDMI 3","22":"HDMI 4","23":"HDMI 5","24":"HDMI 6",
                "25":"BD","33":"Adapter / Bluetooth","38":"Internetradio",
                "44":"Media Server","45":"Netzwerk-Favoriten"}
PIONEER_MODES={"0001":"Stereo","0006":"Auto Surround","0007":"Direct","0008":"Pure Direct",
               "0009":"Stereo (direkt)","0013":"Pro Logic II Movie","0014":"Pro Logic II Music",
               "0015":"Pro Logic II Game","0016":"Neo:6 Cinema","0017":"Neo:6 Music"}
PIONEER_FIELDS={
    "volume":("?V",rb"VOL([0-9]{3})"), "muted":("?M",rb"MUT([01])"),
    "input":("?F",rb"FN([0-9]{2})"), "mode":("?S",rb"SR([0-9]{4})"),
    "tone":("?TO",rb"TO([01])"), "bass":("?BA",rb"BA([0-9]{2})"),
    "treble":("?TR",rb"TR([0-9]{2})"),
}
PIONEER_LOCK=RLock()

def pioneer_call(d,fn):
    try:
        with PIONEER_LOCK:
            session=PioneerSession(d)
            d["_pioneer_session"]=session
            try: return fn()
            finally:
                session.close()
                d.pop("_pioneer_session",None)
    except OSError as e:
        raise HTTPException(502,"Pioneer nicht erreichbar.") from e

def pioneer_read(d,field,command=None):
    query,pattern=PIONEER_FIELDS[field]
    try: raw=pioneer_value(d,command or query,pattern,timeout=3)
    except OSError: return None
    if raw is None and command is None and field in ("volume","muted","input","mode"):
        # Recover core properties if the receiver closed or stopped answering
        # on the initial session. Do not retry setting commands here.
        session=d.get("_pioneer_session")
        if session is not None:
            session.close()
            try: raw=pioneer_value(d,query,pattern,timeout=3)
            except OSError: pass
    if raw is None: return None
    if field=="volume": return int(raw) if int(raw)<=185 else None
    if field=="muted": return raw=="0"
    if field=="tone": return raw=="1"
    if field in ("bass","treble"): return 6-int(raw) if int(raw)<=12 else None
    return raw

def pioneer_details(d):
    failed=0
    state=None
    for _ in range(2):
        try: state=pioneer_exchange(d,"?P")
        except OSError: failed+=1
        if state is not None: break
        session=d.get("_pioneer_session")
        if session is not None: session.close()
    connection="reachable" if state else ("unreachable" if failed==2 and not d["_pioneer_session"].connected else "no_response")
    result={"configured":True,"power":state or "unknown","connection":connection}
    if state=="on":
        for field in PIONEER_FIELDS:
            result[field]=pioneer_read(d,field)
        result["inputs"]=PIONEER_INPUTS
        result["modes"]=PIONEER_MODES
    return result

class PioneerControl(BaseModel):
    action:Literal["volume","muted","input","mode","tone","bass","treble"]
    value:int|bool|str

@app.post("/api/pioneer/control")
def pioneer_control(body:PioneerControl):
    d=pioneer_config()
    if not d: raise HTTPException(400,"Pioneer zuerst konfigurieren.")
    field,value=body.action,body.value
    if field=="volume" and type(value) is int and 0<=value<=185: command=f"{value:03d}VL"
    elif field=="muted" and type(value) is bool: command="MO" if value else "MF"
    elif field=="input" and isinstance(value,str) and value in PIONEER_INPUTS: command=value+"FN"
    elif field=="mode" and isinstance(value,str) and value in PIONEER_MODES: command=value+"SR"
    elif field=="tone" and type(value) is bool: command=("1" if value else "0")+"TO"
    elif field in ("bass","treble") and type(value) is int and -6<=value<=6:
        command=f"{6-value:02d}"+("BA" if field=="bass" else "TR")
    else: raise HTTPException(400,"Ungültiger oder nicht unterstützter Pioneer-Wert.")
    def run():
        if pioneer_exchange(d,"?P")!="on":
            raise HTTPException(409,"Pioneer ist nicht bestätigt eingeschaltet.")
        if field=="volume" and value>161:
            current=pioneer_read(d,"volume")
            if current is None or value>=current:
                raise HTTPException(400,"BAC erhöht die Lautstärke nicht über 0 dB.")
        if field in ("bass","treble") and pioneer_read(d,"tone") is not True:
            raise HTTPException(409,"Klangregelung ist nicht aktiv oder nicht verfügbar.")
        # An acknowledgement alone does not prove a setting was accepted.
        pioneer_read(d,field,command)
        actual=pioneer_read(d,field)
        if actual is None or actual!=value:
            raise HTTPException(502,"Pioneer bestätigt die Einstellung nicht. Sie ist möglicherweise mit dieser Quelle oder diesem Klangmodus nicht verfügbar.")
        return {"verified":True,field:actual}
    return pioneer_call(d,run)

@app.get("/api/pioneer/status")
def pioneer_status():
    d=pioneer_config()
    if not d: return {"configured":False,"power":"unknown"}
    return pioneer_call(d,lambda:pioneer_details(d))

@app.post("/api/pioneer/power")
def pioneer_power(body:PowerSelection):
    d=pioneer_config()
    if not d: raise HTTPException(400,"Pioneer zuerst konfigurieren.")
    def run():
        # Retry explicit ON if the network module is waking up. Never use
        # a blind toggle; an unknown state is not confirmation of standby.
        target=body.action
        for attempt in range(3 if target=="on" else 1):
            if attempt:
                d["_pioneer_session"].close()
            try:
                state=pioneer_exchange(d,"PO" if target=="on" else "PF")
                if state==target: return {"verified":True,"power":state}
            except OSError: pass
            for _ in range(2 if target=="on" else 3):
                time.sleep(1)
                try: state=pioneer_exchange(d,"?P")
                except OSError: continue
                if state==target: return {"verified":True,"power":state}
        session=d["_pioneer_session"]
        if not session.connected:
            raise HTTPException(502,"Pioneer per TCP nicht erreichbar. Zum Einschalten über BAC muss der Receiver auch im Standby im Netzwerk erreichbar sein. Network Standby prüfen.")
        if target=="off" and "PF" in session.sent_commands:
            raise HTTPException(502,"Ausschaltbefehl gesendet, aber der Power-Zustand wurde nicht bestätigt. Der Receiver ist möglicherweise bereits im Standby.")
        raise HTTPException(502,"Pioneer ist per TCP erreichbar, bestätigt aber den Power-Zustand nicht.")
    return pioneer_call(d,run)

@app.get("/api/devices/{did}/status")
def status(did:str):
    d=get_device(did)
    def run():
        data=status_data(d["ip"])
        data["station"]=playback_station(did,data)
        data["source"]=source_state(data)
        return data
    return device_call(run)
@app.get("/api/devices/{did}/sources")
def sources(did:str):
    d=get_device(did)
    return device_call(lambda:source_options(d["ip"]))

@app.post("/api/devices/{did}/source")
def select_source(did:str,body:SourceSelection):
    d=get_device(did)
    def run():
        if body.source != "wifi":
            available=source_options(d["ip"])["sources"]
            if not any(item["id"]==body.source and item["action"]=="switch" for item in available):
                raise HTTPException(400,"Quelle wird vom Player nicht als verfügbar gemeldet.")
        result=http(d["ip"],"setPlayerCmd:switchmode:"+body.source)
        if result.strip().upper()!="OK":
            raise HTTPException(502,"Player hat den Quellenwechsel nicht bestätigt.")
        remember_station(did,None)
        return {"ok":True,"requested_source":body.source}
    return device_call(run)

def read_presets(d):
    root=ET.fromstring(soap(d,"PQ","GetKeyMapping").get("QueueContext"))
    if root.tag.split("}")[-1]!="KeyList": raise ValueError("KeyList fehlt")
    rows={}
    for key in root:
        tag=key.tag.split("}")[-1]
        if not re.fullmatch(r"Key(?:[1-9]|10)",tag): continue
        slot=int(tag[3:])
        if slot in rows: raise ValueError("Doppelter Speicherplatz")
        fields={child.tag.split("}")[-1].lower():child.text for child in key}
        name=fields.get("name") or ""
        url=fields.get("url")
        if url and optional_media_url(decode(url)): url=decode(url).strip()
        if not name.strip() and not optional_media_url(url): continue
        rows[slot]={"slot":slot,"name":name.split("_#~")[0] or station_record(None,url)["name"],
                    "url":url,"logo":fields.get("picurl"),"source":fields.get("source")}
    return rows

def cache_presets(did,rows):
    with db() as c:
        c.execute("DELETE FROM device_stations WHERE device_id=?",(did,))
        c.executemany("INSERT INTO device_stations(device_id,slot,name,url,logo,source) VALUES(?,?,?,?,?,?)",
                      [(did,r["slot"],r["name"],r["url"],r["logo"],r["source"]) for r in rows.values()])

def cached_presets(did):
    with db() as c:
        return {r["slot"]:dict(r) for r in c.execute("SELECT slot,name,url,logo,source FROM device_stations WHERE device_id=? ORDER BY slot",(did,))}

@app.get("/api/devices/{did}/stations")
def stations(did:str):
    get_device(did)
    return list(cached_presets(did).values())

@app.post("/api/devices/{did}/import")
def import_stations(did:str):
    d=get_device(did)
    def run():
        rows=read_presets(d)
        cache_presets(did,rows)
        return {"count":len(rows)}
    return device_call(run)

def save_current_preset(d,slot):
    # Official Arylic TCP API: MCU+PRE+nnn stores the current playlist.
    # Retain native reply for diagnosis; only a fresh readback proves success.
    with socket.create_connection((local_ip(d["ip"]),8899),timeout=3) as sock:
        sock.sendall(eq_packet(f"MCU+PRE+{slot:03d}"))
        deadline=time.monotonic()+3
        data=bytearray()
        while len(data)<16384:
            remaining=deadline-time.monotonic()
            if remaining<=0: break
            sock.settimeout(remaining)
            try: chunk=sock.recv(4096)
            except TimeoutError: break
            if not chunk: break
            data.extend(chunk)
        # Limit the error UI to known reply types, never display arbitrary
        # device traffic, tokens or other playlist details.
        match=re.search(rb"AXX\+PRE\+([A-Za-z0-9]{3})",data)
        if match: return "AXX+PRE+"+match.group(1).decode("ascii")
        if b"AXX+UNKNOWN" in data: return "AXX+UNKNOWN"
        return "keine PRE-Antwort"

def start_upnp_stream(d,url):
    # Same path as normal BAC radio playback, known to work on more firmware.
    soap(d,"AV","SetAVTransportURI",InstanceID=0,CurrentURI=url,CurrentURIMetaData="")
    return soap(d,"AV","Play",InstanceID=0,Speed=1)

def playing_requested_stream(d,url):
    # Firmware may omit the URL from getPlayerStatus, or put artwork in uri.
    # UPnP can independently report transport state and the actual track URL.
    try:
        state=status_data(d["ip"])
    except (OSError,ValueError,KeyError,TypeError):
        state={}
    raw_mode=str(state.get("mode") or "").strip()
    if raw_mode:
        try: mode=int(raw_mode)
        except ValueError: return False
        # Older Linkplay firmware also reports 12–19 / 21–29.
        if mode not in {0,2,10,*range(12,30)}: return False
    else:
        mode=None
    http_playing=str(state.get("status") or "").lower() in {"play","playing"}
    if http_playing and mode not in (None,0) and url in (state.get("uri"),state.get("title")):
        return True
    def av(action):
        try: return soap(d,"AV",action,InstanceID=0,timeout=2)
        except (OSError,ValueError,TypeError,ET.ParseError): return {}
    transport=av("GetTransportInfo").get("CurrentTransportState","")
    # Explicit stopped/paused/transitioning UPnP state must not be overridden.
    if transport and str(transport).upper()!="PLAYING": return False
    if not (str(transport).upper()=="PLAYING" or (http_playing and mode not in (None,0))):
        return False
    media=av("GetMediaInfo")
    if decode(media.get("CurrentURI"))==url: return True
    return decode(av("GetPositionInfo").get("TrackURI"))==url

def wait_for_requested_stream(d,url,attempts=8):
    deadline=time.monotonic()+10
    for _ in range(attempts):
        if playing_requested_stream(d,url): return True
        if time.monotonic()>=deadline: break
        time.sleep(1)
    return False

def start_preset_stream(d,url):
    # HTTP mode is the preferred source for native presets. Fall back to the
    # UPnP playback path if the device does not acknowledge/report it.
    try:
        accepted=http(d["ip"],"setPlayerCmd:play:"+url).strip().upper()=="OK"
    except (OSError,ValueError):
        accepted=False
    if accepted and wait_for_requested_stream(d,url): return
    try:
        start_upnp_stream(d,url)
    except (OSError,ValueError,ET.ParseError) as e:
        raise HTTPException(502,"Stream-Start über HTTP und UPnP nicht bestätigt. Speicher wurde nicht geändert.") from e
    if wait_for_requested_stream(d,url): return
    raise HTTPException(502,"Stream nicht eindeutig bestätigt (HTTP und UPnP). Bitte prüfen, ob der gewählte Sender am Player tatsächlich läuft. Speicher wurde nicht geändert.")

@app.put("/api/devices/{did}/preset/{slot}")
def assign_preset(did:str,slot:int,body:Favorite):
    if not 1<=slot<=10: raise HTTPException(400,"Nur Speicher 1–10 unterstützt")
    d=get_device(did)
    url=stream_url(body.url)
    name=clean_name(body.name)
    def run():
        # Require a fresh hardware read, and reject a stale view rather than
        # overwriting a slot that another controller may have changed.
        before=read_presets(d)
        cached=cached_presets(did)
        cache_presets(did,before)
        if before.get(slot)!=cached.get(slot):
            raise HTTPException(409,"Speicherplatz wurde am Gerät geändert. Liste aktualisiert – bitte erneut auswählen.")
        if before.get(slot,{}).get("url")==url:
            return {"verified":True,"slot":slot,"station":before[slot]}
        # Start requested radio stream at the existing volume; never change volume.
        start_preset_stream(d,url)
        remember_station(did,station_record(name,url,body.logo))
        latest=read_presets(d)
        if latest.get(slot)!=before.get(slot):
            cache_presets(did,latest)
            raise HTTPException(409,"Speicherplatz wurde zwischenzeitlich geändert. Bitte erneut auswählen.")
        try:
            native_reply=save_current_preset(d,slot)
        except Exception as e:
            raise HTTPException(502,"Speicherbefehl nicht bestätigt. Bitte Gerätespeicher neu einlesen.") from e
        # Firmware can take several seconds to commit a preset. Never report
        # success from an ACK or a cached/local favorite alone.
        last_read=None
        for _ in range(10):
            time.sleep(1)
            try:
                after=read_presets(d)
            except (OSError,ValueError,TypeError,ET.ParseError):
                continue
            cache_presets(did,after)
            last_read=after
            saved=after.get(slot)
            if saved and saved.get("url")==url:
                return {"verified":True,"slot":slot,"station":saved}
        if last_read is None:
            detail="Gerätespeicher konnte nicht zurückgelesen werden."
        elif last_read.get(slot)==before.get(slot):
            detail="Speicherplatz unverändert."
        elif not last_read.get(slot):
            detail="Speicherplatz ist jetzt leer."
        else:
            saved=last_read[slot]
            detail=f"Neue Belegung: {saved['name']} (Quelle: {saved.get('source') or 'unbekannt'}); Stream-Adresse weicht ab oder fehlt."
        reply=native_reply if isinstance(native_reply,str) else "keine PRE-Antwort"
        raise HTTPException(502,f"Speicherbefehl gesendet, aber nicht verifiziert. TCP: {reply}. {detail} Eigene Streams ggf. in der Geräte-Weboberfläche unter Radio speichern.")
    return device_call(run)

@app.post("/api/devices/{did}/volume")
def volume(did:str,body:Volume):
    d=get_device(did)
    return device_call(lambda:soap(d,"RC","SetVolume",InstanceID=0,Channel="Master",DesiredVolume=body.value))
@app.post("/api/devices/{did}/volume-step")
def volume_step(did:str,body:VolumeStep):
    d=get_device(did)
    def run():
        current=status_data(d["ip"])["volume"]
        target=max(0,min(100,current+body.delta))
        if target!=current:
            soap(d,"RC","SetVolume",InstanceID=0,Channel="Master",DesiredVolume=target)
        return {"volume":target}
    return device_call(run)
@app.post("/api/devices/{did}/mute")
def mute(did:str,body:Mute):
    d=get_device(did)
    return device_call(lambda:soap(d,"RC","SetMute",InstanceID=0,Channel="Master",DesiredMute=int(body.value)))
@app.post("/api/devices/{did}/transport/{action}")
def transport(did:str,action:str):
    if action not in ("Play","Pause","Stop"): raise HTTPException(400,"Unbekannter Befehl")
    d=get_device(did)
    return device_call(lambda:soap(d,"AV",action,InstanceID=0,**({"Speed":1} if action=="Play" else {})))
@app.post("/api/devices/{did}/preset/{slot}")
def preset(did:str,slot:int):
    if not 1<=slot<=10: raise HTTPException(400,"Nur Speicher 1–10 unterstützt")
    d=get_device(did)
    def run():
        result=http(d["ip"],f"MCUKeyShortClick:{slot}")
        if "unknown" in result.lower() or "error" in result.lower(): raise ValueError(result)
        with db() as c:
            row=c.execute("SELECT name,url,logo FROM device_stations WHERE device_id=? AND slot=?",(did,slot)).fetchone()
        station=station_record(row["name"],row["url"],row["logo"]) if row else None
        remember_station(did,station)
        return {"reply":result,"station":station}
    return device_call(run)
@app.post("/api/devices/{did}/stream")
def stream(did:str,body:Stream):
    d=get_device(did)
    url=stream_url(body.url)
    def run():
        result=start_upnp_stream(d,url)
        with db() as c: match=best_match(known_stations(did,c),url)
        station=station_record(body.name or (match or {}).get("name"),url,body.logo or (match or {}).get("logo"))
        remember_station(did,station)
        return {"reply":result,"station":station}
    return device_call(run)
@app.get("/api/devices/{did}/favorites")
def favorites(did:str):
    get_device(did)
    with db() as c: return [dict(r) for r in c.execute("SELECT * FROM favorites WHERE device_id=? ORDER BY name",(did,))]
@app.post("/api/devices/{did}/favorites")
def create_favorite(did:str,body:Favorite):
    get_device(did)
    fid=uuid.uuid4().hex
    with db() as c: c.execute("INSERT INTO favorites VALUES(?,?,?,?,?)",(fid,did,clean_name(body.name),stream_url(body.url),stream_url(body.logo) if body.logo else None))
    return {"id":fid}
@app.put("/api/devices/{did}/favorites/{fid}")
def edit_favorite(did:str,fid:str,body:Favorite):
    get_device(did)
    with db() as c:
        if not c.execute("UPDATE favorites SET name=?,url=?,logo=? WHERE id=? AND device_id=?",(clean_name(body.name),stream_url(body.url),stream_url(body.logo) if body.logo else None,fid,did)).rowcount: raise HTTPException(404,"Favorit nicht gefunden")
    return {"ok":True}
@app.delete("/api/devices/{did}/favorites/{fid}")
def delete_favorite(did:str,fid:str):
    get_device(did)
    with db() as c:
        if not c.execute("DELETE FROM favorites WHERE id=? AND device_id=?",(fid,did)).rowcount: raise HTTPException(404,"Favorit nicht gefunden")
    return {"ok":True}


# Nextion panels use the same device service functions and persistent settings
# as the web UI. No panel-supplied network addresses are used for player calls.
class PanelLogo(BaseModel):
    station: str = Field(min_length=1, max_length=150)
    large: int | None = Field(default=None, ge=0, le=65534)
    small: int | None = Field(default=None, ge=0, le=65534)

class PanelConfig(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    device_id: str = Field(min_length=1, max_length=100)
    logo_profile: str = Field(default="nextion-basic-v1", min_length=1, max_length=80)
    logos: list[PanelLogo] = Field(default_factory=list, max_length=100)

class PanelAction(BaseModel):
    action: Literal["play", "pause", "stop", "toggle", "volume_up", "volume_down", "preset"]
    slot: int | None = Field(default=None, ge=1, le=6)

def panel_key(panel_id):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}",panel_id):
        raise HTTPException(400,"Ungültige Panel-ID")
    return "touchpanel:" + panel_id

def panel_config(panel_id):
    with db() as c:
        row=c.execute("SELECT value FROM settings WHERE key=?",(panel_key(panel_id),)).fetchone()
    if not row:
        raise HTTPException(404,"Touchpanel nicht eingerichtet")
    return PanelConfig.model_validate_json(row["value"])

@app.get("/touchpanels")
def touchpanel_ui():
    page=(ROOT / "touchpanels.html").read_text(encoding="utf-8")
    if os.getenv("BAC_ENV","prod").strip().lower()=="dev":
        page=page.replace('data-environment="prod"','data-environment="dev"',1)
        page=page.replace('<!--SANDBOX_LABEL-->','<span class="sandbox-label">SANDBOX</span>',1)
        page=page.replace('/static/bac-logo.webp','/static/bac-logo-dev.webp')
    return HTMLResponse(page,headers={"Cache-Control":"no-store"})

@app.get("/api/touchpanels")
def list_panels():
    with db() as c:
        return [{"id":r["key"].removeprefix("touchpanel:"),**json.loads(r["value"])}
                for r in c.execute("SELECT key,value FROM settings WHERE key LIKE 'touchpanel:%' ORDER BY key")]

@app.put("/api/touchpanels/{panel_id}")
def save_panel(panel_id:str,body:PanelConfig):
    key=panel_key(panel_id)
    get_device(body.device_id)
    names=[x.station.strip().casefold() for x in body.logos]
    if any(not x for x in names) or len(names)!=len(set(names)):
        raise HTTPException(400,"Logo-Zuordnungen müssen eindeutige Sendernamen haben")
    with db() as c:
        c.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                  (key,body.model_dump_json()))
    return {"id":panel_id,**body.model_dump()}

@app.delete("/api/touchpanels/{panel_id}")
def delete_panel(panel_id:str):
    with db() as c:
        if not c.execute("DELETE FROM settings WHERE key=?",(panel_key(panel_id),)).rowcount:
            raise HTTPException(404,"Touchpanel nicht eingerichtet")
    return {"ok":True}

def panel_logo(config,station):
    name=str((station or {}).get("name") or "").strip().casefold()
    return next((x for x in config.logos if x.station.strip().casefold()==name),None)

@app.get("/api/touchpanels/{panel_id}/state")
def panel_state(panel_id:str):
    config=panel_config(panel_id)
    did=config.device_id
    get_device(did)
    rows=cached_presets(did)
    try:
        data=status(did)
    except HTTPException as e:
        if e.status_code!=502: raise
        data={"online":False}
    station=data.get("station") or {}
    logo=panel_logo(config,station)
    # Match the actual stream, not just its display name, for active highlighting.
    uri=station.get("url")
    slots=[]
    for slot in range(1,7):
        row=rows.get(slot)
        mapped=panel_logo(config,row)
        slots.append({"slot":slot,"name":row["name"] if row else "",
                      "available":row is not None,"logo_picture":mapped.small if mapped else None,
                      "active":bool(data.get("online") and uri and row and row.get("url")==uri)})
    return {"id":panel_id,"name":config.name,"logo_profile":config.logo_profile,
            "online":bool(data.get("online")),"playing":str(data.get("status")).lower() in {"play","playing"},
            "volume":data.get("volume"),"muted":data.get("mute"),
            "station":station.get("name") or data.get("title") or "",
            "detail":data.get("artist") or (data.get("source") or {}).get("label") or "",
            "logo_picture":logo.large if logo else None,"presets":slots}

@app.post("/api/touchpanels/{panel_id}/action")
def panel_action(panel_id:str,body:PanelAction):
    did=panel_config(panel_id).device_id
    if body.action=="preset":
        if body.slot is None or body.slot not in cached_presets(did):
            raise HTTPException(400,"Speicherplatz nicht eingelesen oder leer")
        preset(did,body.slot)
    elif body.action=="volume_up" or body.action=="volume_down":
        return {"ok":True,**volume_step(did,VolumeStep(delta=2 if body.action=="volume_up" else -2))}
    elif body.action=="toggle":
        # Serialize reading state and applying the corresponding transport operation.
        with LOCK:
            playing=str(status(did).get("status")).lower() in {"play","playing"}
            transport(did,"Pause" if playing else "Play")
    else:
        transport(did,{"play":"Play","pause":"Pause","stop":"Stop"}[body.action])
    return {"ok":True}

