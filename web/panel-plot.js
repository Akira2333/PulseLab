"use strict";
window.PanelPlot=(()=>{
 const colors=['#5de7bf','#80b6ff','#ffb780','#bf9afe','#f289ae','#6fd7eb','#d3e790','#eddfaa'];
 const base='#0b111b',white='#f3f7fc',dim='#92a8c2';
 function draw(canvas,d){
  const {runs,run,apl,target,metric,view,matches}=d,g=canvas.getContext('2d');
  const single=view==='curves',delta=metric==='delta';
  const source=single?run.apls.map(a=>({r:run,a,name:'APL '+a+'%'})):
   runs.map((r,i)=>({r,a:apl,name:(i+1)+'  '+(r.alias||r.model)}));
  const series=source.map(({r,a,name},i)=>({name,color:colors[i],rows:r.stages.filter(t=>t.apl===a)}));
  const measured=!single||series.some(s=>s.rows.some(t=>Number.isFinite(t.nits)));
  const X=t=>measured?t.nits:t.level,Y=t=>t[metric];
  const all=series.flatMap(s=>s.rows),has=t=>Number.isFinite(X(t))&&Number.isFinite(Y(t));
  const nice=n=>{let p=10**Math.floor(Math.log10(Math.max(n,.01)));return [1,1.5,2,2.5,3,4,5,6,8,10].find(v=>p*v>=n)*p||n};
  const maxX=measured?nice(Math.max(60,...all.map(t=>t.nits||0))/5)*5:100;
  const maxY=nice(Math.max(.35,...all.map(t=>Y(t)||0))*1.09/5)*5;
  const minY=Math.floor(Math.min(0,...all.map(t=>Y(t)||0))*5)/5;
  const x=a=>135+a/maxX*1110,y=a=>728-(a-minY)/(maxY-minY)*445;
  function line(x1,y1,x2,y2,c,w=1,dash=[]){
   g.beginPath();g.setLineDash(dash);g.moveTo(x1,y1);g.lineTo(x2,y2);g.lineWidth=w;g.strokeStyle=c;g.stroke();g.setLineDash([])
  }
  function dot(x,y,r,color){g.fillStyle=color;g.beginPath();g.arc(x,y,r,0,2*Math.PI);g.fill()}
  function text(s,x,y,n,c=white,b=false,align='left',max=1550){
   g.fillStyle=c;g.textAlign=align;g.font=(b?'bold ':'')+n+'px "Segoe UI","Microsoft YaHei"';g.fillText(String(s),x,y,max)
  }
  function rect(x,y,w,h,color){g.fillStyle=color;g.fillRect(x,y,w,h)}
  rect(0,0,1760,930,base);
  rect(0,0,12,930,colors[0]);rect(1298,213,402,570,'#111d2d');
  text('PULSELAB    /    DISPLAY POWER     +     '+(single?'APL SWEEP':'LUMINANCE MATCH'),68,66,23,colors[0],true);
  text(single?'不同白窗面积下的功耗':'同亮度功耗对比',66,140,51,white,true);
  const isDemo=(single?[run]:runs).some(r=>r.model.includes('演示'));
  text((isDemo?'合成演示   /   ':'')+(single?(run.alias||run.model):'白窗面积  '+apl+'%')+'   ·   '+(delta?'相对全黑基准的增量 ΔW':'电池侧整机功耗 W'),69,189,26,dim,false,'left',1145);
  text(single?'单机   /   '+series.length+' 种 APL':series.length+' 份记录   /   同一 APL',1692,77,26,dim,true,'right');
  text(single?new Date(run.started*1000).toLocaleString():'目标  '+num(target,2)+' nit',1692,156,34,white,true,'right');
  text(delta?'ΔW':'W',84,257,24,colors[0],true);
  for(let i=0;i<=5;i++){
   const a=i*maxX/5,b=minY+i*(maxY-minY)/5;
   line(x(0),y(b),x(maxX),y(b),'#27364b',2);
   line(x(a),y(minY),x(a),y(maxY),'#1c2a3d',1);
   text(num(b,2),113,y(b)+9,23,dim,false,'right');
   text(num(a,0)+(measured?'':'%'),x(a),773,22,dim,false,'center')
  }
  if(!single&&target>0&&target<=maxX){
   line(x(target),y(minY),x(target),250,'#a1c1df',2,[5,7]);text(num(target,1)+' nit',x(target),235,22,white,true,'center')
  }
  text(measured?'中心白窗实测亮度  /  nit':'窗口请求亮度  /  未标定',690,822,24,dim,false,'center');
  const valid=all.filter(has);
  if(!valid.length)text(measured?'没有可比较的实测亮度与功耗点':'等待有效档位',683,504,29,dim,true,'center');
  text(single?'白窗面积   /   有效测点':(delta?'目标亮度下的功耗增量':'目标亮度下的整机功耗'),1325,266,23,dim,true);
  series.forEach(({rows,name,color},i)=>{
   let prior;
   for(const row of rows){
    if(!has(row)){prior=null;continue}
    const px=x(X(row)),py=y(Y(row));
    if(prior&&px>prior.px)line(prior.px,prior.py,px,py,color,4);
    dot(px,py,10,color);dot(px,py,4,base);prior={px,py};
    if(series.length===1&&rows.length<=6)text(num(Y(row),3),px,py-19,22,color,true,'center')
   }
   const top=single?319+i*Math.min(91,422/series.length):326+113*i;
   dot(1338,top-8,7,color);text(name,1358,top,24,white,true,'left',single?202:310);
   if(single)text(rows.filter(has).length+' / '+rows.length,1666,top,23,color,true,'right');
   else{
    const result=matches[i],w=delta?result?.value:result?.system;
    if(Number.isFinite(w)){
     if(target<=maxX){dot(x(target),y(w),14,base);dot(x(target),y(w),10,color)}
     text(num(w,3)+' W',1358,top+48,34,color,true);
     text(result.kind==='exact'?'实测':'内插',1669,top+45,20,dim,false,'right')
    }else text(result?.reason||'无有效数据',1358,top+43,21,dim,false,'left',305)
   }
  });
  line(67,853,1693,853,'#25364a',2);
  const origins=[...new Set(all.filter(r=>r.nits!=null).map(t=>t.source==='mk550t'?'MK550T':'手工录入'))];
  text('黑底居中白窗   ·   同档前后黑场校验   ·   差值包含系统负载变化   ·   未通过的档位不连线',67,900,22,dim,false,'left',1220);
  text(origins.join(' + ')||'未录入 nit',1692,900,23,colors[0],true,'right')
 }
 return Object.freeze({draw,colors})
})();
