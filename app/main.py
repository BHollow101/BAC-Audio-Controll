import os, json, sqlite3, urllib.request, urllib.parse, xml.etree.ElementTree as ET
from pathlib import Path
from xml.sax.saxutils import escape
from threading import RLock
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

app = FastAPI(title='Benicke Audio Control', version='0.1.0', docs_url=None, redoc_url=None)
IP = os.getenv('ARYLIC_IP','192.0.2.20')
BASE = f'http://{IP}:{os.getenv("UPNP_PORT","49152")}'
DB = Path(os.getenv('DATA_DIR','/data')) / 'audio.sqlite3'
LOCK = RLock()
SERVICES = {'AV':('urn:schemas-upnp-org:service:AVTransport:1','/upnp/control/rendertransport1'), 'RC':('urn:schemas-upnp-org:service:RenderingControl:1','/upnp/control/rendercontrol1'), 'PQ':('urn:schemas-wiimu-com:service:PlayQueue:1','/upnp/control/PlayQueue1')}

def http(command):
    with urllib.request.urlopen(f'http://{IP}/httpapi.asp?command='+urllib.parse.quote(command,safe=':'),timeout=5) as r:
        return r.read().decode('utf-8','replace')

def soap(service, action, **args):
    urn,path=SERVICES[service]
    params=''.join(f'<{k}>{escape(str(v))}</{k}>' for k,v in args.items())
    body=f'<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body><u:{action} xmlns:u="{urn}">{params}</u:{action}></s:Body></s:Envelope>'
    req=urllib.request.Request(BASE+path,data=body.encode(),headers={'Content-Type':'text/xml; charset=utf-8','SOAPACTION':f'"{urn}#{action}"'})
    with urllib.request.urlopen(req,timeout=8) as r:
        root=ET.fromstring(r.read())
    return {e.tag.split('}')[-1]:e.text for e in root.iter() if len(e)==0}

def decode(v):
    try: return bytes.fromhex(v).decode('utf-8')
    except (ValueError,TypeError,UnicodeError): return v or ''

def db():
    DB.parent.mkdir(parents=True,exist_ok=True)
    conn=sqlite3.connect(DB,timeout=10)
    conn.row_factory=sqlite3.Row
    conn.execute('CREATE TABLE IF NOT EXISTS stations (slot INTEGER PRIMARY KEY, name TEXT NOT NULL, url TEXT, logo TEXT, source TEXT)')
    return conn

def device(fn):
    try:
        with LOCK: return fn()
    except Exception as e:
        raise HTTPException(502, f'Arylic nicht erreichbar oder Befehl fehlgeschlagen: {type(e).__name__}') from e

@app.middleware('http')
async def local_guard(request: Request, call_next):
    # Browser cross-origin writes are rejected; network access must be restricted separately.
    if request.method not in ('GET','HEAD','OPTIONS'):
        origin=request.headers.get('origin')
        if origin and urllib.parse.urlsplit(origin).netloc != request.headers.get('host'):
            from fastapi.responses import JSONResponse
            return JSONResponse({'detail':'Fremder Ursprung nicht erlaubt'},403)
        if request.headers.get('sec-fetch-site') == 'cross-site':
            from fastapi.responses import JSONResponse
            return JSONResponse({'detail':'Fremder Ursprung nicht erlaubt'},403)
        if not request.headers.get('content-type','').startswith('application/json'):
            from fastapi.responses import JSONResponse
            return JSONResponse({'detail':'JSON erforderlich'},415)
    return await call_next(request)

@app.get('/')
def index(): return FileResponse(Path(__file__).with_name('index.html'))
@app.get('/health')
def health(): return {'ok':True,'version':'0.1.0'}
@app.get('/api/status')
def status():
    def run():
        s=json.loads(http('getPlayerStatus'))
        return {'online':True,'status':s.get('status'),'volume':int(s['vol']),'mute':s.get('mute')=='1','title':decode(s.get('Title')),'artist':decode(s.get('Artist')),'album':decode(s.get('Album')),'mode':s.get('mode'),'eq':s.get('eq')}
    return device(run)
@app.get('/api/stations')
def stations():
    with db() as c: return [dict(r) for r in c.execute('SELECT * FROM stations ORDER BY slot')]
@app.post('/api/import')
def import_stations():
    def run():
        result=soap('PQ','GetKeyMapping').get('QueueContext')
        root=ET.fromstring(result)
        if root.tag.split('}')[-1]!='KeyList': raise ValueError('KeyList fehlt')
        rows=[]
        for key in root:
            if key.tag.startswith('Key') and key.tag[3:].isdigit() and key.findtext('Name'):
                rows.append((int(key.tag[3:]),key.findtext('Name').split('_#~')[0],key.findtext('Url'),key.findtext('PicUrl'),key.findtext('Source')))
        with db() as c:
            c.execute('DELETE FROM stations')
            c.executemany('INSERT INTO stations VALUES (?,?,?,?,?)',rows)
        return {'count':len(rows)}
    return device(run)
class Volume(BaseModel): value:int=Field(ge=0,le=100)
class Mute(BaseModel): value:bool
class Stream(BaseModel): url:str=Field(max_length=2048)
@app.post('/api/volume')
def volume(body:Volume): return device(lambda:soap('RC','SetVolume',InstanceID=0,Channel='Master',DesiredVolume=body.value))
@app.post('/api/mute')
def mute(body:Mute): return device(lambda:soap('RC','SetMute',InstanceID=0,Channel='Master',DesiredMute=int(body.value)))
@app.post('/api/transport/{action}')
def transport(action:str):
    if action not in ('Play','Pause','Stop'): raise HTTPException(400,'Unbekannter Befehl')
    return device(lambda:soap('AV',action,InstanceID=0,**({'Speed':1} if action=='Play' else {})))
@app.post('/api/preset/{slot}')
def preset(slot:int):
    if not 1<=slot<=10: raise HTTPException(400,'Nur Speicher 1–10 unterstützt')
    def run():
        result=http(f'MCUKeyShortClick:{slot}')
        if 'unknown' in result.lower() or 'error' in result.lower(): raise ValueError(result)
        return {'reply':result}
    return device(run)
@app.post('/api/stream')
def stream(body:Stream):
    parsed=urllib.parse.urlsplit(body.url)
    if parsed.scheme not in ('http','https') or not parsed.hostname or parsed.username or parsed.password: raise HTTPException(400,'HTTP(S)-Stream erforderlich')
    def run():
        soap('AV','SetAVTransportURI',InstanceID=0,CurrentURI=body.url,CurrentURIMetaData='')
        return soap('AV','Play',InstanceID=0,Speed=1)
    return device(run)
