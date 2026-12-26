"""Shared DOM rules for a labelled play gate guarding a lazy video iframe."""
import json


def alternative_script(page, frame, tried):
    """Select a visible sibling server in a single player, never a notice link."""
    args=json.dumps([page,frame,tried])
    return r"""(([page,frame,tried])=>{
      if(location.href!==page || window!==window.top || tried.length>=3)return null;
      const visible=e=>{
        const r=e.getBoundingClientRect(),s=getComputedStyle(e);
        return r.width>0 && r.height>0 && s.display!=='none' && s.visibility==='visible' && s.opacity!=='0';
      };
      if([...document.querySelectorAll('video,input[type=password],iframe[src*="captcha"],iframe[src*="challenges.cloudflare"],.cf-turnstile,.g-recaptcha,.h-captcha')].some(visible))return null;
      const containers=[...document.querySelectorAll('.player-container')].filter(visible);
      if(containers.length!==1)return null;
      const box=containers[0],frames=box.querySelectorAll('iframe');
      if(frames.length!==1||!visible(frames[0])||frames[0].src!==frame)return null;
      const region=box.closest('[data-player-region]')||box.parentElement;
      if(!region||region.matches('body,html,main,form')||region.closest('form,a,[role=advertisement],.ad-container'))return null;
      const controls=[...region.querySelectorAll('button.kaynak-btn[data-id],button[data-player-source]')].filter(visible);
      const id=e=>e.dataset.playerSource||e.dataset.id;
      const active=controls.filter(e=>e.matches('.active,[aria-selected=true]'));
      if(active.length!==1||controls.length<2||controls.length>10||new Set(controls.map(id)).size!==controls.length)return null;
      const current=active[0];
      for(const button of controls){
        if(button===current||button.parentElement!==current.parentElement||button.disabled||
           button.form||button.closest('a,form,.ad-container,[role=advertisement]')||
           button.matches('[formaction],[onclick],[aria-disabled=true],[data-href],[data-url]')||
           button.querySelector('a,input')||tried.includes(id(button))||
           !/^[a-z0-9_-]{1,64}$/i.test(id(button))||!/^[a-z0-9_-]{1,64}$/i.test(id(current)))continue;
        const label=button.innerText.trim();
        if(!label||label.length>45||/fragman|trailer|preview|teaser|reklam|sign in|login|download|indir|episode|bölüm|sezon|season/i.test(label))continue;
        const ids=[id(current),id(button)];
        button.click();
        return ids;
      }
      return null;
    })("""+args+")"
AD_MEDIA_REGION = r"""(e => Boolean(e?.closest?.('[role="advertisement"],[aria-label="Advertisement"],[aria-label="Reklam"],.ad-container,.jw-flag-ads')))"""

LAZY_PLAYER_GATES = r"""(win => {
 const result=[],doc=win.document;
 const isAd=__AD_MEDIA_REGION__;
 const visible=e=>{const r=e.getBoundingClientRect(),s=win.getComputedStyle(e);return r.width>=100 && r.height>=60 && s.display!=='none' && s.visibility!=='hidden'};
 for(const e of [...doc.querySelectorAll('[aria-label]')].slice(0,160)) {
   const label=(e.getAttribute('aria-label')||'').trim();
   if(!/^(?:play(?: (?:video|movie|film))?|oynat|videoyu oynat|filmi oynat|watch(?: (?:video|movie))?|filmi izle)$/i.test(label)) continue;
   if(isAd(e) || !visible(e) || e.closest('a[href],form') || e.matches('input,button[type="submit"]')) continue;
   const r=e.getBoundingClientRect();if(r.width/r.height<.8 || r.width/r.height>3) continue;
   let parent=e.parentElement;
   for(let depth=0;parent && depth<3;depth++,parent=parent.parentElement) {
     const p=parent.getBoundingClientRect();if(p.width*p.height>r.width*r.height*4) break;
     const frames=[...parent.querySelectorAll('iframe[data-src]')].filter(f=>{
       const src=f.getAttribute('src')||'';
       const target=f.getAttribute('data-src')||'';
       try {const u=new URL(target,doc.baseURI);return (!src || src==='about:blank') && /^https?:$/.test(u.protocol) && !/captcha|doubleclick|googlesyndication/i.test(u.hostname)} catch(_) {return false}
     });
     if(frames.length===1) {result.push(e);break;}
   }
 }

 // Modern players may create their iframe only after a labelled poster button.
 // Require a single empty iframe in the same bounded player region; never click links.
 for(const e of [...doc.querySelectorAll('button,[role="button"]')].slice(0,100)) {
   if(isAd(e) || result.includes(e) || e.closest('a[href],form') || e.matches('input,button[type="submit"]')) continue;
   const label=(e.getAttribute('aria-label')||e.textContent||'').trim().replace(/\s+/g,' ');
   const exact=/^(?:play(?: (?:video|movie|film))?|oynat|videoyu oynat|filmi oynat|watch(?: (?:video|movie))?|filmi izle)$/i.test(label);
   const named=label.match(/^(?:play|watch)\s+(.+?)\s+(?:episode|movie|film|video)\s*\d*$/i);
   if(!exact && !(named && named[1].length>=3 && doc.title.toLowerCase().includes(named[1].toLowerCase()))) continue;
   const r=e.getBoundingClientRect(),style=win.getComputedStyle(e);
   if(r.width<32 || r.height<32 || style.display==='none' || style.visibility==='hidden') continue;
   let parent=e.parentElement;
   for(let depth=0;parent && depth<4;depth++,parent=parent.parentElement) {
     if(/^(?:BODY|HTML|MAIN|FORM)$/.test(parent.tagName||'')) break;
     const p=parent.getBoundingClientRect(),area=p.width*p.height;
     if(p.width<200 || p.height<120 || area>1200000) continue;
     const frames=[...parent.querySelectorAll('iframe')];if(frames.length!==1) continue;
     const frame=frames[0],src=(frame.getAttribute('src')||'').trim();
     if(src && src!=='about:blank') continue;
     const target=frame.getAttribute('data-src');
     if(target) {try {const u=new URL(target,doc.baseURI);if(!/^https?:$/.test(u.protocol)||/captcha|doubleclick|googlesyndication/i.test(u.hostname))continue;} catch(_){continue;}}
     else if(e.tagName!=='BUTTON') continue;
     const x=r.left+r.width/2,y=r.top+r.height/2;
     if(x<p.left+p.width*.2 || x>p.left+p.width*.8 || y<p.top+p.height*.15 || y>p.top+p.height*.85) continue;
     e.__vdpPlayerArea=area;result.push(e);break;
   }
 }

 // Some lazy iframe posters expose their play symbol visually rather than by aria-label.
 // Match a direct image + SVG poster to the page title and a sole explicit lazy iframe.
 const heading=(doc.querySelector?.('h1')?.textContent||doc.title||'').toLowerCase().replace(/\s+/g,' ').trim();
 for(const e of [...doc.querySelectorAll('div')].slice(0,240)) {
   if(isAd(e) || result.includes(e) || !visible(e) || e.closest('a[href],form,[role="advertisement"],[aria-label="Reklam"]'))continue;
   const children=[...e.children],image=children.find(c=>c.tagName==='IMG')||children.find(c=>c.tagName==='PICTURE')?.querySelector('img');
   if(!image || !children.some(c=>c.tagName.toLowerCase()==='svg'))continue;
   const label=(image.alt||'').trim().toLowerCase().replace(/\s+/g,' ');
   if(label.length<5 || !heading.includes(label) || win.getComputedStyle(e).cursor!=='pointer')continue;
   const r=e.getBoundingClientRect();if(r.width/r.height<.8 || r.width/r.height>3)continue;
   const parent=e.parentElement;if(!parent || /^(BODY|HTML|MAIN)$/.test(parent.tagName))continue;
   const p=parent.getBoundingClientRect();if(p.width*p.height>r.width*r.height*2)continue;
   const frames=[...parent.querySelectorAll('iframe')];if(frames.length!==1)continue;
   const frame=frames[0],src=frame.getAttribute('src')||'',target=frame.getAttribute('data-src')||'';
   if(src && src!=='about:blank')continue;
   try{const u=new URL(target,doc.baseURI);if(!target||!/^https?:$/.test(u.protocol)||/captcha|doubleclick|googlesyndication/i.test(u.hostname))continue;}catch(_){continue;}
   result.push(e);
 }
 // A poster can be the entire play control, with its iframe in a hidden sibling.
 for(const cover of [...doc.querySelectorAll('.player-container div.play-that-video')].slice(0,8)){
   if(result.includes(cover)||!visible(cover)||isAd(cover)||cover.closest('a,form')||
      cover.querySelector('a,button,input,form')||!cover.querySelector('picture img'))continue;
   const box=cover.closest('.player-container'),r=cover.getBoundingClientRect();
   if(!box||r.width<240||r.height<120||r.width/r.height<1||r.width/r.height>3)continue;
   const frames=box.querySelectorAll('iframe');
   if(frames.length!==1||!frames[0].matches('.card-video[hidden] iframe[data-src]')||
      frames[0].getAttribute('src')||isAd(frames[0]))continue;
   const target=frames[0].getAttribute('data-src');
   if(!target)continue;
   try{
     const u=new URL(target,doc.baseURI);
     if(!/^https?:$/.test(u.protocol)||u.username||u.password||/captcha|challenges\.cloudflare|doubleclick|googlesyndication/i.test(u.hostname))continue;
   }catch(_){continue;}
   result.push(cover);
 }
 // Poster-only players can create the iframe on the first click.
 for(const gate of [...doc.querySelectorAll('.play-box-iframe .image-container > div.play-button,.player > label.facade')].slice(0,8)) {
   if(isAd(gate)||result.includes(gate)||gate.closest('form,a,[onclick],[data-url],[data-href]')||
      gate.querySelector('a,button,input,[onclick]')||!visible(gate)||gate.hasAttribute('data-vdp-started'))continue;
   const toggle=gate.tagName==='LABEL';
   const box=toggle?gate.parentElement:gate.closest('.play-box-iframe');
   if(!box||!visible(box)||box.querySelector('video,form,a[href]'))continue;
   const p=box.getBoundingClientRect(),r=gate.getBoundingClientRect();
   if(p.width<300||p.height<160||p.width/p.height<1.2||p.width/p.height>2.5||
      Math.abs(r.left+r.width/2-p.left-p.width/2)>p.width*.15||
      Math.abs(r.top+r.height/2-p.top-p.height/2)>p.height*.15)continue;
   if(toggle) {
     const input=gate.control;
     if(!input?.matches('input.play-toggle[type=checkbox]')||input.parentElement!==box||input.checked||
        input.disabled||input.form||input.hasAttribute('onclick')||box.querySelectorAll('iframe').length!==1||
        !gate.querySelector('.play-ico')||!/\b(play|oynat)\b/i.test(gate.innerText))continue;
   } else if(box.querySelector('iframe')||box.querySelectorAll('.play-button').length!==1||
             gate.innerText.trim()||r.width>p.width/2||r.height>p.height*.7)continue;
   gate.__vdpPlayerArea=p.width*p.height;
   result.push(gate);
 }
 return result;
})""".replace('__AD_MEDIA_REGION__', AD_MEDIA_REGION)
