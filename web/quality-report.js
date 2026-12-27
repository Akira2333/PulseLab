"use strict";
window.QualityReport=(()=>{
 const E=window.QualityEngine;
 function areas(d,region=d.view){
  const {dx,dy}=d.report.shift;
  return d.boxes.map((box,i)=>E.area(box,region,i?{x:dx/d.report.width,y:dy/d.report.height}:undefined))
 }
 function draw(d,poster){
  const {report:r,rows,frames,boxes}=d,blow=areas(d),analysis=areas(d,r.roi);
  const zoomed=!!d.roi&&d.view!==d.roi;
  const cv=E.canvas(1920,poster?1660:840),g=cv.getContext('2d');
  const ink='#ebf1fc',dim='#97aabe',colors=['#58e3be','#90bbff'];
  const rect=(x,y,w,h,col)=>{g.fillStyle=col;g.fillRect(x,y,w,h)};
  const text=(s,x,y,size,col=ink,bold=false,max=1800)=>{
   g.font=(bold?'650 ':'400 ')+size+'px "Segoe UI","Microsoft YaHei"';g.fillStyle=col;g.fillText(s,x,y,max)
  };
  rect(0,0,cv.width,cv.height,'#0c131e');
  text('PulseLab    /    IMAGE FIDELITY',58,63,26,colors[0],true);
  text(rows.some(x=>x.source==='demo')?'合成校准样张':'同场景画质对比',1440,63,25,dim);
  text(r.summary,58,132,43,r.comparable?ink:'#ffc17b',true,1070);
  text('算法 '+r.version+'　/　'+(d.roi?'手选区域':'全画面')+'　/　'+r.width+' × '+r.height+'　/　偏移 '+r.shift.dx+', '+r.shift.dy+' px',1100,129,22,dim,false,750);
  for(let i=0;i<2;i++){
   const x=56+i*917,im=frames[i],a=rows[i],cut=blow[i];
   text((i?'B    ':'A    ')+a.name,x,202,32,colors[i],true,884);
   text([a.scene,a.w+' × '+a.h,a.source,a.run?'测试 #'+a.run:'',a.digest?.slice(0,12)].filter(Boolean).join('   /   '),x,242,21,dim,false,880);
   if(poster){
    rect(x,273,890,456,'#060b12');E.fit(g,im,x,273,890,456,boxes[i]);
    const s=Math.min(890/(boxes[i].w*im.width),456/(boxes[i].h*im.height));
    const outline=region=>g.strokeRect(x+445+(region.x-boxes[i].x-boxes[i].w/2)*s*im.width,
       501+(region.y-boxes[i].y-boxes[i].h/2)*s*im.height,region.w*im.width*s,region.h*im.height*s);
    g.save();g.strokeStyle=colors[i];g.lineWidth=3;
    if(zoomed){
     outline(analysis[i]);
     g.setLineDash([10,6]);g.strokeStyle='#ffca88'
    }
    outline(cut);
    g.restore()
   }
   const start=poster?745:272;
   rect(x,start,890,poster?345:418,'#060b12');g.imageSmoothingEnabled=false;
   E.fit(g,im,x,start,890,poster?345:418,cut);g.imageSmoothingEnabled=true
  }
  if(poster){
   text('量化差异     /     '+(zoomed?'实线框为统计选区 · 虚线框仅供放大定位':d.roi?'手选区域指标':'全图指标 · 放大区域仅供定位'),56,1143,25,ink,true);
   r.metrics.forEach((m,i)=>{
    const x=56+(i%3)*609,y=1170+Math.floor(i/3)*105;
    rect(x,y,586,92,'#152331');text(m.label+'  '+m.unit,x+19,y+33,21,dim);
    text('A  '+num(m.ref,m.digits),x+19,y+72,23,colors[0],true,154);
    text('B  '+num(m.value,m.digits),x+200,y+72,23,colors[1],true,154);
    text('Δ  '+(m.delta>0?'+':'')+num(m.delta,m.digits),x+390,y+72,22,ink,false,174)
   });
   text(r.reasons.join('。')||'未触发差异阈值，不代表实际渲染路径完全相同。',56,1534,21,'#fec385',false,1806)
  }
  text('局部放大    /    '+Math.round(blow[0].w*rows[0].w)+' × '+Math.round(blow[0].h*rows[0].h)+' px    ·    单次画面对照不能确认渲染策略或作弊行为。',56,cv.height-61,23,dim);
  return cv
 }
 async function save(d,mode){
  const name='画质-'+d.rows.map(r=>r.id).join('-')+'-'+Date.now();
  if(mode==='json')return saveJson(name,{format:'PulseLabQuality',version:1,source:d.rows,analysis:d.report,view:d.view,originalAreas:areas(d),analysisAreas:areas(d,d.report.roi),notice:'静态图像对比，不判定作弊。'});
  const blob=await new Promise(ok=>draw(d,mode==='poster').toBlob(ok,'image/png'));
  if(!blob)throw Error('图片生成失败');
  download(name+(mode==='poster'?'-报告':'-局部')+'.png',blob)
 }
 return Object.freeze({areas,save})
})();
