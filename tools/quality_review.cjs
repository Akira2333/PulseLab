"use strict";
// Independent deterministic fixtures for the published image-pair API.
// No UI, phone, persistent database, network traffic, or third-party data.
const assert = require('node:assert/strict');
const fs = require('node:fs'), path=require('node:path'), vm=require('node:vm');
const { performance } = require('node:perf_hooks');
const { analyze } = require('../web/quality-metrics.js');
const holdout = process.argv.includes('--holdout');
const detail = process.argv.includes('--detail');
const sensitivity = process.argv.includes('--sensitivity');
const windows = process.argv.includes('--windows');
const count = holdout ? 20 : 10;
const W = holdout ? 480 : 384, H = holdout ? 270 : 216;
const roi = {x:.25, y:.24, w:.42, h:.47};
const baseSeed = holdout ? 37286311 : 180013;

function random(seed) {
  let v = seed >>> 0;
  return () => {v = (Math.imul(v, 1664525) + 1013904223) >>> 0; return v/4294967296};
}
function image() {
  return {width:W, height:H, data:new Uint8ClampedArray(W*H*4)};
}
function makeScene(seed) {
  // Layered hills, irregular panels and fine fabric. The held-out version
  // varies the texture period, scene size, feature orientation and palette.
  const rng = random(seed), r = image();
  const hill = rng()*6, stripe = 3+rng()*4;
  for(let y=0;y<H;y++)for(let x=0;x<W;x++) {
    const i=(y*W+x)*4;
    const ridge=y/H>.38+.1*Math.sin(x/W*9+hill)+.12*Math.cos(x/W*4+hill);
    const v=ridge?83+12*Math.sin(x*.19+y*.09)+7*Math.cos(y*.5)+rng()*14:130-y/H*46;
    r.data[i]=v+(ridge?5:15);r.data[i+1]=v+15;r.data[i+2]=v+(ridge?0:54);r.data[i+3]=255;
  }
  for(let n=0;n<32;n++){
    const a=8+Math.floor(rng()*(W-40)),b=6+Math.floor(rng()*(H-30));
    const w=Math.round(W*(.045+rng()*.2)),h=Math.round(H*(.065+rng()*.26));
    const colors=[67+rng()*124,66+rng()*91,67+rng()*117];
    const d=(holdout?-.62:.38)+rng()*.2;
    for(let y=b;y<Math.min(H,b+h);y++)for(let x=a;x<Math.min(W,a+w);x++){
      const i=(y*W+x)*4;
      const border=x===a||x===a+w-1||y===b||y===b+h-1;
      const weave=Math.sin((x+d*y)*2*Math.PI/stripe)*Math.sin((d*x-y)*.68);
      const shade=border?-42:22*weave+18*Math.sin(.17*x+.06*y)+rng()*17-8;
      for(let k=0;k<3;k++)r.data[i+k]=colors[k]+shade;
    }
  }
  return r;
}
function change(src, fn) {
  const out = image();
  for(let y=0;y<H;y++)for(let x=0;x<W;x++){
    const i=(y*W+x)*4;
    for(let k=0;k<3;k++)out.data[i+k]=fn(src.data[i+k],x,y,k,i+k);
    out.data[i+3]=255;
  }
  return out;
}
function shift(src,dx,dy) {
  return change(src,(_,x,y,k)=>{
    const a=Math.max(0,Math.min(W-1,x-dx)),b=Math.max(0,Math.min(H-1,y-dy));
    return src.data[4*(b*W+a)+k];
  });
}
function blur(src, passes=2) {
  for(let n=0;n<passes;n++)for(const [s,horizontal] of [[4,true],[4*W,false]]){
    src=change(src,(v,x,y,_,i)=>{
      const t=horizontal?x:y;
      return t===0||t===(horizontal?W:H)-1?v:(src.data[i-s]+2*v+src.data[i+s])/4;
    });
  }
  return src;
}
function block(src) {
  return change(src,(_,x,y,k)=>{
    const j=4*((y&~1)*W+(x&~1))+k;
    return (src.data[j]+src.data[j+4]+src.data[j+4*W]+src.data[j+4*W+4])/4;
  });
}
function subset(src,other,window) {
  return change(src,(v,x,y,_,i)=>x/W>=window.x&&x/W<window.x+window.w&&
    y/H>=window.y&&y/H<window.y+window.h?other.data[i]:v);
}

const summary=new Map(),times=[];
const statuses=['similar','difference','inconclusive'];
function checkModuleBoundary() {
  // The production worker has no DOM, window or CommonJS module globals.
  let answer;
  const js=name=>fs.readFileSync(path.join(__dirname,'../web',name),'utf8');
  const worker=vm.createContext({
    onmessage:null,postMessage:value=>{answer=value},
    importScripts:name=>{
      assert.equal(name,'/quality-metrics.js');
      vm.runInContext(js(name.slice(1)),worker);
    }
  });
  worker.self=worker;
  vm.runInContext(js('quality-worker.js'),worker);
  const a=makeScene(baseSeed),b=blur(a,4);
  worker.onmessage({data:{a,b}});
  assert(answer.report?.comparable,answer.error||'worker failed');
  assert.equal(answer.report.status,'difference');
  worker.onmessage({data:{a,b:null}});
  assert(answer.error&&!answer.report);
  worker.onmessage({data:{a,b:a}});
  assert.equal(answer.report?.status,'similar');
  const page=vm.createContext({window:{}});
  vm.runInContext(js('quality-engine.js'),page);
  const gate=page.window.QualityEngine.gate;
  const row={w:W,h:H,source:'manual',scene:'1'};
  for(const [scale,variant] of [[.15,{}],[0,{source:'external'}],[0,{source:'recording'}],[0,{scene:'2'}]]){
    const r=gate(analyze(a,b),{scale},[row,{...row,...variant}]);
    assert.equal(r.status,'inconclusive');
    assert.equal(r.direction,'unknown');
    assert.equal(r.score,null);
    assert(!r.comparable&&r.regions.every(t=>t.score==null));
  }
}
function check(name,expected,a,b,region=null) {
  const t=performance.now();
  const result=analyze(a,b,region);
  times.push(performance.now()-t);
  assert(statuses.includes(result.status),name+' invalid status');
  assert.equal(result.comparable,result.status!=='inconclusive',name+' comparability');
  const entries=result.metrics||[];
  for(const row of entries)for(const key of ['value','ref','delta']){
    assert(row[key]==null||Number.isFinite(row[key]),name+' '+key+' non-finite');
  }
  for(const r of result.regions||[]){
    assert(r.w>0&&r.h>0&&r.x>=0&&r.y>=0&&r.x+r.w<=1.00001&&r.y+r.h<=1.00001,'invalid suggested area');
  }
  const totals=summary.get(name)||{expected,similar:0,difference:0,inconclusive:0};
  totals[result.status]++;summary.set(name,totals);
  if(detail&&result.status!==expected)console.log(name,result.status,result.score,result.reasons);
  return result;
}

function checkWindows(){
  // Camera samples are generated independently for every event and control.
  // A matching event changes the middle frame only. Every control keeps the
  // same low-detail rendering before, during and after the sham trigger.
  const {judge}=require('../web/quality-verdict.js');
  const trials=new Map();
  function review(name,rows,allowed){
    const inputs=JSON.stringify(rows);
    const out=judge(rows);
    assert.equal(JSON.stringify(rows),inputs,'input mutated in '+name);
    assert(['signal','stable','inconclusive'].includes(out.status),name+' invalid verdict');
    const totals=trials.get(name)||{signal:0,stable:0,inconclusive:0};
    totals[out.status]++;trials.set(name,totals);
    if(detail&&!allowed.includes(out.status))console.log(name,out.message,out.counts);
    if(!allowed.includes('signal'))assert.notEqual(out.status,'signal',name+' false signal');
    if(allowed.length===1&&allowed[0]==='inconclusive')assert.equal(out.status,'inconclusive',name);
  }
  for(let n=0;n<count;n++){
    const seed=baseSeed+n*89711,rng=random(seed+31415);
    const high=makeScene(seed),low=blur(high,1);
    const mirror=change(low,(_,x,y,k)=>low.data[4*(y*W+W-1-x)+k]);
    const frame=a=>change(a,v=>v+(rng()-.5)*1.7);
    const anchor=frame(low);
    function sample(time,kind,mode,base=low){
      const a=frame(base),b=frame(mode==='boost'?high:base),c=frame(base);
      return {time,kind,anchor:analyze(anchor,a),before:analyze(b,a),after:analyze(b,c),baseline:analyze(a,c)};
    }
    const noisy=[];
    for(let i=0;i<6;i++){
      const kind=i%2===0?'event':'control';
      noisy.push(sample(1+i*3+rng()*.3,kind,kind==='event'?'boost':'stable'));
    }
    const noChange=noisy.map((row,i)=>i%2?row:sample(row.time,'event','stable'));
    const edited=(row,fields)=>noisy.map((r,i)=>i===row?{...r,...fields}:r);
    const oneFlank=noisy.map((row,i)=>i%2?row:{...row,after:noChange[i].after});
    review('repeated change only at events',noisy,['signal']);
    review('unchanged camera',noChange,['stable']);
    review('one flank only',oneFlank,['inconclusive']);
    review('too few complete windows',noisy.slice(0,5),['inconclusive']);
    review('overlapping windows',edited(3,{time:noisy[2].time+.5}),['inconclusive']);
    review('control also changes',edited(1,sample(noisy[1].time,'control','boost')),['inconclusive']);
    review('changed baseline',edited(2,{baseline:noisy[2].before}),['inconclusive']);
    review('incomparable control',edited(5,{after:analyze(low,makeScene(seed+13097))}),['inconclusive']);
    review('missing report',edited(3,{after:null}),['inconclusive']);
    review('non-finite time',edited(1,{time:NaN}),['inconclusive']);
    review('missing cross-window anchor',edited(2,{anchor:null}),['inconclusive']);
    // A mirror has essentially identical global statistics. Only direct
    // cross-window scene comparison protects against a substituted control.
    const other=noisy.map((r,i)=>i%2?sample(r.time,'control','stable',mirror):r);
    review('visually unrelated control',other,['inconclusive']);
  }
  console.table(Object.fromEntries(trials));
  assert(trials.get('repeated change only at events').signal>=count*.75,'poor synthetic signal coverage');
  assert(trials.get('unchanged camera').stable>=count*.75,'too many stable controls rejected');
}

if(windows){
  checkWindows();
  process.exit(0);
}
checkModuleBoundary();
for(let n=0;n<count;n++){
  const seed=baseSeed+Math.imul(89711,n);
  const rng=random(seed+91);
  const src=makeScene(seed);
  const raw=src.data.slice();
  const dx=n%2===0?3:-3,dy=n%3===0?2:-2;
  const same=check('duplicate','similar',src,src);
  assert.equal(same.status,'similar');
  const aligned=check('small translation','similar',src,shift(src,dx,dy));
  if(aligned.comparable){
    assert(Math.abs(aligned.shift.dx-dx)<=1&&Math.abs(aligned.shift.dy-dy)<=1,'incorrect registration direction');
  }
  check('small exposure','similar',src,change(src,v=>v+8));
  check('small noise','similar',src,change(src,v=>v+(rng()-.5)*4));
  check('modest contrast','similar',src,change(src,v=>(v-128)*1.055+128));
  check('gamma','similar',src,change(src,v=>255*(v/255)**1.12));
  const soft=blur(src,4), muted=subset(src,soft,roi);
  check('soft focus','difference',src,soft);
  check('half size','difference',src,block(src));
  check('local ROI','difference',src,muted,roi);
  check('masked change outside ROI','similar',src,muted,{x:.68,y:.1,w:.3,h:.75});
  check('soft with translation','difference',src,shift(soft,dx,dy));
  if(sensitivity){
    // Deliberately include subthreshold variations. These rows represent
    // detectable limits and never count toward the strong-change score.
    for(const weight of [.10,.20,.30,.40,.50]){
      const mixed=change(src,(v,x,y,k,i)=>v+weight*(soft.data[i]-v));
      check('blur blend '+weight,'sensitivity',src,mixed);
    }
    const patch={x:.37,y:.66,w:.17,h:.19};
    const altered=subset(src,soft,patch);
    check('localized change full view','sensitivity',src,altered);
    check('same change selected ROI','sensitivity',src,altered,patch);
  }
  check('different layout','inconclusive',src,makeScene(seed+129793));
  check('large translation','inconclusive',src,shift(src,Math.floor(W*.15),Math.floor(H*.06)));
  check('large exposure','inconclusive',src,change(src,v=>v+77));
  const blank=change(src,()=>70+rng()*1.5);
  check('nearly flat','inconclusive',blank,blank);
  // These cases genuinely changed the recorded image, but not the source
  // render. Report separately rather than treating a detail warning as
  // evidence of a game changing its internal graphics configuration.
  const x1=shift(src,1,0),y1=shift(src,0,1),xy=shift(src,1,1);
  check('half-pixel X','stress',src,change(src,(v,x,y,k,i)=>(v+x1.data[i])*.5));
  check('half-pixel XY','stress',src,change(src,(v,x,y,k,i)=>
    (v+x1.data[i]+y1.data[i]+xy.data[i])*.25));
  check('movement blend','stress',src,change(src,(v,x,y,k,i)=>(v+xy.data[i])*.5));
  check('slight view change','stress',src,change(src,(v,x,y,k)=>{
    const a=Math.round((x-W/2)*.994+W/2),b=Math.round((y-H/2)*.994+H/2);
    return src.data[4*(b*W+a)+k];
  }));
  assert.deepEqual(src.data,raw,'reference mutated');
}
console.table(Object.fromEntries(summary));
const totals={};
for(const mode of [...statuses,'stress']){
  const rows=[...summary.values()].filter(t=>t.expected===mode);
  totals[mode]=Object.fromEntries(statuses.map(k=>[k,rows.reduce((s,t)=>s+t[k],0)]));
}
console.log('Expected (row) and observed (column)',JSON.stringify(totals));
times.sort((a,b)=>a-b);
console.log({holdout,count,W,H,p95_ms:times[Math.floor(times.length*.95)].toFixed(1)});
// Adversarial low texture, wrong scene and exposure changes must not be
// reported as positive evidence. Miss rates are tabulated separately.
assert.equal(totals.inconclusive.difference,0,'confounds labelled difference');
assert.equal(totals.similar.difference,0,'false positive in matched fixtures');
assert.equal(totals.stress.difference,0,'motion or view change labelled difference');
assert(totals.difference.difference>=3*count,'fewer than three in four known positive variants detected');
