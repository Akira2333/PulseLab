/* PulseLab thermal editor. Coordinates refer to the full image. The optional
   OCR adapter and report callback are invoked only by explicit user actions. */
(()=>{
'use strict';
const MAX_URL=760000, MAX_POINTS=64, whole=()=>({x:0,y:0,w:1,h:1});
const finite=Number.isFinite, clamp=(n,lo=0,hi=1)=>Math.max(lo,Math.min(hi,n));
const validTemp=v=>finite(v)&&v>=-273.15&&v<=1200;
const normal=p=>p&&[p.x,p.y].every(v=>finite(v)&&v>=0&&v<=1);
const validBox=r=>normal(r)&&finite(r.w)&&finite(r.h)&&r.w>0&&r.h>0&&r.x+r.w<=1.000001&&r.y+r.h<=1.000001;
const inside=(r,p)=>normal(p)&&p.x>=r.x&&p.y>=r.y&&p.x<=r.x+r.w&&p.y<=r.y+r.h;
const degrees=t=>validTemp(t)?t.toFixed(1)+' °C':'—';
const tempInput=v=>v===''?null:Number(v);
const svgs={
  scan:'M4 9V4h5m6 0h5v5m0 6v5h-5m-6 0H4v-5M8 12a4 4 0 1 0 8 0 4 4 0 1 0-8 0',
  upload:'M12 16V3m-5 5 5-5 5 5M4 14v6h16v-6',
  roi:'M4 4h4m4 0h3m4 0h1v4m0 4v3m0 4v1h-4m-4 0H9m-4 0H4v-4m0-4V9m0-4V4',
  hotspot:'M4 12a8 8 0 1 0 16 0 8 8 0 1 0-16 0M12 1v7m0 8v7M1 12h7m8 0h7',
  point:'M5 12h14m-7-7v14',restore:'M4 11a8 8 0 1 1 1 5M4 4v7h6',
  x:'M5 5l14 14M19 5 5 19',done:'m4 12 5 5L20 6',trash:'M4 7h16m-14 0 1 14h10l1-14M9 6V3h6v3m-5 4v7m4-7v7'
};
const icon=k=>`<svg aria-hidden="true" viewBox="0 0 24 24"><path d="${svgs[k]}"/></svg>`;
const template=side=>`
<div class="tl-head">
  <div class="tl-brand">${icon('scan')}</div>
  <h2 id="tl-title">热成像分析</h2><b class="tl-side">机身${side==='front'?'正面':'背面'}</b>
  <span class="tl-spacer"></span>
  <span class="tl-local">本地处理</span>
  <button data-do="close" aria-label="关闭热成像分析" title="取消">${icon('x')}</button>
</div>
<div class="tl-main">
 <div class="tl-left">
  <div class="tl-bar" role="toolbar" aria-label="热图标注">
    <button data-tool="roi">${icon('roi')}框选区域</button>
    <button data-tool="hotspot">${icon('hotspot')}最高点</button>
    <button data-tool="point">${icon('point')}采样点</button>
    <button data-tool="mask" hidden>屏蔽标识</button>
    <button data-do="undoMask" hidden>撤销屏蔽</button>
    <span class="tl-spacer"></span>
    <button data-do="whole" title="恢复全图选区">${icon('restore')}全图</button>
  </div>
  <div class="tl-stage">
   <canvas data-el="view" aria-label="热图标注画布" hidden></canvas>
   <div data-el="empty" class="tl-upload">
     <div class="tl-symbol">${icon('scan')}</div>
     <strong>拖入机身${side==='front'?'正面':'背面'}热图</strong>
     <span>PNG、JPEG 或 WebP，最大 20 MiB</span>
     <button data-do="import" class="tl-primary">${icon('upload')}选择热图</button>
   </div>
   <canvas data-el="loupe" class="tl-loupe" width="110" height="110" hidden></canvas>
   <div data-el="busy" class="tl-busy" hidden>正在读取热图…</div>
  </div>
  <div class="tl-belt"><span data-el="dimensions">未导入热图</span><span class="tl-spacer"></span><button data-do="replace" hidden>${icon('upload')}更换图片</button></div>
  <div class="tl-help" data-el="help"></div>
 </div>
 <div class="tl-right">
  <div class="tl-modes" role="group" aria-label="温度数据来源">
    <button data-do="manual">手动读数</button>
    <button data-do="scale">色标估温</button>
    <button data-do="csv" title="导入无表头的摄氏度温度矩阵">导入 CSV</button>
  </div>
  <div class="tl-summary">
    <div><span>最高温度</span><output data-el="max">—</output><small data-el="maxSource"></small></div>
    <div><span>平均温度</span><output data-el="avg">—</output><small data-el="avgSource"></small></div>
  </div>
  <div data-el="auto" hidden>
   <div class="tl-group" data-el="scale">
    <div class="tl-heading"><strong>线性色带校准</strong><button data-do="clearScale">重新定位</button></div>
    <div class="tl-inputrow">
      <div><button data-tool="hot">① 标记高温端</button>
       <label>高温端 · °C<input data-el="hotTemp" type="number" min="-273.15" max="1200" step="any" placeholder="上限读数"></label></div>
      <div><button data-tool="cold">② 标记低温端</button>
       <label>低温端 · °C<input data-el="coldTemp" type="number" min="-273.15" max="1200" step="any" placeholder="下限读数"></label></div>
    </div>
    <p>按色带实际刻度填写，画面最高和最低读数可能与刻度不同。框选机身后，可屏蔽文字和准星。</p>
   </div>
   <div class="tl-group">
    <div class="tl-heading"><strong data-el="source"></strong><button data-do="grid">显示网格点</button></div>
    <div class="tl-coverage"><i data-el="fill"></i></div>
    <p data-el="stats"></p>
    <p class="tl-warning" data-el="warning" role="status"></p>
   </div>
  </div>
  <div class="tl-group tl-manual">
    <div class="tl-heading"><strong>热像仪读数</strong><button data-do="ocr" hidden>识别读数</button><button data-do="clearHot">清除最高点</button></div>
    <div class="tl-inputrow">
      <label>最高温度 · °C<input data-el="manualMax" type="number" min="-273.15" max="1200" step="any" placeholder="手动填写"></label>
      <label>平均温度 · °C<input data-el="manualAvg" type="number" min="-273.15" max="1200" step="any" placeholder="手动填写"></label>
    </div>
    <p>按热像仪显示值填写。留空时用选区内采样点的最大值或算术平均值估算。</p>
  </div>
  <div class="tl-group tl-manual">
    <div class="tl-heading"><strong>多点采样 <span data-el="count"></span></strong><button data-do="clearPoints">清空采样</button></div>
    <canvas data-el="chart" class="tl-chart" width="620" height="116" hidden aria-label="采样温度分布"></canvas>
    <div data-el="points"></div>
    <p data-el="pointHint">选择「采样点」后，在热图上逐点点击并输入温度。最多 64 个点。</p>
  </div>
 </div>
</div>
<div class="tl-foot">
 <button class="tl-remove" data-do="remove">${icon('trash')}删除本面</button>
 <span class="tl-feedback" role="status" aria-live="polite" data-el="status"></span>
 <button data-do="cancel">取消</button>
 <button data-do="save" class="tl-primary">${icon('done')}应用到报告</button>
</div>
<input type="file" data-el="csv" hidden accept=".csv,.tsv,.txt">
<input type="file" data-el="file" hidden accept="image/png,image/jpeg,image/webp">`;

function readFile(file){
 return new Promise((resolve,reject)=>{
   const reader=new FileReader();
   reader.onerror=()=>reject(Error('图片读取失败，请重新选择文件。'));
   reader.onload=()=>resolve(reader.result);
   reader.readAsDataURL(file);
 })
}
function decode(url){
 return new Promise((resolve,reject)=>{
   if(typeof url!=='string'||!/^data:image\/(png|jpeg|webp);base64,/.test(url))return reject(Error('不支持该图片格式。'));
   const img=new Image();
   img.onload=()=>img.width*img.height>50000000||Math.max(img.width,img.height)>16384?
     reject(Error('图片尺寸过大，请先裁剪原图。')):resolve(img);
   img.onerror=()=>reject(Error('图片无法解码，请检查文件。'));
   img.src=url
 })
}
async function prepare(file){
 if(!file||!['image/jpeg','image/png','image/webp'].includes(file.type))throw Error('请选择 PNG、JPEG 或 WebP 热图。');
 if(!file.size||file.size>20*1024*1024)throw Error('图片为空或超过 20 MiB。');
 const img=await decode(await readFile(file)),can=document.createElement('canvas');
 const ctx=can.getContext('2d');
 for(let scale=Math.min(1,1800/Math.max(img.width,img.height));scale>0;scale*=.78){
   can.width=Math.max(1,Math.round(img.width*scale));can.height=Math.max(1,Math.round(img.height*scale));
   ctx.drawImage(img,0,0,can.width,can.height);
   for(const q of [null,.97,.9,.8]){
     const data=q===null?can.toDataURL('image/png'):can.toDataURL('image/webp',q);
     if(data.length<=MAX_URL&&data.startsWith('data:image/'))return decode(data)
   }
   if(Math.max(can.width,can.height)<240)break
 }
 throw Error('热图压缩失败，请更换较小的文件。')
}

// A matrix is persisted independently of its display image. Byte order is part of
// the project format, including on a host with a big-endian Float32Array.
function matrixSize(width,height){
 if(![width,height].every(v=>Number.isInteger(v)&&v>=2&&v<=1024)||width*height>327680)
   throw Error('矩阵宽高须各为 2 至 1024，且总数不超过 327680 个温度值。');
}
function readMatrix(text){
 if(typeof text!=='string'||text.length>8388608)throw Error('请选择 8 MiB 以内的 UTF-8 温度矩阵。');
 let end=text.length;
 while(end&&(text[end-1]==='\n'||text[end-1]==='\r'))end--;
 const rows=text.slice(0,end).replace(/^\uFEFF/,'').split(/\r\n?|\n/,1025);
 const sep=rows[0].includes('\t')?'\t':rows[0].includes(';')?';':',';
 const width=rows[0].split(sep,1025).length,height=rows.length;
 matrixSize(width,height);
 const pixels=new DataView(new ArrayBuffer(width*height*4));
 let count=0;
 rows.forEach((row,y)=>{
   const cells=row.split(sep,width+1);
   if(cells.length!==width)throw Error('第 '+(y+1)+' 行列数不一致，请使用不带表头的矩形温度表。');
   cells.forEach((cell,x)=>{
     const s=cell.trim(),missing=/^(?:NA|NaN|--)?$/i.test(s);
     if(!missing&&(!/^[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?$/i.test(s)||!validTemp(Number(s))))
       throw Error('第 '+(y+1)+' 行第 '+(x+1)+' 列无效，请用摄氏度数值，移除表头与单位。');
     pixels.setFloat32(4*(y*width+x),missing?NaN:Number(s),true);
     if(!missing)count++
   })
 });
 if(!count)throw Error('矩阵没有有效测温值。');
 const bytes=new Uint8Array(pixels.buffer);
 let raw='';
 for(let i=0;i<bytes.length;i+=16384)raw+=String.fromCharCode(...bytes.subarray(i,i+16384));
 return {width,height,data:btoa(raw)}
}
function unpack({width,height,data}){
 matrixSize(width,height);
 if(typeof data!=='string'||data.length!==4*Math.ceil(width*height*4/3))throw Error('矩阵数据长度异常。');
 const raw=atob(data);
 if(raw.length!==width*height*4)throw Error('矩阵数据截断。');
 const values=new DataView(new ArrayBuffer(raw.length));
 for(let i=0;i<raw.length;i++)values.setUint8(i,raw.charCodeAt(i));
 return index=>values.getFloat32(4*index,true)
}
function matrixPreview(matrix){
 const {width,height}=matrix,at=unpack(matrix),c=document.createElement('canvas');
 c.width=width;c.height=height;
 const ctx=c.getContext('2d'),pixels=ctx.createImageData(width,height);
 const ramp=[[19,22,76],[75,42,161],[182,46,118],[249,102,49],[255,192,57],[255,255,219]];
 let lo=Infinity,hi=-Infinity;
 for(let i=0;i<width*height;i++){
   const v=at(i);if(finite(v)){lo=Math.min(lo,v);hi=Math.max(hi,v)}
 }
 for(let i=0;i<width*height;i++){
   const v=at(i),u=(hi===lo ? .5 : (v-lo)/(hi-lo))*(ramp.length-1),j=Math.min(ramp.length-2,Math.floor(u));
   for(let k=0;k<3;k++)pixels.data[i*4+k]=finite(v)?ramp[j][k]+(ramp[j+1][k]-ramp[j][k])*(u-j):27;
   pixels.data[i*4+3]=255
 }
 ctx.putImageData(pixels,0,0);
 for(const q of [null,.93,.75]){
   const url=q===null?c.toDataURL('image/png'):c.toDataURL('image/webp',q);
   if(url.length<=MAX_URL)return decode(url)
 }
 throw Error('温度矩阵预览编码失败。')
}

// Center-in-ROI convention matches the project validator. Grid readings are
// representatives only. The reported mean covers all accepted pixels.
function aggregate(width,height,roi,read){
 if(!validBox(roi))throw Error('请先框选待分析的区域。');
 function axis(n,start,end){
   const a=[];
   for(let i=0;i<n;i++){const p=(i+.5)/n;if(p>=start&&p<=end)a.push(i)}
   return a
 }
 const xs=axis(width,roi.x,roi.x+roi.w),ys=axis(height,roi.y,roi.y+roi.h);
 const w=xs.length,h=ys.length,nx=Math.min(w,w>=h?7:5),ny=Math.min(h,w>=h?5:7);
 const cells=new Array(nx*ny),total=w*h;
 let valid=0,sum=0,max=-Infinity,hotspot=null;
 for(let j=0;j<h;j++)for(let i=0;i<w;i++){
   const x=(xs[i]+.5)/width,y=(ys[j]+.5)/height;
   const temp=read(ys[j]*width+xs[i],x,y);
   if(!validTemp(temp))continue;
   sum+=temp;valid++;
   if(temp>max){max=temp;hotspot={x,y}}
   const gx=Math.floor((i+.5)*nx/w),gy=Math.floor((j+.5)*ny/h);
   const slot=gx+gy*nx,d2=(i+.5-(gx+.5)*w/nx)**2+(j+.5-(gy+.5)*h/ny)**2;
   if(!cells[slot]||d2<cells[slot].d2)cells[slot]={x,y,temp,d2}
 }
 if(!valid)throw Error('选区中没有有效温度值，请检查数据或重选区域。');
 const grid=cells.filter(Boolean),gridAvg=grid.reduce((s,p)=>s+p.temp,0)/grid.length;
 return {max,avg:sum/valid,hotspot,grid,
   analysis:{valid,total,coverage:valid*100/total,gridCount:grid.length,gridAvg,warning:''}}
}
function analyzeMatrix(matrix,roi=whole()){
 const r=aggregate(matrix.width,matrix.height,roi,unpack(matrix));
 if(r.analysis.valid<r.analysis.total)r.analysis.warning='缺失值未计入温度统计。请结合有效覆盖率判断代表性。';
 return r
}

// Build an RGB index at 5 bits per channel. Each bin only acts as a shortlist.
// Final distances are measured in full 8-bit RGB, without quantizing a match.
function colorLookup(scale,high,low){
 const bins=new Array(32768),last=scale.length-1,cache=new Map();
 const distance=(r,g,b,p)=>(r-p[0])**2+(g-p[1])**2+(b-p[2])**2;
 function nearest(r,g,b){
   const key=(r>>3)*1024+(g>>3)*32+(b>>3);
   let candidates=bins[key];
   if(!candidates){
     candidates=bins[key]=[];
     const cr=(r&248)+4,cg=(g&248)+4,cb=(b&248)+4;
     for(let i=0;i<=last;i++)if(distance(cr,cg,cb,scale[i])<=39**2)candidates.push(i)
   }
   let best=Infinity,first=0,end=0;
   for(const i of candidates){
     const d=distance(r,g,b,scale[i]);
     if(d<best){best=d;first=end=i}
     else if(d===best)end=i
   }
   if(best>32**2)return NaN;
   const mid=(first+end)/2;
   for(const i of candidates)if(Math.abs(i-mid)>.14*last&&distance(r,g,b,scale[i])<=best+16)return NaN;
   return clamp(high-(high-low)*mid/last,low,high)
 }
 return (r,g,b)=>{
   const rgb=(r<<16)|(g<<8)|b,known=cache.get(rgb);
   if(known!==undefined)return known;
   const temp=nearest(r,g,b);
   if(cache.size<65536)cache.set(rgb,temp);
   return temp
 }
}
function analyzeScale({data,width,height},roi,calibration={}){
 const {hot,cold,hotTemp,coldTemp,masks=[]}=calibration;
 if(!normal(hot)||!normal(cold))throw Error('依次点击色带高温端和低温端。');
 if(!validTemp(hotTemp)||!validTemp(coldTemp)||hotTemp<=coldTemp)throw Error('请输入色带两端的温度，高温端须大于低温端。');
 if(!validBox(roi)||!Array.isArray(masks)||masks.length>8||masks.some(m=>!validBox(m)))throw Error('选区或屏蔽范围无效。');
 if(![width,height].every(n=>Number.isInteger(n)&&n>0&&n<=1800)||data?.length!==width*height*4)
   throw Error('请使用长边不超过 1800 像素的热图。');
 const pos=(u,n)=>Math.min(n-1,Math.floor(u*n));
 const x=pos(hot.x,width),y=pos(hot.y,height),dx=pos(cold.x,width)-x,dy=pos(cold.y,height)-y;
 const length=Math.max(Math.abs(dx),Math.abs(dy));
 if(length<12)throw Error('色带太短，请选取间距至少 12 像素的两端。');
 const scale=[],unique=new Set();
 let spread=0;
 for(let i=0;i<=length;i++){
   const ix=Math.round(x+dx*i/length),iy=Math.round(y+dy*i/length);
   if(inside(roi,{x:(ix+.5)/width,y:(iy+.5)/height}))throw Error('请框选手机表面，避开色带和文字。');
   const k=4*(iy*width+ix),p=[data[k],data[k+1],data[k+2]];
   if(data[k+3]<240)throw Error('色带包含透明像素，请重新校准。');
   if(i&&Math.hypot(...p.map((v,j)=>v-scale[i-1][j]))>125)throw Error('色带颜色跳变过大，请沿色带中央重新定位。');
   scale.push(p);unique.add(p.join(','));
   spread=Math.max(spread,Math.hypot(...p.map((v,j)=>v-scale[0][j])))
 }
 if(unique.size<8||spread<45)throw Error('色带变化不足，请检查校准位置。');
 const match=colorLookup(scale,hotTemp,coldTemp);
 const r=aggregate(width,height,roi,(index,px,py)=>{
   const k=index*4;
   if(data[k+3]<240)return NaN;
   for(const m of masks)if(px>=m.x&&px<=m.x+m.w&&py>=m.y&&py<=m.y+m.h)return NaN;
   return match(data[k],data[k+1],data[k+2])
 });
 if(r.analysis.valid<4||r.analysis.coverage<40)throw Error('可匹配像素过少（'+r.analysis.coverage.toFixed(1)+'%），请检查色带与选区。');
 r.analysis.warning=(r.analysis.coverage<80?'覆盖率偏低。':'')+
   (r.max>=hotTemp-(hotTemp-coldTemp)/length?'热点接近色带上限，可能饱和。':'')+
   '按线性色带估算。压缩、准星、文字和反光可能影响结果，请用仪器原始数据复核。';
 return r
}

function open({side,value,onSave}){
 if(!['front','back'].includes(side)||typeof onSave!=='function')throw Error('请指定机身正反面及保存回调。');
 if(document.querySelector('.tl-dialog[open]'))return;
 const dialog=document.createElement('dialog');
 dialog.className='tl-dialog';dialog.setAttribute('aria-labelledby','tl-title');
 dialog.innerHTML=template(side);document.body.append(dialog);
 const find=s=>dialog.querySelector(s),all=s=>[...dialog.querySelectorAll(s)];
 const el=Object.fromEntries(all('[data-el]').map(n=>[n.dataset.el,n]));
 const action=k=>find('[data-do="'+k+'"]');
 const stage=find('.tl-stage'),view=el.view;
 let img=null,tool='roi',drag=null,busy=false,closed=false;
 let mode=['scale','matrix'].includes(value?.mode)?value.mode:'manual';
 let matrix=mode==='matrix'?value.matrix:null,report=null,reason='',raster=null,cacheKey='',showGrid=false;
 let hot=value?.calibration?.hot??null,cold=value?.calibration?.cold??null;
 let masks=(value?.calibration?.masks||[]).map(m=>({...m}));
 el.hotTemp.value=value?.calibration?.hotTemp??'';
 el.coldTemp.value=value?.calibration?.coldTemp??'';
 let roi=validBox(value?.roi)?{...value.roi}:whole();
 let hotspot=normal(value?.hotspot)&&value?.manualMax!==null?{...value.hotspot}:null;
 let points=Array.isArray(value?.points)?value.points.filter(p=>normal(p)&&validTemp(p.temp)).slice(0,MAX_POINTS).map(p=>({...p})):[];
 el.manualMax.value=mode==='manual'?(value?.manualMax??(value?.estimated?'':value?.max??'')):'';
 el.manualAvg.value=mode==='manual'?(value?.manualAvg??(value?.estimated?'':value?.avg??'')):'';
 action('remove').hidden=!value;
 const active=()=>points.filter(p=>inside(roi,p)&&validTemp(p.temp));
 const calibration=()=>({hot,cold,hotTemp:tempInput(el.hotTemp.value),coldTemp:tempInput(el.coldTemp.value),masks:[...masks]});
 function compute(){
   const key=JSON.stringify([mode,roi,calibration()]);
   if(key===cacheKey)return;
   cacheKey=key;report=null;reason='';
   if(!img||mode==='manual')return;
   try{
     if(mode==='matrix')report=analyzeMatrix(matrix,roi);
     else {
       if(!raster){
         const c=document.createElement('canvas');c.width=img.width;c.height=img.height;
         const ctx=c.getContext('2d');ctx.drawImage(img,0,0);
         raster=ctx.getImageData(0,0,c.width,c.height)
       }
       report=analyzeScale(raster,roi,calibration())
     }
   }catch(e){reason=e.message}
 }
 function result(){
   if(mode!=='manual'){
     const estimated=mode==='scale';
     return {mode,estimated,image:img?.src||'',roi:{...roi},points:[],manualMax:null,manualAvg:null,
       method:estimated?'色标校准估算':'CSV 温度矩阵',max:report?.max??null,avg:report?.avg??null,
       hotspot:report?.hotspot??null,analysis:report?.analysis??null,
       matrix:estimated?null:matrix,calibration:estimated?calibration():null}
   }
   const set=active(),mm=tempInput(el.manualMax.value),ma=tempInput(el.manualAvg.value);
   const peak=set.reduce((best,p)=>!best||p.temp>best.temp?p:best,null);
   const max=mm??peak?.temp??null;
   const avg=ma??(set.length?set.reduce((s,p)=>s+p.temp,0)/set.length:null);
   const estimated=!!set.length&&(mm===null||ma===null);
   const method=estimated?(mm!==null||ma!==null?'手填读数与采样估算':'手动采样估算'):
               mm!==null||ma!==null?'仪器读数手填':'仅热图';
   const mark=hotspot??(mm===null?peak:null);
   return {image:img?.src||'',max,avg,hotspot:mark?{x:mark.x,y:mark.y}:null,method,estimated,
           roi:{...roi},points:points.map(p=>({...p})),manualMax:mm,manualAvg:ma,
           mode:'manual',matrix:null,analysis:null,calibration:null}
 }
 function status(message,error=false){el.status.textContent=message;el.status.classList.toggle('tl-error',error)}
 function setTool(next){
   drag=null;tool=next;el.loupe.hidden=true;
   if(tool==='roi')find('.tl-right').scrollTop=0;
   for(const btn of all('[data-tool]'))btn.setAttribute('aria-pressed',String(btn.dataset.tool===tool));
   el.help.textContent=!img?'支持截图或 UTF-8 温度矩阵 CSV（摄氏度，无表头）。无色标的图片请手动录入读数。':
     ({roi:mode==='manual'?'拖动框选手机表面。区域外的采样点会保留，但不参与计算。手填读数需自行核对。':
        mode==='scale'?'拖动框选机身表面，避开色带与背景。选择「屏蔽标识」可排除文字、准星等叠加内容。':
        '框选手机区域。报告统计原始温度矩阵，伪彩预览仅用于定位。均温使用所有有效测温单元。',
       hot:'点击色带高温端中心，勿点到刻度、边框或文字。支持横向或竖向的连续线性色带。',
       cold:'沿色带中心点击低温端。请再框选机身范围，并填写两端对应的温度。',
       mask:'拖动框选需要排除的文字、十字准星或反射区域。最多 8 个屏蔽框，可逐个撤销。',
       hotspot:'点击最高温位置，再填写热像仪的最高温读数。再次点击可移动标记。',
       point:'点击手机表面添加采样点，按热像仪读数逐一输入温度。'})[tool];
   draw()
 }
 function sizeView(){
   if(!img||closed)return;
   const scale=Math.min((stage.clientWidth-20)/img.width,(stage.clientHeight-20)/img.height);
   const w=Math.max(1,Math.round(img.width*scale)),h=Math.max(1,Math.round(img.height*scale));
   const dpr=Math.min(2,window.devicePixelRatio||1);
   view.style.width=w+'px';view.style.height=h+'px';
   view.width=Math.round(w*dpr);view.height=Math.round(h*dpr);
   draw()
 }
 function draw(){
   if(!img||closed)return;
   const g=view.getContext('2d'),w=view.clientWidth,h=view.clientHeight;
   if(!w||!h)return;
   g.setTransform(view.width/w,0,0,view.height/h,0,0);
   g.imageSmoothingEnabled=mode!=='matrix';
   g.clearRect(0,0,w,h);g.drawImage(img,0,0,w,h);
   const r=drag&&tool==='roi'?box(drag.start,drag.end):roi;
   if(r.w<1||r.h<1){
     g.fillStyle='#050b16a8';g.beginPath();g.rect(0,0,w,h);g.rect(r.x*w,r.y*h,r.w*w,r.h*h);g.fill('evenodd');
     g.strokeStyle='#61ffcf';g.lineWidth=1.5;g.strokeRect(r.x*w,r.y*h,r.w*w,r.h*h);
     g.fillStyle='#61ffcf';
     for(let x of [r.x,r.x+r.w])for(let y of [r.y,r.y+r.h])g.fillRect(x*w-3,y*h-3,6,6)
   }
   g.textAlign='center';g.textBaseline='middle';g.font='bold 11px Segoe UI, sans-serif';
   if(mode==='scale'){
     for(const m of drag&&tool==='mask'?[...masks,box(drag.start,drag.end)]:masks){
       g.fillStyle='#361923bb';g.strokeStyle='#ff9d9d';g.lineWidth=1;
       g.fillRect(m.x*w,m.y*h,m.w*w,m.h*h);g.strokeRect(m.x*w,m.y*h,m.w*w,m.h*h)
     }
     for(const p of [hot,cold])if(p){
       g.beginPath();g.arc(p.x*w,p.y*h,6,0,Math.PI*2);g.strokeStyle='#07131e';g.lineWidth=4;g.stroke();
       g.strokeStyle=p===hot?'#ffad62':'#73d6ff';g.lineWidth=2;g.stroke()
     }
   }
   if(mode==='manual')points.forEach((p,i)=>{
     g.globalAlpha=inside(r,p)?1:.48;
     g.beginPath();g.arc(p.x*w,p.y*h,10,0,2*Math.PI);g.fillStyle='#0a1526';g.fill();
     g.lineWidth=1.5;g.strokeStyle='#79c4ff';g.stroke();g.fillStyle='#fff';g.fillText(i+1,p.x*w,p.y*h);
   });
   g.globalAlpha=1;
   if(showGrid&&report&&!drag)for(const p of report.grid){
     g.beginPath();g.arc(p.x*w,p.y*h,3.2,0,Math.PI*2);g.fillStyle='#baffed';g.fill();
     g.strokeStyle='#0a1c23';g.lineWidth=1.5;g.stroke()
   }
   const mark=mode==='manual'?hotspot:report?.hotspot;
   if(mark&&!drag){
     const x=mark.x*w,y=mark.y*h;
     g.beginPath();g.arc(x,y,11,0,Math.PI*2);
     g.moveTo(x-16,y);g.lineTo(x-5,y);g.moveTo(x+5,y);g.lineTo(x+16,y);
     g.moveTo(x,y-16);g.lineTo(x,y-5);g.moveTo(x,y+5);g.lineTo(x,y+16);
     g.lineWidth=4;g.strokeStyle='#401302';g.stroke();g.lineWidth=2;g.strokeStyle='#ffc06b';g.stroke();
   }
 }
 function chart(samples){
   const c=el.chart; c.hidden=samples.length<2;if(c.hidden)return;
   const g=c.getContext('2d'),temps=samples.map(p=>p.temp),lo=Math.min(...temps),hi=Math.max(...temps);
   g.clearRect(0,0,c.width,c.height);g.font='21px Segoe UI';g.fillStyle='#a5bdd5';
   g.fillText(degrees(hi),5,27);g.fillText(degrees(lo),5,105);
   const width=(c.width-124)/samples.length;
   temps.forEach((t,i)=>{
     const height=hi===lo?54:10+(t-lo)*82/(hi-lo);
     g.fillStyle=t===hi?'#ffb575':'#5ddfbd';
     g.fillRect(115+width*i,104-height,width*.77,height)
   })
 }
 function refresh(){
   compute();
   const a=active(),r=result(),n=a.length;
   const manual=mode==='manual',scale=mode==='scale',info=r.analysis;
   for(const part of all('.tl-manual,[data-tool="hotspot"],[data-tool="point"]'))part.hidden=!manual;
   el.auto.hidden=manual;el.scale.hidden=!scale;action('undoMask').hidden=!scale;
   find('[data-tool="mask"]').hidden=!scale;
   for(const k of ['manual','scale','csv']){
     action(k).setAttribute('aria-pressed',String(k==='csv'?mode==='matrix':mode===k));
     action(k).disabled=busy||(k!=='csv'&&(!img||mode==='matrix'))
   }
   action('ocr').hidden=typeof window.ThermalOCR?.pick!=='function';
   action('ocr').disabled=busy||!img;
   action('undoMask').disabled=busy||!masks.length;
   action('undoMask').textContent='撤销屏蔽'+(masks.length?' · '+masks.length:'');
   action('grid').disabled=!info;
   action('grid').setAttribute('aria-pressed',String(showGrid));
   find('[data-tool="hot"]').textContent=hot?'✓ 已选高温端':'① 标记高温端';
   find('[data-tool="cold"]').textContent=cold?'✓ 已选低温端':'② 标记低温端';
   el.source.textContent=scale?'色标估算':'CSV 温度矩阵';
   el.fill.style.width=(info?.coverage||0)+'%';
   el.stats.textContent=info?
     '有效覆盖 '+info.coverage.toFixed(1)+'%　·　'+info.valid.toLocaleString()+' / '+info.total.toLocaleString()+
     '\n热点坐标　X '+(r.hotspot.x*100).toFixed(2)+'%　Y '+(r.hotspot.y*100).toFixed(2)+'%'+
     '\n网格均温　'+degrees(info.gridAvg)+'　·　'+info.gridCount+' 个代表点':'';
   el.warning.textContent=reason||info?.warning||'';
   el.max.textContent=degrees(r.max);el.avg.textContent=degrees(r.avg);
   el.maxSource.textContent=!manual?(scale?'估算峰值':'矩阵峰值'):r.manualMax!==null?'手动填写':n?'采样最大值':'未录入';
   el.avgSource.textContent=!manual?(scale?'有效像素估值':'有效单元均值'):r.manualAvg!==null?'手动填写':n?'采样均值':'未录入';
   el.count.textContent=n+' / '+points.length;
   el.pointHint.textContent=points.length?'已计入 '+n+' 个有效点。区域外和未填写的点不参与计算。':'选择「采样点」后，在热图上逐点点击并输入温度。最多 64 个点。';
   el.dimensions.textContent=img?img.width+' × '+img.height+' px　·　选区 '+(roi.w*roi.h*100).toFixed(1)+'%':'未导入热图';
   el.empty.hidden=!!img;view.hidden=!img;el.busy.hidden=!busy;action('replace').hidden=!img;
   for(const b of all('[data-tool], [data-do="whole"]'))b.disabled=busy||!img;
   action('save').disabled=!img||busy||(!manual&&!report);action('remove').disabled=busy;
   action('clearHot').disabled=!hotspot||busy;action('clearPoints').disabled=!points.length||busy;
   chart(a);draw()
 }
 function list(){
   el.points.innerHTML=points.map((p,i)=>`<div class="tl-pt">
     <b>${String(i+1).padStart(2,'0')}</b><span>${inside(roi,p)?Math.round(100*p.x)+'%, '+Math.round(100*p.y)+'%':'区域外'}</span>
     <input type="number" step="any" min="-273.15" max="1200" data-idx="${i}" aria-label="第 ${i+1} 点温度" value="${p.temp??''}" placeholder="温度"><span>°C</span>
     <button data-cut="${i}" aria-label="移除第 ${i+1} 点">${icon('x')}</button></div>`).join('');
   refresh()
 }
 function reset(){
   roi=whole();points=[];hotspot=null;el.manualMax.value='';el.manualAvg.value='';
   mode='manual';hot=null;cold=null;masks=[];el.hotTemp.value='';el.coldTemp.value='';
   showGrid=false;matrix=null
 }
 async function load(file,restoring=false){
   if(busy||closed||!file)return;
   if(!restoring&&img&&!confirm('更换图片会清空当前的标注和读数，继续吗？'))return;
   busy=true;refresh();
   try{
     const fromCSV=!restoring&&/\.(csv|txt|tsv)$/i.test(file.name);
     if(fromCSV&&file.size>8388608)throw Error('矩阵文件不能超过 8 MiB。');
     const raw=fromCSV?readMatrix(await file.text()):null;
     const next=restoring?await decode(file):raw?await matrixPreview(raw):await prepare(file);
     if(closed)return;
     if(!restoring)reset();
     if(raw){mode='matrix';matrix=raw}
     cacheKey='';raster=null;
     img=next;status('');setTool('roi');
   }catch(err){status(err.message,true)}
   finally{busy=false;if(!closed){list();sizeView()}}
 }
 function check(){
   const r=result();
   if(!img)throw Error('请先选择热图。');
   if(mode!=='manual'){
     if(!report)throw Error(reason||'请完成热图分析。');
     return r
   }
   if(all('.tl-manual input[type="number"]').some(x=>!x.validity.valid))throw Error('请输入 −273.15 至 1200 °C 的有效温度。');
   if(points.some(p=>!validTemp(p.temp)))throw Error('请填写剩余采样点温度，或移除空点。');
   if(hotspot&&!inside(roi,hotspot))throw Error('最高点在选区外，请重新标记或清除。');
   if(hotspot&&r.manualMax===null)throw Error('请填写已标记的最高温度，或清除最高点。');
   if(r.max!==null&&r.avg!==null&&r.max+1e-8<r.avg)throw Error('最高温度不能低于平均温度，请核对读数。');
   if(active().some(p=>p.temp>r.max))throw Error('手填最高温度低于采样点，请核对读数。');
   return r
 }
 async function apply(remove){
   if(busy||closed)return;
   try{
     if(remove&&!confirm('从报告中删除这一面的热图、温度和全部标记？'))return;
     const output=remove?null:check();
     busy=true;refresh();await onSave(output);close()
   }catch(err){busy=false;refresh();status(err.message||'保存失败。',true)}
 }
 const point=e=>{const b=view.getBoundingClientRect();return {x:clamp((e.clientX-b.left)/b.width),y:clamp((e.clientY-b.top)/b.height)}};
 const box=(p,q)=>({x:Math.min(p.x,q.x),y:Math.min(p.y,q.y),w:Math.abs(p.x-q.x),h:Math.abs(p.y-q.y)});
 function magnify(e){
   if(!img||!(tool==='hot'||tool==='cold'))return;
   const p=point(e),can=el.loupe,g=can.getContext('2d');
   const x=Math.min(img.width-1,Math.floor(p.x*img.width)),y=Math.min(img.height-1,Math.floor(p.y*img.height));
   can.hidden=false;can.style.left=p.x>.5?'12px':'auto';can.style.right=p.x>.5?'auto':'12px';
   g.imageSmoothingEnabled=false;g.fillStyle='#0c1626';g.fillRect(0,0,110,110);
   g.drawImage(img,x-5,y-5,11,11,0,0,110,110);
   g.strokeStyle='#001027';g.lineWidth=3;g.strokeRect(50,50,10,10);
   g.strokeStyle='#fff';g.lineWidth=1;g.strokeRect(50,50,10,10)
 }
 view.onpointerdown=e=>{
   if(!img||busy||!e.isPrimary||e.button!==0)return;
   const p=point(e);status('');
   if(tool==='roi'||tool==='mask'){
     if(tool==='mask'&&masks.length>=8)return status('最多支持 8 个屏蔽区域。',true);
     view.setPointerCapture(e.pointerId);drag={start:p,end:p};return
   }
   if(tool==='hot'||tool==='cold'){
     if(tool==='hot')hot=p;else cold=p;
     setTool(hot?(cold?'roi':'cold'):'hot');refresh();return
   }
   if(!inside(roi,p))return status('请点击选区内的位置。',true);
   if(tool==='hotspot'){hotspot=p;el.manualMax.focus();el.manualMax.select();refresh();return}
   if(points.length>=MAX_POINTS)return status('采样点数量已达上限。',true);
   points.push({...p,temp:null});list();find('[data-idx="'+(points.length-1)+'"]').focus()
 };
 view.onpointermove=e=>{if(drag&&e.isPrimary){drag.end=point(e);draw()}else magnify(e)};
 view.onpointerleave=()=>{el.loupe.hidden=true};
 view.onpointerup=e=>{
   if(!drag||!e.isPrimary)return;
   const b=box(drag.start,point(e));drag=null;
   if(b.w*view.clientWidth>=3&&b.h*view.clientHeight>=3){
     if(tool==='mask')masks.push(b);else roi=b
   }
   else status('请拖动鼠标框选区域。',true);
   list()
 };
 view.onpointercancel=()=>{drag=null;draw()};
 dialog.addEventListener('input',e=>{
   const node=e.target;
   if(node.type!=='number')return;
   status('');
   if(node.dataset.idx!=null)points[+node.dataset.idx].temp=tempInput(node.value);
   refresh()
 });
 async function recognize(){
   if(!img||mode!=='manual'||busy)return;
   const source=img;
   try{
     const n=await window.ThermalOCR?.pick(img);
     if(closed||source!==img||mode!=='manual'||n==null)return;
     if(!validTemp(n))throw Error('识别的温度超出有效范围。');
     el.manualMax.value=String(n);status('已填入识别读数，请核对最高温度。');refresh()
   }catch(e){if(!closed)status(e.message||'无法识别读数。',true)}
 }
 dialog.addEventListener('click',e=>{
   const b=e.target.closest('button');if(!b||b.disabled)return;
   if(b.dataset.tool)return setTool(b.dataset.tool);
   if(b.dataset.cut!=null){points.splice(+b.dataset.cut,1);list();return}
   switch(b.dataset.do){
    case 'close':case 'cancel':return close();
    case 'save':return apply(false);
    case 'remove':return apply(true);
    case 'replace':case 'import':return el.file.click();
    case 'ocr':return recognize();
    case 'csv':return el.csv.click();
    case 'manual':case 'scale':
      mode=b.dataset.do;
      status(mode==='scale'&&(points.length||el.manualMax.value||el.manualAvg.value)?
       '保存色标估算时不会保留手动读数或采样点。':'');
      setTool(mode==='scale'&&!hot?'hot':'roi');refresh();return;
    case 'grid':showGrid=!showGrid;refresh();return;
    case 'clearScale':hot=null;cold=null;setTool('hot');refresh();return;
    case 'undoMask':masks.pop();refresh();return;
    case 'whole':roi=whole();list();return;
    case 'clearHot':hotspot=null;refresh();return;
    case 'clearPoints':if(confirm('清空所有采样点？')){points=[];list()}return
   }
 });
 el.file.onchange=()=>{load(el.file.files[0]);el.file.value=''};
 el.csv.onchange=()=>{load(el.csv.files[0]);el.csv.value=''};
 stage.ondragover=e=>{e.preventDefault();stage.classList.add('tl-over')};
 stage.ondragleave=()=>stage.classList.remove('tl-over');
 stage.ondrop=e=>{e.preventDefault();stage.classList.remove('tl-over');load(e.dataTransfer.files[0])};
 const observer=new ResizeObserver(sizeView);
 function close(){if(closed)return;closed=true;observer.disconnect();dialog.close();dialog.remove()}
 dialog.oncancel=e=>{e.preventDefault();close()};
 dialog.showModal();observer.observe(stage);setTool('roi');list();if(value?.image)load(value.image,true)
}
window.Thermal=Object.freeze({open,readMatrix,analyzeMatrix,analyzeScale});
})();
