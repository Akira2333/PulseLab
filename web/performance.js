"use strict";
// Metric definitions live in the backend. Frame distributions never come from FPS interpolation.
window.PerformanceDesk=(()=>{
 const finite=Number.isFinite;
 const value=(v,unit="",digits=1)=>finite(v)?num(v,digits)+unit:"—";
 const frameLabel=summary=>({external:"外部逐帧 CSV",sf:"Android · SurfaceFlinger"}[summary.frame_source]||"无逐帧数据");
 const frameBound=()=>!!(meta().ios_screen&&meta().frame_source==="external");
 const countText=(n,min,unit)=>finite(n)&&n<min?"不足 "+min+unit:value(n,unit,0);
 const threshold=(v,unit)=>finite(v)?num(v,0)+unit:"未提供";
 const tile=(label,number,note,accent="")=>
   `<div class="perfCell ${accent}"><small>${esc(label)}</small><b>${esc(number)}</b><span>${esc(note)}</span></div>`;

 // Each slice represents equal elapsed time. Missing and simulated points stay uncolored.
 function strip(samples,stats,rangeStart,rangeEnd){
  const {target_fps:target,fps_floor:floor}=stats;
  if(!finite(target)||!finite(floor)||!samples.length||!(rangeEnd>rangeStart))return "";
  const n=Math.min(120,Math.max(1,Math.ceil((rangeEnd-rangeStart)/(meta().interval||1))));
  const values=new Array(n).fill(Infinity);
  for(const p of samples){
   if(p.t<rangeStart||p.t>rangeEnd||!p.is_foreground||!finite(p.fps)||p.simulated||p.error||p.battery_simulated||p.sf_suspect||/缺失|不连续/.test(p.sf_note||''))continue;
   const index=Math.min(n-1,Math.floor((p.t-rangeStart)/(rangeEnd-rangeStart)*n));
   values[index]=Math.min(p.fps,values[index])
  }
  const bars=values.map((v,i)=>{
   const a=rangeStart+i*(rangeEnd-rangeStart)/n,b=rangeStart+(i+1)*(rangeEnd-rangeStart)/n;
   const label=num(a,1)+"–"+num(b,1)+" s · "+(finite(v)?value(v," FPS"):"无读数");
   return `<i title="${label}" class="${!finite(v)?"":v<floor?"below":v>=target*.95?"meets":"middle"}"></i>`
  });
  return `<div class="perfBand" aria-label="各等长时段内最低实测 FPS">${bars.join("")}</div>
   <div class="perfKey"><span>各段最低读数</span><span class="meets">达标 ≥ ${num(target*.95)} FPS</span>
   <span class="middle">未达标</span><span class="below">低帧 &lt; ${floor} FPS</span><span>无读数</span></div>`
 }
 function metricsView(s,scope,detail=false){
  const onlyFrames=!s.samples&&s.intervals&&s.frame_source==="external";
  const title=onlyFrames?"仅外部逐帧 CSV":s.ios_screen?"整屏 FPS":"前台 FPS";
  const external=s.frame_source==="external"&&s.intervals?`<div class="perfExternal"><span>外部平均呈现帧率 <b>${value(s.frame_present_fps," FPS",2)}</b></span><span>覆盖 ${value(s.frame_first_s,"",3)} – ${value(s.frame_last_s," s",3)}</span><span>${value(s.frame_span_s," 秒",3)} · ${value(s.intervals," 个间隔",0)}</span></div>`:"";
  const items=[
   ...onlyFrames?[]:[tile("采样窗低 1%",value(s.sample_low_1_fps," FPS",2),countText(s.sample_fps_count,100," 个实测窗"),"sample"),
   tile("目标达标率",value(s.sample_meet_pct,"%"),"目标 "+threshold(s.target_fps," FPS")+" 的 95%"),
   tile("最长连续低帧",value(s.low_streak_s," s"),"累计 "+value(s.low_total_s," s"))],
   tile("逐帧 1% Low",value(s.low_1_fps," FPS",2),s.frame_source?countText(s.intervals,100," 个间隔"):"无逐帧数据","frame"),
   tile("帧时间 P99",value(s.p99_ms," ms",2),"P95 "+value(s.p95_ms," ms",2))
  ];
  if(detail)items.push(
   ...onlyFrames?[]:[tile("采样窗中位数",value(s.fps_median," FPS"),"变异系数 "+value(s.fps_cv_pct,"%")),
   tile("帧率稳定性",value(s.fps_stability_pct,"%"),"中位数 ±20% 内"),
   tile("低帧窗口",value(s.sample_low_count," 个",0),"低于 "+threshold(s.fps_floor," FPS"))],
   tile("逐帧 0.1% Low",value(s.low_01_fps," FPS",2),s.frame_source?countText(s.intervals,1000," 个间隔"):"无逐帧数据","frame"),
   tile("平均帧时间",value(s.frame_mean_ms," ms",2),"最长 "+value(s.frame_max_ms," ms",2))
  );
  return `<div class="row between wrap"><div class="row wrap"><h2>帧率稳定性</h2><span class="tag dim">${esc(scope)}</span></div>
   <small>${title}${onlyFrames?"":" · "+frameLabel(s)}${finite(s.frame_budget_miss_pct)?" · 超预算 "+value(s.frame_budget_miss_pct,"%"):""}</small></div><div class="perfGrid${onlyFrames?" frameGrid":""}">${items.join("")}</div>${external}`
 }
 const explain=`<details class="perfExplain"><summary>如何解读采样窗与逐帧指标</summary>
  <p>采样窗低 1% 是最低 1% 有效实测窗口的 FPS 均值，至少需要 100 个窗口。有效的 0 FPS 计入，缺测与模拟补点排除。稳定性衡量有多少窗口落在 FPS 中位数的 ±20% 内，变异系数衡量相对波动。</p>
  <p>逐帧 1% Low 和 0.1% Low 根据最慢一组实测帧间隔的平均时长换算，分别需要至少 100、1000 个有效间隔。iOS 整屏 Core Animation 无逐帧时间戳，只有导入外部数据才显示逐帧统计。</p>
 </details>`;

 // Keep expensive distribution queries off the one-second main sampling path.
 let owner="",request=0,updated=0;
 async function monitor(run,data){
  const panel=$("perfPulse");
  const identity=[run.id,run.revision,run.open,span].join(":");
  if(identity!==owner){
   owner=identity;updated=0;panel.hidden=true
  }
  if(!data.length||(updated&&(!run.open||Date.now()-updated<5000)))return;
  const ticket=++request;
  updated=Date.now();
  try{
   const start=span?Math.max(0,data[data.length-1].t-span):0;
   const full=!run.open&&!span&&finite(run.sample_fps_count);
   const s=full?run:(await api("report",{id:run.id,start})).summary;
   if(ticket!==request||page!=="monitor"||rid!==run.id){
    if(ticket===request)updated=0;
    return
   }
   const end=data[data.length-1].t;
   const scope=span?"最近 "+span/60+" 分钟":run.open?"截至 "+time(end):"全程";
   const opened=panel.querySelector("details")?.open;
   panel.innerHTML=metricsView(s,scope)+strip(data,s,start,end)+explain;
   panel.querySelector("details").open=!!opened;
   panel.hidden=false
  }catch(e){
   if(ticket===request){panel.hidden=true;updated=0}
  }
 }
 let report=null,mutation=false;
 function interval(out){
  report=out;
  const s=out.summary;
  const box=$("perfSummary"),open=box.querySelector("details")?.open;
  const scope=s.samples||s.intervals?num(s.start,3)+"–"+num(s.end,3)+" s":"选区无样本";
  box.innerHTML=metricsView(s,scope,true)+(s.samples?strip(points,s,s.start,s.end):"")+explain;
  box.querySelector("details").open=!!open;
  const peaks=(out.frame_peaks||[]).filter(p=>finite(p.start)&&finite(p.end)&&finite(p.ms)&&p.start>=0&&p.end>p.start).slice(0,5);
  $("framePeaks").hidden=!peaks.length;
  $("framePeaks").innerHTML=!peaks.length?"":`<div><b>最慢帧</b><small>定位前后 2 秒</small></div>${peaks.map(({start,end,ms},i)=>
   `<button data-peak="${start}" data-end="${end}" title="第 ${i+1} 慢 · ${num(start,3)} – ${num(end,3)} 秒，查看前后 2 秒"><b>${num(ms,2)} ms</b><small>@ ${num(start,3)} s</small></button>`).join("")}`;
  $("perfInterval").hidden=false;
  binding()
 }
 function allowed(){
  const r=meta();
  return r.id&&r.ios_screen&&!r.open&&!r.demo&&r.samples>0&&!r.splice_count&&!r.has_simulated&&
   !report?.exclusions?.length&&report?.run?.id===r.id&&report?.revision===r.revision
 }
 function binding(){
  const r=meta(),ios=!!r.ios_screen,bound=frameBound();
  $("frameBinding").hidden=!ios;
  $("frameShortcut").hidden=!ios||r.open;
  $("capture").hidden=ios;
  $("frameShortcut").disabled=mutation||(!bound&&!allowed());
  $("frameShortcut").innerHTML=icon(bound?"frames":"upload")+(bound?"管理逐帧数据":"逐帧 CSV");
  $("addFrames").hidden=bound;
  $("addFrames").disabled=mutation||!allowed();
  $("frameData").hidden=$("frameSelectionData").hidden=!bound;
  $("frameData").disabled=mutation;
  $("removeFrames").hidden=!bound;
  $("removeFrames").disabled=mutation||r.open;
  $("bindingTitle").textContent=bound?"已绑定外部逐帧 CSV · "+value(r.intervals," 个间隔",0):"iOS 实测逐帧数据";
  $("bindingNote").textContent=bound?"对齐范围 "+value(r.frame_first_s," s",3)+" – "+value(r.frame_last_s," s",3)+"，偏移 "+value(r.frame_offset_s," s",3)+"。导出值已对齐，重新导入请用 0 秒偏移。编辑前请移除绑定。":
   r.open?"停止采集后可绑定本次测试的实测帧间隔。":
   allowed()?"导入单独测得的呈现时间戳或逐帧耗时，计算选区的 1% Low 与 P99。":
   "仅支持已结束且未剪辑的 iOS 实测记录。有时间轴编辑时请先恢复。"
 }
 function reset(){
  report=null;
  $("perfInterval").hidden=true;
  binding()
 }
 const form=$("frameForm"),dialog=$("frameImporter");
 let selectedRun=null;
 function showImporter(){
  if(frameBound())return $("frameBinding").scrollIntoView({block:"center"});
  if(!allowed()||mutation)throw Error("请等待完整的 iOS 实测记录加载后再导入。");
  selectedRun={id:rid,revision:meta().revision};
  form.reset();
  $("frameRun").textContent=label(meta())+" · 绑定整场记录";
  $("frameMessage").textContent="";
  dialog.showModal()
 }
 async function change(remove){
  if(mutation)return;
  const reference=remove?{id:rid,revision:meta().revision}:selectedRun;
  if(!reference||reference.id!==rid||reference.revision!==meta().revision)throw Error("记录已变更，请重新打开。");
  if(remove&&(!frameBound()||!confirm("仅移除 #"+rid+" 的外部逐帧记录？原始整屏读数和 CSV 文件将保留。")))return;
  mutation=true;binding();
  dialog.querySelectorAll("button,input").forEach(e=>e.disabled=true);
  try{
   const data={...reference};
   if(!remove){
    const file=$("frameFile").files[0],offset=$("frameOffset").valueAsNumber;
    if(!file?.size||file.size>16*1024**2||!finite(offset))throw Error("请选择非空且不超过 16 MiB 的 CSV，并检查偏移秒数。");
    $("frameMessage").textContent="正在校验并对齐帧间隔…";
    try{data.text=new TextDecoder("utf-8",{fatal:true}).decode(await file.arrayBuffer())}
    catch{throw Error("无法读取文件，请使用 UTF-8 编码的 CSV。")}
    data.offset=offset
   }
   await window.Studio?.flush();
   if(rid!==reference.id||meta().revision!==reference.revision||(!remove&&!allowed()))throw Error("记录已变更，请重新打开。");
   const result=await api(remove?"ios-frames-remove":"ios-frames-import",data);
   if(result.id!==reference.id)throw Error("会话编号不匹配，请刷新记录。");
   if(dialog.open)dialog.close();
   delete compareCache[result.id];
   if(rid===result.id)inspection.invalidate();
   await sync();
   if(rid===result.id&&meta().revision!==result.revision)await sync();
   if(rid===result.id&&meta().revision!==result.revision)throw Error("记录已更新，请重新打开以查看最新修订。");
   toast(remove?"已移除外部逐帧数据":"已绑定 "+result.intervals+" 个实测帧间隔")
  }finally{
   mutation=false;
   dialog.querySelectorAll("button,input").forEach(e=>e.disabled=false);
   binding()
  }
 }
 dialog.addEventListener("cancel",e=>{if(mutation)e.preventDefault()});
 async function exportFrames(range){
  if(!frameBound()||mutation)return;
  const id=rid,revision=meta().revision;
  const response=await fetch("/api/ios-frames-export",{method:"POST",headers:{Authorization:"Bearer "+key,"Content-Type":"application/json"},body:JSON.stringify({id})});
  if(!response.ok)throw Error((await response.json()).error||"导出失败");
  const blob=await response.blob();
  if(rid!==id||meta().revision!==revision)throw Error("记录已变更，请重新导出");
  if(!range)return download("对齐时间戳-"+id+".csv",blob);
  const values=(await blob.text()).split(/\r?\n/).slice(1).filter(line=>line.trim()&&+line>=range.start&&+line<=range.end);
  if(values.length<2)throw Error("选区内没有完整的实测帧间隔。");
  download("选区时戳-"+id+".csv",new Blob(["present_s\r\n",values.join("\r\n"),"\r\n"],{type:"text/csv;charset=utf-8"}))
 }
 on("frameData",()=>exportFrames());
 on("frameSelectionData",()=>exportFrames(inspection.selection()));
 on("frameShortcut",showImporter);
 on("addFrames",showImporter);
 on("removeFrames",()=>change(true));
 on("frameForm",async e=>{
  e.preventDefault();
  try{await change(false)}catch(error){
   if(dialog.open)$("frameMessage").textContent=error.message;
   else toast(error.message)
  }
 },"submit");
 return Object.freeze({interval,monitor,binding,reset,frameLabel,frameBound});
})();
