"use strict";
window.QualityDesk=(()=>{
 const E=window.QualityEngine;
 const types={android:'安卓直采',manual:'导入截图',probe:'随机取样',external:'外摄原图',recording:'录屏帧',demo:'合成校准'};
 const demo=[{id:-1,name:'校准卡 · 原始'},{id:-2,name:'校准卡 · 模糊'}].map(v=>({...v,source:'demo',w:1280,h:720,scene:'合成校准'}));
 let items=[],ids=[],frames=[],job=null,report=null,roi=null,view=null,generation=0,request=0,controller,anchor=null,editing,anchorRun=0,loaded=false,working=false;
 const pair=()=>ids.map(id=>items.find(x=>x.id===id)).filter(Boolean);
 const msg=s=>{$('qMessage').hidden=!s;$('qMessage').textContent=s};
 function runOptions(){
  const available=workspaceRuns().filter(x=>!x.open);
  if(anchorRun&&!available.some(v=>v.id===anchorRun))anchorRun=0;
  choice($('qRun'),option(0,'独立画面库 · 不关联测试')+available.map(v=>option(v.id,label(v))).join(''),anchorRun)
 }
 const updateExport=()=>{
  for(const id of ['qSavePoster','qSaveCrop','qSaveJson','qWipeOpen'])$(id).disabled=!report||working
 };
 function invalidate(){
  generation++;controller?.abort();controller=null;
  report=null;view=null;job=null;anchor=null;
  updateExport();$('qRegions').replaceChildren();$('qRows').replaceChildren();
  $('qState').className='tag dim';$('qState').textContent='等待计算';$('qSummary').textContent='';
  $('qZoom').textContent='';$('qGeom').textContent='';
  for(const suffix of ['A','B'])$('qCrop'+suffix).width=1
 }
 function release(){
  for(const fr of frames)fr.close?.();
  frames=[]
 }
 async function bitmap(row){
  if(row.source==='demo')return E.diagram(row.id===-2);
  const base=await api('quality-get',{id:row.id});
  const bytes=Uint8Array.from(atob(base),ch=>ch.charCodeAt(0));
  return createImageBitmap(new Blob([bytes],{type:'image/png'}))
 }
 const rowTitle=r=>r.name+(r.scene?' · '+r.scene:'')+(r.id>0?'  #'+r.id:'');
 function captureLabel(image){
  if(!Number.isFinite(image.stamp))return '';
  const uncertainty=Number.isFinite(image.uncertainty_s)?' ± '+num(image.uncertainty_s,3):'';
  return '约 '+num(image.stamp,3)+uncertainty+' 秒'
 }
 function paint(box=view){
  if(!job||frames.length!==2)return;
  frames.forEach((img,i)=>{
   const cv=$(i?'qCanvasB':'qCanvasA'),ctx=cv.getContext('2d');
   const ratio=job.width/job.height;
   cv.width=1280;cv.height=Math.round(1280/Math.max(1.28,ratio));
   const dh=Math.min(cv.height,cv.width/ratio),dw=ratio*dh,x=(cv.width-dw)/2,y=(cv.height-dh)/2;
   cv.viewport={x,y,w:dw,h:dh};
   E.fit(ctx,img,x,y,dw,dh,job.boxes[i]);
   if(!box)return;
   const dx=i?(report?.shift.dx||0)/job.width:0,dy=i?(report?.shift.dy||0)/job.height:0;
   const local=E.area(job.boxes[i],box,{x:dx,y:dy});
   const outline=region=>ctx.strokeRect(x+(region.x+dx)*dw,y+(region.y+dy)*dh,dw*region.w,dh*region.h);
   ctx.strokeStyle=i?'#8fbaff':'#58f6c2';ctx.lineWidth=4;
   if(roi&&report&&box===view&&view!==roi){
    outline(report.roi);
    ctx.strokeStyle='#ffca88';ctx.setLineDash([10,6])
   }
   outline(box);
   const zoom=$(i?'qCropB':'qCropA');zoom.width=740;zoom.height=502;
   const g=zoom.getContext('2d');g.imageSmoothingEnabled=false;
   E.fit(g,img,0,0,740,502,local);
   g.fillStyle='#07111dce';g.fillRect(0,0,55,48);g.fillStyle=ctx.strokeStyle;g.font='bold 28px Consolas';g.fillText(i?'B':'A',18,33)
  });
  if(box)$('qZoom').textContent='A 区域 '+Math.round(box.w*frames[0].width)+' × '+Math.round(box.h*frames[0].height)+' px · 最近邻放大'+(roi&&report&&box===view&&view!==roi?' · 实线为统计选区，虚线为放大区':'')
 }
 function explain(){
  const r=report;
  $('qState').textContent={difference:'存在差异',similar:'变化较小',inconclusive:'不可比较'}[r.status];
  $('qState').className='tag '+(r.status==='similar'?'':r.status==='difference'?'demo':'dim');
  $('qSummary').textContent=[r.summary,...r.reasons].join('。')+(r.status==='similar'&&!roi?'。小范围变化容易被全图平均，请框选地砖、衣料等纹理复查。':'');
  $('qRows').innerHTML=r.metrics.map(m=>'<tr>'+[m.label+(m.unit?' '+m.unit:''),num(m.ref,m.digits),num(m.value,m.digits),(m.delta>0?'+':'')+num(m.delta,m.digits)].map(t=>'<td>'+esc(t)+'</td>').join('')+'</tr>').join('');
  $('qGeom').textContent=(roi?'选区':'全图')+' · '+job.width+' × '+job.height+'　偏移 '+r.shift.dx+' / '+r.shift.dy+' px';
  $('qRegions').replaceChildren();
  if(roi){
   const restore=document.createElement('button');
   restore.textContent='统计选区';
   restore.onclick=()=>{view=roi;paint()};
   $('qRegions').appendChild(restore)
  }
  for(const [i,b] of r.regions.entries()){
   const btn=document.createElement('button');btn.textContent='区域 '+(i+1);btn.title=b.label+' · 点击切换放大预览';
   btn.onclick=()=>{view=b;paint()};$('qRegions').appendChild(btn)
  }
  updateExport();paint()
 }
 async function analyze(region=null){
  if(frames.length!==2)return;
  invalidate();const seq=generation;
  roi=region;job=E.prepare(...frames,roi);paint(roi);
  $('qState').textContent='分析中…';controller=new AbortController();
  try{
   const out=await E.compare(job,controller.signal);
   if(seq!==generation)return;
   report=E.gate(out,job,pair());view=roi||report.regions[0]||{x:.33,y:.33,w:.34,h:.34};
   explain()
  }catch(e){if(seq===generation){$('qState').textContent='计算失败';msg(e.message)}}
 }
 function installSelection(cv){
  const position=e=>{
   const r=cv.getBoundingClientRect(),b=cv.viewport,clamp=v=>Math.max(0,Math.min(1,v));
   return [clamp(((e.clientX-r.left)*cv.width/r.width-b.x)/b.w),clamp(((e.clientY-r.top)*cv.height/r.height-b.y)/b.h)]
  };
  const region=e=>{const [x,y]=position(e),[a,b]=anchor;return {x:Math.min(a,x),y:Math.min(b,y),w:Math.abs(a-x),h:Math.abs(b-y)}};
  cv.onpointerdown=e=>{if(e.button||!report)return;anchor=position(e);cv.setPointerCapture(e.pointerId)};
  cv.onpointermove=e=>{if(anchor){const b=region(e);if(b.w&&b.h)paint(b)}};
  cv.onpointercancel=()=>{anchor=null;paint()};
  cv.onpointerup=protect(async e=>{
   if(!anchor)return;const b=region(e);anchor=null;
   if(b.w*job.width<26||b.h*job.height<26){paint();return}
   await analyze(b)
  });
  cv.ondblclick=protect(()=>analyze())
 }
 async function select(a,b){
  invalidate();release();const seq=generation;
  ids=[a,b].filter(Boolean);
  const rows=pair();$('qEmpty').hidden=items.length>0;$('qDesk').hidden=!items.length;
  if(!items.length)return;
  $('qPool').innerHTML=items.map(r=>'<button data-item="'+r.id+'" title="'+esc(rowTitle(r))+'" class="'+(r.id===a?'isA':r.id===b?'isB':'')+'">'+(a===r.id?'A　':b===r.id?'B　':'')+esc(r.name)+'</button>').join('');
  const opts=items.map(r=>option(r.id,rowTitle(r))).join('');
  $('qPair').innerHTML=['A','B'].map((letter,i)=>{
   const r=rows[i];
   return '<article><header><b>'+letter+'</b><select aria-label="'+letter+' 画面" data-side="'+i+'">'+(r?'':option(0,'导入下一张图片'))+opts+'</select><button data-info="'+i+'" '+(r&&r.id>0?'':'disabled')+'>编辑</button></header><canvas id="qCanvas'+letter+'"></canvas><div class="qdetail">'+(r?esc([types[r.source],r.w+' × '+r.h,r.scene,r.run?'测试 #'+r.run:'',captureLabel(r)].filter(Boolean).join('　/　')):'等待对比画面')+'</div></article>'
  }).join('');
  all('#qPair select').forEach((s,i)=>s.value=ids[i]||0);installSelection($('qCanvasA'));
  const local=[];
  try{
   for(const r of rows){local.push(await bitmap(r));if(seq!==generation)return}
   frames=local;
   if(rows.length===2)await analyze();
   else if(rows.length){
    const cv=$('qCanvasA');cv.width=1280;cv.height=720;E.fit(cv.getContext('2d'),frames[0],0,0,1280,720);
    $('qState').textContent='缺少 B 图';$('qSummary').textContent='导入另一台设备的同场景截图'
   }
  }finally{if(frames!==local)for(const img of local)img.close?.()}
 }
 async function library(prefer=[],keep=false){
  const token=++request;
  const visible=new Set(workspaceRuns().map(run=>run.id));
  const src=(await api('quality-list')).filter(image=>!image.run||visible.has(image.run));
  if(token!==request)return;
  const byRun=src.filter(x=>x.run===anchorRun&&anchorRun);
  items=anchorRun?[...byRun,...src.filter(x=>x.run!==anchorRun)]:src;
  loaded=true;$('qDemo').textContent='校准样张';
  const valid=new Set(src.map(r=>r.id));
  const order=[...new Set([...prefer,...(keep?ids:[]),...items.map(r=>r.id)])].filter(i=>valid.has(i));
  msg(anchorRun?'关联测试 #'+anchorRun+' · 已留存 '+byRun.length+' 张。'+(byRun.length?'可与库内其他机型交叉对比。':'下列画面来自其他测试或独立库。导入图片后即可关联本次测试。'):'');
  await select(order[0],order[1])
 }
 async function addFiles(files){
  if(working||!files.length)return;
  if(files.length>12)throw Error('每批最多 12 张图片');
  const run=anchorRun,source=$('qKind').value,scene=$('qScene').value.trim(),added=[],bad=[];
  working=true;updateExport();$('qAdd').disabled=true;
  try{
   for(const f of files){
    msg('正在导入 '+(added.length+bad.length+1)+' / '+files.length);
    let img;
    try{
     if(!['image/png','image/jpeg','image/webp'].includes(f.type)||f.size>20*1024**2)throw Error('只支持 20 MiB 内 PNG、JPG 或 WebP');
     img=await createImageBitmap(f);
     if(img.width*img.height>16e6||Math.min(img.width,img.height)<64)throw Error('短边至少 64 像素，最多 1600 万像素');
     let png;
     if(f.type==='image/png'){
      png=await new Promise((resolve,reject)=>{const fr=new FileReader();fr.onload=()=>resolve(fr.result.split(',')[1]);fr.onerror=()=>reject(Error('图片读取失败'));fr.readAsDataURL(f)})
     }else{
      const c=E.canvas(img.width,img.height);c.getContext('2d').drawImage(img,0,0);png=c.toDataURL().split(',')[1]
     }
     added.push(await api('quality-add',{run,source,scene,name:f.name.replace(/\.[^.]+$/,'').slice(0,80)||'导入画面',png}))
    }catch(e){bad.push(f.name+' · '+e.message)}finally{img?.close()}
   }
   if(added.length)await library(added.length===1&&ids[0]>0?[ids[0],added[0]]:added);
   if(bad.length)msg('已导入 '+added.length+' 张。'+bad.join(' / '))
  }finally{working=false;$('qAdd').disabled=false;updateExport()}
 }
 function snapshot(){
  if(!report||working)throw Error('请等待对比分析完成');
  return {rows:pair(),report,roi,view,frames,boxes:job.boxes}
 }
 on('qFiles',e=>{const files=[...e.target.files];e.target.value='';return addFiles(files)},'change');
 for(const id of ['qStart','qAdd'])on(id,()=>$('qFiles').click());
 for(const id of ['qDemo','qExample'])on(id,()=>{
  if(working)return;
  if(ids[0]===-1||ids[0]===-2){$('qDemo').textContent='校准样张';return library()}
  request++;items=demo;loaded=true;msg('合成校准卡 · B 图施加模糊，仅演示算法。点击「返回画面库」恢复。');
  $('qDemo').textContent='返回画面库';return select(-1,-2)
 });
 on('qRun',async e=>{anchorRun=+e.target.value;$('qDemo').textContent='校准样张';await library()},'change');
 on('qSwap',()=>{if(ids.length===2)return select(ids[1],ids[0])});
 on('qReset',()=>analyze());
 on('qPool',e=>{const id=+e.target.dataset.item;if(id&&!ids.includes(id))return select(ids[0],id)});
 on('qPair',e=>{
  const i=Number(e.target.dataset.side),id=+e.target.value;
  if(!id)return;
  if(ids[1-i]===id)return ids.length===2?select(ids[1],ids[0]):select(ids[0]);
  return select(i?ids[0]:id,i?id:ids[1])
 },'change');
 on('qPair',e=>{
  const btn=e.target.closest('[data-info]');if(!btn)return;
  editing=pair()[+btn.dataset.info];if(!editing)return;
  $('qEditName').value=editing.name;$('qEditScene').value=editing.scene;
  $('qDetails').textContent=types[editing.source]+' · SHA-256 '+editing.digest;
  $('qEdit').showModal()
 });
 on('qNameForm',async e=>{
  e.preventDefault();await api('quality-rename',{id:editing.id,name:$('qEditName').value,scene:$('qEditScene').value});
  $('qEdit').close();await library([],true)
 },'submit');
 on('qDelete',async()=>{if(!confirm('从画面库移除这张图片？原始文件不受影响。'))return;
  await api('quality-remove',{id:editing.id});$('qEdit').close();await library([],true)
 });
 on('qRaw',async()=>{const id=editing.id,bytes=Uint8Array.from(atob(await api('quality-get',{id})),c=>c.charCodeAt(0));download('原图-'+id+'.png',new Blob([bytes],{type:'image/png'}))});
 const wipe=()=>{
  const d=snapshot(),c=$('qWipe').querySelector('canvas'),p=$('qWipe').querySelector('input').value/100;
  c.width=1550;c.height=810;const g=c.getContext('2d');g.imageSmoothingEnabled=false;
  const [a,b]=window.QualityReport.areas(d);E.fit(g,d.frames[0],0,0,c.width,c.height,a);
  g.save();g.beginPath();g.rect(p*c.width,0,c.width,c.height);g.clip();E.fit(g,d.frames[1],0,0,c.width,c.height,b);
  g.restore();g.fillStyle='#56e6bd';g.fillRect(p*c.width,0,3,c.height)
 };
 on('qWipeOpen',()=>{wipe();$('qWipe').showModal()});$('qWipe').querySelector('input').oninput=protect(wipe);
 for(const [id,mode] of [['qSaveJson','json'],['qSaveCrop','crop'],['qSavePoster','poster']])on(id,()=>window.QualityReport.save(snapshot(),mode));
 on('qualityEntry',async()=>{
  const owner=rid,serial=live();
  if(serial){
   if(!confirm('截取并保存当前前台画面到本机画面库？请避开通知和个人信息。'))return;
   const id=await api('capture',{id:owner,serial,library:true});loaded=false;toast('画面 #'+id+' 已留存，结束后可对比');return
  }
  await window.Studio?.flush();anchorRun=owner;loaded=false;$('qDemo').textContent='校准样张';nav('fidelity')
 });
 const el=$('fidelity');
 el.ondragover=e=>e.preventDefault();el.ondrop=protect(e=>{e.preventDefault();return addFiles([...e.dataTransfer.files])});
 function refresh(){
  runOptions();
  if(!loaded){loaded=true;library().catch(e=>{loaded=false;msg(e.message)})}
 }
 return Object.freeze({refresh,library,update:()=>{loaded=false},getRun:()=>anchorRun})
})();
