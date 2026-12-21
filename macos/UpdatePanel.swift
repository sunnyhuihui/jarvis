import AppKit

/// A native sheet. The web client may request a check, never an installation.
final class UpdatePanel: NSPanel {
    private let feed: UpdateFeed
    private weak var owner: NSWindow?
    private let icon = NSImageView()
    private let heading = NSTextField(labelWithString: "")
    private let version = NSTextField(labelWithString: "")
    private let message = NSTextField(wrappingLabelWithString: "")
    private let notes = NSTextView()
    private let scroll = NSScrollView()
    private let meter = NSProgressIndicator()
    private let automatic = NSButton(checkboxWithTitle: "启动时自动检查并下载更新", target: nil, action: nil)
    private let page = NSButton(title: "查看发布页", target: nil, action: nil)
    private let later = NSButton(title: "稍后", target: nil, action: nil)
    private let primary = NSButton(title: "检查更新", target: nil, action: nil)
    let autoItem = NSMenuItem(title: "启动时自动检查更新", action: nil, keyEquivalent: "")
    var onInstall: ((DesktopRelease, URL) -> Void)?
    private var pending = false
    private(set) var installing = false

    init(feed: UpdateFeed) {
        self.feed = feed
        super.init(contentRect: NSRect(x: 0, y: 0, width: 480, height: 232),
                   styleMask: [.titled, .fullSizeContentView], backing: .buffered, defer: false)
        title = "Jarvis 软件更新"
        titleVisibility = .hidden
        titlebarAppearsTransparent = true
        isReleasedWhenClosed = false
        isMovable = false
        icon.image = NSApp.applicationIconImage
        icon.imageScaling = .scaleProportionallyUpOrDown
        heading.font = .systemFont(ofSize: 19, weight: .semibold)
        version.font = .systemFont(ofSize: 13)
        version.textColor = .secondaryLabelColor
        message.font = .systemFont(ofSize: 13)
        message.maximumNumberOfLines = 2
        notes.isEditable = false
        notes.isSelectable = true
        notes.isRichText = false
        notes.drawsBackground = false
        notes.textContainerInset = NSSize(width: 9, height: 9)
        notes.textContainer?.widthTracksTextView = true
        notes.autoresizingMask = .width
        notes.font = .systemFont(ofSize: 13)
        notes.textColor = .labelColor
        notes.setAccessibilityLabel("本次更新说明")
        scroll.drawsBackground = true
        scroll.backgroundColor = .controlBackgroundColor
        scroll.hasVerticalScroller = true
        scroll.autohidesScrollers = true
        scroll.wantsLayer = true
        scroll.layer?.cornerRadius = 9
        scroll.documentView = notes
        meter.style = .bar
        meter.minValue = 0
        meter.setAccessibilityLabel("下载进度")
        automatic.font = .systemFont(ofSize: 12)
        automatic.target = self
        automatic.action = #selector(toggleAutomatic(_:))
        autoItem.target = self
        autoItem.action = automatic.action
        syncPreference()
        primary.target = self
        primary.action = #selector(proceed)
        primary.bezelColor = .systemOrange
        later.target = self
        later.action = #selector(dismissPanel)
        later.keyEquivalent = "\u{1b}"
        page.target = self
        page.action = #selector(showReleasePage)
        page.bezelStyle = .inline
        page.isBordered = false
        page.contentTintColor = .linkColor
        for view in [icon, heading, version, message, scroll, meter, automatic, page, later, primary] as [NSView] {
            contentView?.addSubview(view)
        }
        feed.changed = { [weak self] state in
            guard let self = self else { return }
            if self.sheetParent != nil { self.render(state) }
            else {
                switch state {
                case .downloading(_, 0), .ready:
                    self.pending = true
                    self.showPending()
                case .failed: self.pending = false
                default: break
                }
            }
        }
    }

    func launch(in window: NSWindow) {
        owner = window
        feed.launch()
    }

    func showPending() {
        guard pending, NSApp.isActive, let window = owner, window.isVisible,
              !window.isMiniaturized, window.attachedSheet == nil else { return }
        present(in: window)
    }

    func manual(in window: NSWindow) {
        guard !installing, window.attachedSheet == nil else { return }
        owner = window
        pending = false
        feed.check()
        present(in: window)
    }

    private func present(in window: NSWindow) {
        pending = false
        appearance = window.appearance
        render(feed.state)
        window.beginSheet(self)
    }

    private func syncPreference() {
        automatic.state = feed.automatic ? .on : .off
        autoItem.state = automatic.state
    }

    @objc private func toggleAutomatic(_ sender: Any) {
        feed.automatic.toggle()
        syncPreference()
        if !feed.automatic && sheetParent == nil {
            pending = false
            feed.cancel()
        }
    }

    @objc private func showReleasePage() {
        let path: String
        switch feed.state {
        case .ready(_, let file):
            NSWorkspace.shared.activateFileViewerSelecting([file])
            return
        case .downloading(let item, _): path = "/tag/v" + item.version
        default: path = "/latest"
        }
        NSWorkspace.shared.open(URL(string: DesktopRelease.repository + path)!)
    }

    @objc private func dismissPanel() {
        guard !installing else { return }
        feed.cancel()
        sheetParent?.endSheet(self)
    }

    @objc private func proceed() {
        guard !installing else { return }
        switch feed.state {
        case .ready(let item, let file):
            installing = true
            render(feed.state)
            onInstall?(item, file)
        case .failed: feed.check()
        case .current: dismissPanel()
        default: break
        }
    }

    func installFailed(_ reason: String) {
        installing = false
        render(feed.state)
        message.textColor = .systemRed
        message.stringValue = reason
    }

    private func render(_ state: UpdateFeed.State) {
        var item: DesktopRelease?
        var activity = false
        var bytes: Int?
        primary.isHidden = false
        later.isHidden = false
        later.isEnabled = !installing
        automatic.isEnabled = !installing
        page.isEnabled = !installing
        page.title = "查看发布页"
        message.textColor = .labelColor
        later.title = "取消"
        switch state {
        case .checking, .idle:
            heading.stringValue = "正在检查更新…"
            message.stringValue = "正在连接 GitHub，检查 Jarvis 最新正式版。"
            primary.isHidden = true
            activity = true
        case .current:
            heading.stringValue = "Jarvis 已是最新版本"
            message.stringValue = "当前没有可安装的新版。你可以随时从 Jarvis 菜单再次检查。"
            primary.title = "完成"
            later.isHidden = true
        case .failed(let error):
            heading.stringValue = "暂时无法更新"
            message.stringValue = error
            primary.title = "重试"
            later.title = "关闭"
        case .downloading(let release, let count):
            item = release
            heading.stringValue = "发现 Jarvis 新版本"
            bytes = count
            message.stringValue = "正在下载更新包，完成后将核对签名和文件内容。"
            primary.isHidden = true
            later.title = "取消下载"
        case .ready(let release, _):
            item = release
            page.title = "显示安装包"
            heading.stringValue = installing ? "正在更新 Jarvis…" : "新版本已准备好"
            message.stringValue = installing ? "正在更新应用和本机服务，请勿关机。" :
                "更新包已通过校验。请先保存工作，安装完成后 Jarvis 会自动重启。"
            later.title = "稍后"
            primary.title = "安装并重启"
            primary.isHidden = installing
            activity = installing
        }
        version.stringValue = "当前版本  v" + feed.current
        if let item = item {
            let size = ByteCountFormatter.string(fromByteCount: Int64(item.size), countStyle: .file)
            version.stringValue = "v\(feed.current)   →   v\(item.version)     ·     \(size)"
            if notes.string != item.notes {
                notes.string = item.notes
                notes.scrollToBeginningOfDocument(nil)
            }
        }
        let height: CGFloat = item == nil ? 232 : 372
        if frame.height != height {
            setFrame(NSRect(x: frame.minX, y: frame.maxY - height, width: 480, height: height), display: false)
        }
        icon.frame = NSRect(x: 20, y: height - 80, width: 60, height: 60)
        heading.frame = NSRect(x: 92, y: height - 51, width: 365, height: 26)
        version.frame = NSRect(x: 92, y: height - 74, width: 365, height: 20)
        scroll.isHidden = item == nil
        scroll.frame = NSRect(x: 24, y: 157, width: 432, height: 123)
        notes.setFrameSize(NSSize(width: scroll.contentSize.width, height: max(notes.frame.height, 123)))
        meter.frame = NSRect(x: 24, y: 135, width: 432, height: 14)
        meter.isHidden = !activity && bytes == nil
        meter.isIndeterminate = activity
        if activity { meter.startAnimation(nil) } else { meter.stopAnimation(nil) }
        if let bytes = bytes, let item = item {
            meter.maxValue = Double(item.size)
            meter.doubleValue = Double(bytes)
        }
        message.frame = NSRect(x: 24, y: 91, width: 432, height: 40)
        automatic.frame = NSRect(x: 22, y: 66, width: 340, height: 21)
        page.frame = NSRect(x: 15, y: 20, width: 88, height: 28)
        primary.frame = NSRect(x: 328, y: 15, width: 136, height: 36)
        later.frame = NSRect(x: primary.isHidden ? 350 : 222, y: 15, width: 112, height: 36)
    }
}
