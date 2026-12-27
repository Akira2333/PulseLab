# PulseLab Android 第三方软件声明

本应用包含 **spake2-android 2.2.1**。该库及在本应用中的使用受 [GNU LGPL 第 3 版](LGPL-3.0.txt) 约束，并附 [GNU GPL 第 3 版](GPL-3.0.txt)。Copyright (C) 2021 Muntashir Al-Islam。原生代码的其他权利人和许可见 [spake2-c-NOTICES.txt](spake2-c-NOTICES.txt)。

本仓库附有库源码、应用源码、依赖及构建脚本。接收者可修改库、将本应用与修改后的库重新组合或链接、安装并运行重新签名的版本，也可为调试这些修改而进行逆向工程。完整步骤见[安卓离线重建](../../docs/安卓离线重建.md)。这些说明不限制库许可赋予的其他权利。各库按各自许可提供，不附加保证。项目自有代码的 MIT 许可不替代第三方许可。

## 依赖清单

| 原始制品坐标 | 包内文件 | 许可与来源 |
| --- | --- | --- |
| com.github.MuntashirAkon:libadb-android:3.1.1 | [libadb.aar](../../android/deps/libadb.aar) | [上游标签](https://github.com/MuntashirAkon/libadb-android/tree/3.1.1)，采用 [Apache-2.0](Apache-2.0.txt) 选项，保留 MIT 和 BSD-3-Clause |
| com.github.MuntashirAkon.spake2-java:spake2-android:2.2.1 | [spake2.aar](../../android/deps/spake2.aar) | [上游标签](https://github.com/MuntashirAkon/spake2-java/tree/2.2.1)，[LGPL-3.0](LGPL-3.0.txt) |
| org.conscrypt:conscrypt-android:2.5.3 | [conscrypt.aar](../../android/deps/conscrypt.aar) | [上游标签](https://github.com/google/conscrypt/tree/2.5.3)，[Apache-2.0](conscrypt/LICENSE.txt) 及下列原生组件声明 |
| org.bouncycastle:bcprov-jdk15to18:1.81 | [bcprov.jar](../../android/deps/bcprov.jar) | [上游标签](https://github.com/bcgit/bc-java/tree/r1rv81)，[Bouncy Castle License](BouncyCastle-LICENSE.html) |

以上四项为构建脚本直接使用的未修改制品，SHA-256 见 [android/deps/checksums.txt](../../android/deps/checksums.txt)。随附两个上游 POM 与 libadb 的 sources JAR 供核查，不参与打包到 APK。上游 POM 所列的 AndroidX 注解在独立重建库时按其上游工程处理。

## 版权与源文件

- [libadb-android-3.1.1-source.zip](libadb-android-3.1.1-source.zip) 来自提交 `c849886ebc6d48e7b46d967e78a6bb65c90c3b74`。双许可见 [COPYING](libadb-COPYING.txt)。AdbConnection、AdbProtocol、AdbStream 的 Copyright 2013 Cameron Gutman 和 AdbAuthenticationFailedException 的 Copyright 2020 Sam Palmer 适用 [BSD-3-Clause](libadb-BSD-3-Clause.txt)。PRNGFixes 的 Copyright 2013 Google Inc. 适用 [MIT](libadb-MIT.txt)。AdbMdns 标明 Copyright 2020 南宫雪珊、Copyright 2022 Muntashir Al-Islam。
- [spake2-java-2.2.1-source.zip](spake2-java-2.2.1-source.zip) 来自提交 `7615ddd680b990e14513ebb66eac4cb0dbf82464`。完整保留上游文件，包含 [spake2-c](https://github.com/MuntashirAkon/spake2-c/tree/0d15933e5ba3e662cb01245a7ac0dc9fca3eac31) 固定子模块 `0d15933e5ba3e662cb01245a7ac0dc9fca3eac31`。原生文件包括 fiat-crypto、Google、Free Software Foundation 和 Muntashir Al-Islam 的许可声明。SHA-512 文件提供 LGPL 2.1 或更新版本的选项，此处采用第 3 版。两份上游工程所附 Gradle Wrapper 的许可见 [Apache-2.0](Apache-2.0.txt)。
- Conscrypt 的 Copyright 2016 The Android Open Source Project，见 [NOTICE](conscrypt/NOTICE.txt)、[Apache Harmony](conscrypt/licenses/LICENSE.harmony.txt) 和 [Netty](conscrypt/licenses/LICENSE.netty.txt)。随附 [BoringSSL 许可](conscrypt/licenses/LICENSE.boringssl.txt) 对应制品内 `org/conscrypt/conscrypt.properties` 标明的[提交](https://github.com/google/boringssl/tree/49f0329110a1d93a5febc2bceceedc655d995420)。
- Bouncy Castle 的 Copyright (c) 2000-2023 The Legion of the Bouncy Castle Inc.，详见[原文](BouncyCastle-LICENSE.html)。

## Conscrypt 所含原生库声明

This product includes software developed by the OpenSSL Project for use in the OpenSSL Toolkit (http://www.openssl.org/)

This product includes cryptographic software written by Eric Young (eay@cryptsoft.com)

This product includes software written by Tim Hudson (tjh@cryptsoft.com)

## 源码归档 SHA-256

```text
8cdb9b909991ab96da211b293175357345c9d727a22221f36b8d573da7bb1de8  libadb-android-3.1.1-source.zip
b264089ea2ae60511987d1d5616c5cc9ae26d97bbb0d3858ea610fbc4b9c862b  spake2-java-2.2.1-source.zip
```

分发 APK 时请一并提供本声明、许可、匹配版本的完整对应源代码和重建材料。若使用修改版库再分发，请同步更新相应源码、变更说明、许可与摘要。
