"use strict";
// Show even metrics that do not advertise a chart definition. All values are text.
(()=>{
 async function show(){
  const id=rid,run=meta(),items=points.slice();
  if(!id)throw Error('请先选择会话');
  const ctx=await api('context',{id});if(id!==rid)return;
  const dialog=document.createElement('dialog');dialog.id='dataDialog';
  dialog.innerHTML='<div class="row between"><h2>数据明细</h2><button data-dismiss>关闭</button></div><p></p><div class="row wrap"><select aria-label="内容"><option value="samples">样本字段</option><option value="hardware">设备与应用</option><option value="profile">采集配置</option><option value="marks">场景标记</option><option value="exclusions">旧版剔除区间</option><option value="edits">时间轴编辑</option></select><input type="search" placeholder="搜索指标 / 字段名" aria-label="搜索字段"></div><div class="row stepper"><button data-step="-1">上一点</button><input type="range" min="0" step="1" aria-label="选择采样点"><button data-step="1">下一点</button><small></small></div><div class="dataRows"></div>';
  const el=s=>dialog.querySelector(s),filter=el('input[type=search]'),list=el('.dataRows'),bar=el('input[type=range]'),mode=el('select');
  el('p').textContent=label(run)+'　·　取打开时快照，已剔除样本可在时间轴恢复后查看。';
  bar.max=Math.max(0,items.length-1);
  bar.value=page==='inspect'?Math.max(0,items.indexOf(closest(items,inspection.cursorTime()))):bar.max;
  function renderRows(){
   const row=items[+bar.value],single=mode.value==='samples';
   el('.stepper').hidden=!single||!items.length;
   el('small').textContent=row?'#'+row.seq+'  /  '+row.t+' s'+(row.simulated?' · 模拟补点':row.splice_before?' · 拼接处':''):'';
   const data=single?row:mode.value==='edits'?{当前时长:run.display_end,拼接次数:run.splice_count,模拟补点次数:run.simulate_count,模拟样本数:run.simulated_samples}:ctx[mode.value];
   const html=[];
   for(const [k,v] of Object.entries(data||{})){
    const spec=Object.hasOwn(metrics,k)?metrics[k]:null,name=spec?spec[0]+'  ('+spec[1]+')':'';
    if(!(k+name).toLowerCase().includes(filter.value.trim().toLowerCase()))continue;
    const entry=document.createElement('div'),key=document.createElement('b'),value=document.createElement('code');
    key.textContent=(name?name+'  ·  ':'')+k;
    value.textContent=v==null?'缺测':typeof v==='object'?JSON.stringify(v):String(v);
    entry.append(key,value);html.push(entry)
   }
   list.replaceChildren(...html);if(!html.length)list.textContent='没有匹配的记录。'
  }
  for(const btn of dialog.querySelectorAll('[data-step]'))btn.onclick=()=>{bar.value=+bar.value+Number(btn.dataset.step);renderRows()};
  bar.oninput=filter.oninput=renderRows;mode.onchange=()=>{filter.value='';renderRows()};
  el('[data-dismiss]').onclick=()=>dialog.close();
  dialog.onclose=()=>dialog.remove();document.body.append(dialog);renderRows();dialog.showModal()
 }
 on('sourceView',show);on('viewSample',show)
})();
