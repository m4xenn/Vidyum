// Observe media lifecycle events in the document and open web components.
// No page scripts, private player state or closed roots are accessed.
function createMediaObserver(refresh,encrypted){
 const roots=new Set();
 // A document can signal encryption before the first asynchronous tab check.
 // Record only the element identity, never event data or URLs.
 document.addEventListener('encrypted',event=>{
  if(event.target instanceof HTMLMediaElement)encrypted.add(event.target);
 },true);
 let timer;
 function changed(event){
  if(!(event.target instanceof HTMLMediaElement))return;
  if(event.type==='encrypted')encrypted.add(event.target);
  if(!timer)timer=setTimeout(()=>{timer=null;refresh();},150);
 }
 const events=['loadedmetadata','durationchange','playing','emptied','encrypted','error'];
 function sync(next){
  for(const root of roots)if(!next.has(root)){
   for(const event of events)root.removeEventListener(event,changed,true);
   roots.delete(root);
  }
  for(const root of next)if(!roots.has(root)){
   for(const event of events)root.addEventListener(event,changed,true);
   roots.add(root);
  }
 }
 function stop(){
  sync(new Set());
  clearTimeout(timer);timer=null;
 }
 function scan(){
  const next=new Set([document]),videos=[];
  let budget=6000;
  for(const root of next){
   for(const video of root.querySelectorAll('video'))videos.push(video);
   if(!document.createTreeWalker)continue;
   const walk=document.createTreeWalker(root,NodeFilter.SHOW_ELEMENT);
   while(budget>0&&next.size<32&&walk.nextNode()){
    budget--;
    if(walk.currentNode.shadowRoot)next.add(walk.currentNode.shadowRoot);
   }
  }
  sync(next);
  return videos;
 }
 function inside(element,selector){
  while(element){
   if(element.closest(selector))return true;
   element=element.getRootNode?.().host;
  }
  return false;
 }
 return {scan,inside,stop};
}
