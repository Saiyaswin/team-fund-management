"use strict";
(() => {
  const root=document.querySelector(".history-ui");
  if(!root)return;
  const get=(el,key)=>el.querySelector('[name="'+key+'"]');
  function toggle(group,shown){
    if(!group)return;
    group.hidden=!shown;
    for(const field of group.querySelectorAll("input,select,textarea"))field.disabled=!shown;
  }
  function sync(row,changed){
    const member=get(row,"member");
    const find=row.querySelector("[data-find]");
    if(find){
      const query=find.value.trim().toLowerCase();
      for(const item of member.options)item.hidden=!!item.value&&!item.text.toLowerCase().includes(query);
    }
    const link=get(row,"replaces")||get(row,"original");
    if(member&&link){
      for(const opt of link.options){
        opt.hidden=!!(member.value&&opt.value&&opt.dataset.member!==member.value);
      }
      if(link.selectedOptions[0]?.hidden)link.value="";
    }
    const summary=row.querySelector("[data-loan-summary]");
    if(summary){
      const info=Array.from(root.querySelector("#loan-summary").content.children).find(x=>x.dataset.loan===link.value);
      summary.textContent=info?.textContent||"";
    }
    if(row.dataset.record!=="membership")return;
    const history=row.querySelector("[data-periods]");
    const periods=Array.from(root.querySelector("#previous-periods").content.children).filter(x=>x.dataset.owner===member.value);
    const terms=row.querySelector("[data-terms]");
    const replaces=get(row,"replaces");
    const state=row.querySelector("[data-ended]");
    if(changed===member||changed===replaces||changed===find||!terms.hasAttribute("data-loaded")){
      const period=changed===replaces?periods.find(p=>p.dataset.period===replaces.value):periods.at(-1);
      terms.setAttribute("data-loaded","");
      replaces.value=period?.dataset.period||"";
      for(const key of ["day","end","status","start","last","rate"])get(row,key).value=period?.dataset[key]||"";
      get(row,"reason").value="";
      state.value=get(row,"end").value?"inactive":"active";
      row.querySelector("[data-limited]").checked=!!get(row,"last").value;
    }
    if(state.value==="inactive"&&!get(row,"end").value){
      get(row,"end").value=terms.dataset.today;
      if(!get(row,"last").value)get(row,"last").value=terms.dataset.today.slice(0,7);
    }
    if(changed===state&&state.value==="active"){
      get(row,"end").value="";
      if(!row.querySelector("[data-limited]").checked)get(row,"last").value="";
    }
    history.replaceChildren(...periods.map(p=>p.cloneNode(true)));
    if(member.value&&!periods.length)history.textContent="No existing periods.";
    const show=(k,visible)=>toggle(row.querySelector('[data-key="'+k+'"]'),visible);
    const eligible=get(row,"status").value==="eligible";
    const ended=row.querySelector("[data-ended]").value==="inactive";
    const limited=row.querySelector("[data-limited]").checked;
    show("reason",!!get(row,"replaces").value);
    show("end",ended);
    get(row,"end").required=ended;
    show("start",eligible);
    show("rate",eligible);
    toggle(row.querySelector("[data-limit]"),eligible&&!ended);
    show("last",eligible&&(ended||limited));
    get(row,"last").required=eligible&&(ended||limited);
  }
  function paymentState(form){
    const entry=form.querySelector("[data-record]:not([hidden])");
    const save=form.querySelector('[type="submit"]');
    if(!entry){save.disabled=true;return;}
    const ready=get(entry,"day").validity.valid&&get(entry,"amount").validity.valid;
    entry.querySelector("[data-accounting]").hidden=!ready;
    save.disabled=!get(entry,"rate").value||!ready||Number(get(entry,"amount").value)<=0||!get(entry,"method").value;
  }
  function refresh(form){
    const rows=form.querySelectorAll("[data-record]");
    if(form.hasAttribute("data-annual-payments")){
      const empty=!form.querySelector("[data-record]:not([hidden])");
      paymentState(form);
      form.querySelector(".record-save").hidden=empty;
    }
    for(const row of rows){
      const direct=row.querySelector("[data-save-loan]");
      if(direct)direct.hidden=rows.length!==1;
      row.querySelector("[data-remove]").hidden=rows.length===1&&!form.hasAttribute("data-annual-payments");
      sync(row);
    }
  }
  for(const form of root.querySelectorAll("[data-history]"))refresh(form);
  root.addEventListener("invalid",event=>{
    const details=event.target.closest("details");
    if(details)details.open=true;
  },true);
  const annual=root.querySelector("[data-annual]");
  if(annual){
    const search=annual.querySelector("input[type=search]");
    const uid=get(annual,"uid");
    const originalMember=uid.value;
    const year=get(annual,"year");
    const payments=root.querySelector("[data-annual-payments]");
    function choose(commit){
      const option=Array.from(search.list.options).find(o=>o.value===search.value);
      uid.value=option?.dataset.uid||"";
      search.setCustomValidity(option?"":"Choose a member from the list.");
      if(payments)payments.inert=!option||uid.value!==originalMember||year.value!==year.dataset.original;
      if(option&&commit)annual.requestSubmit();
    }
    year.dataset.original=year.value;
    search.addEventListener("focus",()=>search.select());
    search.addEventListener("input",()=>choose(false));
    search.addEventListener("change",()=>choose(true));
    year.addEventListener("change",()=>{if(uid.value)choose(true);});
  }
  const picker=root.querySelector("[data-member-picker]");
  if(picker){
    const form=picker.form;
    const periods=root.querySelector("#previous-periods").content;
    function loadMember(){
      const option=Array.from(picker.list.options).find(o=>o.value===picker.value);
      const uid=option?.dataset.uid||"";
      picker.setCustomValidity(uid?"":"Choose a member from the list.");
      const latest=Array.from(periods.children).filter(p=>p.dataset.owner===uid).at(-1);
      get(form,"member").value=uid;
      get(form,"previous").value=latest?.dataset.period||"";
      get(form,"day").value=latest?.dataset.day||"";
      get(form,"status").value=latest?.dataset.end?"inactive":"active";
    }
    picker.value=picker.list.querySelector("[data-selected]")?.value||"";
    picker.addEventListener("input",loadMember);
    picker.addEventListener("focus",()=>picker.select());
    loadMember();
  }
  const inline=root.querySelector("#inline-membership");
  if(inline){
    const add=inline.querySelector("[data-add-period]");
    const message=root.querySelector("[data-period-message]");
    const payments=root.querySelector("[data-annual-payments]");
    function notify(text){
      message.hidden=false;
      message.textContent=text;
    }
    async function send(path,data){
      const response=await fetch(path,{method:"POST",redirect:"error",
        headers:{"Content-Type":"application/json","X-CSRF-Token":document.querySelector('meta[name="csrf-token"]').content},
        body:JSON.stringify(data)});
      const result=await response.json();
      if(!response.ok||!result.next)throw Error(result.message||"Check the membership details.");
      return result.next;
    }
    async function readPage(url){
      const response=await fetch(url,{redirect:"error",cache:"no-store"});
      if(!response.ok)throw Error("Could not load the updated records.");
      return new DOMParser().parseFromString(await response.text(),"text/html");
    }
    inline.addEventListener("submit",async event=>{
      event.preventDefault();
      event.stopPropagation();
      if(inline.dataset.busy==="1")return;
      inline.dataset.busy="1";
      const form=event.target;
      const data=Object.fromEntries(new FormData(form));
      let confirmed=false;
      try{
        add.inert=true;
        await send(form.action,data);
        confirmed=true;
        const fresh=await readPage(location.href);
        const cards=fresh.querySelector(".month-cards");
        if(!cards||fresh.querySelector("#inline-membership"))throw Error();
        const active=payments.querySelector('[aria-expanded="true"]').dataset.monthAdd;
        payments.querySelector(".month-cards").replaceWith(cards);
        for(const row of payments.querySelectorAll("[data-record]")){
          const month=get(row,"months").value;
          get(row,"rate").value=cards.querySelector('[data-month-add="'+month+'"]').dataset.rate||"";
          get(row,"day").min=get(add,"day").value;
        }
        inline.remove();
        cards.querySelector('[data-month-add="'+active+'"]').click();
        notify("Membership saved and finalized. The contribution still needs review and confirmation.");
      }catch(error){
        notify(confirmed?"Membership saved. Refresh the calendar before posting.":error.message);
      }finally{
        add.inert=false;
        inline.dataset.busy="0";
      }
    },true);
  }
  function closeMonth(panel){
    if(inline)inline.hidden=true;
    const card=panel.closest("form").querySelector('[data-month-add][aria-expanded="true"]');
    panel.hidden=true;
    panel.querySelectorAll("[data-record]").forEach(row=>{row.hidden=true;row.disabled=true;});
    refresh(panel.closest("form"));
    card?.setAttribute("aria-expanded","false");
    card?.focus();
  }
  root.addEventListener("keydown",event=>{
    const panel=event.target.closest("#month-entry");
    if(panel&&event.key==="Escape")closeMonth(panel);
  });
  root.addEventListener("click",event=>{
    const button=event.target.closest("button");
    if(!button)return;
    const form=button.form;
    if(button.matches("[data-close-month]")){
      closeMonth(button.closest("#month-entry"));
    }else if(button.matches("[data-month-add]")){
      const panel=form.querySelector("#month-entry");
      const month=button.dataset.monthAdd;
      for(const card of form.querySelectorAll("[data-month-add]"))
        card.setAttribute("aria-expanded",String(card===button));
      panel.hidden=false;
      if(inline)inline.hidden=false;
      panel.querySelector("[data-receipt-list]").replaceChildren(
        form.querySelector('[data-receipts="'+month+'"]').content.cloneNode(true));
      for(const row of panel.querySelectorAll("[data-record]")){
        row.hidden=get(row,"months").value!==month;
        row.disabled=row.hidden;
      }
      if(!panel.querySelector("[data-record]:not([hidden])")){
        const entry=panel.querySelector("[data-payment]").content.firstElementChild.cloneNode(true);
        get(entry,"months").value=month;
        get(entry,"rate").value=button.dataset.rate||"";
        panel.querySelector(".record-save").before(entry);
      }
      refresh(form);
      panel.focus();
    }else if(button.matches("[data-more]")){
      const copy=form.querySelector("[data-record]").cloneNode(true);
      for(const el of copy.elements){
        if(el.type==="checkbox")el.checked=false;
        else if(el.tagName==="SELECT")el.selectedIndex=0;
        else if(el.type!=="button")el.value="";
      }
      if(form.querySelector("[data-parent]")){
        for(const key of ["member","original"])get(copy,key).value=get(form,key).value;
      }
      button.closest(".actions").before(copy);
      refresh(form);
      copy.querySelector("input:not([disabled]),select").focus();
    }else if(button.matches("[data-remove]")){
      button.closest("fieldset").remove();
      refresh(form);
      invalidate();
    }
  });
  function invalidate(){
    const final=root.querySelector("[data-final]");
    if(!final)return;
    final.querySelector("button").disabled=true;
    final.querySelector("button").textContent="Update the preview before confirming";
  }
  root.addEventListener("input",event=>{
    const el=event.target;
    if(el.form?.hasAttribute("data-annual-payments"))paymentState(el.form);
    const row=el.closest("[data-record]");
    if(row){
      if(el.name==="original"||el.name==="replaces"){
        const member=get(row,"member");
        if(member&&el.selectedOptions[0]?.dataset.member){
          row.querySelector("[data-find]").value="";
          member.value=el.selectedOptions[0].dataset.member;
        }
      }
      if(el.matches("[data-find]"))get(row,"member").value="";
      sync(row,el);
      invalidate();
    }
    if(el.matches("[data-filter]")){
      for(const tr of document.getElementById(el.dataset.filter).tBodies[0].rows)
        tr.hidden=!tr.cells[0].innerText.toLowerCase().includes(el.value.toLowerCase().trim());
    }
    if(el.matches("[data-cell]")){
      const count=Array.from(el.form.querySelectorAll("[data-cell]")).filter(x=>x.value).length;
      el.form.querySelector("output").value=count+" payments selected";
    }
  });
  async function upload(file){
    let body,url="/api/v1/records/evidence",type="application/octet-stream";
    if(file.type==="application/pdf"&&/\.pdf$/i.test(file.name)){
      if(file.size>4000000)throw Error("Select a PDF smaller than 4 MB.");
      body=file;
      type=file.type;
    }else{
      if(!/^image\/(jpeg|png)$/.test(file.type)||!(/\.(jpe?g|png)$/i.test(file.name))||file.size>10000000)
        throw Error("Choose a PDF, JPG or PNG within the size limit.");
      const image=await createImageBitmap(file);
      const ratio=Math.min(1,2000/image.width,2000/image.height,Math.sqrt(1200000/(image.width*image.height)));
      const canvas=document.createElement("canvas");
      canvas.width=Math.max(1,Math.floor(image.width*ratio));
      canvas.height=Math.max(1,Math.floor(image.height*ratio));
      const ctx=canvas.getContext("2d");
      ctx.drawImage(image,0,0,canvas.width,canvas.height);
      image.close();
      body=ctx.getImageData(0,0,canvas.width,canvas.height).data;
      url+="?width="+canvas.width+"&height="+canvas.height;
    }
    const res=await fetch(url,{method:"POST",redirect:"error",body,headers:{"Content-Type":type,
      "X-CSRF-Token":document.querySelector('meta[name="csrf-token"]').content}});
    const result=await res.json();
    if(!res.ok||!result.attachment)throw Error(result.message||"The file could not be attached.");
    return result.attachment;
  }
  window.historyEntries=async form=>{
    const rows=[];
    if(form.hasAttribute("data-grid")){
      for(const cell of form.querySelectorAll("[data-cell]")){
        if(cell.value.trim())rows.push({kind:"contribution",day:get(form,"day").value,
          member:cell.dataset.member,rate:cell.dataset.rate,months:cell.dataset.month,
          method:get(form,"method").value,amount:cell.value.trim()});
      }
      if(!rows.length)throw Error("Enter at least one payment in the register.");
    }else{
      const groups=Array.from(form.querySelectorAll("[data-record]:not([hidden])"));
      const parent=form.querySelector("[data-parent]");
      if(parent)groups.unshift(parent.content.firstElementChild);
      for(const group of groups){
        const row={kind:group.dataset.record};
        for(const el of group.elements)if(el.name&&!el.disabled)row[el.name]=el.value;
        const alias=group.querySelector("[data-alias]")?.value;
        if(alias)row.source=alias;
        const file=group.querySelector("[data-proof]").files[0];
        if(file)row.attachment=await upload(file);
        rows.push(row);
      }
    }
    return rows;
  };
})();
