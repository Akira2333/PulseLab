"use strict";
// Deliberately ask for a visual confirmation. The highest number in a photo can be a scale label.
window.ThermalOCR=Object.freeze({
 pick(img){
  if(!img)return Promise.resolve(null);
  const dlg=document.createElement('dialog');
  dlg.id='ocrPick';
  dlg.innerHTML='<div class="row between"><h2>识别温度读数</h2><button data-cancel>取消</button></div><p>拖框选取温度文字，可避开色标和时间。点选候选值填入最高温度。</p><div class="ocrFrame"><canvas></canvas></div><div class="row between"><button data-all>重选全图</button><button class="primary" data-read>本地识别</button></div><p role="status">仅在此电脑上使用系统 OCR。</p><div class="ocrList"></div>';
  document.body.append(dlg);
  const cv=dlg.querySelector('canvas'),c=cv.getContext('2d'),list=dlg.querySelector('.ocrList'),read=dlg.querySelector('[data-read]'),info=dlg.querySelector('[role="status"]');
  const W=cv.width=img.naturalWidth||img.width,H=cv.height=img.naturalHeight||img.height;
  let rect=[0,0,W,H],start=null,value=null,revision=0;
  function refresh(){
   c.drawImage(img,0,0,W,H);
   const [x,y,w,h]=rect;
   c.fillStyle='#030b1599';c.beginPath();c.rect(0,0,W,H);c.rect(x,y,w,h);c.fill('evenodd');
   c.strokeStyle='#60ffcd';c.lineWidth=Math.max(1,W/450);c.strokeRect(x,y,w,h);
   revision++;list.replaceChildren();info.textContent=(state.platform==='macos'?'macOS Vision':'Windows OCR')+' · 本地识别，请核实温度单位为 °C 并人工确认。'
  }
  const xy=e=>[Math.min(W,Math.max(0,e.offsetX/cv.clientWidth*W)),Math.min(H,Math.max(0,e.offsetY/cv.clientHeight*H))];
  cv.onpointerdown=e=>{if(!read.disabled){start=xy(e);cv.setPointerCapture(e.pointerId)}};
  cv.onpointermove=e=>{
   if(!start)return;
   const [x,y]=xy(e),[a,b]=start;
   if(Math.abs(a-x)>6&&Math.abs(b-y)>6){rect=[Math.min(a,x),Math.min(b,y),Math.abs(a-x),Math.abs(b-y)];refresh()}
  };
  cv.onpointerup=cv.onpointercancel=()=>{start=null};
  dlg.querySelector('[data-all]').onclick=()=>{rect=[0,0,W,H];refresh()};
  dlg.querySelector('[data-cancel]').onclick=()=>dlg.close();
  read.onclick=async()=>{
   const seq=++revision;read.disabled=true;list.replaceChildren();info.textContent='正在识别温度文字…';
   try{
    const [x,y,w,h]=rect,scale=Math.min(1900/Math.max(w,h),5);
    const q=document.createElement('canvas');q.width=Math.round(w*scale);q.height=Math.round(h*scale);
    if(!q.width||!q.height)throw Error('选区太窄，请重新框选');
    q.getContext('2d').drawImage(img,x,y,w,h,0,0,q.width,q.height);
    const a=await api('ocr',{png:q.toDataURL().split(',')[1]});
    if(seq!==revision||!dlg.open)return;
    info.textContent=a.length?'选择与热像仪最高温读数一致的值。':'没有识别到可靠数字。请框选读数区域重试或手工填写。';
    for(const item of a){
     const b=document.createElement('button');b.type='button';b.textContent=item.value+' °C　'+item.line;
     b.onclick=()=>{value=item.value;dlg.close()};list.append(b)
    }
   }catch(e){info.textContent=e.message}finally{read.disabled=false}
  };
  refresh();dlg.showModal();
  return new Promise(resolve=>{dlg.onclose=()=>{revision++;dlg.remove();resolve(value)}})
 }
});
