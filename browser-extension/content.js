const attempted=new WeakSet();
const refused=new WeakSet();
// A browser without native HLS support can leave currentSrc empty even
// though the page has fetched the exact playlist declared in a source tag.
function declaredPlaylist(video){
 const urls=new Set();
 const sources=[video,...video.querySelectorAll('source[src]')];
 if(sources.length>9)return;
 for(const element of sources){
  if(!element.hasAttribute('src')||!element.getAttribute('src').trim())continue;
  let url;
  try{url=new URL(element.src);}catch{continue;}
  if(!/^https?:$/.test(url.protocol)||url.username||url.password)continue;
  if(/\.m3u8$/i.test(url.pathname)||/^(?:application|audio)\/(?:vnd\.apple\.mpegurl|x-mpegurl|mpegurl)(?:;|$)/i.test(element.type||''))urls.add(url.href);
 }
 if(urls.size===1)return [...urls][0];
}
let posterStarted=false;
// Some players have no media element until their poster is activated.
// Limit this to one unambiguous control in the requested page.
function standalonePoster(){
 const matches=document.querySelectorAll('.play-box-iframe .image-container > div.play-button,.player > label.facade');
 if(matches.length!==1)return;
 const control=matches[0],toggle=control.tagName==='LABEL';
 const box=toggle?control.parentElement:control.closest('.play-box-iframe');
 const visible={opacityProperty:true,visibilityProperty:true};
 if(!box||!box.checkVisibility(visible)||!control.checkVisibility(visible)||
    control.closest('form,a,[role="advertisement"],.ad-container,[aria-label="Reklam"],[aria-label="Advertisement"],[inert],[onclick],[data-url],[data-href]')||
    control.matches('[disabled],[aria-disabled=true]')||control.querySelector('button,input,[onclick]')||
    box.querySelector('form,a[href],video,dialog'))return;
 const p=box.getBoundingClientRect(),r=control.getBoundingClientRect();
 const x=r.x+r.width/2,y=r.y+r.height/2;
 if(p.width<300||p.height<160||p.width/p.height<1.2||p.width/p.height>2.5||
    r.width<48||r.height<48||Math.abs(x-p.x-p.width/2)>p.width*.15||
    Math.abs(y-p.y-p.height/2)>p.height*.15||!control.contains(document.elementFromPoint(x,y)))return;
 if(toggle){
  const input=control.control;
  if(!input?.matches('input.play-toggle[type=checkbox]')||input.parentElement!==box||input.checked||
     input.disabled||input.form||input.hasAttribute('onclick')||box.querySelectorAll('iframe').length!==1||
     !control.querySelector('.play-ico')||!/\b(play|oynat)\b/i.test(control.innerText))return;
  return {control,frame:box.querySelector('iframe'),url:location.href,input};
 }
 if(box.querySelector('iframe')||box.querySelectorAll('.play-button').length!==1||
    control.innerText.trim()||r.width>p.width/2||r.height>p.height*.7)return;
 return {control,frame:null,url:location.href};
}
// A movie action can initialize a separate player overlay without a poster.
// Require the page title, movie ID and an empty, initialized sandboxed player.
function movieOverlay(){
 if(location.origin!=='https://freeflix.life'||location.search||location.hash)return;
 const movie=location.pathname.match(/^\/movie\/([a-z0-9-]{2,100})-(\d{1,10})\/?$/);
 if(!movie||document.querySelectorAll('button.watch-btn').length!==1||
    document.querySelectorAll('#global-player-overlay').length!==1)return;
 const control=document.querySelector('.actions > button.primary.watch-btn[type=button][data-kind=movie]');
 const box=document.querySelector('#global-player-overlay.hidden[data-initialized=true]');
 const frame=box?.querySelector('iframe#player-iframe[sandbox]');
 const titles=document.querySelectorAll('.title-row h1');
 if(!control||control.dataset.id!==movie[2]||control.textContent.trim().toLowerCase()!=='watch'||
    !frame||frame.getAttribute('src')!==''||frame.hasAttribute('srcdoc')||box.getClientRects().length||
    box.querySelectorAll('iframe').length!==1||titles.length!==1||!titles[0].getClientRects().length||
    titles[0].innerText.trim().toLowerCase().replace(/[^a-z0-9]+/g,'-').replace(/^-|-$/g,'')!==movie[1]||
    control.closest('form,a,[inert],[role=advertisement],.ad-container,[onclick],[data-url],[data-href]')||
    control.matches(':disabled,[aria-disabled=true],[form],[formaction]')||control.querySelector('a,input,button,iframe')||
    !control.checkVisibility({opacityProperty:true,visibilityProperty:true}))return;
 const r=control.getBoundingClientRect();
 if(r.width<40||r.height<20||r.width>320||r.height>100||
    !control.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2)))return;
 return {control,frame,url:location.href};
}
function pendingPoster(){
 if(posterStarted||window!==window.top||document.readyState!=='complete'||needsUser()||
    document.querySelector('video,audio,dialog[open]'))return;
 if(location.origin==='https://freeflix.life'){
  if([...document.querySelectorAll('[aria-modal=true],[role=dialog]')].some(d=>d.getClientRects().length))return;
  return movieOverlay();
 }
 if(document.querySelector('[aria-modal="true"]:not([hidden])'))return;
 const boxes=document.querySelectorAll('.player-container,.player--area.udvb-container');
 if(!boxes.length)return standalonePoster();
 if(boxes.length!==1)return;
 const box=boxes[0],frames=box.querySelectorAll('iframe');
 const controls=box.querySelectorAll('div.play-that-video,button[aria-label],.before-player');
 if(frames.length!==1||controls.length!==1)return;
 const frame=frames[0],control=controls[0];
 const paired=(control.matches('div.play-that-video[aria-label="Play video" i]')&&
               frame.matches('iframe[data-src]')&&box.matches('.player-container'))||
              (box.matches('.player--area.udvb-container')&&control.matches('.before-player')&&
               control.parentElement===box&&control.querySelector('svg')&&
               frame.matches('.after-player iframe[data-src]'));
 if(!(frame.matches('.card-video[hidden] iframe[data-src]')||
      (paired&&!frame.getClientRects().length))||frame.getAttribute('src')||
    frame.closest('form,a,[role="advertisement"],.ad-container')||
    control.closest('a,form,[role="advertisement"],.ad-container,[aria-label="Reklam"],[aria-label="Advertisement"],[inert]')||
    control.matches('[disabled],[aria-disabled=true],[form],[formaction],[data-url],[data-href]')||
    control.querySelector('a,button,input,form,iframe'))return;
 const heading=document.querySelector('h1')?.textContent.trim().toLowerCase();
 const alt=control.querySelector(paired?'picture img,img':'picture img')?.alt.trim().toLowerCase();
 if(control.matches('button')){
  if(!/^(play|play video|oynat|videoyu oynat)$/i.test(control.getAttribute('aria-label')))return;
 }else if(!alt||alt.length<5||!heading?.includes(alt))return;
 let target;
 try{target=new URL(frame.dataset.src,document.baseURI);}catch{return;}
 if(!frame.dataset.src.trim()||!['https:','http:'].includes(target.protocol)||target.username||target.password||
    !target.hostname.includes('.')||/^(?:\d+\.){3}\d+$/.test(target.hostname)||
    /captcha|challenges\.cloudflare|doubleclick|googlesyndication|\.local$|\.localhost$/i.test(target.hostname))return;
 const r=control.getBoundingClientRect();
 if(r.width<240||r.height<120||r.width/r.height<1||r.width/r.height>3||
    !control.checkVisibility({opacityProperty:true,visibilityProperty:true}))return;
 // The center of a large poster can be just below the viewport.
 const left=Math.max(0,r.left),right=Math.min(innerWidth,r.right);
 const upper=Math.max(0,r.top),lower=Math.min(innerHeight,r.bottom);
 if(right-left<240||lower-upper<120)return;
 const [hit,below]=document.elementsFromPoint((left+right)/2,(upper+lower)/2);
 if(!control.contains(hit)){
  // A transparent click catcher can sit directly over the matching poster.
  // Never click it or remove it. Reject dialogs, links and unknown layers.
  if(!control.matches('div.play-that-video')||!control.contains(below)||
     hit?.parentElement!==box||!hit.matches('div:empty')||
     hit.getAttributeNames().some(name=>name!=='style'))return;
  const style=getComputedStyle(hit);
  if(style.position!=='absolute'||style.zIndex!=='2147483644'||
     style.backgroundImage!=='none'||style.backgroundColor!=='rgba(0, 0, 0, 0)')return;
 }
 return {control,frame,url:target.href};
}
// Same conservative sibling-server policy as the desktop player.
const triedServers=new Set();
let serverChanges=0;
function nextServer(frame){
 if(serverChanges>=2||needsUser()||document.querySelector('video,audio,dialog[open],[aria-modal=true]:not([hidden])'))return false;
 const box=frame.closest('.player-container,.player--area.udvb-container');
 const region=box?.closest('[data-player-region]')||box?.parentElement;
 if(!region||region.matches('body,html,main')||region.closest('a,form,[role=advertisement],.ad-container'))return false;
 const buttons=[...region.querySelectorAll('button.kaynak-btn[data-id],button[data-player-source]')]
   .filter(b=>b.checkVisibility({opacityProperty:true,visibilityProperty:true})&&b.offsetWidth&&b.offsetHeight);
 const id=b=>b.dataset.playerSource||b.dataset.id;
 const active=buttons.filter(b=>b.matches('.active,[aria-selected=true]'));
 if(active.length!==1||buttons.length<2||buttons.length>10||
    buttons.some(b=>!id(b)||!/^[a-z0-9_-]{1,64}$/i.test(id(b)))||new Set(buttons.map(id)).size!==buttons.length)return false;
 const current=active[0];
 for(const b of buttons){
  if(b===current||b.parentElement!==current.parentElement||triedServers.has(id(b))||b.disabled||b.form||
     b.closest('a,form,.ad-container,[role=advertisement],[inert]')||b.querySelector('a,input')||
     b.matches('[formaction],[onclick],[aria-disabled=true],[data-href],[data-url]'))continue;
  const label=b.innerText.trim(),r=b.getBoundingClientRect();
  if(!label||label.length>45||/fragman|trailer|preview|teaser|reklam|sign in|login|download|indir|episode|bölüm|sezon|season/i.test(label)||
     !b.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2)))continue;
  triedServers.add(id(current));triedServers.add(id(b));serverChanges++;
  b.click();return true;
 }
 return false;
}
const bufferingSince=new WeakMap();
let startedVideo=null;
function episodeHeading(href,heading,pageTitle){
 const path=href.match(/^https:\/\/www\.hdfilmizle\.live\/dizi\/[a-z0-9-]{1,180}\/sezon-(\d{1,3})\/bolum-(\d{1,4})\/$/);
 if(!path)return heading;
 const suffix=' | Dizi izle';
 if(!pageTitle.endsWith(suffix))return heading;
 const title=pageTitle.slice(0,-suffix.length);
 if(!title.endsWith(' '+path[1]+'. Sezon '+path[2]+'. Bölüm'))return heading;
 // The migrated H1 adds the original-language title after the episode.
 const local=title.replace(/\. Bölüm$/,' Bölüm');
 return heading===local||heading.startsWith(local+' ')?title:heading;
}
function needsUser(){
 if(document.querySelector?.('iframe[src*="captcha"],iframe[src*="challenges.cloudflare"],.cf-turnstile,.g-recaptcha,.h-captcha'))return true;
 // Closed account dialogs often stay in the DOM on ordinary watch pages.
 // Keep blocking any password input that still participates in layout.
 return [...document.querySelectorAll('input[type=password]')].some(input=>input.getClientRects().length);
}
chrome.runtime.onMessage?.addListener((message,sender,reply)=>{
 if(!['episode-context','next-server'].includes(message.type)||sender.id!==chrome.runtime.id||window!==window.top)return;
 if(needsUser()){reply(null);return;}
 const title=(document.querySelector('h1')?.textContent||document.title||'').trim().replace(/\s+/g,' ');
 if(message.type==='next-server'&&(!message.player||message.page!==location.href||![404,410,500,502,503,504].includes(message.status))){reply(false);return;}
 if(message.player){
  const frames=document.querySelectorAll('.player-container iframe,.player--area.udvb-container iframe,.play-box-iframe iframe,.player > .frame iframe');
  if(!posterStarted||frames.length!==1||frames[0].src!==message.player||
     frames[0].clientWidth<240||frames[0].clientHeight<120||
     !frames[0].checkVisibility({opacityProperty:true,visibilityProperty:true})){reply(null);return;}
 }
 if(message.type==='next-server'){reply(nextServer(document.querySelector('.player-container iframe,.player--area.udvb-container iframe,.play-box-iframe iframe,.player > .frame iframe')));return;}
 reply({url:location.href,title:episodeHeading(location.href,title,document.title.trim())});
});
let noticeSent=false;
const encryptedVideos=new WeakSet();
const updateAdStyle=createVidyumAdStyle();
const mediaObserver=createMediaObserver(inspectTrackedPage,encryptedVideos);
// Inspect media only after the background worker confirms this is an app-owned tab.
async function inspectTrackedPage(){
 try {
  const active=await chrome.runtime.sendMessage({type:'tracked'});
  updateAdStyle(active);
  if(!active){
   mediaObserver.stop();
   if(startedVideo?.muted&&!startedVideo.paused)startedVideo.pause();
   startedVideo=null;
   return;
  }
  const videos=mediaObserver.scan();
  if(typeof window!=='undefined'&&!videos.length){
   if(!noticeSent&&location.origin==='https://vidrame.pro'&&window!==window.top&&window.parent===window.top&&
      document.readyState==='complete'&&!needsUser()&&document.links.length===1&&
      !document.querySelector('video,audio,iframe,form,button')&&
      /^yeni site adresimize girmek için tıklayın[.!]?$/i.test(document.body.innerText.trim().replace(/\s+/g,' '))){
    noticeSent=await chrome.runtime.sendMessage({type:'episode-notice',notice:document.links[0].href});
   }
   const poster=pendingPoster();
   if(poster&&await chrome.runtime.sendMessage({type:'can-start'})){
    const current=pendingPoster();
    if(current?.control===poster.control&&current.frame===poster.frame&&current.url===poster.url&&current.input===poster.input){
     posterStarted=true;
     current.control.click();
    }
   }
  }
  let primary;const idle=[],buffering=[];
  for(const v of videos){
   const r=v.getBoundingClientRect(),style=getComputedStyle(v);
   if(style.visibility==='hidden'||style.display==='none'||r.width<240||r.height<120||style.opacity==='0'||mediaObserver.inside(v,'[role="advertisement"],[aria-label="Advertisement"],[aria-label="Reklam"],.ad-container,.jw-flag-ads'))continue;
   const preview=mediaObserver.inside(v,'.alt-teaser-player,.teaser-player,[data-content-type="preview"]');
   // An unsupported source can leave play() pending and paused=false
   // indefinitely. Refresh the offer independently of the play promise.
   if(videos.length===1&&!preview&&!v.ended&&!v.currentTime&&!v.played?.length&&
      !v.mediaKeys&&!encryptedVideos.has(v)&&Number.isNaN(v.duration)&&!v.srcObject&&!needsUser()){
    const playlist=declaredPlaylist(v);
    if(playlist&&(!v.currentSrc||v.currentSrc===playlist)){
     await chrome.runtime.sendMessage({type:'declared-hls',source:playlist,title:document.title});
    }
   }
   if(!v.paused&&!preview&&!v.mediaKeys&&!encryptedVideos.has(v)&&
      Number.isNaN(v.duration)&&v.currentSrc?.startsWith('blob:')){
    const last=bufferingSince.get(v);
    if(last?.url!==v.currentSrc)bufferingSince.set(v,{url:v.currentSrc,since:Date.now()});
    buffering.push(v);
    continue;
   }
   bufferingSince.delete(v);
   if(v.paused){
    if(!preview&&!v.ended&&!v.mediaKeys&&!encryptedVideos.has(v)&&!v.currentTime&&
       (v.currentSrc||v.src||v.querySelector?.('source[src]'))&&
       (!Number.isFinite(v.duration)||v.duration>=60))idle.push(v);
    continue;
   }
   if((!Number.isFinite(v.duration)&&v.duration!==Infinity)||v.duration<60)continue;
   const area=r.width*r.height;
   if(!primary||(primary.preview&&!preview)||(primary.preview===preview&&area>primary.area))primary={v,area,preview};
  }
  // Only try a single ordinary media element once. Never resume after a
  // user pause or click arbitrary overlays, navigation or challenge controls.
  if(!primary&&idle.length===1&&!needsUser()){
   const video=idle[0];
   if(attempted.has(video)&&videos.length===1&&!video.error&&!video.played?.length&&video.currentSrc?.startsWith('blob:')&&
      video.readyState>=1&&Number.isFinite(video.duration)&&video.duration>=60){
    await chrome.runtime.sendMessage({type:'loaded-vod',duration:video.duration});
   }
   if(!attempted.has(video)&&!video.played?.length){
    if(!await chrome.runtime.sendMessage({type:'can-start'})||!video.paused||attempted.has(video))return;
    attempted.add(video);
    const muted=video.muted;
    video.muted=true;
    try{await video.play();startedVideo=video;}catch(error){
     video.muted=muted;
     if(error?.name==='NotAllowedError')refused.add(video);
    }
   }
   if(refused.has(video)&&video.paused&&!video.played?.length&&!video.error&&
      video.readyState>=1&&Number.isFinite(video.duration)&&video.duration>=60&&
      !video.mediaKeys&&!encryptedVideos.has(video)&&/^https?:\/\//.test(video.currentSrc)){
    await chrome.runtime.sendMessage({type:'metadata',source:video.currentSrc,duration:video.duration});
   }
  }
  if(!primary&&!idle.length&&buffering.length===1&&!needsUser()&&
     Date.now()-bufferingSince.get(buffering[0]).since>=4500){
   await chrome.runtime.sendMessage({type:'buffering',title:document.title});
  }
  if(primary){
   const {v,preview}=primary;
   await chrome.runtime.sendMessage({type:'video',source:v.currentSrc,duration:Number.isFinite(v.duration)?v.duration:null,live:v.duration===Infinity,preview,drm:encryptedVideos.has(v)&&!!v.mediaKeys,title:document.title});
  }
 }catch(_){updateAdStyle(false);}
}
inspectTrackedPage();
setInterval(inspectTrackedPage,1500);
