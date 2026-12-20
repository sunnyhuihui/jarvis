import AppKit
import ImageIO
import ScreenCaptureKit
import UniformTypeIdentifiers
import Vision

/// One user-selected frame. Pixels stay native unless the user explicitly approves an image draft.
enum ScreenText {
    static let limit = 3800  // Keep room for the question in a 4,000 UTF-16 unit composer.

    static func image(_ url: URL) -> CGImage? {
        guard url.isFileURL, let info = try? url.resourceValues(forKeys: [.isRegularFileKey, .fileSizeKey]),
              info.isRegularFile == true, let count = info.fileSize, count <= 20 * 1024 * 1024,
              let source = CGImageSourceCreateWithURL(url as CFURL, nil),
              let type = CGImageSourceGetType(source) as? String,
              [UTType.png, .jpeg, .heic, .tiff, .webP].contains(where: { $0.identifier == type }),
              let props = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any],
              let w = props[kCGImagePropertyPixelWidth] as? Int, let h = props[kCGImagePropertyPixelHeight] as? Int,
              w > 0, h > 0, w <= 40_000_000 / h else { return nil }
        let options: [CFString: Any] = [
            kCGImageSourceCreateThumbnailWithTransform: true, kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceThumbnailMaxPixelSize: 3200
        ]
        return CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary)
    }

    static func encode(_ frame: CGImage) -> String? {
        // Render pixels only. Do not forward the file path or the source's metadata.
        let data = NSMutableData()
        guard let dest = CGImageDestinationCreateWithData(data, UTType.png.identifier as CFString, 1, nil)
        else { return nil }
        CGImageDestinationAddImage(dest, frame, nil)
        guard CGImageDestinationFinalize(dest), data.length <= 20 * 1024 * 1024 else { return nil }
        return data.base64EncodedString()
    }

    static func recognize(_ image: CGImage) -> String? {
        let request = VNRecognizeTextRequest()
        request.recognitionLevel = .accurate
        request.recognitionLanguages = ["zh-Hans", "en-US"]
        request.usesLanguageCorrection = false
        do {
            try VNImageRequestHandler(cgImage: image).perform([request])
            return request.results?.compactMap { $0.topCandidates(1).first?.string }.joined(separator: "\n")
        } catch { return nil }
    }

    static func excerpt(_ text: String, selection: NSRange) -> String? {
        guard selection.length == 0 || NSMaxRange(selection) <= text.utf16.count else { return nil }
        let value = (selection.length > 0 ? (text as NSString).substring(with: selection) : text)
            .trimmingCharacters(in: .whitespacesAndNewlines)
        return !value.isEmpty && value.utf16.count <= limit ? value : nil
    }
}

@available(macOS 14.0, *)
private final class WindowSelection: NSObject, SCContentSharingPickerObserver {
    private let picker = SCContentSharingPicker.shared
    private var pending = true
    private var reply: ((CGImage?) -> Void)?

    func begin(_ reply: @escaping (CGImage?) -> Void) {
        self.reply = reply
        var config = SCContentSharingPickerConfiguration()
        config.allowedPickerModes = [.singleWindow]
        config.allowsChangingSelectedContent = false
        if let id = Bundle.main.bundleIdentifier { config.excludedBundleIDs = [id] }
        picker.defaultConfiguration = config
        picker.add(self)
        picker.isActive = true
        picker.present(using: .window)
    }

    func close() {
        guard reply != nil else { return }
        reply = nil
        picker.remove(self)
        picker.isActive = false
    }

    private func complete(_ image: CGImage?) {
        let send = reply
        close()
        send?(image)
    }

    func contentSharingPicker(_ picker: SCContentSharingPicker, didCancelFor stream: SCStream?) {
        DispatchQueue.main.async { self.complete(nil) }
    }

    func contentSharingPickerStartDidFailWithError(_ error: Error) {
        DispatchQueue.main.async { self.complete(nil) }
    }

    func contentSharingPicker(_ picker: SCContentSharingPicker, didUpdateWith filter: SCContentFilter,
                              for stream: SCStream?) {
        DispatchQueue.main.async {
            guard self.pending, self.reply != nil else { return }
            self.pending = false
            let size = filter.contentRect.size
            guard stream == nil, filter.style == .window, size.width > 0, size.height > 0,
                  size.width.isFinite, size.height.isFinite else { self.complete(nil); return }
            let scale = min(3200 / max(size.width, size.height), max(1, CGFloat(filter.pointPixelScale)))
            let config = SCStreamConfiguration()
            config.width = max(1, Int(size.width * scale))
            config.height = max(1, Int(size.height * scale))
            config.showsCursor = false
            config.ignoreShadowsSingleWindow = true
            SCScreenshotManager.captureImage(contentFilter: filter, configuration: config) { image, error in
                DispatchQueue.main.async { self.complete(error == nil ? image : nil) }
            }
        }
    }
}

/// Nothing leaves the native review until the user explicitly chooses a destination.
final class ScreenReader: NSObject, NSTextViewDelegate {
    typealias Reply = (_ destination: String, _ text: String) -> Void
    private weak var window: NSWindow?
    private weak var sheet: NSWindow?
    private weak var preview: NSAlert?
    private weak var editor: NSTextView?
    private var closePicker: (() -> Void)?
    private var reply: Reply?

    init(window: NSWindow, reply: @escaping Reply) {
        self.window = window
        self.reply = reply
    }

    func choose(fromFile: Bool, includeImage: Bool) {
        guard let window else { cancel(); return }
        if fromFile {
            let panel = NSOpenPanel()
            panel.title = includeImage ? "选择一张截图，先在本机预览" : "选择一张截图，在本机识别文字"
            panel.prompt = includeImage ? "预览画面" : "识别文字"
            panel.allowedContentTypes = [.png, .jpeg, .heic, .tiff, .webP]
            panel.canChooseDirectories = false
            panel.allowsMultipleSelection = false
            sheet = panel
            panel.beginSheetModal(for: window) { [weak self] response in
                guard let self, self.reply != nil else { return }
                self.sheet = nil
                guard response == .OK, let url = panel.url else { self.cancel(); return }
                self.process(includeImage) { ScreenText.image(url) }
            }
        } else if #available(macOS 14.0, *) {
            let selection = WindowSelection()
            closePicker = { selection.close() }
            selection.begin { [weak self] frame in
                guard let self, self.reply != nil else { return }
                self.closePicker = nil
                guard let frame else {
                    self.finish("", "未取到窗口。可以重新选择，或改用截图。")
                    return
                }
                self.process(includeImage) { frame }
            }
            DispatchQueue.main.asyncAfter(deadline: .now() + 90) { [weak self] in
                if self?.closePicker != nil { self?.cancel() }
            }
        } else {
            finish("", "选择窗口需要 macOS 14 及以上版本，请使用截图。")
        }
    }

    private func process(_ includeImage: Bool, _ image: @escaping () -> CGImage?) {
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            guard let frame = image() else {
                DispatchQueue.main.async { self?.finish("", "请使用 20 MB、4000 万像素以内的有效截图。") }
                return
            }
            if includeImage {
                DispatchQueue.main.async {
                    guard let self, self.reply != nil else { return }
                    self.reviewImage(frame)
                }
                return
            }
            let value = autoreleasepool { ScreenText.recognize(frame) }
            DispatchQueue.main.async {
                guard let self, self.reply != nil else { return }
                guard let value, !value.isEmpty else {
                    self.finish("", "没有识别出文字。请选清晰的内容，或尝试带图提问。")
                    return
                }
                self.review(value)
            }
        }
    }

    private func reviewImage(_ frame: CGImage) {
        guard let window, window.isVisible, !window.isMiniaturized, !NSApp.isHidden else { cancel(); return }
        let alert = NSAlert()
        alert.messageText = "把整张画面加入问答草稿？"
        alert.informativeText = "请检查画面中的隐私信息。图片会暂存在本机，尚未发送给模型。发送后，图片可能保存在会话历史中。"
        let size = NSSize(width: frame.width, height: frame.height)
        let ratio = min(480 / size.width, 300 / size.height, 1)
        let preview = NSImageView(frame: NSRect(x: 0, y: 0, width: 480, height: max(120, ratio * size.height)))
        preview.imageScaling = .scaleProportionallyDown
        preview.image = NSImage(cgImage: frame, size: size)
        alert.accessoryView = preview
        alert.addButton(withTitle: "取消")
        alert.addButton(withTitle: "加入本机草稿")
        sheet = alert.window
        NSApp.activate(ignoringOtherApps: true)
        window.makeKeyAndOrderFront(nil)
        alert.beginSheetModal(for: window) { [weak self] response in
            guard let self, self.reply != nil else { return }
            self.sheet = nil
            guard response == .alertSecondButtonReturn else { self.cancel(); return }
            DispatchQueue.global(qos: .userInitiated).async { [weak self] in
                let png = ScreenText.encode(frame)
                DispatchQueue.main.async {
                    if let png { self?.finish("picture", png) }
                    else { self?.finish("", "整图过大或无法转换，请改用较小截图或只提取文字。") }
                }
            }
        }
    }

    func textDidChange(_ notification: Notification) { updateSelection() }
    func textViewDidChangeSelection(_ notification: Notification) { updateSelection() }

    private func updateSelection() {
        guard let editor, let preview else { return }
        let range = editor.selectedRange()
        let excerpt = ScreenText.excerpt(editor.string, selection: range)
        for button in preview.buttons.dropFirst() { button.isEnabled = excerpt != nil }
        if let excerpt {
            let source = range.length == 0 ? "全文" : "选中部分"
            preview.messageText = "核对识别结果 · " + source + " \(excerpt.utf16.count) 字符"
        } else {
            preview.messageText = "请选择 1 至 3800 个字符"
        }
    }

    private func review(_ value: String) {
        guard let window, window.isVisible, !window.isMiniaturized, !NSApp.isHidden else { cancel(); return }
        let alert = NSAlert()
        alert.messageText = "核对识别结果"
        alert.informativeText = "可编辑或仅选中要用的文字（最多 3800 字符）。未选中时取用全文。请先移除隐私信息。确认后只填写草稿，不会自动保存或发送。"
        let view = NSScrollView(frame: NSRect(x: 0, y: 0, width: 424, height: 216))
        view.hasVerticalScroller = true
        view.borderType = .bezelBorder
        let editor = NSTextView(frame: NSRect(origin: .zero, size: view.contentSize))
        editor.isRichText = false
        editor.isVerticallyResizable = true
        editor.isHorizontallyResizable = false
        editor.autoresizingMask = [.width]
        editor.textContainer?.widthTracksTextView = true
        editor.textContainerInset = NSSize(width: 6, height: 8)
        editor.isAutomaticTextCompletionEnabled = false
        editor.isContinuousSpellCheckingEnabled = false
        editor.isAutomaticDataDetectionEnabled = false
        editor.font = .systemFont(ofSize: 14)
        editor.string = value
        view.documentView = editor
        alert.accessoryView = view
        alert.addButton(withTitle: "取消")
        alert.addButton(withTitle: "提取为待办")
        alert.addButton(withTitle: "放入问答框")
        editor.delegate = self
        self.editor = editor
        preview = alert
        updateSelection()
        sheet = alert.window
        NSApp.activate(ignoringOtherApps: true)
        window.makeKeyAndOrderFront(nil)
        alert.beginSheetModal(for: window) { [weak self, alert] response in
            guard let self, self.reply != nil, alert === self.preview else { return }
            self.sheet = nil
            guard response == .alertSecondButtonReturn || response == .alertThirdButtonReturn else {
                self.cancel()
                return
            }
            guard let excerpt = ScreenText.excerpt(editor.string, selection: editor.selectedRange()) else {
                self.cancel()
                return
            }
            self.finish(response == .alertSecondButtonReturn ? "batch" : "chat", excerpt)
        }
    }

    func cancel() { finish("", "已取消识别。") }

    private func finish(_ destination: String, _ text: String) {
        guard let respond = reply else { return }
        reply = nil
        closePicker?()
        if let sheet { sheet.sheetParent?.endSheet(sheet) }
        respond(destination, text)
    }
}
