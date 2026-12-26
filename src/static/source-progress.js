function sourcePhaseLabel(phase) { return appMessageLocales.en['phase.'+phase]?appMessage('phase.'+phase):''; }
function queueErrorLabel(code) {
    if(!code)return '';
    const origin=typeof diagnosisOrigins==='undefined'?null:diagnosisOrigins[code];
    const detail=appMessage('error.'+code);
    return origin?appMessage('diagnosis.'+origin)+' · '+detail:detail;
}
function sourceErrorStage(phase) { return sourcePhaseLabel(phase); }
function watchSourceProgress(url) {
    const watch={active:true,timer:null};
    const tick=async()=>{
        if(!watch.active)return;
        try {
            const response=await fetch('/source-progress',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({url})});
            const data=await response.json();
            if(watch.active && typeof singleQualityURL==='function' && singleQualityURL()===url) {
                const label=sourcePhaseLabel(data.phase);
                if(label)updateQualityHint(label);
                const open=document.getElementById('companionContinue');if(open)open.hidden=data.phase!=='browser_extension';
            }
        } catch(_) {}
        if(watch.active)watch.timer=setTimeout(tick,800);
    };
    watch.timer=setTimeout(tick,800);
    return ()=>{watch.active=false;clearTimeout(watch.timer);const open=document.getElementById('companionContinue');if(open)open.hidden=true;};
}
