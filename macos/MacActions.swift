import AppKit
import ApplicationServices

/// A closed set of local operations. No shell, arbitrary file paths, screenshots or synthetic input.
struct MacAction {
    static let apps: [String: (name: String, id: String)] = [
        "calendar": ("日历", "com.apple.iCal"), "reminders": ("提醒事项", "com.apple.reminders"),
        "notes": ("备忘录", "com.apple.Notes"), "safari": ("Safari", "com.apple.Safari"),
        "finder": ("访达", "com.apple.finder"), "textedit": ("文本编辑", "com.apple.TextEdit"),
        "calculator": ("计算器", "com.apple.calculator"), "music": ("音乐", "com.apple.Music"),
        "codex": ("Codex / ChatGPT", "com.openai.codex"),
        "claude": ("Claude", "com.anthropic.claudefordesktop"), "workbuddy": ("WorkBuddy", "com.tencent.workbuddy.mac"),
        "vscode": ("VS Code", "com.microsoft.VSCode"), "chrome": ("Chrome", "com.google.Chrome")
    ]
    static let folders: [String: (name: String, directory: FileManager.SearchPathDirectory)] = [
        "desktop": ("桌面", .desktopDirectory), "downloads": ("下载", .downloadsDirectory),
        "documents": ("文稿", .documentDirectory)
    ]

    let action: String
    let target: String
    let label: String

    init?(_ action: String, _ target: String) {
        self.action = action
        self.target = target
        switch action {
        case "open", "tile":
            guard let app = Self.apps[target] else { return nil }
            label = action == "open" ? "打开 \(app.name)" : "将 Jarvis 放在左边，\(app.name) 放在右边"
        case "folder":
            guard let name = target == "vault" ? "当前知识库目录" : Self.folders[target]?.name else { return nil }
            label = "打开\(name)"
        case "find":
            guard (1...80).contains(target.utf16.count), !target.trimmingCharacters(in: .whitespaces).isEmpty,
                  target.rangeOfCharacter(from: .controlCharacters.union(.newlines)) == nil else { return nil }
            label = "在 Mac 上查找文件「\(target)」"
        default: return nil
        }
    }

    // Validate the whole sequence before presenting it. Single actions are used by Agent handoff.
    static func parse(_ action: String, _ target: String) -> [MacAction]? {
        if action != "sequence" { return MacAction(action, target).map { [$0] } }
        guard target.utf8.count <= 4096,
              let raw = try? JSONSerialization.jsonObject(with: Data(target.utf8)) as? [[String: String]],
              (1...6).contains(raw.count) else { return nil }
        var steps = [MacAction]()
        for row in raw {
            guard row.count == 2, let key = row["action"], let value = row["target"],
                  let step = MacAction(key, value) else { return nil }
            steps.append(step)
        }
        return steps
    }

    func perform(window: NSWindow, vault: String, active: @escaping () -> Bool,
                 reply: @escaping (Bool, String) -> Void) {
        guard active() else { return }
        let workspace = NSWorkspace.shared
        if action == "find" {
            let success = workspace.showSearchResults(forQueryString: target)
            reply(success, success ? "已打开系统搜索" : "未能开始系统搜索。")
            return
        }
        if action == "folder" {
            let folder: URL?
            if let spec = Self.folders[target] {
                folder = FileManager.default.urls(for: spec.directory, in: .userDomainMask).first
            } else {
                folder = URL(fileURLWithPath: vault, isDirectory: true)
            }
            guard let url = folder, (try? url.resourceValues(forKeys: [.isDirectoryKey]))?.isDirectory == true,
                  workspace.open(url) else {
                reply(false, "无法打开所选目录，请检查目录是否存在。")
                return
            }
            reply(true, "已" + label)
            return
        }
        guard let app = Self.apps[target], let url = workspace.urlForApplication(withBundleIdentifier: app.id) else {
            reply(false, "没有找到所选应用。")
            return
        }
        if action == "tile" {
            guard AXIsProcessTrusted() else {
                reply(false, "请在系统设置 → 隐私与安全性 → 辅助功能中允许 Jarvis，再重新确认。")
                return
            }
            guard !window.styleMask.contains(.fullScreen) else {
                reply(false, "请退出全屏，再并排窗口。")
                return
            }
        }
        workspace.openApplication(at: url, configuration: NSWorkspace.OpenConfiguration()) { opened, error in
            DispatchQueue.main.async {
                guard active() else { return }
                guard error == nil, let opened = opened, opened.bundleIdentifier == app.id else {
                    reply(false, "无法打开所选应用。")
                    return
                }
                guard action == "tile" else { reply(true, "已" + label); return }
                arrange(window, opened, retries: 6, active: active, reply: reply)
            }
        }
    }

    static func layout(visible: CGRect, primaryTop: CGFloat) -> (left: CGRect, right: CGRect) {
        let split = floor(visible.midX)
        let left = CGRect(x: visible.minX, y: visible.minY, width: split - visible.minX - 4, height: visible.height)
        // Accessibility uses the top left of the primary display as its origin.
        let right = CGRect(x: split + 4, y: primaryTop - visible.maxY, width: visible.maxX - split - 4,
                           height: visible.height)
        return (left, right)
    }

    private func arrange(_ window: NSWindow, _ app: NSRunningApplication, retries: Int,
                         active: @escaping () -> Bool, reply: @escaping (Bool, String) -> Void) {
        guard active() else { return }
        guard let screen = window.screen, let primary = NSScreen.screens.first, !app.isTerminated,
              window.isVisible, !window.styleMask.contains(.fullScreen) else {
            reply(false, "窗口状态已变化，已停止排列。")
            return
        }
        let targetApp = AXUIElementCreateApplication(app.processIdentifier)
        AXUIElementSetMessagingTimeout(targetApp, 0.4)
        var value: CFTypeRef?
        if app.isActive, AXUIElementCopyAttributeValue(targetApp, kAXFocusedWindowAttribute as CFString, &value) == .success,
           let element = value, CFGetTypeID(element) == AXUIElementGetTypeID() {
            let other = element as! AXUIElement
            let frames = Self.layout(visible: screen.visibleFrame, primaryTop: primary.frame.maxY)
            var point = frames.right.origin, size = frames.right.size
            var canMove = DarwinBoolean(false), canResize = DarwinBoolean(false)
            let positionKey = kAXPositionAttribute as CFString, sizeKey = kAXSizeAttribute as CFString
            guard frames.left.width >= window.minSize.width,
                  AXUIElementIsAttributeSettable(other, positionKey, &canMove) == .success, canMove.boolValue,
                  AXUIElementIsAttributeSettable(other, sizeKey, &canResize) == .success, canResize.boolValue,
                  let p = AXValueCreate(.cgPoint, &point), let s = AXValueCreate(.cgSize, &size) else {
                reply(false, "已打开应用。此窗口不支持并排，或可用屏幕宽度不足。")
                return
            }
            var oldSize: CFTypeRef?
            guard AXUIElementCopyAttributeValue(other, sizeKey, &oldSize) == .success, let old = oldSize,
                  AXUIElementSetAttributeValue(other, sizeKey, s) == .success else {
                reply(false, "已打开应用，未能调整其窗口大小。")
                return
            }
            guard AXUIElementSetAttributeValue(other, positionKey, p) == .success else {
                AXUIElementSetAttributeValue(other, sizeKey, old)
                reply(false, "已打开应用，未能移动其窗口。")
                return
            }
            window.setFrame(frames.left, display: true)
            reply(true, "已请求并排显示两个窗口")
        } else if retries > 0 {
            DispatchQueue.main.asyncAfter(deadline: .now()+0.18) {
                arrange(window, app, retries: retries-1, active: active, reply: reply)
            }
        } else {
            reply(false, "应用已打开，未找到可排列的前台窗口。")
        }
    }
}
