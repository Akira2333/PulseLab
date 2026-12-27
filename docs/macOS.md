# PulseLab for macOS

## 安装与首测

1. 在「关于本机」查看处理器。Apple 芯片下载 `macos-arm64.zip` 结尾的包，Intel 下载 `macos-x86_64.zip` 结尾的包。最低部署目标 macOS 13，构建和自动测试环境为 macOS 15。请先核对发布页 SHA-256。
2. 解压并保留完整目录。双击 `PulseLab.app`。这是原生 AppKit 窗口，使用系统 WebKit 展示工作台。桌面本身无需安装 Python。每个用户的记录存放在 `~/Library/Application Support/PulseLab`。窗口关闭时会请求保存并停止采集。
3. 本版只做本地签名，没有 Apple Developer ID 签名及公证。系统可能拦截首次启动。仅在你信任来源并核验文件后，按 [Apple 的说明](https://support.apple.com/zh-cn/102445) 在系统设置中处理该应用，或从源码构建。无需关闭全局安全功能。
4. 连接 Android 时安装 [SDK Platform-Tools](https://developer.android.com/tools/releases/platform-tools)。程序会搜索 Android Studio 默认路径 `~/Library/Android/sdk/platform-tools/adb`、Homebrew 目录和 PATH，也可将 adb 的绝对路径单独写到 `~/Library/Application Support/PulseLab/adb-path.txt`。手机上可使用发布页的 Android APK。要让工作台代为安装，把同版文件命名为 `PulseLab.apk` 并放入上述数据目录。没有手机端也能用授权 ADB 读取系统开放的数据。
5. 连接 iPhone 或 iPad 时，先用 USB 在 Finder 和手机上完成信任。无需安装 iOS App。可选采集组件需要 64 位 Python 3.12 和网络。打开终端进入解压目录，运行以下命令。只检查安装情况可用第二条。

~~~bash
bash tools/ios_setup.sh
bash tools/ios_setup.sh --check
~~~

在「设备管理」选择 USB 或 Wi-Fi，查找并选择自己的设备。FPS 还依赖系统开发者服务、开发者模式和兼容映像。USB 接线时放电功率留空。测放电趋势时在 Finder 开启通过 Wi-Fi 显示、保持同一局域网、断开所有外部供电后重新查找。详情参见 [iOS 说明](https://github.com/Akira2333/PulseLab/blob/main/docs/iOS无线采集.md)。

## 跨平台对比

分别启动一组 Android 测试和一组 iOS 测试，使用相同场景和时长，再到测试记录中勾选两条进行对比。可以同时运行 Android 与一台 iOS，也可以分开测试后导入完整工程。曲线以各自测试起点对齐，起点之间没有硬件时钟同步。Android 的前台图层 FPS 和 iOS 整屏合成 FPS 适合检查趋势，无法直接作为同一游戏的渲染性能排名。iOS 的免安装通道没有逐帧间隔。若有同场独立采集的真实帧时间，可在「区间分析」绑定 CSV。详见[统计与资源对比](帧率与资源对比.md)和[自研应用 Metal 示例](../examples/apple-presentations/README.md)。

Mac 使用 Vision 离线识别温度文字。请核对识别结果。MK550T 的原厂 Windows SDK 仅在 Windows 上使用，Mac 可手填亮度。

## 脚本与构建

- 解压目录中运行 `./PulseLab-CLI --help`，或运行 `./PulseLab.app/Contents/MacOS/PulseLab-CLI --help`。Windows CLI 和 Mac CLI 参数一致。浏览器、原生窗口和脚本服务不能同时占用同一数据目录。
- 从源码构建时安装 Xcode 命令行工具和对应架构的 Python 3.12，在仓库根目录执行下列命令。输出 ZIP 位于 `dist`。构建会检查代码签名、真实应用窗口、离线启动、授权、命令行、导入和导出。

~~~bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-build.txt
PULSELAB_PYTHON="$PWD/.venv/bin/python" bash tools/build_macos.sh
~~~

[源代码](https://github.com/Akira2333/PulseLab) · [CLI](https://github.com/Akira2333/PulseLab/blob/main/docs/CLI.md) · [许可](https://github.com/Akira2333/PulseLab/blob/main/THIRD_PARTY_NOTICES.md)
