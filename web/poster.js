"use strict";
// Native-resolution publication canvas, independent of UI scaling and the open window.
window.PulsePoster=(()=>{
 const W=1920,H=1080,ink='#f2f7ff',muted='#a6b7cb',dim='#7f95b0',grid='#26384a';
 const type='"Segoe UI","Microsoft YaHei UI",sans-serif',fixed='Consolas,"Microsoft YaHei UI",monospace';
 const numbers='"Bahnschrift","Segoe UI",sans-serif';
 const real=Number.isFinite;
 // Archived artwork has no telemetry. Reconstruct a display contour ONLY here.
 function publication(input){
  const d=input.design;
  if(!(input.run.demo&&input.points.length===0&&d.archived==='1'))return input;
  const metric=(k,lo=0,hi=1000)=>{
   const n=Number(d[k]);
   return d[k]&&real(n)&&n>=lo&&n<=hi?n:null
  };
  const target=metric('archiveTarget',1)||165,t=metric('archiveDuration',1,86400)||1200;
  const summary={fps:metric('archiveFps'),low_1_fps:metric('archiveLow'),power_w:metric('archivePower',0,300)};
  let outline='';
  if(typeof d.archiveLine==='string'&&/^[0-9A-Za-z+/=]{8,2048}$/.test(d.archiveLine)){
   try{outline=atob(d.archiveLine)}catch{}
  }
  const points=Array.from(outline,(v,i)=>({
    t:t*i/Math.max(1,outline.length-1),is_foreground:true,
    fps:v.charCodeAt(0)===255?null:target*Math.max(.01,1-(v.charCodeAt(0)/4-9)/369)
  }));
  return {...input,rawEnd:t,points,archive:true,badge:'历史案例复排',serial:'ARCHIVE   /   001',
    caption:'汇总数值沿用原图   ·   曲线按图像轮廓近似重绘   ·   仅用于展示',
    report:{...input.report,summary,profile:{target_fps:target}},
    notes:[['测试时长',clock(t),''],['帧率档位',format(target,0),'FPS'],
      ['平均帧率 / 档位',summary.fps?format(summary.fps/target*100):'—','%'],
      ['每帧能耗估算',summary.fps&&summary.power_w?format(1000*summary.power_w/summary.fps,2):'—','mJ'],['两面峰值温差',real(d.front?.max)&&real(d.back?.max)?format(Math.abs(d.front.max-d.back.max)):'—','°C']]}
 }
 const format=(n,f=1)=>real(n)?n.toFixed(f):'—';
 function clock(s){
  const t=Math.max(0,Math.round(s||0)),two=x=>String(x).padStart(2,'0');
  return (t>=3600?two(Math.floor(t/3600))+':':'')+two(Math.floor(t/60)%60)+':'+two(t%60)
 }
 async function load(src){
  if(!src||typeof src!=='string'||!/^data:image\/(?:png|jpeg|webp);base64,/.test(src))return null;
  const im=new Image();im.src=src;
  try{await im.decode();return im}catch{return null}
 }
 function pens(c){
  function box(x,y,w,h,r,fill,edge=null){
   c.beginPath();c.roundRect(x,y,w,h,r);
   if(fill){c.fillStyle=fill;c.fill()}
   if(edge){c.strokeStyle=edge;c.lineWidth=1.5;c.stroke()}
  }
  function line(x,y,u,v,color,width=1.5,dash=[]){
   c.beginPath();c.strokeStyle=color;c.lineWidth=width;c.setLineDash(dash);
   c.moveTo(x,y);c.lineTo(u,v);c.stroke();c.setLineDash([])
  }
  function dot(x,y,r,color,edge=null,width=1){
   c.beginPath();c.arc(x,y,r,0,2*Math.PI);
   if(color){c.fillStyle=color;c.fill()}if(edge){c.strokeStyle=edge;c.lineWidth=width;c.stroke()}
  }
  function text(s,x,y,size,color=ink,weight=500,align='left',max=1800,font=type){
   c.font=weight+' '+size+'px '+font;c.textAlign=align;c.textBaseline='middle';c.fillStyle=color;
   const str=String(s??'');const w=Math.min(max,c.measureText(str).width);c.fillText(str,x,y,max);return w
  }
  function grad(x,y,u,v,...colors){
   const g=c.createLinearGradient(x,y,u,v);colors.forEach((col,i)=>g.addColorStop(i/(colors.length-1),col));return g
  }
  function img(im,x,y,w,h,r=0,cover=false){
   if(!im)return;
   const ratio=(cover?Math.max:Math.min)(w/im.width,h/im.height);
   const rw=ratio*im.width,rh=ratio*im.height,x0=x+(w-rw)/2,y0=y+(h-rh)/2;
   c.save();c.beginPath();c.roundRect(x,y,w,h,r);c.clip();c.drawImage(im,x0,y0,rw,rh);c.restore();
   return {x:x0,y:y0,w:rw,h:rh}
  }
  return {c,box,line,dot,text,grad,img}
 }
 function handset(p,x,y,accent){
  const {c,box,dot,line,grad}=p;
  c.save();c.translate(x,y);c.rotate(-.2);
  box(-110,-135,140,281,25,grad(-110,-120,30,146,'#475c72','#131e31','#3f5865'),'#8696a6');
  box(-105,-130,130,272,21,grad(-100,-127,25,146,'#344458','#142037','#253b4e'));
  box(-94,-118,78,105,20,'#101b2c','#53667b');
  for(const [dx,dy] of [[-69,-92],[-69,-46],[-34,-70]]){
   const r=dx===-34?12:20;
   dot(dx,dy,r,'#020814','#70839a',3);dot(dx,dy,r*.67,'#132038','#253852');dot(dx,dy,r*.46,'#050a16');
   dot(dx-3,dy-4,2.8,'#6dc9ef99')
  }
  dot(-34,-101,6,'#d1dfec');c.restore();c.save();c.translate(x+60,y+1);c.rotate(.16);
  box(-70,-143,142,286,25,'#050917','#9ab0c4');box(-65,-138,132,276,21,'#0e2040','#284468');
  c.save();c.beginPath();c.roundRect(-65,-138,132,276,21);c.clip();
  c.fillStyle=grad(-67,120,55,-110,'#12173a','#125880','#071424');c.fillRect(-65,-138,132,276);
  for(let i=0;i<66;i++){
    c.beginPath();c.strokeStyle=grad(-40,110,70,-78,'#2291eb88',accent+'cc','#7cb6ff55');
    c.lineWidth=1.3;c.moveTo(-80,130-i*2.2);c.bezierCurveTo(28,92-i*3.6,-32,-46+i*2.1,84,-125+i*2.25);c.stroke()
  }
  c.restore();dot(1,-126,4.3,'#010711');line(-18,130,18,130,'#ffffff99',2);c.restore()
 }
 function device(p,d,pic,accent,summary,elapsed,notes){
  const {c,box,line,dot,text,grad,img}=p;
  box(1346,116,514,872,26,grad(1346,116,1860,988,'#15263b','#111c2a','#101b2b'),grid);
  c.save();c.beginPath();c.roundRect(1346,116,514,872,26);c.clip();
  const x=1603,y=296;
  const glow=c.createRadialGradient(x,y,0,x,y,255);
  glow.addColorStop(0,accent+'38');glow.addColorStop(1,accent+'00');c.fillStyle=glow;c.fillRect(1346,116,515,383);
  for(let ix=1370;ix<1860;ix+=18)for(let iy=134;iy<471;iy+=18)dot(ix,iy,1,'#b3d6ef22');
  for(const r of [115,154,199])dot(x,y,r,null,'#94deff2b');
  for(let i=0;i<120;i++){
   const a=i*Math.PI/60,r=i%10?163:171;line(x+Math.cos(a)*158,y+Math.sin(a)*158,x+Math.cos(a)*r,y+Math.sin(a)*r,i%10?'#8aaac94d':accent+'aa')
  }
  if(pic){img(pic,1394,139,418,312,18);
   box(1380,419,445,39,0,grad(1380,419,1380,458,'#13223700','#132237'));
  }else handset(p,x,y,accent);
  c.restore();
  if(!pic)text('DUT',1378,151,18,muted,600,'left',70,fixed);
  text(pic?'':'示意图',1826,151,17,dim,500,'right');
  text(d.model||'设备未命名',1603,492,39,ink,700,'center',463);
  text(d.chip||'处理器未记录',1603,538,23,muted,500,'center',458);
  line(1380,580,1826,580,grid,2);
  text(notes?'测试摘要':'运行特征',1380,622,26,ink,650);text('METRICS',1826,622,18,dim,600,'right',170,fixed);
  const s=summary;
  const both=[d.front?.avg,d.back?.avg].every(real);
  const rows=notes||[
   ['有效前台时长',clock(elapsed),''],
   ['P99 帧时间',format(s.p99_ms,2),'ms'],
   ['帧率达标率',format(s.meet_pct),'%'],
   ['每帧能耗',format(s.mj_per_frame,2),'mJ'],
   both?['双面等权均温',format((d.front.avg+d.back.avg)/2),'°C']:['电池最高温度',format(s.battery_c),'°C']
  ];
  rows.forEach(([key,value,unit],i)=>{
   const Y=685+63*i;
   text(key,1380,Y,22,muted);text(value+(value==='—'||!unit?'':' '+unit),1826,Y+1,28,i===3?accent:ink,600,'right',240,numbers);
   if(i<4)line(1380,Y+31,1826,Y+31,'#263749')
  })
 }
 function heat(p,key,im,x,side,hot,center){
  const {c,box,text,grad,img,line,dot}=p;
  const y=760,width=612;
  box(x,y,width,228,20,grad(x,y,x+width,y+228,'#152234','#101a29'),grid);
  const t=side||{},tag=key==='front'?'正面':'背面',ok=real(t.max)||real(t.avg);
  if(im){
   const bounds=img(im,x+291,y+16,305,196,14);
   const spot=t.hotspot;
   if(spot&&[spot.x,spot.y].every(z=>real(z)&&z>=0&&z<=1)){
    const X=bounds.x+spot.x*bounds.w,Y=bounds.y+spot.y*bounds.h;
    for(const [color,w] of [['#0c1122',5],['#ffffff',2]]){
     dot(X,Y,9,null,color,w);for(const k of [-1,1]){
      line(X+6*k,Y,X+15*k,Y,color,w);line(X,Y+6*k,X,Y+15*k,color,w)
     }
    }
   }
  }else{
   const u=x+447,v=y+114;
   box(u-46,v-84,92,168,15,'#13283a','#35556e');
   for(let z=-2;z<=2;z++)line(u-32,v+z*26,u+32,v+z*26,'#2b455a');
   dot(u,v,16,null,'#6085a1',2);dot(u,v,4,'#8fa5b4')
  }
  text(tag+'最高温度',x+25,y+40,23,ink,650);
  const val=format(t.max),sz=text(val,x+23,y+103,59,ok?hot:muted,600,'left',165,numbers);
  if(real(t.max))text('°C',x+32+sz,y+103,27,hot,600);
  text(real(t.avg)?'均温  '+format(t.avg)+' °C':center?'中心点  '+format(+center)+' °C':'均温  未提供',x+25,y+155,22,ink,500,'left',254);
  const src=(t.estimated&&!String(t.method).includes('估')?'估算 · ':'')+(t.method||(im?'已导入热图':ok?'手动录入':'未提供热图'));
  const pct=t.mode==='scale'&&real(t.analysis?.coverage)?' '+format(t.analysis.coverage,0)+'%':'';
  text(src+pct,x+25,y+196,18,muted,400,'left',254)
 }
 function curves(p,input,accent,warm){
  const {c,box,line,text,grad,dot}=p;
  const {points:rows,run,report,rawEnd,exclusions=[]}=input;
  const ios=report.summary.ios_screen;
  const left=136,right=1237,top=470,bottom=675,span=right-left;
  const limit=Math.max(1,rawEnd||rows.at(-1)?.t||1),X=t=>left+t/limit*span;
  box(60,387,1254,349,22,'#101c2c',grid);
  const available=rows.filter(v=>v.is_foreground&&real(v.fps));
  const power=rows.filter(v=>v.is_foreground&&real(v.power_w));
  const range=(arr,k)=>{
    let lo=Infinity,hi=-Infinity;
    for(const el of arr){lo=Math.min(lo,el[k]);hi=Math.max(hi,el[k])}
    return arr.length?[lo,hi]:[0,1]
  };
  const [mn,mx]=range(available,'fps'),[low,high]=range(power,'power_w');
  const zero=input.design.scale==='zero';
  const fstep=zero?Math.max(1,Math.ceil(mx/4)):Math.max(1,Math.ceil((mx-mn)*.36)),pstep=zero?Math.max(.1,Math.ceil(high*2.5)/10):Math.max(.1,Math.ceil((high-low)*3.8)/10);
  const f0=zero?0:Math.max(0,Math.ceil(mx-4*fstep),Math.floor((mx+mn)/2-2*fstep));
  const p0=zero?0:Math.max(0,Math.ceil((high-4*pstep)*10)/10,Math.floor(((high+low)/2-2*pstep)*10)/10);
  const axis=(v,a,step)=>bottom-(v-a)/(4*step)*(bottom-top);
  text(ios?'iOS 整屏与电池趋势':input.archive?'帧率走势':!power.length?'帧率走势':!available.length?'整机功耗':'帧率与功耗',89,428,26,ink,650);
  const legend=(x,color,s)=>{line(x,428,x+30,428,color,4);dot(x+15,428,4.5,color);text(s,x+42,427,20,muted)};
  if(report.has_simulated)text('琥珀色区域为模拟补点',395,428,19,'#ffbd73',500);
  if(available.length)legend(power.length?884:1099,accent,ios?'整屏  FPS':'帧率  FPS');
  if(power.length)legend(1075,warm,ios?'电池估算  W':'整机功耗  W');
  for(let i=0;i<5;i++){
   const y=top+i*(bottom-top)/4;
   line(left,y,right,y,grid,1.4,[5,6]);
   if(available.length)text(format(f0+(4-i)*fstep,0),left-16,y,19,accent,500,'right',60,fixed);
   if(power.length)text(format(p0+(4-i)*pstep,1),right+16,y,19,warm,500,'left',54,fixed)
  }
  for(let i=0;i<7;i++){
   const t=limit*i/6;
   line(X(t),top,X(t),bottom,'#243344',1);
   text(clock(t),X(t),706,19,muted,400,'center',136,fixed)
  }
  c.save();c.beginPath();c.rect(left-2,top-3,span+4,bottom-top+6);c.clip();
  window.TimeView?.paint(c,rows,X,top,bottom);
  for(const cut of exclusions){
   const a=X(cut.start),w=Math.max(2,X(cut.end)-a);
   box(a,top,w,bottom-top,0,'#ff8b8b18');line(a,top,a,bottom,'#ff939580',1.5,[5,6]);line(a+w,top,a+w,bottom,'#ff939580',1.5,[5,6])
  }
  function trace(k,color,origin,step,width,fill){
   let begin=null,last=null,prev=null,py=null;
   function flush(){
    if(begin===null)return;
    if(begin===last){dot(begin,py,4.5,color);begin=null;return}
    c.lineWidth=width;c.strokeStyle=color;c.lineJoin='round';c.stroke();
    if(fill){
     c.lineTo(last,bottom);c.lineTo(begin,bottom);c.closePath();c.fillStyle=grad(0,top,0,bottom,color+'3d',color+'05');c.fill()
    }
    begin=null
   }
   for(const v of rows){
    if(v.break_before||ios&&v.splice_before||!v.is_foreground||!real(v[k])||prev&&v.t-prev.t>Math.max(3,run.interval*2.5))flush();
    if(v.is_foreground&&real(v[k])){
     last=X(v.t);const y=axis(v[k],origin,step);py=y;
     if(begin===null){begin=last;c.beginPath();c.moveTo(last-.8,y)}
     c.lineTo(last,y)
    }
    prev=v
   }
   flush()
  }
  if(available.length&&!ios){
   const target=report.profile.target_fps,ty=axis(target,f0,fstep);
   if(ty>top&&ty<bottom)line(left,ty,right,ty,accent+'57',1.6,[8,8])
  }
  trace('fps',accent,f0,fstep,3.4,true);
  trace('power_w',warm,p0,pstep,2.7,false);
  c.restore();
  if(input.design.showMarks!=='off'){
   let last=-Infinity;
   for(const mark of (report.marks||[])){
    const at=X(mark.t);
    if(at-last<145||at>right-78)continue;
    last=at;line(at,top,at,bottom,'#c6cff470',1.4,[4,6]);dot(at,top,4,ink);
    text(mark.label,at+7,top-11,16,'#c1cfdf',500,'left',Math.min(133,right-at-3))
   }
  }
  if(!available.length&&!power.length)text(ios?'没有有效整屏帧率或功率读数':'没有有效前台数据',685,565,24,muted,500,'center')
 }
 function resource(p,x,rows,k,label,mean,unit,accent,cap,interval){
  const {c,box,text,grad,line}=p;
  box(x,760,612,228,20,grad(x,760,x+612,970,'#152437','#101b29'),grid);
  text(label,x+27,805,23,ink,650);
  const width=text(format(mean),x+24,885,57,real(mean)?accent:dim,600,'left',168,numbers);
  if(real(mean))text(unit,x+34+width,900,23,accent);
  const values=rows.filter(a=>a.is_foreground&&real(a[k])).map(a=>a[k]);
  if(!values.length){text('未取得有效读数',x+28,953,19,muted);return}
  const lo=values.reduce((m,n)=>Math.min(m,n)),hi=values.reduce((m,n)=>Math.max(m,n));
  text('最低 '+format(lo)+unit+'   /   最高 '+format(hi)+unit,x+28,951,20,muted);
  const L=x+235,R=x+580;
  for(let j=0;j<=3;j++)line(L,811+j*36,R,811+j*36,grid,1,[4,5]);
  let prev=null;c.beginPath();c.strokeStyle=accent;c.lineWidth=2.6;
  for(const row of rows){
   if(!row.is_foreground||!real(row[k])){prev=null;continue}
   const a=L+(R-L)*row.t/Math.max(cap,1),b=916-100*((row[k]-lo)/(hi-lo||1));
   if(!prev||row.break_before||row.ios_sample&&row.splice_before||row.t-prev.t>Math.max(3,interval*2.5)){
    c.moveTo(a,b);
    if(row.ios_sample){c.fillStyle=accent;c.fillRect(a-2,b-2,4,4)}
   }
   c.lineTo(a,b);prev=row
  }
  c.stroke()
 }
 async function draw(input,scale=1){
  input=publication(input);
  if(![1,2].includes(scale))scale=1;
  const {design:d,run,report}=input,s=report.summary;
  const ios=s.ios_screen;
  const [icon,pic,front,back]=await Promise.all([d.icon,d.device,d.front?.image,d.back?.image].map(load));
  const cv=document.createElement('canvas');cv.width=W*scale;cv.height=H*scale;
  const c=cv.getContext('2d');c.scale(scale,scale);c.imageSmoothingQuality='high';
  const p=pens(c),{text,box,line,dot,grad,img}=p;
  const [accent,warm,hot]=d.color==='ice'?['#73caff','#dfaeff','#ff9ea0']:d.color==='volt'?['#cbfa65','#74cefa','#ff956a']:['#57f2cc','#ffb26b','#ff926d'];
  box(0,0,W,H,0,grad(0,0,1800,950,'#101e2d','#090f1c','#0a1321'));
  const glow=c.createRadialGradient(250,0,10,250,0,595);glow.addColorStop(0,'#1fbbae15');glow.addColorStop(1,'#1fbbae00');
  box(0,0,W,H,0,glow);
  for(let i=0;i<3;i++)line(63+i*14,65,76+i*14,35,accent,8);
  text(d.credit||'PulseLab',124,50,31,ink,700,'left',320);
  text('MOBILE  /  PERFORMANCE  REPORT',479,51,19,muted,500,'left',455,fixed);
  for(let j=0;j<25;j++)line(955+j*12,50,959+j*12,42,'#395264',2);
  const source=run.demo?'演示数据':ios?'iOS 整屏':'前台采样';
  const simulated=report.has_simulated||s.has_simulated;
  const badge=simulated?source+' · 含模拟补点':report.splice_count?source+' · 已拼接':source;
  text(input.badge||badge,1560,51,21,simulated?'#ffbd73':accent,600,'right',279);
  const date=new Date(run.started*1000);
  text(input.serial||((real(date.getTime())?date.toLocaleDateString('sv-SE')+'   /   ':'')+'#'+String(run.id).padStart(3,'0')),1860,51,22,muted,500,'right',280,fixed);
  line(60,89,1860,89,grid,2);
  if(icon)img(icon,60,121,115,115,25,true);
  else{
   box(60,121,115,115,25,grad(60,120,175,235,'#235d64','#0d2639'),'#396367');
   const xy=[[77,181],[96,181],[109,152],[124,205],[137,170],[145,181],[159,181]];
   c.lineJoin='round';c.beginPath();for(const [x,y] of xy)c.lineTo(x,y);c.strokeStyle=accent;c.lineWidth=6;c.stroke()
  }
  const nameW=text(d.game||'应用性能',201,151,59,ink,700,'left',765);
  line(230+nameW,128,230+nameW,178,'#395062',2);
  text(d.title||(ios?'整屏性能测试':'游戏性能测试'),256+nameW,155,32,muted,600,'left',280);
  const cond=[d.ambient?'环境 '+d.ambient+'°C':'',d.net,d.nits?d.nits+' nit':real(s.brightness_pct)?'系统亮度 '+format(s.brightness_pct,0)+'%':'',d.mode,d.quality,'时长 '+clock(input.rawEnd)].filter(Boolean);
  if(ios)cond.unshift('Core Animation',s.ios_transport==='usb'?'USB 供电':'电池低频估算');
  else if(cond.length===1)cond.unshift('目标 '+report.profile.target_fps+' FPS','采样 '+run.interval+' s');
  text(cond.join('   /   '),203,218,23,'#b4c8d7',500,'left',1094);
  function kpi(x,label,value,unit,col){
   text(label,x,282,23,muted,600);
   const width=text(value,x-3,339,69,col,650,'left',286,numbers);
   if(value!=='—')text(unit,x+width+12,352,25,col,550)
  }
  kpi(62,ios?'整屏平均帧率':'平均帧率',format(s.fps,input.archive?1:2),'FPS',accent);
  if(ios&&s.frame_source!=='external')kpi(499,'整屏采样窗低 1%',format(s.sample_low_1_fps,2),'FPS',ink);
  else kpi(499,ios?'外部逐帧 1% Low':'逐帧 1% Low',format(s.low_1_fps,input.archive?1:2),'FPS',ink);
  if(ios&&s.ios_transport==='usb')kpi(932,'帧率稳定性',format(s.fps_stability_pct,1),'%',warm);
  else kpi(932,ios?'电池端平均功率估算':'整机平均功耗',format(s.power_w,3),'W',warm);
  for(const x of [451,885])line(x,276,x,357,grid,2);
  curves(p,input,accent,warm);
  const resources=ios&&!real(s.cpu_pct)&&!real(s.gpu_pct)?[
   ['front',front,60,'battery_pct','末次电量读数',input.points.reduce((v,r)=>r.is_foreground&&real(r.battery_pct)?r.battery_pct:v,null),accent,'%'],
   ['back',back,702,'battery_c','电池温度峰值',s.battery_c,warm,'°C']
  ]:[['front',front,60,'cpu_pct','整机 CPU 平均占用',s.cpu_pct,accent,'%'],['back',back,702,'gpu_pct','GPU 平均占用',s.gpu_pct,warm,'%']];
  for(const [side,im,x,k,name,v,col,unit] of resources){
   if(d.layout==='thermal'||d[side]&&d.layout!=='resources'||input.archive)heat(p,side,im,x,d[side],hot,input.archive?(side==='front'?d.archiveFront:d.archiveBack):null);
   else resource(p,x,input.points,k,name,v,unit,col,input.rawEnd,run.interval)
  }
  const notes=ios?[
   ['有效采集时长',clock(s.foreground_s),''],['整屏帧率窗口',format(s.sample_fps_count,0),'个'],
   ['采样窗低 1%',format(s.sample_low_1_fps,2),'FPS'],['目标达标率',format(s.sample_meet_pct,1),'%'],
   s.frame_source==='external'?['外部帧时间 P99',format(s.p99_ms,2),'ms']:['最长连续低帧',format(s.low_streak_s,1),'s']
  ]:input.notes;
  device(p,d,pic,accent,s,s.foreground_s,notes);
  const edits=window.TimeView?.describe(report);
  line(60,1012,1860,1012,grid);
  const caption=ios?[edits||'全程','整屏统计含系统界面，无法归属单个应用',s.frame_source==='external'?'逐帧数据来自导入文件':'低 1% 需 100 个实测窗口']:
   [edits||'全程',s.active+' 个前台样本','有效放电 '+clock(s.seconds),'达标线 '+format(report.profile.target_fps*.95,1)+' FPS'];
  text(input.caption||caption.join('   ·   '),61,1043,19,muted,500,'left',1040);
  text(d.note||(ios?'PULSELAB     /     iOS  '+({usb:'USB',wifi:'WI-FI'}[s.ios_transport]||'CORE ANIMATION'):'PULSELAB     /     ANDROID PERFORMANCE'),1860,1043,19,muted,500,'right',708,d.note?type:fixed);
  return cv
 }
 return Object.freeze({draw})
})();
