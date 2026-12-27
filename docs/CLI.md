# 用脚本或 AI 控制 PulseLab

Windows 的 `PulseLab-CLI.exe` 和 macOS 的 `./PulseLab-CLI` 与工作台共用本机 API。源码开发时将命令前缀换成 `python -X utf8 cli.py`。使用 `--help` 查看所有子命令。全局选项 `--port` 放在子命令前，默认端口为 39870。

## 两分钟验证离线工作流

在解压后的 Windows 目录中打开 PowerShell，复制以下命令。示例使用临时测试库，显式创建三条合成记录并导出汇总。关闭服务后，汇总文件仍在临时目录。新建测试库默认没有记录。

~~~powershell
$cli = (Resolve-Path .\PulseLab-CLI.exe).Path
$env:PULSELAB_TOKEN = [guid]::NewGuid().ToString("N") + [guid]::NewGuid().ToString("N")
$homeDir = Join-Path $env:TEMP ("PulseLab-" + [guid]::NewGuid().ToString("N"))
$proc = Start-Process -FilePath $cli -ArgumentList @("serve","--offline","--home",('"' + $homeDir + '"')) -WindowStyle Hidden -PassThru
try {
    for ($i=0; $i -lt 15; $i++) {
        if ($proc.HasExited) { throw "服务启动失败，请检查端口" }
        $answer = & $cli list | ConvertFrom-Json
        if ($answer.ok) { break }
        Start-Sleep -Milliseconds 300
    }
    if (!$answer.ok) { throw "本机服务未就绪" }
    $result = & $cli examples | ConvertFrom-Json
    if (!$result.ok) { throw $result.error }
    $ids = $result.data
    & $cli list --demo
    & $cli report $ids[0]
    & $cli export @ids --format summary --out (Join-Path $homeDir "summary.zip")
} finally {
    if (!$proc.HasExited) { & $cli exit }
    Remove-Item Env:PULSELAB_TOKEN
}
~~~

服务只监听本机回环地址。`serve` 持续运行并在标准输出首行打印 URL。CLI 客户端与服务端进程需要同一份 `PULSELAB_TOKEN`，使用至少 32 个不含空白的可打印 ASCII 字符。每次运行生成新令牌并通过进程环境传递，避免写入仓库、命令行参数和日志。双击桌面程序时会生成独立的浏览器会话。请先退出占用同一数据目录的实例，或指定新的 `--home`。

## 连接真机

1. 将可信 Android SDK 的 `adb.exe` 加入 PATH 或指定 `PULSELAB_ADB`，从 `adb devices -l` 选择已授权的序列号。解锁设备并让目标应用保持前台。
2. 复用上面的启动方式，将 `"--offline"` 换成 `"--serial",$serial`。有多台手机时明确指定设备。沿用上面的环境和端口，等待服务就绪后执行下列命令。将示例包名替换成目标值。

~~~powershell
& $cli devices
& $cli foreground --serial $serial
& $cli start --serial $serial --name "滑动复测 A" --package com.example.reader --duration 60 --interval 1
& $cli state
~~~

3. 通过 `state` 核对会话编号和采集状态。下例假设编号为 7。`--duration 0` 表示手动停止，手动停止时需同时匹配设备和编号。默认关闭自动截图，明确需要画面时使用 `--screenshots`。

| 场景 | 子命令与参数 |
| --- | --- |
| 采样、字段和标记 | `points 7 --after -1`、`schema`、`mark 7 --time 5 --label 开始滑动 --revision 0` |
| 停止及复盘 | `stop --serial DEVICE --id 7`、`list --model MODEL`、`report 7 --start 5 --end 50` |
| 仪表校准 | `calibrate 7 reference.csv --offset 2.25`，按[校准说明](功率计校准.md)准备同位置放电参考数据 |
| 批量导出 | `export 7 8 --format csv --out samples.zip`，格式可选 `summary`、`csv`、`html`、`project` |
| 单次工程备份与读回 | `export 7 --format project --out backup.pulselab`、`import backup.pulselab` |
| 删除 | `delete 7 8 --confirm`，演示库需额外给出 `--demo`，一批最多 100 条。删除不可撤销 |
| 扩展操作 | `call 操作名` 从标准输入读取 UTF-8 JSON 对象，参见[扩展接口](扩展接口.md)。导入、批量导出、删除须用专门命令 |
| 结束服务 | `exit` |

## iOS 采集与混合对比

完成 [iOS 组件安装](iOS无线采集.md) 和 USB 信任后，在 macOS 解压目录的终端执行下列命令。Windows 使用前文 PowerShell 的启动流程并移除 `--offline`。开启多设备发现会枚举已授权的 Android 设备，限制安卓范围可给 `serve` 增加 `--serial DEVICE`。`--port 0 serve` 可自动选端口，需从首次输出的本地 URL 中取出端口并传给每次调用。

~~~bash
export PULSELAB_TOKEN="$(openssl rand -hex 32)"
./PulseLab-CLI serve &
# 等待打印本机 URL 后，再执行其余命令
./PulseLab-CLI ios-scan --transport usb
./PulseLab-CLI ios-status
~~~

扫描异步完成。等 `data.busy=false`，核对 `data.error` 与 `data.devices`，将下面的 DEVICE_KEY 替换成选定条目的 `id`。切换成 Wi-Fi 后先用 `ios-scan --transport wifi` 重新查找。启动返回本次记录的整数编号，停止必须提供同一编号。下例用编号 12 和另一条已结束的 Android 记录 11 演示。

~~~bash
./PulseLab-CLI ios-start --transport usb --device DEVICE_KEY --name "场景 A"
./PulseLab-CLI ios-status
./PulseLab-CLI points 12 --after -1
./PulseLab-CLI ios-stop --id 12
# 等 ios-status 显示 busy=false，确认两端已结束后再对比
./PulseLab-CLI compare 11 12 --start 5 --end 30
./PulseLab-CLI export 11 12 --format summary --out comparison.zip
./PulseLab-CLI exit
unset PULSELAB_TOKEN
~~~

`compare` 接受同库中 2–4 条已结束的记录，读取一次 SQLite 快照。可选起止秒数按各自测试起点计算。`runs` 保留输入顺序，`mixed_scope=true` 时不能直接比较应用渲染高低。`fps_scope=screen` 表示 iOS 整屏，`foreground` 表示 Android 前台图层。`ios_transport` 区分 USB、Wi-Fi。`seconds` 表示有效放电时长，`start` 与 `end` 表示命中的编辑后时间范围。缺失值以 `null` 返回。`ios-status` 提供 iOS 设备列表，`devices` 沿用 Android 列表。

### 进程资源与帧时间

普通采集可以加 `--bundle-id com.example.game --target-fps 120 --fps-floor 90`。手工打开这个应用。目标和低帧阈值必须为整数。读取 `data.runs` 或 `list` 的 `revision`，在服务运行期间执行以下操作。示例假设编号 12 的当前修订是 0，已采完且未剪辑。需要传入来自同一场景的[真实逐帧 CSV](帧率与资源对比.md)。

~~~bash
./PulseLab-CLI list
./PulseLab-CLI ios-frames-import 12 frames.csv --offset 2.25 --revision 0
./PulseLab-CLI report 12 --start 5 --end 30
./PulseLab-CLI compare 11 12 --start 5 --end 30
./PulseLab-CLI ios-frames-export 12 --out aligned.csv
./PulseLab-CLI export 12 --format project --out with-frames.pulselab
# 可选，仅移除附件，先核对导入返回的 revision
./PulseLab-CLI ios-frames-remove 12 --revision 1 --confirm
~~~

`sample_low_1_fps` 是采样窗统计。`low_1_fps` 和 `low_01_fps` 分别要求 100 和 1000 个帧间隔。`frame_source` 可为 `sf`、`external` 或空。iOS 区间报告的顶层 `frame_peaks` 按帧时长降序返回最多五个外部帧的 `start`、`end`（秒）和 `ms`。`frame_present_fps` 使用外部完整间隔数除以其覆盖秒数。`fps` 始终保留对应平台原始统计范围。缺测项不填 0。

## 参考场景与 Perfetto

以下命令直接使用指定的 ADB 设备或本地文件，可独立于 `serve` 运行。基准需要已安装本版 APK，会占用手机前台。跟踪会记录系统其他图层，原始文件需妥善保管。

~~~powershell
.\PulseLab-CLI.exe benchmark --serial $serial --seconds 5 --rounds 2
.\PulseLab-CLI.exe trace --serial $serial --package com.example.reader --seconds 8 --out test.pftrace
.\PulseLab-CLI.exe trace-summary test.pftrace --package com.example.reader
~~~

- `benchmark` 先让同一个测试页运动 4 秒，再按静止、30、60 FPS 依次复位并采样。每档指定 4–60 秒，另有选层和基线开销，可重复 1–10 轮。分别输出目标、页面绘制、系统呈现、原始读数和通过状态。判定条件见[版本验收](验收-0.12.md)。
- `trace` 需设备提供 `android.surfaceflinger.frametimeline` 数据源。采样 1–120 秒，16 MiB 环形缓冲。`trace-summary` 接受不超过 32 MiB 的原始未压缩跟踪。依据 [FrameTimeline](https://perfetto.dev/docs/data-sources/frametimeline) 和 [AOSP 事件定义](https://github.com/google/perfetto/blob/main/protos/third_party/android/frameworks/native/tracing/frameworks_native_trace_packet.proto)，按匹配包名的图层统计实际 SurfaceFrame 起始事件、迟到、丢弃和两类截止时间错过。事件数不能直接当作呈现帧数。`matched=false` 表示未匹配到图层，不能推导为零掉帧。

## 自动化约定

除 `serve`、帮助和版本查询外，命令按 UTF-8 输出一个 JSON 对象。成功示例为 `{"ok":true,"version":"0.14.0","data":[]}`。运行时错误返回 `{"ok":false,"error":"…"}` 和退出码 1。参数错误退出码 2，诊断在标准错误。基准执行完成但未达标时也返回 1，此时 `ok=true` 且 `data.passed=false`。文件输出拒绝覆盖已有路径。

AI 客户端应先读取状态，绑定允许的设备、包名与操作范围。仅把所需字段传给模型。采样缺失时保留 `null`。启动、停止或导入超时后先复查状态，避免重复执行。导出、安装、删除和涉及他人屏幕的操作要尊重操作者授权，令牌本身具有本机工作台的控制权限。
