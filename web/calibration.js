"use strict";
// Bind each reference measurement to the exact finished session being reviewed.
window.PowerCalibration=(()=>{
 const dialog=$('calibration');
 const form=$('calForm');
 let run,report,generation=0;

 function available(){
  const r=meta();
  return !window.Studio?.current()?.exclusions?.length&&r.id&&!r.open&&!r.demo&&!r.ios_screen&&!r.has_simulated&&!r.splice_count&&r.samples>=4
    &&!points.some(p=>p.break_before||p.splice_before||p.simulated||p.ios_sample)
 }
 function current(){
  return run&&run.id===rid&&run.revision===meta().revision&&available()
 }
 function clear(){
  generation++;
  report=null;
  $('calStatus').textContent='';
  $('calResults').hidden=true;
  $('calSave').disabled=true;
  $('calStart').disabled=false
 }
 function update(){
  $('calOpen').hidden=!available();
  if(dialog.open&&!current()){
   clear();
   $('calStart').disabled=true;
   $('calStatus').textContent='这条记录已变更，请重新打开校准窗口。'
  }
 }
 function show(result){
  const watts=n=>num(n,3)+' W';
  const signed=(v,places)=>(v>0?'+':'')+num(v,places);
  const means=[['手机均值',watts(result.device_mean_w)],['仪表均值',watts(result.meter_mean_w)],
    ['手机相对偏差',signed(result.bias_pct,2)+'%']];
  $('calMeans').innerHTML=means.map(([name,value])=>'<div>'+esc(name)+'<b>'+esc(value)+'</b></div>').join('');
  const measurements=[
   ['有效 / 排除区间',result.matched_intervals+' / '+result.rejected_intervals],
   ['有效时长',num(result.duration_s,2)+' s'],
   ['时间覆盖率',num(result.time_coverage_pct,2)+'%'],
   ['手机 − 仪表',signed(result.bias_w,3)+' W'],
   ['平均绝对误差',watts(result.mae_w)],
   ['均方根误差',watts(result.rmse_w)]
  ];
  $('calStats').innerHTML=measurements.map(pair=>kv(...pair)).join('');
  const fit=result.fit;
  $('calFit').textContent=fit?'拟合范围 '+fit.range_w.map(watts).join(' 至 ')+'　R² '+num(fit.r2,4):'';
  $('calAdvice').textContent=result.recommendation;
  $('calResults').hidden=false;
  $('calSave').disabled=false
 }
 on('calOpen',()=>{
  if(!available())throw Error('请选择至少 4 个采样点的完整 Android 实测记录');
  run=meta();
  clear();form.reset();
  $('calRun').textContent=label(run)+'。以整场原始记录和功率计对齐，仅计算偏差。';
  dialog.showModal()
 });
 on('calFile',clear,'change');
 on('calOffset',clear,'input');
 on('calibration',clear,'close');
 on('calForm',async event=>{
  event.preventDefault();
  clear();
  const seq=generation;
  const file=$('calFile').files[0],offset=$('calOffset').valueAsNumber;
  try{
   if(!current())throw Error('请重新打开校准窗口');
   if(!file||file.size>8*1024*1024)throw Error('请选择最大 8 MiB 的功率计 CSV');
   $('calStart').disabled=true;
   $('calStatus').textContent='正在对齐测点…';
   const text=await file.text();
   if(seq!==generation||!current())return;
   const result=await api('calibrate',{id:run.id,text,offset});
   if(seq!==generation||!current())return;
   if(result.id!==run.id||result.revision!==run.revision)throw Error('记录已变更，请重新打开校准窗口');
   report=result;
   $('calStatus').textContent='';
   show(result)
  }catch(error){
   if(seq===generation)$('calStatus').textContent=error.message
  }finally{
   if(seq===generation)$('calStart').disabled=!current()
  }
 },'submit');
 on('calSave',()=>{
  if(!report||!current())throw Error('校准已过期，请重新计算');
  saveJson('功率计校准-'+run.id,report)
 });
 return Object.freeze({update})
})();
