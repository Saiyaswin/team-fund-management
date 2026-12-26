const window={},fs=require("fs"),assert=require("assert");
const qrcode=require("../app/static/vendor/qrcode.js");
const pixels=new Set(),ctx={fillRect(x,y,w,h){
 if(this.fillStyle==="white"){pixels.clear();return;}
 for(let i=y;i<y+h;i++)for(let j=x;j<x+w;j++)pixels.add(i+","+j);
}};
const canvas={getContext:()=>ctx},link={dataset:{intent:process.argv[2]},
 getAttribute(){return this.href},setAttribute(k,v){this.href=v},removeAttribute(){delete this.href}};
const share={value:"200",dataset:{share:"1"}},form={querySelectorAll:()=>[share],querySelector:q=>q==="output"?{}:null,addEventListener(k,f){this[k]=f}};
form.dataset={};
form.hasAttribute=()=>false;
form.querySelectorAll=q=>q==="[data-share]"?[share]:[];
form.querySelector=q=>q==="output"?{}:q==="canvas"?canvas:q==="a[data-intent]"?link:null;
const document={getElementById:id=>({"upi-proof":form,"upi-link":link,"upi-qr":canvas})[id],querySelectorAll:q=>q.startsWith("form[data-receiver]")?[form]:[]};
eval(fs.readFileSync("app/static/finance.js","utf8"));
// Sample the drawn pixels and read ISO QR version 4/5 M byte mode, two interleaved blocks.
function decode(){
 const n=canvas.width/4-8;
 assert([33,37].includes(n));
 const sample=(r,c)=>+pixels.has((18+r*4)+","+(18+c*4));
 const mask=((sample(n-3,8)<<2)|(sample(n-4,8)<<1)|sample(n-5,8))^5;
 let bits=[],up=true;
 for(let j=n-1;j>0;j-=2){
  if(j===6)j--;
  for(let i=0;i<n;i++)for(let c of [j,j-1]){
   const r=up?n-i-1:i;
   if(r===6||c===6||(r<9&&c<9)||(r<9&&c>=n-8)||(r>=n-8&&c<9)||(Math.abs(r-n+7)<=2&&Math.abs(c-n+7)<=2))continue;
   const t=r*c%2+r*c%3;
   const flip=[(r+c)%2,r%2,c%3,(r+c)%3,((r>>1)+Math.floor(c/3))%2,t,t%2,(r*c%3+(r+c)%2)%2][mask]===0;
   bits.push(sample(r,c)^flip);
  }
  up=!up;
 }
 let data="";
 for(let k=0;k<2;k++)for(let j=k;j<(n===33?64:86);j+=2)data+=bits.slice(j*8,j*8+8).join("");
 assert.equal(data.slice(0,4),"0100");
 let size=parseInt(data.slice(4,12),2),out="";
 for(let i=0;i<size;i++)out+=String.fromCharCode(parseInt(data.slice(12+8*i,20+8*i),2));
 return out;
}
for(const a of ["200.00"]){
 share.value=a;form.input();
 const decoded=decode();
 assert.equal(decoded,link.href);assert.equal(decoded,link.dataset.intent+"&am="+a);
 console.log(decoded);
}
share.value="";form.input();assert(canvas.hidden && !link.href);

// Drive the actual repayment form handlers and decode the rendered QR for each mode.
const options={dataset:{principal:"100000",interest:"5000"},querySelector:()=>({})};
const original=form.querySelector;
form.querySelector=q=>q==="[data-repayment]"?options:original(q);
form.dataset.loan="1";
form.elements={mode:{},day:{addEventListener(){}},paid:{validity:{valid:true}},
  interestPaid:{value:"25.25",validity:{valid:true}},portion:{value:"175.25",validity:{valid:true}}};
eval(fs.readFileSync("app/static/finance.js","utf8"));
for(const [mode,amount] of [["interest","25.25"],["full","1050.00"],["custom","225.25"]]){
  form.elements.mode.value=mode;
  form.input();
  assert.equal(decode(),link.dataset.intent+"&am="+amount);
  assert.equal(decode(),link.href);
}
options.dataset={principal:"50000",interest:"0",factor:"3500",remainder:"140000",divisor:"280000"};
form.elements.portion.value="200.00";
for(const [mode,amount] of [["full","506.25"],["custom","202.50"]]){
  form.elements.mode.value=mode;
  form.input();
  assert.equal(decode(),link.dataset.intent+"&am="+amount);
  assert.equal(decode(),link.href);
}
options.dataset={principal:"100000",interest:"0",factor:"3500",remainder:"155000",divisor:"310000"};
form.elements.mode.value="full";
form.input();
assert.equal(decode(),link.dataset.intent+"&am=1011.29");
assert.equal(decode(),link.href);
