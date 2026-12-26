let quickCommand = null;
let clipboardEnabled = false;
let clipboardCandidate = '';
let previousClipboard = '';
let consumingCommand = false;
let optionRevision = 0;

window.addEventListener('pywebviewready',()=>{
    const api = window.pywebview.api;
    if (!api.arm_queue_action) return;
    const select = document.getElementById('queuePower');
    const dialog = document.getElementById('powerCountdown');
    document.getElementById('powerField').hidden=false;
    let timer, revision=0;
    function cancel() {
        revision++;
        pendingPower=false;
        clearTimeout(timer);
        select.value='';
        updateAdvancedCount();
        dialog.close();
        api.arm_queue_action('').catch(()=>{});
    }
    dialog.querySelector('button').onclick=cancel;
    dialog.oncancel=cancel;
    async function poll(expected) {
        try {
            const visible = !document.hidden && (typeof addingLinks==='undefined'||!addingLinks) && !duplicateToken && !siteInspection && !companionIntent && !downloadQueue.length;
            const state = await api.poll_queue_action(visible);
            if (expected!==revision) return;
            if (!state || state.action !== select.value) return cancel();
            if (state.remaining) {
                dialog.querySelector('p').textContent=appMessage('power.'+state.action)+' · '+state.remaining+' s';
                if (!dialog.open) dialog.showModal();
            }
            timer=setTimeout(()=>poll(expected),500);
        } catch (_) { if(expected===revision) cancel(); }
    }
    async function arm(){
        const expected=++revision;
        pendingPower=false;
        clearTimeout(timer);
        select.disabled=true;
        try {
            if (await api.arm_queue_action(select.value)) await poll(expected);
            else cancel();
        } catch (_) { cancel(); }
        finally { select.disabled=false; updateAdvancedCount(); }
    }
    select.onchange=()=>{
        if(!select.value) return cancel();
        // A new download must be accepted before Windows can confirm its queue.
        if(!activeQueueURLs.size || downloadQueue.length || document.getElementById('urlInput').value.trim()){
            revision++;
            clearTimeout(timer);
            if(timer) api.arm_queue_action('').catch(()=>{});
            pendingPower=true;
            updateAdvancedCount();
            return;
        }
        return arm();
    };
    armPendingPower=arm;
});

function clearQuickCommand() {
    quickCommand = null;
}

function quickCommandId(payload) {
    const key = JSON.stringify(payload);
    if (!quickCommand || quickCommand.key && quickCommand.key !== key) {
        const bytes = crypto.getRandomValues(new Uint8Array(16));
        quickCommand = {id:Array.from(bytes,n=>n.toString(16).padStart(2,'0')).join('')};
    }
    quickCommand.key = key;
    return quickCommand.id;
}

let pendingPower=false;
let armPendingPower;
function updateAdvancedCount(){
    const el=id=>document.getElementById(id);
    const count=[el('playlistCheck').checked,el('subCheck').checked,el('scheduledAt').value,el('queuePower').value].filter(Boolean).length;
    el('advancedCount').textContent=String(count);
    el('advancedCount').hidden=!count;
}

function finishAdvancedSubmission(status){
    if(pendingPower){
        if(status==='success') armPendingPower();
        else {
            pendingPower=false;
            document.getElementById('queuePower').value='';
        }
    }
    updateAdvancedCount();
}

function loadQuickSettings(settings){
    clipboardEnabled = settings.clipboard_opt_in === true;
}

function idleComposer() {
    return !pendingPower && !downloadSubmitting && !duplicateToken && !addingLinks && !downloadQueue.length &&
        !document.getElementById('urlInput').value.trim() && !document.getElementById('scheduledAt').value &&
        !document.getElementById('playlistCheck').checked && !siteInspection && !companionIntent;
}

async function acceptQuickLink(url, download, id) {
    if (!idleComposer()) return;
    const input = document.getElementById('urlInput');
    const revision = optionRevision;
    setWorkspaceView('new');
    input.value = url;
    pastedMetadata.delete(url);
    quickCommand = id ? {id} : null;
    await refreshSourceQuality(true);
    const source = pastedMetadata.get(url)?.data;
    if (revision !== optionRevision || input.value !== url ||
        !download || !source || source.is_live || source.is_playlist || source.content_scope==='preview' || source.source_status==='partial' ||
        siteInspection || companionIntent || downloadQueue.length) return;
    await startDownload();
}

async function clipboardKey(value) {
    const digest = await crypto.subtle.digest('SHA-256',new TextEncoder().encode(value));
    return new Uint8Array(digest).join('.');
}

async function inspectClipboard() {
    if (!clipboardEnabled || !document.hasFocus() || !idleComposer()) return;
    try {
        clipboardCandidate = '';
        document.getElementById('clipboardPrompt').hidden = true;
        const value = (await navigator.clipboard.readText()).trim();
        if (!clipboardEnabled || !idleComposer() || !/^https?:\/\/[^\s]{1,2048}$/i.test(value)) return;
        const url = new URL(value);
        if (url.username || url.password || url.hash || !url.hostname.includes('.') ||
            /token|password|signature|auth|secret|session|key|sig=/i.test(url.search)) return;
        const key = await clipboardKey(value);
        if (!clipboardEnabled || previousClipboard === key) return;
        previousClipboard = key;
        clipboardCandidate = key;
        document.getElementById('clipboardPrompt').hidden = false;
    } catch (_) { /* Clipboard permission is optional. */ }
}

document.addEventListener('DOMContentLoaded',()=>{
    const el = id=>document.getElementById(id);
    el('advancedOptions').onchange = ()=>{
        optionRevision++;
        clearQuickCommand();
        updateAdvancedCount();
    };
    updateAdvancedCount();
    for (const button of ['clipDownload','clipOptions','clipDismiss']) {
        el(button).onclick = async()=>{
            const key = clipboardCandidate;
            clipboardCandidate = '';
            el('clipboardPrompt').hidden=true;
            if (!key || button==='clipDismiss' || !clipboardEnabled) return;
            try {
                const link = (await navigator.clipboard.readText()).trim();
                if (await clipboardKey(link) === key && clipboardEnabled) {
                    await acceptQuickLink(link,button==='clipDownload');
                }
            } catch (_) { showToast(appMessage('generic'), true); }
        };
    }
    window.addEventListener('focus',inspectClipboard);
    setInterval(async()=>{
        if (consumingCommand || !idleComposer()) return;
        consumingCommand=true;
        const revision=optionRevision;
        try {
            const {command} = await postJSON('/companion/command',{});
            if (command && revision===optionRevision) await acceptQuickLink(command.url,true,command.id);
        } catch (_) { /* Desktop service may be restarting. */ }
        finally { consumingCommand=false; }
    },2000);
});
