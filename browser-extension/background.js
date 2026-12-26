importScripts('locales.js','source-labels.js');
const HOST='com.videodownloaderpro.bridge';
let port=null, busy=false, connected=false;
let language=VDPI18n.normalize(chrome.i18n?.getUILanguage?.())||'en';
const legacyStates={'Videoyu oynatın / Play the video':'play','Uygulamaya gönderildi / Sent to app':'sent','Bağlantı bekleniyor / Waiting for app':'waiting','Şifreli oynatma; lisans gerekebilir / Encrypted playback; license may be required':'encryptedState','Kaynak aranıyor; gerekirse eklentiden seçin / Inspecting source':'inspecting','Kaynak seçin / Choose source':'choose'};
const jobs=new Map();
const adRuleId=9201;
let adHosts,protectedTabs=null,protectionUpdate=Promise.resolve();
function updateProtection(){
 const api=chrome.declarativeNetRequest;
 if(!api)return Promise.resolve();
 protectionUpdate=protectionUpdate.then(async()=>{
  const tabIds=[...jobs.values()].map(j=>j.tab).filter(id=>Number.isInteger(id)&&id>=0).sort((a,b)=>a-b);
  // Keep a movie page's scripts from replacing the app-owned tab with a
  // third-party landing page. Do not restrict embedded media or typed URLs.
  const movieTabs=[...jobs.values()].filter(j=>tabIds.includes(j.tab)&&
   /^https:\/\/freeflix\.life\/movie\/[a-z0-9-]+-\d+$/.test(j.url)).map(j=>j.tab);
  const key=tabIds.join(',')+'|'+movieTabs.join(',');
  if(key===protectedTabs)return;
  const addRules=[];
  if(tabIds.length){
   if(!adHosts)adHosts=await (await fetch(chrome.runtime.getURL('ad-domains.json'))).json();
   addRules.push({id:adRuleId,priority:1,action:{type:'block'},condition:{
    tabIds,requestDomains:adHosts,resourceTypes:['main_frame','sub_frame','script','stylesheet','image','font','object','xmlhttprequest','ping','media','other']
   }});
  }
  if(movieTabs.length)addRules.push({id:adRuleId+1,priority:1,action:{type:'block'},condition:{
   tabIds:movieTabs,initiatorDomains:['freeflix.life'],excludedRequestDomains:['freeflix.life'],resourceTypes:['main_frame']
  }});
  await api.updateSessionRules({removeRuleIds:[adRuleId,adRuleId+1],addRules});
  protectedTabs=key;
 }).catch(()=>{protectedTabs=null;console.warn('Vidyum tab ad filtering unavailable');});
 return protectionUpdate;
}
const publicUrl=s=>{try{const u=new URL(s);return ['https:','http:'].includes(u.protocol)&&!u.username&&!u.password&&!['localhost','127.0.0.1','[::1]'].includes(u.hostname);}catch{return false;}};
async function persist(){await chrome.storage.session.set({jobs:[...jobs],language});}
const ready=chrome.storage.session.get(['jobs','language']).then(s=>{language=VDPI18n.normalize(s.language)||language;for(const [k,v] of s.jobs||[])jobs.set(k,{...v,state:legacyStates[v.state]||v.state,autoPending:false});});
ready.then(updateProtection);
async function releaseTabs(){
 await ready;
 if(!jobs.size)return;
 jobs.clear();
 await updateProtection();
 await persist();
}
async function detachTab(job){
 // Keep the job ID so the next poll does not reopen a tab the user left.
 jobs.set(job.id,{id:job.id,url:job.url,focus_seq:job.focus_seq,tab:null,candidates:[],state:'waiting'});
 await updateProtection();
 await persist();
}
chrome.tabs.onRemoved?.addListener(async id=>{
 await ready;
 const job=[...jobs.values()].find(j=>j.tab===id);
 if(job)await detachTab(job);
});
function exchange(message={type:'poll',extension_id:chrome.runtime.id,version:chrome.runtime.getManifest?.().version||''}){
 if(!port){
  port=chrome.runtime.connectNative(HOST);
  port.onDisconnect.addListener(()=>{
   void chrome.runtime.lastError;port=null;busy=false;connected=false;
   setTimeout(()=>{if(!connected)void releaseTabs();},8000);
  });
  port.onMessage.addListener(async reply=>{
   busy=false;await ready;
   if(reply.error){connected=false;await releaseTabs();return;}
   if(!Array.isArray(reply.jobs))return;
   connected=true;
   // A reload also closes the old native port. Never interrupt an inspection
   // or reload repeatedly if the browser is using another unpacked folder.
   const target=reply.reload_companion;
   if(!jobs.size&&!reply.jobs.length&&typeof target==='string'&&/^\d+(\.\d+){2,3}@[a-f0-9]{64}$/.test(target)){
    try{
     const {lastReload}=await chrome.storage.local.get('lastReload');
     if(lastReload!==target&&!jobs.size){
      await chrome.storage.local.set({lastReload:target});
      if(!jobs.size){chrome.runtime.reload();return;}
     }
    }catch{/* Keep polling if browser storage is unavailable. */}
   }
   language=VDPI18n.normalize(reply.language)||language;
   const active=new Set(reply.jobs.map(j=>j.id));
   for(const [id,j] of jobs)if(!active.has(id)){jobs.delete(id);}
   for(const j of reply.jobs){
    const previous=jobs.get(j.id);
    if(previous?.tab===null && (j.focus_seq||0)>(previous.focus_seq||0))jobs.delete(j.id);
    if(jobs.has(j.id)){
     const tracked=jobs.get(j.id);tracked.sent=false;
     if(j.url!==tracked.url){
      // Only the bridge can confirm a change of address. Do not carry
      // candidates, retry flags or player state into the new document.
      const move=tracked.move;
      if(!move||move.url!==j.url||move.title!==j.expected_title||tracked.playable||tracked.blocked)continue;
      const tab=await chrome.tabs.get(tracked.tab).catch(()=>null);
      if(!tab||(tab.pendingUrl||tab.url)!==tracked.url||jobs.get(j.id)!==tracked)continue;
      jobs.set(j.id,{...j,tab:tracked.tab,candidates:[],state:'play'});
      try{await chrome.tabs.update(tracked.tab,{url:j.url});}catch{await detachTab(tracked);}
      continue;
     }
     if((j.focus_seq||0)>(tracked.focus_seq||0)){
      tracked.focus_seq=j.focus_seq;
      try{await chrome.tabs.update(tracked.tab,{active:true});const tab=await chrome.tabs.get(tracked.tab);await chrome.windows.update(tab.windowId,{focused:true});}catch(_){}
     }
     continue;
    }
    if(!publicUrl(j.url))continue;
    const protect=!!chrome.declarativeNetRequest;
    const tab=await chrome.tabs.create({url:protect?'about:blank':j.url,active:previous?.tab===null});
    jobs.set(j.id,{...j,tab:tab.id,candidates:[],state:'play'});
    if(protect){
     await updateProtection();
     if(jobs.get(j.id)?.tab===tab.id){
      try{await chrome.tabs.update(tab.id,{url:j.url});}catch{jobs.delete(j.id);}
     }
    }
   }
   await updateProtection();
   await persist();
  });
 }
 busy=true;port.postMessage(message);
}
async function poll(){await ready;if(!busy)try{exchange();}catch{busy=false;port=null;connected=false;}}
setInterval(poll,1500);chrome.alarms.create('bridge',{periodInMinutes:.5});chrome.alarms.onAlarm.addListener(poll);poll();
// Send a bounded hint only. Do not forward the blocked URL, the redirect
// target, or browsing history. A successful result still wins.
function navigationHint(job,reason){
 if(jobs.get(job.id)!==job||job.blocked||job.playable||job.sent||job.navigationFailed||job.move||job.hint===reason)return;
 try{exchange({type:'navigation_hint',id:job.id,page:job.url,reason});job.hint=reason;}
 catch{busy=false;port=null;}
}
const hostOf=url=>{try{return new URL(url).hostname.replace(/^www\./,'');}catch{return '';}};
const domainMatches=(host,domains)=>domains?.some(d=>host===d||host.endsWith('.'+d));
async function blockedNavigation(d){
 if(d.method!=='GET'||!publicUrl(d.url))return;
 await ready;
 const job=[...jobs.values()].find(j=>j.tab===d.tabId);
 if(!job||job.blocked||job.playable||job.sent)return;
 if(d.type==='sub_frame'){
  if(d.parentFrameId!==0)return;
  try{
   const top=await chrome.tabs.sendMessage(job.tab,{type:'episode-context',player:d.url},{frameId:0});
   if(!matchesStartPage(job,top))return;
  }catch{return;}
 }else if(d.type!=='main_frame'||(d.url!==job.url&&
   (!job.loadedPage||hostOf(d.initiator)!==hostOf(job.loadedPage))))return;
 const host=new URL(d.url).hostname;
 let reason='client_blocked';
 try{
  const rules=await chrome.declarativeNetRequest.getSessionRules();
  for(const rule of rules){
   const c=rule.condition;
   if(rule.action.type!=='block'||!c.tabIds?.includes(job.tab)||!c.resourceTypes?.includes(d.type))continue;
   if(rule.id===adRuleId&&domainMatches(host,c.requestDomains)){
    reason='ad_filter';break;
   }
   if(rule.id===adRuleId+1&&domainMatches(hostOf(d.initiator),c.initiatorDomains)&&
      !domainMatches(host,c.excludedRequestDomains))reason='redirect_filter';
  }
 }catch{/* No evidence about the responsible rule. */}
 navigationHint(job,reason);
}
// Only retry the initial GET for a requested tab. A subframe, POST, redirect,
// or later visit in the same tab must never cause a reload.
chrome.webRequest.onErrorOccurred?.addListener(async d=>{
 if(d.error==='net::ERR_BLOCKED_BY_CLIENT')return blockedNavigation(d);
 if(!['net::ERR_CONNECTION_RESET','net::ERR_QUIC_PROTOCOL_ERROR','net::ERR_CONNECTION_ABORTED'].includes(d.error)||d.type!=='main_frame'||d.method!=='GET')return;
 await ready;
 const job=[...jobs.values()].find(j=>j.tab===d.tabId);
 if(!job||job.navigationDone||job.playable||job.blocked||job.sent||job.navigationFailed)return;
 if(new URL(job.url).href.split('#')[0]!==d.url)return;
 if(job.retried){
  if(!job.retryStarted||(d.requestId&&job.failedRequest===d.requestId))return;
  job.navigationFailed=true;
  try{exchange({type:'navigation_failed',id:job.id,page:job.url});}catch{busy=false;port=null;}
  return;
 }
 job.retried=true;job.failedRequest=d.requestId;
 await persist();
 // Chromium may still be committing the network-error page. An immediate
 // reload can target about:blank instead of the failed initial GET.
 // A moved episode may have just failed in both WebView and Chromium.
 // Space out the single retry without extending retries on ordinary pages.
 await new Promise(resolve=>setTimeout(resolve,job.expected_title?6000:1200));
 try{
  const tab=await chrome.tabs.get(job.tab);
  if(jobs.get(job.id)!==job||job.navigationDone||job.playable||job.blocked||job.sent)return;
  const current=tab.pendingUrl||tab.url;
  if(!current||current.split('#')[0]!==d.url)return;
  job.retryStarted=true;
  await chrome.tabs.update(job.tab,{url:job.url});
 }catch{/* A closed tab must not be reopened. */}
},{urls:['http://*/*','https://*/*'],types:['main_frame','sub_frame']});
function samePlayer(candidate,player){
 return candidate.frame===player.frame &&
  (!candidate.documentId||!player.documentId||candidate.documentId===player.documentId);
}
// Reserve observations and metadata requests for the playing frame.
const inspecting=new WeakSet();
function inspectPlayer(j,player=j.player){
 // A player can request its playlist before the first playing notification.
 // Promote buffered URLs only after its document is confirmed. Keep popup
 // indices stable by appending instead of recycling visible entries.
 if(j.buffered?.length){
  for(const candidate of j.buffered){
   if(j.candidates.length>=24||!samePlayer(candidate,player))continue;
   if(!j.candidates.some(c=>samePlayer(c,candidate)&&c.url===candidate.url))
    j.candidates.push(Object.assign(candidate,player.context));
  }
  j.buffered=j.buffered.filter(c=>!samePlayer(c,player));
  const group=j.candidates.filter(c=>samePlayer(c,player));
  for(const c of group)if(c.manifest)VDPSourceLabels.apply(group,c.url,c.manifest);
 }
 for(const c of j.candidates){
  if(!samePlayer(c,player)||c.inspected||c.kind!=='hls')continue;
  if((j.playerRequests||0)>=6)break;
  j.playerRequests=(j.playerRequests||0)+1;
  void inspectManifest(j,c);
 }
}
function scheduleChoice(j){
 if(j.autoPending||j.sent||j.blocked||!j.player?.adaptive)return;
 j.autoPending=true;
 setTimeout(async()=>{
  j.autoPending=false;
  if(jobs.get(j.id)!==j||j.sent||j.blocked||!j.player?.adaptive)return;
  const player=j.player;
  if(Date.now()-player.seen>6500)return;
  const matches=j.candidates.filter(c=>c.kind!=='file'&&samePlayer(c,player));
  if(matches.some(c=>inspecting.has(c))){scheduleChoice(j);return;}
  const source=VDPSourceLabels.automatic(matches,player.duration);
  if(source)await send(j,source,player.context.title);
  else {j.state=matches.length?'choose':'inspecting';await persist();}
 },2500);
}
function streamKind(url,mime='',disposition=''){
 if(/mpegurl/i.test(mime))return 'hls';
 if(/dash\+xml/i.test(mime))return 'dash';
 if(mime&&!/^(?:application\/(?:octet-stream|binary|xml)|binary\/octet-stream|text\/(?:plain|xml))(?:;|$)/i.test(mime.trim()))return null;
 const path=new URL(url).pathname;
 if(/\.m3u8$/i.test(path))return 'hls';
 if(/\.mpd$/i.test(path))return 'dash';
 // The response URL remains authoritative. Never fetch a filename or
 // nested URL supplied in a header.
 if(/(?:^|;)\s*filename\*?\s*=\s*(?:"[^";]+\.m3u8"|[^";\s]+\.m3u8)\s*(?:;|$)/i.test(disposition))return 'hls';
 return null;
}
// A document refusal precedes playlist detection. Only match the exact
// active player frame. Never retry a denied, login or rate-limited request.
const frameChecks=new WeakMap();
function observeFrameStatus(job,d){
 if(d.parentFrameId!==0||!(d.frameId>0)||d.method!=='GET')return;
 let checks=frameChecks.get(job);
 if(!checks){checks=new Map();frameChecks.set(job,checks);}
 clearTimeout(checks.get(d.frameId));
 checks.delete(d.frameId);
 const denied=d.statusCode===403;
 if(!denied&&![404,410,500,502,503,504].includes(d.statusCode))return;
 if(checks.size>=12)return;
 const pending=()=>jobs.get(job.id)===job&&job.tab===d.tabId&&!job.sent&&!job.playable&&!job.blocked&&!job.move;
 const timer=setTimeout(async()=>{
  try{
   if(!pending()||checks.get(d.frameId)!==timer)return;
   const top=await chrome.tabs.sendMessage(job.tab,{type:'episode-context',player:d.url},{frameId:0});
   if(!pending()||checks.get(d.frameId)!==timer||!matchesStartPage(job,top))return;
   if(!denied&&!job.candidates.length){
    const switched=await chrome.tabs.sendMessage(job.tab,{type:'next-server',page:top.url,player:d.url,status:d.statusCode},{frameId:0});
    if(switched||!pending()||checks.get(d.frameId)!==timer)return;
   }
   job.state=denied?'playerDenied':'playerUnavailable';
   await persist();
  }catch{/* Navigation or tab closure discarded the old frame. */}
  finally{if(checks.get(d.frameId)===timer)checks.delete(d.frameId);}
 },3000);
 checks.set(d.frameId,timer);
}
chrome.webRequest.onHeadersReceived.addListener(async d=>{
 await ready;const j=[...jobs.values()].find(j=>j.tab===d.tabId);if(!j)return;
 if(d.type==='sub_frame'){observeFrameStatus(j,d);return;}
 if(d.type==='main_frame'){
  frameChecks.get(j)?.clear();
  if(!j.navigationDone&&d.requestId&&d.method==='GET'&&[301,302,303,307,308].includes(d.statusCode)&&
     d.url===new URL(j.url).href.split('#')[0])j.redirectRequest=d.requestId;
  j.navigationDone=true;
  if(d.statusCode>=200&&d.statusCode<300&&publicUrl(d.url)){
   const site=new URL(d.url).hostname.replace(/^www\./,'');
   if(j.redirectRequest&&d.requestId===j.redirectRequest&&site!==hostOf(j.url)&&!j.expected_title&&
      !(hostOf(j.url)==='hdfilmcehennemi.nl'&&site==='hdfilmcehennemi.is')){
    navigationHint(j,'page_redirect');
   }
   delete j.redirectRequest;
   if(j.site && site!==j.site){await detachTab(j);return;}
   j.site=site;
   j.loadedPage=d.url;
  }
  await persist();return;
 }
 if(d.statusCode<200||d.statusCode>=300||!publicUrl(d.url))return;
 const mime=(d.responseHeaders||[]).find(h=>h.name.toLowerCase()==='content-type')?.value||'';
 // Native file responses are evidence only. Keep them out of adaptive
 // playlist ranking and require a matching visible element before selection.
 if(!j.blocked&&d.type==='media'&&d.method==='GET'&&d.documentId&&
    /^video\/(mp4|webm)(?:\s*;|$)/i.test(mime)){
  const file={url:d.url,frame:d.frameId,documentId:d.documentId,kind:'file'};
  j.files=(j.files||[]).filter(c=>c.url!==file.url||!samePlayer(c,file)).slice(-7);
  j.files.push(file);
  return;
 }
 const disposition=(d.responseHeaders||[]).find(h=>h.name.toLowerCase()==='content-disposition')?.value;
 const kind=streamKind(d.url,mime,disposition);
 if(!kind||j.blocked||d.method&&d.method!=='GET')return;
 const candidate={url:d.url,kind,frame:d.frameId,documentId:d.documentId};
 const active=j.player&&samePlayer(candidate,j.player);
 if(active)Object.assign(candidate,j.player.context);
 if(j.candidates.some(c=>samePlayer(c,candidate)&&c.url===d.url))return;
 if(!active&&j.candidates.length>=12){
  j.buffered??=[];
  if(!j.buffered.some(c=>samePlayer(c,candidate)&&c.url===d.url)){
   j.buffered.push(candidate);
   if(j.buffered.length>12)j.buffered.shift();
   await persist();
  }
  return;
 }
 if(j.candidates.length<24){
  j.candidates.push(candidate);
  const group=j.candidates.filter(c=>samePlayer(c,candidate));
  for(const c of group)if(c.manifest)VDPSourceLabels.apply(group,c.url,c.manifest);
  if(active){inspectPlayer(j);scheduleChoice(j);}
  else if(kind==='hls'&&(j.labelRequests||0)<6){
   j.labelRequests=(j.labelRequests||0)+1;
   void inspectManifest(j,candidate);
  }
 }
 await persist();
},{urls:['http://*/*','https://*/*']},['responseHeaders']);
async function inspectManifest(j,c){
 if(typeof fetch!=='function')return;
 c.inspected=true;inspecting.add(c);
 const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),4000);
 let reader;
 try{
  const r=await fetch(c.url,{credentials:'omit',redirect:'error',cache:'no-store',signal:controller.signal,referrerPolicy:'no-referrer'});
  if(!r.ok||!r.body){if(r.body)await r.body.cancel();return;}
  reader=r.body.getReader();const chunks=[];let bytes=0;
  while(true){const part=await reader.read();if(part.done)break;bytes+=part.value.byteLength;if(bytes>VDPSourceLabels.manifestLimit)return;chunks.push(part.value);}
  const buffer=new Uint8Array(bytes);let offset=0;for(const chunk of chunks){buffer.set(chunk,offset);offset+=chunk.length;}
  const manifest=VDPSourceLabels.parse(new TextDecoder().decode(buffer),r.url||c.url);
  if(manifest&&jobs.get(j.id)===j){c.manifest=manifest;VDPSourceLabels.apply(j.candidates.filter(item=>samePlayer(item,c)),c.url,manifest);await persist();}
 }catch(_){}finally{inspecting.delete(c);clearTimeout(timer);if(reader)try{await reader.cancel();}catch(_){}}
}
async function send(j,c,title){
 if(j.sent||j.blocked||jobs.get(j.id)!==j||c.role==='subtitles'||['drm','unknown'].includes(c.manifest?.protection))return;
 let identity={};
 if(j.expected_title){
  if(c.preview)return;
  let top;
  try{top=await chrome.tabs.sendMessage(j.tab,{type:'episode-context'},{frameId:0});}catch{return;}
  if(!matchesStartPage(j,top)||j.sent||j.blocked||jobs.get(j.id)!==j)return;
  identity={document_url:top.url,document_title:top.title};
 }
 j.sent=true;j.state='sent';await persist();
 try{exchange({type:'result',...identity,id:j.id,page:j.url,playerOrigin:c.playerOrigin,source:c.url,kind:c.kind,preview:c.preview===true,title:title||c.title||'Video'});}catch{j.sent=false;busy=false;port=null;j.state='waiting';await persist();}
}
// Only the two known film URL migrations can start a title-matched poster.
// Keep the original job identity and the stricter episode checks.
function matchesStartPage(job,top){
 if(!top)return false;
 if(top.url===job.url)return !job.expected_title||top.title===job.expected_title;
 if(job.loadedPage!==top.url||!top.title)return false;
 if(job.expected_title){
  return top.title===job.expected_title&&
   /^https:\/\/www\.hdfilmizle\.vip\/dizi\/[a-z0-9-]{1,180}\/sezon-\d{1,3}\/bolum-\d{1,4}\/$/.test(job.url)&&
   top.url===job.url.replace('.vip/','.live/');
 }
 const from=new URL(job.url),to=new URL(top.url);
 if([from,to].some(u=>u.protocol!=='https:'||u.port||u.search||u.hash||u.username||u.password))return false;
 const heading=top.title.toLowerCase().replace(/ı/g,'i').normalize('NFD').replace(/[\u0300-\u036f]/g,'')
   .replace(/[^a-z0-9]+/g,'-').replace(/^-|-$/g,'');
 if(from.hostname==='www.hdfilmcehennemi.nl'&&to.hostname==='www.hdfilmcehennemi.is'&&from.pathname===to.pathname){
  const film=from.pathname.match(/^\/([a-z0-9-]{5,120})-hd-film-izle-[a-z0-9-]+\/$/);
  return !!film&&heading.startsWith(film[1]+'-izle');
 }
 if(from.hostname==='filmmakinesi.to'&&to.origin===from.origin){
  const film=u=>u.pathname.match(/^\/film\/([a-z0-9-]{4,100})-izle-((?:19|20)\d{2})-fm[a-z0-9]{1,12}\/$/);
  const a=film(from),b=film(to);
  return !!a&&!!b&&a[1]===b[1]&&a[2]===b[2]&&
    (heading===a[1]+'-izle-'+a[2]||heading===a[1]+'-1-izle-'+a[2]);
 }
 return false;
}
function selectable(job,c){
 if(!job||job.blocked||!c)return false;
 if(job.playable)return !!c.playing;
 return !!c.bufferingAt&&Date.now()-c.bufferingAt<5000&&
  !job.candidates.some(other=>samePlayer(other,c)&&['drm','unknown'].includes(other.manifest?.protection));
}
chrome.runtime.onMessage.addListener((m,s,reply)=>{
 (async()=>{await ready;const j=[...jobs.values()].find(j=>j.tab===s.tab?.id);
 const popup=!s.tab&&s.url===chrome.runtime.getURL('popup.html');
 if(m.type==='download-active'){
  if(!popup || !connected || jobs.size){reply(false);return;}
  const [tab]=await chrome.tabs.query({active:true,currentWindow:true});
  if(!tab?.url || !publicUrl(tab.url)){reply(false);return;}
  exchange({type:'download_page',extension_id:chrome.runtime.id,version:chrome.runtime.getManifest().version,
            id:crypto.randomUUID().replaceAll('-',''),url:tab.url});
  reply(true);return;
 }
 if(['status','popup-status','focus','select'].includes(m.type)&&!popup){reply(false);return;}
 if(m.type==='tracked'){reply(!!j);return;}
 if(m.type==='episode-notice'){
  if(!j||j.move||j.sent||j.playable||j.blocked||j.expected_title||!(s.frameId>0)||
     !s.url?.startsWith('https://vidrame.pro/')||
     !/^https:\/\/www\.hdfilmizle\.to\/dizi\/[a-z0-9-]{1,180}\/sezon-\d{1,3}\/bolum-\d{1,4}\/$/.test(j.url)||
     m.notice!==j.url.replace('.to/','.vip/')){reply(false);return;}
  const top=await chrome.tabs.sendMessage(j.tab,{type:'episode-context',player:s.url},{frameId:0});
  if(!top||top.url!==j.url||!top.title||top.title.length<5||top.title.length>500||
     jobs.get(j.id)!==j||j.move||j.playable||j.blocked||j.sent){reply(false);return;}
  j.move={url:m.notice,title:top.title};
  exchange({type:'episode_notice',id:j.id,page:j.url,notice:m.notice,title:top.title});
  reply(true);return;
 }
 if(m.type==='can-start'){
  if(!j||j.sent||j.blocked||j.playable){reply(false);return;}
  const top=await chrome.tabs.sendMessage(j.tab,{type:'episode-context'},{frameId:0});
  reply(matchesStartPage(j,top)&&jobs.get(j.id)===j&&!j.sent&&!j.blocked&&!j.playable);
  return;
 }
 if(m.type==='metadata'&&j&&!j.playable&&!j.blocked&&!j.sent&&s.documentId&&
    Number.isFinite(m.duration)&&m.duration>=60){
  const file=j.files?.find(c=>c.documentId===s.documentId&&c.frame===s.frameId&&c.url===m.source);
  if(!file){reply(false);return;}
  const top=await chrome.tabs.sendMessage(j.tab,{type:'episode-context'},{frameId:0});
  if(!matchesStartPage(j,top)||
     jobs.get(j.id)!==j||j.playable||j.blocked||j.sent){reply(false);return;}
  let candidate=j.candidates.find(c=>samePlayer(c,file)&&c.url===file.url&&c.kind==='file');
  if(!candidate){
   if(j.candidates.length>=24){reply(false);return;}
   candidate={...file};j.candidates.push(candidate);
  }
  for(const c of j.candidates)if(c.kind==='file')delete c.bufferingAt;
  candidate.duration=m.duration;candidate.title=top.title;candidate.bufferingAt=Date.now();
  if(s.frameId>0&&publicUrl(s.url))candidate.playerOrigin=new URL(s.url).origin;
  j.state='choose';reply(true);return;
 }
 // A paused MediaSource may have loaded a full VOD without a playing event.
 // Require the exact frame, verified master and a matching complete rendition.
 if(m.type==='loaded-vod'&&j&&s.documentId&&!j.playable&&!j.blocked&&!j.sent&&
    Number.isFinite(m.duration)&&m.duration>=60){
  const top=await chrome.tabs.sendMessage(j.tab,{type:'episode-context'},{frameId:0});
  if(!matchesStartPage(j,top)||jobs.get(j.id)!==j||j.sent||j.playable||j.blocked){reply(false);return;}
  const player={frame:s.frameId,documentId:s.documentId};
  inspectPlayer(j,player);
  const group=j.candidates.filter(c=>c.frame===s.frameId&&c.documentId===s.documentId&&c.kind==='hls');
  const master=VDPSourceLabels.automatic(group,m.duration);
  if(master?.role!=='master'||master.manifest?.protection!=='clear'||group.some(c=>inspecting.has(c))||
     !group.some(c=>['video','variant'].includes(c.role)&&c.manifest?.protection==='clear'&&
      Number.isFinite(c.duration)&&Math.abs(c.duration-m.duration)<=3)){reply(false);return;}
  master.title=top.title;master.bufferingAt=Date.now();
  if(s.frameId>0&&publicUrl(s.url))master.playerOrigin=new URL(s.url).origin;
  j.state='choose';reply(true);return;
 }
 // A stalled MediaSource can expose a valid master before the browser
 // learns its duration. Offer a confirmed list for explicit selection only.
 if((m.type==='buffering'||m.type==='declared-hls')&&j&&!j.playable&&!j.blocked&&!j.sent){
  const declared=m.type==='declared-hls';
  if(declared&&(!s.documentId||![...j.candidates,...(j.buffered||[])].some(c=>
     c.kind==='hls'&&c.url===m.source&&c.frame===s.frameId&&c.documentId===s.documentId))){reply(false);return;}
  const top=await chrome.tabs.sendMessage(j.tab,{type:'episode-context'},{frameId:0});
  if(!matchesStartPage(j,top)||
     jobs.get(j.id)!==j||j.playable||j.blocked||j.sent){reply(false);return;}
  const player={frame:s.frameId,documentId:s.documentId};
  // Promote the stalled player's own observations even if unrelated frames
  // filled the initial list. Do not mark any source as playing.
  inspectPlayer(j,player);
  const group=j.candidates.filter(c=>samePlayer(c,player));
  if(group.some(c=>['drm','unknown'].includes(c.manifest?.protection))){reply(false);return;}
  for(const c of group){
   if(declared&&(c.url!==m.source||c.documentId!==s.documentId))continue;
   if(c.kind!=='hls'||c.manifest?.protection!=='clear'||c.role!=='master'||!c.variantCount)continue;
   c.bufferingAt=Date.now();c.title=String(m.title||'Video').slice(0,500);
   if(s.frameId>0&&publicUrl(s.url))c.playerOrigin=new URL(s.url).origin;
   j.state='choose';
  }
  reply(true);return;
 }
 if(m.type==='status'||m.type==='popup-status'){
  const statuses=[...jobs.values()].map(j=>({id:j.id,state:VDPI18n.text(j.state,language)||VDPI18n.text('play',language),candidates:j.candidates.flatMap((c,i)=>selectable(j,c)?[VDPSourceLabels.describe(c,i,language,j.candidates.filter(item=>samePlayer(item,c)))]:[])}));
  reply(m.type==='status'?statuses:{jobs:statuses,language,connected});return;
 }
 if(m.type==='focus'){const target=jobs.get(m.id);if(Number.isInteger(target?.tab)){await chrome.tabs.update(target.tab,{active:true});const t=await chrome.tabs.get(target.tab);await chrome.windows.update(t.windowId,{focused:true});}reply(true);return;}
 if(m.type==='select'){const target=jobs.get(m.id);if(selectable(target,target?.candidates[m.index]))await send(target,target.candidates[m.index]);reply(true);return;}
 if(m.type==='video'&&j){
  if(j.blocked){reply(false);return;}
  // The first successful response may already be an unrelated redirect.
  // Confirm the actual top document before treating its playback as this job.
  if(j.loadedPage&&j.loadedPage!==j.url){
   const top=await chrome.tabs.sendMessage(j.tab,{type:'episode-context'},{frameId:0});
   if(!matchesStartPage(j,top)||jobs.get(j.id)!==j||j.blocked){reply(false);return;}
  }
  j.playable=true;j.preview=m.preview===true;
  if(m.drm){j.files=[];j.buffered=[];j.candidates=[];j.blocked=true;j.state='encryptedState';await persist();reply(false);return;}
  const player={frame:s.frameId,documentId:s.documentId};
  const context={playing:true,title:String(m.title||'').slice(0,500),preview:j.preview,playerOrigin:s.frameId>0&&publicUrl(s.url)?new URL(s.url).origin:undefined};
  const adaptive=!publicUrl(m.source);
  j.player={...player,context,adaptive,duration:m.duration,seen:Date.now()};
  for(const c of j.candidates){
   if(samePlayer(c,player)&&(c.kind!=='file'||c.url===m.source))Object.assign(c,context);
   else c.playing=false;
  }
  inspectPlayer(j);
  if(!adaptive){
   const observed=j.candidates.find(c=>samePlayer(c,player)&&c.url===m.source);
   await send(j,observed||{url:m.source,kind:streamKind(m.source)||'file',...context},m.title);
  }
  else {
   if(!j.sent&&j.state!=='choose')j.state='inspecting';
   scheduleChoice(j);
   await persist();
  }
 }
 reply(false);
 })().catch(()=>reply(false));return true;
});
