"use strict";
// Battery forecasts only use completed runs in the active workspace.
function resetForecast(){
 prediction=null;$('estimate').className='placeholder';$('estimate').textContent='添加场景后计算';$('batteryPng').disabled=$('saveBattery').disabled=true
}
function forecastRuns(){
 return workspaceRuns().filter(r=>!r.open&&!r.ios_screen&&!r.has_simulated)
}
function sceneList(){
 const choices=forecastRuns();
 if(!scenes.length&&choices.length)scenes.push({id:choices[0].id,weight:1});
 $('calc').disabled=!scenes.length;
 $('addScene').disabled=!choices.length;
 $('scenes').innerHTML=scenes.map((x,i)=>`<div class="row"><select data-scene="${i}" aria-label="场景">${choices.map(r=>option(r.id,label(r)+' · '+num(r.power_w,2)+' W')).join('')}</select><input type="number" min="0.01" step="any" title="时间权重" aria-label="时间权重" data-weight="${i}" value="${x.weight}"><button class="square" data-remove="${i}" title="移除">${icon('x')}</button></div>`).join('')||'<p>请先完成一轮 Android 实测，可选择未使用模拟补点的记录。</p>';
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
