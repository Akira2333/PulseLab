import AppKit
import WebKit

// The window owns the loopback service. A closed stdin pipe also stops it after a crash.
final class App: NSObject, NSApplicationDelegate, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate {
    private let server = Process()
    private let input = Pipe()
    private let output = Pipe()
    private var window: NSWindow!
    private var view: WKWebView!
    private let token = UUID().uuidString + UUID().uuidString
    private var origin: URL?
    private var stopping = false
    private let smoke = CommandLine.arguments.contains("--smoke-test")
    private var result: Int32 = 0

    func applicationDidFinishLaunching(_ notification: Notification) {
        let main = NSMenu()
        let app = NSMenu()
        main.addItem(withTitle: "PulseLab", action: nil, keyEquivalent: "").submenu = app
        app.addItem(withTitle: "关于 PulseLab", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        app.addItem(.separator())
        app.addItem(withTitle: "隐藏 PulseLab", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        app.addItem(withTitle: "退出 PulseLab", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        let edit = NSMenu(title: "编辑")
        main.addItem(withTitle: "编辑", action: nil, keyEquivalent: "").submenu = edit
        for (title, action, key) in [("撤销","undo:","z"),("剪切","cut:","x"),("复制","copy:","c"),("粘贴","paste:","v"),("全选","selectAll:","a")] {
            edit.addItem(withTitle: title, action: NSSelectorFromString(action), keyEquivalent: key)
        }
        NSApp.mainMenu = main
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        view = WKWebView(frame: .zero, configuration: config)
        view.navigationDelegate = self
        view.uiDelegate = self
        let visible = NSScreen.main?.visibleFrame.size ?? NSSize(width: 1280, height: 800)
        let frame = NSRect(x: 0, y: 0, width: min(1450, visible.width - 32), height: min(930, visible.height - 56))
        window = NSWindow(contentRect: frame, styleMask: [.titled,.closable,.miniaturizable,.resizable],
                          backing: .buffered, defer: false)
        window.contentMinSize = NSSize(width: 900, height: 610)
        window.title = "PulseLab"
        window.appearance = NSAppearance(named: .darkAqua)
        window.backgroundColor = NSColor(calibratedRed: 0.05, green: 0.065, blue: 0.09, alpha: 1)
        window.isReleasedWhenClosed = false
        window.center()
        window.setFrameAutosaveName("PulseLab Workspace")
        window.delegate = self
        window.contentView = view
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        guard let executable = Bundle.main.executableURL else { fail("缺少本地服务路径"); return }
        server.executableURL = executable.deletingLastPathComponent().appendingPathComponent("PulseLab-CLI")
        var args = ["--port","0","serve"]
        if smoke || CommandLine.arguments.contains("--offline") { args.append("--offline") }
        if smoke {
            let folder = FileManager.default.temporaryDirectory.appendingPathComponent("pulse-smoke-" + UUID().uuidString)
            args += ["--home", folder.path]
        }
        server.arguments = args
        var env = ProcessInfo.processInfo.environment
        env["PULSELAB_TOKEN"] = token
        env["PULSELAB_WINDOW_PIPE"] = "1"
        server.environment = env
        server.standardInput = input
        server.standardOutput = output
        server.terminationHandler = { process in
            DispatchQueue.main.async {
                if self.stopping { return }
                if process.terminationStatus != 0 || self.origin == nil {
                    self.fail("本机服务未能启动或意外退出。请检查是否已有 PulseLab 实例正在使用同一数据目录。")
                } else {
                    self.stopping = true
                    NSApp.terminate(nil)
                }
            }
        }
        do { try server.run() } catch { fail("无法启动 PulseLab-CLI，请重新解压完整应用。"); return }
        DispatchQueue.global().async {
            let data = self.output.fileHandleForReading.availableData
            let text = String(decoding: data, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
            DispatchQueue.main.async {
                guard !self.stopping, self.server.isRunning else { return }
                guard let url = URL(string: text), let port = url.port, (1...65535).contains(port),
                      text == "http://127.0.0.1:\(port)/", let page = URL(string: text + "#" + self.token)
                else { self.fail("未能确认本地服务地址。"); return }
                self.origin = url
                self.view.load(URLRequest(url: page))
            }
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 50) {
            if !self.stopping && (self.origin == nil || self.smoke) { self.fail("工作台启动超时") }
        }
    }

    func fail(_ text: String) {
        guard !stopping else { return }
        stopping = true
        result = 1
        if smoke {
            FileHandle.standardError.write(Data((text + "\n").utf8))
        } else {
            let alert = NSAlert()
            alert.messageText = "PulseLab"
            alert.informativeText = text
            alert.runModal()
        }
        NSApp.terminate(nil)
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        NSApp.terminate(nil)
        return false
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if stopping || !server.isRunning { return .terminateNow }
        let prompt = NSAlert()
        prompt.messageText = "退出 PulseLab？"
        prompt.informativeText = "将保存当前工作并停止采集、相机及回放任务。"
        prompt.addButton(withTitle: "退出")
        prompt.addButton(withTitle: "取消")
        if prompt.runModal() != .alertFirstButtonReturn { return .terminateCancel }
        stopping = true
        view.callAsyncJavaScript("await window.Studio?.flush?.()", arguments: [:], in: nil, in: .page) { reply in
            if case .failure = reply, self.origin != nil && self.server.isRunning {
                let alert = NSAlert()
                alert.messageText = "报告可能尚未保存，仍要退出吗？"
                alert.addButton(withTitle: "返回")
                alert.addButton(withTitle: "退出")
                if alert.runModal() == .alertFirstButtonReturn {
                    self.stopping = false
                    sender.reply(toApplicationShouldTerminate: false)
                    return
                }
            }
            sender.reply(toApplicationShouldTerminate: true)
        }
        return .terminateLater
    }

    func applicationWillTerminate(_ notification: Notification) {
        stopping = true
        input.fileHandleForWriting.closeFile()
        if server.isRunning && smoke { server.waitUntilExit() }
        if smoke { exit(result) }
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url, let home = origin else { decisionHandler(.cancel); return }
        let same = url.scheme == home.scheme && url.host == home.host && url.port == home.port
        if action.shouldPerformDownload && (same || url.absoluteString.hasPrefix("blob:" + home.absoluteString)) {
            decisionHandler(.download)
        } else {
            decisionHandler(same ? .allow : .cancel)
        }
    }

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
        download.delegate = self
    }

    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse,
                  suggestedFilename: String, completionHandler: @escaping (URL?) -> Void) {
        let panel = NSSavePanel()
        panel.nameFieldStringValue = (suggestedFilename as NSString).lastPathComponent
        panel.beginSheetModal(for: window) { outcome in
            guard outcome == .OK, let url = panel.url else { completionHandler(nil); return }
            // WKDownload requires a new destination. Never remove an existing file.
            if FileManager.default.fileExists(atPath: url.path) {
                completionHandler(nil)
                self.inform("文件已存在，请用新文件名重新导出。")
            } else { completionHandler(url) }
        }
    }

    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        if (error as NSError).code != NSURLErrorCancelled { inform("导出未完成，请检查目录权限和可用空间。") }
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.canChooseDirectories = false
        panel.beginSheetModal(for: window) { result in completionHandler(result == .OK ? panel.urls : nil) }
    }

    private func inform(_ text: String) {
        let alert = NSAlert()
        alert.messageText = text
        alert.runModal()
    }

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        inform(message)
        completionHandler()
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let alert = NSAlert()
        alert.messageText = message
        alert.addButton(withTitle: "确认")
        alert.addButton(withTitle: "取消")
        completionHandler(alert.runModal() == .alertFirstButtonReturn)
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        guard smoke else { return }
        webView.callAsyncJavaScript("""
            for (let i = 0; i < 120; i++) {
                // DOMContentLoaded paints the empty library before the asynchronous
                // authenticated state response. Wait for the host, not just that paint.
                if (typeof state !== 'undefined' && state.platform === 'macos'
                    && state.ios?.enabled === false && !busy
                    && document.querySelector('#recordWelcome')?.offsetWidth > 0 && window.IOSDesk
                    && document.getElementById('realCount').textContent === '0') {
                    nav('devices')
                    const valid = document.querySelectorAll('#iosTransport button').length === 2
                        && document.querySelector('#iosSetup').textContent.includes('ios_setup.sh')
                        && document.querySelector('#iosScan').disabled
                    if (!valid) return 'Unexpected offline iOS state: ' + document.querySelector('#iosSetup').textContent
                    nav('compare')
                    if (!document.querySelector('#cmpPlot')) return 'Comparison panel missing'
                    nav('records')
                    return 'ready'
                }
                await new Promise(resolve => setTimeout(resolve, 100))
            }
            return document.body.innerText.slice(0,300)
            """, arguments: [:], in: nil, in: .page) { status in
                if case .success(let value) = status, value as? String == "ready" {
                    print("Native window, WKWebView, empty library, iOS setup and comparison UI OK")
                    self.stopping = true
                    NSApp.terminate(nil)
                } else { self.fail("WKWebView 未加载测试记录首页 \(status)") }
        }
    }
}

let application = NSApplication.shared
let delegate = App()
application.setActivationPolicy(.regular)
application.delegate = delegate
application.run()
