/* Bounded metadata inspection and source-derived quality choices. */
let addingLinks = false;
const pendingInfo = new Map();
function inspectLink(url) {
    if (!pendingInfo.has(url)) {
        const request = fetch('/get-info',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({url})})
            .then(async response=>({response,data:await response.json()}))
            .finally(()=>pendingInfo.delete(url));
        pendingInfo.set(url,request);
    }
    return pendingInfo.get(url);
}
const nextLinks = [];
function pendingCard(url) {
    if(!document.createElement)return;
    const card=document.createElement('div');
    card.className='pending-link';
    card.textContent=libText('Bilgiler alınıyor… ','Loading… ')+new URL(url).hostname;
    document.getElementById('pendingLinks')?.append(card);
    return card;
}
let qualityRequest = 0;
let inspectedQualityURL = null;
let inspectedQualities = [];
let qualityLoadingURL = null;
let inspectionTimer = null;
const pastedMetadata = new Map();
function showSourceDiagnosis(data,url) {
    const panel=document.getElementById('sourceDiagnosis');
    if(!panel || !data.diagnosis) return false;
    showLinkPreview(null);
    const title=document.getElementById('sourceDiagnosisTitle');
    const detail=document.getElementById('sourceDiagnosisDetail');
    title.dataset.message='diagnosis.'+data.diagnosis;
    title.textContent=appMessage(title.dataset.message);
    detail.dataset.message=data.message_key;
    detail.textContent=serverMessage(data);
    const retry=document.getElementById('sourceRetry');
    const open=document.getElementById('sourceOpen');
    const report=document.getElementById('sourceDiagnosticReport');
    const current=()=>!panel.hidden && singleQualityURL()===url;
    if(report) {
        report.textContent=interfaceText('diagShow');
        report.onclick=()=>{ if(current())openDiagnosticReport(url); };
    }
    retry.textContent=appMessage('component.retry');
    retry.onclick=()=>{ if(current() && !qualityLoadingURL) refreshSourceQuality(true); };
    open.textContent=appMessage('diagnosis.open');
    open.hidden=data.error_code==='unsafe_link';
    open.onclick=async()=>{
        if(!current() || open.disabled || open.hidden)return;
        open.disabled=true;
        try {
            const response=await fetch('/source/open',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({url})});
            const result=await response.json();
            if(current() && !response.ok)showToast(serverMessage(result));
        } catch(_) { if(current())showToast(appMessage('diagnosis.open_failed')); }
        finally { open.disabled=false; }
    };
    panel.hidden=false;
    return true;
}
function showLinkPreview(data, message) {
    const diagnosis=document.getElementById('sourceDiagnosis');
    if(diagnosis)diagnosis.hidden=true;
    if(typeof setTrackChoices==='function') setTrackChoices(data);
    if(typeof setDownloadTools==='function') setDownloadTools(data);
    const panel=document.getElementById("linkPreview");
    if(!panel) return;
    panel.hidden=!data && !message;
    const cover=document.getElementById('linkCover');
    if(cover && typeof updateQueueThumbnail==='function'){
        cover.hidden=!data?.thumbnail;
        if(!cover.hidden)updateQueueThumbnail(cover,data.thumbnail);
    }
    document.getElementById("linkPreviewTitle").textContent=data?.title || (message ? localizeUserMessage(message) : "");
    const details=[];
    if(data) {
        if(typeof sourceCertaintyText==='function')details.push(sourceCertaintyText(data));
        if(data.source_available_bytes && data.source_declared_bytes)details.push(formatBytes(data.source_available_bytes)+' / '+formatBytes(data.source_declared_bytes));
        if(data.content_scope==='preview' && typeof previewScopeText==='function') details.push(previewScopeText());
        if(data.duration) details.push(Math.floor(data.duration/60)+":"+String(Math.floor(data.duration%60)).padStart(2,"0"));
        const choices=data.video_qualities || [];
        if(choices.length) details.push(choices[0].label);
        details.push(data.total_bytes ? "≈ "+formatBytes(data.total_bytes) : typeof downloadToolText==='function'?downloadToolText(15):"Dosya boyutu kaynak tarafından belirtilmiyor");
    }
    document.getElementById("linkPreviewMeta").textContent=details.join(" · ");
}
function scheduleLinkInspection(event) {
    resizeLinkInput(); clearTimeout(inspectionTimer);
    if(typeof cancelSiteInspection === "function") cancelSiteInspection();
    ++qualityRequest; qualityLoadingURL=null;
    inspectedQualityURL=null; inspectedQualities=[];
    updateQualityMenu(document.getElementById("formatValue").value);
    showLinkPreview(null);
    updateDownloadButtonText();
    // A complete paste can start resolving immediately. Typing stays debounced.
    const delay=event?.inputType==='insertFromPaste' && singleQualityURL()?60:550;
    inspectionTimer=setTimeout(()=>refreshSourceQuality(),delay);
}
function splitLinks(text) {
    const urls=[], invalid=[], seen=new Set(); let duplicates=0;
    for (const token of text.trim().split(/\s+/).filter(Boolean)) {
        try {
            const parsed=new URL(token);
            if(!['https:','http:'].includes(parsed.protocol) || !parsed.hostname) throw new Error();
            parsed.hash=''; const url=parsed.href;
            if(seen.has(url)) { duplicates++; continue; }
            seen.add(url); urls.push(url);
        } catch(_) { invalid.push(token); }
    }
    return {urls,invalid,duplicates};
}
function resizeLinkInput() {
    const input=document.getElementById('urlInput');
    input.style.height='48px'; input.style.height=Math.min(136,Math.max(48,input.scrollHeight))+'px';
}
async function addLinksToQueue() {
    const input=document.getElementById('urlInput'), button=document.getElementById('addBtn');
    const report=document.getElementById('bulkStatus');
    if(addingLinks) {
        const text=input.value.trim();
        if(text && nextLinks.length<500) {
            nextLinks.push(text);
            input.value='';
            report.textContent=typeof libText==='function'?libText('İnceleme sırasına eklendi','Queued for inspection'):'Queued for inspection';
        }
        return;
    }
    const parsed=splitLinks(input.value);
    if(!input.value.trim()) { showToast(translations[currentLang].tErrLink,true); return; }
    if(parsed.urls.length+parsed.invalid.length>500 || downloadQueue.length+parsed.urls.length>500) {
        report.textContent='Bir seferde ve bekleyen bağlantı kuyruğunda en fazla 500 bağlantı desteklenir.'; return;
    }
    let skipped=parsed.duplicates, added=0, checked=0, cursor=0;
    const failures=parsed.invalid.slice();
    const known=new Set(downloadQueue);
    const candidates=parsed.urls.filter(url=>{
        if(known.has(url)||activeQueueURLs.has(url)) { skipped++; return false; }
        return true;
    });
    const singleAdd=candidates.length===1 && !parsed.invalid.length && parsed.urls.length===1 && singleQualityURL()===candidates[0];
    if(singleAdd && inspectionTimer!==null){clearTimeout(inspectionTimer);inspectionTimer=null;}
    if(singleAdd && typeof rememberCompanionIntent==='function' && rememberCompanionIntent())return;
    let setupCandidate=null;
    if(singleAdd && !downloadQueue.length && qualityLoadingURL===candidates[0]){
        ++qualityRequest;
        qualityLoadingURL=null;
    }
    if(singleAdd && typeof siteInspection!=='undefined' && siteInspection?.url===candidates[0] && siteInspection.data.watch_verification){
        siteInspection.addRequested=true;
        watchSiteInspection(siteInspection.token,siteInspection.url);
        report.textContent=serverMessage(siteInspection.data);
        return;
    }
    addingLinks=true;
    const cards=new Map();
    for(const url of candidates){
        const cached=pastedMetadata.get(url);
        if(!cached || Date.now()-cached.at>=600000)cards.set(url,pendingCard(url));
    }
    const order=new Map(candidates.map((url,i)=>[url,i]));
    const arrived=new Set();
    input.value='';
    button.classList.add('loading');
    updateDownloadButtonText();
    document.getElementById('addIcon').className='fa-solid fa-circle-notch';
    try {
        report.textContent=`Bağlantılar inceleniyor: 0 / ${candidates.length}`;
        async function inspect() {
            while(cursor<candidates.length) {
                const url=candidates[cursor++];
                try {
                    const cached=pastedMetadata.get(url);
                    const {response,data}=cached && Date.now()-cached.at<600000 ? {data:cached.data} : await inspectLink(url);
                    if(singleAdd && data.companion_candidate)setupCandidate=data;
                    if(data.status==='interaction_required' && typeof showSiteInspection==='function'){
                        if(singleAdd && !input.value)input.value=url;
                        showSiteInspection(data,url,singleAdd && data.watch_verification && input.value===url);
                    }
                    if((response && !response.ok) || data.status!=='success') throw new Error(serverMessage(data));
                    if(known.has(data.url)||arrived.has(data.url)||activeQueueURLs.has(data.url)) skipped++;
                    else {
                        arrived.add(data.url);
                        downloadQueue.push(data.url); draftItems.set(data.url,data);
                        renderQueueItem(data.url,data.title,data.thumbnail,data); added++;
                    }
                } catch(_) { failures.push(url); }
                cards.get(url)?.remove();
                checked++; report.textContent=`Bağlantılar inceleniyor: ${checked} / ${candidates.length}`;
            }
        }
        await Promise.all(Array.from({length:Math.min(3,candidates.length)},()=>inspect()));
        downloadQueue.sort((a,b)=>(order.get(a)??-1)-(order.get(b)??-1));
        if(typeof syncDraftOrder==='function')syncDraftOrder();
        await saveDraftQueue();
        if(typeof checkCopies==='function')void checkCopies([...arrived]);
        input.value=[...new Set([...failures,input.value].filter(Boolean))].join('\n');
        report.textContent=`${added} eklendi${skipped ? ' · '+skipped+' tekrar atlandı' : ''}${failures.length ? ' · '+failures.length+' bağlantı eklenemedi; girişte bırakıldı.' : ''}`;
        if(setupCandidate && input.value===failures[0] && typeof offerCompanion==='function'){
            if(setupCandidate.status==='error')showSourceDiagnosis(setupCandidate,failures[0]);
            if(await offerCompanion(setupCandidate,failures[0],true))report.textContent='';
            return;
        }
        if(singleAdd && typeof siteInspection!=='undefined' && siteInspection?.addRequested && siteInspection.url===failures[0]){
            report.textContent=serverMessage(siteInspection.data);
        } else await refreshSourceQuality();
    } finally {
        addingLinks=false; input.disabled=false; button.disabled=false; button.classList.remove('loading');
        updateDownloadButtonText();
        document.getElementById('addIcon').className='fa-solid fa-plus'; resizeLinkInput(); input.focus();
        if(nextLinks.length) {
            const held=input.value;
            input.value=nextLinks.splice(0).join('\n');
            const work=addLinksToQueue();
            input.value=[held,input.value].filter(Boolean).join('\n');
            await work;
        }
    }
}
function singleQualityURL() {
    if(document.getElementById('playlistCheck').checked) return null;
    const parsed=splitLinks(document.getElementById('urlInput').value);
    if(parsed.invalid.length || parsed.urls.length>1) return null;
    const urls=[...new Set([...downloadQueue,...parsed.urls])];
    if(urls.length!==1) return null;
    const url=urls[0];
    return draftItems.get(url)?.is_playlist ? null : url;
}
function getVideoQualityOptions() {
    const label=typeof interfaceText==='function'?interfaceText('qualityAuto'):currentLang==='tr' ? 'Otomatik · En yüksek kalite' : 'Auto · Highest quality';
    const choices = singleQualityURL()===inspectedQualityURL ? inspectedQualities : [];
    return [{value:'max',label}, ...choices.map(choice=>{
        const language=document.getElementById('audioLanguage')?.value;
        const audio=choice.language_sizes?.[language];
        if(audio?.total_bytes) choice={...choice,...audio,temporary_bytes:2*audio.total_bytes};
        const size = choice.total_bytes ? ' · ' + (choice.estimated === false ? '' : '≈ ') + formatBytes(choice.total_bytes) : '';
        const reasons = [];
        if (choice.compatible) reasons.push(appMessage('quality.compatible'));
        if (choice.balanced) reasons.push(appMessage('quality.balanced'));
        return {...choice, label:[choice.label + size,...reasons].join(' · ')};
    })];
}
function updateQualityHint(message) {
    const hint=document.getElementById('qualityHint');
    if(!hint) return;
    const single=singleQualityURL();
    if(!message && typeof interfaceText==='function') {
        hint.textContent=interfaceText(document.getElementById('formatValue').value==='audio'?'qualityAudio':!single?'qualityVideo':inspectedQualities.length?'qualitySource':'qualityFallback');
        return;
    }
    hint.textContent=(message ? localizeUserMessage(message) : '') || (document.getElementById('formatValue').value==='audio'
        ? 'Ses, seçtiğin çıktı formatına dönüştürülür.'
        : !single ? 'Her video kendi kaynağındaki en yüksek kalitede indirilir.'
        : inspectedQualities.length ? 'Bu videonun sunduğu çözünürlük ve FPS seçenekleri.'
        : 'Kaynak ayrıntılı kalite listesi vermiyor. En iyi kalite otomatik seçilir.');
}
async function refreshSourceQuality(force=false,inspectionId=null,resumeIntent=null) {
    if(typeof forgetCompanion==='function')forgetCompanion();
    const url=singleQualityURL();
    if(inspectionId && (!url || siteInspection?.token!==inspectionId || siteInspection.url!==url || qualityLoadingURL))return;
    if(!force && url && qualityLoadingURL===url) return;
    const request=++qualityRequest;
    qualityLoadingURL=null;
    if(!inspectionId){inspectedQualityURL=url; inspectedQualities=[];}
    if(!url) { showLinkPreview(null); updateQualityMenu(document.getElementById('formatValue').value); updateQualityHint(); return; }
    const entry=pastedMetadata.get(url);
    const cached=draftItems.get(url) || (entry && Date.now()-entry.at<600000 ? entry.data : null);
    if(!force && Array.isArray(cached?.video_qualities)) {
        showLinkPreview(cached); inspectedQualities=cached.video_qualities; updateQualityMenu(document.getElementById('formatValue').value); updateQualityHint(); return;
    }
    if(!inspectionId){
        showLinkPreview(null,'Video bilgileri okunuyor…');
        updateQualityHint('Kaynağın kalite seçenekleri inceleniyor...');
    }
    qualityLoadingURL=url;
    const stopProgress=typeof watchSourceProgress==='function'?watchSourceProgress(url):()=>{};
    try {
        let response,data;
        try {
            if(inspectionId){
                response=await fetch('/get-info',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({url,inspection_id:inspectionId})});
                data=await response.json();
            } else ({response,data}=await inspectLink(url));
        } catch(_) {
            // This request targets Vidyum's local service. It cannot establish
            // that the user's internet connection or the media site is down.
            response={ok:false};
            data={status:'error',diagnosis:'app',message_key:'error.local_service'};
        }
        if(request!==qualityRequest || url!==singleQualityURL() || (inspectionId && siteInspection?.token!==inspectionId)) {
            if(data.inspection_id && typeof dismissSiteInspection==='function') dismissSiteInspection(data.inspection_id);
            return;
        }
        if(!resumeIntent && data.companion_candidate && typeof offerCompanion==='function'){
            await offerCompanion(data,url);
            if(request!==qualityRequest || url!==singleQualityURL())return;
        }
        if(inspectionId && data.status==='waiting')return;
        if(inspectionId && data.status==='closed'){
            clearSiteInspection();
            showLinkPreview(null);
            updateQualityHint();
            return;
        }
        if(inspectionId && data.status==='error')clearSiteInspection();
        if(data.status==='interaction_required' && typeof showSiteInspection==='function') showSiteInspection(data,url);
        if(data.status==='error' && showSourceDiagnosis(data,url)){
            inspectedQualities=[];
            updateQualityMenu(document.getElementById('formatValue').value);
            updateQualityHint();
            return;
        }
        if(!response.ok || data.status!=='success') throw new Error(serverMessage(data) || 'Kalite bilgisi alınamadı.');
        const intent=inspectionId?siteInspection:resumeIntent;
        const finishAdd=intent?.addRequested && data.url===url && !addingLinks;
        const finishDownload=finishAdd && intent.downloadRequested && !data.is_playlist &&
            !data.is_live && data.content_scope!=='preview' && !downloadQueue.length;
        if(typeof clearSiteInspection==='function') clearSiteInspection();
        pastedMetadata.set(url,{data,at:Date.now()});
        if(pastedMetadata.size>20) pastedMetadata.delete(pastedMetadata.keys().next().value);
        if(downloadQueue.includes(url)) draftItems.set(url,{...cached,...data});
        showLinkPreview(data); inspectedQualityURL=url; inspectedQualities=data.video_qualities || [];
        if(data.is_playlist) inspectedQualityURL=null;
        updateQualityMenu(document.getElementById('formatValue').value); updateQualityHint();
        if(finishAdd){
            qualityLoadingURL=null;
            await addLinksToQueue();
            if(finishDownload && downloadQueue.length===1 && downloadQueue[0]===url &&
               singleQualityURL()===url && !activeQueueURLs.has(url) && !document.getElementById('urlInput').value.trim())
                await startDownload();
        }
    } catch(error) {
        if(request===qualityRequest) { showLinkPreview(null,error.message); inspectedQualities=[]; updateQualityMenu(document.getElementById('formatValue').value); updateQualityHint(error.message); }
    } finally { stopProgress(); if(request===qualityRequest) qualityLoadingURL=null; }
}
document.addEventListener('DOMContentLoaded',()=>{
    document.getElementById('urlInput').addEventListener('input',scheduleLinkInspection);
    document.getElementById('settingSpeed').addEventListener('input',updateSpeedLimitInput);
    document.getElementById('playlistCheck').addEventListener('change',()=>refreshSourceQuality());
    document.getElementById('formatSelectDiv').addEventListener('click',()=>updateQualityHint());
    new MutationObserver(()=>{ if(!addingLinks) refreshSourceQuality(); }).observe(document.getElementById('queueContainer'),{childList:true});
    updateQualityHint();
    updateDownloadButtonText();
});
