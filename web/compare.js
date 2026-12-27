"use strict";
// Comparison shares the workbench's library and point cache. Keep collection scopes explicit.
const compare=(()=>{
 let epoch=0,section='main',start=0,end=null,sourceKey='',summary=null,cacheKey='',draft=false;
 const finite=Number.isFinite;
 const serialFor=id=>Object.keys(state.sessions).find(s=>state.sessions[s].id===id);
 const scope=(r,data)=>r.ios_screen?'iOS 整屏 · '+iosLink(r,data):'Android 前台';
 const available=(r,data,k)=>!r.ios_screen?!Object.hasOwn(iosOnly,k):iosChannels.includes(k)&&
  !(iosLink(r,data)==='USB'&&['power_w','current_ma'].includes(k));
 const selection=()=>{
  const list=$('runs');
  const html=workspaceRuns().map(r=>{
   const i=selected.indexOf(r.id);
   return `<label style="--c:${colors[i]||colors[0]}" class="${i>=0?'isSelected':''}">
    <input type="checkbox" data-run="${r.id}" ${i>=0?'checked':''}><span>${esc(label(r))}</span>${r.open?'<i class="led" title="采集中"></i>':''}</label>`
  }).join('');
  if(list.dataset.content===html)return;
  const focused=document.activeElement?.dataset.run,top=list.scrollTop;
  list.innerHTML=html;list.dataset.content=html;
  if(focused)list.querySelector('[data-run="'+focused+'"]')?.focus({preventScroll:true});
  list.scrollTop=top
 };
 function options(rows){
  const ios=rows.some(r=>r.ios_screen),android=rows.some(r=>!r.ios_screen);
  const mixed=ios&&android,el=$('cmpMetric');
  const title=k=>!ios?metrics[k][0]:!mixed?iosMetricName(k):k==='fps'?'帧率趋势':k==='power_w'?'放电功率趋势':metrics[k][0];
  const html=Object.keys(metrics).filter(k=>mixed||(ios?iosChannels.includes(k):!Object.hasOwn(iosOnly,k))).map(k=>
    option(k,title(k)+' · '+metrics[k][1]+(mixed?(iosOnly[k]?' · 仅 iOS':!iosChannels.includes(k)?' · 仅 Android':''):''))).join('');
  choice(el,html,el.value);
  const k=el.value;
  $('cmpCount').textContent=rows.length+' / 4';
  let note=rows.length?'':'请勾选测试记录，最多选择 4 条。';
  if(ios){
   note=mixed?'Android 测量前台图层，iOS 测量整屏 Core Animation。仅供观察趋势，请勿据此排名。':
    'iOS 为整屏 Core Animation，包含系统界面。电池读数按设备更新节奏记录。';
   if(mixed&&iosOnly[k])note='此指标仅 iOS 提供，Android 不参与此曲线。';
   if(k==='app_cpu_pct')note='应用 CPU 以单核 100%（iOS）或全核 100%（Android）计算，百分比口径不同。';
   if(mixed&&!iosChannels.includes(k))note='此指标仅 Android 提供，iOS 不参与此曲线。';
   if(k==='power_w')note='功率按有效放电时长加权。iOS 为电池端低频估算，USB 连接不提供放电功率。'
  }
  $('cmpScope').textContent=note;
  $('cmpScope').hidden=!note;
  return k
 }
 async function load(r){
  const previous=compareCache[r.id];
  if(previous&&!r.open&&previous.length===r.samples)return previous;
  const known=r.open&&previous||[];
  const more=await api('points',{id:r.id,after:known[known.length-1]?.seq??-1});
  return known.concat(more)
 }
 const sections={
  main:['帧率 FPS','功率 W','电池 °C','CPU %','GPU %','有效放电'],
  stability:['采样窗低 1%','达标率','稳定性','最长低帧','逐帧 1% Low','P99 ms'],
  frames:['逐帧来源','外部 FPS','平均 ms','P95 ms','P99 ms','1% Low','0.1% Low','超预算'],
  resource:['CPU %','GPU %','应用 CPU %','内存 MiB','应用 RSS','整机下 / 上行'],
  io:['渲染器 %','分块单元 %','磁盘读 / 写','应用下 / 上行','应用收 / 发包'],
  energy:['放电 W','有效放电','能量 Wh','mJ / 帧','电池 °C','功率样本']
 };
 const hints={
  main:'整屏与前台图层分别统计。帧率缺失处留空，0 FPS 表示有效静止。',
  stability:'采样窗低 1% 按实测窗口计算，逐帧 1% Low 按帧间隔计算。两者至少需要 100 个对应样本。率值按有效窗口计数。',
  frames:'外部 FPS = 选区内完整逐帧间隔数 ÷ 逐帧覆盖秒数，与整屏 FPS 独立。逐帧 1% 和 0.1% Low 分别需要至少 100 和 1000 个间隔。超预算按该记录的目标 FPS 计算。',
  resource:'iOS 应用 CPU 按单核为 100%，Android 按全核为 100%。iOS 内存为估算值。网速单位为 KiB/s。',
  io:'iOS 的渲染器与分块单元利用率为整机读数。磁盘与网络仅统计目标应用。实时值取最新采样，结束后显示有效读数均值。',
  energy:'USB 供电期间没有放电功率。iOS 使用低频电池更新估算能量，不换算每帧能耗。'
 };
 function cells(r,source){
  const live=r.open,ios=!!r.ios_screen,point=source.at(-1)||{},s=live?point:r;
  const datum=(v,detail='',style='')=>`<td class="${style}">${esc(v)}<small>${esc(detail)}</small></td>`;
  const pct=v=>finite(v)?num(v)+'%':'—';
  const seconds=v=>finite(v)?num(v)+' s':'—';
  const watts=datum(available(r,source,'power_w')?num(s.power_w,2):'—',ios?iosLink(r,source)==='USB'?'USB 供电':'低频估算':'电池端');
  const temperature=datum(num(s.battery_c),live?'当前':'峰值');
  const duration=datum(!live&&r.seconds>0?time(r.seconds):'—');
  switch(section){
   case 'stability':{
    const frames=window.PerformanceDesk.frameLabel(r);
    const count=(n,unit)=>finite(n)?n+' '+unit:'—';
    return [
     datum(num(r.sample_low_1_fps,2),count(r.sample_fps_count,'窗'),'metricLow'),
     datum(pct(r.sample_meet_pct),finite(r.target_fps)?'目标 '+r.target_fps:''),
     datum(pct(r.fps_stability_pct),'中位数 ±20%'),
     datum(seconds(r.low_streak_s),finite(r.fps_floor)?'< '+r.fps_floor+' FPS':''),
     datum(num(r.low_1_fps,2),live?'结束后统计':frames,'frameLow'),
     datum(num(r.p99_ms,2),count(r.intervals,'帧间隔'))
    ].join('')
   }
   case 'frames':return [
    datum(window.PerformanceDesk.frameLabel(r),finite(r.intervals)?r.intervals+' 个间隔':''),
    datum(num(r.frame_present_fps,2),r.frame_source==='external'&&r.intervals?'覆盖 '+num(r.frame_span_s,3)+' s':''),
    datum(num(r.frame_mean_ms,2)),datum(num(r.p95_ms,2)),datum(num(r.p99_ms,2)),
    datum(num(r.low_1_fps,2),'FPS','frameLow'),datum(num(r.low_01_fps,2),'FPS','frameLow'),
    datum(pct(r.frame_budget_miss_pct),finite(r.target_fps)?'目标 '+r.target_fps:'')
   ].join('');
   case 'resource':return [
    datum(num(s.cpu_pct)),datum(num(s.gpu_pct)),datum(num(s.app_cpu_pct),ios?'单核':'全核'),
    datum(num(s.mem_mb,0),ios?'已用估算':'已用'),
    datum(num(live?s.app_rss_mb:s.app_rss_max,1),live?'MiB':'峰值 MiB'),
    datum(num(s.rx_kbs)+' / '+num(s.tx_kbs),'KiB/s')
   ].join('');
   case 'io':return [
    datum(num(s.gpu_renderer_pct)),datum(num(s.gpu_tiler_pct)),
    datum(num(s.ios_read_kbs)+' / '+num(s.ios_write_kbs),'KiB/s'),
    datum(num(s.ios_app_rx_kbs)+' / '+num(s.ios_app_tx_kbs),'KiB/s'),
    datum(num(s.ios_app_rx_pps)+' / '+num(s.ios_app_tx_pps),'包/s')
   ].join('');
   case 'energy':return [
    watts,duration,datum(!live&&r.seconds>0?num(r.wh,4):'—'),
    datum(ios?'—':num(s.mj_per_frame,2)),temperature,datum(live?'—':num(r.power_samples,0))
   ].join('');
   default:return [datum(num(s.fps),ios?'整屏 CA':'前台图层'),watts,temperature,
    datum(num(s.cpu_pct)),datum(num(s.gpu_pct)),duration].join('')
  }
 }
 function tableRow(r,source,i){
  const live=r.open;
  const unit=scope(r,source);
  const stateText=live?'实时值':(start||end!==null)?'选区统计':'全程统计';
  const name=r.name.replace(/^\[iOS 整屏\]\s*/,'');
  const stopping=state.sessions[serialFor(r.id)]?.stopping;
  const action=live?`<button data-stop="${r.id}" ${stopping?'disabled':''}>${stopping?'停止中':'停止'}</button>`:
   `<button class="square" title="删除会话" aria-label="删除会话 #${r.id}" data-delete="${r.id}">${icon('trash')}</button>`;
  return `<tr>
   <td><span class="dot" style="background:${colors[i]}"></span><button data-open="${r.id}" class="bare" title="${esc(label(r))}">${esc(r.model)} · #${r.id}</button><small>${esc(name)}</small></td>
   <td>${esc(unit)}<small>${live?'<i class="led"></i> ':''}${stateText}</small></td>
   ${cells(r,source)}<td>${action}</td>
  </tr>`
 }
 function render(rows,pointsByRun,k){
  const sets=rows.map((r,i)=>{
   const data=pointsByRun[i],allowed=available(r,data,k);
   const reason=allowed?'无读数':r.ios_screen&&iosChannels.includes(k)?'USB 不提供':'不支持';
   const valid=allowed&&data.some(p=>Number.isFinite(p[k]));
   const title=r.model+' #'+r.id+' · '+scope(r,data);
   return {k,color:colors[i],name:title+(valid?'':' · '+reason),data:allowed?data:[],interval:r.interval||1,valid,start,end}
  });
  $('cmpLegend').innerHTML=sets.map(s=>
   `<span class="${s.valid?'':'cmpMissing'}"><i class="dot" style="background:${s.color}"></i>${esc(s.name)}</span>`).join('');
  $('exportCompare').disabled=!sets.some(s=>s.valid);
  chart('cmpPlot',sets);
  $('table').innerHTML=rows.length?`<table aria-label="测试会话对比"><thead><tr>
    <th>测试会话</th><th>采集范围</th>${sections[section].map(x=>"<th>"+x+"</th>").join("")}<th>操作</th>
    </tr></thead><tbody>${rows.map((r,i)=>tableRow(r,pointsByRun[i],i)).join('')}</tbody></table>`:''
 }
 function rangeReset(){
  start=0;end=null;draft=false;
  $('cmpFrom').value='0';$('cmpTo').value=''
 }
 function rangeKey(rows){
  return JSON.stringify([rows.map(r=>[r.id,r.revision,r.open]),start,end])
 }
 function outputs(allow){
  for(const id of ['cmpExport','cmpJson'])$(id).disabled=!allow||draft
 }
 async function refresh(){
  selection();
  const rows=selected.map(id=>meta(id)).filter(r=>r.id),k=options(rows),request=++epoch;
  const key=JSON.stringify(rows.map(r=>[r.id,r.revision,r.open]));
  if(key!==sourceKey){rangeReset();sourceKey=key;summary=null}
  const archived=rows.length>=2&&rows.every(r=>!r.open);
  $('cmpSelection').hidden=$('cmpReport').hidden=!archived;
  for(const id of ['stability','frames'])$('cmpSections').querySelector('[data-stat='+id+']').disabled=rows.some(r=>r.open);
  if(rows.some(r=>r.open)&&['stability','frames'].includes(section))section='main';
  const snapshotKey=rangeKey(rows);
  const needsData=archived&&(!summary||cacheKey!==snapshotKey);
  if(needsData){
   $('cmpRange').textContent='正在计算…';
   $('table').replaceChildren();outputs(false);$('exportCompare').disabled=true
  }
  const args={ids:rows.map(r=>r.id),start,end};
  let data,stats;
  try{
   [data,stats]=await Promise.all([Promise.all(rows.map(load)),needsData?api('compare',args):summary])
  }catch(error){
   if(request!==epoch)return;
   $('cmpRange').textContent='计算失败，请重新选择';outputs(false);throw error
  }
  if(page!=='compare'||request!==epoch)return;
  rows.forEach((r,i)=>compareCache[r.id]=data[i]);
  let view=rows;
  if(archived){
   if(stats.runs.length!==rows.length||stats.runs.some((r,i)=>r.id!==rows[i].id||r.revision!==rows[i].revision)){
    $('cmpRange').textContent='记录已更改，正在刷新';summary=null;outputs(false);
    return sync()
   }
   summary=stats;cacheKey=snapshotKey;
   view=stats.runs.map((r,i)=>({...r,interval:rows[i].interval}));
   $('cmpRange').textContent=draft?'请点选取应用新范围':(start||end!==null)?num(start,3)+' – '+(end===null?'末尾':num(end,3)+' 秒'):'全程统计';
   outputs(true)
  }
  const clipped=start||end!==null?data.map(series=>series.filter(p=>p.t>=start&&(end===null||p.t<=end))):data;
  const extras=[...Object.keys(iosExtended),'ios_app_rx_kbs','ios_app_tx_kbs'];
  const showIO=view.some((r,i)=>r.ios_screen&&extras.some(k=>finite((r.open?clipped[i].at(-1):r)?.[k])));
  $('cmpSections').querySelector('[data-stat=io]').hidden=!showIO;
  if(!showIO&&section==='io')section='resource';
  for(const button of all('#cmpSections button')){
   const chosen=button.dataset.stat===section;
   button.setAttribute('aria-pressed',String(chosen));button.classList.toggle('sel',chosen)
  }
  $('cmpTip').textContent=hints[section];
  render(view,clipped,k)
 }
 function exportStats(format){
  const rows=selected.map(id=>meta(id));
  if(draft||!summary||rangeKey(rows)!==cacheKey)throw Error('请先应用选区或刷新记录');
  const sample={...summary,requested_start_s:start,requested_end_s:end};
  if(format==='json')return saveJson('多机对比',sample);
  const records=summary.runs.map(r=>({...r,requested_start_s:start,requested_end_s:end,mixed_scope:summary.mixed_scope,alignment:summary.alignment,note:summary.note}));
  const names=Array.from(new Set(records.flatMap(Object.keys)));
  const cell=value=>{
   if(value==null)return '';
   if(typeof value!=='string')return String(value);
   const text=/^\s*[=+@-]/.test(value)?"'"+value:value;
   return '"'+text.replace(/"/g,'""')+'"'
  };
  const lines=[names.join(','),...records.map(row=>names.map(k=>cell(row[k])).join(','))];
  download('多机对比.csv',new Blob(['\ufeff'+lines.join('\r\n')],{type:'text/csv;charset=utf-8'}))
 }
 on('cmpSections',e=>{
  const next=e.target.closest('button')?.dataset.stat;
  if(!next)return;
  section=next;return refresh()
 });
 on('cmpExport',()=>exportStats('csv'));
 on('cmpJson',()=>exportStats('json'));
 for(const id of ['cmpFrom','cmpTo'])on(id,()=>{
  draft=true;outputs(false);$('cmpRange').textContent='请点选取应用新范围'
 },'input');
 on('cmpApply',()=>{
  const a=$('cmpFrom').valueAsNumber,b=$('cmpTo').value===''?null:$('cmpTo').valueAsNumber;
  if(!finite(a)||a<0||a>1e9||$('cmpTo').validity.badInput||b!==null&&(!finite(b)||b<=a||b>1e9))
   throw Error('请检查起止秒数，结束时间必须大于开始时间');
  start=a;end=b;draft=false;
  return refresh()
 });
 on('cmpReset',()=>{rangeReset();return refresh()});
 on('runs',e=>{
  const el=e.target,id=+el.dataset.run;
  if(!id)return;
  if(el.checked){
   if(selected.length>=4){el.checked=false;throw Error('最多同时对比 4 个会话')}
   selected.push(id)
  }else selected=selected.filter(i=>i!==id);
  return refresh()
 },'change');
 on('table',async e=>{
  const b=e.target.closest('button');if(!b)return;
  if(b.dataset.open)return openRun(b.dataset.open,true);
  if(b.dataset.stop){
   const id=+b.dataset.stop,serial=serialFor(id);
   if(!serial||!meta(id).open)throw Error('该会话已结束');
   if(!confirm('仅停止 '+meta(id).model+' #'+id+'？其他会话继续采集。'))return;
   await api(meta(id).ios_screen?'ios-stop':'stop',{serial,id});
   return sync()
  }
  if(b.dataset.delete)window.RecordDesk.remove([+b.dataset.delete])
 });
 on('cmpMetric',refresh,'change');
 on('exportCompare',()=>exportChart('cmpPlot'));
 return refresh
})();
