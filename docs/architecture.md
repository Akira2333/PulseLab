# 模块开发指南

[回到首页](../README.md) · [API 与字段](扩展接口.md) · [自研手机协议](Android上位机接口-v1.md)

## 从哪里开始

~~~mermaid
flowchart LR
    A[Android / ADB] --> B[Bridge + Sampler]
    I[iOS worker] --> L[Lab]
    B --> L
    L --> S[Session]
    S --> P[Processors]
    P --> DB[(SQLite)]
    DB --> R[Timeline + Reports]
    UI[Browser / CLI] <--> API[Loopback API]
    API <--> L
    R --> API
~~~

桌面工作台在本机启动 HTTP 服务，通过显式路由控制会话。采集、持久化与报告读取各有独立入口。iOS、屏幕扫档和光学相机有各自的采样周期，不能直接套用 Android 前台采样的时间基准。图中只展示主要路径。

| 贡献方向 | 主要文件 | 最小回归 |
| --- | --- | --- |
| 新计算指标 | [extensions.py](../pulselab/extensions.py) 与 [可运行样例](../examples/frame_budget.py) | [空值、边界与冲突](../tests/test_frame_budget.py) |
| 新手机端或传感器 | [独立 Agent](../examples/android-peer/README.md)、[bridge.py](../pulselab/bridge.py)、[peer_check.py](../pulselab/peer_check.py) | [握手](../tests/test_peer_check.py) · [外部 App 隔离](../tests/test_external_agent.py) |
| 系统采集与放电 | [metrics.py](../pulselab/metrics.py)、[analysis.py](../pulselab/analysis.py) | [计数器](../tests/test_metrics.py) · [放电方向](../tests/test_discharge.py) |
| 屏幕功耗和亮度计 | [panel.py](../pulselab/panel.py)、[meter.py](../pulselab/meter.py)、[panel.js](../web/panel.js) | [黑场与稳态](../tests/test_panel_review.py) · [仪器模拟](../tests/test_meter.py) |
| 画质比较 | [局部特征](../web/quality-metrics.js)、[证据判断](../web/quality-verdict.js) | [合成对照](../tools/quality_metrics.cjs) · [判读回归](../tools/quality_verdict.cjs) |
| 录制与回放 | [gestures.py](../pulselab/gestures.py)、[命令行客户端](../tools/run_scenario.py) | [脚本校验](../tests/test_scenario.py) · [手势](../tests/test_gestures.py) |
| 编辑、数据交换与展示 | [timeline.py](../pulselab/timeline.py)、[projects.py](../pulselab/projects.py)、[studio.js](../web/studio.js) | [时间轴重放](../tests/test_projects_timeline.py) · [工程往返](../tests/test_project_review.py) |
| 帧率分析 | [窗口统计](../pulselab/sampling.py)、[逐帧时间轴](../pulselab/presentations.py)、[工作台](../web/performance.js) | [附件与本地 API](../tests/test_presentations.py) · [跨平台](../tests/test_cross_platform.py) |
| iOS 实验适配 | [ios.py](../pulselab/ios.py)、[独立进程](../tools/ios_worker.py) | [采样](../tests/test_ios.py) · [模拟设备](../tests/test_ios_worker.py) |

## macOS 与跨平台采集

- [Mac 原生窗口](../macos/PulseLab.swift) 使用 AppKit 和 WKWebView。每次启动生成会话令牌，通过子进程环境传给应用包内的 CLI。服务在 IPv4 回环地址选择空闲端口，窗口只加载该源。用户关闭窗口或进程失去父管道时，服务停止采集并结束。导入导出使用系统文件对话框，[Vision](../macos/OCR.swift) 通过标准输入接收单张已校验 PNG。
- [host.py](../pulselab/host.py) 统一主机名、数据目录、应用包根目录与 ADB 路径。Finder 启动时独立搜索用户 SDK 和常见 Homebrew 目录。Mac 打包版从包内读取个人设备采集脚本，独立 Python 环境位于用户应用支持目录。
- [iOS 适配层](../pulselab/ios.py) 在用户查找设备后启动独立工作进程。通过 USB 或 Wi-Fi 选择已信任的设备，电池、图形和[系统及目标资源](../tools/ios_metrics.py)分通道处理。[功率积分](../pulselab/ios_energy.py) 和 [Android 采样](../pulselab/sampling.py) 分开处理，双方共用记录、报告和工程。
- [多机对比](../web/compare.js) 可同时显示已结束和实时记录。命令行 `compare` 从一次数据库快照读取已结束记录。两者保留采集范围和 USB 功率缺测。跨机时间对齐依据各自测试相对秒数。
- 详见 [构建与安装](macOS.md)、[iOS 连接](iOS无线采集.md)、[跨平台验收](验收-0.14.md)。两种 Mac 架构分别编译，不依赖跨架构模拟。

## 0.12 的数据路径

1. [采样调度](../pulselab/lab.py)按设备建立会话。Android 的 [metrics](../pulselab/metrics.py) 合并一次 ADB 查询，[surface](../pulselab/surface.py) 识别当前 Activity、候选图层、时间基线和环形记录。切换图层会重建基线。自动截图每会话最多一个在途任务，保存实际截图时间和不确定度，停止时等待收尾。
2. [sampling](../pulselab/sampling.py) 对齐帧数、采样窗口和放电端点。[analysis](../pulselab/analysis.py) 汇总可用值，[insights](../pulselab/insights.py) 处理选区，[calibration](../pulselab/calibration.py) 单独计算参考仪表误差。缺测、静止与外接供电分别处理。详见[采集说明](采集说明.md)。
3. [store](../pulselab/store.py) 保存本地 SQLite 会话，旧库原位补充字段。[demos](../pulselab/demos.py) 只在用户主动请求时创建演示数据。[records](../pulselab/records.py) 统一复盘、校准和批处理。删除在单个事务内校验全批编号、完成状态与来源。批量导出固定一次数据库读快照，报告使用当前编辑结果，完整工程包含原始样本。
4. [测试记录](../web/records.js) 管理筛选、排序、翻页、跨页勾选和确认弹窗。[图表](../web/charts.js)、[续航](../web/forecast.js)、[仪表对照](../web/calibration.js) 与工作台外壳分开。浏览器和 [CLI](../cli.py) 共用路由，直接 ADB [基准](../pulselab/benchmark.py) 和 [Perfetto](../pulselab/trace.py) 独立运行。
5. [移动端](../android/README.md) 由 AgentService 管理服务生命周期，LocalCollector 读取本机数据，LiveReadings 决定有效读数，OverlayPolicy、OverlayControls、Overlay 和 MonitorNotice 分别负责显示策略、设置、窗口和通知。iOS 工作进程仍为独立可选环境，整屏口径与 Android 应用图层分开。

## 用十分钟新增一条计算指标

1. 执行 `python -m examples.frame_budget`。样例以有效的前台 FPS 计算平均帧间隔相对 60 FPS 帧预算的偏差。30 FPS 时约为 +16.667 ms，后台和缺测点为空。这个值不能用来还原逐帧延迟。
2. 将样例中的类复制到 `pulselab/extensions.py` 或独立的包内模块，显式导入后把类加入 `PROCESSORS`。使用新字段名，声明展示名、单位、小数位。每个会话创建自己的实例。
3. 执行 `python -m unittest discover -s tests -p test_frame_budget.py`。另补你的指标特有的测试。字段不能覆盖原始读数，异常写入 `processor_errors`。处理器同步运行，避免在其中执行网络或磁盘操作。
4. 重启源码版，新会话中检查 `POST /api/schema` 的 `metrics`。旧数据不会自动回填。若指标依赖模拟点，明确选择重算、置空或排除，并测试工程重新导入。
5. 新增前端脚本时，在 [desktop.py](../desktop.py) 的 `FILES` 表显式登记，在 [index.html](../web/index.html) 引入。保持无设备、权限拒绝、旧数据缺字段时的页面可用，提供空态和错误提示。

## 提交前验证

在 Windows 仓库根目录，使用 Python 3.12、JDK 17 和 Node.js 24。以下步骤无需设备、真实测试项目或登录凭据。设置 `JAVA_HOME` 后可以执行桥接测试。

~~~powershell
python -B tools/check_source.py
python -B -X utf8 -m unittest discover -s tests
python -B examples/android-peer/vectors.py
.\android\build.ps1 -TestsOnly -BridgePython (Get-Command python).Source
node tools/quality_metrics.cjs
node tools/quality_verdict.cjs
node tools/quality_review.cjs
~~~

[持续集成](../.github/workflows/ci.yml) 还会构建并离线检查 Windows EXE。源码检出默认缺少 APK，相关测试会跳过。需要 Android 完整验收时，按[离线重建](安卓离线重建.md)生成 APK，再把 `PULSELAB_SELF_APK` 设为目标文件的绝对路径后复跑。真机验收请单独记录系统版本、应用状态、外接供电、采样周期、缺失指标和对照方法。

## 生成便携包

在已检出的发布提交中完成上面的回归和两端构建，核对版本、APK 签名、Windows 架构以及第三方声明。运行下列命令。归档器从 dist 取两个固定名称的 EXE 和一个 APK，仅随附跟踪中的说明文件、许可材料、iOS 采集脚本和 Metal 示例。产物写入 dist/release。发布时同时提供同一标签的完整源代码和依赖，供替换库和重新构建。

~~~powershell
python -B tools/check_source.py
python -B tools/check_desktop.py
python -B tools/check_cli.py
python -B tools/package_release.py
~~~

## 版本与兼容性

- 开发期间在 [更新记录](../CHANGELOG.md) 记录用户可见变更。版本发布时同步更新 [VERSION](../VERSION) 和 Android 清单版本，并说明升级路径与未验证的设备范围。
- 保持协议 v1 与旧工程可读性。字段语义、单位或签名字节发生不兼容变化时，设计版本协商与旧版回归。不要默默把未知值替换成零。
- 发布包从已核验的提交生成。`tools/check_source.py` 核对已跟踪文件、相对链接和归档摘要。人工复查依然必要，特别是测试夹具、截图和示例密钥。
