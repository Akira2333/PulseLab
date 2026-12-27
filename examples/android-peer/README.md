# PulseLab 自研手机端联调样例

这个 Android 8.0+ 示例只接受一台电脑通过已授权 ADB 发起的监测会话。它按签名请求读取真实电池数据，可在首页显示电脑回传的 FPS。它不申请相机、悬浮窗或无障碍权限，不启动本机高级采样器，不监听局域网地址。无线连接依赖持续在线的无线 ADB。

## 先跑通一台设备

1. 安装自己构建并签名的示例 APK。打开“PulseLab 联调样例”，确认显示“等待电脑配对”。若同机安装了完整版，先在完整版中停止监测。两个应用共用回环端口 39861。
2. 解锁手机，在系统中授权 USB 调试或完成无线调试连接。用 `adb devices -l` 找到目标行，状态应为 `device`。把下面的设备标识改成该行第一列，包含无线连接的端口。关闭其他正在配对该手机的桌面实例。
3. 在支持 `--android-agent` 的桌面程序目录运行以下 PowerShell 命令。首次建议只执行联调检查，避免与实时监测同时争用会话。检查会主动发起一次手动配对，并新建报告文件。

```powershell
$serial = "替换成目标设备标识"
$report = Join-Path (Get-Location) ("peer-" + [guid]::NewGuid() + ".json")
Start-Process -FilePath ".\PulseLab.exe" -ArgumentList @("--android-agent", "io.pulselab.example", "--android-serial", $serial, "--check-agent", ('"' + $report + '"')) -Wait -WindowStyle Hidden
Get-Content -Encoding UTF8 -LiteralPath $report
```

4. 检查报告中的 `ok`、`signed`、`query_supported` 和 `clock_advanced` 应为真。`power_inputs` 逐项说明是否读到电池数据。通过握手不保证机型开放电流读数。检查结束会撤销电脑的 ADB 转发，手机服务仍可由用户停止。
5. 启动实时桌面界面，选择同一设备。手机上勾选“仅在此页面显示电脑回传 FPS”。有有效电脑读数时才会显示数值。没有样本时显示缺测，超过 3 秒没有新值显示已过期。离开页面即关闭预览并清空读数。

```powershell
.\PulseLab.exe --android-agent io.pulselab.example --android-serial $serial
```

6. 结束测试时在手机首页或通知点“停止”。这会释放监听端口，阻止自动重连。要重新使用，可在手机允许下次配对，或在电脑明确发起手动配对。每次重新配对会替换旧会话。卸载前无需更改无线调试、屏幕或电池设置。

## 接到自己的 Android 工程

本目录提供最小应用源码、Manifest、构建与联调脚本、协议测试向量。用独立 Android 应用模块，设置 `minSdk 26`、`compileSdk 34` 或更高，示例使用 `targetSdk 34`。在 Android Studio 中选择空白模块并启用 Java 8 或更高语言级别。

1. 将本目录 `src/io/` 下的 4 个示例类加入模块 `src/main/java/io/`，保留各自的 Java 包。把 Manifest 中的权限、活动、服务和应用属性合入模块清单。使用现代 Android Gradle Plugin 时移除源清单的 `package` 和 `uses-sdk`，在模块 Gradle 中配置命名空间、应用 ID 和 SDK。避免同时声明两个启动入口。
2. 直接引用同一版本 PulseLab 源树的 `android/src/io/pulselab/agent/Wire.java` 和 `Telemetry.java`。前者负责请求与响应签名及重复请求过滤，后者统一电流单位与符号。不要把整个正式手机应用的源码加入模块。在打开 Android Studio 或启动 Gradle 前，将 `PULSELAB_ROOT` 环境变量设为包含 `android` 和 `examples` 的 PulseLab 源码根目录。也可在用户级 `gradle.properties` 中定义 `pulseLabRoot`。下面的 Groovy 片段放入应用模块的 `build.gradle`，每次构建只同步这两个共享文件到生成目录。

```groovy
def pulseRoot = file(providers.gradleProperty('pulseLabRoot')
    .orElse(providers.environmentVariable('PULSELAB_ROOT')).get())
def peerShared = layout.buildDirectory.dir('generated/pulsePeer/java')
def syncPeerShared = tasks.register('syncPeerShared', Sync) {
    from(new File(pulseRoot, 'android/src')) {
        include 'io/pulselab/agent/Wire.java', 'io/pulselab/agent/Telemetry.java'
    }
    into(peerShared)
}
android {
    namespace 'io.pulselab.example'
    compileSdk 34
    defaultConfig {
        applicationId 'io.pulselab.example'
        minSdk 26
        targetSdk 34
    }
    sourceSets.main.java.srcDir(peerShared)
}
tasks.named('preBuild').configure { dependsOn(syncPeerShared) }
```

3. 使用自有包名时，保持 `applicationId`、`namespace` 与 `MainActivity`、`PairActivity`、`AgentService` 的 Java 包一致，并同步更新示例中的 STOP 动作名与电脑参数。电脑按 `<applicationId>/.PairActivity` 寻址，注意调试构建的包名后缀。保留 `BatteryPeer` 的 Java 包 `io.pulselab.agent`，它与两个共享类使用包内访问，不需要安装正式版。
4. 保留 `PairActivity` 上的 `android.permission.DUMP` 组件保护及服务的 `exported=false`。普通启动页不能接收配对密钥。示例由已授权 shell 唤起前台 Activity，随后启动 `connectedDevice` 前台服务。Android 14 的[前台服务类型要求](https://developer.android.com/develop/background-work/services/fgs/service-types)由清单中的对应服务权限及 `CHANGE_NETWORK_STATE` 满足。样例不会主动修改网络。Android 13+ 可选择[允许通知](https://developer.android.com/develop/ui/views/notifications/notification-permission)，未授权时仍可从首页停止。

## 数据与协议边界

- 桌面程序生成临时密钥，经已授权的 ADB shell 将 `role=monitor` 和 `token` 传给受保护的配对 Activity。只有明确的手动请求带 `requested=true`。请勿将密钥写入日志、配置文件或联调报告。服务只在 `127.0.0.1:39861` 接受 ADB 转发，配对不创建公共 HTTP 入口。
- 仅接受签名的 `GET /sample` 和 `GET /sample?...`。协议版本为整数 1，`ok=true`、`role=monitor`、`ip=""`、`elapsed_ms` 为本次读取时的开机单调毫秒数。相机、图像和本机激活请求均拒绝。签名覆盖完整请求路径，包括原始查询串。自定义指标请在 `BatteryPeer.readBattery` 附近增加采集逻辑，电脑端也需显式接收对应字段。
- `charging` 为真表示检测到外部供电或充电状态。只有明确未插电且状态为放电时才报告假。`current_raw_ma` 保留电量计方向，`current_ma` 为修正后的毫安值，`current_inverted` 标注是否修正。电流来自 [BatteryManager](https://developer.android.com/reference/android/os/BatteryManager#BATTERY_PROPERTY_CURRENT_NOW)，电池电压、电量、温度和状态来自系统最近一次电池广播。
- 仅在明确放电且电压、电流有效时按 `-current_ma × voltage_mv / 1,000,000` 计算电池侧整机瓦数。缺失或不可信字段省略。测放电功耗请断开供电并继续使用无线 ADB。此处没有独立测量应用、屏幕或 GPU 的功耗。
- `wants_preview` 默认关闭，开启后建议每 1000 毫秒回传一次。手机只展示查询串中有效的 `fps`，不会把它写回电池报告。仅查看手机首页时，电脑选择的前台目标可能已变更，读数应结合电脑上的目标应用核对。

## 本地快速检查

在源码仓库根目录运行。首条依赖 SDK 34、Build Tools 34.0.0 和 JDK 17。先设置 `ANDROID_HOME` 或 `ANDROID_SDK_ROOT`，并设置 `JAVA_HOME`，也可给脚本传入 `-Sdk` 和 `-Jdk`。生成的 `examples/android-peer/build/PulseLab-example-unsigned.apk` 只做对齐检查，不读取你的签名或安装到手机。正式安装请使用自己的应用签名。第二条仅用 Python 标准库核对四组公开测试向量，其中的示例密钥仅供离线测试。第三条需要已授权、已装自研包的单台设备，请替换示例设备标识。脚本优先使用 `dist/PulseLab.exe`，也可传 `-Exe` 指定程序路径。去掉 `-Open` 只执行联调检查。

```powershell
.\examples\android-peer\build-sample.ps1
python .\examples\android-peer\vectors.py
.\examples\android-peer\connect.ps1 -Package io.pulselab.example -Serial '目标设备标识' -Open
```

[完整端口与字段契约](../../docs/Android上位机接口-v1.md)
