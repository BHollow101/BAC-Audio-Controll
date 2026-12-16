"""BAC Audio Control: local-only network player management."""
import ipaddress
import json
import os
import socket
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

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

VERSION = "0.4.0-beta.2"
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
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")

def read_url(url, timeout=4, data=None, headers=None):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    with OPENER.open(req, timeout=timeout) as response:
        payload = response.read(524289)
    if len(payload) > 524288: raise ValueError("Antwort zu groß")
    return payload

def http(ip, command, timeout=4):
    return read_url(f"http://{local_ip(ip)}/httpapi.asp?command=" + urllib.parse.quote(command,safe=":"),timeout).decode("utf-8","replace")

def soap(d, service, action, **args):
    urn,path = SERVICES[service]
    params = "".join(f"<{k}>{escape(str(v))}</{k}>" for k,v in args.items())
    body = f'<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body><u:{action} xmlns:u="{urn}">{params}</u:{action}></s:Body></s:Envelope>'
    data = read_url(f"http://{local_ip(d['ip'])}:{d['port']}{path}",8,body.encode(),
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
            "mode":s.get("mode"),"eq":s.get("eq")}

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
    delta:Literal[-5,5]
class Mute(BaseModel):
    value:bool
class Stream(BaseModel):
    url:str=Field(max_length=2048)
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

@app.get("/")
def index(): return FileResponse(ROOT/"index.html")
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
@app.get("/api/devices/{did}/status")
def status(did:str):
    d=get_device(did)
    return device_call(lambda:status_data(d["ip"]))
@app.get("/api/devices/{did}/stations")
def stations(did:str):
    get_device(did)
    with db() as c: return [dict(r) for r in c.execute("SELECT * FROM device_stations WHERE device_id=? ORDER BY slot",(did,))]
@app.post("/api/devices/{did}/import")
def import_stations(did:str):
    d=get_device(did)
    def run():
        root=ET.fromstring(soap(d,"PQ","GetKeyMapping").get("QueueContext"))
        if root.tag.split("}")[-1]!="KeyList": raise ValueError("KeyList fehlt")
        rows=[]
        for key in root:
            if key.tag.startswith("Key") and key.tag[3:].isdigit() and key.findtext("Name"):
                slot=int(key.tag[3:])
                if 1<=slot<=10: rows.append((did,slot,key.findtext("Name").split("_#~")[0],key.findtext("Url"),key.findtext("PicUrl"),key.findtext("Source")))
        with db() as c:
            c.execute("DELETE FROM device_stations WHERE device_id=?",(did,))
            c.executemany("INSERT INTO device_stations VALUES(?,?,?,?,?,?)",rows)
        return {"count":len(rows)}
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
        return {"reply":result}
    return device_call(run)
@app.post("/api/devices/{did}/stream")
def stream(did:str,body:Stream):
    d=get_device(did)
    url=stream_url(body.url)
    def run():
        soap(d,"AV","SetAVTransportURI",InstanceID=0,CurrentURI=url,CurrentURIMetaData="")
        return soap(d,"AV","Play",InstanceID=0,Speed=1)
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
