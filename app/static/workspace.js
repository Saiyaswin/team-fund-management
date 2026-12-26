"use strict";
const root = document.documentElement;

const menu = document.querySelector("#menu");
const side = document.querySelector("#side");
let trend;
function drawTrend() {
  const styles=getComputedStyle(root);
  if (trend) trend.destroy();
  const canvas = document.querySelector("#trend");
  if (!canvas || !window.Chart) return;
  Chart.defaults.color = getComputedStyle(root).getPropertyValue("--ink");
  const rows = [...document.querySelectorAll("[data-paid]")];
  trend = new Chart(canvas, {type:"bar",data:{
    labels:rows.map(row=>row.cells[0].textContent),
    datasets:["paid","pending"].map((key,i)=>({
      label:i?"Pending ₹":"Paid ₹",data:rows.map(row=>Number(row.dataset[key])/100),
      backgroundColor:styles.getPropertyValue(i?"--pending":"--paid").trim(),borderRadius:5
    }))},options:{maintainAspectRatio:false,animation:matchMedia("(prefers-reduced-motion: reduce)").matches?false:{duration:650},scales:{x:{stacked:true},y:{stacked:true,beginAtZero:true}}}});
}
drawTrend();
window.addEventListener("palettechange",drawTrend);
const small=matchMedia("(max-width:840px)");
const scrim=document.getElementById("scrim");
function navigation(open){
  side.classList.toggle("open",small.matches && open);
  root.classList.toggle("collapsed",!small.matches && !open);
  side.inert=!open;
  menu.setAttribute("aria-expanded",String(open));
  scrim.hidden=!(small.matches && open);
  if(small.matches && open)(side.querySelector("[aria-current]") || side.querySelector("a")).focus();
}
navigation(!small.matches);
small.onchange=()=>navigation(!small.matches);
menu.onclick=()=>navigation(menu.getAttribute("aria-expanded")!=="true");
scrim.onclick=()=>{navigation(false);menu.focus();};
document.addEventListener("keydown",e=>{
  if(e.key==="Escape" && side.classList.contains("open"))scrim.click();
});
for(const input of document.querySelectorAll("select[name=audience]")){
  input.onchange=()=>input.form.querySelector("fieldset").hidden=input.value!=="selected";
  input.onchange();
}
