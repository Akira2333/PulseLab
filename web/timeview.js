"use strict";
// Geometry shared by the inspector, live/compare plots and publication renderer.
// A point occupies the half-interval on each side, even for one-point replacements.
window.TimeView=(()=>{
 function describe(item){
  if(!item)return '';
  return [item.splice_count?'拼接 '+item.splice_count+' 次':'',
   item.simulated_samples?'模拟补点 '+item.simulated_samples+' 个':'',
   item.exclusions?.length?'旧版剔除 '+item.exclusions.length+' 段':''].filter(Boolean).join(' · ')
 }
 function paint(ctx,rows,x,top,bottom){
  ctx.save();
  for(let i=0;i<rows.length;i++){
   const row=rows[i];
   if(row.splice_before){
    ctx.fillStyle='#62eac294';ctx.fillRect(x(row.t)-.75,top,1.5,bottom-top);
    ctx.fillStyle='#62eac2';ctx.fillRect(x(row.t)-3,top,6,3)
   }
   if(!row.simulated||i&&rows[i-1].simulated)continue;
   let j=i;
   while(j+1<rows.length&&rows[j+1].simulated)j++;
   const from=x(i?(rows[i-1].t+row.t)/2:row.t);
   const to=x(j+1===rows.length?rows[j].t:(rows[j].t+rows[j+1].t)/2);
   ctx.fillStyle='#ffb5551c';ctx.fillRect(from,top,Math.max(2,to-from),bottom-top);
   ctx.fillStyle='#ffbd73';ctx.fillRect(from,top,Math.max(2,to-from),2)
  }
  ctx.restore()
 }
 return Object.freeze({describe,paint})
})();
