import CryptoKit
import Foundation

struct Settings: Codable {
    var executable: String
    var vault: String
    var port: Int
    var embeddings: String?

    static let location = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Application Support/Jarvis/desktop.json")

    var origin: URL { URL(string: "http://127.0.0.1:\(port)")! }

    func accepts(_ url: URL) -> Bool {
        url.scheme == "http" && url.host == "127.0.0.1" && url.port == port &&
            url.user == nil && url.password == nil
    }

    static func load(_ file: URL) throws -> Settings {
        let settings = try JSONDecoder().decode(Settings.self, from: Data(contentsOf: file))
        guard (1...65535).contains(settings.port) else { throw DesktopError("请使用有效的本地端口。") }
        func expand(_ input: String) throws -> String {
            let path = (input as NSString).expandingTildeInPath
            guard path.hasPrefix("/"), !path.contains("\0") else {
                throw DesktopError("配置中的路径须为绝对路径或以 ~/ 开头的路径。")
            }
            return path
        }
        // Pass the same resolved path to the CLI and to the identity check.
        let vault = try expand(settings.vault)
        var directory: ObjCBool = false
        guard FileManager.default.fileExists(atPath: vault, isDirectory: &directory),
              directory.boolValue, let resolved = realpath(vault, nil) else {
            throw DesktopError("找不到知识库目录，请检查配置和文件读取权限。")
        }
        defer { free(resolved) }
        return try Settings(executable: expand(settings.executable), vault: String(cString: resolved),
                            port: settings.port, embeddings: settings.embeddings.map(expand))
    }

    var vaultID: String {
        SHA256.hash(data: Data(vault.utf8)).map { String(format: "%02x", $0) }.joined()
    }

    func matches(_ data: Data) -> Bool {
        struct Identity: Decodable {
            let app: String
            let vault_id: String
            let demo: Bool
            let version: String
        }
        guard let identity = try? JSONDecoder().decode(Identity.self, from: data),
              identity.app == "jarvis-local-kb", !identity.demo else { return false }
        if let version = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String,
           version != identity.version { return false }
        return identity.vault_id == vaultID
    }
}

struct DesktopError: LocalizedError {
    let errorDescription: String?
    init(_ message: String) { errorDescription = message }
}

/// All lifecycle callbacks are serialized on the main queue. Never signal a process by a saved PID.
final class Service: NSObject, URLSessionTaskDelegate {
    let settings: Settings
    private var child: Process?
    private var closed = false
    private var deadline = Date()
    private lazy var session: URLSession = {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.connectionProxyDictionary = [:]
        configuration.httpShouldSetCookies = false
        configuration.timeoutIntervalForRequest = 3
        configuration.timeoutIntervalForResource = 5
        return URLSession(configuration: configuration, delegate: self, delegateQueue: .main)
    }()

    init(_ settings: Settings) { self.settings = settings }

    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest,
                    completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }

    private func launch() throws {
        guard FileManager.default.isExecutableFile(atPath: settings.executable) else {
            throw DesktopError("请安装 Jarvis 命令行工具，并检查 executable 的路径。")
        }
        let process = Process()
        process.executableURL = URL(fileURLWithPath: settings.executable)
        process.arguments = ["--vault", settings.vault, "serve", "--port", String(settings.port)]
            + (settings.embeddings.map { ["--embeddings", $0] } ?? [])
        let helper = Bundle.main.bundleURL.appendingPathComponent("Contents/Helpers/Recognize")
        if FileManager.default.isExecutableFile(atPath: helper.path) {
            var env = ProcessInfo.processInfo.environment
            env["JARVIS_VISION_HELPER"] = helper.path
            process.environment = env
        }
        process.standardInput = FileHandle.nullDevice
        process.standardOutput = FileHandle.nullDevice
        process.standardError = FileHandle.nullDevice
        process.currentDirectoryURL = URL(fileURLWithPath: "/")
        try process.run()
        child = process
    }

    func connect(_ completion: @escaping (Error?) -> Void) {
        if child?.isRunning == false { child = nil }
        deadline = Date().addingTimeInterval(60)
        probe(completion)
    }

    private func probe(_ completion: @escaping (Error?) -> Void) {
        guard !closed else { return }
        var request = URLRequest(url: settings.origin.appendingPathComponent("api/desktop"))
        request.setValue("1", forHTTPHeaderField: "X-Jarvis")
        session.dataTask(with: request) { [self] data, response, error in
            guard !closed else { return }
            if let error = error as? URLError, error.code == .cannotConnectToHost {
                if let process = child {
                    guard process.isRunning && Date() < deadline else {
                        completion(DesktopError("启动本地服务失败。请检查命令行工具、知识库和端口配置。"))
                        return
                    }
                } else {
                    do { try launch() } catch { completion(error); return }
                }
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) { self.probe(completion) }
                return
            }
            guard error == nil, let http = response as? HTTPURLResponse, http.statusCode == 200,
                  let data = data, settings.matches(data) else {
                completion(DesktopError("端口 \(settings.port) 上的服务无法确认是所选知识库。请检查端口、库目录和 Jarvis 版本。"))
                return
            }
            completion(nil)
        }.resume()
    }

    func loadAgenda(_ reply: @escaping (Data?) -> Void) {
        var request = URLRequest(url: settings.origin.appendingPathComponent("api/planner/notifications"))
        request.setValue("1", forHTTPHeaderField: "X-Jarvis")
        session.dataTask(with: request) { [weak self] data, response, error in
            guard self?.closed == false else { return }
            reply(error == nil && (response as? HTTPURLResponse)?.statusCode == 200 ? data : nil)
        }.resume()
    }

    func installUpdate(_ release: DesktopRelease, file: URL, completion: @escaping (Error?) -> Void) {
        let manager = FileManager.default
        let location = manager.homeDirectoryForCurrentUser.appendingPathComponent("Applications/Jarvis.app")
        let entry = URL(fileURLWithPath: settings.executable).resolvingSymlinksInPath()
        let bin = entry.deletingLastPathComponent()
        let python = bin.appendingPathComponent("python")
        guard Bundle.main.bundleURL.standardizedFileURL.path == location.standardizedFileURL.path,
              let current = Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String,
              release.newer(than: current), let helper = Bundle.main.url(forResource: "update", withExtension: "py"),
              entry.lastPathComponent == "jarvis", bin.lastPathComponent == "bin",
              manager.isExecutableFile(atPath: python.path),
              manager.fileExists(atPath: bin.deletingLastPathComponent().appendingPathComponent("pyvenv.cfg").path)
        else {
            completion(DesktopError("当前安装位置或 Python 环境不支持自动升级。请点「显示安装包」按随包说明更新。"))
            return
        }
        let process = Process()
        process.executableURL = python
        process.arguments = ["-I", "-B", helper.path, file.path, release.sha256, current,
                             release.version, String(settings.port)]
        process.currentDirectoryURL = URL(fileURLWithPath: "/")
        process.standardInput = FileHandle.nullDevice
        process.standardOutput = FileHandle.nullDevice
        process.standardError = FileHandle.nullDevice
        process.environment = ProcessInfo.processInfo.environment.filter {
            ["HOME", "PATH", "LANG", "TMPDIR"].contains($0.key)
        }
        pauseForUpdate { [self] result in
            switch result {
            case .failure(let error): completion(error)
            case .success(let resume):
                let failed = {
                    let issue = DesktopError("更新未完成。请检查虚拟环境和磁盘空间，或点「显示安装包」手动更新。")
                    if resume { self.connect { completion($0 ?? issue) } }
                    else { completion(issue) }
                }
                process.terminationHandler = { task in
                    DispatchQueue.main.async {
                        if task.terminationStatus == 0 { completion(nil) } else { failed() }
                    }
                }
                do { try process.run() }
                catch { failed() }
            }
        }
    }

    /// Stop only the child we own. A separately started server must be stopped by its owner.
    func pauseForUpdate(_ completion: @escaping (Result<Bool, Error>) -> Void) {
        var request = URLRequest(url: settings.origin.appendingPathComponent("api/tasks"))
        request.setValue("1", forHTTPHeaderField: "X-Jarvis")
        session.dataTask(with: request) { [self] data, response, error in
            guard !closed else { return }
            guard let process = child, process.isRunning else {
                if (error as? URLError)?.code == .cannotConnectToHost { completion(.success(false)) }
                else {
                    completion(.failure(DesktopError("请先停止独立启动的 Jarvis 服务（端口 \(settings.port)），再点「安装并重启」。")))
                }
                return
            }
            struct History: Decodable {
                struct Job: Decodable { let state: String }
                let jobs: [Job]
            }
            guard error == nil, (response as? HTTPURLResponse)?.statusCode == 200, let bytes = data,
                  let history = try? JSONDecoder().decode(History.self, from: bytes) else {
                completion(.failure(DesktopError("未能确认本机服务的状态，请稍后重试。")))
                return
            }
            guard !history.jobs.contains(where: { ["queued", "running", "pausing"].contains($0.state) }) else {
                completion(.failure(DesktopError("知识整理任务尚未结束。请先等待完成或暂停，再安装更新。")))
                return
            }
            process.terminate()
            let deadline = Date().addingTimeInterval(20)
            func waitForExit() {
                if !process.isRunning {
                    self.child = nil
                    completion(.success(true))
                } else if Date() >= deadline {
                    completion(.failure(DesktopError("服务仍在退出，未开始安装。请稍后重试。")))
                } else {
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.15, execute: waitForExit)
                }
            }
            waitForExit()
        }.resume()
    }

    func close() {
        closed = true
        session.invalidateAndCancel()
        if let process = child, process.isRunning { process.terminate() }
    }
}
