"use strict";
// Deterministic synthetic measurements. No screenshots, recordings or local databases.
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const quality=require('../web/quality-metrics.js');
function random(seed){
 let state=seed>>>0;
 return ()=>{state=(Math.imul(1664525,state)+1013904223)>>>0;return state/4294967296}
}
function frame(width,height){
 return {width,height,data:new Uint8ClampedArray(4*width*height)}
}
function image(seed,width=270,height=180){
 // Mixed soft low-frequency shapes, oblique high-frequency tiles and irregular edges.
 const out=frame(width,height),rng=random(seed*7919+13579);
 const grid=Float32Array.from({length:64*64},()=>rng()*105+58);
 const period=rng()*3+3,angle=rng()*Math.PI*2;
 for(let y=0;y<height;y++)for(let x=0;x<width;x++){
  const u=x*13/width,v=y*9/height;
  const dx=u%1,dy=v%1,k=Math.floor(v)*64+Math.floor(u);
  const smooth=((1-dx)*grid[k]+dx*grid[k+1])*(1-dy)+((1-dx)*grid[k+64]+dx*grid[k+65])*dy;
  const periodic=Math.sin(2*Math.PI*(x*Math.cos(angle)+y*Math.sin(angle))/period);
  const paint=(Math.floor(x/21)%3!==Math.floor(y/23)%3?12:-19);
  const base=smooth+paint+11*periodic+(rng()-.5)*9+15;
  const i=4*(y*width+x);
  out.data[i]=base+18;out.data[i+1]=base;out.data[i+2]=base-17;out.data[i+3]=255
 }
 return out
}
function sample(src,x,y,c){
 const {data,width,height}=src;
 return data[4*(Math.max(0,Math.min(height-1,y))*width+Math.max(0,Math.min(width-1,x)))+c]
}
function change(src,{dx=0,dy=0,lift=0,gain=1,noise=0,radius=0,mix=1,patch=null,seed=1,color=0}={}){
 const {width:w,height:h}=src,out=frame(w,h),rng=random(seed);
 for(let y=0;y<h;y++)for(let x=0;x<w;x++){
  const i=4*(y*w+x),u=x-dx,v=y-dy;
  for(let c=0;c<3;c++){
   const input=sample(src,u,v,c);
   let value=input;
   if(radius&&(!patch||patch(u/w,v/h))){
    let sum=0;
    for(let py=-radius;py<=radius;py++)
     for(let px=-radius;px<=radius;px++)sum+=sample(src,u+px,v+py,c);
    value+=(sum/((radius*2+1)**2)-input)*mix
   }
   out.data[i+c]=value*gain+lift+noise*(rng()-.5)+(c===0?color:c===2?-color:0)
  }
  out.data[i+3]=255
 }
 return out
}
function halfPixel(src,both){
 const left=change(src,{dx:1}),top=both&&change(src,{dy:1}),corner=both&&change(src,{dx:1,dy:1});
 const out=frame(src.width,src.height);
 for(let i=0;i<out.data.length;i++){
  const px=src.data[i]+left.data[i];
  out.data[i]=both?(px+top.data[i]+corner.data[i])*.25:px*.5
 }
 return out
}
// The shipped browser script also runs with self only, no window or CommonJS.
function workerAPI(a){
 const isolated={self:{}};
 vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../web/quality-metrics.js'),'utf8'),isolated);
 const api=isolated.self.QualityMetrics;
 assert.equal(api.version,quality.version);
 assert.equal(api.analyze(a,a).status,'similar');
 const b=change(a,{radius:1});
 assert.equal(JSON.stringify(api.analyze(a,b)),JSON.stringify(quality.analyze(a,b)))
}
function run(){
 const results={},failures=[];
 const measure=(group,expected,a,b,roi=null)=>{
  const report=quality.analyze(a,b,roi);
  const counts=results[group]??={similar:0,difference:0,inconclusive:0};
  counts[report.status]++;
  assert.equal(report.comparable,report.status!=='inconclusive');
  assert.equal(report.score===null,!report.comparable);
  assert.equal(report.direction==='unknown',!report.comparable);
  assert(!report.comparable||(report.score>=0&&report.score<=100));
  assert.equal(report.regions.length,3);
  for(const k of report.regions){
   assert(k.x>=0&&k.y>=0&&k.w>0&&k.h>0&&k.x+k.w<=1.00001&&k.y+k.h<=1.00001)
  }
  assert.equal(report.metrics.length,9);
  for(const m of report.metrics){
   for(const value of [m.ref,m.value,m.delta])assert(value===null||Number.isFinite(value))
  }
  if(report.status!==expected)failures.push([group,report.status,report.reasons,report.shift]);
  return report
 };
 for(let seed=1;seed<=24;seed++){
  const test=image(seed),before=test.data.slice();
  const full=measure('identical','similar',test,test);
  assert.equal(full.score,0);
  assert.deepEqual(full.shift,{dx:0,dy:0});
  const dx=seed%9-4,dy=seed%7-3;
  const aligned=measure('translation','similar',test,change(test,{dx,dy,lift:4,noise:1}));
  assert.deepEqual(aligned.shift,{dx,dy});
  measure('mildNoise','similar',test,change(test,{noise:4,lift:-7,seed}));
  measure('mildContrast','similar',test,change(test,{gain:1.06,lift:-6}));
  const blur=measure('blur','difference',test,change(test,{radius:1,dx,dy}));
  const sharp=measure('sharpen','difference',test,change(test,{radius:1,mix:-.65}));
  assert.equal(blur.direction,'loss');
  assert.equal(sharp.direction,'boost');
  const local=change(test,{radius:1,patch:(x,y)=>x>.55&&y<.5});
  measure('patchAffected','difference',test,local,{x:.6,y:.05,w:.34,h:.4});
  measure('patchUnaffected','similar',test,local,{x:.06,y:.5,w:.4,h:.4});
  measure('wrongScene','inconclusive',test,image(seed+1000));
  measure('exposure','inconclusive',test,change(test,{lift:48}));
  measure('colorShift','inconclusive',test,change(test,{color:48}));
  measure('misaligned','inconclusive',test,change(test,{dx:41,dy:-21}));
  const flat=frame(test.width,test.height);flat.data.fill(112);
  for(let k=3;k<flat.data.length;k+=4)flat.data[k]=255;
  measure('noTexture','inconclusive',flat,flat);
  measure('subpixelX','inconclusive',test,halfPixel(test,false));
  measure('subpixelXY','inconclusive',test,halfPixel(test,true));
  measure('severeNoise','inconclusive',test,change(test,{noise:48,seed}));
  measure('strongContrast','inconclusive',test,change(test,{gain:1.45,lift:128*(1-1.45)}));
  measure('weakContrast','inconclusive',test,change(test,{gain:.62,lift:128*(1-.62)}));
  const obstructed=change(test);
  for(let y=0;y<test.height;y++)for(let x=0;x<test.width/4;x++){
   const i=4*(y*test.width+x);obstructed.data.fill(125,i,i+3)
  }
  measure('obstruction','inconclusive',test,obstructed);
  const alpha=change(test);
  for(let i=3;i<alpha.data.length;i+=4)alpha.data[i]=0;
  measure('transparent','inconclusive',test,alpha);
  assert.deepEqual(test.data,before)
 }
 const a=image(97531);
 workerAPI(a);
 assert.throws(()=>quality.analyze(a,image(47,269,180)),/像素尺寸/);
 assert.throws(()=>quality.analyze(a,{}),/RGBA/);
 assert.throws(()=>quality.analyze(a,a,{x:NaN,y:0,w:1,h:1}),/有效/);
 assert.equal(quality.analyze(a,a,{x:0,y:0,w:.03,h:.01}).status,'inconclusive');
 console.table(results);
 if(failures.length)console.log(failures.slice(0,5));
 assert.equal(failures.length,0,'Synthetic classification regression');
 console.log('PASS quality-metrics',quality.version,Object.keys(results).length*24,'paired synthetic comparisons')
}
if(require.main===module)run();
module.exports={image,change,frame};
