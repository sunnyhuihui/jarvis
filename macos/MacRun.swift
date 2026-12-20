import AppKit
import ApplicationServices

/// The native confirmation owns the entire run. Only callbacks for the current step stay valid.
final class MacRun: NSObject {
    typealias Reply = (Bool, String) -> Void
    typealias Execute = (MacAction, @escaping () -> Bool, @escaping Reply) -> Void
    private let steps: [MacAction]
    private var reply: Reply?
    private var completed = 0
    private var panel: NSPanel?
    private var status: NSTextField?
    private var escape: Any?
    private weak var sheet: NSWindow?

    init(_ steps: [MacAction], reply: @escaping Reply) {
        self.steps = steps
        self.reply = reply
    }

    func confirm(window: NSWindow, vault: String) {
        let alert = NSAlert()
        alert.messageText = steps.count == 1 ? "允许 Jarvis 执行这一步？" : "允许 Jarvis 依次执行 \(steps.count) 步？"
        var lines = steps.enumerated().map { "\($0.offset + 1). \($0.element.label)" }
        if steps.contains(where: { $0.action == "tile" }) {
            lines.append("\n并排窗口需要在系统设置的“辅助功能”中允许 Jarvis。")
        }
        if steps.count > 1 {
            lines.append("\n中途可停止。已发给 macOS 的操作无法撤回，任一步失败将取消后续步骤。")
        }
        alert.informativeText = lines.joined(separator: "\n")
        alert.addButton(withTitle: "取消")
        alert.addButton(withTitle: "允许这一次")
        sheet = alert.window
        alert.beginSheetModal(for: window) { [weak self] result in
            guard let self, self.reply != nil else { return }
            self.sheet = nil
            guard result == .alertSecondButtonReturn, window.isVisible else {
                self.finish(false, "已取消，没有执行操作。")
                return
            }
            if self.steps.contains(where: { $0.action == "tile" }) &&
               (!AXIsProcessTrusted() || window.styleMask.contains(.fullScreen)) {
                self.finish(false, "未执行。请退出全屏，并在系统设置 → 隐私与安全性 → 辅助功能中允许 Jarvis。")
                return
            }
            if self.steps.count > 1 || self.steps[0].action == "tile" {
                self.showStop(on: window.screen)
            }
            self.start { [weak self] step, active, done in
                guard let self else { return }
                self.status?.stringValue = "\(self.completed + 1) / \(self.steps.count)    \(step.label)"
                // Make the upcoming step visible and leave a deliberate window to stop it.
                DispatchQueue.main.asyncAfter(deadline: .now() + (self.steps.count > 1 ? 1.3 : 0)) {
                    guard active() else { return }
                    guard window.isVisible, !window.isMiniaturized, !NSApp.isHidden else {
                        done(false, "Jarvis 窗口已隐藏。")
                        return
                    }
                    step.perform(window: window, vault: vault, active: active, reply: done)
                }
                DispatchQueue.main.asyncAfter(deadline: .now() + 25) {
                    if active() { done(false, "等待应用响应超时，已停止后续操作。") }
                }
            }
        }
    }

    func start(_ execute: @escaping Execute) {
        guard reply != nil, completed < steps.count else { return }
        let index = completed
        let active = { [weak self] in self?.reply != nil && self?.completed == index }
        execute(steps[index], active) { [weak self] ok, message in
            guard let self, active() else { return }
            guard ok else {
                self.finish(false, self.steps.count == 1 ? message : "第 \(index + 1) 步已停下。\(message)")
                return
            }
            self.completed += 1
            if self.completed == self.steps.count {
                self.finish(true, self.steps.count == 1 ? message : "已完成 \(self.completed) 步 Mac 操作")
            } else {
                self.start(execute)
            }
        }
    }

    private func showStop(on screen: NSScreen?) {
        let frame = NSRect(x: 0, y: 0, width: 370, height: 62)
        let panel = NSPanel(contentRect: frame, styleMask: [.titled, .nonactivatingPanel, .fullSizeContentView],
                            backing: .buffered, defer: false)
        panel.title = "Jarvis · 正在执行"
        panel.titleVisibility = .hidden
        panel.titlebarAppearsTransparent = true
        panel.level = .floating
        panel.hidesOnDeactivate = false
        panel.isMovableByWindowBackground = true
        panel.isReleasedWhenClosed = false
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        let status = NSTextField(labelWithString: "")
        status.frame = NSRect(x: 18, y: 9, width: 248, height: 22)
        status.lineBreakMode = .byTruncatingTail
        status.font = .systemFont(ofSize: 14, weight: .medium)
        let title = NSTextField(labelWithString: "Jarvis  ·  操作 Mac")
        title.frame = NSRect(x: 18, y: 34, width: 248, height: 16)
        title.textColor = .secondaryLabelColor
        title.font = .systemFont(ofSize: 11)
        let stop = NSButton(title: "停止", target: self, action: #selector(cancel))
        stop.bezelStyle = .rounded
        stop.hasDestructiveAction = true
        stop.frame = NSRect(x: 272, y: 14, width: 84, height: 34)
        for item in [title, status, stop] { panel.contentView?.addSubview(item) }
        panel.center()
        if let area = screen?.visibleFrame {
            panel.setFrameTopLeftPoint(NSPoint(x: area.midX - frame.width / 2, y: area.maxY - 22))
        }
        self.status = status
        self.panel = panel
        panel.orderFrontRegardless()
        escape = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
            if event.keyCode == 53 { self?.cancel(); return nil }
            return event
        }
    }

    @objc func cancel() {
        finish(false, "已停止，完成 \(completed)/\(steps.count) 步。已请求的操作不会撤回。")
    }

    private func finish(_ ok: Bool, _ message: String) {
        guard let respond = reply else { return }
        reply = nil
        if let sheet { sheet.sheetParent?.endSheet(sheet) }
        if let escape { NSEvent.removeMonitor(escape) }
        panel?.close()
        respond(ok, message)
    }
}
