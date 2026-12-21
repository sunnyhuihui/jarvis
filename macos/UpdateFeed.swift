import CryptoKit
import Foundation

struct DesktopRelease: Codable {
    static let repository = "https://github.com/sunnyhuihui/jarvis/releases"
    static let latest = URL(string: repository + "/latest/download/Jarvis-update.json")!
    static let maximumSize = 128 * 1024 * 1024
    let product, version: String
    let size: Int
    let sha256, notes: String

    var packageURL: URL {
        URL(string: Self.repository + "/download/v\(version)/Jarvis-\(version)-release.zip")!
    }

    private static func parts(_ text: String) -> [Int]? {
        let components = text.components(separatedBy: ".")
        guard components.count == 3, components.allSatisfy({ $0.utf8.count <= 8 }) else { return nil }
        let values = components.compactMap { Int($0) }
        guard values.count == 3, values.allSatisfy({ $0 >= 0 }),
              values.map(String.init) == components else { return nil }
        return values
    }

    func newer(than current: String) -> Bool {
        guard let old = Self.parts(current), let next = Self.parts(version) else { return false }
        return old.lexicographicallyPrecedes(next)
    }

    static func verify(_ data: Data, publicKey: String) throws -> DesktopRelease {
        struct Envelope: Decodable { let payload: String; let signature: Data }
        let error = DesktopError("更新清单未通过签名或版本校验。未安装任何文件。")
        guard data.count <= 32768, let raw = Data(base64Encoded: publicKey),
              let key = try? Curve25519.Signing.PublicKey(rawRepresentation: raw),
              let envelope = try? JSONDecoder().decode(Envelope.self, from: data),
              key.isValidSignature(envelope.signature, for: Data(envelope.payload.utf8)),
              let item = try? JSONDecoder().decode(Self.self, from: Data(envelope.payload.utf8)),
              item.product == "local.jarvis.knowledge.desktop", parts(item.version) != nil,
              (1...maximumSize).contains(item.size), item.sha256.utf8.count == 64,
              item.sha256.allSatisfy({ "0123456789abcdef".contains($0) }),
              !item.notes.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
              item.notes.utf8.count <= 12000 else { throw error }
        return item
    }

    func matches(_ data: Data) -> Bool {
        data.count == size && SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined() == sha256
    }
}

/// One bounded HTTPS request. No cookies, credentials, referrer or permanent session cache.
final class GitHubTransfer: NSObject, URLSessionDataDelegate, @unchecked Sendable {
    typealias Reply = (Result<Data, Error>) -> Void
    typealias Loader = (URL, Int, @escaping (Int) -> Void, @escaping Reply) -> () -> Void
    private let limit: Int
    private let progress: (Int) -> Void
    private let done: Reply
    private var received = Data()
    private var rejected = false

    private init(limit: Int, progress: @escaping (Int) -> Void, done: @escaping Reply) {
        self.limit = limit
        self.progress = progress
        self.done = done
    }

    static func permits(_ url: URL) -> Bool {
        guard url.scheme == "https", url.user == nil, url.password == nil,
              url.port == nil || url.port == 443 else { return false }
        switch url.host {
        case "github.com":
            return url.path.hasPrefix("/sunnyhuihui/jarvis/releases/download/") || url == DesktopRelease.latest
        case "release-assets.githubusercontent.com", "objects.githubusercontent.com":
            return url.path.hasPrefix("/github-production-release-asset/")
        default: return false
        }
    }

    static func start(url: URL, limit: Int, progress: @escaping (Int) -> Void,
                      done: @escaping Reply) -> () -> Void {
        let config = URLSessionConfiguration.ephemeral
        config.urlCredentialStorage = nil
        config.httpCookieStorage = nil
        config.httpShouldSetCookies = false
        config.urlCache = nil
        config.requestCachePolicy = .reloadIgnoringLocalCacheData
        config.timeoutIntervalForRequest = 20
        config.timeoutIntervalForResource = url == DesktopRelease.latest ? 35 : 300
        let delegate = GitHubTransfer(limit: limit, progress: progress, done: done)
        let session = URLSession(configuration: config, delegate: delegate, delegateQueue: .main)
        var request = URLRequest(url: url)
        request.setValue("Jarvis-Update", forHTTPHeaderField: "User-Agent")
        let task = session.dataTask(with: request)
        task.resume()
        return { task.cancel() }
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
        guard let url = request.url, Self.permits(url) else { completionHandler(nil); return }
        var next = request
        next.setValue(nil, forHTTPHeaderField: "Referer")
        completionHandler(next)
    }

    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive response: URLResponse,
                    completionHandler: @escaping (URLSession.ResponseDisposition) -> Void) {
        rejected = (response as? HTTPURLResponse)?.statusCode != 200 ||
            response.expectedContentLength > Int64(limit) || response.url.map(Self.permits) != true
        completionHandler(rejected ? .cancel : .allow)
    }

    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) {
        guard received.count + data.count <= limit else { rejected = true; dataTask.cancel(); return }
        received.append(data)
        progress(received.count)
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        session.finishTasksAndInvalidate()
        if rejected { done(.failure(DesktopError("GitHub 未返回预期的版本文件。请稍后重试。"))) }
        else if let error = error { done(.failure(error)) }
        else { done(.success(received)) }
    }
}

/// All transitions occur on the main queue. A cancelled request cannot publish a late result.
final class UpdateFeed {
    enum State {
        case idle, checking, current
        case downloading(DesktopRelease, Int)
        case ready(DesktopRelease, URL)
        case failed(String)
    }

    let current: String
    private let publicKey: String
    private let cache: URL
    private let defaults: UserDefaults
    private let load: GitHubTransfer.Loader
    private var launched = false
    private var requestID = UUID()
    private var stop: (() -> Void)?
    private(set) var state = State.idle { didSet { changed?(state) } }
    var changed: ((State) -> Void)?

    var automatic: Bool {
        get { defaults.object(forKey: "checkUpdatesOnLaunch") as? Bool ?? true }
        set { defaults.set(newValue, forKey: "checkUpdatesOnLaunch") }
    }

    init(current: String, publicKey: String, cache: URL, defaults: UserDefaults = .standard,
         load: @escaping GitHubTransfer.Loader = GitHubTransfer.start) {
        self.current = current
        self.publicKey = publicKey
        self.cache = cache
        self.defaults = defaults
        self.load = load
    }

    func launch() {
        guard !launched else { return }
        launched = true
        if automatic { check() }
    }

    func cancel() {
        requestID = UUID()
        stop?()
        stop = nil
        state = .idle
    }

    func check() {
        guard stop == nil else { return }
        let id = UUID()
        requestID = id
        state = .checking
        stop = load(DesktopRelease.latest, 32768, { _ in }) { [weak self] result in
            guard let self = self, self.requestID == id else { return }
            self.stop = nil
            do {
                let item = try DesktopRelease.verify(result.get(), publicKey: self.publicKey)
                if item.newer(than: self.current) { self.download(item, id: id) }
                else { self.state = .current }
            } catch { self.fail(error) }
        }
    }

    private func download(_ item: DesktopRelease, id: UUID) {
        let file = cache.appendingPathComponent(item.packageURL.lastPathComponent)
        if let info = try? file.resourceValues(forKeys: [.fileSizeKey, .isRegularFileKey, .isSymbolicLinkKey]),
           info.isRegularFile == true, info.isSymbolicLink != true, info.fileSize == item.size,
           let saved = try? Data(contentsOf: file), item.matches(saved) {
            state = .ready(item, file)
            return
        }
        state = .downloading(item, 0)
        var lastPercent = 0
        stop = load(item.packageURL, item.size, { [weak self] bytes in
            guard let self = self, self.requestID == id else { return }
            let percent = 100 * bytes / item.size
            guard percent != lastPercent else { return }
            lastPercent = percent
            self.state = .downloading(item, bytes)
        }) { [weak self] result in
            guard let self = self, self.requestID == id else { return }
            self.stop = nil
            do {
                let data = try result.get()
                guard item.matches(data) else {
                    throw DesktopError("下载文件与发布者签名中的校验值不一致，已拒绝安装。")
                }
                try FileManager.default.createDirectory(at: self.cache, withIntermediateDirectories: true,
                                                        attributes: [.posixPermissions: 0o700])
                try data.write(to: file, options: .atomic)
                self.state = .ready(item, file)
            } catch { self.fail(error) }
        }
    }

    private func fail(_ error: Error) {
        if let issue = error as? DesktopError { state = .failed(issue.localizedDescription) }
        else if error is URLError { state = .failed("暂时无法连接到 GitHub。请检查网络后重试。") }
        else { state = .failed("无法保存更新文件，请检查存储空间与文件权限。") }
    }
}
