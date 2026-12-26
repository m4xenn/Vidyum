const fs=require('fs'),vm=require('vm'),assert=require('node:assert/strict');
class Media{}
function root(){
 const handlers=new Map();
 return {handlers,children:[],videos:[],
  addEventListener:(event,fn)=>handlers.set(event,fn),
  removeEventListener:(event,fn)=>{assert.equal(handlers.get(event),fn);handlers.delete(event);},
  querySelectorAll(selector){assert.equal(selector,'video');return this.videos;}
 };
}
const document=root(),inner=root(),ad={closest:s=>s==='ad'?ad:null};
document.children=[{shadowRoot:inner}];
document.createTreeWalker=parent=>{
 let index=0;
 return {nextNode(){return this.currentNode=parent.children[index++];}};
};
const video=Object.assign(new Media(),{closest:()=>null,getRootNode:()=>({host:ad})});
inner.videos=[video];
let scheduled=null,refreshes=0;
const context=vm.createContext({document,NodeFilter:{SHOW_ELEMENT:1},HTMLMediaElement:Media,
 setTimeout:fn=>{assert.equal(scheduled,null);scheduled=fn;return 1;},
 clearTimeout:()=>{scheduled=null;}});
vm.runInContext(fs.readFileSync('browser-extension/media-observer.js','utf8'),context);
const encrypted=new WeakSet(),observer=context.createMediaObserver(()=>refreshes++,encrypted);
assert.equal(observer.scan()[0],video);
assert.equal(observer.inside(video,'ad'),true);
assert.equal(observer.inside(video,'teaser'),false);
for(const type of ['playing','durationchange','encrypted'])inner.handlers.get(type)({type,target:video});
assert.ok(encrypted.has(video));
const tick=scheduled;scheduled=null;tick();
assert.equal(refreshes,1);
document.children=[];
assert.equal(observer.scan().length,0);
assert.equal(inner.handlers.size,0);
observer.stop();
assert.equal(document.handlers.size,0);
console.log('PASS shadow host ad exclusion, event coalescing, encryption and detached root cleanup');
