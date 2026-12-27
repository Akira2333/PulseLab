"use strict";
// Reproducible event/control tests. No recording, browser or device required.
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const {image,change}=require('./quality_metrics.cjs');
const {analyze}=require('../web/quality-metrics.js');
const {judge,version}=require('../web/quality-verdict.js');

function run(){
 const totals={signal:0,stable:0,inconclusive:0};
 function check(rows,expected='inconclusive',reason){
  const original=structuredClone(rows);
  const value=judge(rows);
  assert.equal(value.status,expected,value.message);
  assert.deepEqual(rows,original,'judge must not reorder or mutate inputs');
  assert.deepEqual(JSON.parse(JSON.stringify(value)),value);
  if(reason)assert.match(value.message,reason);
  totals[value.status]++;
  return value
 }
 for(let seed=1;seed<=12;seed++){
  const sharp=image(seed),soft=change(sharp,{radius:1,mix:.6});
  const hit=analyze(sharp,soft),quiet=analyze(soft,soft);
  const row=(time,kind,rise)=>({time,kind,before:rise?hit:quiet,after:rise?hit:quiet,
   baseline:quiet,anchor:quiet});
  const rows=Array.from({length:6},(_,k)=>row(1+2*k,k%2?'event':'control',k%2));
  const replace=(i,patch)=>rows.map((r,k)=>i===k?{...r,...patch}:r);
  const score=check([...rows].reverse(),'signal');
  assert.deepEqual(score.counts,{events:3,controls:3,hits:3,controlHits:0,invalid:0});
  assert.equal(score.details[0].time,1);
  check(rows.map(p=>row(p.time,p.kind,false)),'stable',/未采到/);
  check(replace(0,{before:hit,after:hit}),'inconclusive',/静默对照也/);
  check(replace(3,{after:quiet}));
  check(replace(3,{baseline:hit}));
  check(replace(1,{anchor:analyze(soft,image(seed+40))}));
  check(replace(1,{before:analyze(soft,sharp)}));
  check(replace(5,{after:analyze(sharp,change(soft,{lift:10}))}));
  check(replace(5,{before:analyze(sharp,change(soft,{dx:3}))}));
  check(replace(3,{before:hit,after:hit,baseline:analyze(sharp,sharp)}));
  if(seed!==1)continue;
  check(null);
  check([]);
  check(Array(1001).fill(rows[0]));
  check(rows.slice(1));
  check(rows.slice(0,-1));
  check(replace(0,{kind:'unknown'}));
  for(const time of [null,NaN,.799,1.4,1.401,3])check(replace(0,{time}));
  check(replace(0,{time:.8}),'signal');
  for(const key of ['anchor','before','after','baseline'])check(replace(0,{[key]:null}));
  for(const patch of [{width:300},{version:'0'},{roi:{x:0,y:0,w:.8,h:1}}, {metrics:null},
   {metrics:hit.metrics.slice(1)},{metrics:[...hit.metrics,hit.metrics[0]]},
   {shift:{dx:1,dy:2}},{score:NaN},{comparable:false},{direction:'boost'}]){
   check(replace(5,{before:{...hit,...patch}}))
  }
  const broken=structuredClone(quiet);
  broken.metrics.find(m=>m.key==='detail').ref=NaN;
  check(replace(5,{anchor:broken}));
  const four=[...rows,row(13,'event',false)];
  check(four,'inconclusive',/重复次数/);
  check([...four,row(15,'event',true)],'signal');
  const close=replace(3,{before:{...hit,score:18}});
  close[0]={...rows[0],before:{...quiet,score:8}};
  check(close,'inconclusive',/差距过小/);
  for(const name of ['window','self']){
   const context={[name]:{}};
   vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../web/quality-verdict.js'),'utf8'),context);
   assert.equal(context[name].QualityVerdict.version,version);
   assert.equal(JSON.stringify(context[name].QualityVerdict.judge(rows)),JSON.stringify(judge(rows)))
  }
 }
 console.log('PASS quality-verdict',version,totals)
}
run();
