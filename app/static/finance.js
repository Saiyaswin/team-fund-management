"use strict";
function drawPaymentQR(canvas,uri) {
  const code=qrcode(0,"M");
  code.addData(uri);
  code.make();
  const n=code.getModuleCount();
  canvas.width=canvas.height=(n+8)*4;
  const ctx=canvas.getContext("2d");
  ctx.fillStyle="white";
  ctx.fillRect(0,0,canvas.width,canvas.height);
  ctx.fillStyle="black";
  for(let i=0;i<n;i++) for(let j=0;j<n;j++)
    if(code.isDark(i,j))ctx.fillRect(16+j*4,16+i*4,4,4);
}
const previewQR=document.getElementById("upi-preview");
if(previewQR)drawPaymentQR(previewQR,previewQR.dataset.intent);

function amounts(form){
  const items=[...form.querySelectorAll("[data-obligation]")].filter(x=>BigInt(x.value)>0n)
    .map(x=>({id:x.dataset.obligation,amount:x.value}));
  return {items,amount:items.reduce((sum,i)=>sum+BigInt(i.amount),0n).toString()};
}
for(const form of document.querySelectorAll("form.finance")){
  const out=form.querySelector("output");
  if(out && form.id!=="loan-request")form.oninput=()=>{out.value=amounts(form).amount+" paise selected";};
  const file=form.querySelector("[data-receipt]");
  if(file)file.onchange=async()=>{
    const f=file.files[0];
    delete file.dataset.text;
    if(!f)return;
    if(f.size>3500||!f.name.toLowerCase().endsWith(".txt"))return inform("Select a small plain text receipt.");
    try {
      const text=new TextDecoder("utf-8",{fatal:true}).decode(await f.arrayBuffer());
      if(f===file.files[0])file.dataset.text=text;
    } catch {inform("Invalid UTF-8 receipt.");}
  };
}
window.prepareFinance=(form,data)=>{
  if(form.id==="loan-request"){
    data.days=termDays(form);
    delete data.deadline;
    data.amount=String(paise(data.rupees));
    delete data.rupees;
  }
  if(form.querySelector("[data-obligation]"))Object.assign(data,amounts(form));
  if(data.target==="")delete data.target;
  const file=form.querySelector("[data-receipt]");
  if(file?.files.length){
    if(!file.dataset.text)throw Error();
    data.attachment=file.dataset.text;
  }
};

function termDays(form){
  return (form.elements.deadline.valueAsNumber-Date.parse(form.dataset.day+"T00:00:00Z"))/86400000;
}

function paise(value){
  if(!/^\d{1,17}(\.\d{1,2})?$/.test(value))return 0n;
  const [whole,fraction=""]=value.split(".");
  return BigInt(whole)*100n+BigInt(fraction.padEnd(2,"0"));
}

function displayIntent(form,total,valid){
  const rupees=String(total/100n)+"."+String(total%100n).padStart(2,"0");
  form.querySelector("output").value="Payable ₹"+rupees;
  const link=form.querySelector("a[data-intent]");
  const canvas=form.querySelector("canvas");
  if(!link || !canvas)return;
  const uri=link.dataset.intent+"&am="+rupees;
  if(total && valid && total<=9223372036854775807n){
    if(link.getAttribute("href")!==uri){
      canvas.hidden=link.hidden=true;
      drawPaymentQR(canvas,uri);
      link.setAttribute("href",uri);
      canvas.hidden=link.hidden=false;
    }
  }else{
    canvas.hidden=link.hidden=true;
    canvas.width=0;
    link.removeAttribute("href");
  }
}

async function frame(meta,file){
  if(!file)return new Blob([JSON.stringify(meta)+"\n"]);
  const image=await createImageBitmap(file);
  const scale=Math.min(1,2000/image.width,2000/image.height,Math.sqrt(1200000/(image.width*image.height)));
  const canvas=document.createElement("canvas");
  const width=canvas.width=Math.floor(image.width*scale);
  const height=canvas.height=Math.floor(image.height*scale);
  const ctx=canvas.getContext("2d");
  ctx.drawImage(image,0,0,width,height);
  image.close();
  return new Blob([JSON.stringify({...meta,width,height})+"\n",ctx.getImageData(0,0,width,height).data]);
}

for(const form of document.querySelectorAll("form[data-receiver],form[data-transfer]")){
  const loan=form.dataset.loan;
  const transfer=form.hasAttribute("data-transfer");
  const advance=form.hasAttribute("data-advance");
  const options=loan && form.querySelector("[data-repayment]");
  const quoteLabel=loan && form.querySelector("[data-quote]");
  let estimate=false;
  const paid=form.elements?.paid;
  const decimal=n=>String(n/100n)+"."+String(n%100n).padStart(2,"0");
  function breakdown(){
    const mode=form.elements.mode.value;
    const field=form.elements.portion;
    const principal=BigInt(options.dataset.principal);
    const interest=BigInt(options.dataset.interest);
    const portion=form.elements.interestPaid;
    portion.disabled=mode!=="interest";
    portion.required=!portion.disabled;
    portion.max=decimal(interest);
    options.querySelector("[data-interest-label]").hidden=portion.disabled;
    field.disabled=mode!=="custom";
    field.required=!field.disabled;
    field.max=decimal(principal);
    options.querySelector("[data-portion-label]").hidden=field.disabled;
    paid.readOnly=true;
    const part=mode==="full"?principal:mode==="custom"?paise(field.value):0n;
    const extra=(BigInt(options.dataset.remainder||0)+part*BigInt(options.dataset.factor||0))/
      BigInt(options.dataset.divisor||1);
    const charge=mode==="interest"?paise(portion.value):interest+extra;
    const valid=mode && !options.dataset.loading && part<=principal && charge<=interest+extra &&
      (mode!=="interest" || portion.validity.valid) &&
      (mode!=="custom" || (part>0n && field.validity.valid)) && charge+part>0n;
    paid.value=valid?decimal(charge+part):"";
    options.querySelector("[data-breakdown]").textContent=valid?
      "Interest ₹"+decimal(charge)+" · Principal ₹"+decimal(part):
      options.dataset.loading?"Check the payment date and balance.":
      mode==="interest"?"Interest available ₹"+decimal(interest):"Select a payment and check the amount.";
  }
  function selection(){
    if(options)breakdown();
    const items=[...form.querySelectorAll("[data-share]")]
      .filter(x=>paise(x.value)>0n)
      .map(x=>({id:x.dataset.share,amount:String(paise(x.value))}));
    const months=[];
    for(const box of form.querySelectorAll("[data-month]")){
      const field=box.closest("div").querySelector("[data-portion]");
      field.disabled=!box.checked;
      if(box.checked)months.push({month:box.dataset.month,amount:String(paise(field.value))});
    }
    const total=loan ? paise(form.elements.paid.value)
      : (advance?months:items).reduce((sum,x)=>sum+BigInt(x.amount),0n);
    const valid=!form.querySelector("[data-share]:invalid,[data-portion]:invalid") && items.length<=100 &&
      (!loan || form.elements.paid.validity.valid);
    displayIntent(form,total,valid && !estimate);
    return {items,months,total};
  }
  if(!transfer){
    form.addEventListener("input",selection);
    if(quoteLabel){
      const day=form.elements.day;
      const submit=form.querySelector("[type=submit]");
      let version=0;
      day.addEventListener("input",async()=>{
        const token=++version;
        estimate=submit.disabled=true;
        quoteLabel.textContent="Select a valid repayment date to calculate the balance.";
        if(options)options.dataset.loading="yes";
        selection();
        if(!day.validity.valid)return;
        try{
          const response=await fetch("/api/v1/sandbox/loans/"+loan+"/balance?day="+day.value,
            {cache:"no-store",redirect:"error"});
          if(!response.ok)throw Error();
          const quote=await response.json();
          if(version!==token)return;
          const total=BigInt(quote.principal)+BigInt(quote.payoff_interest);
          if(options){
            for(const key of ["factor","remainder","divisor"])options.dataset[key]=quote[key];
            options.dataset.principal=quote.principal;
            options.dataset.interest=quote.interest;
            delete options.dataset.loading;
          }
          paid.max=decimal(total);
          estimate=submit.disabled=quote.estimate;
          quoteLabel.textContent=(estimate?"Estimate only · No payment or submission allowed. ":"")+
            "Elapsed days "+quote.elapsed+" · Chargeable interest days on principal repaid "+quote.chargeable+
            " · Full payment interest ₹"+decimal(BigInt(quote.payoff_interest))+" · Total payable ₹"+decimal(total);
          selection();
        }catch{if(version===token)inform("Could not verify that date. Check the payment date or reload.");}
      });
    }
    selection();
  }
  form.addEventListener("submit",async event=>{
    event.preventDefault();
    if(estimate)return inform("Estimates cannot be submitted.");
    const data=Object.fromEntries(new FormData(form));
    const file=form.querySelector("[type=file]").files[0];
    if((!file && !transfer) || (file && (!["image/png","image/jpeg"].includes(file.type) || file.size>5000000)))
      return inform("Use a PNG or JPEG up to 5 MB.");
    let meta=data;
    if(!transfer){
      const {items,months,total}=selection();
      if(!total || total!==paise(data.paid))return inform("Match the payment to the selected amount.");
      meta={items,amount:String(total),receiver:form.dataset.receiver,day:data.day,utr:data.utr};
      if(loan)meta.loan=loan;
      if(options)meta.mode=data.mode;
      if(options && data.mode==="custom")meta.portion=String(paise(data.portion));
      if(advance)meta.months=months;
    }else if(!confirm("Record this confirmed external transfer? TeamFund will not send money."))return;
    const button=form.querySelector("[type=submit]");
    button.disabled=true;
    try{
      const response=await fetch(form.action,{method:"POST",credentials:"same-origin",redirect:"error",
        headers:{"Content-Type":"application/octet-stream","X-CSRF-Token":csrf.content},
        body:await frame(meta,file)});
      const result=await response.json();
      if(response.ok)location.assign(result.next);
      else inform(result.message || "Check your submission.");
    }catch{inform("Unable to confirm submission. Check the records before retrying.");}
    finally{button.disabled=false;}
  });
}

for(const form of document.querySelectorAll("form[data-cash]")){
  const amount=form.elements.amount;
  const parts=[...form.querySelectorAll("[data-cash-part]")];
  if(parts.length)form.addEventListener("input",()=>{
    const total=parts.reduce((n,input)=>n+paise(input.value),0n);
    form.querySelector("output").textContent="Allocated ₹"+(total/100n)+"."+String(total%100n).padStart(2,"0");
    amount.setCustomValidity(total && paise(amount.value)===total?"":"Match the amount to the selected months.");
  });
  const mode=form.querySelector("[data-cash-mode]");
  if(mode)mode.addEventListener("change",()=>{
    amount.max=mode.value==="interest"?mode.dataset.interest:mode.dataset.payoff;
    amount.value=mode.value==="custom"?"":amount.max;
    amount.readOnly=mode.value==="full";
  });
}
for(const date of document.querySelectorAll('form[action="/cash"] input[type="date"]')){
  date.addEventListener("input",()=>{
    for(const form of document.querySelectorAll("form[data-cash]")){
      form.querySelector("button").disabled=date.value!==form.elements.day.value;
    }
  });
}

const application=document.getElementById("loan-request");
if(application){
  const estimate=()=>{
    const output=application.querySelector("output");
    const amount=paise(application.elements.rupees.value);
    const days=termDays(application);
    output.textContent="";
    if(!amount || !application.elements.deadline.validity.valid || !application.elements.rupees.validity.valid)return;
    const date=new Date(application.dataset.day+"T00:00:00Z");
    let interest=0n;
    const anchor=date.getUTCDate();
    for(let remaining=days;remaining>0;){
      const end=new Date(Date.UTC(date.getUTCFullYear(),date.getUTCMonth()+2,0));
      end.setUTCDate(Math.min(anchor,end.getUTCDate()));
      const count=(end-date)/86400000;
      const span=Math.min(count,remaining);
      const divisor=BigInt(count)*10000n;
      interest+=(amount*BigInt(application.dataset.bps)*BigInt(span)+divisor/2n)/divisor;
      date.setUTCDate(date.getUTCDate()+span);
      remaining-=span;
    }
    const money=n=>"₹"+(Number(n)/100).toFixed(2);
    output.textContent="Estimated interest "+money(interest)+" · Total "+money(amount+interest)+
      " · Expected maturity "+date.toISOString().slice(0,10)+" if disbursed today with no early repayments.";
  };
  application.addEventListener("input",estimate);
  estimate();
}
document.querySelectorAll("[data-remaining]").forEach(el=>{
  const end=Date.now()+Number(el.dataset.remaining)*1000;
  const timer=setInterval(()=>{
    const s=Math.max(0,Math.ceil((end-Date.now())/1000));
    el.textContent=s?Math.floor(s/3600)+"h "+Math.floor(s%3600/60)+"m "+s%60+"s remaining":"Closed · refresh for results";
    if(!s)clearInterval(timer);
  },1000);
});
