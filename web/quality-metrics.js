"use strict";
// Pure, synchronous image measurements. No storage, DOM or device permissions.
// All regions refer to the original reference. Sample the second image at x+dx, y+dy.
((factory)=>{
 const api=Object.freeze(factory());
 if(typeof self!=="undefined")self.QualityMetrics=api;
 else if(typeof window!=="undefined")window.QualityMetrics=api;
 if(typeof module!=="undefined"&&module.exports)module.exports=api;
})(()=>{
 const version='1.2';
 const clamp=(v,lo=0,hi=1)=>Math.min(hi,Math.max(lo,v));
 const pct=v=>v===null?null:100*v;
 const std=(sum,ss,n)=>Math.sqrt(Math.max(0,ss/n-(sum/n)**2));
 function bounds(roi,w,h){
  const {x,y,w:width,h:height}=roi??{x:0,y:0,w:1,h:1};
  if(![x,y,width,height].every(Number.isFinite)||x<0||y<0||x>=1||y>=1||width<=0||height<=0)
   throw Error('请选择有效的画面对比区域');
  return {l:Math.floor(w*x),t:Math.floor(h*y),r:Math.min(w,Math.ceil(w*(x+width))),b:Math.min(h,Math.ceil(h*(y+height)))}
 }
 function normalized(q,w,h){
  return {x:q.l/w,y:q.t/h,w:(q.r-q.l)/w,h:(q.b-q.t)/h}
 }
 function validate(im){
  const {width:w,height:h,data}=im||{};
  if(!Number.isInteger(w)||!Number.isInteger(h)||w<12||h<12||w>2048||h>2048||
     !ArrayBuffer.isView(data)||data.BYTES_PER_ELEMENT!==1||data.length!==w*h*4)
   throw Error('请提供 12 至 2048 像素边长的 RGBA 图像')
 }
 function plane(im){
  const {width:w,height:h,data}=im;
  const y=new Float32Array(w*h),low=new Float32Array(w*h);
  for(let i=0,j=0;i<y.length;i++,j+=4)y[i]=.2126*data[j]+.7152*data[j+1]+.0722*data[j+2];
  // Three-tap separable binomial blur, evaluated in one pass. Border cells are never sampled.
  for(let r=1;r<h-1;r++)for(let c=1,i=r*w+1;c<w-1;c++,i++){
   low[i]=(4*y[i]+2*(y[i-1]+y[i+1]+y[i-w]+y[i+w])+
    y[i-w-1]+y[i-w+1]+y[i+w-1]+y[i+w+1])/16
  }
  return {data,y,low}
 }
 // Normalized correlation of low-frequency image content. Every offset uses the
 // same overlap. Staggered sample rows avoid aliasing a regular texture grid.
 function align(a,b,w,h,q){
  const rx=clamp(Math.round(w*.024),3,28),ry=clamp(Math.round(h*.024),3,24);
  const left=Math.max(q.l,rx+1),right=Math.min(q.r,w-rx-1);
  const top=Math.max(q.t,ry+1),bottom=Math.min(q.b,h-ry-1);
  const stride=Math.max(1,Math.ceil(Math.sqrt((right-left)*(bottom-top)/4500)));
  const at=[];
  for(let y=top;y<bottom;y+=stride)for(let x=left+(y*37+Math.floor(y/stride))%stride;x<right;x+=stride)at.push(y*w+x);
  let n=at.length,m=0;
  if(n<64)return {dx:0,dy:0,correlation:0,limit:false};
  for(const k of at)m+=a[k];m/=n;
  const centered=new Float32Array(n);
  let ss=0;
  for(let i=0;i<n;i++){centered[i]=a[at[i]]-m;ss+=centered[i]**2}
  if(ss<.01*n)return {dx:0,dy:0,correlation:0,limit:false};
  let dx=0,dy=0,best=-2,correlation=0;
  for(let v=-ry;v<=ry;v++)for(let u=-rx;u<=rx;u++){
   const offset=v*w+u;
   let s=0,s2=0,xy=0;
   for(let i=0;i<n;i++){
    const bb=b[at[i]+offset];s+=bb;s2+=bb*bb;xy+=centered[i]*bb
   }
   const den=ss*(s2-s*s/n);
   const c=den>1e-8?clamp(xy/Math.sqrt(den),-1,1):0;
   const rank=c-.000005*(Math.abs(v)+Math.abs(u));
   if(rank>best){best=rank;dx=u;dy=v;correlation=c}
  }
  return {dx,dy,correlation,limit:Math.abs(dx)===rx||Math.abs(dy)===ry}
 }
 function blank(){
  return {n:0,s:0,t:0,ss:0,tt:0,st:0,gradientA:0,gradientB:0,
   sx:0,sy:0,xx:0,xy:0,yy:0,xr:0,yr:0,hh:0,kk:0,hk:0,peaksA:0,peaksB:0,color:0,invalid:0}
 }
 function measure(a,b,w,q,offset){
  const z=blank(),u=a.y,v=b.y;
  for(let y=q.t;y<q.b;y++)for(let x=q.l,i=y*w+x;x<q.r;x++,i++){
   const j=i+offset,p=u[i],r=v[j];
   const hp=p-a.low[i],hr=r-b.low[j];
   const ax=u[i-1],bx=u[i+1],ay=u[i-w],by=u[i+w];
   const cx=v[j-1],dx=v[j+1],cy=v[j-w],dy=v[j+w];
   const gx=(bx-ax)/2,gy=(by-ay)/2;
   z.n++;z.s+=p;z.t+=r;z.ss+=p*p;z.tt+=r*r;z.st+=p*r;
   z.sx+=gx;z.sy+=gy;z.xx+=gx*gx;z.xy+=gx*gy;z.yy+=gy*gy;
   z.xr+=gx*(r-p);z.yr+=gy*(r-p);
   z.hh+=hp*hp;z.kk+=hr*hr;z.hk+=hp*hr;
   z.gradientA+=(Math.abs(bx-ax)+Math.abs(by-ay))*.5;
   z.gradientB+=(Math.abs(dx-cx)+Math.abs(dy-cy))*.5;
   // A local peak above the four axial neighbors is only an overshoot proxy.
   z.peaksA+=Math.max(0,p-Math.max(ax,bx,ay,by),Math.min(ax,bx,ay,by)-p);
   z.peaksB+=Math.max(0,r-Math.max(cx,dx,cy,dy),Math.min(cx,dx,cy,dy)-r);
   z.color+=(Math.abs((a.data[i*4]-p)-(b.data[j*4]-r))+
             Math.abs((a.data[i*4+2]-p)-(b.data[j*4+2]-r)))*.5;
   if(a.data[4*i+3]<250||b.data[4*j+3]<250)z.invalid++
  }
  return z
 }
 // After the integer alignment, check whether the remaining difference can
 // be explained by a subpixel shift. This is a gate, not a resampling step.
 // Mean-center within each tile so a small brightness offset is not motion.
 function residualMotion(z){
  const n=z.n,dr=z.t-z.s;
  const err=z.tt+z.ss-2*z.st-dr*dr/n;
  if(err<n)return false;
  const xx=z.xx-z.sx*z.sx/n,yy=z.yy-z.sy*z.sy/n,xy=z.xy-z.sx*z.sy/n;
  const xr=z.xr-dr*z.sx/n,yr=z.yr-dr*z.sy/n;
  const lambda=.01*(xx+yy)+.001*n;
  const det=(xx+lambda)*(yy+lambda)-xy*xy;
  const x=((yy+lambda)*xr-xy*yr)/det,y=((xx+lambda)*yr-xy*xr)/det;
  return x*x+y*y>.19**2&&(x*xr+y*yr)>.16*err
 }
 function properties(z,gain=1){
  const n=z.n,mu=z.s/n,mv=z.t/n,sa=std(z.s,z.ss,n),sb=std(z.t,z.tt,n);
  const ga=z.gradientA/n,gb=z.gradientB/n,ha=Math.sqrt(z.hh/n),hb=Math.sqrt(z.kk/n);
  const covariance=z.st/n-mu*mv;
  const cs=clamp((2*covariance+58.5225)/(sa*sa+sb*sb+58.5225),-1,1);
  const ssim=clamp((2*mu*mv+6.5025)/(mu*mu+mv*mv+6.5025)*cs,-1,1);
  const gainHF=ha>.1?gain*hb/ha:1, gainEdge=ga>.1?gain*gb/ga:1;
  const projection=ha>.1?gain*z.hk/z.hh:null;
  const retention=projection===null?null:clamp(projection);
  const luminanceMatch=sa*sb>.01?clamp(covariance/(sa*sb),-1,1):0;
  const detailed=ha>=.8&&ga>=1.5&&sa>=4;
  const score=100*clamp(.45*clamp(Math.abs(gainHF-1))+.28*clamp(Math.abs(gainEdge-1))+
    .15*(1-(retention??1))+.12*clamp(3*(1-ssim)));
  const loss=detailed&&gainHF<.77&&gainEdge<.925&&retention<.82;
  const boost=detailed&&gainHF>1.24&&gainEdge>1.08&&projection>1.10;
  const noisy=detailed&&gainHF>1.24&&projection<=1.10;
  return {mu,mv,sa,sb,ga,gb,ha,hb,overshootA:z.peaksA/n,overshootB:z.peaksB/n,
   color:z.color/n,ssim,cs,gainHF,gainEdge,retention,detailed,score,loss,boost,noisy,luminanceMatch}
 }
 function row(key,label,unit,ref,value,digits=1){
  return {key,label,unit,ref,value,delta:ref===null||value===null?null:value-ref,digits}
 }
 function rows(p,structure,alignment){
  return [
   row('texture','参考纹理保留','%',100,pct(p.retention)),
   row('gradient','边缘梯度','',p.ga,p.gb,2),
   row('detail','高频细节强度','',p.ha,p.hb,2),
   row('structure','分区结构相似度','%',100,pct(structure)),
   row('overshoot','局部尖峰强度','',p.overshootA,p.overshootB,3),
   row('luma','平均亮度','/255',p.mu,p.mv),
   row('contrast','亮度标准差','',p.sa,p.sb),
   row('color','色度偏差','',0,p.color,2),
   row('alignment','配准相关度','%',100,pct(alignment))
  ]
 }
 function analyze(ref,candidate,roi=null){
  validate(ref);validate(candidate);
  const {width:w,height:h}=ref;
  if(w!==candidate.width||h!==candidate.height)throw Error('请将两张图调整到相同的画幅和像素尺寸');
  const q=bounds(roi,w,h),a=plane(ref),b=plane(candidate);
  const {dx,dy,correlation,limit}=align(a.low,b.low,w,h,q);
  const l=Math.max(1,1-dx,q.l),t=Math.max(1,1-dy,q.t);
  const width=Math.min(w-1,w-1-dx,q.r)-l,height=Math.min(h-1,h-1-dy,q.b)-t;
  const report={version,width:w,height:h,roi:normalized(q,w,h),shift:{dx,dy},status:'inconclusive',
   comparable:false,direction:'unknown',summary:'不可比较',reasons:[],metrics:[],regions:[],score:null};
  if(width<24||height<24){
   report.reasons.push('有效区域太小，请扩大选区');return report
  }
  const cols=clamp(Math.round(width/90),2,8),lines=clamp(Math.round(height/90),2,6);
  const total=blank(),tiles=[];
  for(let j=0;j<lines;j++)for(let i=0;i<cols;i++){
   const region={l:l+Math.floor(width*i/cols),r:l+Math.floor(width*(i+1)/cols),
    t:t+Math.floor(height*j/lines),b:t+Math.floor(height*(j+1)/lines)};
   const z=measure(a,b,w,region,dy*w+dx);
   for(const k of Object.keys(total))total[k]+=z[k];
   tiles.push({region,z})
  }
  const raw=properties(total);
  // Limit gain compensation so loss of fine detail cannot cancel itself.
  const gain=clamp(raw.sa/Math.max(.01,raw.sb),.89,1.12),p=properties(total,gain);
  let structure=0,losses=0,boosts=0,detail=0,weak=0,drift=0,noisy=0;
  let masked=0,preserved=0;
  for(const tile of tiles){
   const m=properties(tile.z,gain);
   structure+=tile.z.n*m.ssim/total.n;
   if(m.detailed){
    detail++;if(m.loss)losses++;if(m.boost)boosts++;
    if(m.cs<.5)weak++;
    if(m.luminanceMatch<.65)masked++;
    if(m.luminanceMatch>.97)preserved++;
    if(m.noisy)noisy++;
    if(residualMotion(tile.z))drift++
   }
   tile.stats=m
  }
  report.metrics=rows(p,structure,correlation);
  const issues=report.reasons;
  if(total.invalid/total.n>.01)issues.push('含透明像素，请使用不透明的原图');
  if(total.n/((q.r-q.l)*(q.b-q.t))<.78)issues.push('配准后重叠区域不足');
  if(!p.detailed||!detail)issues.push('参考区域可辨细节太少，请选择纹理丰富的区域');
  if(Math.abs(p.mu-p.mv)>22||Math.min(p.mu,p.mv)<12||Math.max(p.mu,p.mv)>243||p.color>16)
   issues.push('亮度或色彩条件差异过大，请检查曝光与显示模式');
  if(limit||correlation<.8||weak>detail*.45)
   issues.push('场景或镜头未可靠对齐，请核对视角、遮挡和构图');
  else if(residualMotion(total)||drift>detail*.35)
   issues.push('残差符合亚像素位移或局部视角漂移，请检查镜头、画幅和运动模糊');
  else if(masked>=detail*.2&&preserved>=detail*.4)
   issues.push('存在成片遮挡或局部内容不匹配，请移除动态区域');
  if(p.noisy||noisy>detail*.45)
   issues.push('高频增强与参考纹理关联较低，请检查噪声、压缩与相机干扰');
  const ratio=p.sb/Math.max(.01,p.sa);
  if(p.sa>0&&(ratio<.55||ratio>1.65||p.luminanceMatch>.995&&(ratio<.8||ratio>1.25)))
   issues.push('明暗反差变化过大，请检查色调与资源加载');
  tiles.sort((a,b)=>Number(b.stats.detailed)-Number(a.stats.detailed)||b.stats.score-a.stats.score||b.stats.ga-a.stats.ga);
  report.regions=tiles.slice(0,3).map(({region,stats:m},i)=>({
   ...normalized(region,w,h),score:issues.length?null:Math.round(m.score),
   label:issues.length?'复核区 '+(i+1):m.loss?'细节减少':m.boost?'边缘增强':'局部 '+(i+1)
  }));
  if(issues.length)return report;
  report.comparable=true;
  const count=Math.max(2,Math.ceil(.18*detail));
  const loss=p.loss||losses>=count,boost=p.boost||boosts>=count;
  const mixed=loss&&boost;
  report.direction=mixed?'mixed':loss?'loss':boost?'boost':'stable';
  report.status=loss||boost?'difference':'similar';
  report.score=Math.round(.65*p.score+.35*tiles[0].stats.score);
  report.summary=mixed?'区域变化方向不一':loss?'候选图细节减少':boost?'候选图边缘增强':'未见明显细节变化';
  if(loss||boost)issues.push('可用分区 '+detail+' 个，细节减少 '+losses+' 个，边缘增强 '+boosts+' 个');
  if(loss)issues.push('复核分辨率、纹理加载、压缩与对焦，单次对照不能归因');
  if(boost)issues.push('高频增强可能来自锐化或噪声，不能直接视为画质提升');
  if(!loss&&!boost&&tiles[0].stats.score>20)issues.push('局部差异较大，请放大或手动框选复查');
  return report
 }
 return {version,analyze}
});
