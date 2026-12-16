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
    setInterval:()=>{},document:{hidden:false}});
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
