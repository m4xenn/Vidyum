let companionState=null,companionCopy={},companionBusy=false,companionNotice='';
const deferredCompanionInfo=new Set();
let companionInfoKey='',companionRevision=0;
function renderCompanionHealth(s){
 const byId=id=>document.getElementById(id);
 const panel=byId('companionHealth'),info=byId('companionInfo');
 if(!panel || !info || !s)return;
 const issue=s.issue || (s.needs_update?'reload':'');
 const live=(s.live_versions||[]).join(', ');
 const known=!!(issue||live||s.prepared||s.browsers.some(b=>b.registered));
 panel.hidden=!s.extension_version;
 byId('companionBundled').textContent=s.extension_version||'—';
 byId('companionDisk').textContent=s.disk_version||'—';
 byId('companionRunning').textContent=live||companionText('noReply');
 const advice=issue?companionText(issue):s.connected?'':companionText(known?'offline':'manual');
 if(byId('companionAdvice').textContent!==advice)byId('companionAdvice').textContent=advice;
 byId('companionAdvice').hidden=!advice;
 byId('companionRepair').hidden=!s.can_repair;
 byId('companionRepair').disabled=companionBusy||!s.can_repair;
 companionInfoKey=[issue,s.extension_version,s.disk_version,live].join('|');
 info.hidden=!issue||deferredCompanionInfo.has(companionInfoKey)||!!companionIntent;
 const message=[live?companionText('running')+' '+live:'',companionText('bundled')+' '+s.extension_version,
  issue==='reload'?companionText('update'):advice].filter(Boolean).join(' · ');
 if(byId('companionInfoText').textContent!==message)byId('companionInfoText').textContent=message;
}
function companionText(key){const lang=typeof currentLang==='string'?currentLang:'en';return (companionCopy[lang]||companionCopy.en||{})[key]||'';}
function updateCompanionTexts(){
 document.querySelectorAll('[data-companion]').forEach(e=>e.textContent=companionText(e.dataset.companion));
 document.querySelectorAll('[data-companion-step]').forEach(e=>e.textContent=(companionText('steps')||[])[Number(e.dataset.companionStep)]||'');
 renderCompanionState();
}
function renderCompanionState(){
 const s=companionState,browser=document.getElementById('companionBrowser'),consent=document.getElementById('companionConsent');
 if(!browser||!consent)return;
 const entry=s?.browsers.find(b=>b.id===browser.value);
 document.getElementById('companionPrepare').disabled=companionBusy||!consent.checked||!entry?.installed||!s?.package_ready||['newer','unmanaged'].includes(s?.disk_state);
 document.getElementById('companionOpen').disabled=companionBusy||!entry?.installed||!s?.prepared;
 for(const id of ['companionCopy','companionFolder'])document.getElementById(id).disabled=companionBusy||!s?.prepared;
 browser.disabled=companionBusy;consent.disabled=companionBusy;document.getElementById('companionCheck').disabled=companionBusy;
 document.getElementById('companionFolderPath').value=s?.prepared?s.folder:'';
 renderCompanionHealth(s);
 const status=s?.issue?'':s?.connected?'connected':s?.needs_update?'update':!s?.package_ready?'missing':entry?.registered?'noReply':'waiting';
 for(const [id,key] of [['companionBadge',s?.issue?'infoTitle':s?.connected?'connected':'waiting'],['companionSetupStatus',companionNotice||status]]){
  const field=document.getElementById(id),text=companionText(key);
  if(field.textContent!==text)field.textContent=text;
 }
 const checks=document.getElementById('companionChecks');
 if(checks && s && typeof appMessage==='function'){
  checks.textContent=[['files',s.disk_state?s.disk_state==='current':s.prepared],['bridge',entry?.registered],['response',s.connected]]
   .map(([key,ready])=>(ready?'✓ ':'— ')+appMessage('checks.'+key)).join(' · ');
 }
}
// A setup request belongs to one input and one user action, never to a saved queue.
let companionIntent=null, companionPoll=null, browserChosen=false;
function validCompanionIntent(intent){
 return intent && intent===companionIntent && !downloadQueue.length &&
        !activeQueueURLs.has(intent.url) && singleQualityURL()===intent.url;
}
function forgetCompanion(){
 companionIntent=null;
 const prepare=document.getElementById('companionPrepare');
 prepare.dataset.companion='prepare';
 prepare.textContent=companionText('prepare');
 document.getElementById('companionOffer').hidden=true;
 document.getElementById('companionPending').hidden=true;
}
function rememberCompanionIntent(download=false){
 if(!validCompanionIntent(companionIntent))return false;
 companionIntent.addRequested=true;
 if(download)companionIntent.downloadRequested=true;
 return true;
}
async function offerCompanion(data,url,addRequested=false){
 if(!data.companion_candidate || downloadQueue.length || singleQualityURL()!==url)return false;
 const request=qualityRequest;
 const state=await refreshCompanion();
 if(request!==qualityRequest || !state?.package_ready || state.connected || !state.browsers.some(b=>b.installed)
    || downloadQueue.length || singleQualityURL()!==url || activeQueueURLs.has(url))return false;
 const reconnect=state.needs_update || (state.prepared && state.browsers.some(b=>b.installed && b.registered));
 document.getElementById('companionSkip').dataset.companion='skip';
 document.getElementById('companionSkip').textContent=companionText('skip');
 companionIntent={url,addRequested,token:data.inspection_id,accepted:false};
 renderCompanionHealth(state);
 const accept=document.getElementById('companionAccept');
 accept.dataset.companion=reconnect?'check':'install';
 accept.textContent=companionText(accept.dataset.companion);
 document.getElementById('companionOffer').hidden=false;
 return true;
}
function acceptCompanion(){
 const intent=companionIntent;
 if(!validCompanionIntent(intent))return forgetCompanion();
 intent.accepted=true;
 document.getElementById('companionPrepare').dataset.companion='guided';
 document.getElementById('companionPending').hidden=false;
 document.getElementById('companionSkip').dataset.companion='stop';
 updateCompanionTexts();
 openSettings();
 const panel=document.getElementById('companionPanel');
 panel.open=true;
 panel.scrollIntoView({block:'start'});
 refreshCompanion();
}
async function continueCompanion(){
 const intent=companionIntent;
 if(!intent?.accepted || intent.resuming || companionBusy || addingLinks || qualityLoadingURL)return;
 if(!validCompanionIntent(intent))return forgetCompanion();
 intent.resuming=true;
 if(intent.token && siteInspection?.token===intent.token){
  clearSiteInspection();
  await dismissSiteInspection(intent.token);
 }
 if(!validCompanionIntent(intent)){
  if(intent===companionIntent)forgetCompanion();
  return;
 }
 forgetCompanion();
 if(document.querySelector('.workspace-content').dataset.view==='settings')closeSettings();
 document.getElementById('bulkStatus').textContent='';
 await refreshSourceQuality(true,null,intent);
}
function refreshCompanion(){
 if(!companionPoll)companionPoll=readCompanionState().finally(()=>{companionPoll=null;});
 return companionPoll;
}
async function readCompanionState(){
 const revision=companionRevision;
 try{
  const r=await fetch('/browser-companion/status',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'}),s=await r.json();
  if(!r.ok||s.status!=='success')throw Error(s.code||'setup_failed');
  if(revision!==companionRevision||companionBusy)return companionState;
  companionState=s;
  const select=document.getElementById('companionBrowser');
  for(const option of select.options)option.disabled=!s.browsers.find(b=>b.id===option.value)?.installed;
  const registered=s.browsers.find(b=>b.installed && b.registered);
  if(!browserChosen && registered)select.value=registered.id;
  if(select.selectedOptions[0]?.disabled){const available=[...select.options].find(o=>!o.disabled);if(available)select.value=available.value;}
  if(!s.issue && (s.connected||companionNotice==='failed'||companionNotice==='inUse'))companionNotice='';
  renderCompanionState();
  if(s.connected && companionIntent?.accepted)void continueCompanion();
  return s;
 }catch{if(revision===companionRevision&&!companionBusy){
  companionNotice='failed';
  if(companionState)companionState={...companionState,connected:false,live_versions:[],needs_update:false,can_repair:false,issue:''};
  renderCompanionState();
 }}
}
async function companionAction(action){
 if(companionBusy)return;
 const intent=companionIntent;
 let openAfterPrepare=false;
 companionRevision++;
 companionBusy=true;companionNotice='';renderCompanionState();
 try{
  const r=await fetch('/browser-companion/action',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action,browser:document.getElementById('companionBrowser').value,consent:document.getElementById('companionConsent').checked})});
  const s=await r.json();if(!r.ok||s.status!=='success')throw Error(s.code||'setup_failed');companionState=s;
  if(action==='prepare' && intent?.accepted && validCompanionIntent(intent) && !s.connected){
   // Keep the selected browser locked until the copy attempt completes.
   // Restricted webviews still have the read-only path and copy button.
   try{await navigator.clipboard.writeText(s.folder);}catch{}
   openAfterPrepare=validCompanionIntent(intent) && !companionState.connected;
  }
 }catch(e){companionNotice=({consent_required:'consentError',browser_missing:'browserError',package_incomplete:'missing',
  busy:'inUse',manual_setup:'manual',manifest_conflict:'manual',repair_failed:'failed'})[e.message]||'failed';}
 finally{companionBusy=false;renderCompanionState();}
 if(openAfterPrepare)await companionAction('browser');
 else if(companionState?.connected)void continueCompanion();
}
document.addEventListener('DOMContentLoaded',async()=>{
 try{const r=await fetch('/static/companion-locales.json');companionCopy=await r.json();}catch{}
 updateCompanionTexts();
 document.getElementById('companionAccept').onclick=acceptCompanion;
 document.getElementById('companionLater').onclick=()=>{
  deferredCompanionInfo.add(companionInfoKey);
  document.getElementById('companionInfo').hidden=true;
 };
 document.getElementById('companionReview').onclick=()=>{
  openSettings();
  const panel=document.getElementById('companionPanel');
  panel.open=true;
  panel.querySelector('summary').focus();
  panel.scrollIntoView({block:'start'});
 };
 document.getElementById('companionRepair').onclick=()=>companionAction('repair');
 for(const id of ['companionCancel','companionSkip','siteInspectionCancel','siteInspectionShow','siteInspectionRetry'])
  document.getElementById(id).addEventListener('click',forgetCompanion);
 for(const [id,event] of [['urlInput','input'],['playlistCheck','change']])
  document.getElementById(id).addEventListener(event,forgetCompanion);
 setInterval(()=>{if(companionIntent?.accepted&&!companionBusy)refreshCompanion();},2000);
 if(typeof updateHelpTexts==='function')updateHelpTexts();
 document.getElementById('companionConsent').addEventListener('change',renderCompanionState);
 document.getElementById('companionBrowser').addEventListener('change',()=>{browserChosen=true;companionNotice='';renderCompanionState();});
 for(const [id,action] of [['companionPrepare','prepare'],['companionOpen','browser'],['companionFolder','folder']])document.getElementById(id).addEventListener('click',()=>companionAction(action));
 document.getElementById('companionCheck').addEventListener('click',async()=>{companionNotice='';await refreshCompanion();});
 document.getElementById('companionCopy').addEventListener('click',async()=>{
  const field=document.getElementById('companionFolderPath');
  try{await navigator.clipboard.writeText(field.value);companionNotice='copied';}catch{field.focus();field.select();document.execCommand('copy');companionNotice='copied';}renderCompanionState();
 });
 document.getElementById('companionPanel').addEventListener('toggle',()=>{if(document.getElementById('companionPanel').open)refreshCompanion();});
 await refreshCompanion();
 setInterval(()=>{if(!companionIntent?.accepted&&!document.hidden&&!companionBusy)refreshCompanion();},5000);
});
