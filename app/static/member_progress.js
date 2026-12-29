"use strict";
(() => {
  const form=document.getElementById("member-progress");
  if(!form)return;
  const month=form.elements.progress_month;
  const year=form.elements.progress_year;
  function limitMonths(){
    const current=Number(form.dataset.current);
    for(const option of month.options){
      option.disabled=(year.value==="2025" && Number(option.value)<9) ||
        (year.selectedIndex===0 && Number(option.value)>current);
    }
    if(month.selectedOptions[0]?.disabled)month.value=year.value==="2025"?"9":String(current);
  }
  limitMonths();
  form.addEventListener("change",event=>{
    limitMonths();
    form.action=event.target.name==="performance_year"?"/member#performance":"/member#member-progress";
    form.requestSubmit();
  });
  if(!window.Chart)return;
  const amount=new Intl.NumberFormat("en-IN",{style:"currency",currency:"INR"});
  const motion=matchMedia("(prefers-reduced-motion: reduce)");
  const charts=[];
  function render(){
    for(const chart of charts.splice(0))chart.destroy();
    const css=getComputedStyle(document.documentElement);
    const color=name=>css.getPropertyValue("--"+name).trim();
    const ink=color("ink"),paid=color("paid"),pending=color("pending");
    const animation=motion.matches?false:{duration:650};
    for(const ring of form.querySelectorAll("[data-ring]")){
      const values=[Number(ring.dataset.collected),Number(ring.dataset.remaining)];
      charts.push(new Chart(ring,{type:"doughnut",data:{labels:["Paid","Pending"],datasets:[{
        data:values,backgroundColor:[paid,pending],borderColor:color("sheet"),borderWidth:3,hoverOffset:5
      }]},options:{animation,maintainAspectRatio:false,cutout:"75%",layout:{padding:5},
        plugins:{legend:{display:false},tooltip:{callbacks:{label:ctx=>
          ctx.label+" · "+amount.format(ctx.raw/100)+" ("+(100*ctx.raw/(values[0]+values[1])).toFixed(1)+"%)"}}}}}));
    }
    const canvas=document.getElementById("performance-chart");
    if(!canvas)return;
    const rows=Array.from(form.querySelectorAll("[data-count]"));
    const eligible=rows.map(row=>Number(row.dataset.eligible));
    const full=rows.map(row=>Number(row.dataset.count));
    const labels=rows.map(row=>row.cells[0].textContent);
    const zeroMarkers={id:"monthState",afterDatasetsDraw(chart){
      const ctx=chart.ctx;
      ctx.save();
      ctx.textAlign="center";
      ctx.font="bold 16px system-ui";
      full.forEach((n,i)=>{
        if(!n){
          ctx.fillStyle=eligible[i]?paid:ink;
          ctx.fillText(eligible[i]?"•":"–",chart.scales.x.getPixelForTick(i),chart.scales.y.bottom-6);
        }
      });
      ctx.restore();
    }};
    charts.push(new Chart(canvas,{type:"bar",plugins:[zeroMarkers],data:{labels,datasets:[{
      data:full,label:"Fully paid",borderRadius:6,backgroundColor:paid,barPercentage:.78
    }]},options:{animation,maintainAspectRatio:false,interaction:{mode:"index",intersect:false},
      plugins:{legend:{display:false},tooltip:{callbacks:{label:ctx=>{
        const i=ctx.dataIndex;
        return eligible[i]?full[i]+" fully paid · "+eligible[i]+" eligible":"No eligible dues";
      }}}},scales:{x:{ticks:{color:ink,autoSkip:false,maxRotation:65,callback:i=>labels[i].slice(0,3)},grid:{display:false}},
        y:{ticks:{precision:0,color:ink},beginAtZero:true,suggestedMax:Math.max(1,...eligible),grid:{color:color("edge")}}}}}));
  }
  render();
  window.addEventListener("palettechange",render);
  motion.addEventListener("change",render);
})();
