'use strict';
function libText(tr,en){
    if(currentLang==='tr')return tr;
    const i=libraryLocales.en.indexOf(en.trim());
    const text=libraryLocales[currentLang]?.[i];
    return text?en.replace(en.trim(),text):en;
}
const libNode=id=>document.getElementById(id);
let batchItems=[];
function batchProgress(data){
    batchItems=data.items||[];
    const ids=batchItems.filter(item=>item.can_retry).map(item=>item.id);
    const button=libNode('batchRetry');
    button.hidden=!ids.length;
    const done=batchItems.filter(item=>item.status==='finished');
    const failed=batchItems.filter(item=>item.status==='error');
    const ended=['finished_all','error'].includes(data.status) && batchItems.length>0;
    libNode('batchBar').hidden=!ids.length && !ended;
    const bytes=done.reduce((n,item)=>n+(item.downloaded_bytes||0),0);
    libNode('batchText').textContent=ended?[done.length+libText(' tamamlandı',' completed'),failed.length+libText(' başarısız',' failed'),formatBytes(bytes),formatETA(data.elapsed||0)].join(' · '):'';
    const folder=libNode('batchFolder');
    folder.hidden=!ended || !done[0]?.id;
    folder.textContent=libText('Klasörü aç','Open folder');
    folder.onclick=()=>historyAction(done[0].id,'folder');
    button.textContent=libText('Başarısızları tekrar dene','Retry failed')+' ('+ids.length+')';
    button.onclick=async()=>{
        button.disabled=true;
        try{
            await postJSON('/queue/retry-failed',{ids});
            startProgressPolling();
        }catch(error){showToast(error.message,true);}
        finally{button.disabled=false;}
    };
}

function showRecent(paths=[]){
    const select=libNode('recentFolders');
    select.hidden=!paths.length;
    select.replaceChildren(new Option(libText('Son klasörler','Recent folders'),''));
    for(const path of paths)select.add(new Option(path,path));
    select.onchange=async()=>{
        if(!select.value)return;
        try{
            const result=await postJSON('/recent-folder',{path:select.value});
            libNode('pathDisplay').textContent=result.path;
            showRecent(result.folders);
        }catch(error){select.value='';showToast(error.message,true);}
    };
}
function loadFolders(data){
    libNode('rememberLabel').textContent=libText('Son indirme konumunu hatırla','Remember download folder');
    libNode('rememberFolder').checked=data.remember_folder!==false;
    showRecent(data.recent_folders);
    if(data.recent_folders?.length && libNode('pathDisplay').textContent.includes('...')){
        showToast(appMessage('folder_missing'),true);
    }
}
const draftRow=url=>libNode('queue-'+btoa(encodeURIComponent(url)).replace(/=/g,''));
function draftNames(){
    const result={};
    downloadQueue.forEach((url,index)=>{
        const item=draftItems.get(url);
        if(!item)return;
        let name=item.custom_name||item.title;
        if(libNode('numberDrafts').checked)name=String(index+1).padStart(2,'0')+' - '+name;
        if(name!==item.title)result[url]=name;
    });
    return result;
}
function paintNames(){
    const names=draftNames();
    libNode('draftActions').hidden=!downloadQueue.length;
    for(const url of downloadQueue){
        const node=draftRow(url)?.querySelector('.queue-title');
        const name=names[url]||draftItems.get(url)?.title||'Video';
        if(node && node.title!==name)node.textContent=node.title=name;
    }
}
function toolButton(label, handler, icon){
    const button=document.createElement('button');
    button.type='button';
    button.className='settings-action';
    button.title=label;
    button.setAttribute('aria-label',label);
    if(icon){
        const i=document.createElement('i');
        i.className='fa-solid fa-'+icon;
        i.setAttribute('aria-hidden','true');
        button.append(i);
    }else button.textContent=label;
    button.onclick=handler;
    return button;
}
function decorateDraft(row,url){
    const tools=document.createElement('div');
    tools.className='draft-tools';
    tools.append(toolButton(libText('Dosya adını düzenle','Edit file name'),()=>{
        const entry=draftItems.get(url);
        if(!entry)return;
        const dialog=libNode('renameDialog'),input=libNode('renameInput');
        input.value=entry.custom_name||entry.title;
        libNode('originalName').textContent=entry.title;
        libNode('restoreName').onclick=()=>{input.value=entry.title;};
        libNode('cleanName').onclick=()=>{input.value=cleanTitle(input.value);};
        dialog.querySelector('form').onsubmit=event=>{
            event.preventDefault();
            const value=input.value===entry.title?'':input.value.trim().replace(/\.(mp3|wav|m4a|opus|mp4|mkv|webm)$/i,'').replace(/[<>:"/\\|?*]/g,'_').replace(/^[. ]+|[. ]+$/g,'');
            if(!value && input.value!==entry.title)return;
            const current=draftItems.get(url);
            if(current){
                current.custom_name=value;
                paintNames();
                saveDraftQueue();
            }
            dialog.close();
        };
        dialog.showModal();
        input.select();
    },'pen'));
    row.querySelector('.queue-remove').before(tools);
    bindOrder(row,{url,status:'draft'});
    const duration=draftItems.get(url).duration;
    if(duration>0){
        const time=document.createElement('span');
        time.textContent=Math.floor(duration/60)+':'+String(Math.floor(duration%60)).padStart(2,'0');
        row.querySelector('.queue-meta').append(time);
    }
    const title=row.querySelector('.queue-title');
    title.textContent=title.title=draftItems.get(url).custom_name||title.textContent;
    libNode('draftActions').hidden=false;
}
function syncDraftOrder(){
    const container=libNode('queueContainer');
    let next=null;
    for(let i=downloadQueue.length-1;i>=0;i--){
        const row=draftRow(downloadQueue[i]);
        if(!row)continue;
        if(row.nextElementSibling!==next)container.insertBefore(row,next);
        next=row;
    }
    paintNames();
}
document.addEventListener('DOMContentLoaded',()=>{
    translateLibrary();
    libNode('numberDrafts').onchange=paintNames;
    libNode('renameCancel').onclick=()=>libNode('renameDialog').close();
});


function askLibrary(message,action){
    const dialog=libNode('libraryConfirm');
    dialog.querySelector('p').textContent=message;
    libNode('confirmLibraryAction').textContent=action;
    dialog.returnValue='';
    return new Promise(resolve=>{
        dialog.onclose=()=>resolve(dialog.returnValue==='yes');
        dialog.showModal();
    });
}
const chosenHistory=new Set();
function historyFilters(){
    return '&kind='+libNode('historyKind').value+'&days='+libNode('historyDays').value;
}
function resetChosen(){
    chosenHistory.clear();
    selectionLabel();
}
function selectionLabel(){
    const button=libNode('removeChosen');
    button.hidden=button.disabled=!chosenHistory.size;
    button.textContent=libText('Seçilenleri kaldır','Remove selected')+' ('+chosenHistory.size+')';
    button.onclick=()=>removeRecords([...chosenHistory]);
}
function historyControls(row,actions,entry){
    const checkbox=document.createElement('input');
    checkbox.type='checkbox';
    checkbox.setAttribute('aria-label',libText('Seç ','Select ')+entry.title);
    checkbox.onchange=()=>{
        if(checkbox.checked)chosenHistory.add(entry.id);
        else chosenHistory.delete(entry.id);
        selectionLabel();
    };
    row.querySelector('strong').prepend(checkbox);
    const remove=toolButton(libText('Geçmişten kaldır','Remove from history'),()=>removeRecords([entry.id]),'trash-can');
    remove.classList.add('history-remove');
    actions.append(remove);
}
let undoTimer;
async function removeRecords(ids){
    try{
        const {count,until}=ids?{count:ids.length}:await postJSON('/history/records',{action:'count'});
        if(!count)return;
        if(!await askLibrary(count+libText(' kayıt geçmişten kaldırılacak. Bilgisayarınızdaki dosyalar korunacak.',' records will be removed from history. Files will be kept.'),libText('Geçmişten kaldır','Remove from history')))return;
        const result=await postJSON('/history/records',ids?{action:'remove',ids}:{action:'clear',until});
        await loadHistory();
        const button=libNode('undoRemoval');
        button.hidden=false;
        clearTimeout(undoTimer);
        undoTimer=setTimeout(()=>{button.hidden=true;},12000);
        button.onclick=async()=>{
            button.hidden=true;
            try{
                await postJSON('/history/records',{action:'undo',token:result.token});
                await loadHistory();
            }catch(error){showToast(error.message,true);}
        };
    }catch(error){showToast(error.message,true);}
}


function cleanTitle(title){
    const suffix=/(?:\s*[-–—|]?\s*(?:\(|\[)?\s*\b(?:official\s+(?:music\s+)?(?:video|audio)|lyrics?|lyrics?\s+video|4k|hd)\s*(?:\)|\])?)$/i;
    let result=title.trim();
    while(suffix.test(result)){
        const next=result.replace(suffix,'').trim();
        if(!next)break;
        result=next;
    }
    return result||title;
}
let dragItem;
async function moveQueue(item,target,first=false){
    if(item.status!==target.status || item.url===target.url)return;
    if(item.status==='draft'){
        if(!downloadQueue.includes(item.url)||!downloadQueue.includes(target.url))return;
        downloadQueue.splice(downloadQueue.indexOf(item.url),1);
        downloadQueue.splice(downloadQueue.indexOf(target.url),0,item.url);
        syncDraftOrder();
        await saveDraftQueue();
    }else{
        try{
            await postJSON('/queue/reorder',{action:first?'first':'move',id:item.id,before:target.id});
            await pollDownloadProgress();
        }catch(error){showToast(error.message,true);}
    }
}
function bindOrder(row,item){
    if(row.dataset.orderId===item.id && row.dataset.orderStatus===item.status)return;
    row.dataset.orderId=item.id||'';
    row.dataset.orderStatus=item.status;
    row.draggable=['queued','draft'].includes(item.status);
    row.ondragstart=event=>{
        if(!row.draggable){event.preventDefault();return;}
        dragItem=item;
        event.dataTransfer.effectAllowed='move';
        event.dataTransfer.setData('text/plain','Vidyum');
    };
    row.ondragend=()=>{dragItem=null;};
    row.ondragover=event=>{if(dragItem?.status===item.status)event.preventDefault();};
    row.ondrop=event=>{
        if(!dragItem)return;
        event.preventDefault();
        moveQueue(dragItem,item);
        dragItem=null;
    };
    row.oncontextmenu=async event=>{
        if(!row.draggable)return;
        event.preventDefault();
        const target=item.status==='draft'?{url:downloadQueue[0],status:'draft'}:batchItems.find(i=>i.status==='queued');
        if(target && target.url!==item.url && await askLibrary(libText('En üste taşılsın mı?','Move to top?'),libText('Taşı','Move')))moveQueue(item,target,true);
    };
}
async function clearLibraryQueue(){
    if(addingLinks||downloadSubmitting||duplicateToken){showToast(appMessage('inspection_wait'),true);return;}
    const dialog=libNode('clearDialog'), select=libNode('clearScope');
    const snapshot=batchItems.slice(), waiting=downloadQueue.slice();
    let ids,drafts;
    select.value='all';
    select.onchange=()=>{
        const selected=snapshot.filter(i=>i.can_clear && (select.value==='all'||select.value===i.status));
        ids=selected.map(i=>i.id);
        drafts=select.value==='all'?waiting:[];
        const count=ids.length+drafts.length;
        const kept=snapshot.length+waiting.length-count;
        libNode('clearDetails').textContent=count+libText(' öğe kaldırılacak. ',' items will be removed. ')+kept+libText(' öğe kuyrukta kalacak. Etkin işler, yarım dosyalar, indirilen dosyalar ve geçmiş korunacak.',' items will remain. Active jobs, partial files, downloads and history are kept.');
        libNode('clearAccept').disabled=!count;
    };
    select.onchange();
    dialog.returnValue='';
    dialog.onclose=async()=>{
        if(dialog.returnValue!=='yes'||addingLinks||downloadSubmitting||duplicateToken)return;
        try{
            await draftSavePromise;
            await postJSON('/queue/clear',{ids,drafts});
            const gone=new Set(drafts);
            downloadQueue=downloadQueue.filter(url=>!gone.has(url));
            for(const url of gone){
                draftItems.delete(url);
                draftRow(url)?.remove();
            }
            paintNames();
            updateDownloadButtonText();
            await pollDownloadProgress();
            await refreshSourceQuality();
        }catch(error){showToast(error.message,true);}
    };
    dialog.showModal();
}
document.addEventListener('DOMContentLoaded',()=>{
    const clear=libNode('clearQueue');
    clear.onclick=clearLibraryQueue;
    selectionLabel();
});


async function checkCopies(urls){
    if(!urls.length)return;
    try{
        const {copies}=await postJSON('/history/existing',{urls});
        for(const [url,item] of Object.entries(copies||{})){
            const row=draftRow(url);
            if(!row || !draftItems.has(url) || row.querySelector('.previous-copy'))continue;
            const label=libText('Daha önce indirildi','Previously downloaded')+' · '+item.quality.toUpperCase();
            const button=toolButton(label,()=>historyAction(item.id,'folder'));
            button.className='previous-copy';
            row.querySelector('.queue-info').append(button);
        }
    }catch(_){ /* Submission performs the authoritative format and file check. */ }
}
function translateLibrary(){
    for(const node of document.querySelectorAll('[data-lib-en]')){
        node.dataset.libTr??=node.textContent;
        node.textContent=libText(node.dataset.libTr,node.dataset.libEn);
    }
    libNode('rememberLabel').textContent=libText('Son indirme konumunu hatırla','Remember download folder');
    for(const id of ['historyKind','historyDays']){
        const select=libNode(id);
        select.setAttribute('aria-label',select.options[0].textContent);
    }
    libNode('clearHistory').title=libText('Tüm geçmişi temizle','Clear all history');
    for(const remove of document.querySelectorAll('#historyEntries .history-remove')){
        remove.title=libText('Geçmişten kaldır','Remove from history');
        remove.setAttribute('aria-label',remove.title);
    }
    for(const checkbox of document.querySelectorAll('#historyEntries .feature-row-title input')){
        checkbox.setAttribute('aria-label',libText('Seç ','Select ')+checkbox.parentElement.textContent);
    }
    const clear=libNode('clearQueue');
    clear.title=libText('Kuyruğu temizle','Clear queue');
    clear.setAttribute('aria-label',clear.title);
    const recent=libNode('recentFolders');
    recent.setAttribute('aria-label',libText('Son klasörler','Recent folders'));
    if(recent.options.length)recent.options[0].textContent=libText('Son klasörler','Recent folders');
    selectionLabel();
}

