// Keep video players, prerolls, verification and consent controls usable.
// The extension runs this in its isolated world. Native inspection calls it
// only in the disposable WebView.
function createVidyumAdStyle(){
 let style,observer;
 return active=>{
  if(!active){observer?.disconnect();style?.remove();style=null;return;}
  if(style?.isConnected||!document.documentElement)return;
  style=document.createElement('style');
  style.textContent=`
   iframe[id^="google_ads_iframe_"],iframe[id^="aswift_"],
   :is(ins.adsbygoogle,
       .ad-overlay,.ads-overlay,.advertisement-overlay,.popup-ad,.reklam-overlay,
       [role="advertisement"],[aria-label="Advertisement"],[aria-label="Reklam"]):not(
       :is(html,body,video,audio,iframe,form,input,button,.jwplayer,.video-js,.player-container,.cf-turnstile,.g-recaptcha,.h-captcha),
       :has(video,audio,form,input,button,iframe,.jwplayer,.video-js,.player-container,.cf-turnstile,.g-recaptcha,.h-captcha),
       :is(.jwplayer,.video-js,.jw-flag-ads,.cf-turnstile,.g-recaptcha,.h-captcha) *)
       {display:none!important;pointer-events:none!important}
  `;
  // Hide only the optional sharing prompt on this movie layout. No
  // click handlers, forms, subscription offers or verification controls.
  if(typeof location!=='undefined'&&location.origin==='https://freeflix.life'&&
     /^\/movie\/[\w-]+\/?$/.test(location.pathname)){
   const base=style.textContent;
   const update=()=>{
    const modal=document.querySelector('.ff-modal.active');
    const share=modal&&/bookmark us and share/i.test(modal.textContent)&&
      modal.querySelector('button.ff-close[aria-label="Close popup"]')&&
      document.querySelector('button.primary.watch-btn')&&
      !modal.querySelector('input,form,video,iframe,.cf-turnstile,.g-recaptcha,.h-captcha');
    const rule=share?'.ff-modal.active:has(button.ff-close[aria-label="Close popup"]):has(button.ff-text-action){display:none!important;pointer-events:none!important}':'';
    if(style.textContent!==base+rule)style.textContent=base+rule;
   };
   observer=new MutationObserver(update);
   observer.observe(document.documentElement,{subtree:true,childList:true,attributes:true,attributeFilter:['class']});
   update();
  }
  document.documentElement.appendChild(style);
 };
}
