"use strict";
// Event time is relative to a single fixed-camera video. Compare middle -> before,
// middle -> after, and before -> after. This module never reads an edited timeline.
((factory)=>{
 const api=Object.freeze(factory());
 if(typeof self!=='undefined')self.QualityVerdict=api;
 else if(typeof window!=='undefined')window.QualityVerdict=api;
 if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(()=>{
 const version='1.1';
 const limits=Object.freeze({halfWindow:0.8,minEvents:3,minControls:3,minRepeat:.8,
  maxShift:2,maxLumaChange:7,maxColor:6,minAlignment:90,
  maxStableScore:12,minEventScore:18,minMargin:12});
 const required=['gradient','detail','luma','texture','color','alignment','structure','contrast'];
 const inside=(x,a,b)=>Number.isFinite(x)&&x>=a&&x<=b;
 const close=(a,b,fraction)=>Math.abs(a-b)<=fraction*Math.max(a,b);
 const reject=message=>({state:'invalid',message});
 function geometry(q){
  const r=q?.roi;
  if(typeof q?.version!=='string'||!Number.isInteger(q.width)||!Number.isInteger(q.height)||
    !inside(q.width,24,2048)||!inside(q.height,24,2048)||!r||
    ![r.x,r.y,r.w,r.h].every(v=>inside(v,0,1))||!r.w||!r.h||r.x+r.w>1.00001||r.y+r.h>1.00001)return null;
  return [q.version,q.width,q.height,r.x,r.y,r.w,r.h].join('/')
 }
 function summarize(q,frame){
  if(!frame||geometry(q)!==frame)return reject('分析版本、采样尺寸或选区不一致');
  if(!q.comparable||!inside(q.score,0,100)||!Array.isArray(q.metrics)||
     !['similar','difference'].includes(q.status))return reject('源画面对比不可用');
  const d=Object.create(null);
  for(const x of q.metrics){
   if(!required.includes(x?.key))continue;
   if(d[x.key]||!Number.isFinite(x.ref)||!Number.isFinite(x.value))return reject('指标重复或缺失');
   d[x.key]=x
  }
  if(required.some(k=>!d[k]))return reject('缺少必要的画质指标');
  const {dx,dy}=q.shift||{};
  if(!Number.isInteger(dx)||!Number.isInteger(dy)||Math.max(Math.abs(dx),Math.abs(dy))>limits.maxShift||
     !inside(d.alignment.value,limits.minAlignment,100.001)||!inside(d.structure.value,66,100.001))
   return reject('外摄画面错位或场景变化过大');
  if(!inside(d.luma.ref,12,243)||!inside(d.luma.value,12,243)||
    Math.abs(d.luma.value-d.luma.ref)>limits.maxLumaChange||!inside(d.color.value,0,limits.maxColor)||
    !inside(d.contrast.value/d.contrast.ref,.7,1.3))return reject('曝光、色彩或反差发生变化');
  if(!inside(d.texture.value,0,100.001)||!inside(d.detail.ref,.8,255)||!inside(d.gradient.ref,1.5,255)||
    !inside(d.detail.value,0,255)||!inside(d.gradient.value,0,255))return reject('纹理证据不足或数值异常');
  const g=Math.max(.89,Math.min(1.12,d.contrast.ref/d.contrast.value));
  const hf=g*d.detail.value/d.detail.ref,edge=g*d.gradient.value/d.gradient.ref;
  const quiet=q.status==='similar'&&q.direction==='stable'&&q.score<=limits.maxStableScore&&
     d.structure.value>=92&&d.texture.value>=80&&inside(hf,.83,1.17)&&inside(edge,.88,1.12);
  const loss=q.status==='difference'&&q.direction==='loss'&&q.score>=limits.minEventScore&&
    d.texture.value<82&&hf<.77&&edge<.925;
  return {d,quiet,loss,dx,dy,score:q.score}
 }
 // Pixel-wise alignment can change the overlap by one or two border columns.
 // Check the repeated frame's descriptors to detect a mismatched triplet.
 function same(a,sideA,b,sideB){
  return Math.abs(a.d.luma[sideA]-b.d.luma[sideB])<=3&&
    ['detail','gradient'].every(k=>close(a.d[k][sideA],b.d[k][sideB],.15))
 }
 function classify(row,frame,first){
  const a=summarize(row.before,frame),b=summarize(row.after,frame),c=summarize(row.baseline,frame);
  const anchor=summarize(row.anchor,frame);
  if(anchor.state==='invalid'||!anchor.quiet)
   return reject('缺少可信的同场景锚点，或该时窗和首时窗不是同一稳定画面');
  if(!first.d||!same(first,'ref',anchor,'ref'))return reject('跨时窗锚点引用不一致');
  for(const pair of [a,b,c])if(pair.state==='invalid')return pair;
  if(!c.quiet)return reject('事件前后基线未恢复稳定');
  if(!same(anchor,'value',c,'ref'))return reject('跨时窗基准与本窗前帧不匹配');
  if(Math.abs(a.dx+c.dx-b.dx)>1||Math.abs(a.dy+c.dy-b.dy)>1||
    !same(a,'ref',b,'ref')||!same(a,'value',c,'ref')||!same(b,'value',c,'value'))
   return reject('三次比较的画面位置或来源不一致');
  const common={beforeScore:a.score,afterScore:b.score,baselineScore:c.score,anchorScore:anchor.score,
   luma:c.d.luma.ref,detail:c.d.detail.ref,gradient:c.d.gradient.ref};
  if(a.quiet&&b.quiet)return {...common,state:'quiet',message:'前中后画面稳定'};
  if(a.loss&&b.loss)return {...common,state:'rise',message:'中帧相对两侧细节增强，随后回落'};
  return {...common,...reject('变化单侧出现、方向不一或未达到复核阈值')}
 }
 function judge(rows){
  const counts={events:0,controls:0,hits:0,controlHits:0,invalid:0};
  const details=[];
  const verdict=(status,message)=>({version,status,message,counts,details,thresholds:limits});
  const unsure=message=>verdict('inconclusive',message);
  if(!Array.isArray(rows)||rows.length>1000)return unsure('请提供同一段外摄视频的有效时点');
  const sorted=Array.from(rows);
  for(const row of sorted){
   if(!row||!inside(row.time,limits.halfWindow,1e9)||!['event','control'].includes(row.kind))
    return unsure('时点或分组无效，首个时点需留足前 0.8 秒');
   if(row.kind==='event')counts.events++;else counts.controls++
  }
  sorted.sort((a,b)=>a.time-b.time);
  for(let i=1;i<sorted.length;i++){
   if(sorted[i].time-sorted[i-1].time<=limits.halfWindow*2+1e-7)
    return unsure('取样窗口重叠或共用边界帧，相邻时点需间隔超过 1.6 秒')
  }
  if(counts.events<limits.minEvents||counts.controls<limits.minControls)
   return unsure('至少需要 3 个独立截图时点和 3 个独立静默对照时点');
  const frame=geometry(sorted[0].before),first=summarize(sorted[0].anchor,frame);
  let weakest=Infinity,strongest=0;
  for(const row of sorted){
   const point=classify(row,frame,first);
   details.push({time:row.time,kind:row.kind,...point});
   if(point.state==='invalid'){counts.invalid++;continue}
   if(row.kind==='control'){
    if(point.state==='rise')counts.controlHits++;
    strongest=Math.max(strongest,point.beforeScore,point.afterScore)
   }else if(point.state==='rise'){
    counts.hits++;
    weakest=Math.min(weakest,point.beforeScore,point.afterScore)
   }
  }
  if(counts.controlHits)return unsure('静默对照也出现中帧细节增强，无法区分截图触发与自然波动');
  if(counts.invalid){
   const invalid=details.find(p=>p.state==='invalid');
   return unsure(invalid.time.toFixed(2)+' 秒 · '+invalid.message+'，请复核原视频')
  }
  // A sharp baseline in one group and a soft baseline in the other are not a valid control.
  for(const k of ['luma','detail','gradient']){
   const v=details.map(t=>t[k]),lo=Math.min(...v),hi=Math.max(...v);
   if(k==='luma'?hi-lo>10:!close(lo,hi,.2))return unsure('截图组与静默组的基线差异过大，请固定镜头、曝光和场景')
  }
  if(!counts.hits)return verdict('stable','所选时点未见重复增强。仅比较前后各 0.8 秒与中帧，不能排除未采到的短暂切换。');
  if(counts.hits<limits.minEvents||counts.hits/counts.events<limits.minRepeat)
   return unsure('增强后回落的事件重复次数不足，请复查时点及对照组');
  if(weakest-strongest<limits.minMargin)return unsure('截图时点与静默时点的差距过小，证据不足');
  return verdict('signal',counts.hits+'/'+counts.events+' 个截图时点出现细节增强后回落，静默对照未见同类变化。仅作复核线索，不能据此判定作弊。')
 }
 return {version,judge}
});
