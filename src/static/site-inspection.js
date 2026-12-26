/* Interaction is requested only when background inspection needs the user. */
let siteInspection = null;
let siteInspectionWatch = null;
function stopSiteInspectionWatch() {
    if(siteInspectionWatch) clearTimeout(siteInspectionWatch.timer);
    siteInspectionWatch=null;
}
function watchSiteInspection(token,url) {
    if(siteInspectionWatch?.token===token && siteInspectionWatch.url===url) return;
    stopSiteInspectionWatch();
    const watch={token,url,expires:Date.now()+120000,timer:null};
    siteInspectionWatch=watch;
    const check=async()=>{
        if(siteInspectionWatch!==watch || siteInspection?.token!==token) return;
        if(Date.now()>=watch.expires || (typeof singleQualityURL==='function' && singleQualityURL()!==url)) {
            stopSiteInspectionWatch(); return;
        }
        if((typeof qualityLoadingURL==='undefined' || !qualityLoadingURL) &&
           (typeof addingLinks==='undefined'||!addingLinks)) await refreshSourceQuality(true,token);
        if(siteInspectionWatch===watch) watch.timer=setTimeout(check,4000);
    };
    watch.timer=setTimeout(check,4000);
}
function updateSiteInspectionTexts() {
    document.getElementById('siteInspectionShow').textContent=appMessage('show_browser');
    document.getElementById('siteInspectionRetry').textContent=appMessage('component.retry');
    document.getElementById('siteInspectionCancel').textContent=appMessage('cancel');
    if(siteInspection?.data)document.getElementById('siteInspectionMessage').textContent=serverMessage(siteInspection.data);

}
function dismissSiteInspection(token) {
    return fetch('/site-inspection/cancel',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({inspection_id:token})}).catch(()=>{});
}
function clearSiteInspection() {
    stopSiteInspectionWatch();
    siteInspection=null;
    document.getElementById('siteInspection').hidden=true;
}
function cancelSiteInspection() {
    if(siteInspection) {
        if(typeof qualityRequest!=='undefined' && qualityLoadingURL===siteInspection.url) {
            ++qualityRequest;
            qualityLoadingURL=null;
        }
        dismissSiteInspection(siteInspection.token);
    }
    clearSiteInspection();
}
function showSiteInspection(data,url,addRequested=false) {
    if(siteInspection && siteInspection.token!==data.inspection_id) stopSiteInspectionWatch();
    const continuing=siteInspection?.token===data.inspection_id && siteInspection.url===url;
    siteInspection={token:data.inspection_id,url,data,addRequested:addRequested || (continuing && siteInspection.addRequested),
        downloadRequested:continuing && siteInspection.downloadRequested};
    document.getElementById('siteInspectionMessage').textContent=serverMessage(data);
    document.getElementById('siteInspection').hidden=false;
    if(data.watch_verification && typeof singleQualityURL==='function' && singleQualityURL()===url)
        watchSiteInspection(data.inspection_id,url);
}
document.addEventListener('DOMContentLoaded',()=>{
    updateSiteInspectionTexts();
    document.getElementById('siteInspectionShow').addEventListener('click',async()=>{
        if(!siteInspection)return;
        const inspection=siteInspection;
        try {
            const response=await fetch('/site-inspection/show',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({inspection_id:siteInspection.token})});
            const data=await response.json();
            if(!response.ok || data.status!=='success') throw new Error(serverMessage(data));
            if(siteInspection===inspection) watchSiteInspection(inspection.token,inspection.url);
        } catch(error) {document.getElementById('siteInspectionMessage').textContent=error.message || 'Tarayıcı açılamadı.';}
    });
    document.getElementById('siteInspectionRetry').addEventListener('click',()=>{
        if(siteInspection && (typeof qualityLoadingURL==='undefined'||!qualityLoadingURL))
            return refreshSourceQuality(true,siteInspection.token);
    });
    document.getElementById('siteInspectionCancel').addEventListener('click',cancelSiteInspection);
});
