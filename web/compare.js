"use strict";
// Comparison shares the workbench's library and point cache. Keep collection scopes explicit.
const compare=(()=>{
 let epoch=0;
 const serialFor=id=>Object.keys(state.sessions).find(s=>state.sessions[s].id===id);
 const scope=(r,data)=>r.ios_screen?'iOS 整屏 · '+iosLink(r,data):'Android 前台';
 const available=(r,data,k)=>!r.ios_screen||iosChannels.includes(k)&&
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
  const title=k=>!ios?metrics[k][0]:k==='fps'?mixed?'帧率趋势':'整屏帧率':k==='power_w'?mixed?'放电功率趋势':'电池功率估算':metrics[k][0];
  const html=Object.keys(metrics).filter(k=>!ios||android||iosChannels.includes(k)).map(k=>
    option(k,title(k)+' · '+metrics[k][1]+(mixed&&!iosChannels.includes(k)?' · 仅 Android':''))).join('');
  choice(el,html,el.value);
  const k=el.value;
  $('cmpCount').textContent=rows.length+' / 4';
  let note=rows.length?'':'请勾选测试记录，最多选择 4 条。';
  if(ios){
   note=mixed?'Android 测量前台图层，iOS 测量整屏 Core Animation。仅供观察趋势，请勿据此排名。':
    'iOS 为整屏 Core Animation，包含系统界面。电池读数按设备更新节奏记录。';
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
 function tableRow(r,source,i){
  const lastPoint=source[source.length-1]||{},live=r.open,ios=!!r.ios_screen;
  const current=live?lastPoint:r;
  const unit=scope(r,source);
  const stateText=live?'实时值':'全程统计';
  const name=r.name.replace(/^\[iOS 整屏\]\s*/,'');
  const stopping=state.sessions[serialFor(r.id)]?.stopping;
  const action=live?`<button data-stop="${r.id}" ${stopping?'disabled':''}>${stopping?'停止中':'停止'}</button>`:
   `<button class="square" title="删除会话" aria-label="删除会话 #${r.id}" data-delete="${r.id}">${icon('trash')}</button>`;
  return `<tr>
   <td><span class="dot" style="background:${colors[i]}"></span><button data-open="${r.id}" class="bare" title="${esc(label(r))}">${esc(r.model)} · #${r.id}</button><small>${esc(name)}</small></td>
   <td>${esc(unit)}<small>${live?'<i class="led"></i> ':''}${stateText}</small></td>
   <td>${num(current.fps)}<small>${ios?'整屏 CA':'前台图层'}</small></td>
   <td>${available(r,source,'power_w')?num(current.power_w,2):'—'}<small>${ios?iosLink(r,source)==='USB'?'USB 供电':'低频估算':'电池端'}</small></td>
   <td>${num(current.battery_c)}<small>${live?'当前':'峰值'}</small></td>
   <td>${ios?'—':num(current.frame_ms,2)}</td>
   <td>${ios?'—':num(current.cpu_pct)}</td>
   <td>${!live&&r.seconds>0?time(r.seconds):'—'}</td><td>${action}</td>
  </tr>`
 }
 function render(rows,pointsByRun,k){
  const sets=rows.map((r,i)=>{
   const data=pointsByRun[i],allowed=available(r,data,k);
   const reason=allowed?'无读数':iosChannels.includes(k)?'USB 不提供':'不支持';
   const valid=allowed&&data.some(p=>Number.isFinite(p[k]));
   const title=r.model+' #'+r.id+' · '+scope(r,data);
   return {k,color:colors[i],name:title+(valid?'':' · '+reason),data:allowed?data:[],interval:r.interval||1,valid}
  });
  $('cmpLegend').innerHTML=sets.map(s=>
   `<span class="${s.valid?'':'cmpMissing'}"><i class="dot" style="background:${s.color}"></i>${esc(s.name)}</span>`).join('');
  $('exportCompare').disabled=!sets.some(s=>s.valid);
  chart('cmpPlot',sets);
  $('table').innerHTML=rows.length?`<table aria-label="测试会话对比"><thead><tr>
    <th>测试会话</th><th>采集范围</th><th>帧率 FPS</th><th>功率 W</th><th>电池 °C</th>
    <th>帧时间 ms</th><th>CPU %</th><th>有效放电</th><th>操作</th>
    </tr></thead><tbody>${rows.map((r,i)=>tableRow(r,pointsByRun[i],i)).join('')}</tbody></table>`:''
 }
 async function refresh(){
  selection();
  const rows=selected.map(id=>meta(id)).filter(r=>r.id),k=options(rows),request=++epoch;
  const data=await Promise.all(rows.map(load));
  if(page!=='compare'||request!==epoch)return;
  rows.forEach((r,i)=>compareCache[r.id]=data[i]);
  render(rows,data,k)
 }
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
