# iOS 无线采集（Windows 实验功能）

**使用范围**　用一台已信任此电脑的 iPhone 或 iPad，采集整屏 Core Animation 帧率与电池端低频放电趋势。两个通道独立工作。设备、iOS 版本、开发者服务和权限都会影响可用数据。当前完成了 Windows 离线验证，尚无 iPhone 或 iPad 的实机验收结果。

## 准备采集组件

1. 使用完整 Windows 便携版或源码目录。只复制 PulseLab.exe 会缺少采集脚本。电脑需有 64 位 Python 3.12、Apple Devices，首次安装组件需连接 PyPI。
2. 在包含 `tools` 的目录打开 PowerShell，运行下方安装命令。安装程序在本目录的 `build\ios-venv` 创建独立环境，固定使用 [pymobiledevice3 11.84.0](https://pypi.org/project/pymobiledevice3/11.84.0/)。安装不会修改 Android 运行环境，也不会执行设备发现、配对、挂载映像或驱动安装。

```powershell
.\tools\ios_setup.ps1
```

如果 Python 启动器没有注册 3.12，可用 `-PythonPath` 指定本机实际的 64 位 Python 3.12 可执行文件。如果已装好，可单独检查依赖和模块导入。

```powershell
.\tools\ios_setup.ps1 -CheckOnly
```

此电脑的工作目录已准备独立采集环境。其他电脑解压后需重新安装，虚拟环境不随压缩包分发。环境变量 `PULSELAB_IOS_PYTHON` 可指定另一个已经安装同版本依赖的解释器绝对路径。主程序在用户点击查找或开始采集时才启动独立进程。

## 真机步骤

1. 首次用 USB 连接，解锁并在手机确认信任。按照 [Apple Devices 的 Wi-Fi 同步说明](https://support.apple.com/zh-cn/guide/devices-windows/mchl388b22c3/windows)，勾选通过 Wi-Fi 显示此设备并应用。
2. 整屏帧率路径目前限定 iOS/iPadOS 17.4 或更高版本，并需要 [开发者模式](https://developer.apple.com/documentation/xcode/enabling-developer-mode-on-a-device) 和可用的匹配开发者映像。首次准备开发者服务可能需要使用兼容的 Mac 与 Xcode。只在 Apple Devices 中看到设备不能证明图形服务可用。电池诊断独立尝试。
3. 电脑与手机连接同一可信局域网。允许 Bonjour 发现和设备互访。拔掉线缆、移除 MagSafe 等无线充电器，保持手机解锁，打开待测应用。
4. 在“设备管理 → iOS 无线采集”点击“查找设备”。选择机型，填写场景名，点击“开始整屏采集”。多个同型号设备可通过列表尾部四位匿名标识区分。每次仅启动一个 iOS 会话，可与 Android 会话并行。
5. 在实时监测或设备管理页停止。区间分析默认展示整屏 FPS、功率估算、电量和电池温度，可切换通道。工程文件保存原始样本和剪辑历史，报告可输出 HTML、PNG 或区间数据。网络断开会结束会话，重新查找后开始新会话。

## 怎样解读结果

| 指标 | 采集与显示规则 | 不适用的结论 |
| --- | --- | --- |
| 整屏 FPS | 通过 [Graphics.fps()](https://github.com/doronz88/pymobiledevice3/blob/v11.84.0/pymobiledevice3/services/dvt/instruments/graphics.py) 读取 Core Animation 整屏统计，约每秒更新一次。略过首个不完整周期，保留真实的零值。同一报文只进一个显示周期。 | 无应用身份、游戏原生帧率、逐帧时间戳、1% Low、P99 帧时间和插帧结论。 |
| 电池功率 | 通过 [DiagnosticsService](https://github.com/doronz88/pymobiledevice3/blob/v11.84.0/pymobiledevice3/services/diagnostics.py) 查询 IOPMPowerSource。明确未充电、未接外电、新鲜的负电流和有效电压同时成立，才计算 `W = −mA × mV / 1,000,000`。 | 低频读数不足以描述功率尖峰、每帧能耗和应用独占功耗，不参与混合续航预测。 |
| 电量和温度 | 电量显示设备报告的百分比，温度按电池诊断更新。设备报告的满充容量只供参考。 | 电池温度不能代替外壳温度。没有容量或温度时不猜值。 |

首次电池时间戳仅作基准。后续 `UpdateTime` 变化且与接收间隔一致时，才可能得到有效功率。轮询周期约一秒，电池实际更新可能相隔几十秒。只有一个可信功率点时可以看到该点，但平均功率保持空白。可持续记录数分钟，在同一场景重复测量，检查实际覆盖的放电时长。

统计使用相邻有效功率端点的梯形积分，分母仅为覆盖时长。端点之间要求供电状态持续明确、主机采样无超过 3 秒的断点，设备与主机间隔均大于 0 且不超过 65 秒，两者差值不超过 2.5 秒和设备间隔 20% 中的较大值。这些数值是软件的保守过滤参数，尚未经过实机标定。剪辑只允许拼接和撤销，不跨接缝积分，不允许模拟补点。设备不提供更新时间、方向不明、仅返回无符号大整数、时间回拨、外接电源和过期读数均保留缺测。

## 故障排查与数据边界

- **未发现设备。** 核对 Apple Devices 中的信任关系、Wi-Fi 显示、手机解锁状态、局域网隔离以及防火墙。离线模式会禁用查找和采集。
- **有电池数据但无 FPS。** 检查 iOS 版本、开发者服务与匹配映像。工具通过 [无线配对记录](https://github.com/doronz88/pymobiledevice3/blob/v11.84.0/docs/guides/network-stacks.md) 发现设备，再尝试 [用户态开发者隧道](https://github.com/doronz88/pymobiledevice3/blob/v11.84.0/docs/guides/ios17-tunnels.md)。尝试已有的 RemotePairing 记录时同样核对设备身份。不会自动切换到 USB、自动配对或连接另一台设备。
- **有 FPS 但功率常为空。** 等待多次系统电池更新，移除充电器。如果缺字段或时间戳不可靠，本工具无法在该设备上提供可信瓦数。真实功率精度需另用经过校准的电池端参考仪器复核。
- **切到其他应用或锁屏。** 系统界面也会计入整屏统计，需人工标记或剪去干扰时段。会话中的 `is_foreground` 在 iOS 下仅代表本周期有整屏或电池响应。
- **隐私。** 工程保存机型、系统版本、设备匿名标识和测量数据。相同设备的匿名标识可关联重复测量。手机自定义名称、UDID 明文、网络地址、配对记录与原始注册表不写入工程。测试名称和手工导入素材由使用者自行确认。

## 开发与验收

- `tools/ios_worker.py` 仅在独立 Python 环境运行。其输出是有长度上限的逐行 JSON。主程序不导入 Apple 设备库。
- `pulselab/ios.py` 管理设备查找、会话、两通道有效性、超时和断开。样本用 `ios_sample=1` 及 `ios_power_epoch` 标识，单独保留接收时间、设备电池更新时间和更新间隔。
- `pulselab/ios_energy.py` 统一处理有效时间及能量。区间、工程、HTML 和海报复用同一统计口径。结果中 `ios_screen=true` 表示整屏会话。
- `web/ios.js` 负责设备管理卡片。接口为 `ios-scan`、`ios-start`、`ios-stop`，采集状态在 `state.ios` 中提供。

第一条命令需要已安装可选的 iOS 环境。第二条使用离线测试数据。

```powershell
.\tools\ios_setup.ps1 -CheckOnly
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_ios*.py"
```

实机验收仍需逐项核对无 USB 时的发现、身份与重连，开发者服务拒绝时的降级，静止与动态画面的 FPS 响应，充放电切换及不同 iOS 版本电池更新间隔。离线演示数值不得作为任何真实机型的测量结果。
