const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const js=fs.readFileSync(path.join(__dirname,'../app/static/dashboard.js'),'utf8');
const code=js.slice(js.indexOf('let pioneerConfigured='),js.indexOf('controls();loadDevices()'));
function setup(initial){
  const nodes={},calls=[];
  let state={configured:true,...initial};
  const get=id=>nodes[id]??=( {dataset:{},attrs:{},setAttribute(k,v){this.attrs[k]=v;},replaceChildren(...v){this.options=v;},add(v){this.options.push(v);}} );
  const ctx=vm.createContext({$:get,Option:class{constructor(text,value){this.text=text;this.value=value;}},
    api:async(p,m,b)=>{calls.push([p,m,b]);if(p==='pioneer/status')return state;
      if(p==='pioneer/power'){state={configured:true,power:b.action};return {verified:true,power:b.action};}
      if(p==='pioneer/control'){state={...state,[b.action]:b.value};return {verified:true,[b.action]:b.value};}},
    setInterval:()=>{},document:{hidden:false},selectedDevice:'',PIONEER_KEY:'pioneer',renderDeviceInfo:()=>{}});
  vm.runInContext(code,ctx);
  return {ctx,get,calls,setState:s=>state={configured:true,...s}};
}
test('Power reflects confirmed state and sends its opposite',async()=>{
  const {ctx,get,calls}=setup({power:'off'});
  await ctx.refreshPioneer();
  assert.equal(get('pioneerPower').textContent,'⏻ OFF');
  assert.equal(get('pioneerVolume').disabled,true);
  await get('pioneerPower').onclick();
  assert.equal(get('pioneerPower').textContent,'⏻ ON');
  assert.equal(calls.find(x=>x[0]==='pioneer/power')[2].action,'on');
  await get('pioneerPower').onclick();
  assert.equal(get('pioneerPower').textContent,'⏻ OFF');
});
test('Unknown power sends explicit ON; tone and volume use confirmed values',async()=>{
  const {ctx,get,calls,setState}=setup({power:'unknown'});
  await ctx.refreshPioneer();await get('pioneerPower').onclick();
  assert.equal(calls.find(x=>x[0]==='pioneer/power')[2].action,'on');
  setState({power:'on',volume:90,muted:false,tone:false,bass:0,treble:0,input:'25',mode:'0006'});
  await ctx.refreshPioneer();
  assert.equal(get('pioneerTone').disabled,false);
  assert.equal(get('pioneerBass').disabled,true);
  await get('pioneerVolumeUp').onclick();
  assert.equal(calls.find(x=>x[0]==='pioneer/control')[2].value,91);
  await get('pioneerTone').onclick();
  assert.equal(get('pioneerBass').disabled,false);
});
test('Unreachable standby does not falsely display OFF',async()=>{
  const {ctx,get,calls}=setup({power:'unknown',connection:'unreachable'});
  await ctx.refreshPioneer();
  assert.equal(get('pioneerPower').textContent,'⏻ —');
  assert.match(get('pioneerState').textContent,/Netzwerk nicht erreichbar/);
  assert.equal(get('pioneerVolume').disabled,true);
  await get('pioneerPower').onclick();
  assert.equal(calls.find(x=>x[0]==='pioneer/power')[2].action,'on');
});

test('Unified selector remembers Pioneer and keeps radio commands isolated',async()=>{
  const nodes={},calls=[],saved=new Map([['bac.device','pioneer']]);
  const get=id=>nodes[id]??={value:'',hidden:false,open:false,children:[],classList:{toggle(){}},replaceChildren(...v){this.children=v;},append(v){this.children.push(v);},close(){this.open=false;}};
  const players=[{id:'one',name:'Radio Küche',ip:'192.168.1.20'}];
  let cfg={ip:'192.168.1.30',port:8102,name:'Pioneer VSX-921'};
  const ctx=vm.createContext({$:get,Option:class{constructor(text,value){this.text=text;this.value=value;}},
    localStorage:{getItem:k=>saved.get(k),setItem:(k,v)=>saved.set(k,v)},
    api:async p=>p==='devices'?players:cfg,PIONEER_KEY:'pioneer',selectedDevice:'',pioneerConfig:null,devices:[],active:'',online:false,epoch:0,sourceRequest:0,pioneerRevision:0,pioneerConfigured:false,pioneerData:{power:'unknown'},
    closeFavoriteMenu(){},resetStatus(){},resetEq(){},renderPioneer(){},renderDevices(){},node:()=>({}),refreshPioneer:()=>calls.push('pioneer'),refresh:()=>calls.push('radio'),
    loadLists:async id=>calls.push(id),presetTarget:null,favoriteTarget:null,loadedFavorites:[]});
  vm.runInContext('function current(){return devices.find(d=>d.id===active);}',ctx);
  vm.runInContext(js.slice(js.indexOf('function pioneerName()'),js.indexOf('async function action(')),ctx);
  await ctx.loadDevices();
  assert.equal(get('device').value,'pioneer');
  assert.equal(ctx.active,'');
  assert.equal(get('pioneerView').hidden,false);
  assert.equal(get('playerView').hidden,true);
  assert.deepEqual(get('device').children.map(o=>o.text),['Radio Küche','Pioneer VSX-921']);
  assert.deepEqual(calls,['pioneer']);
  await ctx.selectDevice('one');
  assert.equal(ctx.active,'one');assert.equal(get('pioneerView').hidden,true);
  assert.equal(saved.get('bac.device'),'one');
  await ctx.selectDevice('pioneer');assert.equal(ctx.active,'');
  cfg=null;await ctx.loadDevices();
  assert.equal(get('device').value,'one');assert.equal(get('pioneerView').hidden,true);
});
