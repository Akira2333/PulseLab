![PulseLab](docs/assets/cover.svg)

# PulseLab

[中文主页](README.md) · [Downloads](https://github.com/Akira2333/PulseLab/releases) · [Android wire protocol](docs/Android上位机接口-v1.md) · [Contributing](CONTRIBUTING.md)

PulseLab is a local macOS and Windows workbench for inspecting mobile frame presentation, whole-device discharge power and hardware telemetry. It pairs with an optional Android app over authorized ADB. The desktop UI and detailed technical manuals are in Chinese.

## Run version 0.14.0

On macOS, choose the Apple Silicon or Intel [release archive](https://github.com/Akira2333/PulseLab/releases/tag/v0.14.0). Extract the folder and open `PulseLab.app`. The AppKit window embeds WebKit, a local service and the CLI. These builds use ad hoc signing and have not been notarized. See [Mac setup](docs/macOS.md).

On either desktop platform you can collect data from a trusted iPhone or iPad over USB or Wi-Fi without installing a phone app. Install the [optional host component](docs/iOS无线采集.md) first. iOS reports screen-wide Core Animation, while Android samples the foreground layer. Compare trends without ranking the two as equivalent game render rates. Wired iOS runs do not estimate discharge power. Physical iPhone verification is pending.

Set an optional Bundle ID to measure a running process's CPU, memory, network and disk activity where supported. The lowest 1% of observed FPS windows and a true frame-time 1% Low are reported separately. Attach a single-column `present_s` or `frame_ms` file to a completed iOS run to compute frame-time percentiles and locate the five longest intervals. The [Metal example](examples/apple-presentations/README.md) records presentation times inside a test application you control. See the [measurement definitions](docs/帧率与资源对比.md).

Extract the [Windows x64 portable package](https://github.com/Akira2333/PulseLab/releases/tag/v0.14.0) and open `PulseLab.exe`. The archive includes `PulseLab-CLI.exe`, `PulseLab.apk` and the optional iOS setup scripts. Compare SHA-256 checksums before installation. Windows executables are unsigned. The Android APK uses a development signing key. Install Android SDK Platform-Tools separately for device access.

New libraries start empty. Demo runs are opt-in and are kept out of the test library. Search and compare runs, export a selection or delete completed runs with confirmation. See the [CLI guide](docs/CLI.md) and [verification notes](docs/验收-0.14.md). Cross-app FPS requires a working sampler. Hiding the overlay leaves the sampler running.

## Start offline from source

Open PowerShell at the project root on Windows x64. The desktop core uses the Python standard library and opens in Edge or Chrome.

~~~powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe desktop.py --offline
~~~

To collect data, close the offline instance, install Android SDK Platform-Tools, authorize the device, and pass the first column of `adb devices -l` to `--android-serial`. For discharge measurements, switch to wireless ADB and disconnect external power. Profiles under `%LOCALAPPDATA%\PulseLab` and exported projects can contain device identifiers, app names and screenshots. Keep raw captures private.

## Extend the project

- Run `python -m examples.frame_budget` from the root to try a derived metric. Register trusted processors in [extensions.py](pulselab/extensions.py).
- For your own Android app, see the [minimal example](examples/android-peer/README.md), [four test vectors](examples/android-peer/vectors.json) and [protocol v1](docs/Android上位机接口-v1.md). The agent listens on device loopback port 39861. The optional LAN sensor endpoint uses 39862. Supply your app ID with `--android-agent`.
- Run `python -X utf8 -m unittest discover -s tests` for offline tests. JDK 17 enables the JVM harness. The packaged APK test requires a [local Android build](docs/安卓离线重建.md). The Windows build uses `.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt` followed by `.\tools\build_windows.ps1`.
- See the [module map](docs/architecture.md) for display power, image comparisons, automation and reports.

## Measurement boundaries

Panel Hz, application rendering callbacks and presented FPS describe different events. System permissions and layer visibility affect cross-app metrics. Battery telemetry includes unrelated system load. The matched black-screen baseline estimates incremental power. Synthetic timeline points and optical comparisons require explicit interpretation. The optional iOS worker has been validated with offline fixtures.

PulseLab code is [MIT licensed](LICENSE). Read [third-party notices](THIRD_PARTY_NOTICES.md) before redistributing modified builds. Report vulnerabilities through the [security process](SECURITY.md).
