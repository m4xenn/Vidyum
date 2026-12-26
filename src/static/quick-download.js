let quickCommand = null;
let savedProfiles = [];
let clipboardEnabled = false;
let clipboardCandidate = '';
let previousClipboard = '';
let consumingCommand = false;
let profileRevision = 0;

window.addEventListener('pywebviewready',()=>{
    const api = window.pywebview.api;
    if (!api.arm_queue_action) return;
    const select = document.getElementById('queuePower');
    const dialog = document.getElementById('powerCountdown');
    select.hidden=false;
    let timer;
    function cancel() {
        clearTimeout(timer);
        select.value='';
        dialog.close();
        api.arm_queue_action('');
    }
    dialog.querySelector('button').onclick=cancel;
    dialog.oncancel=cancel;
    async function poll() {
        try {
            const visible = !document.hidden && (typeof addingLinks==='undefined'||!addingLinks) && !duplicateToken && !siteInspection && !companionIntent && !downloadQueue.length;
            const state = await api.poll_queue_action(visible);
            if (!state || state.action !== select.value) return cancel();
            if (state.remaining) {
                dialog.querySelector('p').textContent=appMessage('power.'+state.action)+' · '+state.remaining+' s';
                if (!dialog.open) dialog.showModal();
            }
            timer=setTimeout(poll,500);
        } catch (_) { cancel(); }
    }
    select.onchange=async()=>{
        clearTimeout(timer);
        select.disabled=true;
        try {
            if (await api.arm_queue_action(select.value)) await poll();
            else cancel();
        } finally { select.disabled=false; }
    };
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

function describeProfile() {
    const name = document.getElementById('profileChoice').value;
    const profile = savedProfiles.find(entry=>entry.name===name);
    const summary = document.getElementById('profileSummary');
    summary.hidden = !profile;
    summary.textContent = profile ? [name,profile.format,profile.quality,profile.audio_language,
        profile.embed_subs ? profile.subtitle_language : '',profile.path].filter(Boolean).join(' · ') : '';
}

function loadProfiles(settings) {
    const choice = document.getElementById('profileChoice');
    const selected = choice.value;
    savedProfiles = Array.isArray(settings.profiles) ? settings.profiles : [];
    choice.options.length = 1;
    for (const profile of savedProfiles) choice.add(new Option(profile.name,profile.name));
    choice.value = savedProfiles.some(p=>p.name===selected) ? selected : '';
    clipboardEnabled = settings.clipboard_opt_in === true;
    describeProfile();
}

function idleComposer() {
    return !downloadSubmitting && !duplicateToken && !addingLinks && !downloadQueue.length &&
        !document.getElementById('urlInput').value.trim() && !document.getElementById('scheduledAt').value &&
        !document.getElementById('playlistCheck').checked && !siteInspection && !companionIntent;
}

async function acceptQuickLink(url, download, id) {
    if (!idleComposer()) return;
    const input = document.getElementById('urlInput');
    const revision = profileRevision;
    const profile = document.getElementById('profileChoice').value;
    setWorkspaceView('new');
    input.value = url;
    pastedMetadata.delete(url);
    quickCommand = id ? {id} : null;
    await refreshSourceQuality(true);
    const source = pastedMetadata.get(url)?.data;
    if (revision !== profileRevision || input.value !== url || document.getElementById('profileChoice').value !== profile ||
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
    el('profileChoice').onchange = ()=>{
        profileRevision++;
        clearQuickCommand();
        forgetCompanion();
        if (siteInspection) siteInspection.downloadRequested=false;
        describeProfile();
    };
    el('saveProfile').onclick = async()=>{
        const name = el('profileName').value.trim();
        if (!name) { el('profileName').focus(); return; }
        try {
            const data = await postJSON('/profiles/save',{name,format:el('formatValue').value,
                quality:el('qualityValue').value,embed_subs:el('subCheck').checked,...selectedTracks()});
            if (!data.profile) throw new Error();
            loadProfiles({profiles:[...savedProfiles.filter(p=>p.name!==name),data.profile],clipboard_opt_in:clipboardEnabled});
            el('profileChoice').value=name;
            el('profileChoice').onchange();
        } catch (_) { showToast(appMessage('settings_failed'),true); }
    };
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
        const revision=profileRevision;
        try {
            const {command} = await postJSON('/companion/command',{});
            if (command && revision===profileRevision) await acceptQuickLink(command.url,true,command.id);
        } catch (_) { /* Desktop service may be restarting. */ }
        finally { consumingCommand=false; }
    },2000);
});
