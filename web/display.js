"use strict";
window.DisplayDesk=(()=>{
 let history=null,current=null;
 const fmtW=v=>Number.isFinite(v)?v.toFixed(3):'—',fileEnd=()=>Math.floor(current.started||Date.now()/1000);
 const fields=['dsPhone','dsN','dsWarm','dsLevels','dsOpen'];
 function plot(s){
  const c=$('dsPlot').getContext('2d'),green='#4fe3c0',blue='#87b8ff',gray='#91a6bd';
  c.fillStyle='#0a101a';c.fillRect(0,0,1600,820);
  const text=(v,x,y,n,color,heavy=false,align='left',width=1500)=>{
   c.fillStyle=color;c.font=(heavy?'bold ':'')+n+'px "Segoe UI","Microsoft YaHei"';c.textAlign=align;c.fillText(v,x,y,width)
  };
  const a=s.stages,accepted=a.filter(t=>Number.isFinite(t.value)),rejected=a.length-accepted.length;
  text('PULSELAB    /    DISPLAY POWER',68,62,22,green,true);
  text('全白亮度与整机放电功耗',65,122,42,'#f1f6ff',true);
  text((s.model||'等待设备')+'    /    '+(s.started?new Date(s.started*1000).toLocaleString():'无线 ADB')+(history?'    /    导入记录':''),68,167,24,gray,false,'left',930);
  text(accepted.length+' 档有效   ·   '+rejected+' 档未通过',1525,75,28,'#cedbeb',true,'right');
  text('●  整机均值 W',1070,155,24,green,true);text('●  较首档 ΔW',1320,155,24,blue,true);
  const vals=accepted.flatMap(t=>[t.value,t.delta]).filter(Number.isFinite);
  const ceil=Math.ceil(Math.max(.6,...vals)*1.22*2)/2,floor=Math.floor(Math.min(0,...vals)*2)/2;
  const x=l=>121+13.56*l,y=v=>645-398*(v-floor)/(ceil-floor);
  for(let i=0;i<=5;i++){
   const v=floor+(ceil-floor)*i/5,b=y(v);c.fillStyle='#1c2b3e';c.fillRect(121,b,1356,2);
   text(v.toFixed(2),102,b+7,21,gray,false,'right')
  }
  text('W',93,218,22,gray,false,'right');
  const ticks=s.levels||[0,20,40,60,80,100];
  for(let i=0;i<ticks.length;i++){
   const l=ticks[i],px=x(l);
   c.fillStyle='#19283a';c.fillRect(px,233,1,413);
   if(i&&l-ticks[i-1]<5&&i!==ticks.length-1)continue;
   if(ticks[i+1]!=null&&ticks[i+1]-l<5)continue;
   text(l+'%',px,692,23,gray,true,'center')
  }
  for(const [k,color] of [['delta',blue],['value',green]]){
   let prev;
   for(const t of a){
    const px=x(t.level);
    if(!Number.isFinite(t[k])){
     prev=null;
     if(k==='value')text('×',px,225,32,'#ffbc78',true,'center');continue
    }
    const py=y(t[k]);
    if(prev){
     c.strokeStyle=color;c.lineWidth=5;c.beginPath();c.moveTo(...prev);c.lineTo(px,py);c.stroke()
    }
    c.beginPath();c.fillStyle=color;c.arc(px,py,9,0,Math.PI*2);c.fill();
    if(k==='value'&&!a.some(other=>other!==t&&Math.abs(other.level-t.level)<7))text(fmtW(t[k]),px,py-22,23,color,true,'center');
    prev=[px,py]
   }
  }
  if(!a.length)text(s.active?'正在获取第一档样本':'开始测试或载入分档数据',800,445,28,gray,false,'center');
  text('窗口请求亮度 %   /   100% APL　·　非尼特标定　·　首档增量包含整机负载变化',68,756,23,'#bbcad9');
  text('预热 '+(s.warm??'—')+' s   /   每档 '+(s.count??'—')+' 点   /   MAD 稳健筛选　·　× 为拒绝档，缺失处不插值',68,792,21,gray)
 }
 function update(data){
  if(!data)return;if(data.active)history=null;
  const white=document.querySelector('.dsChart');
  const ap=window.PanelDesk;
  if(ap&&ap.update(data)){white.hidden=true;return}
  white.hidden=false;
  const s=current=history||(data.schema==='pulselab.apl/1'?{stages:[],phase:'等待测试'}:data);
  fields.forEach(k=>$(k).disabled=!!data.active);
  $('dsGo').textContent=data.active?'停止并退出白屏':'启动白屏测试';
  $('dsGo').className=data.active?'danger':'primary';
  const pending=!!data.active||!s.started;
  for(const id of ['dsCsv','dsData','dsSave'])$(id).disabled=pending;
  $('dsPhase').textContent=(history?'历史记录 · ':'')+s.phase+(s.active&&s.level?'　'+s.level+'%　 /　'+s.index+' / '+s.count+(Number.isFinite(s.watts)?'　'+fmtW(s.watts)+' W':''):'');
  $('dsNote').textContent=[s.error,s.recovery,s.archive_error,!history&&s.archive?'自动保存于 '+s.archive:'',s.stages[0]?.value===null?'首档未通过，不能计算增量，请重测。':''].filter(Boolean).join('　');
  $('dsTable').innerHTML=s.stages.map(t=>'<tr>'+[t.level+'%',fmtW(t.value),fmtW(t.delta),fmtW(t.median),fmtW(t.mad),t.kept+' / '+t.total,t.reason].map(v=>'<td>'+esc(v)+'</td>').join('')+'</tr>').join('');
  plot(s)
 }
 on('dsGo',async()=>{
  if(state.screen?.active){await api('display-stop');await sync();return}
  const serial=$('dsPhone').value;if(!serial)throw Error('请先连接测试设备');
  const levels=$('dsLevels').value.trim().split(/[,，、\s]+/).map(Number);
  const count=$('dsN').valueAsNumber,warm=$('dsWarm').valueAsNumber;
  if($('apMode').value==='apl'&&(!window.PanelDesk||!window.PanelPlot))throw Error('多 APL 模块未载入，已取消启动，请检查安装目录');
  const extra=window.PanelDesk?.options()||{};
  if(!confirm('即将切换黑白测试图案，请勿直视。请确认已拔线并解锁，测试时点按屏幕可中止。'))return;
  await api('display-start',{serial,levels,count,warm,...extra});history=null;await sync()
 });
 on('dsOpen',()=>$('dsFile').click());
 on('dsFile',async e=>{
  const file=e.target.files[0];e.target.value='';if(!file)return;
  if(file.size>2*1024**2)throw Error('归档过大');
  const s=await api('display-review',JSON.parse(await file.text()));
  if(!state.screen?.active){
   if(s.schema==='pulselab.apl/1'){window.PanelDesk?.accept(s);return}
   if($('apMode'))$('apMode').value="white";
   history=s;update(state.screen)
  }
 },'change');
 async function full(){
  const s=history||await api('display-data');
  if(!s||s.active||s.started!==current.started)throw Error('测试状态已变化，请刷新');
  const data={...s};delete data.archive;return data
 }
 on('dsData',async()=>download('全白-'+fileEnd()+'.json',new Blob([JSON.stringify(await full(),null,2)],{type:'application/json'})));
 on('dsCsv',async()=>{
  const s=await full(),counts={};
  const rows=s.samples.map(p=>{
   const index=counts[p.level]||0;counts[p.level]=index+1;
   const t=s.stages.find(a=>a.level===p.level),use=t?.value!=null&&!t.discarded.includes(index);
   return [p.level,p.t,p.current_raw_ma,p.voltage_mv,p.power_w,p.battery_pct,p.battery_c,use?1:0,t?.value,t?.delta].join(',')
  });
  rows.unshift('level_pct,t_s,raw_mA,mV,system_W,battery_pct,battery_C,kept,mean_W,delta_W');
  download('分档样本-'+fileEnd()+'.csv',new Blob(['\ufeff'+rows.join('\r\n')],{type:'text/csv;charset=utf-8'}))
 });
 on('dsSave',()=>$('dsPlot').toBlob(b=>download('全白功耗-'+fileEnd()+'.png',b)));
 return Object.freeze({update,legacy:s=>{history=s;update(state.screen)}})
})();
