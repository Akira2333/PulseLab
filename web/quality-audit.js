"use strict";
// Only the local decoder sees the camera footage. Each run uses a single continuous file.
(()=>{
 const host=$('qAuditHost'), E=window.QualityEngine;
 if(!host||!E||!window.QualityVerdict)return;
 host.innerHTML=`<article class="qaudit">
  <div class="row between wrap"><h2>外摄复核　<span class="qkicker">CAPTURE CHECK</span></h2><button id="qaFile">载入固定机位视频</button>
  <input id="qaPick" type="file" accept="video/mp4,video/webm" hidden></div>
  <p>检查截图时细节是否短暂增强。锁定外部相机、焦距和曝光，固定画面，交错记录截图和无操作时点。每个时点比较前后各 0.8 秒与中帧，并核对跨时段基线。视频仅在本机读取。</p>
  <div class="qsplit" id="qaBody" hidden>
   <div><video muted playsinline controls id="qaVideo"></video><small id="qaInfo"></small></div>
   <div><label>截图时点 · 视频秒数<input id="qaTimes" placeholder="2, 8, 14" maxlength="320"></label>
    <div class="row wrap"><button id="qaMark">标记当前帧</button><button id="qaImport">读取关联留图时点</button>
    <input type="number" step=".01" id="qaOffset" placeholder="偏移秒" title="视频时间减采集原始时间（秒）"></div>
    <small id="qaTiming"></small>
    <label>静默对照 · 同一视频中没有截图的时点<input id="qaControls" placeholder="5, 11, 17" maxlength="320"></label>
    <button id="qaSham">标记当前帧为对照</button>
    <p>每组至少 3 个，任意两点建议相隔 2 秒以上。留图时间为请求中点估计，导入时需填视频相对原始采集时钟的偏移，随后逐帧校准。</p>
    <label class="qcheck"><input type="checkbox" id="qaConfirm">已核对时间，同一固定机位连续外摄，未使用系统录屏</label>
    <div class="row wrap"><button id="qaRun" class="primary">开始复核</button><button id="qaSave" disabled>导出证据 JSON</button><button id="qaClear">清除视频</button></div>
   </div>
  </div><p id="qaStatus" role="status"></p><div id="qaRows"></div></article>`;
 const video=$('qaVideo'),status=$('qaStatus'),list=$('qaRows');
 let url,record,controller,file,imported;
 const reset=()=>{record=null;$('qaSave').disabled=true;list.replaceChildren();status.textContent=''};
 function clear(){
  reset();imported=null;$('qaTiming').textContent='';if(url)URL.revokeObjectURL(url);url=null;video.removeAttribute('src');video.load();
  $('qaBody').hidden=true;$('qaTimes').value=$('qaControls').value=$('qaOffset').value='';$('qaConfirm').checked=false
 }
 on('qaClear',clear);on('qaFile',()=>$('qaPick').click());
 on('qaPick',e=>{
  const next=e.target.files[0];e.target.value='';if(!next)return;
  clear();file=next;url=URL.createObjectURL(file);video.src=url;$('qaBody').hidden=false;
  $('qaInfo').textContent=file.name;video.load()
 },'change');
 video.onerror=()=>{if(url)status.textContent='浏览器无法解码此文件，请使用可定位的 MP4 或 WebM'};
 function mark(id){
  reset();$('qaConfirm').checked=false;video.pause();const field=$(id);
  field.value=[field.value,video.currentTime.toFixed(3)].filter(Boolean).join(', ')
 }
 on('qaMark',()=>mark('qaTimes'));on('qaSham',()=>mark('qaControls'));
 for(const key of ['qaTimes','qaControls','qaOffset','qaConfirm'])on(key,()=>{
  reset();if(key!=='qaConfirm')$('qaConfirm').checked=false;
  if(key==='qaOffset'&&imported){$('qaTiming').textContent='';$('qaTimes').value='';imported=null;status.textContent='时间偏移已变更，请重新读取关联时点'}
 },'input');
 on('qaImport',async()=>{
  const run=window.QualityDesk?.getRun(),offset=$('qaOffset').valueAsNumber;
  if(!run||!Number.isFinite(offset))throw Error('先在画面库选择测试并填写时间偏移，允许填 0');
  const old=url;
  const captures=(await api('quality-list')).filter(x=>x.run===run&&Number.isFinite(x.stamp)&&['android','probe'].includes(x.source)).reverse();
  const times=captures.map(x=>(x.stamp+offset).toFixed(3));
  if(!times.length)throw Error('所选测试没有带时间的安卓留图');
  if(old!==url||controller||run!==window.QualityDesk?.getRun()||offset!==$('qaOffset').valueAsNumber)return;
  reset();
  imported={run,offset,original:captures.map(x=>x.stamp),uncertainty_s:captures.map(x=>x.uncertainty_s??null)};
  $('qaTimes').value=times.join(', ');$('qaConfirm').checked=false;
  $('qaTiming').textContent='原始时点加偏移及请求误差（秒）　'+times.map((t,i)=>{
   const error=imported.uncertainty_s[i];
   return t+(Number.isFinite(error)?' ± '+num(error,3):'（误差未知）')
  }).join('，');
  status.textContent='已载入测试 #'+run+' 的原始采集时间。请核准偏移，并排除对照时段内的其他操作。'
 });
 function schedule(){
  if(!$('qaConfirm').checked)throw Error('请先核对外摄来源和时间');
  if(!Number.isFinite(video.duration)||!video.videoWidth)throw Error('需有明确时长、可定位的视频');
  const rows=[];
  for(const [kind,key] of [['event','qaTimes'],['control','qaControls']]){
   const parts=$(key).value.trim().split(/[,，、\s]+/);
   if(parts.length<3||parts.length>12)throw Error('每组请标记 3 至 12 个时点');
   for(const text of parts){
    const time=Number(text);
    if(!/^\d+(\.\d+)?$/.test(text)||time<.8||time+.8>=video.duration)throw Error('时点格式错误或前后没有完整的 0.8 秒');
    rows.push({kind,time})
   }
  }
  rows.sort((a,b)=>a.time-b.time);
  if(rows.some((r,i)=>i>0&&r.time-rows[i-1].time<=1.6000001))throw Error('采样窗口重叠，请将任意两时点隔开至少 2 秒');
  return rows
 }
 async function seek(time,signal){
  await new Promise((resolve,reject)=>{
   const end=err=>{clearTimeout(timer);video.removeEventListener('seeked',ok);signal.removeEventListener('abort',cancel);err?reject(Error(err)):resolve()};
   const ok=()=>end(Math.abs(video.currentTime-time)>.06||video.readyState<2?'视频定位精度不足':null);
   const cancel=()=>end('已取消复核');
   const timer=setTimeout(()=>end('视频定位超时'),7000);
   if(signal.aborted)return cancel();
   signal.addEventListener('abort',cancel);video.addEventListener('seeked',ok);video.currentTime=time
  });
  const k=Math.min(1,960/Math.max(video.videoWidth,video.videoHeight));
  const frame=E.canvas(Math.round(video.videoWidth*k),Math.round(video.videoHeight*k));
  frame.getContext('2d').drawImage(video,0,0,frame.width,frame.height);return frame
 }
 function preview(row,frames){
  const wrap=document.createElement('div'),line=document.createElement('p');
  wrap.appendChild(line);list.appendChild(wrap);
  for(const frame of frames){
   const c=E.canvas(320,174);E.fit(c.getContext('2d'),frame,0,0,320,174);wrap.appendChild(c)
  }
  line.textContent=(row.kind==='event'?'截图':'对照')+'　'+row.time+' s　 /　前 · 中 · 后';return line
 }
 function lock(flag){
  for(const id of ['qaFile','qaClear','qaMark','qaSham','qaImport','qaConfirm','qaOffset','qaTimes','qaControls'])$(id).disabled=flag;
  video.controls=!flag;$('qaRun').textContent=flag?'停止复核':'开始复核'
 }
 on('qaRun',async()=>{
  if(controller){controller.abort();return}
  reset();
  try{
   const rows=schedule(),lines=[];
   video.pause();lock(true);controller=new AbortController();const {signal}=controller;
   const compare=(a,b)=>E.compare(E.prepare(a,b),signal);
   let first;
   for(const row of rows){
    status.textContent='对照分析　'+(lines.length+1)+' / '+rows.length;
    const a=await seek(row.time-.8,signal),b=await seek(row.time,signal),c=await seek(row.time+.8,signal);
    first=first||a;
    if([a,b,c].some(f=>f.width!==first.width||f.height!==first.height))throw Error('视频尺寸发生变化，无法比较');
    row.anchor=await compare(first,a);row.before=await compare(b,a);
    row.after=await compare(b,c);row.baseline=await compare(a,c);
    lines.push(preview(row,[a,b,c]))
   }
   const verdict=window.QualityVerdict.judge(rows);
   status.textContent=verdict.message;
   verdict.details.forEach((d,i)=>{lines[i].textContent+='　 /　'+d.message});
   record={schema:'pulselab.camera/1',file:file.name,bytes:file.size,imported,width:video.videoWidth,height:video.videoHeight,duration:video.duration,halfWindow:.8,
    source:'用户确认的外摄录像，时点为请求定位时间，未进行硬件同步',rows,verdict};
   $('qaSave').disabled=false
  }catch(err){reset();status.textContent=err.message}finally{controller=null;lock(false)}
 });
 on('qaSave',()=>{if(record)download('外摄复核.json',new Blob([JSON.stringify(record,null,2)],{type:'application/json'}))})
})();
