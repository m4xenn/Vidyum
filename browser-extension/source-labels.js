// Only actual HLS manifest declarations establish quality/track labels.
(() => {
 const keySystems={'com.apple.streamingkeydelivery':'FairPlay','com.widevine':'Widevine','com.widevine.alpha':'Widevine','urn:uuid:edef8ba9-79d6-4ace-a3c8-27dcd51d21ed':'Widevine','com.microsoft.playready':'PlayReady','urn:uuid:9a04f079-9840-4286-ab92-e65be0885f95':'PlayReady'};
 const attrs=line=>Object.fromEntries([...line.matchAll(/([A-Z0-9-]{1,64})=("[^"]*"|[^,]*)/g)].map(m=>[m[1],m[2].replace(/^"|"$/g,'')]));
 const manifestLimit=512*1024;
 function parse(text,base){
  if(typeof text!=='string'||text.length>manifestLimit)return null;
  const lines=text.replace(/^\uFEFF/,'').trim().split(/\r?\n/),tracks=[];let pending=null,duration=0,segments=0,ended=false,unknown=false,aes=false;const systems=new Set();
  if(lines[0].trim()!=='#EXTM3U')return null;
  const absolute=value=>{try{const u=new URL(value,base);return ['https:','http:'].includes(u.protocol)&&!u.username&&!u.password?u.href:null;}catch{return null;}};
  for(const raw of lines){
   const line=raw.trim();if(line.length>16384||tracks.length>=128){unknown=true;break;}
   if(line.startsWith('#EXT-X-KEY:')||line.startsWith('#EXT-X-SESSION-KEY:')){
    const a=attrs(line),method=(a.METHOD||'').toUpperCase(),format=(a.KEYFORMAT||'identity').toLowerCase();
    if(method!=='NONE'){
     if(keySystems[format])systems.add(keySystems[format]);
     else if((a.URI||'').toLowerCase().startsWith('skd:'))systems.add('FairPlay');
     else if(method==='AES-128'&&format==='identity')aes=true;
     else unknown=true;
    }
   }
   if(line.startsWith('#EXT-X-STREAM-INF:')){pending=attrs(line);continue;}
   if(line.startsWith('#EXT-X-MEDIA:')){
    const a=attrs(line);if(['AUDIO','SUBTITLES'].includes(a.TYPE)&&a.URI){const url=absolute(a.URI);if(url&&url!==base)tracks.push({url,role:a.TYPE==='AUDIO'?'audio':'subtitles',language:(a.LANGUAGE||a.NAME||'').slice(0,40)});}continue;
   }
   if(line.startsWith('#EXTINF:')){const n=Number.parseFloat(line.slice(8));if(Number.isFinite(n)&&n>0)duration+=n;segments++;}
   if(line==='#EXT-X-ENDLIST')ended=true;
   if(pending&&line.trim()&&!line.startsWith('#')){
    const url=absolute(line.trim()),m=/^(\d{1,5})x(\d{1,5})$/.exec(pending.RESOLUTION||'');
    if(url&&url!==base)tracks.push({url,role:m?'video':'variant',height:m?Number(m[2]):null,bandwidth:Number(pending['AVERAGE-BANDWIDTH']||pending.BANDWIDTH)||null});
    pending=null;
   }
  }
  const video=tracks.filter(t=>!['audio','subtitles'].includes(t.role));
  return {protection:systems.size?'drm':unknown?'unknown':aes?'aes128':'clear',systems:[...systems],role:video.length?'master':segments?'media':'unknown',variantCount:video.length,tracks,duration:ended&&duration>0?Math.round(duration):null};
 }
 function elapsed(seconds){
  if(!Number.isFinite(seconds)||seconds<=0)return '';
  const pad=n=>String(n).padStart(2,'0');
  const h=Math.floor(seconds/3600),m=Math.floor(seconds/60)%60;
  return ' · '+(h?h+':'+pad(m):m)+':'+pad(seconds%60);
 }
 function describe(c,index,language='en',group=[]){
  const t=(key,values)=>VDPI18n.text(key,language,values);
  const host=new URL(c.url).hostname;
  if(c.manifest?.protection==='drm')return {index,host,label:'DRM · '+c.manifest.systems.join(', '),detail:t('protected'),disabled:true};
  if(c.manifest?.protection==='unknown')return {index,host,label:t('encrypted'),detail:t('encryptionUnknown'),disabled:true};
  if(c.role==='master'){
   const videos=(c.manifest?.tracks||[]).filter(track=>['video','variant'].includes(track.role));
   const heights=videos.map(v=>v.height).filter(Number.isFinite);
   const times=videos.map(v=>group.find(item=>item.url===v.url)?.duration).filter(Number.isFinite);
   const duration=times.length&&Math.max(...times)-Math.min(...times)<=3?Math.max(...times):0;
   const range=heights.length?' · '+Math.max(...heights)+'p':'';
   return {index,host,label:t('master'),detail:t('masterDetail',{count:c.variantCount})+range+elapsed(duration),recommended:true};
  }
  if(c.role==='subtitles')return {index,host,label:t('subtitles'),detail:c.language||t('languageUnknown'),disabled:true};
  if(c.role==='audio')return {index,host,label:t('audio'),detail:c.language||t('languageUnknown'),recommended:false};
  const quality=c.height?`${c.height}p`:t('qualityUnknown');
  const duration=elapsed(c.duration);
  const rate=c.bandwidth?` · ${(c.bandwidth/1000000).toFixed(1)} Mbps`:'';
  const kind=c.kind==='dash'?'DASH':c.kind==='file'?t('video'):'HLS';
  return {index,host,label:c.height?`${quality} · ${t('video')}`:t('source',{kind,index:index+1}),detail:quality+rate+duration,recommended:false};
 }
 function canonical(candidates){
  if(candidates.length<2)return null;
  const nodes=new Map(candidates.map(c=>[c.url,c])),edges=new Map(candidates.map(c=>[c.url,(c.manifest?.tracks||[]).map(t=>t.url).filter(u=>nodes.has(u))]));
  const indegree=new Map([...nodes.keys()].map(u=>[u,0]));
  for(const children of edges.values())for(const child of new Set(children))indegree.set(child,indegree.get(child)+1);
  const ready=[...nodes.keys()].filter(u=>!indegree.get(u)),roots=[...ready];let visited=0;
  while(ready.length){const u=ready.pop();visited++;for(const child of new Set(edges.get(u)))if(indegree.set(child,indegree.get(child)-1).get(child)===0)ready.push(child);}
  if(visited!==nodes.size||roots.length!==1)return null;
  const root=nodes.get(roots[0]);return root.role==='master'&&!['drm','unknown'].includes(root.manifest?.protection)?root:null;
 }
 function apply(candidates,url,manifest){
  const own=candidates.find(c=>c.url===url);if(!own||!manifest)return;
  if(manifest.role==='master')Object.assign(own,{role:'master',variantCount:manifest.variantCount});
  if(manifest.duration)own.duration=manifest.duration;
  for(const track of manifest.tracks){const child=candidates.find(c=>c.url===track.url);if(child)Object.assign(child,track);}
 }
 // Only a complete VOD playlist supplies timing evidence. Never infer a
 // movie from the longest URL, a filename or an undecided alternative.
 function automatic(candidates,duration){
  if(!candidates.length||candidates.some(c=>['drm','unknown'].includes(c.manifest?.protection)))return null;
  const timed=Number.isFinite(duration)&&duration>=60;
  const tolerance=Math.max(3,Math.min(15,duration*0.01));
  const matches=c=>Number.isFinite(c.duration)&&Math.abs(c.duration-duration)<=tolerance;
  const video=c=>!['audio','subtitles'].includes(c.role);
  const nodes=new Map(candidates.map(c=>[c.url,c]));
  const children=new Set();
  const groups=candidates.map(root=>{
   const group=new Set([root]);
   for(const member of group)for(const track of member.manifest?.tracks||[]){
    const child=nodes.get(track.url);
    if(child){children.add(child);group.add(child);}
   }
   return {root,group};
  }).filter(g=>!children.has(g.root));
  const covered=new Set(),possible=[];
  for(const {root,group} of groups){
   if(!video(root))return null;
   for(const c of group){
    if(covered.has(c))return null;
    covered.add(c);
   }
   const streams=[...group].filter(c=>video(c)&&c.role!=='master');
   if(timed&&streams.length&&streams.every(c=>Number.isFinite(c.duration)&&!matches(c)))continue;
   if(group.size>1&&canonical([...group])!==root)return null;
   possible.push({root,confirmed:streams.some(matches)});
  }
  if(covered.size!==candidates.length||possible.length!==1)return null;
  if(groups.length>1&&!possible[0].confirmed)return null;
  return possible[0].root;
 }
 globalThis.VDPSourceLabels={parse,describe,apply,canonical,automatic,manifestLimit};
})();
