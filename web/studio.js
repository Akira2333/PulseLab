"use strict";
// The editing surface is optional. A missing renderer never disables acquisition.
window.Studio=(()=>{
 const fields=all('[data-design]'), assetKeys=['device','icon','front','back'];
 const appNames={'com.tencent.tmgp.sgame':'王者荣耀','com.tencent.tmgp.dfm':'三角洲行动','com.tencent.tmgp.pubgmhd':'和平精英','com.miHoYo.Yuanshen':'原神','com.miHoYo.hkrpg':'崩坏：星穹铁道'};
 const games=[...Object.values(appNames),'鸣潮','绝区零','英雄联盟手游','暗区突围','穿越火线','金铲铲之战'];
 let selection=null,doc=null,loading='',activeRequest=0,painting=0,cutting=false,previewTimer;
 const current=()=>doc?.id===rid?doc:null;
 const idkey=()=>[rid,meta().revision||0,meta().open].join('/');
 const title=(x)=>String(x||'').trim().replace(/[\u0000-\u001f\\:*?"<>|/]/g,'-').slice(0,64);
 const status=msg=>{$('designStatus').textContent=msg;$('discardDesign').hidden=msg!=='保存失败'&&msg!=='请检查输入范围'};
 function menu(id,items){$(id).innerHTML=[...new Set(items.filter(Boolean))].map(x=>option(x,x)).join('')}
 function defaults(run,h){
  if(run.ios_screen)return {model:h.market_name||run.model,chip:h.soc||'',
   game:(run.name||'').replace(/^\[iOS 整屏\]\s*/, '')||'整屏测试',title:'整屏性能测试',net:iosLink(run,points)};
  const game=appNames[run.package]||run.name?.split(' · ')[0]||run.package||'应用性能';
  return {model:h.market_name||run.model,chip:h.soc||'',game}
 }
 function updateOptions(d){
  const run=meta(),h=d.report.hardware,ios=!!(run.ios_screen||d.report.summary.ios_screen);
  const archive=run.demo&&!d.raw_samples&&d.design.archived==='1';
  $('archiveFacts').hidden=!archive;
  document.querySelector('[data-design="layout"]').disabled=!!archive;
  $('designMessage').textContent=archive?'历史图复排模式。下方汇总值可编辑，曲线为原图的近似轮廓，无逐秒原始样本。':'';
  menu('phoneList',[d.design.model,h.market_name,...workspaceRuns().map(r=>r.model)]);
  menu('gameList',[d.design.game,...games,...workspaceRuns().map(r=>appNames[r.package])]);
  for(const el of fields)el.value=d.design[el.dataset.design]??'';
  assets(d);
  $('paperRun').textContent=(run.demo?'演示数据':d.imported?'导入工程':'本地会话')+'  /  #'+run.id;
  $('paperAudit').innerHTML=kv('原始设备',h.market_name||run.model)+(ios?kv('采样范围','iOS 整屏 · Core Animation'):kv('应用包名',run.package||'跟随前台'))+
   kv('当前 / 原始样本',d.report.summary.samples+' / '+d.raw_samples)+kv('时间轴',window.TimeView?.describe(d)||'原始全程');
  $('proofInfo').textContent=archive?'16 : 9   /   历史图复排　·　仅展示，不计入测试统计':
   '16 : 9   /   PNG　·　'+(ios?'iOS 整屏与电池端估算':'当前时间轴的前台数据')+'　·　'+num(d.report.summary.foreground_s,1)+' 秒';
 }
 function assets(d){
  for(const [id,labels] of [['brandFiles',['设备图片','游戏图标']],['heatFiles',['正面热图','背面热图']]]){
   $(id).replaceChildren();
   labels.forEach((name,i)=>{
    const thermal=id==='heatFiles',k=assetKeys[i+(thermal?2:0)],entry=d.design[k],src=thermal?entry?.image:entry;
    const row=document.createElement('div');row.className='uploadRow';
    const btn=document.createElement('button');btn.type='button';btn.dataset.asset=k;
    const extra=thermal&&entry?'最高 '+num(entry.max)+' °C · 平均 '+num(entry.avg)+' °C':src?'点击更换':thermal?'图像分析 / 手动录入':'PNG / JPG / WebP';
    btn.innerHTML='<i>+</i><span>'+name+'<small>'+esc(extra)+'</small></span>';
    if(src&&/^data:image\/(?:jpeg|png|webp);base64,[A-Za-z0-9+/=]+$/.test(src)){
     btn.firstChild.style.backgroundImage='url("'+src+'")';btn.firstChild.textContent=''
    }
    row.append(btn);
    btn.onclick=protect(()=>{
     if(thermal){
      if(!window.Thermal)throw Error('热成像分析模块未加载，请检查安装文件');
      window.Thermal.open({side:k,value:entry||null,onSave:obj=>setAsset(d,k,obj)})
     }else{
      const input=document.createElement('input');input.type='file';input.accept='image/png,image/jpeg,image/webp';
      input.onchange=protect(async()=>{if(input.files[0])setAsset(d,k,await raster(input.files[0],k==='icon'?420:1400))});
      input.click()
     }
    });
    if(entry){
     const del=document.createElement('button');del.textContent='×';del.className='square';del.title='移除'+name;
     del.onclick=()=>{if(confirm('移除'+name+'和相关设置？'))setAsset(d,k,null)};
     row.append(del)
    }
    $(id).append(row)
   })
  }
  const surfaces=[d.design.front,d.design.back].filter(v=>Number.isFinite(v?.avg));
  $('heatSummary').innerHTML=surfaces.length===2?kv('双面等权均温',num((surfaces[0].avg+surfaces[1].avg)/2)+' °C'):''
 }
 function setAsset(d,k,obj){
  if(d!==current())return;
  if(obj)d.design[k]=obj;else delete d.design[k];
  assets(d);changed(d)
 }
 async function raster(file,max){
  if(!['image/png','image/jpeg','image/webp'].includes(file.type)||file.size>16*1024**2)throw Error('请使用不超过 16 MiB 的 PNG、JPG 或 WebP');
  const image=await createImageBitmap(file);
  try{
   if(image.width*image.height>48e6)throw Error('图片超过 4800 万像素，请缩小后导入');
   const scale=Math.min(1,max/Math.max(image.width,image.height));
   const c=document.createElement('canvas');c.width=Math.max(1,Math.round(image.width*scale));c.height=Math.max(1,Math.round(image.height*scale));
   c.getContext('2d').drawImage(image,0,0,c.width,c.height);
   return c.toDataURL('image/webp',.94)
  }finally{image.close()}
 }
 function changed(d){
  d.dirty++;status('尚未保存');
  clearTimeout(previewTimer);previewTimer=setTimeout(()=>preview(d),100);
  clearTimeout(d.timer);d.timer=setTimeout(()=>save(d).catch(e=>toast(e.message)),650)
 }
 async function save(d){
  if(!d)return;
  clearTimeout(d.timer);
  while(d.pending)await d.pending;
  if(page==='studio'&&d===current()&&fields.some(el=>!el.validity.valid)){
   status('请检查输入范围');throw Error('数值超出范围，请检查测试条件或旧图汇总值')
  }
  if(!d.dirty)return;
  const count=d.dirty;
  if(current()===d)status('保存中…');
  const job=api('edit',{id:d.id,revision:d.revision,action:'design',design:d.design});
  d.pending=job;
  try{
   const result=await job;
   d.revision=result.revision;d.dirty-=count;
   if(d===current()){
    meta().revision=d.revision;status(d.dirty?'尚未保存':'已保存');
   }
  }catch(err){if(d===current())status('保存失败');throw err}
  finally{d.pending=null}
 }
 function scene(d){
  return {run:d.run,points:d.data,report:d.report,design:d.design,exclusions:d.exclusions,rawEnd:d.display_end??d.raw_end}
 }
 async function preview(d){
  if(d!==current()||page!=='studio')return;
  const seq=++painting;
  try{
   if(!window.PulsePoster)throw Error('未找到报告渲染器');
   const canvas=await PulsePoster.draw(scene(d),1);
   if(seq!==painting||d!==current())return;
   $('paper').getContext('2d').drawImage(canvas,0,0);
   $('paperEmpty').hidden=true
  }catch(e){if(seq===painting)placeholder(e.message)}
 }
 function placeholder(text){
  $('paperEmpty').textContent=text;$('paperEmpty').hidden=false
 }
 function cutState(){
  const bound=meta().frame_source==='external';
  const d=current(),enabled=d&&!cutting&&!meta().open&&!bound;
  const sel=inspection.selection();
  const any=points.some(p=>p.t>=sel.start&&p.t<=sel.end);
  const allSelected=any&&sel.selected&&points[0].t>=sel.start&&last().t<=sel.end;
  const info=window.TimeView?.describe(d)||(d?.has_simulated?'含模拟补点':'');
  $('cut').disabled=!enabled||!sel.selected||!any||allSelected;
  $('uncut').disabled=!enabled||!d.can_undo;
  $('recut').disabled=!enabled||!d.can_redo;
  $('uncutAll').disabled=!enabled||!(d.exclusions.length||d.splice_count||d.simulate_count);
  const hasFrames=bound&&sel.hasIntervals;
  $('reportCsv').disabled=cutting||sel.drafting||!any;
  $('frameSelectionData').disabled=cutting||sel.drafting||!hasFrames;
  for(const id of ['reportHtml','reportJson'])$(id).disabled=cutting||sel.drafting||!(any||hasFrames);
  $('fromInspect').disabled=cutting;
  $('cutCount').dataset.simulation=String(!!d?.has_simulated);
  $('cutCount').textContent=bound?'编辑前请移除逐帧绑定':meta().open?'停止采集后可编辑':cutting?'正在更新时间轴…':
   sel.drafting?'点「选取」应用输入的时间范围':allSelected?'请至少保留一个采样点':sel.selected&&!any?'选区内没有样本，请调整或双击查看全程':d?.exclusions.length?info+' · 点「全部恢复」后可重新框选处理':info||''
 }
 function chooseCut(){
  const d=current(),{start,end,selected}=inspection.selection();
  if(!d||cutting||meta().open||meta().frame_source==='external'||!selected)return;
  const chosen=points.filter(p=>p.t>=start&&p.t<=end);
  if(!chosen.length||points.length===chosen.length)throw Error('请选中一段数据，并至少保留一个采样点');
  const support=points.filter(p=>(p.t<start||p.t>end)&&!p.simulated&&!p.battery_simulated&&!p.error).length;
  const first=chosen[0]===points[0],tail=chosen.at(-1)===last();
  selection={d,start,end,revision:d.revision};
  $('cutRange').textContent=num(start,3)+' – '+num(end,3)+' 秒　/　选中 '+chosen.length+' 个点　/　所有轨道同步处理';
  $('spliceHint').textContent=(first?'后段前移到起点。':tail?'时间轴在选区前的最后一个采样点结束。':
   '后段前移，接缝保留一个采样间隔（约 '+meta().interval+' 秒）。')+'保留其余 '+(points.length-chosen.length)+' 个点的读数，按新时长统计。';
  $('simulateCut').disabled=!support;
  $('simulateHint').textContent=support?(chosen.length===1||support===1?'单点无法还原波动，按其余有效读数的均值补齐。':'按剩余 '+support+' 个原始点的均值和方差随机补齐。')+'图表和导出会标注模拟数据，不用于续航预测。':'选区外没有原始样本。请缩小选区或撤销之前的模拟补点。';
  $('cutNote').textContent='保留原始记录，支持撤销与重做。';
  if(meta().ios_screen||d.report?.summary.ios_screen){
   $('simulateCut').disabled=true;
   $('simulateHint').textContent='iOS 电池与整屏帧率异步更新，无法模拟补齐。';
   $('spliceHint').textContent+='电池能量不跨接缝积分。';
  }
  $('cutDialog').showModal()
 }
 const modal=$('cutDialog');
 modal.oncancel=e=>{if(cutting)e.preventDefault()};
 modal.onclose=()=>{selection=null};
 function pending(value){
  cutting=value;
  if(modal.open){
   for(const btn of modal.querySelectorAll('button'))btn.disabled=value;
   if(value)$('cutNote').textContent='正在更新曲线与统计…';
   else modal.close()
  }
  cutState()
 }
 async function cut(action,mode){
  const d=current();
  if(cutting)return;
  const selected=action==='exclude'?selection:null;
  if(!d||meta().open||action==='exclude'&&(!selected||selected.d!==d||selected.revision!==d.revision)){
   if(modal.open)modal.close();
   throw Error('会话已更新，请重新选择区间')
  }
  if(action==='restore'&&!confirm('恢复原始时间轴和全部样本？仍可撤销本次恢复。'))return;
  pending(true);
  try{
   await save(d);
   const edit=selected?{mode,start:selected.start,end:selected.end}:{};
   const changed=await api('edit',{id:d.id,revision:d.revision,action,...edit});
   delete compareCache[d.id];resetForecast();
   if(d.id===rid){
    // Invalidate outstanding interval reports before any control can export the old range.
    activeRequest++;loading='';inspection.invalidate();
    try{await sync()}catch(err){await sync()}
    if(d.id===rid&&meta().revision!==changed.revision)await sync();
    if(d.id===rid&&page==='inspect')inspection.update()
   }
   toast(({undo:'已撤销',redo:'已重做',exclude:mode==='splice'?
    '拼接完成 · 当前时长 '+num(changed.display_end,2)+' 秒':'已模拟补点，时长保持不变',restore:'已恢复原始全程'})[action])
  }finally{pending(false)}
 }
 on('cut',chooseCut);
 on('spliceCut',()=>cut('exclude','splice'));
 on('simulateCut',()=>cut('exclude','simulate'));
 async function read(){
  if(!['studio','inspect'].includes(page))return;
  const id=rid,run=meta(),signature=idkey(),d=current();
  if(d&&(d.pending||d.dirty||d.revision===(run.revision||0))&&!run.open){
   if(page==='inspect')cutState();
   else if(!d.shown||!$('paperEmpty').hidden){updateOptions(d);d.shown=true;preview(d)}
   return
  }
  if(loading===signature)return;
  const seq=++activeRequest;loading=signature;doc=null;
  for(const name of ['paperOptions','saveDesign','posterExport','enlargePaper','projectExport'])$(name).disabled=true;
  if(page==='inspect')cutState();
  if(!id||run.open){
   for(const field of fields)field.value='';
   for(const key of ['paperAudit','proofInfo','brandFiles','heatFiles','heatSummary','paperRun','designMessage','designStatus','phoneList','gameList'])$(key).replaceChildren();
   $('archiveFacts').hidden=true;
   $('paper').getContext('2d').clearRect(0,0,$('paper').width,$('paper').height)
  }
  placeholder(!id?'打开一个已结束的会话，或导入工程':run.open?'停止采集后即可编辑并导出报告':'正在载入报告…');
  try{
   if(!id||run.open)return;
   const [item,report]=await Promise.all([api('project',{id}),api('report',{id})]);
   if(id!==rid||seq!==activeRequest)return;
   if(item.revision!==(run.revision||0)||item.revision!==(report.revision??item.revision)){
    setTimeout(()=>sync().catch(err=>toast(err.message)),80);return
   }
   doc={...item,id,run,report,data:points,dirty:0,design:{...defaults(run,report.hardware),...item.design}};
   for(const name of ['paperOptions','saveDesign','posterExport','enlargePaper','projectExport'])$(name).disabled=false;
   status('');cutState();
   if(page==='inspect')inspection.update();
   if(page==='studio'){updateOptions(doc);doc.shown=true;await preview(doc)}
  }catch(err){if(seq===activeRequest){placeholder('无法载入 · '+err.message);toast(err.message)}}
  finally{if(seq===activeRequest)loading=''}
 }
 async function fileAPI(op,data){
  const raw=op==='project-import';
  const resp=await fetch('/api/'+op,{method:'POST',headers:{Authorization:'Bearer '+key,'Content-Type':raw?'application/octet-stream':'application/json'},body:raw?data:JSON.stringify(data)});
  if(!resp.ok)throw Error((await resp.json()).error||'工程文件处理失败');
  return raw?(await resp.json()).data:resp.blob()
 }
 async function writeImage(){
  const d=current();if(!d)return;
  $('posterExport').disabled=true;
  try{
   await save(d);
   const cv=await PulsePoster.draw(scene(d),+$('outputScale').value);
   const blob=await new Promise(resolve=>cv.toBlob(resolve,'image/png'));
   if(!blob)throw Error('无法生成图片，请切换为 HD');
   download(title(d.design.model)+'-'+title(d.design.game)+'-'+d.id+'.png',blob)
  }finally{$('posterExport').disabled=!current()}
 }
 for(const btn of all('[data-tab]'))btn.onclick=()=>{
  for(const tab of all('[data-tab]'))tab.classList.toggle('active',tab===btn);
  for(const pane of all('[data-pane]'))pane.hidden=pane.dataset.pane!==btn.dataset.tab
 };
 for(const field of fields)field.addEventListener('input',()=>{
  const d=current();if(!d)return;if(!field.validity.valid){status('请检查输入范围');return}d.design[field.dataset.design]=field.value.trim();changed(d)
 });
 for(const [name,action] of Object.entries({uncut:'undo',recut:'redo',uncutAll:'restore'}))on(name,()=>cut(action));
 document.addEventListener('keydown',e=>{
  if(page!=='inspect'||!(e.ctrlKey||e.metaKey)||document.querySelector('dialog[open]')||/INPUT|SELECT|TEXTAREA/.test(e.target.tagName))return;
  if(!['KeyZ','KeyY'].includes(e.code))return;
  e.preventDefault();$(e.shiftKey||e.code==='KeyY'?'recut':'uncut').click()
 });
 on('fromMonitor',()=>nav('studio'));on('fromInspect',()=>nav('studio'));
 on('backInspect',()=>nav('inspect'));on('fromFrames',()=>nav('inspect'));
 on('studioImport',()=>$('projectFile').click());
 on('projectFile',async e=>{
  const f=e.target.files[0];e.target.value='';if(!f)return;
  if(f.size>128*1024**2)throw Error('工程文件超过 128 MiB');
  if(current())await save(current());
  $('studioImport').disabled=true;
  try{
   const id=await fileAPI('project-import',f);
   await openRun(id);nav('studio');toast('工程已作为独立会话导入')
  }finally{$('studioImport').disabled=false}
 },'change');
 on('projectExport',async()=>{
  const d=current();if(!d)return;
  await save(d);
  download(title(d.design.game)+'-'+d.id+'.pulselab',await fileAPI('project-export',{id:d.id}))
 });
 const presetKeys=['title','credit','net','ambient','nits','mode','quality','color','layout','scale','showMarks'];
 on('presetSave',async()=>{
  if(!current())return;
  const data=Object.fromEntries(presetKeys.map(k=>[k,current().design[k]||'']));
  await api('design-preset',{values:data});
  toast('已保存条件和排版，不含机型、游戏、热图和测试值')
 });
 on('presetUse',async()=>{
  const d=current();if(!d)return;
  const data=await api('design-preset');if(d!==current())return;
  if(!data)throw Error('请先保存一套预设');
  for(const k of presetKeys)if(typeof data[k]==='string')d.design[k]=data[k].slice(0,90);
  updateOptions(d);changed(d)
 });
 on('discardDesign',async()=>{
  const d=current();if(!d||d.pending||!confirm('放弃当前未保存的更改，重新载入这个会话？'))return;
  clearTimeout(d.timer);clearTimeout(previewTimer);activeRequest++;doc=null;loading='';status('');await sync()
 });
 on('saveDesign',async()=>{if(current()){await save(current());status('已保存')}});
 on('posterExport',writeImage);
 on('enlargePaper',async()=>{
  const d=current();if(!d)return;
  const cv=await PulsePoster.draw(scene(d),2),target=$('paperZoom').querySelector('canvas');
  target.width=cv.width;target.height=cv.height;target.getContext('2d').drawImage(cv,0,0);$('paperZoom').showModal()
 });
 window.addEventListener('beforeunload',e=>{if(doc?.dirty){e.preventDefault();e.returnValue=true}});
 return Object.freeze({current,cutState,flush:()=>save(current()),marksChanged:async()=>{const d=current();if(d){d.report=await api('report',{id:d.id});d.shown=false}},refresh:()=>read().catch(err=>toast(err.message))})
})();
