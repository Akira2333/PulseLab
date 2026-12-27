"use strict";
// USB and Wi-Fi discovery share a single worker. Only devices from the selected scan may start.
window.IOSDesk = (() => {
  const host = $("iosHost");
  host.innerHTML = `
    <article aria-labelledby="iosTitle">
      <div class="row between wrap">
        <div class="row wrap"><h2 id="iosTitle">iPhone 与 iPad</h2><span id="iosState" class="tag dim" role="status">待检测</span></div>
        <small class="iosCaption">手机免安装　/　实验功能</small>
      </div>
      <div class="ios-body">
        <div>
          <div class="seg" id="iosTransport" role="group" aria-label="iOS 连接方式">
            <button data-link="usb" aria-pressed="true" class="sel">USB 有线</button>
            <button data-link="wifi" aria-pressed="false">Wi-Fi 无线</button>
          </div>
          <p id="iosTip"></p>
          <div class="fields">
            <label>已信任的设备<select id="iosDevice" disabled></select></label>
            <label>测试名称<input id="iosName" maxlength="70" placeholder="场景名称（可选）" autocomplete="off"></label>
          </div>
          <details id="iosDetails">
            <summary>目标应用与帧率阈值</summary>
            <div class="fields">
              <label>Bundle ID（可选）<input id="iosBundle" maxlength="255" placeholder="com.example.game" autocomplete="off" spellcheck="false"></label>
              <label>目标 FPS<input id="iosTarget" type="number" min="1" max="500" step="1" value="60" required></label>
              <label>低帧阈值<input id="iosFloor" type="number" min="0" max="500" step="1" value="50" required></label>
            </div>
            <small>请手动打开目标应用。Bundle ID 只用于匹配进程资源，帧率始终表示整屏。</small>
          </details>
          <div class="row wrap">
            <button id="iosScan" disabled>查找设备</button>
            <button id="iosStart" class="primary" disabled>开始整屏采集</button>
            <button id="iosOpen" hidden>查看会话</button>
            <button id="iosStop" class="danger" hidden>停止采集</button>
          </div>
        </div>
        <div class="ios-scope">
          <div class="row between"><h3>采集范围</h3><small id="iosLevel"></small></div>
          <div class="ios-channel"><div>整屏帧率<small id="iosFrameHint"></small></div>
            <b><span id="iosFps">—</span><em>FPS</em></b></div>
          <div class="ios-channel"><div>电池放电趋势<small id="iosPowerHint"></small></div>
            <b><span id="iosPower">—</span><em>W</em></b></div>
          <div class="ios-channel"><div>整机 CPU<small id="iosResourceHint"></small></div>
            <b><span id="iosCPU">—</span><em>%</em></b></div>
        </div>
      </div>
      <p id="iosError" role="alert" hidden></p>
      <details id="iosHelp">
        <summary>安装组件与配对说明</summary>
        <ol>
          <li>在电脑上安装 64 位 Python 3.12，进入解压后的 PulseLab 目录。<span id="iosSetupShell"></span>运行 <code id="iosSetup"></code>。离线自检用 <code id="iosCheck"></code>。</li>
          <li>用数据线连接已解锁的手机，在 <span id="iosPairApp"></span> 中选择设备并在手机上确认信任。保持连接，选 USB 后点击「查找设备」。</li>
          <li>要测放电趋势，在同一可信局域网中启用通过 Wi-Fi 显示此设备并应用设置。拔掉数据线，移除无线充电器，切到 Wi-Fi 再查找。</li>
        </ol>
        <p>整屏帧率需要 iOS 17.4 及以上、开发者模式和匹配的开发者映像。两个采集通道独立工作，缺失值保留为空。详见 docs/iOS无线采集.md。</p>
      </details>
    </article>`;

  const el = id => $("ios"+id);
  function text(id,value){
    if(el(id).textContent!==value)el(id).textContent=value;
  }
  const links={usb:"USB",wifi:"Wi-Fi"};
  const devicesFor = (info,link) => (info.devices||[]).filter(d=>(d.transport||info.transport||"wifi")===link);
  let current={},lastList="",pending=false,transport="usb",preferred="",chosen=false;
  function update(data) {
    current=data||{};
    const {enabled,installed,busy,stopping,id,device,error}=current;
    const live=Number.isSafeInteger(id)&&id>0;
    if((live||busy||(!chosen&&current.devices?.length))&&links[current.transport])transport=current.transport;
    const usb=transport==="usb",mac=(state.platform||current.platform)==="macos";
    const devices=devicesFor(current,transport),ready=enabled&&installed&&!busy&&!live&&!pending;
    const listKey=JSON.stringify([transport,devices]);
    const select=el("Device");
    if(listKey!==lastList){
      lastList=listKey;
      const options=devices.map(d=>new Option(d.model+" · "+d.version+" · "+d.id.slice(-4),d.id));
      select.replaceChildren(...(options.length?options:[new Option("等待查找 "+links[transport]+" 设备","")]));
      if(devices.some(d=>d.id===preferred))select.value=preferred;
    }
    if(live&&device)select.value=device;
    for(const btn of all("#iosTransport button")){
      const selected=btn.dataset.link===transport;
      btn.setAttribute("aria-pressed",String(selected));
      btn.classList.toggle("sel",selected);
      btn.disabled=!!(pending||busy||live)
    }
    select.disabled=!ready||!devices.length;
    el("Name").disabled=!enabled||live||pending;
    for(const id of ["Bundle","Target","Floor"])el(id).disabled=el("Name").disabled;
    if(live)el("Bundle").value=current.bundle_id||"";
    text("CPU",live?num(current.resources?.cpu_pct):"—");
    text("ResourceHint",live&&current.resource_status||"系统资源与应用进程按设备支持情况提供");
    el("Scan").disabled=!ready;
    el("Scan").hidden=el("Start").hidden=live;
    el("Start").disabled=!ready||!select.value;
    el("Stop").hidden=el("Open").hidden=!live;
    el("Stop").disabled=pending||stopping;
    el("Open").disabled=pending;
    text("Scan",busy&&!live?"查找中…":"查找设备");
    text("Stop",stopping?"正在停止…":"停止 iOS 采集");
    text("Tip",!enabled?"当前为离线模式。退出后以普通模式启动即可查找已信任的手机。":
      usb?"解锁后用数据线连接电脑，首次连接请在手机上确认信任。":"手机与电脑连接同一局域网。测功耗前请拔线并移除无线充电器。");
    text("State",!enabled?"离线模式":!installed?"待安装组件":stopping?"正在停止":
      live?"采集中　#"+id:busy?"正在查找":devices.length?"已发现 "+devices.length+" 台":"待连接");
    el("State").className="tag"+(live?"":enabled&&!installed?" demo":" dim");
    text("Fps",live?num(current.fps):"—");
    text("Power",live&&!usb?num(current.power_w,3):"—");
    text("Level",live&&Number.isFinite(current.battery_pct)?"电量 "+num(current.battery_pct,0)+"%":links[transport]);
    text("FrameHint",live&&current.frame_status||"Core Animation 包含系统界面，无法归属单个应用");
    const age=Number.isFinite(current.battery_age_s)?" · "+Math.round(current.battery_age_s)+" 秒前更新":"";
    text("PowerHint",usb?"USB 连接不记录放电功率，测量请改用 Wi-Fi":
      live&&current.power_status?current.power_status+age:"只统计电池更新时的有效放电读数");
    const message=current.transport&&current.transport!==transport?"":error;
    text("Error",message||"");
    el("Error").hidden=!message;
    const command=mac?"bash tools/ios_setup.sh":".\\tools\\ios_setup.ps1";
    text("PairApp",mac?"Mac 的访达":"Windows 的 Apple Devices");
    text("SetupShell",mac?"在终端":"在 PowerShell ");
    text("Setup",command);
    text("Check",command+(mac?" --check":" -CheckOnly"));
    el("Help").querySelector("summary").textContent=enabled&&!installed?
      "安装电脑端 iOS 组件 · "+(mac?"macOS":"Windows")+" 与配对说明":"查看电脑端组件与配对步骤";
    pair();
  }

  function pair(){
    const android=state.runs.filter(r=>!r.demo&&r.open&&!r.ios_screen&&Object.values(state.sessions).some(s=>s.id===r.id));
    const ios=!!current.id,connected=state.devices.some(d=>d.state==='device');
    $("livePair").hidden=!ios&&!android.length;
    $("pairDevice").hidden=!ios||android.length<2;
    choice($("pairDevice"),android.map(r=>option(r.id,r.model+" · #"+r.id)).join(""),$("pairDevice").value);
    $("pairTip").textContent=ios&&android.length?"两端均在采集，按各自测试起点查看曲线。":ios?
      "iOS 正在采集，可同时启动 Android 测试。":"Android 正在采集，可在下方连接 iPhone 或 iPad。";
    $("pairAction").hidden=!ios;
    $("pairAction").textContent=android.length?"实时对比":connected?"启动 Android 测试":"连接 Android";
    $("pairAction").disabled=!!current.stopping
  }

  async function request(action,payload={}){
    if(pending)return;
    pending=true;
    update(current);
    try{
      const result=await api(action,payload);
      if(action==="ios-start")await openRun(result,true);
      else await sync();
    }finally{
      pending=false;
      update(state.ios);
    }
  }
  on("pairAction",async()=>{
    const android=+$("pairDevice").value,ios=current.id;
    if(!android){
      if(state.devices.some(d=>d.state==='device'))return setup();
      return $("deviceList").scrollIntoView({block:"center"})
    }
    if(!ios||!meta(android).open)throw Error("会话已变化，请刷新设备列表");
    await window.Studio?.flush();
    await openRun(ios);
    if(!meta(ios).id||!meta(android).id)throw Error("请重新选择要对比的会话");
    selected=[android,ios];
    $("cmpMetric").value="fps";
    nav("compare")
  });
  on("iosTransport",e=>{
    const link=e.target.closest("button")?.dataset.link;
    if(!links[link])return;
    chosen=true;
    transport=link;
    update(current)
  });
  on("iosDevice",()=>{preferred=el("Device").value},"change");
  on("iosScan",()=>request("ios-scan",{transport}));
  on("iosStart",()=>{
    const bundle_id=el("Bundle").value.trim(),target_fps=el("Target").valueAsNumber,fps_floor=el("Floor").valueAsNumber;
    if(bundle_id&&!/^[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*$/.test(bundle_id)){
      el("Details").open=true;
      throw Error("请填写有效的 Bundle ID，或留空采集整机资源。")
    }
    if(!el("Target").checkValidity()||!el("Floor").checkValidity()||fps_floor>target_fps){
      el("Details").open=true;
      throw Error("目标 FPS 应为 1 到 500 的整数，低帧阈值不能超过目标。")
    }
    return request("ios-start",{device:el("Device").value,name:el("Name").value.trim(),transport,bundle_id,profile:{target_fps,fps_floor}})
  });
  on("iosOpen",()=>openRun(current.id,true));
  on("iosStop",()=>request("ios-stop",{id:current.id}));
  on("chooseIOS",()=>{$("setup").close();nav("devices");el("Host").scrollIntoView({block:"nearest"})});
  return Object.freeze({update});
})();
