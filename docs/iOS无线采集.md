# iPhone 与 iPad 免安装采集

PulseLab 在 **macOS 和 Windows 上运行采集组件**，手机无需安装 App 或 IPA。通过 Apple 已授权的设备服务，桌面端可以记录 iPhone 或 iPad 的整屏 Core Animation 帧率、可用的电池读数，并和 Android 会话在同一测试库复盘。两个系统的帧率统计范围不同。请先阅读下方指标说明，再决定哪些项目适合对比。

| 测试目的 | 建议连接 | 需要留意 |
| --- | --- | --- |
| 首次接入、观察整屏帧率 | USB 数据线 | 保持手机解锁。USB 模式不计算放电功率，即使诊断返回“未接电源” |
| 观察整屏帧率和整机放电趋势 | Wi-Fi | 提前启用 Wi-Fi 同步，断开所有外接供电，等待数次电池更新 |
| 和 Android 对照 | 任一模式 | 可同时记录一台 iOS 设备和 Android 设备。请人工对齐同一测试场景，区分整屏与应用图层 |

本功能处于实验阶段。已完成离线协议验证、模拟双机采集与工程往返，尚无 iPhone 或 iPad 真机测量结果。手机是否报告各项数据取决于系统版本、权限和设备服务。

## 在电脑上安装可选组件

准备 64 位 Python 3.12 和完整解压目录。首次安装需要访问 PyPI。脚本使用独立环境安装固定版本 [pymobiledevice3 11.84.0](https://pypi.org/project/pymobiledevice3/11.84.0/)。安装和离线自检均不执行设备发现、配对或映像挂载。

### macOS

在包含 `tools` 的发布目录或源码根目录打开终端。第一条命令安装，第二条检查现有安装。运行环境位于 `~/Library/Application Support/PulseLab/ios-venv`。找不到 `python3.12` 时可先将 `PULSELAB_PYTHON` 指向 Python 3.12 解释器。

~~~bash
bash tools/ios_setup.sh
bash tools/ios_setup.sh --check
~~~

### Windows

电脑需安装 Apple Devices。在包含 `tools` 的目录打开 PowerShell。环境位于该目录的 `build\ios-venv`。若未注册 `py -3.12`，安装时可通过 `-PythonPath` 指定解释器的绝对路径。

~~~powershell
.\tools\ios_setup.ps1
.\tools\ios_setup.ps1 -CheckOnly
~~~

两个平台均可将环境变量 `PULSELAB_IOS_PYTHON` 设置为可信且已安装同版本依赖的独立解释器绝对路径。设置需对启动工作台的进程生效。桌面主进程无需导入 Apple 设备库。自检成功只表示 Python 环境可用。

## 连接与采集

1. 用 USB 数据线连接设备，保持解锁。macOS 在访达、Windows 在 Apple Devices 中选中目标设备，并在电脑和手机确认信任。使用自己认可的电脑。PulseLab 仅尝试已配对的设备。
2. 要记录整屏帧率，需要 iOS/iPadOS 17.4 或更高版本、[开发者模式](https://developer.apple.com/documentation/xcode/enabling-developer-mode-on-a-device) 和可用的匹配开发者映像。首次启用设备开发服务可能需要兼容的 Mac 与 Xcode。电池诊断会单独尝试。
3. 在「设备管理 → iPhone 与 iPad」选择「USB 有线」，点击「查找设备」。从已信任设备中选择机型，多台同型号设备可通过匿名标识末四位区分。填写场景名，保持数据线连接，点击「开始整屏采集」。
4. 要测放电功耗，请先停止 USB 会话。按 [Mac 访达](https://support.apple.com/zh-cn/guide/mac-help/mchlada1d602/mac) 或 [Windows Apple Devices](https://support.apple.com/zh-cn/guide/devices-windows/mchl388b22c3/windows) 的说明启用通过 Wi-Fi 显示此设备并应用。电脑与手机应处于同一可信局域网。拔掉数据线，移除 MagSafe 等无线充电器，保持手机解锁。在工作台选择「Wi-Fi 无线」，重新查找后开始采集。
5. 如需同时测试 Android，可在工作台选择 Android 设备与应用并启动另一场会话。在两台设备进行相同操作，记录同一场景的起止时间。两个会话分别计时，开始时间可能不同。
6. 在实时监测或设备管理页停止采集。回到「测试记录」选择两条记录后对比。必要时先在区间分析中剪去启动页、锁屏和系统通知等干扰时段。可保留完整工程，并导出汇总、逐点 CSV 或离线报告。

## 怎样解读结果

| 指标 | 采集与显示规则 | 不适用的结论 |
| --- | --- | --- |
| 整屏 FPS | 通过 [Graphics.fps()](https://github.com/doronz88/pymobiledevice3/blob/v11.84.0/pymobiledevice3/services/dvt/instruments/graphics.py) 读取 Core Animation 整屏统计，约每秒更新一次。略过首个不完整周期，保留真实的零值。同一报文只进一个显示周期。 | 无应用身份、游戏原生帧率、逐帧时间戳、1% Low、P99 帧时间和插帧结论。 |
| 电池功率 | 仅在 Wi-Fi 模式下通过 [DiagnosticsService](https://github.com/doronz88/pymobiledevice3/blob/v11.84.0/pymobiledevice3/services/diagnostics.py) 查询 IOPMPowerSource。明确未充电、未接外电、新鲜的负电流和有效电压同时成立，才计算 `W = −mA × mV / 1,000,000`。 | 低频读数不足以描述功率尖峰、每帧能耗和应用独占功耗，不参与混合续航预测。 |
| 电量和温度 | 电量显示设备报告的百分比，温度按电池诊断更新。设备报告的满充容量只供参考。 | 电池温度不能代替外壳温度。没有容量或温度时不猜值。 |

首次电池时间戳仅作基准。后续 `UpdateTime` 变化且与接收间隔一致时，才可能得到有效功率。轮询周期约一秒，电池实际更新可能相隔几十秒。只有一个可信功率点时可以看到该点，但平均功率保持空白。可持续记录数分钟，在同一场景重复测量，检查实际覆盖的放电时长。

统计使用相邻有效功率端点的梯形积分，分母仅为覆盖时长。端点之间要求供电状态持续明确、主机采样无超过 3 秒的断点，设备与主机间隔均大于 0 且不超过 65 秒，两者差值不超过 2.5 秒和设备间隔 20% 中的较大值。这些数值是软件的保守过滤参数，尚未经过实机标定。剪辑只允许拼接和撤销，不跨接缝积分，不允许模拟补点。设备不提供更新时间、方向不明、仅返回无符号大整数、时间回拨、外接电源和过期读数均保留缺测。

## 故障排查与数据边界

- **USB 未发现。** 检查数据线能否传输数据、设备是否解锁、电脑的访达或 Apple Devices 是否能正常识别和信任。离线模式禁用设备发现。USB 只枚举 [usbmuxd 有线记录](https://github.com/doronz88/pymobiledevice3/blob/v11.84.0/pymobiledevice3/usbmux.py)，不会选用同名无线入口。
- **Wi-Fi 未发现。** 确认 USB 信任和 Wi-Fi 显示已完成，所在网络支持 Bonjour 发现和设备互访。检查本地网络权限及防火墙。必要时重新连接 USB，在访达或 Apple Devices 中核对 Wi-Fi 设置。
- **电池有数据，帧率为空。** 核对开发者服务、系统版本与映像。工具分别建立电池和图形连接，尝试[用户态开发者隧道](https://github.com/doronz88/pymobiledevice3/blob/v11.84.0/pymobiledevice3/remote/userspace_tunnel.py)。Wi-Fi 模式可尝试该设备已有的 RemotePairing 记录。不会自动切换连接方式、自动配对或选择另一台设备。整屏静止时设备确实报告的 0 FPS 会保留。
- **帧率有数据，功率为空。** USB 模式固定不统计放电功率。Wi-Fi 下移除所有充电器，等待系统电池更新。缺少可信字段时保持缺测。实际精度需要用校准过的外部电池端仪器验证。
- **某个通道暂时不可用。** 存活的通道继续记录，已退出的单个通道最多重试三次。两个通道均中断时会结束本轮采集，重新查找设备再开始。
- **切到其他应用或锁屏。** 系统界面也会计入整屏统计。iOS 会话中的 `is_foreground` 仅代表本周期有整屏或电池响应。`fps_scope=screen` 和 Android 应用图层的 `fps_scope=foreground` 区分统计范围，跨平台比较应分别描述观察到的趋势。
- **隐私。** 工程保存机型、系统版本、连接方式、匿名标识与测量数据。同一设备的匿名标识可关联重复测量。手机自定义名称、UDID 明文、网络地址、配对记录与原始注册表不写入工程。分享前请检查手工填写的场景名和导入素材。

## API 和开发验证

本机 POST 接口沿用 [CLI 鉴权](CLI.md)。扫描与采集以异步方式运行，一次只能进行一个 iOS 任务。离线模式拒绝这些操作。

| 操作 | 请求 | 响应与限制 |
| --- | --- | --- |
| `/api/ios-scan` | `{"transport":"usb"}` 或 `{"transport":"wifi"}` | 返回扫描状态。旧客户端省略连接方式时默认 Wi-Fi。轮询 `/api/state`，等待 `ios.busy=false` 后读取 `ios.devices` 和 `ios.error` |
| `/api/ios-start` | `{"device":"ios-0123456789abcdef","name":"滑动 A","transport":"usb"}` | 返回会话编号。替换为上次扫描到的设备标识。连接方式可省略，提供时必须与上次扫描一致 |
| `/api/ios-stop` | `{"id":7}` | 指定当前 iOS 会话编号。停止后等待 `ios.busy=false`，再导出或开始下一场 |

`pulselab/ios.py` 管理独立进程、身份校验、两通道有效性及超时。`tools/ios_worker.py` 只向主进程发送有大小上限的逐行 JSON。采样点保留 `ios_sample=1`、`ios_power_epoch`、`link`、参考时钟和接收时间。`pulselab/ios_energy.py` 提供统一积分口径。报告中的 `ios_screen=true` 表示整屏会话，`ios_transport` 表示连接方式。

在源码根目录使用 Python 3.12 执行离线回归。测试不会连接实际手机。

~~~sh
python -B -X utf8 -m unittest discover -s tests -p "test_ios*.py"
python -B -X utf8 -m unittest discover -s tests -p "test_cross_platform.py"
~~~

真机验收仍需核对 USB 和 Wi-Fi 设备发现、同机身份、拔线重连、开发者服务被拒绝时的降级、静止与动态帧率、不同系统的电池更新时间和实际功率偏差。离线样例不能用于评价任何真实机型。
