"use strict";
(() => {
  const host = document.getElementById("iosHost");
  if (!host) return;
  // Static markup only. Names, status text and identifiers always use DOM properties.
  host.innerHTML = `
    <style>
      #iosHost{min-width:0}
      #iosHost .ios-body{display:grid;grid-template-columns:minmax(310px,1.05fr) minmax(290px,1fr);gap:16px 26px;align-items:center;margin:14px 0}
      #iosHost .fields{margin:0;flex-wrap:wrap}
      #iosHost .fields label{flex:1 1 145px;margin:0 0 12px}
      #iosHost .fields label:first-child{flex:1.3 1 180px}
      #iosHost .ios-scope{border:1px solid var(--edge);background:#10161e;border-radius:10px;padding:7px 15px}
      #iosHost .ios-channel{display:flex;align-items:center;gap:12px;padding:9px 0}
      #iosHost .ios-channel+.ios-channel{border-top:1px solid var(--edge)}
      #iosHost .ios-channel div{flex:1;min-width:0;overflow-wrap:anywhere}
      #iosHost .ios-channel small{display:block;line-height:1.5}
      #iosHost .ios-channel b{font:600 18px var(--mono);white-space:nowrap;color:var(--green)}
      #iosHost .ios-channel:last-child b{color:var(--gold)}
      #iosHost .ios-channel em{font-size:12px;font-style:normal;color:var(--muted);margin-left:5px}
      #iosHost summary{color:var(--blue);cursor:pointer;font-size:13px}
      #iosHost p{margin:8px 0 0;overflow-wrap:anywhere}
      #iosHost code{font:13px var(--mono);color:var(--ink);user-select:all}
      #iosError{color:var(--red)}
      @media(max-width:1100px){#iosHost .ios-body{grid-template-columns:1fr}}
    </style>
    <article aria-labelledby="iosTitle">
      <div class="row between wrap">
        <div class="row wrap"><h2 id="iosTitle">iOS 无线采集</h2><span id="iosState" class="tag dim" role="status">待检测</span></div>
        <small>Wi-Fi　/　实验功能</small>
      </div>
      <div class="ios-body">
        <div>
          <div class="fields">
            <label>已配对的 iPhone 或 iPad<select id="iosDevice" disabled></select></label>
            <label>测试名称<input id="iosName" maxlength="70" placeholder="场景名称（可选）" autocomplete="off"></label>
          </div>
          <div class="row wrap">
            <button id="iosScan" disabled>查找设备</button>
            <button id="iosStart" class="primary" disabled>开始整屏采集</button>
            <button id="iosOpen" hidden>查看会话</button>
            <button id="iosStop" class="danger" hidden>停止采集</button>
            <small id="iosLevel"></small>
          </div>
        </div>
        <div class="ios-scope">
          <div class="ios-channel"><div>整屏帧率<small id="iosFrameHint"></small></div>
            <b><span id="iosFps">—</span><em>FPS</em></b></div>
          <div class="ios-channel"><div>电池放电趋势<small id="iosPowerHint"></small></div>
            <b><span id="iosPower">—</span><em>W</em></b></div>
        </div>
      </div>
      <p id="iosError" role="alert" hidden></p>
      <details id="iosHelp">
        <summary>安装组件与配对说明</summary>
        <p>在软件目录用 PowerShell 执行 <code>.\\tools\\ios_setup.ps1</code>，需已安装 64 位 Python 3.12。安装后可用 <code>.\\tools\\ios_setup.ps1 -CheckOnly</code> 离线自检。</p>
        <p>首次连接请在 Windows 的 Apple Devices 中通过 USB 信任设备，开启通过 Wi-Fi 显示此设备并应用设置。电脑与手机应在同一可信局域网。请拔线、移除无线充电器、解锁手机，再查找设备。</p>
        <p>整屏帧率需 iOS 17.4 或更高版本、开发者模式和匹配的开发者映像。电池估算需设备报告新电流、电压和明确的放电状态。两项独立工作，缺失读数保持空白。详细步骤见 docs/iOS无线采集.md。</p>
      </details>
    </article>`;

  const el = id => document.getElementById("ios"+id);
  const text = (id,value) => {
    const element = el(id);
    if (element.textContent !== value) element.textContent = value;
  };
  const fixed = (value,digits) => Number.isFinite(value) ? value.toFixed(digits) : "—";
  let current = {}, lastList = "", pending = false, preferred = "";
  function update(data) {
    current = data || {};
    const {enabled,installed,busy,stopping,id,device,error} = current;
    const devices = Array.isArray(current.devices) ? current.devices : [];
    const live = Number.isSafeInteger(id) && id > 0;
    const ready = enabled && installed && !busy && !pending;
    const listKey = JSON.stringify(devices);
    const select = el("Device");
    if (listKey !== lastList) {
      lastList = listKey;
      const options = devices.map(d => new Option(d.model+" · "+d.version+" · "+d.id.slice(-4),d.id));
      select.replaceChildren(...(options.length ? options : [new Option("等待查找设备","")]));
      if (devices.some(d=>d.id===preferred)) select.value=preferred;
    }
    if (live && device) select.value = device;
    select.disabled = !ready || !devices.length;
    el("Name").disabled = !enabled || live || pending;
    el("Scan").disabled = !ready;
    el("Scan").hidden = live;
    el("Start").hidden = live;
    el("Start").disabled = !ready || !select.value;
    el("Stop").hidden = el("Open").hidden = !live;
    el("Stop").disabled = pending || stopping;
    el("Open").disabled = pending;
    text("Scan",busy && !live ? "查找中…" : "查找设备");
    text("Stop",stopping ? "正在停止…" : "停止采集");
    text("State",!enabled ? "离线模式" : !installed ? "待安装组件" : stopping ? "正在停止" :
      live ? "采集中　#"+id : busy ? "正在查找" : devices.length ? "已发现 "+devices.length+" 台" : "待连接");
    el("State").className = "tag"+(live ? "" : enabled && !installed ? " demo" : " dim");
    text("Fps",live ? fixed(current.fps,1) : "—");
    text("Power",live ? fixed(current.power_w,3) : "—");
    text("Level",live && Number.isFinite(current.battery_pct) ? "电量 "+fixed(current.battery_pct,0)+"%" : "");
    text("FrameHint",current.frame_status || "Core Animation · 包含系统界面，无法归属单个应用");
    const age = Number.isFinite(current.battery_age_s) ? " · "+Math.round(current.battery_age_s)+" 秒前更新" : "";
    text("PowerHint",(current.power_status || "只统计新读数 · 不用于续航预测")+age);
    text("Error",error || "");
    el("Error").hidden = !error;
    const needsSetup = enabled && !installed;
    el("Help").querySelector("summary").textContent = needsSetup ?
      "尚未安装 iOS 组件，展开查看安装和配对步骤" : "安装组件与配对说明";
  }
  async function request(action,payload={}) {
    if (pending) return;
    pending=true;
    update(current);
    try {
      const result = await api(action,payload);
      if (action==="ios-start") await openRun(result,true);
      else await sync();
    } finally {
      pending=false;
      update(current);
    }
  }
  on("iosDevice",()=>{preferred=el("Device").value},"change");
  on("iosScan",()=>request("ios-scan"));
  on("iosStart",()=>request("ios-start",{device:el("Device").value,name:el("Name").value.trim()}));
  on("iosOpen",()=>openRun(current.id,true));
  on("iosStop",()=>request("ios-stop",{id:current.id}));
  window.IOSDesk = {update};
  update(typeof state!=="undefined" ? state.ios : null);
})();
