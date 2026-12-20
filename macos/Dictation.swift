import AVFoundation
import Speech

/// On-device fallback when no local Whisper installation is configured. Never route to a cloud recognizer.
final class Dictation {
    private var input: AVAudioEngine?
    private var recognition: SFSpeechRecognitionTask?
    private var request: SFSpeechAudioBufferRecognitionRequest?
    private var token: UUID?
    private var text = ""
    private var report: ((String, String) -> Void)?

    func start(_ send: @escaping (String, String) -> Void) {
        cancel()
        let session = UUID()
        token = session
        report = send
        guard let recognizer = SFSpeechRecognizer(locale: Locale(identifier: "zh-CN")),
              recognizer.supportsOnDeviceRecognition else {
            finish(error: "当前 Mac 未提供本机中文听写，请在系统键盘设置中启用中文听写，或安装本机 Whisper。")
            return
        }
        SFSpeechRecognizer.requestAuthorization { status in
            DispatchQueue.main.async {
                guard self.token == session else { return }
                guard status == .authorized else {
                    self.finish(error: "请在系统设置 → 隐私与安全性 → 语音识别中允许 Jarvis。")
                    return
                }
                AVCaptureDevice.requestAccess(for: .audio) { allowed in
                    DispatchQueue.main.async {
                        guard self.token == session else { return }
                        guard allowed else {
                            self.finish(error: "请在系统设置 → 隐私与安全性 → 麦克风中允许 Jarvis。")
                            return
                        }
                        self.listen(recognizer, session: session)
                    }
                }
            }
        }
    }

    private func listen(_ recognizer: SFSpeechRecognizer, session: UUID) {
        let engine = AVAudioEngine()
        let node = engine.inputNode
        let format = node.outputFormat(forBus: 0)
        guard recognizer.isAvailable, recognizer.supportsOnDeviceRecognition,
              format.sampleRate > 0, format.channelCount > 0 else {
            finish(error: "本机中文识别或麦克风不可用，请检查输入设备与听写语言。")
            return
        }
        let audio = SFSpeechAudioBufferRecognitionRequest()
        audio.requiresOnDeviceRecognition = true
        audio.shouldReportPartialResults = true
        audio.addsPunctuation = true
        request = audio
        recognition = recognizer.recognitionTask(with: audio) { result, error in
            DispatchQueue.main.async {
                guard self.token == session else { return }
                if let result = result {
                    self.text = result.bestTranscription.formattedString
                    if result.isFinal { self.finish(); return }
                    self.report?("partial", self.text)
                }
                if error != nil { self.finish(error: "听写中断，请检查中文听写资源后重试。") }
            }
        }
        input = engine
        node.installTap(onBus: 0, bufferSize: 1024, format: format) { buffer, _ in audio.append(buffer) }
        engine.prepare()
        do {
            try engine.start()
            report?("start", "")
        } catch {
            finish(error: "无法启动麦克风，请检查输入设备。")
            return
        }
        DispatchQueue.main.asyncAfter(deadline: .now()+60) { [weak self] in
            if self?.token == session { self?.stop() }
        }
    }

    private func silence() {
        guard let engine = input else { return }
        input = nil
        engine.stop()
        engine.inputNode.removeTap(onBus: 0)
        request?.endAudio()
    }

    func stop() {
        guard let session = token, input != nil else { return }
        silence()
        recognition?.finish()
        DispatchQueue.main.asyncAfter(deadline: .now()+4) { [weak self] in
            if self?.token == session { self?.finish() }
        }
    }

    func cancel() {
        token = nil
        silence()
        recognition?.cancel()
        recognition = nil
        request = nil
        text = ""
        report = nil
    }

    private func finish(error: String? = nil) {
        if !text.isEmpty { report?("result", text) }
        else { report?("error", error ?? "没有听清，请再说一次。") }
        cancel()
    }
}
