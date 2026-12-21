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

// Keep the real mouse-down while WebKit determines whether the click was on a
// blank part of the toolbar. Buttons, dialogs and subframes never request a drag.
final class WorkspaceWindow: NSWindow {
    private var press: NSEvent?

    override func sendEvent(_ event: NSEvent) {
        if event.type == .leftMouseDown { press = event }
        if event.type == .leftMouseUp { press = nil }
        super.sendEvent(event)
    }

    func dragFromToolbar() {
        guard let event = press, event.window === self, !styleMask.contains(.fullScreen),
              event.locationInWindow.y > frame.height - 64 else { return }
        press = nil
        if event.clickCount == 2 { performZoom(nil) }
        else if NSEvent.pressedMouseButtons & 1 != 0 { performDrag(with: event) }
    }
}

final class Desktop: NSObject, NSApplicationDelegate, NSWindowDelegate, WKNavigationDelegate,
                     WKUIDelegate, WKDownloadDelegate, WKScriptMessageHandler {
    private var service: Service?
    private var window: WorkspaceWindow?
    private var browser: WKWebView?
    private var smokeFile: URL?
    private var connecting = false
    private let dictation = Dictation()
    private var reminders: Reminders?
    private var pendingEvent: String?
    private var workspaceReady = false
    private var run: MacRun?
    private var reader: ScreenReader?
    private var hasDesktopSheet: Bool { run != nil || reader != nil }
    private var menuItem: NSStatusItem?
    private var updated = false
    private lazy var updates: UpdatePanel = {
        let cache = FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("local.jarvis.knowledge.desktop/Updates")
        let feed = UpdateFeed(current: Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "",
                              publicKey: Bundle.main.infoDictionary?["JarvisUpdatePublicKey"] as? String ?? "",
                              cache: cache)
        let panel = UpdatePanel(feed: feed)
        panel.onInstall = { [weak self] item, file in self?.installUpdate(item, file) }
        return panel
    }()

    func applicationDidFinishLaunching(_ notification: Notification) {
        do {
            if !smoke {
                addMenu()
                NSApp.activate(ignoringOtherApps: true)
            }
            let settings = try configure()
            service = Service(settings)
            if !smoke, let service = service {
                showWindow(settings)
                applyAppearance(WorkspaceBridge.appearance)
                if let window = window { updates.launch(in: window) }
                reminders = Reminders(service, status: { [weak self] state in
                    self?.browser?.sendJarvisEvent("jarvis-notifications", state)
                }, reveal: { [weak self] in self?.showReminders() })
            }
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
        let window = WorkspaceWindow(contentRect: NSRect(origin: .zero, size: size),
                              styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
                              backing: .buffered, defer: false)
        window.title = appName + " · " + (settings.vault as NSString).lastPathComponent
        window.titleVisibility = .hidden
        window.titlebarAppearsTransparent = true
        window.titlebarSeparatorStyle = .none
        window.toolbarStyle = .unified
        window.toolbar = NSToolbar(identifier: "Jarvis")
        window.toolbar?.showsBaselineSeparator = false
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
        application.addItem(withTitle: "检查更新…", action: #selector(checkUpdates), keyEquivalent: "").target = self
        application.addItem(updates.autoItem)
        application.addItem(.separator())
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
        let assistant = menu("个人助理")
        assistant.addItem(withTitle: "添加待办…", action: #selector(addTodo), keyEquivalent: "T")
        assistant.addItem(withTitle: "提醒中心", action: #selector(showReminders), keyEquivalent: "")
        assistant.addItem(.separator())
        let menuBar = assistant.addItem(withTitle: "在菜单栏显示 Jarvis", action: #selector(toggleMenuItem(_:)), keyEquivalent: "")
        menuBar.state = UserDefaults.standard.bool(forKey: "hideMenuBarItem") ? .off : .on
        let view = menu("窗口")
        view.addItem(withTitle: "显示 Jarvis", action: #selector(bringForward), keyEquivalent: "0")
        view.addItem(withTitle: "重新连接", action: #selector(reload), keyEquivalent: "r")
        view.addItem(withTitle: "最小化", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        view.addItem(withTitle: "关闭窗口", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        NSApp.mainMenu = bar
        if menuBar.state == .on { showMenuItem() }
    }

    @objc private func toggleMenuItem(_ sender: NSMenuItem) {
        if let item = menuItem {
            NSStatusBar.system.removeStatusItem(item)
            menuItem = nil
        } else {
            showMenuItem()
        }
        sender.state = menuItem == nil ? .off : .on
        UserDefaults.standard.set(menuItem == nil, forKey: "hideMenuBarItem")
    }

    private func showMenuItem() {
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        // Vector silhouette with transparent eyes for the system's light and dark menu bars.
        let glyph = NSImage(size: NSSize(width: 18, height: 18), flipped: true) { _ in
            let path = NSBezierPath()
            path.move(to: NSPoint(x: 1.8, y: 14))
            path.curve(to: NSPoint(x: 6, y: 2.3), controlPoint1: NSPoint(x: 0, y: 9), controlPoint2: NSPoint(x: 1, y: 3.6))
            path.curve(to: NSPoint(x: 15, y: 4.1), controlPoint1: NSPoint(x: 10.4, y: 1), controlPoint2: NSPoint(x: 13.3, y: 0.3))
            path.curve(to: NSPoint(x: 12.2, y: 16.4), controlPoint1: NSPoint(x: 18.4, y: 11.2), controlPoint2: NSPoint(x: 17.4, y: 17.4))
            path.curve(to: NSPoint(x: 1.8, y: 14), controlPoint1: NSPoint(x: 6, y: 14), controlPoint2: NSPoint(x: 4.1, y: 18.4))
            path.close()
            path.windingRule = .evenOdd
            for x in [7, 11.5] {
                path.appendOval(in: NSRect(x: x, y: 7, width: 3.4, height: 3.8))
            }
            path.fill()
            return true
        }
        glyph.isTemplate = true
        item.button?.image = glyph
        item.button?.toolTip = appName
        item.button?.setAccessibilityLabel(appName)
        let menu = NSMenu()
        for (title, selector) in [("打开 Jarvis", #selector(bringForward)), ("添加待办…", #selector(addTodo)),
                                  ("提醒中心", #selector(showReminders)), ("检查更新…", #selector(checkUpdates))] {
            menu.addItem(withTitle: title, action: selector, keyEquivalent: "").target = self
        }
        menu.addItem(.separator())
        menu.addItem(withTitle: "退出 Jarvis", action: #selector(NSApp.terminate(_:)), keyEquivalent: "").target = NSApp
        item.menu = menu
        menuItem = item
    }

    private func applyAppearance(_ name: String) {
        window?.appearance = name == "dark" ? NSAppearance(named: .darkAqua) :
                           name == "light" ? NSAppearance(named: .aqua) : nil
    }

    @objc private func bringForward() {
        NSApp.activate(ignoringOtherApps: true)
        window?.deminiaturize(nil)
        window?.makeKeyAndOrderFront(nil)
        if !smoke { updates.showPending() }
    }

    @objc private func checkUpdates() {
        guard !smoke, let window = window, !updates.installing else { return }
        bringForward()
        updates.manual(in: window)
    }

    private func installUpdate(_ release: DesktopRelease, _ file: URL) {
        guard !connecting, !hasDesktopSheet, workspaceReady, let view = browser, let service = service else {
            updates.installFailed("请等待本机服务连接完成，并先结束正在进行的 Mac 操作。")
            return
        }
        view.evaluateJavaScript("""
            !!document.querySelector('.app') && !document.querySelector(
              'dialog[open]:not(.guide), [data-unsaved], [data-answering], .voice-live'
            )
            """) { [self] result, error in
            guard error == nil, result as? Bool == true, view === browser else {
                updates.installFailed("请先保存草稿、完成提问并关闭其他对话框，再安装更新。")
                return
            }
            let destination = Bundle.main.bundleURL
            service.installUpdate(release, file: file) { [self] issue in
                if let issue = issue { updates.installFailed(issue.localizedDescription); return }
                updated = true
                try? FileManager.default.removeItem(at: file)
                let config = NSWorkspace.OpenConfiguration()
                config.createsNewApplicationInstance = true
                NSWorkspace.shared.openApplication(at: destination, configuration: config) { _, error in
                    DispatchQueue.main.async {
                        if error != nil {
                            let alert = NSAlert()
                            alert.messageText = "更新已安装"
                            alert.informativeText = "未能自动重启。请从「应用程序」重新打开 Jarvis。"
                            alert.runModal()
                        }
                        NSApp.terminate(nil)
                    }
                }
            }
        }
    }

    private func deliver(_ event: String) {
        bringForward()
        if workspaceReady, let browser = browser {
            browser.sendJarvisEvent(event)
        } else {
            pendingEvent = event
        }
    }

    @objc private func showReminders() { deliver("jarvis-open-alerts") }
    @objc private func addTodo() { deliver("jarvis-add-todo") }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        bringForward()
        return true
    }

    @objc private func showConfig() {
        NSWorkspace.shared.activateFileViewerSelecting([Settings.location])
    }

    @objc private func reload() {
        guard !updates.installing else { return }
        confirmLeaving { if $0 { self.connect() } }
    }

    private func connect() {
        guard let service = service, !connecting else { return }
        connecting = true
        service.connect { [self] error in
            connecting = false
            if let error = error { fail(error.localizedDescription); return }
            let config = WKWebViewConfiguration()
            config.websiteDataStore = .nonPersistent()
            config.preferences.javaScriptCanOpenWindowsAutomatically = false
            WorkspaceBridge.install(in: config.userContentController, handler: self)
            config.userContentController.add(self, contentWorld: .defaultClient, name: "dragToolbar")
            config.userContentController.addUserScript(WKUserScript(source: """
                document.addEventListener('mousedown', e => {
                  if (e.isTrusted && e.button === 0 && e.target.closest('.top,.brand') &&
                      !e.target.closest('button,a,input,select,textarea,dialog')) {
                    e.preventDefault();
                    window.webkit.messageHandlers.dragToolbar.postMessage(null);
                  }
                });
                """, injectionTime: .atDocumentEnd, forMainFrameOnly: true, in: .defaultClient))
            let view = WKWebView(frame: NSRect(x: 0, y: 0, width: 1200, height: 800), configuration: config)
            view.navigationDelegate = self
            view.uiDelegate = self
            dictation.cancel()
            workspaceReady = false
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
        browser.evaluateJavaScript("!!document.querySelector('dialog.editor[open],[data-unsaved]')") { result, _ in
            guard result as? Bool == true else { reply(true); return }
            let alert = NSAlert()
            alert.messageText = "有未完成的编辑或提问"
            alert.informativeText = "离开页面会丢失未保存的内容。"
            alert.addButton(withTitle: "继续编辑")
            alert.addButton(withTitle: "放弃并离开")
            reply(alert.runModal() == .alertSecondButtonReturn)
        }
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        if hasDesktopSheet { stopMac(); return false }
        stopSpeech()
        sender.orderOut(nil)
        return false
    }

    private func stopMac() {
        run?.cancel()
        reader?.cancel()
    }

    private func stopSpeech() {
        stopMac()
        dictation.cancel()
        browser?.sendJarvisEvent("jarvis-hide")
    }

    func windowWillMiniaturize(_ notification: Notification) { stopSpeech() }
    func applicationWillHide(_ notification: Notification) { stopSpeech() }
    func applicationDidBecomeActive(_ notification: Notification) {
        reminders?.sync()
        if !smoke { updates.showPending() }
    }

    func windowDidEndSheet(_ notification: Notification) {
        if !smoke { updates.showPending() }
    }

    func windowDidDeminiaturize(_ notification: Notification) {
        if !smoke { updates.showPending() }
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if updated { return .terminateNow }
        if !smoke && updates.installing { return .terminateCancel }
        stopMac()
        guard browser != nil else { return .terminateNow }
        confirmLeaving { sender.reply(toApplicationShouldTerminate: $0) }
        return .terminateLater
    }

    func applicationWillTerminate(_ notification: Notification) {
        stopMac()
        dictation.cancel()
        reminders?.stop()
        service?.close()
    }

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.frameInfo.isMainFrame, let view = browser, message.webView === view,
              let settings = service?.settings, let url = view.url, settings.accepts(url),
              url.path == "/" || url.path.isEmpty else { return }
        if message.name == "dragToolbar" { window?.dragFromToolbar(); return }
        guard message.name == "workspace",
              let info = message.body as? [String: String], let action = info["action"],
              let target = info["target"] else { return }
        if action == "ready" {
            workspaceReady = true
            if let event = pendingEvent {
                pendingEvent = nil
                deliver(event)
            }
            reminders?.sync()
            return
        }
        if smoke {
            if ["open", "sequence", "read-window", "read-image", "voice", "notify", "check-update"].contains(action) {
                finishSmoke("非用户操作触发了桌面控制。")
            }
            return
        }
        guard let window = window else { return }
        switch action {
        case "check-update": if window.isKeyWindow { checkUpdates() }
        case "appearance":
            guard ["system", "light", "dark"].contains(target) else { return }
            UserDefaults.standard.set(target, forKey: "appearance")
            applyAppearance(target)
        case "sync": reminders?.sync()
        case "notify": if window.isKeyWindow { reminders?.enable() }
        case "mute-notifications": if window.isKeyWindow { reminders?.disable() }
        case "voice":
            guard window.isKeyWindow, target.count <= 100 else { return }
            dictation.start { [weak view] stage, text in
                view?.sendJarvisEvent("jarvis-speech", ["id": target, "stage": stage, "text": text])
            }
        case "end": dictation.stop()
        case "cancel": dictation.cancel()
        case "stop-mac": stopMac()
        case "read-window", "read-image":
            let result: ScreenReader.Reply = { [weak view] destination, text in
                view?.sendJarvisEvent("jarvis-reading", ["destination": destination, "text": text])
            }
            guard window.isKeyWindow, !hasDesktopSheet, target.isEmpty || target == "picture" else {
                result("", "请回到 Jarvis 并重新选择。")
                return
            }
            reader = ScreenReader(window: window) { [weak self] destination, text in
                self?.reader = nil
                result(destination, text)
            }
            reader?.choose(fromFile: action == "read-image", includeImage: target == "picture")
        default:
            let reply: (Bool, String) -> Void = { [weak view] success, message in
                view?.sendJarvisEvent("jarvis-mac-result", ["ok": success, "message": message])
            }
            guard window.isKeyWindow, !hasDesktopSheet,
                  let steps = MacAction.parse(action, target) else {
                reply(false, "请回到 Jarvis 并重新选择操作。")
                return
            }
            run = MacRun(steps) { [weak self] success, message in
                self?.run = nil
                reply(success, message)
            }
            run?.confirm(window: window, vault: settings.vault)
        }
    }

    private func updateToolbar() {
        let full = window?.styleMask.contains(.fullScreen) == true
        browser?.evaluateJavaScript("document.documentElement.classList.toggle('fullscreen', \(full))")
    }

    func windowDidEnterFullScreen(_ notification: Notification) { updateToolbar() }
    func windowDidExitFullScreen(_ notification: Notification) { updateToolbar() }

    func webView(_ webView: WKWebView, didStartProvisionalNavigation navigation: WKNavigation!) {
        stopMac()
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { stopMac() }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url, let settings = service?.settings else {
            decisionHandler(.cancel)
            return
        }
        if action.targetFrame?.isMainFrame == false, action.sourceFrame.isMainFrame,
           url.absoluteString == "about:srcdoc" || url.absoluteString == "about:blank" {
            decisionHandler(.allow)
        } else if settings.accepts(url), action.targetFrame?.isMainFrame == true, url.path == "/" || url.path.isEmpty {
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

    func webView(_ webView: WKWebView, requestMediaCapturePermissionFor origin: WKSecurityOrigin,
                 initiatedByFrame frame: WKFrameInfo, type: WKMediaCaptureType,
                 decisionHandler: @escaping (WKPermissionDecision) -> Void) {
        guard !smoke, type == .microphone, webView === browser, frame.isMainFrame,
              window?.isKeyWindow == true, origin.protocol == "http", origin.host == "127.0.0.1",
              origin.port == service?.settings.port else { decisionHandler(.deny); return }
        decisionHandler(.prompt)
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
        updateToolbar()
        if smoke { testDownload(webView) }
    }

    private func testDownload(_ view: WKWebView) {
        guard workspaceReady else {
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.2) { self.testDownload(view) }
            return
        }
        view.evaluateJavaScript("""
            (() => {
              if (!document.querySelector('#root h1')) return false;
              if (!window.jarvisSmokeStep) {
                // Page script and synthesized clicks must not reach the host bridge.
                if (window.webkit?.messageHandlers?.workspace) throw Error('Workspace handler exposed');
                const dialog = document.createElement('dialog');
                dialog.className = 'mac-panel';
                document.body.append(dialog);
                dialog.showModal();
                for (const host of ['sequence', 'read-window', 'read-image']) {
                  const button = document.createElement('button');
                  button.dataset.host = host;
                  dialog.append(button);
                  button.click();
                }
                dialog.className = 'guide';
                dialog.innerHTML = '<div class="gd-intro"><button data-host="check-update">检查更新</button></div>';
                dialog.querySelector('button').click();
                dialog.close();
                dialog.remove();
              }
              const steps = [
                ['个人助理', '.quick-plan .voice-mic'],
                ['知识库', '.list-tools'],
                ['知识图谱', '.graph-composer, .empty.first'],
                ['资料库', '.material-search input'],
                ['智能整理', '.gov-health'],
                ['深度检查', '.inspect-head [role="status"]'],
                ['整理任务', '.tk-compose'],
                ['长期记忆', '.lt-summary'],
                ['个人画像', '.profile-tabs'],
                ['知识变化', '.growth'],
                ['知识问答', '.composer input[type=file][multiple]'],
              ];
              const index = window.jarvisSmokeStep || 0;
              if (index && !document.querySelector(steps[index - 1][1])) return false;
              if (index === 1 && !window.checkedMac) {
                const panel = document.querySelector('dialog.mac-panel[open]');
                if (!panel) {
                  document.querySelector('.top [aria-label="操作 Mac"]')?.click();
                  return false;
                }
                if (!window.checkedSequence) {
                  const action = panel.querySelector('[data-host="sequence"]');
                  if (!action || action.disabled || JSON.parse(action.dataset.target)[0]?.target !== 'calendar')
                    throw Error('Mac sequence preview unavailable');
                  window.checkedSequence = true;
                  panel.querySelector('.mac-modes button:last-child').click();
                  return false;
                }
                const picker = panel.querySelector('[data-host="read-window"]');
                const file = panel.querySelector('[data-host="read-image"]');
                if (!picker || !file || file.disabled ||
                    picker.disabled === (document.documentElement.dataset.windowPicker === 'yes'))
                  throw Error('Local reading controls unavailable');
                panel.querySelector('header button').click();
                window.checkedMac = true;
                return false;
              }
              if (index < steps.length) {
                const next = [...document.querySelectorAll('.nav, .profile-tabs button, .gov-tabs button')]
                  .find(button => button.textContent.trim() === steps[index][0]);
                if (!next) return false;
                next.click();
                window.jarvisSmokeStep = index + 1;
                return false;
              }
              if (document.documentElement.dataset.native !== 'mac' ||
                  document.querySelector('.top').offsetHeight !== 52 ||
                  !document.querySelector('.compose-tools [aria-label="语音输入"]') ||
                  !document.querySelector('.compose-tools [aria-label="添加文件或图片"]')) return false;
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
        print("PASS: personal assistant, Mac sequence and reading controls, isolated bridge, voice button, governance, tasks, memory, knowledge changes, unified toolbar, chat attachments, binary download")
        NSApp.terminate(nil)
    }
}

let application = NSApplication.shared
let desktop = Desktop()
application.setActivationPolicy(smoke ? .prohibited : .regular)
application.delegate = desktop
application.run()
