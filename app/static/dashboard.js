'use strict';
const $=id=>document.getElementById(id);
let devices=[],active='',epoch=0,online=false,muted=false,drag=false,busy=false,polling=false,favoriteTarget=null,commandRevision=0,eqReady=false,eqBusy=false,radioQuery=null,radioOffset=0,radioBusy=false;
const vol=$('volume');
const PIONEER_KEY='pioneer';
let selectedDevice='',pioneerConfig=null;
const defaultArtwork=$('nowArt').getAttribute('src');
let artworkURL='',currentSource='',sourceRequest=0,favoriteMenuTarget=null,presetTarget=null,loadedFavorites=[];
function cleanMeta(value){
  const t=String(value??'').trim();
  return /^(unknown|unbekannt|null|none|n\/a|-)$/i.test(t)?'':t;
}
function isStreamURL(value){return /^https?:\/\//i.test(String(value||''));}
function streamLabel(value){try{return new URL(value).hostname;}catch{return 'Internetradio';}}
function artwork(station){
  const logo=isStreamURL(station?.logo)?station.logo:'';
  const im=$('nowArt');
  im.alt=logo?(station?.name||'Senderlogo'):'BAC Audio Control';
  if(logo===artworkURL)return;
  artworkURL=logo;
  im.onerror=()=>{im.onerror=null;im.src=defaultArtwork;im.alt='BAC Audio Control';};
  im.src=logo||defaultArtwork;
}
function renderPlayback(data){
  const station=data.station, title=cleanMeta(data.title), artist=cleanMeta(data.artist), album=cleanMeta(data.album);
  const known=cleanMeta(station?.name);
  $('title').textContent=known||(isStreamURL(title)?streamLabel(title):title)||'Keine Wiedergabe';
  const details=[];
  if(known&&title&&!isStreamURL(title)&&title.toLowerCase()!==known.toLowerCase())details.push(title);
  if(artist&&!isStreamURL(artist)&&!details.includes(artist)&&artist.toLowerCase()!==known.toLowerCase())details.push(artist);
  $('artist').textContent=details.join(' · ');
  $('album').textContent=isStreamURL(album)?'':album;
  currentSource=data.source?.id||'';
  $('mode').textContent=data.source?.label||(station?'Internetradio':'Audio');
  updateSourceButtons();
  artwork(station);
  $('playbackWave').classList.toggle('playing',data.status==='play'||data.status==='playing');
}

function message(t,id='message'){ $(id).textContent=t; }
async function api(path,method='GET',body){
  const options={method,cache:'no-store'};
  if(method!=='GET'){options.headers={'Content-Type':'application/json'};options.body=JSON.stringify(body??{});}
  const r=await fetch('/api/'+path,options);
  let j;try{j=await r.json();}catch{throw Error('Keine gültige Serverantwort');}
  if(!r.ok)throw Error(typeof j.detail==='string'?j.detail:'Anfrage fehlgeschlagen');
  return j;
}
function route(id,path){return 'devices/'+encodeURIComponent(id)+'/'+path;}
function current(){return devices.find(d=>d.id===active);}
function controls(){
  const enabled=!!active&&online&&!busy;
  if(selectedDevice!==PIONEER_KEY)renderDeviceInfo();
  document.querySelectorAll('[data-action],#mute,#stream button,#import').forEach(b=>b.disabled=!enabled);
  $('presetSave').disabled=!enabled;
  $('openSources').disabled=!active||!online||busy;updateSourceButtons();
  vol.disabled=!enabled;$('eqRefresh').disabled=!active||eqBusy;$('openEq').disabled=!active;for(const band of ['bass','treble'])$(band).disabled=!enabled||!eqReady||eqBusy;$('volumeDown').disabled=!enabled||Number(vol.value)<=0;$('volumeUp').disabled=!enabled||Number(vol.value)>=100;$('addFavorite').disabled=!active||busy;
}
function resetStatus(){
  online=false;currentSource='';muted=false;drag=false;$('connection').classList.remove('online');
  $('connection').lastChild.textContent=active?' Verbinde …':' Nicht verbunden';
  $('title').textContent='Keine Wiedergabe';$('artist').textContent='';$('album').textContent='';
  $('mode').textContent='Audio';artwork(null);$('playbackWave').classList.remove('playing');$('state').textContent='–';$('volumeText').textContent='–';vol.value=0;$('mute').textContent='Stumm';controls();
}
async function refresh(){
  if(!active||busy||polling)return;const id=active,stamp=epoch,revision=commandRevision;polling=true;
  try{
    const s=await api(route(id,'status'));
    if(id!==active||stamp!==epoch||revision!==commandRevision)return;
    online=true;muted=s.mute;$('connection').classList.add('online');$('connection').lastChild.textContent=' Online';
    renderPlayback(s);
    $('state').textContent=({play:'Wiedergabe',stop:'Gestoppt',pause:'Pausiert'})[s.status]||s.status||'–';
    $('mute').textContent=muted?'Ton an':'Stumm';if(!drag){vol.value=s.volume;$('volumeText').textContent=s.volume+' %';}
  }catch(e){if(id===active&&stamp===epoch&&revision===commandRevision){resetStatus();$('connection').lastChild.textContent=' Offline';}}
  finally{polling=false;controls();if(id!==active||stamp!==epoch||revision!==commandRevision)refresh();}
}
function node(tag,text,cls){const n=document.createElement(tag);if(text)n.textContent=text;if(cls)n.className=cls;return n;}
function btn(text,fn,cls='secondary'){const b=node('button',text,cls);b.type='button';b.onclick=fn;return b;}
function pioneerName(){return pioneerConfig?.name||'Pioneer AV-Receiver';}
function hasDevice(id){return id===PIONEER_KEY?!!pioneerConfig:devices.some(d=>d.id===id);}
function renderDeviceInfo(){
  const isPioneer=selectedDevice===PIONEER_KEY;
  const d=isPioneer?pioneerConfig:current();
  $('infoName').textContent=isPioneer?pioneerName():d?.name||'–';
  $('infoModel').textContent=isPioneer?'Pioneer AV-Receiver':d?.model||'–';
  $('infoIp').textContent=d?.ip||'–';$('infoPort').textContent=d?.port||'–';
  $('infoPortLabel').textContent=isPioneer?'TCP-Port':'UPnP-Port';
  const status=isPioneer?pioneerData.power==='on'?'Eingeschaltet':pioneerData.power==='off'?'Standby':'Nicht bestätigt':active?(online?'Online':'Nicht verbunden'):'Kein Gerät';
  $('infoStatus').textContent=status;
  $('infoStatus').classList.toggle('info-online',isPioneer?pioneerData.power==='on':!!active&&online);
}
function fillSelect(){
  const select=$('device');select.replaceChildren();
  if(!devices.length&&!pioneerConfig)select.append(new Option('Kein Gerät eingerichtet',''));
  for(const d of devices)select.append(new Option(d.name,d.id));
  if(pioneerConfig)select.append(new Option(pioneerName(),PIONEER_KEY));
  select.value=selectedDevice;$('setup').hidden=devices.length>0;
}
async function loadDevices(preferred){
  const [players,config]=await Promise.all([api('devices'),api('pioneer/config')]);
  devices=players;
  if(JSON.stringify(pioneerConfig)!==JSON.stringify(config)){
    pioneerRevision++;pioneerConfig=config;pioneerConfigured=!!config;
    renderPioneer({power:'unknown'});
  }
  let saved;try{saved=localStorage.getItem('bac.device');}catch{}
  const pick=[preferred,selectedDevice,saved,devices[0]?.id,PIONEER_KEY].find(hasDevice)||'';
  fillSelect();await selectDevice(pick);renderDevices();
}
async function selectDevice(id){
  if(id&&!hasDevice(id))return;
  for(const dialog of ['sourcesDialog','eqDialog','radioDialog','favoriteDialog','presetDialog'])if($(dialog).open)$(dialog).close();
  sourceRequest++;closeFavoriteMenu();presetTarget=null;favoriteTarget=null;loadedFavorites=[];
  const isPioneer=id===PIONEER_KEY;
  selectedDevice=id;active=isPioneer?'':id;epoch++;
  $('device').value=id;try{localStorage.setItem('bac.device',id);}catch{}
  $('playerView').hidden=isPioneer;$('pioneerView').hidden=!isPioneer;
  resetStatus();resetEq();renderDeviceInfo();
  $('stations').replaceChildren(node('p','Keine Sender importiert.','muted'));
  $('favorites').replaceChildren(node('p','Keine Favoriten.','muted'));
  if(isPioneer){
    $('pioneerHeading').textContent=pioneerName();refreshPioneer();
  }else if(active){refresh();await loadLists(active,epoch);}
}
async function action(path,body,id=active){
  if(!id||busy||id!==active)return;
  const stamp=epoch;commandRevision++;busy=true;controls();try{const result=await api(route(id,path),'POST',body);if(id===active&&stamp===epoch){if(path==='volume-step'){vol.value=result.volume;$('volumeText').textContent=result.volume+' %';}if(result.station){$('title').textContent=result.station.name;$('artist').textContent='';$('album').textContent='';$('mode').textContent='Internetradio';artwork(result.station);}message('Befehl gesendet');}return true;}
  catch(e){if(id===active)message(e.message);return false;}
  finally{busy=false;controls();refresh();}
}
function logoTile(s){const symbol=node('span','♫','symbol');if(!s.logo||!/^https?:\/\//i.test(s.logo))return symbol;
  const im=node('img');im.alt='';im.referrerPolicy='no-referrer';im.loading='lazy';im.src=s.logo;im.onerror=()=>im.replaceWith(symbol);return im;}
function closeFavoriteMenu(){
  favoriteMenuTarget=null;
  if($('favoriteMenu').open)$('favoriteMenu').close();
}
function openFavoriteMenu(s,id){
  if(id!==active||$('favoriteMenu').open)return;
  favoriteMenuTarget={station:s,id,stamp:epoch};
  $('favoriteMenuName').textContent=s.name;
  $('favoriteMenu').showModal();
}
$('favoriteMenu').addEventListener('close',()=>{if(!$('favoriteMenu').open)favoriteMenuTarget=null;});
$('favoriteMenuEdit').onclick=()=>{
  const target=favoriteMenuTarget;closeFavoriteMenu();
  if(target&&target.id===active&&target.stamp===epoch)openFavorite(target.station,target.id);
};
$('favoriteMenuDelete').onclick=async()=>{
  const target=favoriteMenuTarget;closeFavoriteMenu();
  if(!target||target.id!==active||target.stamp!==epoch||!confirm('Favorit „'+target.station.name+'“ löschen?'))return;
  try{
    await api(route(target.id,'favorites/'+encodeURIComponent(target.station.id)),'DELETE');
    if(target.id===active&&target.stamp===epoch)await loadLists(target.id,target.stamp);
  }catch(e){if(target.id===active&&target.stamp===epoch)message(e.message);}
};
function stationCard(s,id,isFav){
  const empty=!isFav&&!s.name;
  const div=node('article','','station favorite-tile'+(!isFav?' preset-tile':'')+(empty?' preset-empty':''));
  let timer=null,press=null,suppressClick=false;
  const cancelPress=()=>{clearTimeout(timer);timer=null;press=null;};
  const openMenu=()=>isFav?openFavoriteMenu(s,id):openPresetMenu(s,id);
  const title=empty?'Belegen':s.name;
  const play=btn('',()=>{if(suppressClick){suppressClick=false;return;}if(id!==active)return;if(empty){openMenu();return;}action(isFav?'stream':'preset/'+s.slot,isFav?{url:s.url,name:s.name,logo:s.logo||null}:{},id);},'');
  if(!isFav)play.append(node('span','Speicher '+s.slot,'preset-number'));
  play.append(empty?node('span','＋','symbol'):logoTile(s),node('strong',title));
  play.setAttribute('aria-label',empty?'Speicher '+s.slot+' belegen':title+' abspielen');
  play.title=title;div.append(play);
  const menu=btn('⋮',openMenu,'favorite-more');
  menu.setAttribute('aria-label',isFav?'Optionen für '+s.name:'Optionen für Speicher '+s.slot);
  menu.setAttribute('aria-haspopup','dialog');menu.setAttribute('aria-controls',isFav?'favoriteMenu':'presetDialog');
  menu.title='Optionen';div.append(menu);
  play.addEventListener('pointerdown',e=>{
    cancelPress();suppressClick=false;
    if(!e.isPrimary||e.button!==0)return;
    press={id:e.pointerId,x:e.clientX,y:e.clientY};
    timer=setTimeout(()=>{if(!press)return;suppressClick=true;cancelPress();openMenu();},550);
  });
  play.addEventListener('pointermove',e=>{
    if(press&&press.id===e.pointerId&&Math.hypot(e.clientX-press.x,e.clientY-press.y)>10)cancelPress();
  });
  for(const type of ['pointerup','pointercancel','pointerleave','lostpointercapture'])play.addEventListener(type,cancelPress);
  play.addEventListener('contextmenu',e=>{e.preventDefault();cancelPress();suppressClick=true;openMenu();});
  play.addEventListener('click',e=>{if(e.detail===0)suppressClick=false;},true);
  return div;
}
async function loadLists(id,stamp){
  try{const [stations,favs]=await Promise.all([api(route(id,'stations')),api(route(id,'favorites'))]);
    if(id!==active||stamp!==epoch)return;
    loadedFavorites=favs;
    const slots=new Map(stations.map(s=>{const f=favs.find(f=>f.url===s.url);return [s.slot,f?{...s,name:f.name,logo:f.logo||s.logo}:s];}));
    $('stations').replaceChildren(...Array.from({length:10},(_,i)=>stationCard(slots.get(i+1)||{slot:i+1},id,false)));
    closeFavoriteMenu();
    $('favorites').replaceChildren(...(favs.length?favs.map(s=>stationCard(s,id,true)):[node('p','Noch keine Favoriten.','muted')]));
  }catch(e){if(id===active&&stamp===epoch)message(e.message);}
}
function openPresetMenu(s,id){
  if(id!==active||$('presetDialog').open)return;
  presetTarget={station:s,id,stamp:epoch};
  $('presetHeading').textContent='Speicher '+s.slot;
  $('presetExisting').textContent=s.name?'Aktuell: '+s.name:'Keine Belegung eingelesen';
  const select=$('presetFavorite');select.replaceChildren(new Option('Eigene Adresse eingeben',''));
  for(const f of loadedFavorites)select.append(new Option(f.name,f.id));
  select.value='';$('presetName').value=s.url?s.name||'':'';
  $('presetUrl').value=isStreamURL(s.url)?s.url:'';
  $('presetLogo').value=isStreamURL(s.logo)?s.logo:'';
  $('presetToFavorite').hidden=!isStreamURL(s.url);
  $('presetMessage').textContent='';
  $('presetDeviceWeb').hidden=true;
  $('presetDialog').showModal();controls();
}
$('presetFavorite').onchange=()=>{
  const f=loadedFavorites.find(f=>f.id===$('presetFavorite').value);
  if(f){$('presetName').value=f.name;$('presetUrl').value=f.url;$('presetLogo').value=f.logo||'';}
};
$('presetToFavorite').onclick=()=>{
  const target=presetTarget;
  if(!target||target.id!==active||target.stamp!==epoch)return;
  $('presetDialog').close();openFavorite({name:target.station.name,url:target.station.url,logo:target.station.logo},target.id);
};
$('presetForm').onsubmit=async e=>{
  e.preventDefault();const target=presetTarget;
  if(!target||target.id!==active||target.stamp!==epoch||busy||!online)return;
  if(!confirm('Speicher '+target.station.slot+' am Gerät belegen? Der gewählte Stream wird dafür kurz gestartet. Eine vorhandene Belegung wird ersetzt.'))return;
  const payload={name:$('presetName').value,url:$('presetUrl').value,logo:$('presetLogo').value||null};
  commandRevision++;busy=true;controls();$('presetMessage').textContent='Stream wird gestartet und Gerätespeicher geprüft …';
  try{
    const result=await api(route(target.id,'preset/'+target.station.slot),'PUT',payload);
    if(target.id!==active||target.stamp!==epoch)return;
    if(!result.verified)throw Error('Speicherung nicht bestätigt.');
    $('presetDialog').close();await loadLists(target.id,target.stamp);message('Speicher '+target.station.slot+' am Gerät bestätigt.');
  }catch(e){
    if(target.id===active&&target.stamp===epoch){$('presetMessage').textContent=e.message;message(e.message);if(e.message.includes('Speicherbefehl gesendet')&&current()?.ip){$('presetDeviceWeb').href='http://'+current().ip+'/';$('presetDeviceWeb').hidden=false;}await loadLists(target.id,target.stamp);if(e.message.includes('erneut auswählen')){$('presetDialog').close();presetTarget=null;}}
  }finally{busy=false;controls();refresh();}
};
function renderDevices(){
  $('savedDevices').replaceChildren();
  if(!devices.length&&!pioneerConfig)$('savedDevices').append(node('p','Noch keine Geräte gespeichert.','muted'));
  for(const d of devices){
    const row=node('div','','device-row'),info=node('div','','device-name');
    info.append(node('strong',d.name),node('small',d.ip+' · '+(d.model||'Player')));
    row.append(info,btn('Auswählen',()=>{$('devicesDialog').close();selectDevice(d.id);}),btn('Umbenennen',async()=>{
      const name=prompt('Gerätename',d.name);if(!name?.trim())return;
      try{await api('devices/'+d.id,'PATCH',{name});await loadDevices();}catch(e){message(e.message,'deviceMessage');}
    }),btn('Entfernen',async()=>{if(!confirm(d.name+' inklusive lokaler Favoriten entfernen?'))return;
      try{await api('devices/'+d.id,'DELETE');await loadDevices();}catch(e){message(e.message,'deviceMessage');}
    },'danger'));$('savedDevices').append(row);
  }
  if(pioneerConfig){
    const row=node('div','','device-row'),info=node('div','','device-name');
    info.append(node('strong',pioneerName()),node('small',pioneerConfig.ip+' · TCP '+pioneerConfig.port+' · Pioneer'));
    row.append(info,btn('Auswählen',()=>{$('devicesDialog').close();selectDevice(PIONEER_KEY);}),btn('Bearbeiten',editPioneer),btn('Entfernen',async()=>{
      if(pioneerBusy||!confirm(pioneerName()+' aus BAC entfernen?'))return;
      pioneerBusy=true;pioneerRevision++;pioneerControls();
      try{await api('pioneer/config','DELETE');await loadDevices();fillPioneerForm();message('Pioneer entfernt.','deviceMessage');}
      catch(e){message(e.message,'deviceMessage');}
      finally{pioneerBusy=false;pioneerControls();}
    },'danger'));$('savedDevices').append(row);
  }

}
function fillPioneerForm(){
  $('pioneerName').value=pioneerConfig?.name||'';
  $('pioneerIp').value=pioneerConfig?.ip||'';
  $('pioneerPort').value=pioneerConfig?.port||8102;
}
function openDevices(){renderDevices();fillPioneerForm();renderDeviceInfo();message('','deviceMessage');if(!$('devicesDialog').open)$('devicesDialog').showModal();}
function editPioneer(){openDevices();$('pioneerName').focus();}
function address(){return {ip:$('ip').value.trim(),port:Number($('port').value)};}
let registering=false;
async function register(d,name){
  if(registering)return;registering=true;message('Player wird geprüft …','deviceMessage');
  try{const saved=await api('devices','POST',{ip:d.ip,port:d.port,...(name?.trim()?{name:name.trim()}:{})});await loadDevices(saved.id);message('Player gespeichert.','deviceMessage');}
  catch(e){message(e.message,'deviceMessage');}finally{registering=false;}
}
$('manual').onsubmit=e=>{e.preventDefault();register(address(),$('customName').value);};
$('test').onclick=async()=>{if(!$('manual').reportValidity())return;try{message('Teste Verbindung …','deviceMessage');const d=await api('devices/test','POST',address());message('Kompatibler Player: '+d.name,'deviceMessage');}catch(e){message(e.message,'deviceMessage');}};
$('discover').onclick=async()=>{
  const b=$('discover');b.disabled=true;$('discovered').replaceChildren(node('p','Suche läuft …','muted'));
  try{const results=await api('discover','POST');$('discovered').replaceChildren();
    if(!results.length)$('discovered').append(node('p','Keine kompatiblen Player gefunden. Bitte IP manuell eingeben.','muted'));
    for(const d of results){const row=node('div','','device-row'),info=node('div','','device-name');info.append(node('strong',d.name),node('small',d.ip+' · '+d.model));row.append(info,btn('Übernehmen',()=>register(d)));$('discovered').append(row);}
  }catch(e){$('discovered').replaceChildren(node('p',e.message,'muted'));}finally{b.disabled=false;}
};
function openFavorite(s={},did=active){if(!did||did!==active)return;favoriteTarget={did,fid:s.id||null};$('favoriteHeading').textContent=s.id?'Favorit bearbeiten':'Favorit hinzufügen';$('favName').value=s.name||'';$('favUrl').value=s.url||'';$('favLogo').value=s.logo||'';message('','favoriteMessage');$('favoriteDialog').showModal();}
$('favoriteForm').onsubmit=async e=>{e.preventDefault();const target=favoriteTarget;if(!target)return;
  try{const data={name:$('favName').value,url:$('favUrl').value,logo:$('favLogo').value||null};
    await api(route(target.did,'favorites'+(target.fid?'/'+target.fid:'')),target.fid?'PUT':'POST',data);
    $('favoriteDialog').close();if(target.did===active)await loadLists(active,epoch);
  }catch(e){message(e.message,'favoriteMessage');}
};

function resetEq(){eqReady=false;for(const band of ['bass','treble']){$(band).value=0;$(band+'Value').textContent='–';}$('eqStatus').textContent='Bass und Höhen am ausgewählten Player prüfen.';controls();}
function setToneDisplay(band,value){$(band).value=value;$(band+'Value').textContent=(value>0?'+':'')+(value*2)+' dB';}
function showEq(data){eqReady=true;for(const band of ['bass','treble'])setToneDisplay(band,data[band]);$('eqStatus').textContent='Bass und Höhen vom Player bestätigt.';}
async function loadEq(){
  if(!active||eqBusy)return;
  const id=active,stamp=epoch;eqBusy=true;controls();$('eqStatus').textContent='Prüfe Klangfunktionen …';
  try{const data=await api(route(id,'equalizer'));if(id===active&&stamp===epoch)showEq(data);}
  catch(e){if(id===active&&stamp===epoch){resetEq();$('eqStatus').textContent=e.message;}}
  finally{eqBusy=false;controls();}
}
async function setTone(band,value){
  if(!eqReady||!active||eqBusy||!online)return;
  const id=active,stamp=epoch;eqBusy=true;controls();
  try{const data=await api(route(id,'equalizer'),'POST',{band,value});if(id===active&&stamp===epoch)showEq(data);}
  catch(e){if(id===active&&stamp===epoch){resetEq();$('eqStatus').textContent=e.message;}}
  finally{eqBusy=false;controls();}
}
function updateSourceButtons(){
  for(const b of $('sourceOptions').querySelectorAll('button')){
    const selected=b.dataset.source===currentSource;
    b.classList.toggle('source-active',selected);
    b.setAttribute('aria-pressed',String(selected));
    b.disabled=!active||!online||busy;
    b.querySelector('small').textContent=selected?'Aktiv':b.dataset.kind;
  }
}
async function openSources(){
  if(!active||!online||busy)return;
  const id=active,stamp=epoch,request=++sourceRequest;
  $('sourcePlayer').textContent=current()?.name||'';
  $('sourceStatus').textContent='Verfügbare Quellen werden geprüft …';
  $('sourceHint').textContent='';$('sourceOptions').replaceChildren();
  if(!$('sourcesDialog').open)$('sourcesDialog').showModal();
  try{
    const data=await api(route(id,'sources'));
    if(id!==active||stamp!==epoch||request!==sourceRequest||!$('sourcesDialog').open)return;
    $('sourceStatus').textContent=data.inputs_detected?'':'Externe Eingänge konnten nicht erkannt werden.';
    for(const source of data.sources){
      const b=btn('',async()=>{
        if(id!==active||stamp!==epoch||busy)return;
        $('sourceHint').textContent='';
        if(source.action==='radio'){$('sourcesDialog').close();$('openRadio').click();return;}
        if(source.action==='guide'){$('sourceHint').textContent=source.hint;return;}
        $('sourceStatus').textContent='Quellenwechsel wird gesendet …';
        const ok=await action('source',{source:source.id},id);
        if(id!==active||stamp!==epoch||request!==sourceRequest)return;
        $('sourceStatus').textContent=ok?'Befehl bestätigt. Warte auf Rückmeldung des Players.':$('message').textContent;
      },'secondary source-tile');
      b.dataset.source=source.id;b.dataset.kind=source.action==='guide'?'Externe App':source.action==='radio'?'Sender wählen':'Umschalten';
      b.append(node('strong',source.label),node('small',''));$('sourceOptions').append(b);
    }
    updateSourceButtons();
  }catch(e){if(id===active&&stamp===epoch&&request===sourceRequest)$('sourceStatus').textContent=e.message;}
}
$('openSources').onclick=openSources;
$('eqRefresh').onclick=loadEq;
$('openEq').onclick=()=>{if(!active)return;$('eqDialog').showModal();loadEq();};
$('openRadio').onclick=()=>{if(!$('radioDialog').open){$('manualStreamStatus').textContent='';$('radioDialog').showModal();}};
for(const band of ['bass','treble']){
  $(band).oninput=()=>setToneDisplay(band,Number($(band).value));
  $(band).onchange=()=>setTone(band,Number($(band).value));
}

function catalogCard(s){
  const card=node('article','','station'),play=btn('',async()=>{
    if(!active){$('radioStatus').textContent='Bitte zuerst einen Player auswählen.';return;}
    const id=active;
    if(await action('stream',{url:s.url,name:s.name,logo:s.logo||null},id)){
      api('radio/click/'+encodeURIComponent(s.id),'POST',{}).catch(()=>{});
      if($('radioDialog').open)$('radioDialog').close();
    }else if($('radioDialog').open){$('radioStatus').textContent=$('message').textContent||'Wiedergabe nicht gestartet.';}
  },'');
  const description=[s.country,s.codec,s.bitrate>0?s.bitrate+' kbps':''].filter(Boolean).join(' · ');
  play.append(logoTile(s),node('strong',s.name),node('small',description||'Internetradio'));card.append(play);
  if(s.tags)card.append(node('small',s.tags));
  const actions=node('div','','station-actions');
  actions.append(btn('＋ Favorit',()=>{if(!active){$('radioStatus').textContent='Bitte zuerst einen Player auswählen.';return;}openFavorite({name:s.name,url:s.url,logo:s.logo},active);}));
  card.append(actions);return card;
}
async function searchRadio(more=false){
  if(radioBusy)return;
  if(!more){radioOffset=0;radioQuery={name:$('radioName').value.trim(),countrycode:$('radioCountry').value,tag:$('radioTag').value.trim()};$('radioResults').replaceChildren();}
  if(!radioQuery)return;
  radioBusy=true;$('radioSubmit').disabled=true;$('radioMore').disabled=true;$('radioStatus').textContent='Sender werden gesucht …';
  try{
    const params=new URLSearchParams({...radioQuery,offset:String(radioOffset)});
    const result=await api('radio/search?'+params.toString());
    $('radioResults').append(...result.stations.map(catalogCard));
    radioOffset+=40;$('radioMore').hidden=!result.more||radioOffset>2000;
    const count=$('radioResults').childElementCount;
    $('radioStatus').textContent=count?count+' Sender angezeigt':'Keine passenden Sender gefunden.';
  }catch(e){$('radioStatus').textContent=e.message;$('radioMore').hidden=true;}
  finally{radioBusy=false;$('radioSubmit').disabled=false;$('radioMore').disabled=false;}
}
$('radioSearch').onsubmit=e=>{e.preventDefault();searchRadio();};
$('radioMore').onclick=()=>searchRadio(true);

$('device').onchange=()=>selectDevice($('device').value);
['manage','startSetup'].forEach(id=>$(id).onclick=openDevices);$('pioneerManage').onclick=editPioneer;
document.querySelectorAll('[data-action]').forEach(b=>b.onclick=()=>action('transport/'+b.dataset.action,{}));
$('mute').onclick=()=>action('mute',{value:!muted});
document.querySelectorAll('[data-volume-step]').forEach(b=>b.onclick=()=>action('volume-step',{delta:Number(b.dataset.volumeStep)}));
vol.oninput=()=>{drag=true;$('volumeText').textContent=vol.value+' %';controls();};
vol.onchange=()=>{drag=false;action('volume',{value:Number(vol.value)});};
$('import').onclick=async()=>{const id=active;await action('import',{},id);if(id===active)loadLists(id,epoch);};
$('stream').onsubmit=async e=>{
  e.preventDefault();
  if(!active||!online||busy){$('manualStreamStatus').textContent='Bitte einen erreichbaren Player auswählen.';return;}
  $('manualStreamStatus').textContent='Stream wird gestartet …';
  if(await action('stream',{url:$('url').value})){
    $('manualStreamStatus').textContent='';
    if($('radioDialog').open)$('radioDialog').close();
  }else $('manualStreamStatus').textContent=$('message').textContent||'Wiedergabe nicht gestartet.';
};
$('addFavorite').onclick=()=>openFavorite();
let pioneerConfigured=false,pioneerBusy=false,pioneerData={power:'unknown'},pioneerEditing=false,pioneerPolling=false,pioneerRevision=0;
const pioneerDb=v=>v===0?'−∞ dB':typeof v==='number'?((v-161)/2).toLocaleString('de-DE',{minimumFractionDigits:1})+' dB':'–';
const toneDb=v=>typeof v==='number'?(v>0?'+':'')+v+' dB':'–';
function pioneerSelect(id,options,current){
  const select=$(id);select.replaceChildren(new Option('–',''));
  for(const [code,name] of Object.entries(options||{}))select.add(new Option(name,code));
  if(current&&!Object.hasOwn(options||{},current))select.add(new Option('Aktiv: '+current,current));
  select.value=current||'';
}
function pioneerControls(){
  const p=pioneerData,on=p.power==='on'&&!pioneerBusy;
  const power=$('pioneerPower');
  power.disabled=!pioneerConfigured||pioneerBusy;
  power.textContent=({on:'⏻ ON',off:'⏻ OFF'})[p.power]||'⏻ —';
  power.dataset.state=p.power;
  power.setAttribute('aria-label',({on:'Power: ON, ausschalten',off:'Power: OFF, einschalten'})[p.power]||'Power: unbekannt, Einschalten versuchen');
  power.setAttribute('aria-pressed',String(p.power==='on'));
  $('pioneerRefresh').disabled=pioneerBusy||pioneerPolling;
  $('pioneerSave').disabled=pioneerBusy;
  if(selectedDevice===PIONEER_KEY)renderDeviceInfo();
  const missing=p.power==='on'?['volume','muted','input','mode','tone'].filter(k=>p[k]==null):[];
  $('pioneerState').textContent=({on:'Eingeschaltet',off:'Standby'})[p.power]||'Status unbekannt – Power drücken, um Einschalten zu versuchen.';
  if(p.connection==='unreachable')$('pioneerState').textContent='Netzwerk nicht erreichbar · Power-Zustand unbekannt. Network Standby prüfen.';
  if(p.connection==='no_response')$('pioneerState').textContent='TCP erreichbar, aber keine Power-Rückmeldung.';
  if(missing.length)$('pioneerState').textContent+=' · Nicht gemeldet: '+missing.map(k=>({volume:'Lautstärke',muted:'Stumm',input:'Eingang',mode:'Hörmodus',tone:'Klangregelung'})[k]).join(', ');
  $('pioneerVolume').disabled=!on||!Number.isInteger(p.volume);
  $('pioneerVolumeDown').disabled=!on||!Number.isInteger(p.volume)||p.volume===0;
  $('pioneerVolumeUp').disabled=!on||!Number.isInteger(p.volume)||p.volume>=161;
  $('pioneerMute').disabled=!on||typeof p.muted!=='boolean';
  $('pioneerMute').textContent=p.muted===true?'Stumm aufheben':'Stumm';
  $('pioneerMute').setAttribute('aria-pressed',String(p.muted===true));
  $('pioneerInput').disabled=!on||!p.inputs||!Object.keys(p.inputs).length;
  $('pioneerMode').disabled=!on||!p.modes||!Object.keys(p.modes).length;
  $('pioneerTone').disabled=!on||typeof p.tone!=='boolean';
  $('pioneerTone').textContent='Klangregelung '+(p.tone===true?'AN':p.tone===false?'AUS':'–');
  $('pioneerTone').setAttribute('aria-pressed',String(p.tone===true));
  for(const [id,field] of [['pioneerBass','bass'],['pioneerTreble','treble']])$(id).disabled=!on||p.tone!==true||!Number.isInteger(p[field]);
}
function renderPioneer(p){
  pioneerData=p;
  $('pioneerVolumeText').textContent=pioneerDb(p.volume);
  $('pioneerVolume').value=Math.min(161,p.volume??0);
  pioneerSelect('pioneerInput',p.inputs,p.input);pioneerSelect('pioneerMode',p.modes,p.mode);
  for(const [id,field] of [['pioneerBass','bass'],['pioneerTreble','treble']]){
    $(id).value=p[field]??0;$(id+'Text').textContent=toneDb(p[field]);
  }
  pioneerControls();
}
async function readPioneer(revision=pioneerRevision){
  const r=await api('pioneer/status');
  if(revision!==pioneerRevision)return;
  pioneerConfigured=r.configured;renderPioneer(r);
}
async function refreshPioneer(){
  if(pioneerBusy||pioneerEditing||pioneerPolling)return;
  pioneerPolling=true;pioneerControls();
  const revision=pioneerRevision;
  try{await readPioneer(revision);}
  catch(e){if(revision===pioneerRevision){$('pioneerMessage').textContent=e.message;renderPioneer({power:'unknown'});}}
  finally{pioneerPolling=false;pioneerControls();if(revision!==pioneerRevision&&selectedDevice===PIONEER_KEY&&!pioneerBusy)refreshPioneer();}
}
$('pioneerRefresh').onclick=refreshPioneer;
$('pioneerForm').onsubmit=async e=>{
  e.preventDefault();if(pioneerBusy)return;pioneerBusy=true;pioneerRevision++;pioneerControls();
  try{
    await api('pioneer/config','PUT',{name:$('pioneerName').value.trim(),ip:$('pioneerIp').value.trim(),port:Number($('pioneerPort').value)});
    await loadDevices(PIONEER_KEY);fillPioneerForm();message('Pioneer gespeichert.','deviceMessage');
  }catch(e){message(e.message,'deviceMessage');}
  finally{pioneerBusy=false;pioneerControls();if(selectedDevice===PIONEER_KEY)refreshPioneer();}
};
async function pioneerAction(path,body){
  if(!pioneerConfigured||pioneerBusy)return;pioneerBusy=true;pioneerRevision++;pioneerControls();
  $('pioneerMessage').textContent='Befehl wird gesendet …';
  try{
    const r=await api('pioneer/'+path,'POST',body);
    if(!r.verified)throw Error('Einstellung nicht bestätigt.');
    if(path==='power')renderPioneer({power:r.power});
    else renderPioneer({...pioneerData,[body.action]:r[body.action]});
    $('pioneerMessage').textContent='Gerätezustand bestätigt.';
  }catch(e){if(path==='power')renderPioneer({power:'unknown'});$('pioneerMessage').textContent=e.message;}
  try{await readPioneer();}catch(e){renderPioneer({power:'unknown'});$('pioneerMessage').textContent=e.message;}
  finally{pioneerBusy=false;pioneerControls();}
}
function pioneerSet(action,value){if(pioneerData.power==='on')return pioneerAction('control',{action,value});}
$('pioneerPower').onclick=()=>pioneerAction('power',{action:pioneerData.power==='on'?'off':'on'});
$('pioneerVolumeDown').onclick=()=>pioneerSet('volume',Math.max(0,pioneerData.volume-1));
$('pioneerVolumeUp').onclick=()=>pioneerSet('volume',Math.min(161,pioneerData.volume+1));
$('pioneerMute').onclick=()=>pioneerSet('muted',!pioneerData.muted);
$('pioneerTone').onclick=()=>pioneerSet('tone',!pioneerData.tone);
$('pioneerInput').onchange=()=>pioneerSet('input',$('pioneerInput').value);
$('pioneerMode').onchange=()=>pioneerSet('mode',$('pioneerMode').value);
for(const [id,field,format] of [['pioneerVolume','volume',pioneerDb],['pioneerBass','bass',toneDb],['pioneerTreble','treble',toneDb]]){
  const el=$(id);el.onpointerdown=()=>pioneerEditing=true;
  el.onpointercancel=()=>{pioneerEditing=false;renderPioneer(pioneerData);};
  el.onpointerup=()=>pioneerEditing=false;
  el.onblur=()=>pioneerEditing=false;
  el.oninput=()=>{$(id+'Text').textContent=format(Number(el.value));};
  el.onchange=()=>{pioneerEditing=false;pioneerSet(field,Number(el.value));};
}
setInterval(()=>{if(!$('pioneerView').hidden&&!document.hidden)refreshPioneer();},10000);
controls();loadDevices().catch(e=>message(e.message));setInterval(refresh,2600);
