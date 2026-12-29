"use strict";
(() => {
  const resume=document.body.dataset.screen==="renew";
  if (!resume && !document.body.classList.contains("desk-app")) return;
  const csrf=document.querySelector('meta[name="csrf-token"]');
  const request=window.fetch.bind(window);
  let checking;
  async function check(){
    const me=await request("/api/v1/me",{cache:"no-store"});
    if(me.ok)return true;
    if(me.status!==401)return false;
    const res=await request("/api/v1/auth/refresh",{
      method:"POST",redirect:"error",credentials:"same-origin",
      headers:{"Content-Type":"application/json","X-CSRF-Token":csrf.content},body:"{}"
    });
    return res.ok;
  }
  function ensure(){
    if(!checking){
      const run=navigator.locks?navigator.locks.request("teamfund-session",check):check();
      checking=run.catch(()=>false).finally(()=>{checking=null;});
    }
    return checking;
  }
  if(resume){
    ensure().then(ok=>location.replace(ok?location.href:"/login"));
    return;
  }
  // Check after inactivity before sending any form. Never replay a financial POST.
  let nextCheck=Date.now()+60000;
  function active(){
    if(Date.now()<nextCheck)return;
    nextCheck=Date.now()+60000;
    ensure();
  }
  for(const event of ["pointerdown","keydown","focus"])window.addEventListener(event,active,{passive:true});
  document.addEventListener("visibilitychange",()=>{if(!document.hidden)active();});
  window.fetch=async (input,options)=>{
    const url=new URL(input instanceof Request?input.url:input,location.href);
    if(url.origin===location.origin && url.pathname.startsWith("/api/v1/") &&
       !url.pathname.startsWith("/api/v1/auth/") && options?.method==="POST"){
      await ensure();
    }
    if(url.pathname==="/api/v1/auth/logout" && checking)await checking;
    return request(input,options);
  };
})();
