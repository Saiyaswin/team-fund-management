// Only visual preferences are persisted. Account keys prevent shared-browser crossover.
(()=>{
 const doc=document.documentElement;
 const key="teamfund.style."+(doc.dataset.member || "guest");
 const palettes=["ganesh","hanuman","midnight"];
 let palette="ganesh",light=false;
 try{
   const value=localStorage.getItem(key);
   const saved=JSON.parse(value);
   if(palettes.includes(saved?.palette))palette=saved.palette;
   light=saved?.light===true || (!value && localStorage.getItem("team-theme")==="light");
 }catch{}
 function paint(){
   doc.dataset.palette=palette;
   doc.toggleAttribute("data-dark",!light);
   doc.dataset.bsTheme=light?"light":"dark";
 }
 paint();
 document.addEventListener("DOMContentLoaded",()=>{
   const picker=document.getElementById("palette"),button=document.getElementById("theme");
   const motion=matchMedia("(prefers-reduced-motion: reduce)");
   const label=()=>{
     picker.value=palette;
     button.title=light?"Dark mode":"Light mode";
     button.setAttribute("aria-label",button.title);
   };
   function update(){
     try{localStorage.setItem(key,JSON.stringify({palette,light}));}catch{}
     paint(); label();
     window.dispatchEvent(new Event("palettechange"));
   }
   label();
   picker.onchange=()=>{palette=picker.value;update();};
   button.onclick=()=>{light=!light;update();};
   if(!motion.matches){
     for(const el of document.querySelectorAll(".tiles strong")){
       // Reveal the server-formatted digits without substituting intermediate balances.
       const value=el.textContent;
       const visual=document.createElement("span");
       visual.setAttribute("aria-hidden","true");
       const spoken=document.createElement("span");
       spoken.className="visually-hidden";
       spoken.textContent=value;
       for(const char of value){
         const digit=document.createElement("span");
         digit.textContent=char;
         visual.append(digit);
       }
       el.replaceChildren(spoken,visual);
       [...visual.children].forEach((digit,index)=>{
         digit.animate([{opacity:0,transform:"translateY(.55em)"},{opacity:1,transform:"none"}],
                       {duration:310,delay:index*23,easing:"ease-out",fill:"backwards"});
       });
     }
   }
   for(const receipt of document.querySelectorAll("[data-verified-receipt]")){
     const id=key+".verified."+receipt.dataset.verifiedReceipt;
     try{
       if(sessionStorage.getItem(id))continue;
       sessionStorage.setItem(id,"1");
       receipt.classList.add("celebrate");
     }catch{}
   }
   for(const btn of document.querySelectorAll("button[type=submit]")){
     if(btn.closest("dialog"))continue;
     btn.form?.addEventListener("submit",()=>{
       const observer=new MutationObserver(()=>{
         btn.setAttribute("aria-busy",String(btn.disabled));
         if(!btn.disabled)observer.disconnect();
       });
       observer.observe(btn,{attributes:true,attributeFilter:["disabled"]});
       if(btn.disabled)btn.setAttribute("aria-busy","true");
       setTimeout(()=>{if(!btn.disabled)observer.disconnect();},500);
     });
   }
 });
})();
