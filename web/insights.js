"use strict";
// A shared timeline keeps the four independently selectable tracks aligned to one clock.
const inspection=(()=>{
 let drafting=false,active=0, lo=0,hi=null, cursor=null, drag=null, report=null, marks=[],schema;
 const androidChannels=['fps','frame_ms','cpu_pct','power_w'], iosChannels=['fps','power_w','battery_pct','battery_c'];
 let channels=androidChannels;
 const iosScope=()=>!!(meta().ios_screen||points[0]?.ios_sample||live()==='ios-wifi');
 const channelName=k=>channels===iosChannels&&k==='fps'?'整屏帧率':
  channels===iosChannels&&k==='power_w'?'电池功率估算':metrics[k][0];
 let revision=0,requested='',total=1;
 const extent=()=>Math.max(last().t||0,meta().display_end??window.Studio?.current()?.display_end??0);
 const end=()=>hi??extent();
 const selectedPoints=()=>points.filter(p=>p.t>=lo&&p.t<=end());
 const options=()=>Object.entries(metrics).filter(([k])=>channels!==iosChannels||
  ['fps','power_w','battery_pct','battery_c','current_ma','voltage_mv','capacity_mah','design_mah'].includes(k))
   .map(([k,m])=>option(k,channelName(k)+' · '+m[1])).join('');
 function rules(reset){
  $('profile').innerHTML=Object.entries(schema.rules).map(([key,[value,min,max,title,unit]])=>
    `<label>${esc(title)} · ${esc(unit)}<input required type="number" data-rule="${key}" min="${min}" max="${max}" step="1" value="${reset?value:(schema.previous[key]??value)}"></label>`).join('')
 }
 function settings(){
  return Object.fromEntries(all('[data-rule]').map(el=>[el.dataset.rule,+el.value]))
 }
 async function init(){
  schema=await api('schema');
  for(const [k,v] of Object.entries(schema.metrics)){
   if(!Object.hasOwn(metrics,k)){
    metrics[k]=v; for(const id of (meta().ios_screen?['cmpMetric']:['m1','m2','cmpMetric']))$(id).insertAdjacentHTML('beforeend',option(k,v[0]+' · '+v[1]))
   }
  }
  rules(false);
  $('traceControls').innerHTML=channels.map((k,i)=>`<select data-trace="${i}" aria-label="轨道 ${i+1}" style="color:${colors[i]}">${options()}</select>`).join('');
  all('[data-trace]').forEach((el,i)=>el.value=channels[i]);
  on('traceControls',e=>{channels[+e.target.dataset.trace]=e.target.value;draw()},'change');
  on('defaults',()=>rules(true));
  on('currentPkg',async()=>{const pkg=await api('foreground',{serial:$('serial').value});if(!pkg)throw Error('无法确认前台应用');$('pkg').value=pkg});
  on('analyze',()=>nav('inspect'));
  for(const id of ['fromSec','toSec'])on(id,()=>{drafting=true;window.Studio?.cutState()},'input');
  on('applyRange',()=>range($('fromSec').valueAsNumber,$('toSec').valueAsNumber));
  on('whole',()=>range(0,null));
  on('reportCsv',()=>csv(selectedPoints()));
  on('reportHtml',async()=>{
   const id=rid;const out=await api('html',{id,start:lo,end:hi});
   download('性能报告-'+id+'.html',new Blob([out],{type:'text/html;charset=utf-8'}))
  });
  on('reportJson',async()=>{const id=rid;const out=await api('report',{id,start:lo,end:hi});saveJson('区间分析-'+id,out)});
  on('capture',async()=>{
    const serial=live(),id=rid;
    if(!serial||!meta().package)throw Error('请先启动指定目标应用的采集');
    if(!confirm('将下载手机当前可见画面，可能包含通知和个人信息。确认继续？'))return;
    const data=await api('capture',{serial,id});
    const bytes=Uint8Array.from(atob(data),c=>c.charCodeAt(0));
    download('屏幕-'+id+'-'+Date.now()+'.png',new Blob([bytes],{type:'image/png'}))
  });
  let marker;
  on('markBtn',()=>{
    if(!points.length)throw Error('请等待首个样本');
    marker={id:rid,revision:meta().revision||0};
    $('markTime').max=last().t;$('markTime').value=Math.min(last().t,cursor??(hi==null?last().t:lo));
    $('markName').value='';$('markDialog').showModal();$('markName').focus()
  });
  on('markForm',async e=>{
    e.preventDefault();
    if(!marker||marker.id!==rid||marker.revision!==(meta().revision||0)){
     $('markDialog').close();throw Error('时间轴已更新，请重新选择标记位置')
    }
    await api('mark',{...marker,t:+$('markTime').value,label:$('markName').value});
    $('markDialog').close();requested='';update();await window.Studio?.marksChanged()
  },'submit');
  for(const id of ['markRow','eventList'])on(id,e=>{
   const b=e.target.closest('[data-go]');if(!b)return;
   const t=+b.dataset.go;cursor=t;
   if(b.dataset.stop)range(t,+b.dataset.stop);
   else range(Math.max(0,t-4),Math.min(last().t,t+4));
   $('traces').scrollIntoView({block:'center'})
  });
  const cv=document.createElement('canvas');$('traces').appendChild(cv);
  const pos=e=>Math.min(total,Math.max(0,(e.offsetX-137)/(cv.clientWidth-159)*total));
  cv.onpointerdown=e=>{if(e.button!==0||!points.length)return;drag=pos(e);cursor=drag;cv.setPointerCapture(e.pointerId);draw()};
  cv.onpointermove=e=>{if(!points.length)return;cursor=pos(e);draw()};
  cv.onpointerup=e=>{
   if(drag==null)return;
   const start=drag,stop=pos(e);drag=null;
   if(Math.abs(start-stop)*cv.clientWidth/total>5)range(Math.min(start,stop),Math.max(start,stop));
   else{cursor=stop;draw()}
  };
  cv.onpointercancel=()=>{drag=null;draw()};
  cv.ondblclick=()=>{cursor=null;range(0,null)};
  if(page==='inspect')update()
 }
 function range(a,b){
  if(!Number.isFinite(a)||a<0||a>extent()||(b!==null&&(!Number.isFinite(b)||b<a||b>extent()+.01))){
    toast('请在已采集时间内选择有效区间');return
  }
  drafting=false;lo=a;hi=b===null?null:Math.min(b,extent());requested='';update()
 }
 function draw(){
  const cv=$('traces').firstElementChild;if(!cv||!cv.clientWidth)return;
  const w=cv.clientWidth,h=cv.clientHeight,ratio=window.devicePixelRatio||1;
  if(cv.width!==Math.round(w*ratio)||cv.height!==Math.round(h*ratio)){
   cv.width=Math.round(w*ratio);cv.height=Math.round(h*ratio)
  }
  const c=cv.getContext('2d');c.setTransform(ratio,0,0,ratio,0,0);c.clearRect(0,0,w,h);
  total=Math.max(1,extent());
  const L=137,W=w-L-22,top=22,H=(h-54)/channels.length;
  const x=t=>L+W*t/total;
  const label=(s,a,y,color,sz=12,align='left')=>{
   c.font=sz+'px "Segoe UI", "Microsoft YaHei"';c.textAlign=align;c.fillStyle=color;c.fillText(s,a,y)
  };
  const t0=cursor??total;
  const skipped=window.Studio?.current()?.exclusions.some(q=>q.start<=t0&&q.end>=t0);
  const at=skipped?{t:t0}:closest(points,t0)||{};
  c.lineWidth=1;c.strokeStyle='#283541';c.setLineDash([4,5]);
  const ticks=Math.max(3,Math.floor(W/110));
  for(let i=0;i<=ticks;i++){
   const t=total*i/ticks,b=x(t);
   c.beginPath();c.moveTo(b,top);c.lineTo(b,h-32);c.stroke();
   label(time(t).slice(total>=3600?0:3),b,h-9,'#8fa2b7',12,'center')
  }
  c.setLineDash([]);
  window.TimeView?.paint(c,points,x,top,h-32);
  channels.forEach((k,i)=>{
   const colour=colors[i],y0=top+H*i;
   const [min,max]=bounds([{data:points,k}]);
   const y=v=>y0+H-11-(v-min)/(max-min)*(H-22);
   label(channelName(k),2,y0+27,'#adbac8',13);label(skipped?'已剔除':val(at[k],k),2,y0+53,colour,15);
   label(num(max,max-min<10?2:0),L-9,y0+16,'#77899d',11,'right');
   label(num(min,max-min<10?2:0),L-9,y0+H-8,'#77899d',11,'right');
   c.beginPath();c.strokeStyle='#293342';c.moveTo(L,y0+H);c.lineTo(w-22,y0+H);c.stroke();
   c.beginPath();c.strokeStyle=colour;c.lineWidth=1.7;
   let prev=null,any=false;
   for(const p of points){
    if(!Number.isFinite(p[k])){prev=null;continue}
    const X=x(p.t),Y=y(p[k]);
    if(!prev||p.break_before||(p.ios_sample&&p.splice_before)||p.t-prev.t>Math.max(3,meta().interval*2.5)){
     c.moveTo(X,Y);c.lineTo(X+.6,Y);
     if(p.ios_sample){c.fillStyle=colour;c.fillRect(X-1.5,Y-1.5,3,3)}
    }
    else c.lineTo(X,Y);
    prev=p;any=true
   }
   c.stroke();c.lineWidth=1;
   if(points.length===1&&any){c.fillStyle=colour;c.beginPath();c.arc(x(points[0].t),y(points[0][k]),3.3,0,Math.PI*2);c.fill()}
   if(!any)label(k==='power_w'&&at.charging?'外部供电 · 无放电功率':'暂无有效数据',L+20,y0+H*.54,'#8293a7');
   if(Number.isFinite(at[k])){
    c.fillStyle=colour;c.beginPath();c.arc(x(at.t),y(at[k]),3.2,0,Math.PI*2);c.fill()
   }
  });
  const a=drag===null?lo:Math.min(drag,cursor),b=drag===null?end():Math.max(drag,cursor);
  if(a>0||b<total-.01){
   c.fillStyle='#08101880';c.fillRect(L,top,x(a)-L,h-54);c.fillRect(x(b),top,x(total)-x(b),h-54);
   c.fillStyle='#66b6ff13';c.fillRect(x(a),top,x(b)-x(a),h-54);c.strokeStyle='#73afff';
   c.strokeRect(x(a),top,x(b)-x(a),h-54)
  }
  for(const cut of window.Studio?.current()?.exclusions||[]){
   const u=x(cut.start),v=x(cut.end);
   c.fillStyle='#ff747433';c.fillRect(u,top,Math.max(2,v-u),h-54);
   c.fillStyle='#ff7c82';c.fillRect(u,top,Math.max(2,v-u),2)
  }
  for(const m of marks){
   c.fillStyle='#ffbd70';c.fillRect(x(m.t),top,1,h-54);
   label('◆',x(m.t),16,'#ffbd70',13,'center')
  }
  if(Number.isFinite(at.t)){
   c.fillStyle='#c5ddee99';c.fillRect(x(at.t),top,1,h-54);
   $('cursorTime').textContent=time(at.t)+'  /  '+num(at.t,3)+' s'+(at.simulated?' · 模拟补点':at.splice_before?' · 拼接处':'')
  }
 }
 function show(out){
  let s=out.summary,h=out.hardware,config=out.profile;
  $('region').textContent=s.samples?num(s.start,2)+' – '+num(s.end,2)+' 秒':'选区无样本';
  const quality=[
   ['采样完整率',Number.isFinite(s.sample_coverage)?num(s.sample_coverage,1)+'%':'—'],
   ['估算缺样',s.sample_missing??'—'],
   ['采样耗时 P95',Number.isFinite(s.latency_p95_ms)?num(s.latency_p95_ms,1)+' ms':'—']
  ];
  if(!s.ios_screen&&!iosScope()){
   const method={counted:'实计帧数',estimated:'帧率估算',mixed:'实计与估算'};
   quality.push(['能耗口径',method[s.energy_method]||'—'],
                ['计入帧数',num(s.energy_frames,s.energy_method==='counted'?0:1)],
                ['能耗区间',Number.isFinite(s.energy_seconds)?num(s.energy_seconds,2)+' s':'—'])
  }
  $('sampleHealth').innerHTML=quality.map(([name,value])=>kv(name,value)).join('');
  if(s.ios_screen||iosScope()){
   $('summaryRows').innerHTML=[
    ['整屏平均 FPS',num(s.fps,2)],['整屏最低 FPS',num(s.fps_min,2)],['整屏最高 FPS',num(s.fps_max,2)],
    ['FPS 标准差',num(s.fps_std,2)],['帧率样本',s.fps_count],['有效采集',num(s.foreground_s)+' s'],
    ['电池端平均功率估算',val(s.power_w,'power_w')],['功率读数',s.power_samples],['有效放电',num(s.seconds)+' s'],
    ['放电能量估算',s.seconds?num(s.wh,5)+' Wh':'—'],['电池最高温',val(s.battery_c,'battery_c')],
    ['满充容量参考',val(s.capacity_mah,'capacity_mah')]
   ].map(p=>kv(...p)).join('');
   $('quality').textContent='iOS 整屏 · Core Animation 含系统界面，无法识别应用或逐帧间隔。电池数据按设备更新节奏入库，仅对连续有效读数积分。';
   $('hardwareInfo').innerHTML=kv('机型',h.market_name||meta().model||'—')+kv('系统',h.rom||'iOS')+
    kv('连接',iosLink(meta(),points))+kv('帧率范围','整屏 Core Animation')+kv('功率来源',iosLink(meta(),points)==='USB'?'USB 不计放电功率':'IOPMPowerSource · 低频估算');
  }else{
  $('summaryRows').innerHTML=[
   ['平均 FPS',num(s.fps,2)],['1% Low',num(s.low_1_fps,2)],['FPS 标准差',num(s.fps_std,2)],
   ['最低 FPS',num(s.fps_min,2)],['帧时间 P99',val(s.p99_ms,'frame_ms')],['帧时间标准差',val(s.frame_std_ms,'frame_ms')],
   ['卡顿次数',s.jank_total??'—'],['慢帧数',s.slow_count??'—'],['下降超过 8 FPS',s.drops??'—'],
   ['应用 CPU',val(s.app_cpu_pct,'app_cpu_pct')],['整机 CPU',val(s.cpu_pct,'cpu_pct')],['GPU',val(s.gpu_pct,'gpu_pct')],
   ['平均功耗',val(s.power_w,'power_w')],['每帧能耗',val(s.mj_per_frame,'mj_per_frame')],['有效放电',num(s.seconds)+' s'],
   ['电池最高温',val(s.battery_c,'battery_c')],['满充容量',val(s.capacity_mah,'capacity_mah')],['应用内存峰值',val(s.app_mem_max,'app_mem_mb')]
  ].map(p=>kv(...p)).join('');
  $('quality').textContent=(s.simulated_samples?'本区间含 '+s.simulated_samples+' 个模拟点，已参与统计。':'')+'前台样本 '+s.active+' / '+s.samples+'，有 FPS 读数 '+s.fps_count+' 个。有效帧间隔 '+s.intervals+' 条，环形记录缺口 '+s.sf_gaps+' 次。1% Low 用最慢 1% 帧的平均间隔换算，少于 100 帧留空。目标 '+config.target_fps+' FPS，达到其 95% 的样本占比 '+(s.meet_pct==null?'—':num(s.meet_pct)+'%')+'。';
  $('hardwareInfo').innerHTML=kv('机型',h.market_name||meta().model||'—')+kv('系统',h.android?'Android '+h.android:'—')+
    kv('芯片',h.soc||'—')+kv('GPU',h.gpu||'—')+kv('核心',h.clusters||'—')+kv('分辨率',h.resolution||'—')+kv('内存',h.ram_gb?h.ram_gb+' GiB':'—')+kv('应用版本',h.app_version||'—')+
    kv('采样 / PSS 周期',meta().interval+' s / '+config.pss_interval+' s');
  }
  $('eventCount').textContent=out.events.length+' 段异常 · '+out.marks.length+' 个标记';
  const rows=[...out.events,...out.marks.map(m=>({name:'◆ '+m.label,start:m.t,end:m.t,count:'标记'}))].sort((a,b)=>a.start-b.start);
  $('eventList').innerHTML=rows.map(r=>`<button data-go="${r.start}"><span>${time(r.start)} — ${time(r.end)}</span><b>${esc(r.name)}</b><small>${r.count==='标记'?r.count:r.count+' 次采样'}</small></button>`).join('')||'<p>此区间没有触发告警或记录标记。</p>';
 }

 async function syncReport(token,stamp){
  const id=rid;
  const jobs=[api('report',{id,start:lo,end:hi})];
  const full=lo===0&&hi===null;
  if(!full&&(!report||live()||!requested))jobs.push(api('context',{id}));
  const [out,ctx]=await Promise.all(jobs);
  if(token!==revision||id!==rid||page!=='inspect'){if(token===revision)requested='';return}
  if(out.revision!==undefined&&out.revision!==(meta().revision||0)){requested='';return}
  report=out;
  if(full)marks=out.marks;
  else if(ctx)marks=ctx.marks;
  $('markRow').innerHTML=marks.map((m,i)=>`<button data-go="${m.t}" data-stop="${marks[i+1]?.t??last().t}">◆ ${time(m.t)} · ${esc(m.label)}</button>`).join('');
  show(out);draw()
 }
 function invalidate(){
  drafting=false;revision++;requested='';cursor=drag=null;lo=0;hi=null;report=null;marks=[]
 }
 function update(){
  window.PowerCalibration?.update();
  if(!schema)return;
  if(active!==rid){active=rid;invalidate()}
  const ios=iosScope(), tracks=ios?iosChannels:androidChannels;
  if(channels!==tracks){
   channels=tracks;
   all('[data-trace]').forEach((el,i)=>{el.innerHTML=options();el.value=channels[i]});
   const hint=$('cursorTime').previousElementSibling;
   if(hint){
    if(!hint.dataset.original)hint.dataset.original=hint.textContent;
    hint.textContent=ios?'iOS 整屏采集仅支持拼接。绿色实线表示接缝，不跨接缝计算能量。':hint.dataset.original;
   }
  }
  if(!drafting)$('fromSec').value=+lo.toFixed(3);
  if(!drafting)$('toSec').value=+end().toFixed(3);
  $('capture').disabled=ios||!live()||!meta().package;
  $('markBtn').disabled=!points.length;
  draw();
  if(!rid){
   for(let id of ['summaryRows','sampleHealth','quality','region','hardwareInfo','markRow','eventList','eventCount','cursorTime'])$(id).textContent='';
   return
  }
  window.Studio?.cutState();
  const stamp=[rid,lo,hi,points.length,!!live(),meta().revision].join('/');
  if(stamp!==requested&&drag===null){
   const current=++revision;
   syncReport(current,stamp).catch(e=>{if(current===revision){toast(e.message);requested=''}});
   requested=stamp
  }
 }
 init().catch(e=>toast(e.message));
 return {update,settings,range,invalidate,cursorTime:()=>cursor??end(),selection:()=>({start:lo,end:end(),drafting,selected:!drafting&&hi!==null}),reset:()=>{invalidate();update()}}
})();
