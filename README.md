![PulseLab · Mobile Performance and Power](docs/assets/cover.svg)

[![CI](https://github.com/Akira2333/PulseLab/actions/workflows/ci.yml/badge.svg)](https://github.com/Akira2333/PulseLab/actions/workflows/ci.yml)
[![macOS](https://github.com/Akira2333/PulseLab/actions/workflows/macos.yml/badge.svg)](https://github.com/Akira2333/PulseLab/actions/workflows/macos.yml)
[![License MIT](https://img.shields.io/badge/license-MIT-55d9ae)](LICENSE)
[English](README.en.md) · [下载应用和源码](https://github.com/Akira2333/PulseLab/releases) · [开发指南](docs/architecture.md) · [接入自研 App](docs/Android上位机接口-v1.md) · [更新记录](CHANGELOG.md)

# PulseLab

在 Mac 或 Windows 上采集 Android 应用图层帧率、整机放电功率和硬件状态，接入无需安装 App 的 iPhone 或 iPad，把多台设备的测量曲线按测试起点对齐。数据保存在本机。

[下载 0.14.0](https://github.com/Akira2333/PulseLab/releases/tag/v0.14.0) · [记录与自动化](docs/CLI.md) · [Mac 安装](docs/macOS.md) · [iPhone 与 iPad](docs/iOS无线采集.md) · [验收范围](docs/验收-0.14.md)

| 想完成的测试 | 入口与结果 |
| --- | --- |
| 帧率和整机能耗 | [采集说明](docs/采集说明.md) · 记录前台状态、帧时间、CPU/GPU 可读项、电池与温度，复查掉帧与能效 |
| 屏幕功耗曲线 | [黑场与多档 APL](docs/APL分档与同亮度对比.md) · 手填 nit 或用 [MK550T](docs/MK550T.md) 采光，比较同亮度下的整机功率与黑场差值 |
| 画质一致性与光学复核 | [画质指标](docs/画质指标.md) · 比较同场景局部细节，结合截图前后视频和第二台设备的光学证据复查异常 |
| 场景续航与回放 | [场景自动化](docs/场景自动化.md) · 录制、回放、批量执行，按实测负载组合和电池容量估算续航 |
| 编辑、导出与复现 | [工程文件](docs/工程文件.md) · 框选、平移拼接或模拟补点，支持撤销、重做、工程往返、报告图与离线 HTML |
| iOS 免安装采集（实验） | [USB 或 Wi-Fi](docs/iOS无线采集.md) · 整屏帧率、电池、整机负载和指定进程资源，支持与 Android 同时采集，尚待真机验收 |
| 卡顿复查 | [采样窗与逐帧分析](docs/帧率与资源对比.md) · 1% Low、0.1% Low、P95/P99、最慢帧定位与 [Metal 时间戳示例](examples/apple-presentations/README.md) |

## 选择上位机

| 系统 | 下载 | 使用 |
| --- | --- | --- |
| macOS · Apple 芯片 | [arm64](https://github.com/Akira2333/PulseLab/releases/download/v0.14.0/PulseLab-0.14.0-macos-arm64.zip) | 解压后打开 `PulseLab.app`，详见 [Mac 安装](docs/macOS.md) |
| macOS · Intel | [x86_64](https://github.com/Akira2333/PulseLab/releases/download/v0.14.0/PulseLab-0.14.0-macos-x86_64.zip) | 包含原生窗口、离线 OCR 和 CLI |
| Windows x64 | [便携版](https://github.com/Akira2333/PulseLab/releases/download/v0.14.0/PulseLab-0.14.0-windows-x64.zip) | 解压后运行 `PulseLab.exe`，内含 CLI 和 Android APK |

Mac 版使用本地临时签名，未经 Apple 公证。Windows 桌面程序未做代码签名。下载后请核对 `SHA256SUMS.txt`。升级前退出已有实例并备份数据目录。

## 一起测 Android 和 iPhone

1. 配好 Android SDK Platform-Tools，授权 ADB 并选定安卓目标应用。Android 伴随端可[单独下载](https://github.com/Akira2333/PulseLab/releases/download/v0.14.0/PulseLab-0.14.0-android.apk)。
2. iPhone 不用安装 App。在电脑上按 [iOS 说明](docs/iOS无线采集.md) 安装可选采集组件，用 USB 连接并在 Finder 或 Apple Devices 与手机两端确认信任。进入「设备管理」，选择 USB 或 Wi-Fi 后查找设备。
3. 分别开始两端采集。在「多机对比」中勾选两条记录查看实时趋势。也能在「测试记录」中对比已结束的会话、回看或导出。停止某台设备不会停止另一台。
4. iOS 记录整屏 Core Animation，Android 记录前台图层。跨平台趋势用于复查同场景的波动，不能直接当作游戏原生帧率排名。iOS 的 FPS 依赖开发者服务。USB 采集时放电功耗留空，测电池趋势请改用 Wi-Fi 并断开供电。

5. 在「目标应用与帧率阈值」中填入 Bundle ID 可以尝试读取 iOS 目标 CPU、RSS、物理内存占用、磁盘和网络。支持范围依设备和系统而异。目标应用需自行打开，整屏 FPS 的范围不变。
6. 有 100 个有效采样窗后，自动显示最低 1% 窗口的平均 FPS。需要逐帧 1% Low 时，Android 使用实际图层间隔，iOS 可在「区间分析」导入同场景的呈现时间 CSV。详情见[统计口径与来源](docs/帧率与资源对比.md)。

## Windows 和 Android 首次使用

1. 下载 [Windows x64 压缩包](https://github.com/Akira2333/PulseLab/releases/download/v0.14.0/PulseLab-0.14.0-windows-x64.zip)，解压到可写目录，双击 `PulseLab.exe`。程序在 Edge 或 Chrome 打开本地工作台。只想看已有数据时，可以运行 `.\PulseLab.exe --offline`。Windows 程序未做代码签名，可用发布页的 `SHA256SUMS.txt` 核对文件。
2. 安装同目录的 `PulseLab.apk` 或[单独下载 Android 版](https://github.com/Akira2333/PulseLab/releases/download/v0.14.0/PulseLab-0.14.0-android.apk)。使用开发签名，只有相同签名的版本可以直接覆盖安装。安装 Android SDK Platform-Tools，按下文配置 ADB。多机连接可用 `.\PulseLab.exe --android-serial DEVICE` 指定一台。
3. 打开[手机端](android/README.md)，按提示启用本机采样或连接桌面。授权悬浮窗后可拖动、精简、隐藏并在主界面恢复，不透明度范围为 25%–100%。读数为空时检查前台图层和采样来源。
4. 在「新建测试」选择设备和目标应用。完成后进入「测试记录」，按名称、机型、包名、编号或时间筛选。点一条复盘，勾选 2–4 条对比。跨页最多选择 100 条，支持汇总 CSV、逐点 CSV、离线 HTML 或完整工程批量导出。删除前先备份完整工程，确认后不可撤销。
5. 新库默认空白。旧库中带演示标记的记录归入「演示库」，不会自动删除或混入测试库。想体验工作台时可以手动生成示例。清空演示库后重启不会重建。已有库升级前建议先关闭程序并备份数据目录。

使用脚本或 AI 调用时，参见 [CLI 指南](docs/CLI.md)。外部仪表对照见[功率计校准](docs/功率计校准.md)。

## 从源码运行

使用 Windows x64、Python 3.12 和 Edge 或 Chrome。在源码根目录打开 PowerShell。桌面核心只依赖 Python 标准库，离线模式关闭设备发现。

~~~powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe desktop.py --offline
~~~

连接 Android 时，先安装 Android SDK Platform-Tools，将 `adb` 加入 PATH 或设置 `PULSELAB_ADB` 指向本机可信的 adb.exe。关闭离线实例，再运行以下命令。指定设备可将自动发现限制在一台手机上。

~~~powershell
adb devices -l
.\.venv\Scripts\python.exe desktop.py --android-serial "替换为目标行第一列"
~~~

USB 调试可用于首次接入。测整机放电功耗时，先确认无线 ADB 已在线，改用无线标识启动并断开所有外部供电。默认数据目录为 `%LOCALAPPDATA%\PulseLab`。`--home` 可指定独立目录。原始工程可能包含应用名、图层、截图和隐藏区间，分享前请检查内容。

## 自己写手机端

从[最小 Android 工程](examples/android-peer/README.md)开始。用自己的包名和签名，先实现手机回环端口 `39861`、配对入口和签名采样。局域网端口 `39862` 可选。端口方向、请求字节、字段单位及超时处理见[协议 v1](docs/Android上位机接口-v1.md)。

~~~powershell
.\.venv\Scripts\python.exe examples\android-peer\vectors.py
.\.venv\Scripts\python.exe desktop.py --android-agent io.pulselab.example --android-serial "替换为设备标识"
~~~

第一条命令只验证四组固定签名样例。第二条需要已安装的示例 App 和已授权的设备。自研模式禁用桌面自动安装和原版私有采样器启动。构建桌面 EXE 后也可使用 [connect.ps1](examples/android-peer/connect.ps1) 先验收握手，再打开工作台。

## 构建与验证

~~~powershell
# Windows → dist\PulseLab.exe 和 dist\PulseLab-CLI.exe
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\tools\build_windows.ps1
.\.venv\Scripts\python.exe tools\check_desktop.py
.\.venv\Scripts\python.exe tools\check_cli.py

# Android → dist\PulseLab.apk，需按下方指南准备 JDK、SDK 和 D8
.\android\build.ps1 -BridgePython .\.venv\Scripts\python.exe
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests
~~~

[Android 构建与签名](docs/安卓离线重建.md) · [浮窗和本机配对](android/README.md) · [无设备开发与 CI](docs/architecture.md) · [第三方组件](THIRD_PARTY_NOTICES.md)

## 代码地图

| 目录 | 修改入口 |
| --- | --- |
| [desktop.py](desktop.py) · [pulselab/](pulselab/) | 本机 API、设备发现、会话、采集、分析、存储和导出 |
| [android/](android/README.md) | 传感器、签名服务、浮窗、相机、屏幕图案和可选本机采样器 |
| [web/](web/) | 桌面界面、图表、质量判读和报告设计，无前端打包步骤 |
| [examples/](examples/) | [派生指标](examples/frame_budget.py)、[独立手机端](examples/android-peer/README.md)、[手势场景](examples/scroll.json) |
| [tools/](tools/) · [tests/](tests/) | 独立工作进程、构建与离线回归 |
| [docs/](docs/) · [licenses/](licenses/) | [模块边界](docs/architecture.md)、[扩展接口](docs/扩展接口.md)、指标口径、重建材料和原始许可 |

## 如何解读结果

- **刷新率、当前页面绘制速率与跨应用呈现 FPS 是三种读数。** 跨应用采样依赖系统调试权限和可读图层。不同系统的首次配对、重启与后台恢复仍需验证，缺测不能用屏幕 Hz 代替。
- 电池端数值覆盖整机负载。黑场差值用于估算相同条件下显示内容带来的增量，包含系统与温度波动。模拟补点会影响编辑后统计，请保留来源标记。
- 画质变化、插帧及帧率不一致是复核线索。画面错位、静止内容、相机曝光、动态分辨率都可能影响结论。合成回归不能推算真机误判率。

欢迎按[贡献指南](CONTRIBUTING.md)提交独立模块和可复现样例。漏洞处理见[安全说明](SECURITY.md)。自有代码采用 [MIT](LICENSE)，第三方依赖保留[各自许可](THIRD_PARTY_NOTICES.md)。
