"use strict";
window.PanelDesk=(()=>{
 const schema='pulselab.apl/1',P=window.PanelPlot,inputs=['dsPhone','dsWarm','dsN','dsLevels','apSteps','apMeter','apProbe','apOpen','apMode'];
 let runs=[],active=0,lastResult=0,pending=0,matches=[],capturing=false,signature='',busy=false;
 const current=()=>runs[active],value=k=>$(k).valueAsNumber;
 const intList=k=>$(k).value.trim().split(/[,，、\s]+/).map(Number);
 const power=n=>num(n,3),isAPL=()=>$('apMode').value==='apl';
 const origin=t=>t.source==='mk550t'?'MK550T':t.source==='manual'?'手动':'未录入';
 const label=(r,i)=>'#'+(i+1)+'　'+(r.alias||r.model)+'　'+new Date(r.started*1000).toLocaleTimeString();
 const notice=t=>{$('apNotice').textContent=t};
 function config(){
  const levels=intList('dsLevels'),apls=intList('apSteps'),duration=(apls.length+2)*levels.length*(value('dsWarm')+value('dsN'));
  $('apTime').textContent=Number.isFinite(duration)?'约 '+Math.ceil(duration/60)+' 分钟'+($('apMeter').value==='later'?'':' + 读数'):'—';
  $('apPlan').replaceChildren();
  for(const [index,a] of [0,...apls.slice(0,8),0].entries()){
   if(!Number.isInteger(a)||a<0||a>100)continue;
   const chip=document.createElement('span'),icon=document.createElement('i'),rect=document.createElement('em');
   rect.style.width=rect.style.height=Math.sqrt(a/100)*100+'%';icon.appendChild(rect);
   chip.append(icon,document.createTextNode(a?a+'%':index===0?'全黑基准':'全黑复核'));$('apPlan').appendChild(chip)
  }
 }
 function options(){
  if(!isAPL())return {};
  if(runs.length>=4)throw Error('对比栏已满，请先移出一份记录');
  return {meter:$('apMeter').value,apls:intList('apSteps')}
 }
 function lock(onoff){
  for(const key of inputs)$(key).disabled=onoff;
  const manual=state.platform==='macos';
  $('apMeter').querySelector('[value="mk550t"]').disabled=manual;
  if(manual){
   if($('apMeter').value==='mk550t')$('apMeter').value='manual';
   $('apProbe').disabled=true;
   $('apMeterStatus').textContent='MK550T 自动读取仅支持 Windows。Mac 可逐图案填写或测后补录 nit。'
  }
  $('dsGo').disabled=false;$('dsGo').textContent=onoff?'停止并退出图案':'开始测试';$('dsGo').className=onoff?'danger':'primary'
 }
 function payload(){
  const target=value('apTarget'),apl=+$('apApl').value;
  if(!Number.isFinite(target)||target<.001||target>100000)throw Error('请填写 0.001 至 100000 nit 范围内的目标亮度');
  return {runs,apl,target}
 }
 function draw(canvas=$('apChart'),view=$('apView').value){
  if(current())P.draw(canvas,{...payload(),view,metric:$('apMetric').value,matches,run:current()})
 }
 function actions(disabled){
  for(const id of ['apBundle','apCsv','apJson','apPng'])$(id).disabled=disabled||capturing||!current()
 }
 async function refresh(){
  const seq=++pending;
  actions(true);matches=[];$('apCompare').replaceChildren();
  if(!current())return;
  try{
   const request=payload();
   const reply=await api('display-match',request);
   if(seq!==pending)return;
   matches=reply;
   $('apCompare').innerHTML=matches.map((m,i)=>'<tr><td><i class="dot" style="background:'+P.colors[i]+'"></i>'+esc(label(runs[i],i))+'</td><td>'+num(request.target,2)+' nit</td><td>'+power(m.system)+'</td><td>'+power(m.base)+'</td><td><b>'+power(m.value)+'</b></td><td>'+esc(m.reason)+(m.kind==='linear'?' · '+m.span.map(n=>num(n,2)).join(' – ')+' nit':'')+'</td></tr>').join('');
   $('apTitle').textContent=$('apView').value==='curves'?'白窗功耗曲线':'同亮度对比';
   draw();actions(false)
  }catch(e){
   if(seq===pending){$('apChart').width=1760;notice(e.message);$('apJson').disabled=false;$('apCsv').disabled=false}
  }
 }
 function table(s){
  $('apMeta').textContent=[s.model,new Date(s.started*1000).toLocaleString(),'每图案预热 '+s.warm+' 秒，采集 '+s.count+' 点',s.meter_id?'MK550T · '+s.meter_id.slice(-6):'',
      s.stages.length+' / '+(s.apls.length+2)*s.levels.length+' 图案','黑底 · 中心白窗'].filter(Boolean).join('　/　');
  $('apTools').hidden=capturing;
  if(!capturing){
   $('apAlias').value=s.alias||'';
   $('apRepeat').disabled=!retryLevels(s).length
  }
  $('apTable').replaceChildren();
  s.stages.forEach((t,i)=>{
   const row=document.createElement('tr');if(!t.apl)row.className='apBlack';
   const cell=v=>{const td=document.createElement('td');td.textContent=v;row.appendChild(td);return td};
   cell(t.level+'%');cell(t.apl?t.apl+'%':'全黑');
   if(t.apl&&!capturing&&t.source!=='mk550t'){
    const field=document.createElement('input');
    field.type='number';field.min='.001';field.max='100000';field.step='any';
    field.value=t.nits??'';field.placeholder='填入 nit';field.dataset.nit=i;
    field.setAttribute('aria-label','亮度 '+t.level+'% / APL '+t.apl+'% 的实测 nit');
    field.onchange=protect(async()=>{
     if(current()!==s||capturing)return;
     const next=field.value===''?null:field.valueAsNumber;
     if(next!==null&&(!Number.isFinite(next)||next<.001||next>100000)){
      field.value=t.nits??'';throw Error('亮度超出范围')
     }
     t.nits=next;t.source=next===null?'none':'manual';
     notice('已修改手工亮度。请保存本机 JSON，原文件保持不变。');
     await refresh()
    });cell('').appendChild(field)
   }else cell(t.apl?num(t.nits,2)+' · '+origin(t):'—');
   const drift=cell(Number.isFinite(t.nits_drift_pct)?num(t.nits_drift_pct,2)+'%':'—');
   if(Number.isFinite(t.nits_start)&&Number.isFinite(t.nits_end)){
    drift.title='开始 '+num(t.nits_start,2)+' nit，结束 '+num(t.nits_end,2)+' nit'
   }
   cell(power(t.value));cell(power(t.base));cell(power(t.delta));cell(t.kept+' / '+t.total);
   const comment=cell(t.note||t.reason);
   comment.title=t.reason+(t.drift!=null?'，黑场漂移 '+power(t.drift)+' W':'');
   if(t.value===null||(t.apl&&t.delta===null))comment.style.color='#ffbf88';
   $('apTable').appendChild(row)
  })
 }
 function render(){
  const r=current();
  $('apRecords').hidden=!r;$('apMain').hidden=!r;
  if(!r){actions(true);return}
  const apls=[...new Set(runs.flatMap(v=>v.apls))].sort((a,b)=>a-b);
  const prev=+$('apApl').value;
  $('apApl').innerHTML=apls.map(a=>option(a,a+'%')).join('');$('apApl').value=apls.includes(prev)?prev:100;
  $('apRun').innerHTML=runs.map((v,i)=>option(i,label(v,i))).join('');$('apRun').value=active;
  table(r);refresh()
 }
 function add(s){
  const i=runs.findIndex(r=>r.started===s.started&&r.model===s.model);
  if(i!==-1){active=i;runs[i]=s}
  else{
   if(runs.length===4)throw Error('至多 4 份记录，请先移出一份');
   runs.push(s);active=runs.length-1
  }
 }
 function accept(s){
  $('apMode').value='apl';add(s);$('apHost').hidden=false;document.querySelector('.dsChart').hidden=true;
  $('apSetupRows').hidden=false;
  $('apView').value=runs.length>1?'compare':'curves';
  render()
 }
 async function loadResult(data){
  if(busy)return;
  busy=true;
  try{
   const full=await api('display-data');
   if(full.active||full.started!==data.started)return;
   lastResult=full.started;
   if(!full.samples?.length){render();return}
   const clean=await api('display-review',full);
   if(state.screen?.active)return;
   if(runs.length>=4){render();notice('本轮已结束，对比栏已满。请移出一份，再载入 '+(full.archive||'自动归档'));return}
   accept(clean)
  }catch(e){render();notice(e.message);lastResult=data.started}finally{busy=false}
 }
 function update(data){
  const apl=data.schema===schema;
  if(data.active)$('apMode').value=apl?'apl':'white';
  $('apHost').hidden=$('apSetupRows').hidden=!isAPL();$('apOpen').hidden=!isAPL();
  if(!isAPL()){
   $('apMode').disabled=!!data.active;for(const id of ['dsPhone','dsWarm','dsN','dsLevels'])$(id).disabled=!!data.active;
   return false
  }
  const init=!signature;
  capturing=!!data.active;
  lock(capturing);
  const sig=JSON.stringify([data.started,data.active,data.step,data.index,data.phase,data.waiting,data.stages?.length]);
  if(signature===sig)return true;
  signature=sig;
  $('apLive').hidden=!capturing;
  if(capturing){
   pending++;actions(true);$('apMain').hidden=true;$('apRecords').hidden=false;notice('');
   const n=(data.apls.length+2)*data.levels.length;
   $('apProgress').textContent=[data.phase,'图案 '+(data.step||0)+' / '+n,data.level?data.level+'% 亮度 · '+(data.apl?'APL '+data.apl+'%':'黑场'):'',data.nits?num(data.nits,2)+' nit':''].filter(Boolean).join('　');
   $('apPower').textContent=power(data.watts)+' W　'+(data.index||0)+' / '+data.count;
   $('apBar').value=(Math.max(0,(data.step||1)-1)+(data.index||0)/data.count)/n;
   if(data.waiting&&$('apAsk').hidden){$('apInput').value='';setTimeout(()=>$('apInput').focus(),0)}
   $('apAsk').hidden=!data.waiting;
   if(data.waiting)$('apAsk').querySelector('small').textContent='请尽快输入，最多等待约 '+Math.max(1,Math.max(35,72-data.count)-data.warm)+' 秒';
   for(const id of ['apRemove','apRun'])$(id).disabled=true;
   table(data)
  }else{
   $('apRemove').disabled=$('apRun').disabled=false;
   if(apl&&data.started!==lastResult){
    notice([data.phase,data.error,data.recovery,data.archive_error,data.archive].filter(Boolean).join('　'));
    loadResult(data)
   }else if(init)render()
  }
  return true
 }
 for(const id of ['dsLevels','dsN','dsWarm','apMeter','apSteps'])on(id,config,'input');
 on('apMode',()=>{signature='';window.DisplayDesk.update(state.screen)},'change');
 on('apProbe',async()=>{
  $('apMeterStatus').textContent='正在查找光谱仪…';
  try{
   const result=await api('display-meter');
   $('apMeterStatus').textContent=result.message;
   if(result.available)$('apMeter').value='mk550t';config()
  }catch(e){$('apMeterStatus').textContent=e.message}
 });
 async function submit(skip){
  const {step,started}=state.screen;
  await api('display-nit',{step,started,skip,nits:value('apInput')});$('apAsk').hidden=true
 }
 on('apSubmit',()=>submit(false));on('apSkip',()=>submit(true));
 on('apInput',e=>{if(e.key==='Enter')return submit(false)},'keydown');
 on('apOpen',()=>$('apFiles').click());
 on('apFiles',async e=>{
  const files=[...e.target.files];e.target.value='';if(!files.length)return;
  if(files.length>4)throw Error('每批最多 4 份记录');
  const result=[];
  for(const f of files){
   if(f.size>4*1024**2)throw Error('单个档案请控制在 4 MiB 内');
   result.push(await api('display-review',JSON.parse(await f.text())))
  }
  if(state.screen?.active)return;
  if(result.length===1&&result[0].schema==='pulselab.white/1'){
   $('apMode').value='white';window.DisplayDesk.legacy(result[0]);return
  }
  if(result.some(r=>r.schema!==schema))throw Error('旧全白记录缺少黑场，需单独查看');
  if(new Set([...runs,...result].map(r=>JSON.stringify([r.model,r.started]))).size>4)throw Error('对比最多 4 份，请先移出旧记录');
  notice('已从原始电流、电压重算。手工录入与自动读数有独立来源标记，导入记录未经防篡改认证。');
  result.slice(0,-1).forEach(add);accept(result[result.length-1])
 },'change');
 for(const id of ['apApl','apMetric','apView','apTarget'])on(id,refresh,'change');
 on('apRun',()=>{active=+$('apRun').value;render()},'change');
 function retryLevels(s){
  return s.levels.filter(l=>s.stages.filter(t=>t.level===l&&t.apl&&t.delta!=null&&t.delta>=0).length!==s.apls.length)
 }
 on('apAlias',()=>{
  if(!current()||capturing)return;
  current().alias=$('apAlias').value.trim();
  notice('别名已更新。保存本机 JSON 可保留别名及原始机型。');render()
 },'change');
 on('apRepeat',()=>{
  const s=current(),levels=retryLevels(s);
  if(!levels.length||capturing)return;
  $('dsLevels').value=levels.join(', ');$('apSteps').value=s.apls.join(', ');
  $('dsWarm').value=Math.max(s.warm,14);$('dsN').value=Math.max(s.count,24);
  $('apMeter').value=state.platform==='macos'&&s.meter==='mk550t'?'manual':s.meter;config();
  notice('已填入需复测的亮度档。请核实设备和探头位置，开始后将保留原记录并单独归档。');
  $('apSetup').scrollIntoView({block:'start'})
 });
 on('apRemove',()=>{
  if(!confirm('仅从对比栏移除这份记录？未导出的手工修改会丢失。'))return;
  pending++;runs.splice(active,1);active=0;notice('');render()
 });
 on('apJson',()=>download('APL-'+Math.floor(current().started)+'.json',new Blob([JSON.stringify(current(),null,2)],{type:'application/json'})));
 on('apCsv',()=>{
  const rows=[['run','model','alias','level_pct','APL','nit','source','system_W','base_W','delta_W','kept','total','note']];
  runs.forEach((r,i)=>r.stages.forEach(t=>rows.push([i+1,r.model,r.alias||'',t.level,t.apl,t.nits,t.source,t.value,t.base,t.delta,t.kept,t.total,t.note])));
  const csv=rows.map(row=>row.map(v=>{
   if(typeof v!=='string')return v??'';
   const clean=v.replace(/[\r\n\t]/g,' ').trim();
   return '"'+(/^[+=@-]/.test(clean)?"'":'')+clean.replace(/"/g,'""')+'"'
  }).join(',')).join('\r\n');
  download('APL-分档.csv',new Blob(['\ufeff'+csv],{type:'text/csv;charset=utf-8'}))
 });
 on('apPng',()=>$('apChart').toBlob(b=>download('APL-功耗曲线.png',b)));
 on('apBundle',async()=>{
  const img=view=>{const c=document.createElement('canvas');c.width=1760;c.height=930;draw(c,view);return c.toDataURL().split(',')[1]};
  const b64=await api('display-export',{...payload(),comparison:img('compare'),curves:img('curves')});
  download('APL-对比报告.zip',new Blob([Uint8Array.from(atob(b64),c=>c.charCodeAt(0))],{type:'application/zip'}))
 });
 config();render();return Object.freeze({update,options,accept})
})();
