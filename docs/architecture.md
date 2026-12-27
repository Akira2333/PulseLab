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
| iOS 实验适配 | [ios.py](../pulselab/ios.py)、[独立进程](../tools/ios_worker.py) | [采样](../tests/test_ios.py) · [模拟设备](../tests/test_ios_worker.py) |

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

## 版本与兼容性

- 开发期间在 [更新记录](../CHANGELOG.md) 记录用户可见变更。版本发布时同步更新 [VERSION](../VERSION) 和 Android 清单版本，并说明升级路径与未验证的设备范围。
- 保持协议 v1 与旧工程可读性。字段语义、单位或签名字节发生不兼容变化时，设计版本协商与旧版回归。不要默默把未知值替换成零。
- 发布包从已核验的提交生成。`tools/check_source.py` 核对已跟踪文件、相对链接和归档摘要。人工复查依然必要，特别是测试夹具、截图和示例密钥。
