"use strict";
const csrf = document.querySelector('meta[name="csrf-token"]');
const message = document.getElementById("notice");
function inform(text) {
  message.textContent = text;
  message.hidden = false;
  message.focus();
}
for (const toggle of document.querySelectorAll(".reveal")) {
  toggle.addEventListener("click", () => {
    const input = document.getElementById(toggle.getAttribute("aria-controls"));
    input.type = input.type === "password" ? "text" : "password";
    toggle.textContent = input.type === "password" ? "Show" : "Hide";
    toggle.setAttribute("aria-label", toggle.textContent+" "+input.labels[0].textContent);
  });
}
const timer = document.getElementById("expires");
if (timer) {
  const resend = document.querySelector("#resend button");
  const expires = Date.now()+Number(timer.dataset.seconds)*1000;
  function countdown(){
    const left = Math.max(0,Math.ceil((expires-Date.now())/1000));
    const wait = Math.max(0,left-240);
    timer.textContent = timer.dataset.failed==="1" ? "No active code." : left
      ? "Expires in "+Math.floor(left/60)+":"+String(left%60).padStart(2,"0")
      : "Request a new code if needed.";
    resend.disabled = wait>0 || resend.form.dataset.busy==="1";
    resend.textContent = wait ? "Resend code in "+wait+"s" : "Resend code";
  }
  countdown();
  setInterval(countdown,1000);
}
async function confirmChange(form,data){
  const path=new URL(form.action).pathname;
  if(path==="/api/v1/records/confirm"&&!form.hasAttribute("data-reversal"))return true;
  if(!/\/(team-name|records\/confirm|rates|reminders|contributions\/approve|sandbox\/loan_rate|sandbox\/upi\/configure|admin\/\d+\/(appoint_primary|(?:grant|remove)_(?:finance|suspend)))$/.test(path))return true;
  const dialog=document.getElementById("confirm-change");
  if(!dialog || dialog.open)return false;
  const field=dialog.querySelector("input");
  const member=form.closest(".person")?.firstElementChild?.innerText || "";
  dialog.querySelector("p").textContent=form.querySelector('button[type="submit"]').textContent+" "+member+
    (path.endsWith("/appoint_primary")?" — Both primaries will have equal authority. Neither can remove the other.":"");
  if(form.hasAttribute("data-final")){
    dialog.querySelector("p").textContent=form.querySelector("button").textContent+"? This will save the reviewed records and post any payments. Changes require an audited correction.";
  }
  dialog.returnValue="";
  dialog.showModal();
  await new Promise(resolve=>dialog.addEventListener("close",resolve,{once:true}));
  const ok=dialog.returnValue==="ok";
  if(ok){data.confirmed_change=true; data.reauth=field.value;}
  field.value="";
  return ok;
}
for (const form of document.forms) {
  if (form.closest("dialog") || form.method === "get" || form.matches("[data-receiver],[data-transfer]")) continue;
  form.addEventListener("submit", async event => {
    event.preventDefault();
    const data = Object.fromEntries(new FormData(form));
    if (form.hasAttribute("data-history")) {
      if(form.dataset.busy==="1")return;
      form.dataset.busy="1";
      try{
        for(const key of Object.keys(data))delete data[key];
        data.currency="INR";
        data.rows=await window.historyEntries(form);
      }catch(error){
        form.dataset.busy="0";
        inform(error.message||"Check your entries and attachments.");
        return;
      }
    }
    if(form.hasAttribute("data-cash")){
      data.parts={};
      for(const key of Object.keys(data)){
        if(!key.startsWith("part_"))continue;
        if(data[key])data.parts[key.slice(5)]=data[key];
        delete data[key];
      }
      if(form.hasAttribute("data-claim")){if(!confirm("Submit ₹"+data.amount+" for cash verification?"))return;}
      else if(!confirm("Record ₹"+data.amount+" cash for member #"+data.member+" on "+data.day+
          (data.kind==="loan"?" as a simulated loan repayment?":"?")))return;
    }
    for (const key of ["ids","viewers"]) {
      if (form.elements.namedItem(key)) data[key] = new FormData(form).getAll(key);
    }
    if (form.id==="resend") {
      const email=document.getElementById("email");
      if (!email.reportValidity()) return;
      data.email=email.value;
      form.dataset.busy="1";
    }
    if (form.matches(".finance")) {
      try { window.prepareFinance(form,data); } catch { inform("Check allocations and the plain text receipt."); return; }
      if (form.hasAttribute("data-direct-approval")) {
        if (!confirm("Testing mode: Directly approve loan #"+data.target+" without requiring a passing vote? This closes voting and notifies the borrower and eligible voters.")) return;
        data.confirmed="confirmed";
      } else if (!confirm("Testing mode: Record this simulated action?")) return;
    }
    if (data.confirm==="archive" && !confirm("Archive these historical records? This will not post payments.")) return;
    if (data.confirm==="approve" && !confirm("Approve these contribution rules and schedule the first cycle?")) return;
    if ("confirm_password" in data && data.confirm_password !== data.password) {
      inform("Passwords must match.");
      return;
    }
    if (!await confirmChange(form,data)) return;
    if (!data.confirmed_change && form.action.includes("/admin/")) {
      const member=form.closest(".person")?.firstElementChild?.innerText || "this member";
      if (!confirm(form.querySelector("button").textContent+" — "+member+"?")) return;
    }
    const submit = form.querySelector('button[type="submit"]');
    submit.disabled = true;
    try {
      const upload=form.querySelector("[data-book]")?.files[0];
      const url=event.submitter?.hasAttribute("data-save-loan")?event.submitter.formAction:form.action;
      const res = await fetch(url, {
        method:"POST", credentials:"same-origin", redirect:"error",
        headers:{"Content-Type":upload?"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet":"application/json","X-CSRF-Token":csrf.content},
        body:upload || JSON.stringify(data)
      });
      const result = await res.json();
      if ((form.id==="resend" && (res.ok || res.status===503)) ||
          (res.status===503 && result.next==="/verify")) {
        location.replace("/verify");
        return;
      }
      if (res.ok && result.next) {
        location.assign(result.next);
        return;
      }
      inform(result.message || "Check your entries and try again.");
    } catch {
      inform("Unable to reach TeamFund. Please try again.");
    } finally {
      form.dataset.busy="0";
      submit.disabled = false;
    }
  });
}
