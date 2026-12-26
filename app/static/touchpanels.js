"use strict";
const $=id=>document.getElementById(id);
let panels=[],selected=null;
async function api(path,method="GET",body){
  const res=await fetch(path,{method,headers:method==="GET"?{}:{"Content-Type":"application/json"},body:method==="GET"?undefined:JSON.stringify(body??{})});
  const data=await res.json();
  if(!res.ok)throw Error(typeof data.detail==="string"?data.detail:"Eingaben prüfen ("+res.status+")");
  return data;
}
const path=(id,suffix="")=>"/api/touchpanels/"+encodeURIComponent(id)+suffix;
function el(tag,text){const node=document.createElement(tag);if(text!==undefined)node.textContent=text;return node;}
function logoRow(value={}){
  const row=el("div");row.className="logo-row";
  for(const [key,label,type] of [["station","Sendername","text"],["large","Bild-ID groß","number"],["small","Bild-ID klein","number"]]){
    const wrap=el("label",label),input=el("input");input.type=type;input.dataset.key=key;
    if(type==="number"){input.min="0";input.max="65534";input.step="1";}else{input.required=true;input.maxLength=150;}
    input.value=value[key]??"";wrap.append(input);row.append(wrap);
  }
  const remove=el("button","−");remove.type="button";remove.setAttribute("aria-label","Logo entfernen");remove.onclick=()=>row.remove();row.append(remove);$("logos").append(row);
}
function form(panel){
  selected=panel?.id??null;$("id").value=selected??"bac-kuche";$("id").readOnly=!!selected;
  $("name").value=panel?.name??"BAC Küche";if(panel)$("device").value=panel.device_id;
  $("profile").value=panel?.logo_profile??"nextion-basic-v1";$("logos").replaceChildren();
  for(const logo of panel?.logos??[])logoRow(logo);
  $("delete").disabled=!selected;$("refresh").disabled=!selected;$("preview").replaceChildren(el("p","Panel auswählen oder aktualisieren."));$("stateMessage").textContent="";
}
async function load(){
  panels=await api("/api/touchpanels");$("panels").replaceChildren();
  for(const panel of panels){const b=el("button",panel.name+" · "+panel.id);b.type="button";b.onclick=()=>{form(panel);refresh();};$("panels").append(b);}
  if(!panels.length)$("panels").append(el("p","Noch keine Panels."));
}
async function act(action,slot){
  const id=selected;if(!id)return;
  $("stateMessage").textContent="Befehl wird ausgeführt …";
  try{await api(path(id,"/action"),"POST",{action,slot});if(id===selected){$("stateMessage").textContent="Befehl bestätigt.";await refresh();}}catch(e){if(id===selected)$("stateMessage").textContent=e.message;}
}
async function refresh(){
  const id=selected;if(!id)return;
  try{
    const s=await api(path(id,"/state"));if(id!==selected)return;
    const root=$("preview");root.replaceChildren(el("h3",s.station||s.name),el("p",(s.online?"Online":"Offline")+" · "+(s.volume??"–")+" % · "+s.detail));
    const actions=el("div");actions.className="form-actions";
    for(const [label,action] of [["− 2 %","volume_down"],[s.playing?"Pause":"Play","toggle"],["Stop","stop"],["+ 2 %","volume_up"]]){
      const b=el("button",label);b.disabled=!s.online;b.onclick=()=>act(action);actions.append(b);
    }
    root.append(actions);const slots=el("div");slots.className="station-grid";
    for(const p of s.presets){const b=el("button",p.slot+" · "+(p.name||"Leer")+(p.logo_picture==null?"":" · Bild "+p.logo_picture));b.disabled=!s.online||!p.available;if(p.active)b.className="active";b.onclick=()=>act("preset",p.slot);slots.append(b);}root.append(slots);
  }catch(e){if(id===selected){$("preview").replaceChildren(el("p","Status nicht verfügbar."));$("stateMessage").textContent=e.message;}}
}
$("new").onclick=()=>form(null);$("add").onclick=()=>logoRow();$("refresh").onclick=refresh;
$("config").onsubmit=async e=>{
  e.preventDefault();const id=$("id").value.trim();
  const logos=[...$("logos").children].map(row=>Object.fromEntries([...row.querySelectorAll("input")].map(i=>[i.dataset.key,i.type==="number"?(i.value===""?null:Number(i.value)):i.value.trim()])));
  try{const panel=await api(path(id),"PUT",{name:$("name").value.trim(),device_id:$("device").value,logo_profile:$("profile").value.trim(),logos});await load();form(panel);$("message").textContent="Gespeichert.";refresh();}catch(e){$("message").textContent=e.message;}
};
$("delete").onclick=async()=>{if(!selected||!confirm("Dieses Touchpanel entfernen?"))return;try{await api(path(selected),"DELETE");form(null);await load();$("message").textContent="Entfernt.";}catch(e){$("message").textContent=e.message;}};
(async()=>{try{for(const d of await api("/api/devices")){const o=el("option",d.name);o.value=d.id;$("device").append(o);}await load();if(panels.length){form(panels[0]);refresh();}}catch(e){$("message").textContent=e.message;}})();
