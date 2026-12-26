const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const crypto = require('node:crypto').webcrypto;
const events = {};
const nodes = new Map();
const el = id => {
    if (!nodes.has(id)) nodes.set(id,{value:'',hidden:true,checked:false});
    return nodes.get(id);
};
let value = 'https://example.com/watch?v=abc';
let reads = 0;
let previews = 0;
let downloads = 0;
const context = vm.createContext({
    crypto, URL, TextEncoder,
    window:{addEventListener:(event,fn)=>events[event]=fn},
    document:{getElementById:el,addEventListener:(event,fn)=>events[event]=fn,hasFocus:()=>true},
    setInterval:()=>{}, navigator:{clipboard:{readText:async()=>{reads++;return value;}}},
    downloadSubmitting:false,duplicateToken:null,addingLinks:false,downloadQueue:[],
    siteInspection:null,companionIntent:null,pastedMetadata:new Map(),
    setWorkspaceView:()=>{},startDownload:async()=>downloads++,
    refreshSourceQuality:async()=>{
        previews++;
        context.pastedMetadata.set(value,{data:{url:value}});
    }
});
const run = code=>vm.runInContext(code,context);
run(fs.readFileSync('src/static/quick-download.js','utf8'));
events.DOMContentLoaded();
(async()=>{
    await events.focus();
    assert.equal(reads,0);
    const oldSettings={profiles:[{name:'Existing'}],clipboard_opt_in:true};
    context.loadQuickSettings(oldSettings);
    assert.equal(oldSettings.profiles[0].name,'Existing');
    assert.equal(nodes.has('profileChoice'),false);
    await events.focus();
    assert.equal(el('clipboardPrompt').hidden,false);
    assert.equal(previews,0);
    assert.notEqual(run('clipboardCandidate'),value);
    value='https://example.com/?token=PRIVATE';
    await el('clipDownload').onclick();
    assert.equal(downloads,0);
    await events.focus();
    assert.equal(el('clipboardPrompt').hidden,true);
    value='https://example.com/watch?v=xyz';
    await events.focus();
    await el('clipOptions').onclick();
    assert.equal(previews,1);
    assert.equal(downloads,0);
    el('urlInput').value='';
    await events.focus();
    assert.equal(el('clipboardPrompt').hidden,true);
    value='https://example.com/watch?v=tuv';
    await events.focus();
    await el('clipDownload').onclick();
    assert.equal(downloads,1);
    el('urlInput').value='';
    context.forgetCompanion=()=>{};
    context.refreshSourceQuality=async()=>{
        context.pastedMetadata.set(value,{data:{url:value}});
        el('subCheck').checked=true;
        el('advancedOptions').onchange();
        assert.equal(el('advancedCount').textContent,'1');
        el('subCheck').checked=false;
        el('advancedOptions').onchange();
        assert.equal(el('advancedCount').hidden,true);
    };
    await run("acceptQuickLink('https://example.com/watch?v=tuv',true)");
    assert.equal(downloads,1);
    const id=run("quickCommandId({quality:'max'})");
    assert.match(id,/^[a-f0-9]{32}$/);
    assert.equal(run("quickCommandId({quality:'max'})"),id);
    assert.notEqual(run("quickCommandId({quality:'720p'})"),id);
    console.log('PASS clipboard opt-in, changed content, sensitive query, preview, duplicate and explicit download');
})().catch(error=>{console.error(error);process.exitCode=1;});
