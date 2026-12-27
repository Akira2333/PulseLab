"use strict";
window.QualityEngine=(()=>{
 const canvas=(w,h)=>{const c=document.createElement('canvas');c.width=w;c.height=h;return c};
 const fit=(ctx,img,x,y,w,h,box={x:0,y:0,w:1,h:1})=>{
  const bw=box.w*img.width,bh=box.h*img.height,s=Math.min(w/bw,h/bh);
  ctx.drawImage(img,box.x*img.width,box.y*img.height,bw,bh,x+(w-bw*s)/2,y+(h-bh*s)/2,bw*s,bh*s)
 };
 function view(img,aspect){
  const k=img.width/img.height,w=Math.min(1,aspect/k),h=Math.min(1,k/aspect);
  return {x:(1-w)/2,y:(1-h)/2,w,h}
 }
 function area(box,region,shift={x:0,y:0}){
  const r=region||{x:0,y:0,w:1,h:1};
  return {x:box.x+(r.x+shift.x)*box.w,y:box.y+(r.y+shift.y)*box.h,w:r.w*box.w,h:r.h*box.h}
 }
 function prepare(a,b,roi){
  const aspect=a.width/a.height,ar=b.width/b.height;
  const boxes=[view(a,aspect),view(b,aspect)];
  const width=Math.floor(Math.min(1280,1280*aspect,a.width,b.width*boxes[1].w));
  const height=Math.round(width/aspect);
  if(Math.min(width,height)<64)throw Error('共同比较区域过小，请改用完整画面');
  const scale=Math.abs(ar/aspect-1);
  const samples=[a,b].map((image,i)=>{
   const ctx=canvas(width,height).getContext('2d',{willReadFrequently:true});
   ctx.imageSmoothingQuality='high';fit(ctx,image,0,0,width,height,boxes[i]);
   return ctx.getImageData(0,0,width,height)
  });
  return {boxes,width,height,scale,roi,samples}
 }
 function compare(job,signal){
  return new Promise((resolve,reject)=>{
   if(signal?.aborted)return reject(Error('已取消'));
   const worker=new Worker('/quality-worker.js'),timeout=setTimeout(()=>stop('计算超时，请缩小画面'),20000);
   const cancel=()=>stop('已取消');
   function stop(err,report){
    worker.terminate();clearTimeout(timeout);signal?.removeEventListener('abort',cancel);
    if(err)reject(Error(err));else resolve(report)
   }
   signal?.addEventListener('abort',cancel,{once:true});
   worker.onerror=()=>stop('画质计算模块不可用，请检查安装目录');
   worker.onmessage=({data})=>stop(data.error,data.report);
   const [a,b]=job.samples;
   worker.postMessage({a,b,roi:job.roi},[a.data.buffer,b.data.buffer])
  })
 }
 function gate(report,job,rows){
  const reasons=[];
  if(job.scale>.04)reasons.push('两图宽高比相差超过 4%，请先统一视野或裁切同一范围');
  const kind=s=>s==='external'?'camera':s==='recording'?'recording':s==='demo'?'demo':'screenshot';
  if(kind(rows[0].source)!==kind(rows[1].source))reasons.push('图像采集路径不同，请使用同源画面对照');
  if(rows[0].scene&&rows[1].scene&&rows[0].scene!==rows[1].scene)reasons.push('场景名称不一致，请核对场景');
  if(reasons.length){
   report.status='inconclusive';report.direction='unknown';report.summary='不可比较';report.score=null;report.comparable=false;
   report.reasons.unshift(...reasons);report.regions.forEach(r=>{r.score=null;r.label='复核区'})
  }
  if(rows[0].w!==rows[1].w||rows[0].h!==rows[1].h)report.reasons.push('已统一采样尺寸，重采样可能引入细节差异');
  if(rows.some(r=>r.source==='external'))report.reasons.push('外部拍摄需排查对焦、曝光和屏幕摩尔纹');
  return report
 }
 function diagram(soft){
  const c=canvas(1280,720),g=c.getContext('2d');
  g.fillStyle='#101e30';g.fillRect(0,0,c.width,c.height);
  const colors=['#64e6c2','#82b4fe','#ffbd83','#b29aff','#e9f4f5'];
  for(let i=0;i<90;i++){g.fillStyle='#1c3042';g.fillRect(0,i*16,1280,1);g.fillRect(i*16,0,1,720)}
  const label=(s,x,y,t=19,col='#b5cedd')=>{g.fillStyle=col;g.font='600 '+t+'px Consolas';g.fillText(s,x,y)};
  label('PULSELAB    /    OPTICAL RESOLUTION',54,61,23,'#70ebca');label('TEST CHART     01',995,61,20);
  for(let i=0;i<5;i++){
   const x=54+i*239;g.fillStyle=colors[i];g.fillRect(x,98,217,18);
   for(let j=0;j<217;j+=2*(i+1))g.fillRect(x+j,127,i+1,80);
   label('0'+(i+1)+'  /  '+(i+1)+'PX',x,238)
  }
  for(let i=0;i<3;i++){
   const x=229+i*410,y=451;g.save();g.translate(x,y);g.strokeStyle=colors[i];
   for(let j=0;j<240;j++){
    g.rotate(Math.PI/120);g.lineWidth=1+(i*.5);g.beginPath();g.moveTo(27,0);g.lineTo(155-(j%5)*3,0);g.stroke()
   }
   g.fillStyle='#142132';g.beginPath();g.arc(0,0,58,0,7);g.fill();label('0'+(i+1),-21,13,36,colors[i]);g.restore()
  }
  for(let i=0;i<72;i++){g.fillStyle='hsl(204,18%,'+(7+i*1.15)+'%)';g.fillRect(54+i*16.3,650,16.4,23)}
  if(!soft)return c;
  const out=canvas(1280,720),ctx=out.getContext('2d');ctx.filter='blur(1.4px)';ctx.drawImage(c,0,0);return out
 }
 return Object.freeze({canvas,fit,area,prepare,compare,gate,diagram})
})();
