# 第三方组件

[MIT](LICENSE) 适用于 PulseLab 自有代码。以下组件保留各自的版权、许可及重建要求。

| 组件 | 使用方式 | 许可与说明 |
| --- | --- | --- |
| libadb、spake2、Conscrypt、Bouncy Castle | Android 离线依赖，含许可、对应库源码和校验摘要 | [完整声明](licenses/android/NOTICE.md) · [替换依赖和重新签名](docs/安卓离线重建.md) |
| Python、PyInstaller | Windows 和 Mac 构建工具，未随源码分发解释器或打包器 | [CPython](licenses/CPython.txt) · [PyInstaller](licenses/PyInstaller.txt)，分发 EXE 时核对实际打包版本及运行库 |
| [pymobiledevice3](https://github.com/doronz88/pymobiledevice3) | 由用户按需安装到独立 iOS 环境，单独进程运行 | GPL-3.0-or-later，参见 [iOS 指南](docs/iOS无线采集.md)，未打入桌面程序 |
| ADB、Android SDK、R8、JDK、Windows 组件、MK550T 驱动与 MeterSDK | 由开发者自行取得，按原厂条款使用 | 本仓库只提供适配代码及构建步骤，未附这些工具或厂商 DLL |

发布自己构建的 APK 时请保留许可、可重新链接的材料及匹配源码。README、演示和测试中的机型或产品名称用于标识兼容对象，项目与相应厂商无隶属关系。
