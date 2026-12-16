// Lightweight event-logic regression test; no browser or npm dependency required.
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const js=fs.readFileSync(path.join(__dirname,'../app/static/dashboard.js'),'utf8');
const code=js.slice(js.indexOf('function closeFavoriteMenu()'),js.indexOf('async function loadLists'));
class Element {
  constructor(tag,text=''){this.tag=tag;this.textContent=text;this.children=[];this.handlers={};this.attrs={};this.open=false;}
  setAttribute(k,v){this.attrs[k]=v;}
  append(...items){this.children.push(...items);}
  addEventListener(type,fn){(this.handlers[type]??=[]).push(fn);}
  emit(type,overrides={}){
    const e={isPrimary:true,button:0,pointerId:1,clientX:0,clientY:0,detail:1,preventDefault(){},...overrides};
    for(const fn of this.handlers[type]||[])fn(e);
    if(type==='click')return this.onclick?.(e);
  }
  showModal(){this.open=true;}
  close(){this.open=false;this.emit('close');}
}
function setup(){
  const nodes=Object.fromEntries(['favoriteMenu','favoriteMenuName','favoriteMenuEdit','favoriteMenuDelete'].map(k=>[k,new Element('div')]));
  const calls=[],timers=new Map();let next=0;
  const ctx=vm.createContext({
    active:'one',epoch:1,favoriteMenuTarget:null,
    $:id=>nodes[id],node:(tag,text,cls)=>Object.assign(new Element(tag,text),{className:cls}),
    btn:(text,fn,cls)=>Object.assign(new Element('button',text),{onclick:fn,className:cls}),
    logoTile:()=>new Element('img'),action:(...args)=>calls.push(['play',...args]),
    openFavorite:(...args)=>calls.push(['edit',...args]),openPresetMenu:(...args)=>calls.push(['preset-menu',...args]),confirm:()=>true,
    api:async(...args)=>calls.push(['api',...args]),route:(id,p)=>id+'/'+p,
    loadLists:async(...args)=>calls.push(['reload',...args]),message:()=>{},
    setTimeout:fn=>{timers.set(++next,fn);return next;},clearTimeout:id=>timers.delete(id),
  });
  vm.runInContext(code,ctx);
  const tile=ctx.stationCard({id:'fav',name:'Beats Radio',url:'https://example.com/radio'},'one',true);
  const [play,menu]=tile.children;
  return {ctx,nodes,calls,tile,play,menu,fireTimers:()=>{for(const fn of [...timers.values()])fn();}};
}
test('short click plays; tile contains only artwork, title and options button',()=>{
  const {tile,play,menu,calls,nodes,fireTimers}=setup();
  assert.equal(tile.children.length,2);assert.equal(play.children.length,2);
  assert.equal(menu.attrs['aria-haspopup'],'dialog');
  play.emit('pointerdown');play.emit('pointerup');fireTimers();play.emit('click');
  assert.equal(calls.length,1);assert.equal(calls[0][0],'play');assert.equal(nodes.favoriteMenu.open,false);
});
test('long press opens menu and suppresses incidental playback; subsequent click plays',()=>{
  const {play,nodes,calls,fireTimers,ctx}=setup();
  play.emit('pointerdown');fireTimers();assert.equal(nodes.favoriteMenu.open,true);
  play.emit('pointerup');play.emit('click');assert.equal(calls.length,0);
  ctx.closeFavoriteMenu();play.emit('pointerdown');play.emit('pointerup');play.emit('click');assert.equal(calls.length,1);
});
test('moving finger or cancelled press does not open menu',()=>{
  for(const event of ['pointermove','pointercancel','pointerleave']){
    const {play,nodes,fireTimers}=setup();
    play.emit('pointerdown');play.emit(event,{clientX:30});fireTimers();
    assert.equal(nodes.favoriteMenu.open,false);
  }
});
test('three dots, keyboard activation and right click',()=>{
  const {menu,play,nodes,calls,ctx}=setup();
  menu.emit('click');assert.equal(nodes.favoriteMenu.open,true);
  nodes.favoriteMenuEdit.emit('click');assert.equal(calls[0][0],'edit');
  play.emit('contextmenu');assert.equal(nodes.favoriteMenu.open,true);
  ctx.closeFavoriteMenu();play.emit('click',{detail:0});assert.equal(calls[1][0],'play');
});
test('delete targets only chosen favorite and rejects stale player',async()=>{
  const {menu,nodes,calls,ctx}=setup();
  menu.emit('click');await nodes.favoriteMenuDelete.emit('click');
  assert.equal(calls[0][1],'one/favorites/fav');assert.equal(calls[0][2],'DELETE');
  menu.emit('click');ctx.epoch++;await nodes.favoriteMenuDelete.emit('click');assert.equal(calls.length,2);
});

test('empty preset opens assignment; occupied preset plays or opens same options',()=>{
  const {ctx,calls,fireTimers}=setup();
  const empty=ctx.stationCard({slot:10},'one',false);
  empty.children[0].emit('click');assert.equal(calls[0][0],'preset-menu');assert.equal(calls[0][1].slot,10);
  const filled=ctx.stationCard({slot:3,name:'Radio',url:'https://example.com'},'one',false);
  filled.children[0].emit('click');assert.equal(calls[1][1],'preset/3');
  filled.children[1].emit('click');assert.equal(calls[2][0],'preset-menu');
  filled.children[0].emit('pointerdown');fireTimers();filled.children[0].emit('click');assert.equal(calls.length,4);assert.equal(calls[3][0],'preset-menu');
});
