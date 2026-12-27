"use strict";
// Shared time-series renderer and PNG exporter.
function bounds(series){
 let lo=Infinity,hi=-Infinity;
 for(const {data,k} of series)for(const p of data){
   if(Number.isFinite(p[k])){lo=Math.min(lo,p[k]);hi=Math.max(hi,p[k])}
 }
 if(!Number.isFinite(lo))return [0,1];
 const pad=(hi-lo)*.13||Math.max(1,hi*.05);
 const step=10**Math.floor(Math.log10((hi-lo+2*pad)/4));
 return [Math.max(lo>=0?0:-Infinity,Math.floor((lo-pad)/step)*step),Math.ceil((hi+pad)/step)*step]
}
function closest(data,t){
 let a=0,b=data.length-1;
 while(a<b){const m=(a+b)>>1;if(data[m].t<t)a=m+1;else b=m}
 return a>0&&Math.abs(data[a-1].t-t)<Math.abs(data[a].t-t)?data[a-1]:data[a]
}
const charts={};
function chart(id,series,dual=false){
 const box=$(id);if(!box.clientWidth)return;
 charts[id]={series,dual};
 if(!box.firstChild)box.innerHTML='<canvas></canvas><div class="tip" hidden></div>';
 const can=box.firstChild,tip=box.lastChild,ctx=can.getContext('2d');
 const w=box.clientWidth,h=box.clientHeight,ratio=Math.max(1,window.devicePixelRatio);
 can.width=w*ratio;can.height=h*ratio;ctx.scale(ratio,ratio);
 const left=48,right=dual&&series.length>1?48:16,top=17,bottom=34,W=w-left-right,H=h-top-bottom;
 const min=id==='cmpPlot'?series[0]?.start||0:Math.min(...series.map(s=>s.data[0]?.t||0),Infinity);
 const max=series[0]?.end??Math.max(...series.map(s=>s.data[s.data.length-1]?.t||0),min+1);
 const X=t=>left+(t-min)*W/(max-min);
 const tick=t=>max-min<20?num(t,max-min<.1?4:max-min<1?3:2)+'s':time(t).slice(max>=3600?0:3);
 const enabled=series.map(s=>s.data.some(p=>Number.isFinite(p[s.k])));
 let axes=dual?series.map(s=>bounds([s])):[bounds(series)];
 function Y(v,i){let [a,b]=axes[dual?i:0];return top+(b-v)/(b-a)*H}
 function draw(px){
  ctx.clearRect(0,0,w,h);ctx.font='12px Consolas, monospace';ctx.textBaseline='middle';ctx.lineWidth=1;
  for(let i=0;i<=4;i++){
   const yy=top+i*H/4;
   ctx.beginPath();ctx.setLineDash([4,5]);ctx.strokeStyle='#2b3442';ctx.moveTo(left,yy);ctx.lineTo(w-right,yy);ctx.stroke();
   axes.forEach(([a,b],j)=>{
    if(dual&&!enabled[j])return;
    ctx.textAlign=j?'left':'right';ctx.fillStyle='#8696ac';
    ctx.fillText(num(b-i*(b-a)/4,b-a<5?2:b-a<20?1:0),j?w-right+10:left-10,yy)
   });
  }
  let nx=Math.max(2,Math.min(8,Math.floor(W/80)));
  ctx.textAlign='center';ctx.fillStyle='#8594a9';
  if(Number.isFinite(min))for(let i=0;i<=nx;i++){
    const t=min+(max-min)*i/nx,label=tick(t);
    const half=ctx.measureText(label).width/2;
    ctx.fillText(label,Math.min(w-half-1,Math.max(half+1,X(t))),h-11)
  }
  ctx.setLineDash([]);let any=false;
  if(id!=='cmpPlot'&&series.length)window.TimeView?.paint(ctx,series[0].data,X,top,h-bottom);
  series.forEach(({k,data,color,interval},i)=>{
   let segment=[],prior;
   function stroke(){
    if(!segment.length)return;
    any=true;
    ctx.lineJoin='round';ctx.lineWidth=1.9;ctx.strokeStyle=color;ctx.fillStyle=color;ctx.beginPath();
    if(segment.length===1){ctx.arc(...segment[0],2.5,0,2*Math.PI);ctx.fill()}
    else{
     ctx.moveTo(...segment[0]);for(let j=1;j<segment.length;j++)ctx.lineTo(...segment[j]);ctx.stroke();
     if(dual){
      let gradient=ctx.createLinearGradient(0,top,0,h-bottom);
      gradient.addColorStop(0,color+'28');gradient.addColorStop(1,color+'02');ctx.fillStyle=gradient;
      ctx.lineTo(segment[segment.length-1][0],h-bottom);ctx.lineTo(segment[0][0],h-bottom);ctx.closePath();ctx.fill()
     }
    }
    segment=[];
   }
   for(const p of data){
    if(p.break_before||p.splice_before||!Number.isFinite(p[k])||(prior&&p.t-prior.t>Math.max(3,(interval||meta().interval||1)*2.5)))stroke();
    if(Number.isFinite(p[k]))segment.push([X(p.t),Y(p[k],i)]);
    prior=p;
   }
   stroke()
  });
  if(!any){ctx.textAlign='center';ctx.fillStyle='#8d9bad';ctx.fillText('暂无有效样本',w/2,h/2)}
  if(!any||px==null){tip.hidden=true;return}
  let t=min+(px-left)/W*(max-min);
  ctx.strokeStyle='#8b9fb886';ctx.lineWidth=1;ctx.beginPath();ctx.moveTo(px,top);ctx.lineTo(px,h-bottom);ctx.stroke();
  let html=max-min<20?num(t,3)+' s':time(t);
  series.forEach(({k,data,name,color,interval},i)=>{
   const p=closest(data,t);
   const tolerance=.55*(interval||meta().interval||1);
   const v=p&&Math.abs(p.t-t)<=tolerance?p[k]:null;
   if(Number.isFinite(v)){ctx.beginPath();ctx.fillStyle=color;ctx.arc(X(p.t),Y(v,i),3.5,0,Math.PI*2);ctx.fill()}
   html+=`<div style="color:${color}">${esc(name)}　${val(v,k)}${p?.simulated?' · 模拟':''}</div>`
  });
  tip.innerHTML=html;tip.hidden=false;tip.style.top='14px';tip.style.left=Math.max(3,px+tip.offsetWidth+15>w?px-tip.offsetWidth-14:px+13)+'px'
 }
 const selectable=(id==='mainPlot'||id==='framePlot')&&!meta().open&&max>min&&points.length>1;
 const axisX=e=>Math.min(w-right,Math.max(left,e.offsetX));
 can.onpointerdown=e=>{
  if(!selectable||e.button!==0)return;
  can.dragFrom=axisX(e);can.ownerRun=rid;can.setPointerCapture(e.pointerId)
 };
 can.onpointermove=e=>{
  can.px=axisX(e);draw(can.px);
  if(can.dragFrom!=null){
   tip.hidden=true;ctx.fillStyle='#6fbfff30';ctx.strokeStyle='#6fbfff';
   ctx.fillRect(can.dragFrom,top,can.px-can.dragFrom,H);ctx.strokeRect(can.dragFrom,top,can.px-can.dragFrom,H)
  }
 };
 can.onpointercancel=()=>{can.dragFrom=null;draw()};
 can.onpointerup=e=>{
  const a=can.dragFrom,b=axisX(e);can.dragFrom=null;draw();
  if(!selectable||rid!==can.ownerRun||a==null||Math.abs(a-b)<6)return;
  const seconds=x=>Math.max(min,Math.min(max,min+(x-left)*(max-min)/W));
  nav('inspect');inspection.range(seconds(Math.min(a,b)),seconds(Math.max(a,b)))
 };
 can.onpointerleave=()=>{can.px=null;draw()};
 draw(can.px)
}
function exportChart(id){
 const box=$(id),can=box.firstChild,sets=charts[id]?.series;
 if(!can||!sets?.length||!sets.some(s=>s.data.some(p=>Number.isFinite(p[s.k]))))throw Error('没有可导出曲线');
 can.onpointerleave();
 const out=document.createElement('canvas'),width=out.width=1800,pad=76,top=185+sets.length*42;
 out.height=top+Math.max(460,Math.round((width-pad*2)*can.height/can.width))+100;
 const c=out.getContext('2d');c.fillStyle='#151b24';c.fillRect(0,0,width,out.height);
 c.fillStyle=colors[0];c.font='bold 34px Segoe UI';c.fillText('PulseLab',pad,72);
 c.fillStyle='#edf3ff';c.font='bold 38px Microsoft YaHei';c.fillText(pages[page],pad+185,72);
 c.font='25px Microsoft YaHei';c.fillStyle='#a4b4c8';
 c.fillText(page==='compare'?'相对测试时间 · '+$('cmpMetric').selectedOptions[0].textContent+' · '+(sets[0].start||0)+' s 到 '+(sets[0].end==null?'末尾':sets[0].end+' s'):label(meta()),pad,130,width-2*pad);
 sets.forEach(({name,color,k},i)=>{c.fillStyle=color;c.fillText('●  '+name+'  ('+metrics[k][1]+')',pad,184+i*42,width-2*pad)});
 c.drawImage(can,pad,top,width-2*pad,out.height-top-100);
 const simulated=sets.some(s=>s.data.some(p=>p.simulated));
 const cross=sets.some(s=>s.name.includes('iOS 整屏'))&&sets.some(s=>s.name.includes('Android 前台'));
 c.fillStyle=simulated?'#ffbd73':'#97a4ba';
 c.fillText(new Date().toLocaleString()+'     横轴为当前时间轴，缺失数据以断点表示'+(cross?'   /   整屏与前台仅供趋势观察':'')+(simulated?'   /   含模拟补点，统计包含模拟值':''),pad,out.height-38);
 out.toBlob(b=>download(page+'-'+Date.now()+'.png',b))
}
