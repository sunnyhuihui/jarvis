import AppKit
import WebKit

let appName = Bundle.main.object(forInfoDictionaryKey: "CFBundleDisplayName") as? String ?? "Jarvis"
let smoke = CommandLine.arguments.count == 3 && CommandLine.arguments[1] == "--smoke"

private func configure() throws -> Settings {
    if smoke {
        return try Settings.load(URL(fileURLWithPath: CommandLine.arguments[2]))
    }
    let file = Settings.location
    let fs = FileManager.default
    if !fs.fileExists(atPath: file.path) {
        let panel = NSOpenPanel()
        panel.title = "选择你的 Jarvis 知识库"
        panel.prompt = "使用这个目录"
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.canCreateDirectories = true
        panel.directoryURL = fs.homeDirectoryForCurrentUser
        guard panel.runModal() == .OK, let vault = panel.url else { throw CocoaError(.userCancelled) }
        var executable = fs.homeDirectoryForCurrentUser.appendingPathComponent(".jarvis-env/bin/jarvis")
        if !fs.isExecutableFile(atPath: executable.path) {
            let picker = NSOpenPanel()
            picker.title = "选择已安装的 jarvis 命令行工具"
            picker.message = "请选择可信的 Python 环境中的 bin/jarvis。桌面端会执行这个程序。"
            picker.showsHiddenFiles = true
            picker.directoryURL = fs.homeDirectoryForCurrentUser
            guard picker.runModal() == .OK, let tool = picker.url else { throw CocoaError(.userCancelled) }
            guard tool.lastPathComponent == "jarvis", fs.isExecutableFile(atPath: tool.path) else {
                throw DesktopError("请选择可执行的 bin/jarvis 文件。")
            }
            executable = tool
        }
        let settings = Settings(executable: executable.path, vault: vault.path, port: 7731)
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]
        try fs.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true,
                               attributes: [.posixPermissions: 0o700])
        try encoder.encode(settings).write(to: file, options: [.withoutOverwriting])
        try fs.setAttributes([.posixPermissions: 0o600], ofItemAtPath: file.path)
    }
    return try Settings.load(file)
}

final class Desktop: NSObject, NSApplicationDelegate, NSWindowDelegate, WKNavigationDelegate,
                     WKUIDelegate, WKDownloadDelegate {
    private var service: Service?
    private var window: NSWindow?
    private var browser: WKWebView?
    private var smokeFile: URL?
    private var connecting = false

    func applicationDidFinishLaunching(_ notification: Notification) {
        do {
            if !smoke {
                addMenu()
                NSApp.activate(ignoringOtherApps: true)
            }
            let settings = try configure()
            service = Service(settings)
            if !smoke { showWindow(settings) }
            connect()
        } catch CocoaError.userCancelled {
            NSApp.terminate(nil)
        } catch {
            fail(error.localizedDescription)
        }
    }

    private func showWindow(_ settings: Settings) {
        let frame = NSScreen.main?.visibleFrame.size ?? CGSize(width: 1280, height: 800)
        let size = NSSize(width: min(frame.width * 0.93, 1440), height: min(frame.height * 0.9, 980))
        let window = NSWindow(contentRect: NSRect(origin: .zero, size: size),
                              styleMask: [.titled, .closable, .miniaturizable, .resizable],
                              backing: .buffered, defer: false)
        window.title = appName + " · " + (settings.vault as NSString).lastPathComponent
        window.minSize = NSSize(width: 480, height: 480)
        window.isReleasedWhenClosed = false
        window.delegate = self
        window.center()
        let message = NSTextField(labelWithString: "正在连接本地知识库…")
        message.textColor = .secondaryLabelColor
        message.alignment = .center
        message.frame = CGRect(x: 0, y: size.height / 2, width: size.width, height: 24)
        message.autoresizingMask = [.width, .minYMargin, .maxYMargin]
        window.contentView?.addSubview(message)
        self.window = window
        window.makeKeyAndOrderFront(nil)
    }

    private func addMenu() {
        let bar = NSMenu()
        func menu(_ title: String) -> NSMenu {
            let submenu = NSMenu(title: title)
            let item = NSMenuItem()
            item.submenu = submenu
            bar.addItem(item)
            return submenu
        }
        let application = menu(appName)
        application.addItem(withTitle: "关于 " + appName, action: #selector(NSApp.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        application.addItem(withTitle: "在访达中显示配置", action: #selector(showConfig), keyEquivalent: ",")
        application.addItem(.separator())
        application.addItem(withTitle: "隐藏 Jarvis", action: #selector(NSApp.hide(_:)), keyEquivalent: "h")
        application.addItem(withTitle: "退出 Jarvis", action: #selector(NSApp.terminate(_:)), keyEquivalent: "q")
        let edit = menu("编辑")
        for (title, action, key) in [("撤销", "undo:", "z"), ("重做", "redo:", "Z"),
                                     ("剪切", "cut:", "x"), ("复制", "copy:", "c"),
                                     ("粘贴", "paste:", "v"), ("全选", "selectAll:", "a")] {
            edit.addItem(withTitle: title, action: Selector(action), keyEquivalent: key)
        }
        let view = menu("窗口")
        view.addItem(withTitle: "重新连接", action: #selector(reload), keyEquivalent: "r")
        view.addItem(withTitle: "最小化", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        view.addItem(withTitle: "关闭窗口", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        NSApp.mainMenu = bar
    }

    @objc private func showConfig() {
        NSWorkspace.shared.activateFileViewerSelecting([Settings.location])
    }

    @objc private func reload() { confirmLeaving { if $0 { self.connect() } } }

    private func connect() {
        guard let service = service, !connecting else { return }
        connecting = true
        service.connect { [self] error in
            connecting = false
            if let error = error { fail(error.localizedDescription); return }
            let config = WKWebViewConfiguration()
            config.websiteDataStore = .nonPersistent()
            config.preferences.javaScriptCanOpenWindowsAutomatically = false
            let view = WKWebView(frame: NSRect(x: 0, y: 0, width: 1200, height: 800), configuration: config)
            view.navigationDelegate = self
            view.uiDelegate = self
            browser = view
            window?.contentView = view
            window?.makeFirstResponder(view)
            view.load(URLRequest(url: service.settings.origin))
            if smoke {
                DispatchQueue.main.asyncAfter(deadline: .now() + 25) { self.fail("页面或下载测试超时。") }
            }
        }
    }

    private func fail(_ message: String) {
        if smoke { finishSmoke(message); return }
        let alert = NSAlert()
        alert.messageText = "无法打开 Jarvis"
        alert.informativeText = message + "\n\n配置文件位于 " + Settings.location.path
        alert.addButton(withTitle: "退出")
        alert.addButton(withTitle: "显示配置")
        if alert.runModal() == .alertSecondButtonReturn { showConfig() }
        NSApp.terminate(nil)
    }

    private func confirmLeaving(_ reply: @escaping (Bool) -> Void) {
        guard let browser = browser else { reply(true); return }
        browser.evaluateJavaScript("!!document.querySelector('dialog.editor[open]')") { result, _ in
            guard result as? Bool == true else { reply(true); return }
            let alert = NSAlert()
            alert.messageText = "编辑器仍然打开"
            alert.informativeText = "离开页面会丢失未保存的内容。"
            alert.addButton(withTitle: "继续编辑")
            alert.addButton(withTitle: "放弃并离开")
            reply(alert.runModal() == .alertSecondButtonReturn)
        }
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        NSApp.terminate(nil)
        return false
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard browser != nil else { return .terminateNow }
        confirmLeaving { sender.reply(toApplicationShouldTerminate: $0) }
        return .terminateLater
    }

    func applicationWillTerminate(_ notification: Notification) { service?.close() }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url, let settings = service?.settings else {
            decisionHandler(.cancel)
            return
        }
        if settings.accepts(url), action.targetFrame?.isMainFrame == true, url.path == "/" || url.path.isEmpty {
            decisionHandler(.allow)
        } else if action.shouldPerformDownload, url.scheme == "blob",
                  let source = URL(string: String(url.absoluteString.dropFirst(5))), settings.accepts(source) {
            decisionHandler(.download)
        } else {
            decisionHandler(.cancel)
            if !smoke, action.navigationType == .linkActivated, ["http", "https"].contains(url.scheme),
               !settings.accepts(url), let host = url.host, url.user == nil, url.password == nil {
                let prompt = NSAlert()
                prompt.messageText = "在默认浏览器中访问 \(host)？"
                prompt.informativeText = url.absoluteString
                prompt.addButton(withTitle: "取消")
                prompt.addButton(withTitle: "打开")
                if prompt.runModal() == .alertSecondButtonReturn { NSWorkspace.shared.open(url) }
            }
        }
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!,
                 withError error: Error) {
        if (error as NSError).code != NSURLErrorCancelled { fail("无法加载本地页面，请检查服务状态。") }
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        guard !smoke, frame.isMainFrame, let window = window else { completionHandler(nil); return }
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.canChooseDirectories = false
        panel.beginSheetModal(for: window) { result in
            completionHandler(result == .OK ? panel.urls : nil)
        }
    }

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
        download.delegate = self
    }

    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse,
                  suggestedFilename: String, completionHandler: @escaping (URL?) -> Void) {
        if smoke {
            let file = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
            smokeFile = file
            completionHandler(file)
            return
        }
        guard let window = window else { completionHandler(nil); return }
        let panel = NSSavePanel()
        panel.title = "保存原件"
        panel.nameFieldStringValue = (suggestedFilename as NSString).lastPathComponent
        panel.beginSheetModal(for: window) { result in
            guard result == .OK, let url = panel.url else { completionHandler(nil); return }
            guard !FileManager.default.fileExists(atPath: url.path) else {
                completionHandler(nil)
                self.downloadError("同名文件已存在，请重新下载并选择其他文件名。")
                return
            }
            completionHandler(url)
        }
    }

    private func downloadError(_ message: String) {
        if smoke { finishSmoke(message); return }
        let alert = NSAlert()
        alert.messageText = "未保存原件"
        alert.informativeText = message
        alert.runModal()
    }

    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        if (error as NSError).code != NSURLErrorCancelled { downloadError(error.localizedDescription) }
    }

    // Hidden end-to-end check for a disposable test vault. No normal configuration or windows are used.
    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        if smoke { testDownload(webView) }
    }

    private func testDownload(_ view: WKWebView) {
        view.evaluateJavaScript("""
            (() => {
              if (!document.querySelector('#root h1') || !document.querySelector('input[type=file]')) return false;
              const steps = [
                ['智能整理', '.gov-health'],
                ['整理任务', '.tk-compose'],
                ['长期记忆', '.lt-summary'],
                ['个人画像', '.profile-tabs'],
                ['知识变化', '.growth'],
              ];
              const index = window.jarvisSmokeStep || 0;
              if (index && !document.querySelector(steps[index - 1][1])) return false;
              if (index < steps.length) {
                const next = [...document.querySelectorAll('.nav, .profile-tabs button')]
                  .find(button => button.textContent.trim() === steps[index][0]);
                if (!next) return false;
                next.click();
                window.jarvisSmokeStep = index + 1;
                return false;
              }
              const a = document.createElement('a');
              a.href = URL.createObjectURL(new Blob([new Uint8Array([0,255,13,10,128])]));
              a.download = '样例.bin';
              a.click();
              return true;
            })()
            """) { result, error in
                if let error = error { self.finishSmoke(error.localizedDescription); return }
                if result as? Bool != true {
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { self.testDownload(view) }
                }
            }
    }

    func downloadDidFinish(_ download: WKDownload) {
        guard smoke, let file = smokeFile else { return }
        let actual = try? Data(contentsOf: file)
        finishSmoke(actual == Data([0, 255, 13, 10, 128]) ? nil : "下载内容不一致。")
    }

    private func finishSmoke(_ error: String?) {
        if let url = smokeFile { try? FileManager.default.removeItem(at: url) }
        if let error = error {
            service?.close()
            fputs("FAIL: \(error)\n", stderr)
            exit(1)
        }
        print("PASS: governance, tasks, memory, knowledge changes, file input, binary download")
        NSApp.terminate(nil)
    }
}

let application = NSApplication.shared
let desktop = Desktop()
application.setActivationPolicy(smoke ? .prohibited : .regular)
application.delegate = desktop
application.run()
