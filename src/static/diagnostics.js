/* Reports contain only bounded, sanitized diagnostic fields. */
let diagnosticsRequest = 0;
async function previewDiagnosticReport(url) {
    const request = ++diagnosticsRequest;
    const el = id => document.getElementById(id);
    const report = el('diagnosticsText');
    el('diagnosticsPanel').open = true;
    el('diagnosticsLoad').disabled = true;
    el('diagnosticsCopy').disabled = true;
    report.hidden = true;
    report.value = '';
    el('diagnosticsStatus').textContent = '';
    try {
        const response = await fetch('/diagnostics',{
            method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(url ? {url} : {})
        });
        const data = await response.json();
        if (request !== diagnosticsRequest) return;
        if (!response.ok || data.status !== 'success') throw new Error();
        report.value = data.text;
        report.hidden = false;
        el('diagnosticsCopy').disabled = false;
        el('diagnosticsStatus').textContent = data.available
            ? appMessage('records_count',{count:data.count}) : appMessage('records_unavailable');
        if (url) report.focus();
    } catch (_) {
        if (request === diagnosticsRequest) el('diagnosticsStatus').textContent = appMessage('records_failed');
    } finally {
        if (request === diagnosticsRequest) el('diagnosticsLoad').disabled = false;
    }
}

function openDiagnosticReport(url) {
    openSettings();
    return previewDiagnosticReport(url);
}

document.addEventListener('DOMContentLoaded',()=>{
    const el=id=>document.getElementById(id);
    el('methodsClear')?.addEventListener('click', async () => {
        try {
            const response = await fetch('/methods/clear', {method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});
            if (!response.ok) throw new Error();
            showToast(appMessage('methods.cleared'));
        } catch (_) { showToast(appMessage('settings_failed'), true); }
    });
    const tr=()=>typeof currentLang!=='undefined' && currentLang==='tr';
    function texts() {
        el('diagnosticsTitle').textContent=tr()?'Sorun giderme kayıtları':'Troubleshooting records';
        el('diagnosticsDescription').textContent=tr()?'En fazla 300 kayıt yedi gün saklanır.':'Up to 300 events are kept for seven days.';
        el('diagnosticsLoad').textContent=tr()?'Kayıtları göster':'Show records';
        el('diagnosticsCopy').textContent=tr()?'Raporu kopyala':'Copy report';
        if(typeof interfaceText==='function') {
            for(const [id,key] of [['diagnosticsTitle','diagTitle'],['diagnosticsDescription','diagDescription'],['diagnosticsLoad','diagShow'],['diagnosticsCopy','diagCopy']])el(id).textContent=interfaceText(key);
            el('diagnosticsDescription').textContent=appMessage('diagnosis.retention');
        }
    }
    el('diagnosticsPanel').addEventListener('toggle',texts);texts();
    el('diagnosticsLoad').addEventListener('click',()=>previewDiagnosticReport());
    el('diagnosticsCopy').addEventListener('click',async()=>{
        if (el('diagnosticsCopy').disabled || el('diagnosticsText').hidden) return;
        try {
            await navigator.clipboard.writeText(el('diagnosticsText').value);
            el('diagnosticsStatus').textContent=appMessage('diagnostic_copied');
        } catch(_) {
            el('diagnosticsText').focus();el('diagnosticsText').select();
            el('diagnosticsStatus').textContent=appMessage('copy_manually');
        }
    });
});
