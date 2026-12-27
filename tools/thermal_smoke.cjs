// Headless checks, including reopening an edited report. No device or server.
const {chromium}=require('playwright-core');
const assert=require('node:assert/strict');
const path=require('node:path');
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});
 try {
  const page=await browser.newPage({viewport:{width:1120,height:730}});
  page.setDefaultTimeout(4500);
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  page.on('dialog',d=>d.accept());
  await page.setContent('<!DOCTYPE html><html lang="zh-CN"><body><div>PulseLab</div></body></html>');
  for(const file of ['style.css','thermal.css'])await page.addStyleTag({path:path.resolve('web',file)});
  await page.addScriptTag({path:path.resolve('web','thermal.js')});
  await page.evaluate(()=>{
   window.sides={front:null,back:null};
   window.edit=side=>Thermal.open({side,value:sides[side],onSave:v=>{sides[side]=v}});
  });
  const fixture=Buffer.from(await page.evaluate(()=>{
   const c=document.createElement('canvas');c.width=480;c.height=320;
   const g=c.getContext('2d');g.fillStyle='#253368';g.fillRect(0,0,480,320);
   g.fillStyle='#eb7d40';g.fillRect(50,45,360,235);
   g.fillStyle='#ffce52';g.fillRect(290,70,80,80);
   return c.toDataURL('image/png').split(',')[1]
  }),'base64');
  const elem=k=>page.locator('.tl-dialog [data-el="'+k+'"]');
  const act=k=>page.click('.tl-dialog [data-do="'+k+'"]');
  const tool=k=>page.click('.tl-dialog [data-tool="'+k+'"]');
  const saved=side=>page.evaluate(side=>sides[side],side);
  const show=async(side)=>{
   await page.evaluate(s=>edit(s),side);
   if(await saved(side))await elem('view').waitFor({state:'visible'})
  };
  const save=async()=>{await act('save');await page.locator('.tl-dialog').waitFor({state:'detached'})};
  const file=async (buffer,mimeType='image/png',name='fixture.png')=>elem('file').setInputFiles({name,mimeType,buffer});
  const at=async(x,y)=>{
   const b=await elem('view').boundingBox();return {x:b.x+x*b.width,y:b.y+y*b.height}
  };
  const point=async(x,y)=>{
   let p=await at(x,y);await page.mouse.click(p.x,p.y)
  };
  const drag=async(x,y,X,Y)=>{
   let a=await at(x,y),b=await at(X,Y);
   await page.mouse.move(a.x,a.y);await page.mouse.down();
   await page.mouse.move(b.x,b.y,{steps:4});await page.mouse.up()
  };
  const sample=async(x,y,temp)=>{
   await point(x,y);await page.locator('[data-idx]').last().fill(String(temp))
  };
  await show('front');
  assert(await page.locator('[data-do="save"]').isDisabled());
  await file(Buffer.from('not png'));
  await page.waitForFunction(()=>document.querySelector('[data-el="status"]').textContent.includes('解码'));
  await file(fixture);
  await elem('view').waitFor({state:'visible'});
  await tool('point');
  await sample(.2,.5,40.126);await save();
  const front=await saved('front');
  assert(front.estimated&&front.avg===40.126&&front.max===40.126&&front.hotspot);
  assert(front.image.startsWith('data:image/png;base64,')&&front.image.length<760001);
  await show('front');await save(); // automatic peak is not a manual annotation
  await show('front');await tool('point');
  await sample(.5,.5,36);await sample(.75,.35,38);
  await sample(.8,.7,37);await page.click('[data-cut="3"]');
  await tool('roi');await drag(.91,.9,.3,.08);
  assert.equal(await elem('count').textContent(),'2 / 3');
  if(process.argv.includes('--inspect'))console.log((await page.screenshot()).toString('base64'));
  await save();
  let area=await saved('front');
  assert(area.max===38&&area.avg===37&&Math.abs(area.hotspot.x-.75)<.01);
  await show('front');await act('whole');await tool('hotspot');await point(.6,.6);
  await elem('manualMax').fill('42.7');await elem('manualAvg').fill('43');await act('save');
  assert((await elem('status').innerText()).includes('不能低于'));
  await elem('manualAvg').fill('36.5');await save();
  area=await saved('front');
  assert(!area.estimated&&area.max===42.7&&area.avg===36.5&&Math.abs(area.hotspot.x-.6)<.01);
  await show('front');await elem('manualAvg').fill('35');await act('cancel');
  assert.deepEqual(await saved('front'),area);
  await show('back');await file(fixture);await elem('view').waitFor({state:'visible'});await save();
  const back=await saved('back');assert(back.max===null&&back.avg===null&&!back.estimated);
  await show('back');await act('remove');assert.equal(await saved('back'),null);
  assert.deepEqual(await saved('front'),area);
  // The adapter only receives an image when the user requests recognition.
  await page.evaluate(()=>{window.ThermalOCR={pick:async img=>img instanceof HTMLImageElement?41.3:null}});
  await show('front');await act('ocr');assert.equal(await elem('manualMax').inputValue(),'41.3');
  await act('cancel');assert.deepEqual(await saved('front'),area);

  const csv=async s=>elem('csv').setInputFiles({name:'matrix.csv',mimeType:'text/csv',buffer:Buffer.from(s)});
  await show('back');await csv('34,NA,38\n41,36');
  await page.waitForFunction(()=>document.querySelector('[data-el="status"]').textContent.includes('列数'));
  await csv('\uFEFF34,NA,38\r\n41,36,41\r\n');
  await elem('view').waitFor({state:'visible'});await act('grid');await save();
  const measured=await saved('back');
  assert.equal(measured.max,41);assert.equal(measured.avg,38);
  assert.deepEqual(measured.hotspot,{x:1/6,y:.75});
  assert.equal(measured.mode,'matrix');assert(!measured.estimated);
  assert.equal(Buffer.from(measured.matrix.data,'base64').readFloatLE(12),41);
  assert.equal(measured.analysis.gridCount,5);assert.equal(measured.analysis.gridAvg,38);
  assert.equal(measured.analysis.valid,5);assert.equal(measured.analysis.total,6);
  assert.equal(measured.analysis.coverage,500/6);
  await show('back');await drag(.35,.05,.63,.45);
  assert(await page.locator('[data-do="save"]').isDisabled());
  await drag(.35,.05,.95,.95);await save();
  const sub=await saved('back');
  assert.deepEqual(sub.hotspot,{x:5/6,y:.75});assert.equal(sub.avg,(38+36+41)/3);
  assert.deepEqual(sub.matrix,measured.matrix);assert.deepEqual(await saved('front'),area);
  const gradient=Buffer.from(await page.evaluate(()=>{
   const c=document.createElement('canvas');c.width=200;c.height=100;
   const g=c.getContext('2d');
   const block=(i,x,y,w,h)=>{g.fillStyle='rgb('+(240-i*2)+','+(200-i*2)+','+(30+2*i)+')';g.fillRect(x,y,w,h)};
   block(40,10,10,160,80);block(20,80,25,25,25);block(0,25,25,8,8);
   for(let i=0;i<=80;i++)block(i,183,i+10,10,1);
   return c.toDataURL('image/png').split(',')[1]
  }),'base64');
  await show('back');await file(gradient);
  await page.waitForFunction(()=>document.querySelector('[data-el="dimensions"]').textContent.includes('200 × 100'));
  await act('scale');await point(.94,.105);await point(.94,.905);
  await elem('hotTemp').fill('41.3');await elem('coldTemp').fill('23.4');
  assert(await page.locator('[data-do="save"]').isDisabled()); // legend in ROI
  await tool('roi');await drag(.075,.15,.83,.85);await act('grid');
  assert((await elem('max').textContent()).startsWith('41.3'));
  await tool('mask');await drag(.1,.2,.18,.36);
  assert((await elem('max').textContent()).startsWith('36.8'));
  if(process.argv.includes('--scale'))console.log((await page.screenshot()).toString('base64'));
  await save();const inferred=await saved('back');
  assert.equal(inferred.mode,'scale');assert(inferred.estimated);
  assert.deepEqual(inferred.hotspot,{x:80.5/200,y:25.5/100});
  assert(Math.abs(inferred.max-36.825)<1e-8);assert.equal(inferred.analysis.gridCount,35);
  assert(inferred.analysis.coverage<100&&inferred.analysis.coverage>90);
  assert(Math.abs(inferred.avg-(32.35+625*4.475/inferred.analysis.valid))<1e-7);
  assert(inferred.analysis.warning.includes('估算'));assert.equal(inferred.calibration.masks.length,1);
  await show('back');await save();assert.deepEqual(await saved('back'),inferred);
  await show('back');await act('undoMask');await save();
  const unmasked=await saved('back');assert.equal(unmasked.max,41.3);
  assert.equal(unmasked.analysis.coverage,100);
  assert.deepEqual(unmasked.hotspot,{x:25.5/200,y:25.5/100});
  assert.deepEqual(await saved('front'),area);
  assert.deepEqual(errors,[]);
  if(process.argv.includes('--payloads'))console.log(JSON.stringify([area,measured,sub,inferred,unmasked]));
  else console.log('PASS thermal: manual, OCR adapter, sparse CSV, ROI, legend calibration, masking, grid, peak, re-open and independent faces')
 } finally{await browser.close()}
})().catch(err=>{console.error(err);process.exitCode=1})
