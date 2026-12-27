"use strict";
window.RecordDesk=(()=>{
 const pageSize=20, limit=100;
 const picked=new Set();
 const collator=new Intl.Collator('zh-CN',{numeric:true,sensitivity:'base'});
 const sourceFilters={
  open:r=>r.open,
  local:r=>!r.imported&&!r.demo,
  import:r=>r.imported,
  sim:r=>r.has_simulated,
  ios:r=>r.ios_screen,
  android:r=>!r.ios_screen
 };
 let demos=false,sort='started',descending=true,index=0,listed=[],pageRows=[];
 let exportIds=[],removeIds=[],removingDemo=false,lastContent='';
 const activeRuns=()=>state.runs.filter(r=>!!r.demo===demos);
 const selectable=()=>pageRows.filter(r=>!r.open);
 const pad=n=>String(n).padStart(2,'0');

 function dateText(seconds){
  const d=new Date(seconds*1000);
  if(!Number.isFinite(d.getTime()))return '—';
  return d.getFullYear()+'-'+pad(d.getMonth()+1)+'-'+pad(d.getDate())+' '+pad(d.getHours())+':'+pad(d.getMinutes())
 }
 function tags(r){
  const flags=[];
  if(r.open)flags.push('<span class="running"><span class="led"></span>采集中</span>');
  if(r.imported)flags.push('导入');
  if(r.frame_source==='external')flags.push('外部逐帧');
  if(r.has_simulated)flags.push('<span class="simulated">模拟补点</span>');
  if(r.splice_count)flags.push('拼接');
  return flags.map(value=>'<span>'+value+'</span>').join('')
 }
 function row(r){
  const disabled=r.open?'disabled':'';
  const check=picked.has(r.id)?'checked':'';
  const name=esc(r.name), model=esc(r.model);
  const scope=esc(r.ios_screen?'iOS 整屏'+(r.ios_transport?' · '+iosLink(r):''):r.package||'跟随前台');
  const review=r.open?'监测':r.samples?'复盘':'报告';
  return `<tr data-id="${r.id}">
   <td><input type="checkbox" data-pick="${r.id}" aria-label="选择 ${name} #${r.id}" ${check} ${disabled}></td>
   <td><button class="recordName" data-review="${r.id}" title="${name}">${name}</button>
    <div class="recordMeta"><span>#${r.id}</span>${tags(r)}</div>
   </td>
   <td><b title="${model}">${model}</b><small title="${scope}">${scope}</small></td>
   <td><time>${dateText(r.started)}</time></td>
   <td>${time(r.display_end)}</td>
   <td class="fpsValue">${num(r.fps,1)}</td>
   <td>${num(r.power_w,2)}</td>
   <td><div class="actions">
    <button class="bare recordReview" data-review="${r.id}">${review}</button>
    <button class="bare" data-export="${r.id}" title="导出" aria-label="导出 #${r.id}" ${disabled}>${icon('download')}</button>
    <button class="bare" data-remove-run="${r.id}" title="删除" aria-label="删除 #${r.id}" ${disabled}>${icon('trash')}</button>
   </div></td>
  </tr>`
 }
 function order(a,b){
  const left=a[sort],right=b[sort];
  if(left==null||right==null)return Number(left==null)-Number(right==null);
  const result=typeof left==='string'?collator.compare(left,right):left-right;
  return (descending?-result:result)||b.id-a.id
 }
 function updateSelection(){
  const enabled=selectable(),count=enabled.filter(r=>picked.has(r.id)).length;
  const allBox=$('batchAll');
  allBox.checked=count>0&&count===enabled.length;
  allBox.indeterminate=count>0&&count<enabled.length;
  allBox.disabled=!enabled.length;
  for(const input of all('[data-pick]')){
   input.checked=picked.has(+input.dataset.pick);
   input.closest('tr').classList.toggle('isPicked',input.checked)
  }
  $('batchCount').textContent=picked.size?'已选 '+picked.size+' 条':'共 '+listed.length+' 条记录';
  $('batchCancel').hidden=!picked.size;
  $('batchCompare').disabled=picked.size<2||picked.size>4;
  $('batchCompare').title='选择 2 至 4 条记录，按时间轴比较';
  $('batchExport').disabled=$('batchRemove').disabled=!picked.size
 }
 function list(runs){
  const query=$('recordQuery').value.trim().toLocaleLowerCase();
  const model=$('recordModel').value,source=$('recordSource').value,days=+$('recordDate').value;
  const from=new Date();
  from.setHours(0,0,0,0);
  from.setDate(from.getDate()+1-days);
  const lower=from.getTime()/1000;
  listed=runs.filter(r=>{
   if(model&&r.model!==model)return false;
   if(source&&!sourceFilters[source](r))return false;
   if(days&&r.started<lower)return false;
   return !query||[r.name,r.model,r.package,'#'+r.id].join(' ').toLocaleLowerCase().includes(query)
  }).sort(order);
  $('clearQuery').hidden=!(query||model||source||days);
  const pages=Math.max(1,Math.ceil(listed.length/pageSize));
  index=Math.min(index,pages-1);
  pageRows=listed.slice(index*pageSize,(index+1)*pageSize);
  const visible=new Set(listed.filter(r=>!r.open).map(r=>r.id));
  for(const id of picked)if(!visible.has(id))picked.delete(id);
  const html=pageRows.map(row).join('');
  if(lastContent!==html){
   const focused=$('recordRows').contains(document.activeElement)?document.activeElement:null;
   const action=focused&&Object.keys(focused.dataset)[0];
   $('recordRows').innerHTML=html;
   if(action){
    const target=all('#recordRows [data-id] button,#recordRows [data-id] input').find(el=>el.dataset[action]===focused.dataset[action]);
    target?.focus({preventScroll:true})
   }
   lastContent=html
  }
  for(const el of all('#recordTable [data-sort]')){
   const current=el.dataset.sort===sort;
   const th=el.closest('th');
   if(current)th.setAttribute('aria-sort',descending?'descending':'ascending');
   else th.removeAttribute('aria-sort');
  }
  $('noMatches').hidden=!!listed.length;
  $('recordPager').hidden=pages===1;
  $('recordPage').textContent=(index+1)+' / '+pages;
  $('recordPrev').disabled=index===0;
  $('recordNext').disabled=index+1===pages;
  $('recordInfo').textContent=demos?'合成数据仅供体验，单独存放在演示库。':'勾选 2 至 4 条记录可对比。每次最多批量处理 100 条。';
  updateSelection()
 }
 function empty(){
  const online=state.devices.some(d=>d.state==='device')||!!state.ios?.devices?.length;
  $('welcomeTitle').textContent=demos?'体验完整的测试流程':online?'已发现设备，开始第一轮测试':'还没有测试记录';
  $('welcomeNote').textContent=demos?'创建 3 条合成记录，试用区间分析、性能对比和报告导出。':'采集手机帧率、功耗和温度。每次测试会自动保存在本机，随时可以复盘或导出。';
  $('welcomeAction').innerHTML=demos?icon('plus')+'创建演示记录':online?icon('play')+'开始测试':icon('devices')+'连接设备'
 }
 function refresh(){
  const runs=activeRuns();
  const demoCount=state.runs.filter(r=>r.demo).length;
  $('realCount').textContent=state.runs.length-demoCount;
  $('demoCount').textContent=demoCount||'';
  $('realTab').setAttribute('aria-pressed',String(!demos));
  $('demoTab').setAttribute('aria-pressed',String(demos));
  $('recordList').hidden=!runs.length;
  $('recordWelcome').hidden=!!runs.length;
  if(!runs.length){picked.clear();empty();return}
  const models=[...new Set(runs.map(r=>r.model))].sort(collator.compare);
  const options=option('','所有机型')+models.map(name=>option(name,name)).join('');
  choice($('recordModel'),options,$('recordModel').value);
  list(runs)
 }
 function clearFilters(){
  $('recordQuery').value=$('recordSource').value=$('recordModel').value='';
  $('recordDate').value='0';
  picked.clear();index=0;refresh()
 }
 async function chooseLibrary(demo){
  await window.Studio?.flush();
  if(!demo&&meta().demo)await openRun(state.runs.find(r=>!r.demo)?.id||0);
  demos=demo;
  if(page!=='records')nav('records');
  clearFilters()
 }
 function checked(ids){
  if(!ids.length||ids.length>limit)throw Error('每次请选择 1 至 100 条记录');
  const rows=ids.map(id=>meta(id));
  if(rows.some(r=>!r.id||r.open))throw Error('记录已变更，请重新选择已结束的测试');
  if(rows.some(r=>!!r.demo!==!!rows[0].demo))throw Error('请分别处理测试记录与演示记录');
  return rows
 }
 function remove(ids){
  const rows=checked(ids);
  removingDemo=!!rows[0].demo;
  removeIds=ids;
  $('recordRemoveTitle').textContent='永久删除 '+rows.length+' 条'+(removingDemo?'演示':'测试')+'记录？';
  $('removeList').innerHTML=rows.map(r=>'<li>'+esc(label(r))+'</li>').join('');
  $('removeError').textContent='';
  $('recordRemove').showModal()
 }
 function exportRuns(ids){
  const rows=checked(ids);
  exportIds=ids;
  $('exportCount').textContent='已选 '+rows.length+' 条'+(rows[0].demo?'演示':'测试')+'记录，将打包为一个 ZIP 文件。';
  $('exportNote').textContent='';
  $('recordExport').showModal()
 }
 async function transact(dialog,button,message,run){
  if(button.disabled)return;
  const close=dialog.querySelectorAll('.close');
  const block=e=>e.preventDefault();
  dialog.addEventListener('cancel',block);
  button.disabled=true;
  for(const b of close)b.disabled=true;
  try{
   await window.Studio?.flush();
   await run();
   dialog.close()
  }catch(e){message.textContent=e.message}
  finally{
   dialog.removeEventListener('cancel',block);
   button.disabled=false;
   for(const b of close)b.disabled=false
  }
 }
 on('removeConfirm',()=>transact($('recordRemove'),$('removeConfirm'),$('removeError'),async()=>{
  const rows=checked(removeIds);
  if(!!rows[0].demo!==removingDemo)throw Error('记录已变更，请重新选择');
  const count=await api('runs-delete',{ids:removeIds,demo:removingDemo});
  for(const id of removeIds)picked.delete(id);
  window.QualityDesk?.update();
  $('recordRemove').close();
  toast('已删除 '+count+' 条记录');
  await sync()
 }));
 on('exportConfirm',()=>transact($('recordExport'),$('exportConfirm'),$('exportNote'),async()=>{
  const rows=checked(exportIds);
  const format=$('exportFormats').querySelector(':checked').value;
  $('exportFormats').disabled=true;
  $('exportNote').textContent='正在打包…';
  try{
   const response=await fetch('/api/runs-export',{
    method:'POST',headers:{Authorization:'Bearer '+key,'Content-Type':'application/json'},
    body:JSON.stringify({ids:exportIds,format})
   });
   if(!response.ok)throw Error((await response.json()).error||'无法导出记录');
   const archive=await response.blob();
   download((rows[0].demo?'演示-':'')+format+'-'+Date.now()+'.zip',archive);
   toast('已打包 '+rows.length+' 条记录')
  }finally{$('exportFormats').disabled=false}
 }));
 function pick(ids,add){
  if(add&&new Set([...picked,...ids]).size>limit){
   updateSelection();
   throw Error('每次最多选择 '+limit+' 条记录')
  }
  for(const id of ids){
   if(add)picked.add(id);
   else picked.delete(id)
  }
  updateSelection()
 }
 on('realTab',()=>chooseLibrary(false));
 on('demoTab',()=>chooseLibrary(true));
 on('leaveDemo',()=>chooseLibrary(false));
 on('recordGuide',()=>$('help').showModal());
 on('recordImport',()=>$('projectFile').click());
 on('welcomeAction',async()=>{
  if(!demos){
   if(state.devices.some(d=>d.state==='device'))setup();
   else nav('devices');
   return
  }
  $('welcomeAction').disabled=true;
  try{await api('examples');await sync()}
  finally{$('welcomeAction').disabled=false}
 });
 on('clearQuery',clearFilters);
 for(const id of ['recordQuery','recordModel','recordSource','recordDate']){
  on(id,()=>{index=0;picked.clear();list(activeRuns())},id==='recordQuery'?'input':'change')
 }
 on('recordPrev',()=>{index--;list(activeRuns())});
 on('recordNext',()=>{index++;list(activeRuns())});
 on('recordTable',e=>{
  const heading=e.target.closest('[data-sort]');
  if(!heading)return;
  const next=heading.dataset.sort;
  descending=sort===next?!descending:!['name','model'].includes(next);
  sort=next;index=0;list(activeRuns())
 });
 on('batchAll',e=>pick(selectable().map(r=>r.id),e.target.checked),'change');
 on('recordRows',e=>{
  const id=+e.target.dataset.pick;
  if(id)pick([id],e.target.checked)
 },'change');
 on('recordRows',async e=>{
  const button=e.target.closest('button');
  if(!button)return;
  if(button.dataset.export)return exportRuns([+button.dataset.export]);
  if(button.dataset.removeRun)return remove([+button.dataset.removeRun]);
  const run=meta(+button.dataset.review);
  if(!run.id)return;
  await window.Studio?.flush();
  await openRun(run.id,run.open?'monitor':run.samples?'inspect':'studio')
 });
 on('batchCancel',()=>{picked.clear();updateSelection()});
 on('batchCompare',async()=>{
  const ids=[...picked];
  checked(ids);
  await window.Studio?.flush();
  if(!!meta().demo!==demos)await openRun(ids[0]);
  selected=ids;nav('compare')
 });
 on('batchExport',()=>exportRuns([...picked]));
 on('batchRemove',()=>remove([...picked]));
 return Object.freeze({refresh,remove})
})();
