"use strict";
for (const card of document.querySelectorAll("[data-notice]")) {
  const key = "teamfund.read."+document.documentElement.dataset.member+"."+card.dataset.notice;
  const button=card.querySelector("button");
  function render(read) {
    card.classList.toggle("unread",!read);
    button.textContent=read?"Mark unread":"Unread · Mark read";
  }
  try {render(localStorage.getItem(key)==="1");} catch {render(false);}
  button.onclick=()=>{
    const read=card.classList.contains("unread");
    try {localStorage.setItem(key,read?"1":"0");} catch {}
    render(read);
  };
}

function monthPicker(form,info) {
  const controls=[...form.querySelectorAll("[data-cycle]")];
  if(!controls.length)return;
  const panel=document.createElement("div");
  panel.className="month-picker";
  panel.innerHTML='<label>Contribution year<select></select></label><div class="cycle-grid"></div><strong aria-live="polite"></strong>';
  controls[0].before(panel);
  const year=panel.querySelector("select"),grid=panel.querySelector(".cycle-grid");
  const years=[...new Set(controls.map(c=>c.dataset.cycle.slice(0,4)))].sort();
  const initial=years[0];
  if(!form.hasAttribute("data-advance")&&form.elements.kind?.value!=="advance"){
    for(const key of info.keys())if(!years.includes(key.slice(0,4)))years.push(key.slice(0,4));
    years.sort();
  }
  const advance=form.hasAttribute("data-advance")||form.elements.kind?.value==="advance";
  const fields=new Map();
  for(const c of controls) {
    const input=c.querySelector('input[type=number]');
    const box=c.querySelector("[data-month]");
    const node=document.createElement("div");
    node.className="cycle-choice";
    const toggle=document.createElement("button");
    toggle.type="button";
    toggle.textContent=info.get(c.dataset.cycle)?.startsWith("Partially paid")?"Partially paid":"Pending";
    node.append(c,toggle);
    fields.set(c.dataset.cycle,{input,box,node,toggle});
    toggle.onclick=()=>{
      if(box)box.click();
      else {
        input.value=Number(input.value)>0?"":input.max;
        input.dispatchEvent(new Event("input",{bubbles:true}));
      }
    };
  }
  for(const y of years) {
    year.add(new Option(y,y));
    for(let m=1;m<=12;m++){
      const key=y+"-"+String(m).padStart(2,"0")+"-01";
      if(key<"2025-09-01"&&!fields.has(key))continue;
      const node=fields.get(key)?.node||document.createElement("div");
      if(!fields.has(key)){
        node.className="cycle-off";
        node.textContent=new Date(+y,m-1,1).toLocaleString("en-IN",{month:"long"});
        const note=document.createElement("small");
        note.textContent=info.get(key)||"Unavailable";
        node.append(note);
      }
      node.dataset.year=y;
      grid.append(node);
    }
  }
  function show(){for(const node of grid.children)node.hidden=node.dataset.year!==year.value;}
  year.value=initial;
  year.onchange=show;
  function update(){
    let total=0n,count=0;
    for(const {input,box,node,toggle} of fields.values()){
      const active=box?box.checked:Number(input.value)>0;
      node.classList.toggle("chosen",active);
      toggle.setAttribute("aria-pressed",String(active));
      toggle.textContent=active?"Selected ✓":info.get(node.firstChild.dataset.cycle)?.startsWith("Partially paid")?"Partially paid":"Pending";
      if(active){
        count++;
        const [whole,decimal=""]=input.value.split(".");
        if(/^\d+$/.test(whole)&&/^\d{0,2}$/.test(decimal))
          total+=input.hasAttribute("data-obligation")?BigInt(whole):BigInt(whole)*100n+BigInt(decimal.padEnd(2,"0"));
      }
    }
    panel.lastChild.textContent=count+" selected · Payable ₹"+(total/100n).toLocaleString("en-IN")+"."+String(total%100n).padStart(2,"0");
    if(advance)for(const {box,input,toggle} of fields.values()){
      const limit=count>=12&&!(box?box.checked:Number(input.value)>0);
      toggle.disabled=limit;
      if(box)box.disabled=limit;
      else input.disabled=limit;
    }
  }
  panel.addEventListener("input",update);
  panel.addEventListener("invalid",e=>{year.value=e.target.closest("[data-year]").dataset.year;show();},true);
  show();update();
}
const cycleInfo=document.getElementById("cycle-info");
if(cycleInfo){
  const info=new Map([...cycleInfo.content.children].map(item=>[item.dataset.key,item.textContent]));
  for(const form of document.forms)monthPicker(form,info);
  if(!document.querySelector(".month-picker")&&info.size){
    const panel=document.createElement("div");
    panel.className="month-picker";
    panel.innerHTML='<label>Contribution year<select></select></label><div class="cycle-grid"></div>';
    const select=panel.querySelector("select");
    for(const year of [...new Set([...info.keys()].map(k=>k.slice(0,4)))].sort().reverse())select.add(new Option(year,year));
    select.onchange=()=>{
      panel.lastChild.replaceChildren();
      for(const [key,status] of [...info].sort()){
        if(!key.startsWith(select.value)||key<"2025-09-01")continue;
        const node=document.createElement("div");
        node.className="cycle-off";
        node.textContent=new Date(key+"T00:00:00").toLocaleString("en-IN",{month:"long"})+" / "+status;
        panel.lastChild.append(node);
      }
    };
    select.onchange();
    cycleInfo.after(panel);
  }
}
