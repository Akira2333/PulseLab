"use strict";
const $ = id=>document.getElementById(id), all = q=>Array.from(document.querySelectorAll(q));
const esc=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const paths={
 display:'M2 4h20v15H2zM8 22h8M12 7v9M8 11h8M9 8l6 6M9 14l6-6',
 studio:"M3 4h18v16H3zM7 14l3-3 3 3 3-4 5 6M9 8h.1M3 16l4-2",
 monitor:"M3 4h18v13H3zM9 21h6m-3-4v4M6 11h3l2-4 3 7 2-4h2",
 compare:"M3 3v18h18M7 16v-4m5 4V6m5 10V9",
 frames:"M8 3H4a1 1 0 0 0-1 1v4m13-5h4a1 1 0 0 1 1 1v4M3 16v4a1 1 0 0 0 1 1h4m8 0h4a1 1 0 0 0 1-1v-4M7 12h3l2-5 2 10 2-5h1",
 battery:"M3 6h15v12H3zM21 10v4M11 8l-3 5h5l-3 3",
 automation:"M10 4a6 6 0 1 0-6 10M8 9l5 12 2-5 5-2zM15 16l5 5M3 3l1 1m5-3v2m5 1-1 1",
 devices:"M5 7h14v5a7 7 0 0 1-14 0zM9 3v4m6-4v4m-3 12v3",
 plus:"M5 12h14m-7-7v14", right:"m9 6 6 6-6 6", x:"m6 6 12 12M6 18 18 6",
 phone:"M7 2h10a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2zM11 18h2",
 help:"M22 12A10 10 0 1 1 2 12a10 10 0 1 1 20 0M9 9a3 3 0 1 1 4 3l-1 1v1m0 3h.01",
 exit:"M11 4H4v16h7m-1-8h11m-4-4 4 4-4 4", play:"M6 4l13 8-13 8z",stop:"M5 5h14v14H5z",
 save:"M4 3h13l4 4v14H4zM8 3v6h8V3M8 21v-7h9v7",download:"M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5",
 bolt:"M13 2 4 14h7l-1 8 10-13h-8z",pulse:"M2 12h5l3-9 4 18 3-9h5",
 cpu:"M5 5h14v14H5zM9 9h6v6H9zM9 2v3m6-3v3m-6 14v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3",
 temp:"M9 14V5a3 3 0 0 1 6 0v9a5 5 0 1 1-6 0M12 9v9M18 6h2m-2 4h2",
 trash:"M3 6h18M5 6l1 15h12l1-15M9 6V3h6v3m-5 4v7m4-7v7"
};
function icon(name){return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><path d="${paths[name]}"/></svg>`}
paths.inspect='M3 4v16h18M6 12l4-4 4 6 6-9M10 4v2m0 6v5m5-13v6m0 6v1';
paths.fidelity='M3 4h18v16H3zM12 4v16M6 14l2-3 4 5m1-2 4-6 4 6M6 7h2';
const pages={monitor:'实时监测',inspect:'区间分析',studio:'报告设计',compare:'多机对比',frames:'帧率核验',fidelity:'画质对比',battery:'续航预测',display:'屏幕功耗',automation:'操作回放',devices:'设备管理'};
const colors=['#59e5ba','#ad97ff','#68b3ff','#ffba72'];
const metrics={
 fps:['呈现帧率','FPS',1],power_w:['整机功耗','W',2],cpu_pct:['CPU 占用','%',1],battery_c:['电池温度','°C',1],
 frame_ms:['平均帧时间','ms',2],frame_p95_ms:['P95 帧时间','ms',1],frame_max_ms:['最长帧时间','ms',1],jank:['卡顿','次',0],big_jank:['严重卡顿','次',0],refresh_hz:['刷新率','Hz',1],gfx_fps:['应用绘制率','FPS',1],frames_per_j:['能效','帧/J',2],
 app_cpu_pct:['应用 CPU','%',1],cpu_mhz:['CPU 最高频率','MHz',0],cpu_c:['CPU 温度','°C',1],gpu_pct:['GPU 占用','%',1],gpu_mhz:['GPU 频率','MHz',0],gpu_c:['GPU 温度','°C',1],app_mem_mb:['应用 PSS','MiB',0],mem_mb:['已用内存','MiB',0],mem_total_mb:['总内存','MiB',0],
 rx_kbs:['下行速率','KiB/s',1],tx_kbs:['上行速率','KiB/s',1],voltage_mv:['电池电压','mV',0],current_ma:['电池电流','mA',1],avg_current_ma:['平均电流','mA',1],battery_pct:['剩余电量','%',0],charge_mah:['剩余容量','mAh',0],capacity_mah:['满充容量','mAh',0],design_mah:['设计容量','mAh',0],remaining_wh:['剩余能量','Wh',2],
 light_lux:['环境光','lx',1],pressure_hpa:['气压','hPa',1],accel_ms2:['加速度','m/s²',2],ambient_c:['环境温度','°C',1],humidity_pct:['湿度','%',1],thermal_status:['热状态','级',0],
 camera_fps:['相机采样率','FPS',1],optical_fps:['画面变化率','次/s',1],optical_delta:['亮度差','灰阶',2]
};
Object.assign(metrics,{
 brightness_pct:['屏幕亮度','%',1],skin_c:['机身温度','°C',1],low_1_fps:['滚动 1% Low','FPS',1],
 mj_per_frame:['每帧能耗','mJ',2],app_mem_age_s:['PSS 数据年龄','s',1],sensor_age_s:['快照重复时长','s',1],
 frame_p99_ms:['P99 帧时间','ms',1],sf_refresh_hz:['SF 刷新率','Hz',1],
 app_threads:['应用线程','个',0],app_rss_mb:['应用 RSS','MiB',0],app_swap_mb:['应用 Swap','MiB',0],
 app_java_mb:['Java 堆','MiB',0],app_native_mb:['原生堆','MiB',0],app_graphics_mb:['图形内存','MiB',0],
 gyro_rads:['角速度','rad/s',2],proximity_cm:['接近距离','cm',1],magnetic_ut:['磁场','μT',1]
});
const groups={
 '常用':'frame_ms low_1_fps gpu_pct app_mem_mb cpu_mhz gpu_mhz rx_kbs tx_kbs current_ma voltage_mv cpu_c frames_per_j brightness_pct skin_c jank mj_per_frame',
 '帧率':'fps gfx_fps frame_ms frame_p95_ms frame_p99_ms frame_max_ms jank big_jank refresh_hz sf_refresh_hz sf_frames frames_per_j camera_fps optical_fps',
 '资源':'cpu_pct app_cpu_pct cpu_mhz cpu_c gpu_pct gpu_mhz gpu_c mem_total_mb mem_mb app_mem_mb rx_kbs tx_kbs app_threads app_rss_mb app_swap_mb app_java_mb app_native_mb app_graphics_mb',
 '电池':'power_w battery_pct current_ma avg_current_ma voltage_mv battery_c charge_mah capacity_mah design_mah remaining_wh',
 '传感器':'brightness_pct skin_c light_lux pressure_hpa accel_ms2 ambient_c humidity_pct thermal_status cpu_c gpu_c gyro_rads proximity_cm magnetic_ut sensor_age_s'
};
metrics.sf_frames=['新呈现帧','帧',0];
let key=location.hash.slice(1)||sessionStorage.pulse;
if(key){sessionStorage.pulse=key; history.replaceState(null,'','/')}
let page='monitor',state={runs:[],devices:[],sessions:{}},rid=0,points=[],span=0,cat='常用',selected=[],scenes=[],prediction,first=true,busy=false,toastID,compareCache={},lastNotice='',scripts={},timer;
const last=()=>points[points.length-1]||{}, meta=(id=rid)=>state.runs.find(r=>r.id===+id)||{},live=()=>Object.keys(state.sessions).find(s=>state.sessions[s].id===rid);
const num=(x,n=1)=>Number.isFinite(x)?x.toFixed(n):'—', fmt=(v,k)=>num(v,metrics[k][2]);
const val=(v,k)=>Number.isFinite(v)?fmt(v,k)+' '+metrics[k][1]:'—';
const label=r=>(r.ios_screen&&!r.name.startsWith('[iOS 整屏]')?'[iOS 整屏] ':'')+(r.demo?'[演示] ':'')+(r.has_simulated?'[含模拟补点] ':'')+(r.splice_count?'[已拼接] ':'')+r.model+' · '+r.name+' #'+r.id;
const option=(k,t)=>`<option value="${esc(k)}">${esc(t)}</option>`;
const kv=(k,v)=>`<div class="kv"><span>${esc(k)}</span><b title="${esc(v)}">${esc(v)}</b></div>`;
function time(s){s=Math.max(0,Math.round(s||0));return [Math.floor(s/3600),Math.floor(s/60)%60,s%60].map(n=>String(n).padStart(2,'0')).join(':')}
async function api(op,d={}){
 const resp=await fetch('/api/'+op,{method:'POST',headers:{Authorization:'Bearer '+key,'Content-Type':'application/json'},body:JSON.stringify(d)});
 const r=await resp.json();if(!resp.ok)throw Error(r.error||'请求失败');$('version').textContent='v'+r.version;return r.data;
}
function toast(msg){const el=$('toast');el.textContent=msg;if(el.showPopover)el.showPopover();else el.style.display='block';clearTimeout(toastID);toastID=setTimeout(()=>el.hidePopover?el.hidePopover():el.style.display='none',4500)}
const protect=fn=>async e=>{try{await fn(e)}catch(err){toast(err.message)}};
function on(id,fn,ev='click'){$(id).addEventListener(ev,protect(fn))}
function nav(name){
 page=name;
 for(let p in pages)$(p).hidden=p!==name;
 all('[data-page]').forEach(b=>b.classList.toggle('active',b.dataset.page===name));
 $('title').textContent=$('current').textContent=pages[name];
 $('history').hidden=!['monitor','frames','inspect','studio'].includes(name);
 $('new').hidden=name==='devices'||name==='display';
 window.scrollTo(0,0);render();if(name==='automation')loadScripts().catch(e=>toast(e.message));
}
function choice(el,html,value){if(el.dataset.options!==html){el.innerHTML=html;el.dataset.options=html}
 if([...el.options].some(x=>x.value===String(value)))el.value=value;}
function download(name,blob){let a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download='PulseLab-'+name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),10000)}
function saveJson(name,obj){download(name+'.json',new Blob([JSON.stringify(obj,null,2)],{type:'application/json'}))}
function csv(source=points){
 if(!source.length)throw Error('没有可导出样本');
 const cols=[...new Set(['run','demo','model','name','target','splice_count','simulated_samples','simulated','splice_before',...source.flatMap(Object.keys)])],r=meta();
 const cell=v=>{let s=typeof v==='object'&&v!==null?JSON.stringify(v):String(v??'');if(typeof v==='string'&&/^[\s=+\-@]/.test(s))s="'"+s;return '"'+s.replace(/"/g,'""')+'"'};
 const out=[cols.join(','),...source.map(p=>{const v={run:rid,demo:r.demo,model:r.model,name:r.name,target:r.package,...p,simulated:!!p.simulated,splice_before:!!p.splice_before,splice_count:r.splice_count||0,simulated_samples:r.simulated_samples||0};return cols.map(c=>cell(v[c])).join(',')})];
 download((r.demo?'演示-':'')+(r.has_simulated?'含模拟补点-':'')+rid+'.csv',new Blob(['\ufeff'+out.join('\r\n')],{type:'text/csv;charset=utf-8'}))
}
function settings(){
 $('nav').innerHTML=Object.entries(pages).map(([k,v],i)=>(i===0?'<small>性能分析</small>':i===6?'<small>测试工具</small>':'')+`<button data-page="${k}" data-icon="${k}">${v}</button>`).join('');
 all('[data-icon]').forEach(b=>b.insertAdjacentHTML('afterbegin',icon(b.dataset.icon)));
 all('[data-page]').forEach(b=>b.onclick=()=>nav(b.dataset.page));
 const opts=Object.entries(metrics).map(([k,[a,b]])=>option(k,a+' · '+b)).join('');
 $('m1').innerHTML=$('cmpMetric').innerHTML=opts;$('m2').innerHTML=option('','关闭副轴')+opts;$('m2').value='power_w';
 $('category').innerHTML=Object.keys(groups).map(k=>`<button data-cat="${k}">${k}</button>`).join('');
}
function spark(data,color){
 if(data.length<2)return '';
 let lo=Math.min(...data), hi=Math.max(...data),id='s'+color.slice(1);
 let line=data.map((x,i)=>[i*130/(data.length-1),48-(x-lo)/(hi-lo||1)*41].join(',')).join(' ');
 return `<svg class="spark" viewBox="0 0 130 56" preserveAspectRatio="none"><defs><linearGradient id="${id}" x1="0" x2="0" y1="0" y2="1"><stop stop-color="${color}" stop-opacity=".24"/><stop offset="1" stop-color="${color}" stop-opacity=".01"/></linearGradient></defs><polygon points="0,56 ${line} 130,56" fill="url(#${id})"/><polyline points="${line}" fill="none" stroke="${color}" stroke-width="1.6" stroke-linejoin="round"/></svg>`
}
function meanPower(data,interval){
 let integral=0,seconds=0;
 for(let i=1;i<data.length;i++){
  const a=data[i-1],b=data[i],dt=b.t-a.t;
  if(!b.break_before&&dt>0&&dt<=Math.max(3,interval*2.5)&&a.is_foreground===true&&b.is_foreground===true&&
      a.foreground===b.foreground&&Number.isFinite(a.power_w)&&Number.isFinite(b.power_w)){
   integral+=dt*(a.power_w+b.power_w)/2;seconds+=dt
  }
 }
 return seconds?integral/seconds:null
}
const metricLabel=k=>meta().ios_screen&&k==='fps'?'整屏 CA 帧率':meta().ios_screen&&k==='power_w'?'低频放电估算':metrics[k][0];
function dashboard(){
 const p=last(),r=meta(), show=span?points.filter(v=>v.t>=p.t-span):points;
 $('cards').innerHTML=['fps','power_w','cpu_pct','battery_c'].map((k,i)=>{
  const data=show.filter(v=>v.is_foreground&&Number.isFinite(v[k])).map(v=>v[k]),avg=data.reduce((x,y)=>x+y,0)/data.length;
  let note='均值 '+fmt(k==='power_w'?(r.ios_screen?r.power_w:meanPower(show,r.interval)):avg,k);
  if(k==='power_w'&&r.ios_screen)note=r.open?'仅显示新鲜电池读数':'全程估算 '+fmt(r.power_w,k);
  if(k==='power_w'&&p.charging)note='外部供电';
  return `<button class="metric" data-k="${k}" style="--c:${colors[i]}"><h3>${icon(['pulse','bolt','cpu','temp'][i])}${metricLabel(k)}</h3><div class="number"><strong>${fmt(p[k],k)}</strong><em>${metrics[k][1]}</em></div><small>${note}</small>${spark(data.slice(-42),colors[i])}</button>`
 }).join('');
 const supply=p.battery_simulated?'模拟电池':p.charging===true?'外接供电':p.charging===false?'电池供电':'供电未知';
 $('summary').innerHTML=`<div class="model"><b>${esc(r.model||'等待设备')}</b><div>${esc(r.name||'请新建测试')}</div></div>${kv(supply,val(p.battery_pct,'battery_pct'))}<div class="meter">${Array.from({length:30},(_,i)=>'<span class="'+(i*100/30<p.battery_pct?'on':'')+'"></span>').join('')}</div><hr>`+
 kv('测试时长',time(p.t))+(r.ios_screen?kv('统计范围','整屏 Core Animation'):kv('前台应用',p.foreground||'—'))+kv('屏幕刷新率',val(p.refresh_hz,'refresh_hz'))+kv('采样间隔',r.interval?r.interval+' 秒':'—')+kv('数据来源',r.demo?'演示数据':p.link||'—');
 all('[data-cat]').forEach(b=>b.classList.toggle('sel',cat===b.dataset.cat));
 $('details').innerHTML=groups[cat].split(' ').map(k=>kv(metrics[k][0],val(p[k],k))).join('')+
 (cat==='资源'?(p.cpu_cores_mhz||[]).map((v,i)=>kv('核心 '+i,val(v,'cpu_mhz'))).join('')+
 (p.cpu_cores_pct||[]).map((v,i)=>kv('核心 '+i+' 占用',val(v,'cpu_pct'))).join('')+
 (p.cpu_limits_mhz||[]).map((v,i)=>kv('核心 '+i+' 上限',val(v,'cpu_mhz'))).join('')+kv('PSS 数据年龄',val(p.app_mem_age_s,'app_mem_age_s')):'')+
 (cat==='电池'?kv('容量来源',p.capacity_source||'—')+kv('电流来源',p.current_source||'—')+
    kv('原始电流',p.current_raw_ma==null?'—':num(p.current_raw_ma,1)+' mA')+
    (p.current_inverted?kv('电流方向','按放电状态校正'):''):'');
 chart('mainPlot',[$('m1').value,$('m2').value].filter(Boolean).map((k,i)=>({k,data:show,color:colors[i],name:metricLabel(k)})),true);
}

function bounds(series){
 let lo=Infinity,hi=-Infinity;
 for(const {data,k} of series)for(const p of data){
   if(Number.isFinite(p[k])){lo=Math.min(lo,p[k]);hi=Math.max(hi,p[k])}
 }
 if(!Number.isFinite(lo))return [0,1];
 const pad=(hi-lo)*.13||Math.max(1,hi*.05);
 const step=10**Math.floor(Math.log10((hi-lo+2*pad)/4));
 return [Math.max(lo>=0?0:-Infinity,Math.floor((lo-pad)/step)*step),Math.ceil((hi+pad)/step)*step]
}
function closest(data,t){
 let a=0,b=data.length-1;
 while(a<b){const m=(a+b)>>1;if(data[m].t<t)a=m+1;else b=m}
 return a>0&&Math.abs(data[a-1].t-t)<Math.abs(data[a].t-t)?data[a-1]:data[a]
}
const charts={};
function chart(id,series,dual=false){
 const box=$(id);if(!box.clientWidth)return;
 charts[id]={series,dual};
 if(!box.firstChild)box.innerHTML='<canvas></canvas><div class="tip" hidden></div>';
 const can=box.firstChild,tip=box.lastChild,ctx=can.getContext('2d');
 const w=box.clientWidth,h=box.clientHeight,ratio=Math.max(1,window.devicePixelRatio);
 can.width=w*ratio;can.height=h*ratio;ctx.scale(ratio,ratio);
 const left=48,right=dual&&series.length>1?48:16,top=17,bottom=34,W=w-left-right,H=h-top-bottom;
 const min=Math.min(...series.map(s=>s.data[0]?.t||0),Infinity);
 const max=Math.max(...series.map(s=>s.data[s.data.length-1]?.t||0),min+1);
 const X=t=>left+(t-min)*W/(max-min);
 let axes=dual?series.map(s=>bounds([s])):[bounds(series)];
 function Y(v,i){let [a,b]=axes[dual?i:0];return top+(b-v)/(b-a)*H}
 function draw(px){
  ctx.clearRect(0,0,w,h);ctx.font='12px Consolas, monospace';ctx.textBaseline='middle';ctx.lineWidth=1;
  for(let i=0;i<=4;i++){
   const yy=top+i*H/4;
   ctx.beginPath();ctx.setLineDash([4,5]);ctx.strokeStyle='#2b3442';ctx.moveTo(left,yy);ctx.lineTo(w-right,yy);ctx.stroke();
   axes.forEach(([a,b],j)=>{
    ctx.textAlign=j?'left':'right';ctx.fillStyle='#8696ac';
    ctx.fillText(num(b-i*(b-a)/4,b-a<5?2:b-a<20?1:0),j?w-right+10:left-10,yy)
   });
  }
  let nx=Math.max(2,Math.min(8,Math.floor(W/80)));
  ctx.textAlign='center';ctx.fillStyle='#8594a9';
  if(Number.isFinite(min))for(let i=0;i<=nx;i++){
    const t=min+(max-min)*i/nx;ctx.fillText(time(t).slice(max>=3600?0:3),X(t),h-11)
  }
  ctx.setLineDash([]);let any=false;
  if(id!=='cmpPlot'&&series.length)window.TimeView?.paint(ctx,series[0].data,X,top,h-bottom);
  series.forEach(({k,data,color},i)=>{
   let segment=[],prior;
   function stroke(){
    if(!segment.length)return;
    any=true;
    ctx.lineJoin='round';ctx.lineWidth=1.9;ctx.strokeStyle=color;ctx.fillStyle=color;ctx.beginPath();
    if(segment.length===1){ctx.arc(...segment[0],2.5,0,2*Math.PI);ctx.fill()}
    else{
     ctx.moveTo(...segment[0]);for(let j=1;j<segment.length;j++)ctx.lineTo(...segment[j]);ctx.stroke();
     if(dual){
      let gradient=ctx.createLinearGradient(0,top,0,h-bottom);
      gradient.addColorStop(0,color+'28');gradient.addColorStop(1,color+'02');ctx.fillStyle=gradient;
      ctx.lineTo(segment[segment.length-1][0],h-bottom);ctx.lineTo(segment[0][0],h-bottom);ctx.closePath();ctx.fill()
     }
    }
    segment=[];
   }
   for(const p of data){
    if(p.break_before||!Number.isFinite(p[k])||(prior&&p.t-prior.t>12))stroke();
    if(Number.isFinite(p[k]))segment.push([X(p.t),Y(p[k],i)]);
    prior=p;
   }
   stroke()
  });
  if(!any){ctx.textAlign='center';ctx.fillStyle='#8d9bad';ctx.fillText('暂无有效样本',w/2,h/2)}
  if(!any||px==null){tip.hidden=true;return}
  let t=min+(px-left)/W*(max-min);
  ctx.strokeStyle='#8b9fb886';ctx.lineWidth=1;ctx.beginPath();ctx.moveTo(px,top);ctx.lineTo(px,h-bottom);ctx.stroke();
  let html=time(t);
  series.forEach(({k,data,name,color},i)=>{
   const p=closest(data,t);
   const missing=p&&p.break_before&&t<p.t-.5*(meta().interval||1);
   const v=p&&!missing&&Math.abs(p.t-t)<=6?p[k]:null;
   if(Number.isFinite(v)){ctx.beginPath();ctx.fillStyle=color;ctx.arc(X(p.t),Y(v,i),3.5,0,Math.PI*2);ctx.fill()}
   html+=`<div style="color:${color}">${esc(name)}　${val(v,k)}${p?.simulated?' · 模拟':''}</div>`
  });
  tip.innerHTML=html;tip.hidden=false;tip.style.top='14px';tip.style.left=Math.max(3,px+tip.offsetWidth+15>w?px-tip.offsetWidth-14:px+13)+'px'
 }
 const selectable=(id==='mainPlot'||id==='framePlot')&&!meta().open&&max>min&&points.length>1;
 const axisX=e=>Math.min(w-right,Math.max(left,e.offsetX));
 can.onpointerdown=e=>{
  if(!selectable||e.button!==0)return;
  can.dragFrom=axisX(e);can.ownerRun=rid;can.setPointerCapture(e.pointerId)
 };
 can.onpointermove=e=>{
  can.px=axisX(e);draw(can.px);
  if(can.dragFrom!=null){
   tip.hidden=true;ctx.fillStyle='#6fbfff30';ctx.strokeStyle='#6fbfff';
   ctx.fillRect(can.dragFrom,top,can.px-can.dragFrom,H);ctx.strokeRect(can.dragFrom,top,can.px-can.dragFrom,H)
  }
 };
 can.onpointercancel=()=>{can.dragFrom=null;draw()};
 can.onpointerup=e=>{
  const a=can.dragFrom,b=axisX(e);can.dragFrom=null;draw();
  if(!selectable||rid!==can.ownerRun||a==null||Math.abs(a-b)<6)return;
  const seconds=x=>Math.max(min,Math.min(max,min+(x-left)*(max-min)/W));
  nav('inspect');inspection.range(seconds(Math.min(a,b)),seconds(Math.max(a,b)))
 };
 can.onpointerleave=()=>{can.px=null;draw()};
 draw(can.px)
}
function exportChart(id){
 const box=$(id),can=box.firstChild,sets=charts[id]?.series;
 if(!can||!sets?.length||!sets.some(s=>s.data.some(p=>Number.isFinite(p[s.k]))))throw Error('没有可导出曲线');
 can.onpointerleave();
 const out=document.createElement('canvas'),width=out.width=1800,pad=76,top=185+sets.length*42;
 out.height=top+Math.max(460,Math.round((width-pad*2)*can.height/can.width))+100;
 const c=out.getContext('2d');c.fillStyle='#151b24';c.fillRect(0,0,width,out.height);
 c.fillStyle=colors[0];c.font='bold 34px Segoe UI';c.fillText('PulseLab',pad,72);
 c.fillStyle='#edf3ff';c.font='bold 38px Microsoft YaHei';c.fillText(pages[page],pad+185,72);
 c.font='25px Microsoft YaHei';c.fillStyle='#a4b4c8';
 c.fillText(page==='compare'?'相对测试时间 · '+metrics[$('cmpMetric').value].join(' ').replace(/ \d$/,''):label(meta()),pad,130,width-2*pad);
 sets.forEach(({name,color,k},i)=>{c.fillStyle=color;c.fillText('●  '+name+'  ('+metrics[k][1]+')',pad,184+i*42,width-2*pad)});
 c.drawImage(can,pad,top,width-2*pad,out.height-top-100);
 const simulated=sets.some(s=>s.data.some(p=>p.simulated));
 c.fillStyle=simulated?'#ffbd73':'#97a4ba';
 c.fillText(new Date().toLocaleString()+'     横轴为当前时间轴，缺失数据以断点表示'+(simulated?'   /   含模拟补点，统计包含模拟值':''),pad,out.height-38);
 out.toBlob(b=>download(page+'-'+Date.now()+'.png',b))
}
async function compare(){
 const k=$('cmpMetric').value;
 $('runs').innerHTML=state.runs.map(r=>`<label style="--c:${colors[selected.indexOf(r.id)]||colors[0]}"><input type="checkbox" data-run="${r.id}" ${selected.includes(r.id)?'checked':''}>${esc(label(r))}</label>`).join('');
 const rows=selected.map(id=>meta(id)).filter(r=>r.id);
 const sets=await Promise.all(rows.map(async(r,i)=>{
  if(!compareCache[r.id]||r.open||compareCache[r.id].length!==r.samples){
   const known=r.open?compareCache[r.id]||[]:[];
   const more=await api('points',{id:r.id,after:known[known.length-1]?.seq??-1});
   compareCache[r.id]=known.concat(more)
  }
  return {data:compareCache[r.id],name:label(r),k,color:colors[i]}
 }));
 if(page!=='compare')return;
 chart('cmpPlot',sets);
 $('table').innerHTML=`<table><thead><tr><th>测试会话</th><th>平均 FPS</th><th>帧时间 ms</th><th>平均功耗 W</th><th>CPU %</th><th>峰值温度 °C</th><th>有效放电</th><th>操作</th></tr></thead><tbody>${rows.map((r,i)=>`<tr><td><span class="dot" style="background:${colors[i]}"></span><button data-open="${r.id}" class="bare">${esc(label(r))}</button></td><td>${num(r.fps)}</td><td>${num(r.frame_ms,2)}</td><td>${num(r.power_w,2)}</td><td>${num(r.cpu_pct)}</td><td>${num(r.battery_c)}</td><td>${r.open?'采集中':time(r.seconds)}</td><td><button class="square" title="删除会话" data-delete="${r.id}" ${r.open?'disabled':''}>${icon('trash')}</button></td></tr>`).join('')}</tbody></table>`
}
function frames(){
 const p=last(),cam=state.camera;
 const sets=(meta().ios_screen?['fps']:['fps','gfx_fps','optical_fps']).map((k,i)=>({k,name:metricLabel(k),data:points,color:colors[i]}));
 $('frameLegend').innerHTML=sets.map(s=>`<span class="dot" style="background:${s.color}"></span>${s.name} ${val(p[s.k],s.k)}`).join('');
 chart('framePlot',sets);
 $('frameNote').innerHTML=meta().ios_screen?'<p>仅整屏 Core Animation 趋势，无法核验应用原生渲染、插帧或 Android 合成器上报。</p>':kv('SF 记录',p.sf_note||'—')+kv('光学判断',p.optical_status||'—')+kv('相机帧率',val(p.camera_fps,'camera_fps'))+kv('SF 刷新率',val(p.sf_refresh_hz,'refresh_hz'))+`<p>图层　${esc(p.sf_layer||'—')}</p>`;
 $('alerts').innerHTML=meta().ios_screen?'<p>此会话没有逐帧告警依据。</p>':points.filter(p=>p.alerts?.length).slice(-20).reverse().map(p=>`<div class="warn">${time(p.t)}　${esc(p.alerts.join(' / '))}</div>`).join('')||'<p>本会话暂无连续异常记录。</p>';
 $('cameraBtn').textContent=cam?'停止监视':'连接监视手机';
 ['target','camera','threshold'].forEach(k=>$(k).disabled=!!cam);
 $('cameraNote').textContent=cam?(cam.error||('相机 '+num(cam.camera_fps)+' FPS · 变化率 '+num(cam.optical_fps)+' 次/s'))+' · 关联采集 '+(state.sessions[cam.target]?.id||'尚未开始'):'两台手机需要分别连接 ADB。采集期间才会将核验数据写入会话。';
 $('noCamera').hidden=!!cam?.preview;$('cameraView').hidden=!cam?.preview;
 if(cam?.preview){
  const x=atob(cam.preview),c=$('cameraView').getContext('2d'),im=c.createImageData(64,36);
  for(let i=0;i<x.length;i++){im.data.fill(x.charCodeAt(i),i*4,i*4+3);im.data[i*4+3]=255}c.putImageData(im,0,0)
 }
}
function devices(){
 $('deviceList').innerHTML=state.devices.map(d=>`<div class="device row between"><div><h3>${esc(d.model)}　<span class="tag">${esc(d.state==='device'?d.link:d.state)}</span></h3><small>${esc(d.serial)}　${esc(d.error||(d.state==='unauthorized'?'请在手机上确认授权':d.paired?(d.monitor||'手机端已握手'):''))}</small></div><div class="actions">${d.state==='device'?`<button data-connect="${esc(d.serial)}">重新握手</button>${state.android_agent?'' :`<button data-install="${esc(d.serial)}">${d.paired?'更新':'安装'}手机端</button>`}`:''}</div></div>`).join('')||`<div class="empty">${icon('devices')}<br>未发现 Android 设备，请连接 USB 数据线并开启调试</div>`;
 const connected=state.devices.filter(d=>d.endpoints?.length>1);
 for(const d of connected){
  const node=document.createElement('div');node.className='row wrap';
  node.innerHTML='<small>'+esc(d.model)+' · ADB 通道</small>'+d.endpoints.map(s=>
    '<button data-switch="'+esc(d.serial)+'" data-endpoint="'+esc(s)+'" '+(d.serial===s?'disabled':'')+'>'+
    (d.serial===s?'当前 · ':'切换到 ')+esc(s)+'</button>').join('');
  $('deviceList').appendChild(node)
 }
 $('adb').textContent=(state.adb_error||'平台工具　'+state.adb)+(state.android_agent?'　自研 APP · '+state.android_agent+'　/　仅连接，不安装':state.apk?'':'　未找到配套 APK')
}
function render(){
 const r=meta(),p=last(),s=live(),inRun=s&&state.sessions[s];
 $('mode').innerHTML=page==='fidelity'||page==='compare'||page==='battery'||page==='display'||page==='devices'||page==='automation'?'':r.demo?'<span class="tag demo">演示数据</span>':s?'<span class="tag"><span class="led"></span>采集中</span>':'<span class="tag dim">'+(r.id?'已结束':'待连接')+'</span>';
 $('new').innerHTML=s?icon('stop')+(inRun.stopping?'正在停止':'停止测试'):icon('play')+'新建测试';
 $('new').className=s?'danger':'primary';$('new').disabled=!!inRun?.stopping;
 let warn=inRun?.error||p.error||(p.is_foreground===false?'目标应用未在前台或无法确认，当前样本不计入续航。':p.battery_simulated?'检测到模拟电池状态，已排除功耗。':p.charging?'外接供电中，净电流无法用于整机功耗与续航估算。':'');
 if(r.ios_screen||p.ios_sample||s==='ios-wifi')warn=['iOS 整屏 Core Animation 趋势 · 电池侧低频估算，无应用或逐帧归因',warn,s&&state.ios?.power_status].filter(Boolean).join('　');
 if(p.quality_error)warn='留图失败 · '+p.quality_error;
 if(p.sensor_stale)warn='手机端传感器快照已过期，本次只使用 ADB 读数。';
 if(r.has_simulated)warn=['含 '+r.simulated_samples+' 个模拟补点，统计包含模拟值。此会话不用于续航预测。',warn].filter(Boolean).join(' ');
 if(p.warnings?.length)warn=[warn,p.warnings.join(' · ')].filter(Boolean).join('　');
 $('status').hidden=!warn||!['monitor','frames','inspect'].includes(page);$('status').textContent=warn;
 $('qualityEntry').hidden=!['monitor','inspect','studio','frames'].includes(page)||!r.id;
 $('qualityEntry').textContent=r.open?'留存画面':'画质对比';
 const missing=!window.QualityDesk||!window.QualityEngine||!window.QualityReport;
 $('qualityEntry').disabled=missing||!!r.open&&(!s||!r.package);
 $('qualityEntry').title=missing?'画质模块未载入，可继续采集，请检查安装目录':r.open&&!r.package?'留图需要指定安卓应用':'';
 if(page==='fidelity'&&missing){$('qMessage').hidden=false;$('qMessage').textContent=$('qualityEntry').title;return}
 if(page==='fidelity')window.QualityDesk?.refresh();
 if(page==='inspect')inspection.update();
 if(window.Studio)window.Studio.refresh();
 if(page==='monitor')dashboard();
 if(page==='compare')compare().catch(e=>toast(e.message));
 if(page==='devices'){devices();window.IOSDesk?.update(state.ios)}
 if(page==='frames')frames();
 if(page==='battery')sceneList();
 if(page==='display')window.DisplayDesk?.update(state.screen);
 if(page==='automation')automation()
}

function resetForecast(){
 prediction=null;$('estimate').className='placeholder';$('estimate').textContent='添加场景后计算';$('batteryPng').disabled=$('saveBattery').disabled=true
}
function sceneList(){
 const choices=state.runs.filter(r=>!r.open&&!r.ios_screen).sort((a,b)=>Number(!!a.has_simulated)-Number(!!b.has_simulated));
 if(!scenes.length&&choices.length)scenes.push({id:choices[0].id,weight:1});
 $('scenes').innerHTML=scenes.map((x,i)=>`<div class="row"><select data-scene="${i}" aria-label="场景">${choices.map(r=>option(r.id,label(r)+' · '+num(r.power_w,2)+' W')).join('')}</select><input type="number" min="0.01" step="any" title="时间权重" aria-label="时间权重" data-weight="${i}" value="${x.weight}"><button class="square" data-remove="${i}" title="移除">${icon('x')}</button></div>`).join('')||'<p>暂无已完成会话。</p>';
 all('[data-scene]').forEach(s=>s.value=scenes[+s.dataset.scene].id);
 let cap=meta(scenes[0]?.id||0).capacity_mah;
 $('capacity').placeholder=cap?'自动 · '+num(cap,0):'需输入校准值'
}
async function calculate(){
 resetForecast();
 prediction=await api('forecast',{scenes,capacity:$('capacity').value?+$('capacity').value:null,voltage:+$('voltage').value,usable:+$('usable').value});
 let p=prediction;
 $('estimate').className='';
 $('estimate').innerHTML=`<strong>${num(p.hours,2)}</strong> 小时　${p.demo?'<span class="tag demo">演示预测</span>':''}<hr>`+
 kv('加权功耗',num(p.watts,2)+' W')+kv('可用能量',num(p.wh,2)+' Wh')+kv(p.source,num(p.capacity,0)+' mAh')+'<hr>'+p.scenes.map(s=>kv(s.name,num(s.percent,1)+' %')).join('');
 $('batteryPng').disabled=$('saveBattery').disabled=false
}
function batteryReport(){
 const p=prediction;
 if(!p)return;
 const canvas=document.createElement('canvas');
 canvas.width=1500;canvas.height=620+95*p.scenes.length;
 const c=canvas.getContext('2d');
 c.fillStyle='#10151c';c.fillRect(0,0,canvas.width,canvas.height);
 function line(text,x,y,size,fg='#d7e0eb',max=1340){
  c.fillStyle=fg;c.font=size+'px "Microsoft YaHei"';c.fillText(text,x,y,max)
 }
 line('PulseLab    /    续航预测'+(p.demo?'    ·    合成演示数据':''),70,85,36,colors[0]);
 line(meta(p.scenes[0].run).model+'     '+new Date().toLocaleString(),70,145,26);
 line(num(p.hours,2)+' 小时',70,263,78,colors[0]);
 line('加权功耗  '+num(p.watts,2)+' W       可用能量  '+num(p.wh,2)+' Wh',650,252,32);
 line(p.source+'  '+p.capacity+' mAh       标称电压  '+p.voltage+' V       可用比例  '+p.usable+'%',70,339,29);
 line('使用场景',70,428,27);line('时间权重',595,428,27);line('平均功耗',970,428,27);line('有效放电时长',1180,428,27);
 p.scenes.forEach((r,i)=>{
  const y=500+i*95;
  line('#'+r.run+'  '+r.name,70,y,30,'#f1f6fa',460);
  line(num(r.percent,1)+'%',595,y,28);
  c.fillStyle='#23313f';c.fillRect(595,y+16,295,9);c.fillStyle=colors[i%4];c.fillRect(595,y+16,295*r.percent/100,9);
  line(num(r.watts,2)+' W',970,y,28);line(time(r.seconds),1180,y,28)
 });
 line('按同机前台放电估计。温度、网络、亮度和电池老化会影响实际续航。',70,canvas.height-60,24,'#a1afc2');
 canvas.toBlob(blob=>download('续航预测-'+Date.now()+'.png',blob))
}
const examples={tap:{type:'tap',x:.5,y:.5},wait:{type:'wait',ms:1500},swipe:{type:'swipe',x:.5,y:.8,x2:.5,y2:.3,ms:450}};
const actions=()=>JSON.parse($('actions').value);
function writeActions(rows){$('actions').value='[\n'+rows.map(a=>'  '+JSON.stringify(a)).join(',\n')+'\n]'}
function automation(){
 $('record').textContent=state.recording?'结束录制':'开始录制';
 $('record').className=state.recording?'danger':'';
 $('autoStatus').textContent=state.recording?'录制中 · '+state.recording:state.playing?'回放中 · '+state.playing:state.notice;
 $('play').disabled=!!(state.playing||state.recording);$('halt').disabled=!state.playing
}
async function loadScripts(){
 scripts=await api('scripts');
 choice($('scripts'),option('','载入已保存脚本')+Object.keys(scripts).map(n=>option(n,n)).join(''),'')
}
async function packages(id){
 let items=await api('packages',{serial:$(id).value});
 $('pkgList').innerHTML=items.map(p=>option(p,p)).join('');toast('已读取 '+items.length+' 个应用，输入包名可筛选')
}
let lastState='';
async function refresh(force=false){
 if(busy)return;
 busy=true;
 try{
  const incoming=await api('state');
  if(incoming.ios?.id){
   const current=incoming.runs.find(r=>r.id===incoming.ios.id);if(current)current.ios_screen=true;
   incoming.sessions['ios-wifi']={id:incoming.ios.id,error:incoming.ios.error,stopping:incoming.ios.stopping};
  }
  const oldRuns=new Map(state.runs.map(r=>[r.id,r.revision]));
  // Keep the last usable view until the replacement revision has loaded in full.
  const id=rid;
  const replacement=incoming.runs.find(r=>r.id===id&&oldRuns.has(id)&&r.revision!==oldRuns.get(id));
  const nextPoints=replacement?await api('points',{id,after:-1}):null;
  for(const r of incoming.runs)if(oldRuns.has(r.id)&&r.revision!==oldRuns.get(r.id)){
   if(r.id===rid&&id===rid&&nextPoints){points=nextPoints;inspection.invalidate()}
   delete compareCache[r.id];if(scenes.some(x=>x.id===r.id))resetForecast();
  }
  if(incoming.runs.some(r=>!r.open&&state.runs.some(old=>old.id===r.id&&old.open)))window.QualityDesk?.update();
  state=incoming;
  let online=state.devices.filter(d=>d.state==='device');
  $('deviceCount').innerHTML=`<span class="led ${online.length?'':'off'}"></span>${online.length?online.length+' 台设备在线':'未连接设备'}`;
  const opts=online.map(d=>option(d.serial,d.model+' · '+d.serial)).join('')||option('','暂无可用设备');
  all('select.devices').forEach(el=>choice(el,opts,el.value||online[el.id==='camera'?1:0]?.serial));
  if(!meta().id){rid=state.runs[0]?.id||0;points=[]}
  if(first){selected=state.runs.slice(0,2).map(r=>r.id);first=false}
  choice($('history'),state.runs.map(r=>option(r.id,label(r)+(r.open?' · 采集中':''))).join('')||option('','暂无会话'),rid);
  let signature=JSON.stringify([rid,state.runs.map(r=>[r.id,r.open,r.revision]),state.devices,state.sessions,state.ios,state.screen,state.adb_error]);
  let changed=signature!==lastState;lastState=signature;
  if(rid&&(!nextPoints||rid!==id)&&(changed||live()||force||!points.length)){
    let id=rid,extra=await api('points',{id,after:last().seq??-1});
    if(id===rid)points=points.concat(extra);
  }
  if(state.notice&&state.notice!==lastNotice)toast(state.notice);lastNotice=state.notice;
  if(changed||force||live()||page==='frames'||page==='automation'||(page==='compare'&&Object.keys(state.sessions).length)){
   if(page==='battery'&&!changed&&!force)return;
   if(page==='devices'&&!changed&&!force)return;
   render()
  }
 }finally{busy=false}
}
async function sync(){
 while(busy)await new Promise(resolve=>setTimeout(resolve,40));await refresh(true)
}
async function openRun(id,go=false){rid=+id;points=[];if(go)nav('monitor');await sync()}
function setup(){
 if(!state.devices.some(d=>d.state==='device')){nav('devices');toast('请先连接 Android 手机并授权 USB 调试');return}
 const free=state.devices.find(d=>d.state==='device'&&!state.sessions[d.serial]&&d.serial!==state.camera?.camera);
 if(free)$('serial').value=free.serial;
 $('setup').showModal()
}
async function wifi(pair){
 const code=pair?$('pairCode').value.trim():'';
 if(pair&&!code)throw Error('请输入配对码');
 const address=$(pair?'pairAddr':'wifiAddr').value.trim();
 $('pairCode').value='';
 $('wifiResult').textContent=await api('wireless',{address,code});toast('请求成功，设备列表会自动刷新')
}
function events(){
 on('new',async()=>{const serial=live();if(serial){await api(serial==='ios-wifi'?'ios-stop':'stop',{serial,id:rid});await sync()}else setup()});
 on('new2',setup);
 on('startForm',async e=>{
  e.preventDefault();
  const serial=$('serial').value,pkg=$('pkg').value.trim();
  const profile=inspection.settings();
  const id=await api('start',{serial,package:pkg,interval:+$('interval').value,name:$('name').value,profile,quality_auto:$('qualityAuto').checked});
  $('qualityAuto').checked=false;
  $('autoPkg').value=pkg;$('autoDevice').value=serial;$('target').value=serial;
  $('setup').close();await openRun(id,true)
 },'submit');
 on('history',async()=>{
  const next=$('history').value;
  try{await window.Studio?.flush();await openRun(next)}catch(e){$('history').value=rid;throw e}
 },'change');
 on('packages',()=>packages('serial'));on('autoPackages',()=>packages('autoDevice'));
 on('connect',()=>nav('devices'));on('deviceCount',()=>nav('devices'));
 on('guide',()=>$('help').showModal());on('toDevices',()=>{$('help').close();nav('devices')});
 all('button.close').forEach(b=>b.onclick=()=>b.closest('dialog').close());
 on('quit',async()=>{if(confirm('退出 PulseLab 并结束所有采集、相机及回放任务？')){
   await window.Studio?.flush();clearInterval(timer);await api('exit');document.body.innerHTML='<div class="empty">PulseLab 已退出，可以关闭此窗口。</div>';window.close()
 }});
 on('category',e=>{let n=e.target.closest('button')?.dataset.cat;if(n){cat=n;dashboard()}});
 on('span',e=>{let b=e.target.closest('button');if(!b)return;span=+b.dataset.s;all('[data-s]').forEach(el=>el.classList.toggle('sel',el===b));dashboard()});
 on('cards',e=>{let k=e.target.closest('button')?.dataset.k;if(k){if(k===$('m2').value)$('m2').value=$('m1').value;$('m1').value=k;dashboard()}});
 for(let id of ['m1','m2'])on(id,dashboard,'change');
 on('savePlot',()=>exportChart('mainPlot'));on('csv',()=>csv());
 on('runs',e=>{
  const el=e.target,id=+el.dataset.run;
  if(el.checked){if(selected.length>=4){el.checked=false;throw Error('最多同时对比 4 个会话')}selected.push(id)}
  else selected=selected.filter(i=>i!==id);
  return compare()
 },'change');
 on('table',async e=>{
  let b=e.target.closest('button');if(!b)return;
  if(b.dataset.open)return openRun(b.dataset.open,true);
  const id=+b.dataset.delete;
  if(id&&confirm('永久删除 '+label(meta(id))+' 的样本与关联画面？')){
    await api('delete',{id});window.QualityDesk?.update();selected=selected.filter(i=>i!==id);scenes=scenes.filter(s=>s.id!==id);
    delete compareCache[id];resetForecast();await sync()
  }
 });
 on('cmpMetric',compare,'change');on('exportCompare',()=>exportChart('cmpPlot'));
 on('frameExport',()=>exportChart('framePlot'));
 on('cameraBtn',async()=>{
  if(state.camera)await api('camera-stop');
  else await api('camera',{serial:$('camera').value,target:$('target').value,threshold:+$('threshold').value});
  await sync()
 });
 on('addScene',()=>{
  const r=state.runs.find(r=>!r.open&&(!scenes.length||meta(scenes[0].id).unit===r.unit)&&!scenes.some(s=>s.id===r.id))||state.runs.find(r=>!r.open);
  if(r)scenes.push({id:r.id,weight:1});resetForecast();sceneList()
 });
 on('scenes',e=>{const el=e.target,b=el.dataset;
  if(b.scene!=null){scenes[+b.scene].id=+el.value;sceneList()}
  if(b.weight!=null)scenes[+b.weight].weight=+el.value;
  resetForecast()
 },'input');
 on('scenes',e=>{let v=e.target.closest('button')?.dataset.remove;if(v!=null){scenes.splice(+v,1);resetForecast();sceneList()}});
 ['capacity','voltage','usable'].forEach(id=>on(id,resetForecast,'input'));
 on('calc',calculate);on('saveBattery',()=>saveJson('续航预测',prediction));on('batteryPng',batteryReport);
 on('quick',e=>{let q=e.target.dataset.q;if(q)writeActions([...actions(),examples[q]])});
 on('clear',()=>writeActions([]));
 on('scripts',()=>{const n=$('scripts').value;if(n){writeActions(scripts[n]);$('scriptName').value=n}},'change');
 on('saveScript',async()=>{const name=$('scriptName').value.trim();
  if(Object.hasOwn(scripts,name)&&!confirm('覆盖已有脚本？'))return;
  await api('save',{name,actions:actions()});await loadScripts();toast('脚本已保存在本机')
 });
 on('downloadScript',()=>saveJson('手势脚本',actions()));
 on('record',async()=>{
  if(state.recording)writeActions(await api('record-stop'));
  else if(confirm('将读取全屏触摸位置与时序，并在结束时替换编辑区内容。请勿输入密码。'))await api('record',{serial:$('autoDevice').value});
  await sync()
 });
 on('play',async()=>{
  if(!confirm('确认在所选设备的目标应用上执行当前脚本？'))return;
  await api('play',{serial:$('autoDevice').value,package:$('autoPkg').value.trim(),count:+$('count').value,actions:actions()});
  await sync()
 });
 on('halt',async()=>{await api('halt');await sync()});
 on('deviceList',async e=>{
  const b=e.target.closest('button');if(!b)return;
  if(b.dataset.switch){
   await api('transport',{serial:b.dataset.switch,endpoint:b.dataset.endpoint});toast('正在切换 ADB 通道，确认设备上线后再拔线');return
  }
  const serial=b.dataset.install||b.dataset.connect;
  if(b.dataset.install&&!confirm('在 '+serial+' 上安装或更新 PulseLab 手机端？请在手机上确认安装。'))return;
  b.disabled=true;
  try{let link=await api(b.dataset.install?'install':'pair',{serial});toast('握手成功 · '+link);await sync()}finally{b.disabled=false}
 });
 on('wifiPair',()=>wifi(true));on('wifiConnect',()=>wifi(false));
 let resize;window.addEventListener('resize',()=>{clearTimeout(resize);resize=setTimeout(()=>{if(['monitor','frames','compare','inspect'].includes(page))render()},130)});
}
settings();events();writeActions([examples.swipe,examples.wait]);nav('monitor');
protect(()=>sync())();timer=setInterval(()=>refresh().catch(err=>toast('本地服务不可用 · '+err.message)),1000);
