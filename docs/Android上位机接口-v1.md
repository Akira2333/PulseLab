# PulseLab Android 接入协议 v1

适用 Windows 0.11.1、0.12.0、0.13.0 及 macOS 0.13.0。上位机为客户端，手机为受签名保护的 HTTP 服务端。最小实现是一个可由系统 shell 启动的配对 Activity、一个保持监听的服务和两种形式的 `GET /sample`。手机无需自行实现 ADB 客户端、无线配对、SurfaceFlinger、相机、白屏或小窗即可上传传感器。

[独立样例与构建说明](../examples/android-peer/README.md) · [固定签名测试向量](../examples/android-peer/vectors.json)

## 1　最短接入路径

1. 使用自己签名的包，例如 `com.acme.monitor`。提供完整类名 `com.acme.monitor.PairActivity`，或用同名 activity-alias 指向自己的类。声明 `exported=true` 和调用方权限 `android.permission.DUMP`。首次安装用自己的开发工具。无需 PulseLab 原签名。相同包名且不同签名不能直接覆盖原版。
2. 手机上的原版若在后台运行，先停止后台监测，释放 39861。关闭其他正在给该设备配对的电脑实例，避免抢占会话。授权本机的 USB 或无线 ADB。运行 `adb devices -l`，取目标行第一列。USB 和 Wi-Fi 是不同的设备标识。
3. 先按[构建说明](../README.md)生成桌面 EXE，再从仓库根目录运行下列 PowerShell 命令。传入自己的应用 ID 和设备标识，不填设备名。命令会建立一个新会话并验证签名与采样时钟，检查通过后 `-Open` 才启动工作台。

```powershell
.\examples\android-peer\connect.ps1 -Package com.acme.monitor -Serial '替换为目标设备标识' -Open
```

未构建 EXE 时也可直接运行源码。

```powershell
.\.venv\Scripts\python.exe desktop.py --android-agent com.acme.monitor --android-serial "替换为目标设备标识"
```

- `--android-agent` 是手机应用的 applicationId，整个电脑实例使用同一个包名，监视设备也适用。只接受至少两段合法包名。未指定时恢复原默认 `io.pulselab.agent`，旧程序也固定此包名。
- `--android-serial` 仅发现所列设备。多机联调如需省略此项，电脑会对所有已授权在线设备尝试指定包名。请确认设备范围。
- 显式指定包名后，电脑禁止安装或覆盖 APK，并禁用原版有额外权限的本机采样器启动流程，不要求第三方 APK 与原版文件摘要一致。相机和屏幕窗口仍须单独实现。
- `--check-agent 新文件.json` 要求同时传包名、设备标识且关闭 `--offline`。成功退出码 0，失败为非零。报告路径必须尚不存在，目录需已创建。检查会以手动方式配对，读取 `/sample` 和 `/sample?empty=1`，清理本次转发，不会强制关闭手机服务。结果中的 `ok` 表示握手与时钟通过，不能代替对电流、FPS、相机等功能的验收。

## 2　端口和监听方向

| 所在端与地址 | 协议及方向 | 作用 | 自研 APP 要做的事 |
|---|---|---|---|
| Windows 127.0.0.1:5037 | TCP，本机 adb 客户端到 adb server，默认值 | 枚举、shell、转发、无线调试管理 | 无需监听 |
| Windows 127.0.0.1:动态端口 | TCP，工作台到本机 ADB 转发 | `adb -s SERIAL forward tcp:0 tcp:39861` 返回的十进制端口，每次转发独立分配 | 无需监听。Windows 不固定为 39861 |
| **Android 127.0.0.1:39861** | **TCP，HTTP/1.1 GET，电脑经 ADB 到手机** | 必需的首次握手、传感器、回传、可选相机和原版私有激活 | **必须监听，严禁向所有网卡开放此口** |
| Android 的私网 IPv4:39862 | TCP，HTTP/1.1 GET，电脑直达手机 | monitor 的可选低延迟通道，仅 `/sample` 系列 | 可以完全省略。在 `ip` 填空串。启用时只绑定报告的本机地址，复用会话和重放缓存 |
| Android 系统无线调试的配对端口 | 系统分配，ADB pair，发现类型 `_adb-tls-pairing._tcp.` | 仅首次系统授权。六位码由 Android 设置弹窗生成 | 电脑端开发接入可以用已授权 USB，跳过此步 |
| Android 系统无线调试的连接端口 | 系统分配，ADB connect，发现类型 `_adb-tls-connect._tcp.` | 已配对设备的 ADB 传输 | 与配对端口分开，切网后可能改变。不要假定 5555 |
| 局域网 UDP 5353 | 系统 mDNS/DNS-SD | 系统无线调试服务发现，原版 SelfDiscovery 只接受本机服务 | 无需注册 PulseLab 服务，也无需开放额外 UDP 接口 |
| Android 127.0.0.1:动态端口 | TCP，原版 LocalCollector 到 SamplerChannel | 原版内部单连接通道 | 自研模式禁用，无需实现 |
| Windows 127.0.0.1:动态端口或 `--port` | HTTP，浏览器到桌面程序 | 本机工作台及自动化 API | 不对手机开放。与 ADB 和手机 HTTP 会话相互独立 |

USB 传输本身不需要手机 TCP 5555。ADB 授权、应用会话签名与手机自主配对是三件独立的事。电脑仍依赖 ADB 枚举、前台包名和正式采集，切换到 39862 不代表可以中断 ADB。若要拔线，先使无线 ADB 在线。系统端口可参阅 [Android ADB 文档](https://developer.android.com/tools/adb) 与 [mDNS 规范](https://www.rfc-editor.org/rfc/rfc6762)。

## 3　配对与生命周期

工作台每约 3 秒枚举设备，按设备身份归并 USB 和无线端点。对选中的在线设备执行下列步骤。仅示意参数，不要把真实令牌、配对码写入日志、剪贴板或报告。

```text
adb -s SERIAL shell pm path APPLICATION_ID
adb -s SERIAL shell am start -n APPLICATION_ID/.PairActivity --es token SESSION --es role monitor
adb -s SERIAL forward tcp:0 tcp:39861
GET http://127.0.0.1:FORWARDED_PORT/sample
adb -s SERIAL forward --remove tcp:FORWARDED_PORT
```

最后一行只在会话关闭、重配或握手失败后执行。电脑每次生成 32 随机字节的 64 位小写十六进制文本作为 `token`。`role` 取 `monitor` 或 `camera`。手动「重新握手」和命令行检查会附带 `--ez requested true`，自动发现不带。手机应拒绝无效或缺失的 token 与 role，用户主动停止后忽略自动唤起。新会话要关闭旧监听器、清空旧读数、作废旧令牌与旧重放缓存。不要把会话令牌持久化。

- Manifest 中 PairActivity 保护的是调用方，手机 APK 自己无需持有 DUMP。建议在 resumed Activity 中启动前台服务，服务不导出。示例采用 Android 8 起的前台通知和 [connectedDevice 服务要求](https://developer.android.com/develop/background-work/services/fgs/service-types)。手机首次接入建议解锁且前台打开自研 APP。
- 首次 `GET /sample` 经转发，最多 10 次，每次超时 1 秒，失败后间隔约 250 ms。双向签名通过且响应满足 v1 后握手成立。握手后监测模式可优先使用 39862，限 10/8、172.16/12、192.168/16 私网 IPv4。局域网请求超时 0.6 秒，失败回落 ADB 转发，超时 1.8 秒，通常 25 秒后重试局域网。相机和原版采样器票据仅经 ADB。
- 同一 ADB 端点上，重启服务后如需自动重握手，可实现 `APPLICATION_ID/.AgentService` 的 `dump()`。在用户已恢复监测、仍无会话时输出唯一一行 `PULSESTATS wants_preview=1 wire=0 online=0`。电脑失联时约每 6 秒检查一次。无需自动恢复可省略，使用「重新握手」。正常服务不得伪报重启状态。
- 当设备离线、转发移除或上位机关闭时，协议没有 `/disconnect`。手机提供显式停止和超时策略。最小样例需手动重新握手。

## 4　HTTP 报文与签名

只接受 ASCII 的 `GET /原始路径?原始查询串 HTTP/1.1`，以 CRLF 分行，空行结束。原版也接受 HTTP/1.0，头部总长上限 4096 字节，路径连查询串最多 180 字符。不要重排、转义或解析后再组装参与签名的路径。每个请求一个连接。

```text
K   = UTF8(收到的 64 个 token 文本字符)
N   = 16 个新的随机字节转换成 32 位小写十六进制文本
REQ = lowercase_hex(HMAC_SHA256(K, UTF8(request_target + "\n" + N)))
RES = lowercase_hex(HMAC_SHA256(K, UTF8(N) || 原始响应体字节))
```

`request_target` 从 `/` 开始，包含 `?` 和所有查询参数，排除协议、域名、端口、空格与 HTTP 版本。请求中间只有一个 LF 字节 0x0A。响应没有换行分隔符。密钥直接用 64 字节文本，禁止先把十六进制解码为 32 字节。`||` 表示字节拼接。

- 请求头 `X-Nonce: N`、`X-Signature: REQ`、`Connection: close`。拒绝同名头重复、签名错误与重复 nonce。原版两个端口共用会话中最近 8192 个已接受 nonce，恒定时间比较。无效认证返回 403，不能执行操作。
- 业务响应使用 HTTP 200、`X-Signature: RES`、`Content-Type: application/json; charset=utf-8`、`Content-Length` 按字节计、`Cache-Control: no-store`、`Connection: close`。签名后原样写入同一段 UTF-8 字节，避免二次序列化。上位机限制 800000 字节，拒绝非对象响应。业务失败也要签名，例如 `{"ok":false,"error":"电池尚未就绪"}`。
- HMAC 提供消息完整性与会话认证，39862 的 HTTP 正文可被网络观察。敏感场景建议只使用 39861。ADB 的 am start 命令参数也应视为敏感信息，勿输出真实命令到日志。
- [四组测试向量](../examples/android-peer/vectors.json)含公开的固定测试 token、nonce、请求签名、精确响应体和响应签名。可运行 `python examples/android-peer/vectors.py` 核对。生产环境不得复用这些固定值。

## 5　手机 HTTP 路由全集

| 路径 | 传输 | 语义 |
|---|---|---|
| `GET /sample` | 两种端口，camera 只经 ADB | 握手、心跳、读最新一包。不能用它清空回传显示或延长正式窗口 |
| `GET /sample?...` | 同上 | 接收桌面预览或正式回传，同时返回完整传感器 JSON。需支持 `empty=1` 和 `hold=0` |
| `GET /camera/start` | ADB，camera | 手机前台明确授权后开始取帧，成功回 `{"ok":true}` |
| `GET /frame` | ADB，camera | 读取并清空灰度帧队列，格式见第 8 节 |
| `GET /camera/stop` | ADB，camera | 停止本次相机，成功回 `{"ok":true}` |
| `GET /local/activate` | 仅原版经 ADB，monitor | 取手机内部采样通道票据。自研模式不会调用 |

未实现的业务路由一律返回签名后的失败对象。不存在 HTTP 登录、上传整段录屏、向电脑推送结果或自动控制游戏的手机路由。

### 最小响应与可选数据

自研模式每个 /sample 成功响应必须有 `ok=true`、整数 `protocol=1`、和握手匹配的字符串 `role`、非负的 64 位有符号整数 `elapsed_ms`。其他字段按能力提供。下面是合成的 3 W 放电示例。

```json
{
  "ok": true, "protocol": 1, "role": "monitor", "elapsed_ms": 21000,
  "ip": "", "wants_preview": true, "preview_ms": 1000,
  "local_capable": false, "local_enabled": false, "local_connected": false,
  "charging": false, "plugged": false, "battery_status": 3,
  "current_raw_ma": -750.0, "voltage_mv": 4000,
  "battery_pct": 70.0, "battery_c": 27.0
}
```

- 时间戳用本次实际采样的 `SystemClock.elapsedRealtime()` 毫秒值。缓存样本应保留原时间，勿按 HTTP 请求刷新时间。正式采集中同一时间戳保持超过 1.6 秒会被标为陈旧，跳过下位机合并。建议 1 Hz。缺测省略或传 JSON null，布尔字段用 true/false，数值不带单位与引号，禁用 NaN/Infinity。零值有明确物理含义时才上报。
- 原版历史接口可不含 `ok`。自研模式的 v1 校验更严格，请以此处示例为准。`ip` 建议始终提供。仅 ADB 为 `""`，启用 LAN 时为不带端口的本机私有 IPv4。手机根据 Wi-Fi 地址变化重绑 39862。两种传输都要传回完整字段。
- Ø 代表无法提供时应省略或置空。电脑对未知字段兼容忽略，不会自动添加自定义曲线。若自行扩展指标，需在电脑解析、存储和图表端同时定义单位及失效规则。

| JSON 键 | 单位、类型或来源 | 桌面使用方式 |
|---|---|---|
| `current_raw_ma`、`current_ma` | mA，有符号数，优先前者，后者为兼容后备 | 保留原始方向。仅当缺少 raw 键时回退，原始值未知可省略 raw 键 |
| `voltage_mv`、`battery_status` | mV、Android 电池状态整数，2 充电、3 放电 | 电脑合并供电状态并计算功率 |
| `charging`、`plugged`、`battery_simulated` | 布尔值。电源接入时 charging 为 true，未知为 Ø | 任一来源提示插电、充电或模拟电池时排除放电功率 |
| `battery_pct`、`battery_c`、`avg_current_ma` | %、°C、mA | 有效数值进入正式样本 |
| `charge_mah`、`capacity_mah`、`capacity_source`、`remaining_wh` | 剩余 mAh、实测满充 mAh、来源文本、Wh | 真实容量与剩余量分开，来源与满充值一起提供 |
| `available_mb`、`refresh_hz`、`thermal_status` | MiB、系统屏幕刷新率 Hz、热状态整数 | 合并到样本，刷新率不作 FPS 替代 |
| `rx_kbs`、`tx_kbs` | 整机接收和发送 KiB/s | 仅在 ADB 缺失时补入 |
| `light_lux`、`pressure_hpa`、`ambient_c`、`humidity_pct` | lx、hPa、°C、% | 有效数值合并 |
| `accel_ms2`、`gyro_rads`、`proximity_cm`、`magnetic_ut` | 合加速度 m/s²、角速度 rad/s、距离 cm、磁场 μT | 有效数值合并 |
| `wants_preview`、`preview_ms` | 真布尔值、整数 500 / 1000 / 2000 / 5000 | 请求空闲时由 PC 回传性能，默认间隔 1000 ms |
| `total_mb`、`cpu_mhz`、`power_w`、`current_inverted` | MiB、MHz、W、布尔值 | 仅监测与调试。正式功耗由电脑重算 |
| `fps`、`cpu`、`ft`、`low`、`gpu`、`appcpu`、`pss`、`brightness` | 见第 6 节 | 手机响应中的这些值不会覆盖电脑正式的图层与性能记录 |
| `local_capable`、`local_enabled`、`local_connected`、`local_empty`、`local_paused`、`desktop_held`、`local_message` | 原版采样器能力、许可、连接、缺测、暂停、正式接管、状态文字 | 自研模式不触发原版采样器。建议前三项 false，其他按实际省略 |
| `preview_source`、`preview_age_ms`、`preview_extra`、`preview_package`、`local_package`、`local_age_ms`、`desktop_age_ms` | 原版数据来源 none/local/desktop、年龄、补充字段与包名 | 仅需额外诊断时保留 |
| `layer_ok`、`sf_state`、`gpu_cached`、`gpu_age_ms`、`pss_age_ms`、`brightness_age_ms`、`basic_cpu_pct`、`basic_gpu_pct` | 图层有效性、来源状态、缓存与基础负载 | 原版诊断，自研上传电池无需实现 |

### 功率判定

Android [BatteryManager](https://developer.android.com/reference/android/os/BatteryManager) 瞬时电流为 μA，除以 1000 才是 HTTP 所需的 mA。ADB 与手机均确认未插电、状态符合放电、无模拟供电时，电脑可对部分 ROM 的正向放电原始电流反号。电脑复算要求 `charging=false`，原始数据未标记模拟或插电，状态不为充电，换算后电流 −30000 至 −0.01 mA，电压 2000 至 10000 mV。合格时 `power_w = −current_ma × voltage_mv / 1000000`。样例 −750 mA 与 4000 mV 得 3 W。不能只上报一个 `power_w`。

## 6　实现小窗所需的电脑下发协议

示例只在自身首页显示回传值。自研浮窗可消费同一条数据流。希望显示时将 `wants_preview` 设为 true，保持服务可响应并声明 `preview_ms`。应在浮窗可见期间维持请求，不能在首页 onPause 时无条件关闭浮窗预览。原版 PC 空闲时先读 /sample，再从 ADB 采样并回调带查询串的 /sample。相机、白屏、录制、回放等占用期间空闲预览会停。正式性能测试另走 1、2、3、5 秒间隔，即使未请求空闲预览，正式数据也可被下发。

```text
/sample?fps=59.25&cpu=28.00&ft=16.88&low=44.00&gpu=36.00&appcpu=9.25&pss=512.00&brightness=55.00&hold=2500&pkg=com.acme.offline
/sample?empty=1
/sample?hold=0
```

| 参数 | PC 内部字段 | 单位 | 原版手机取值上限 |
|---|---|---|---|
| fps | fps | 前台图层呈现 FPS | 999 |
| cpu | cpu_pct | 整机 CPU % | 100 |
| ft | frame_ms | 帧时间 ms | 9999 |
| low | low_1_fps | 1% Low FPS | 999 |
| gpu | gpu_pct | GPU 忙碌 % | 100 |
| appcpu | app_cpu_pct | 目标进程 CPU % | 100 |
| pss | app_mem_mb | 进程内存 MiB | 99999 |
| brightness | brightness_pct | 系统亮度比例 % | 100 |

- 回传指标按可用性省略，非负十进制，电脑通常保留两位小数。全部缺失时发 `empty=1`。`pkg` 可选，标识被测前台应用，与自研监测器的包名分开。路径空间不足时省略。换包即清旧帧率，缺失的 FPS 不能沿用前一应用的数据。有效 0 与未采到必须区分。
- 无 `hold` 为预览包。正式包的 `hold` 是有效期毫秒，取采样周期毫秒加 1500 并限制在 1800 至 6500。原版接受 1500 至 7000。正式窗口期间忽略普通预览，`hold=0` 表示结束，立即撤销该包。建议缓存到达单调时间，原版最长 7 秒，缓存 GPU 最长 2 秒，普通负载最长 2.5 秒。示例预览采用 3 秒过期，目标刷新 1 秒。
- **方向很重要。** APP 收到 `/sample?fps=...` 后更新 UI，仍返回传感器 JSON。只返回 `{"fps":60}` 不会让上位机记录这项 FPS。退出电脑或 ADB 失联后，回传不再更新。若要完全脱机观察其他应用，需另有手机端有效数据源。本协议不会授予跨应用采集权限。

## 7　屏幕功耗测试的独立组件

可选实现 `APPLICATION_ID/.WhiteActivity`，导出且受 DUMP 调用权限保护。此功能单独走 ADB，无需新增 HTTP 端口。缺少该组件时不能运行屏幕扫档，仍能进行普通采样。

```text
am start -W -n APPLICATION_ID/.WhiteActivity --ei level 50 --ei apl 25
dumpsys battery
dumpsys activity APPLICATION_ID/.WhiteActivity | grep 'PULSEWHITE level='
PULSEWHITE level=50 current=-750000 active=1 apl=25
am start -W -n APPLICATION_ID/.WhiteActivity --ei level -1
```

- `level` 取 1 到 100，设置当前窗口亮度为 level/100，−1 表示恢复并退出。旧全白流程省略 `apl`，默认 100。`apl` 取 0 到 100，表示全黑背景上居中白色区域的面积百分比，两轴各按 √(apl/100) 缩放并取整。整屏全黑与全白分别为 0 和 100。扫档前后各测同档全黑。
- `Activity.dump` 输出唯一标记行，字段顺序固定。这里的 `current` 单位是 **μA**。无效时用 Android 缺测哨兵 −2147483648，0 也不参与统计。上位机检查真实放电、档位、APL、焦点和活动状态。只有前台已绘制、有焦点、非分屏、未过期才返回 active=1。窗口失焦、手动点按、活动退出或每阶段超过 90 秒时恢复系统亮度。
- nit 手填、MK550T 的 Windows SDK、统计稳定性和曲线导出全在电脑端处理。电池侧整机差值没有亮度计或光谱仪意义上的直接光度校准能力。

## 8　第二台设备的光学复核

第二台设备以 `role=camera` 重新握手，其 /sample 也需返回 `role=camera` 与单调时间。仅在用户允许且应用前台时启动后置相机，按同一套 HMAC 应答。PC 约 0.4 秒拉取一次 /frame，失败后约 1 秒重试。注意 `/frame` 路径无 camera 前缀。

```json
{"ok":true,"width":64,"height":36,"dropped":0,"frames":[]}
```

有数据时，`frames` 按时间递增，每项 `t` 为相机单调时间戳毫秒，允许小数。`y` 为 64×36 个按行排列的灰度字节经标准 Base64 编码的字符串，解码后必须恰为 2304 字节。返回后清队列，原版最多保留 120 张，溢出计 `dropped`。无样本保持空数组。切后台撤销授权，原版 12 秒未收到有效电脑请求释放相机。光学画面变化率、系统呈现率和游戏原生渲染率须分开解释。

## 9　原版专用接口与开发分界

- 原版监测器在有需要时经 ADB 转发请求 `/local/activate`，超时 2 秒。成功返回 `port` 及一次会话的本地独立 `token`，分别为 1024 至 65535 的整数和 64 个小写十六进制字符。该票据与 HTTP 令牌不同。上位机先限制安装路径与包名，并将安装的 base.apk 与随附 APK 做 SHA-256 全文件比对。自研模式不会向自定义包发起此调用，也不会用额外权限启动其代码。
- 原版手机内部 SamplerChannel 在 127.0.0.1 的系统分配端口接收一个采样器。LocalAuth 用相互独立的 32 字节随机量和角色区分的 HMAC 双向验证。细节以 [LocalAuth.java](../android/src/io/pulselab/agent/LocalAuth.java) 为准。认证后命令与 JSON 按 LF 分行。`POLL 500` 等允许 500、1000、2000、5000 毫秒，`IDLE` 清基线并回复 `{}`，`STOP` 退出。单包上限 4096 字节，心跳新鲜度 9.5 秒。结果包含 `package`、`layer_ok`、`sf_state`、第 6 节读数及缓存年龄。CPU 有值不等于 FPS 有值，应按字段判断。
- 原版离线自测 `.MotionActivity --ei rate 0|30|60`、`PULSEMOTION` 和 `PULSEDIRECT` 用于诊断。无需在自研 APK 实现。原版 SelfWorker、SelfDiscovery、SelfIdentity、自配对界面和依赖同样不属于接入必需项。
- PC 的包列表、前台识别、硬件说明、图层时间戳、CPU 统计、截屏、触控录制和回放直接走授权的 ADB。画质比较、数据编辑、续航预测、场景报告属于桌面功能，不占用任何额外手机监听端口。
- 本机控制 API 为 `POST /api/<操作>`，限 Windows 回环地址，校验 Host、Origin 和独立的 `Authorization: Bearer ...`。与 Android 接入直接相关的操作有 `state`、`wireless`、`transport`、`pair`、`install`、`packages`、`foreground`、`hardware`、`start`、`stop`、`capture`、`camera`、`camera-stop`、`display-start`、`display-stop`、`display-data`、`display-meter`、`display-nit`、`record`、`record-stop`、`play`、`halt`。这些均由工作台自己调用，不能把浏览器密钥传给手机。`install` 在自研模式被拒绝。
- `PULSELAB_ADB` 可指定可信的 adb.exe 路径。自研联调包不捆绑平台工具。请使用本机 Android SDK 的 platform-tools。原程序运行时可能占用数据库和同一设备上的会话，同一时刻只让一个上位机对该手机握手。

## 10　上线前验收表

| 现象 | 核对重点 |
|---|---|
| 有 ADB 设备，无握手 | adb 状态必须为 device，确认选中的应用 ID、PairActivity 全名、DUMP 调用限制和 requested 标志 |
| 端口打不开 | 在原版中停止后台服务，确认仅有一个进程监听 127.0.0.1:39861，手机应在解锁状态并允许启动前台服务 |
| 签名失败 | 用固定向量先验 UTF-8 字节、密钥文本、LF、原始查询串和精确正文，再验重复 nonce 返回 403 |
| 握手成功，无功耗 | 检查 `power_inputs`、电流单位、插电与电池模拟状态、时间戳推进。供电状态下不以 USB 输入功率代替放电 |
| 有功耗，浮窗无帧率 | 先看是否发 `wants_preview=true`，再看是否收到带 fps 的查询串，最后查目标应用图层和数据过期状态。切勿以屏幕 Hz 补值 |
| 局域网可达但停止采集 | 保持一个在线的 ADB 端点。只实现 39862 无法完成 v1 初始握手 |
| 设备替换或重新签名 | 使用自有包名和签名，显式指定 `--android-agent`。每次重配使用新令牌，验证旧令牌失效，手动停止不应导致被动重启 |

联调实测针对模拟 ADB 转发和模拟 Android 电池环境，使用实际交付的 Windows EXE、Java 示例与真实签名代码。后续仍须用你的自签 APK 在目标系统验证安装、受保护 Activity、后台存活与浮窗权限。示例不包含实际浮窗、系统级采样、相机与白屏组件。
