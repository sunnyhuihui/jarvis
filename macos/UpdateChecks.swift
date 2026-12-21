import CryptoKit
import Foundation

/// Exercise the update handoff without replacing any files.
func checkUpdateService(_ settings: Settings, owned: Bool) {
    let service = Service(settings)
    defer { service.close() }
    var finished = false
    service.connect { error in
        precondition(error == nil, "temporary service did not connect")
        service.pauseForUpdate { result in
            switch result {
            case .success(let stopped): precondition(owned && stopped)
            case .failure(let error):
                precondition(!owned && error.localizedDescription.contains("独立启动"))
            }
            finished = true
        }
    }
    let limit = Date().addingTimeInterval(85)
    while !finished && Date() < limit { RunLoop.main.run(until: Date().addingTimeInterval(0.05)) }
    precondition(finished, "update handoff timeout")
    print("PASS: update service ownership (owned = \(owned))")
}

/// All requests, keys and preferences are disposable. No external services or user data.
func checkUpdates() throws {
    let temporary = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: temporary) }
    let prefs = UserDefaults(suiteName: temporary.lastPathComponent)!
    defer { prefs.removePersistentDomain(forName: temporary.lastPathComponent) }
    let key = Curve25519.Signing.PrivateKey()
    let pub = key.publicKey.rawRepresentation.base64EncodedString()
    let package = Data("test release".utf8)
    let digest = SHA256.hash(data: package).map { String(format: "%02x", $0) }.joined()
    func signed(_ version: String, product: String = "local.jarvis.knowledge.desktop") throws -> Data {
        let data = try JSONEncoder().encode(DesktopRelease(product: product, version: version, size: package.count,
                                                          sha256: digest, notes: "示例更新说明"))
        let signature = try key.signature(for: data)
        return try JSONEncoder().encode(["payload": String(decoding: data, as: UTF8.self),
                                         "signature": signature.base64EncodedString()])
    }
    let manifest = try signed("0.20.0")
    let release = try DesktopRelease.verify(manifest, publicKey: pub)
    precondition(release.newer(than: "0.9.9") && !release.newer(than: "0.20.0"))
    precondition(!release.newer(than: "1.0.0") && !release.newer(than: "invalid"))
    precondition(release.packageURL.absoluteString ==
        "https://github.com/sunnyhuihui/jarvis/releases/download/v0.20.0/Jarvis-0.20.0-release.zip")
    for bad in ["0.20.1-rc1", "0.20", "../x", "0.020.0", "0.20.00", "00.0.0", "0.21.0\n"] {
        let data = try signed(bad)
        precondition((try? DesktopRelease.verify(data, publicKey: pub)) == nil)
    }
    let foreign = try signed("1.0.0", product: "another.app")
    let altered = String(decoding: manifest, as: UTF8.self).replacingOccurrences(of: "0.20.0", with: "9.99.0")
    precondition((try? DesktopRelease.verify(foreign, publicKey: pub)) == nil)
    precondition((try? DesktopRelease.verify(Data(altered.utf8), publicKey: pub)) == nil)
    precondition((try? DesktopRelease.verify(manifest, publicKey: "invalid")) == nil)
    for bad in ["http://github.com/sunnyhuihui/jarvis/releases/download/v0.20.0/Jarvis-update.json",
                "https://github.com/other/project/releases/latest", "https://github.com.bad.example/anything",
                "https://release-assets.githubusercontent.com:9999/name",
                "https://username@github.com/sunnyhuihui/jarvis/releases/download/v0.20.0/x"] {
        precondition(!GitHubTransfer.permits(URL(string: bad)!))
    }
    precondition(GitHubTransfer.permits(release.packageURL))
    precondition(GitHubTransfer.permits(URL(string:"https://release-assets.githubusercontent.com/github-production-release-asset/1495068322/asset?sig=test")!))
    var requests: [URL] = []
    var answers: [GitHubTransfer.Reply] = []
    var cancellations = 0
    func checker() -> UpdateFeed {
        UpdateFeed(current: "0.19.0", publicKey: pub, cache: temporary, defaults: prefs) { url, _, _, done in
            requests.append(url)
            answers.append(done)
            return { cancellations += 1 }
        }
    }
    let first = checker()
    precondition(first.automatic)
    first.launch()
    first.launch()
    first.check()
    precondition(requests == [DesktopRelease.latest])
    answers.removeFirst()(.success(try signed("0.19.0")))
    guard case .current = first.state else { fatalError("already current") }
    first.launch()
    precondition(requests.count == 1)
    first.automatic = false
    let second = checker()
    second.launch()
    precondition(!second.automatic && requests.count == 1)
    second.check()
    answers.removeFirst()(.success(manifest))
    precondition(requests.last == release.packageURL)
    answers.removeFirst()(.success(Data("damaged".utf8)))
    guard case .failed = second.state else { fatalError("hash mismatch ignored") }
    second.check()
    answers.removeFirst()(.success(manifest))
    answers.removeFirst()(.success(package))
    guard case .ready(let ready, let file) = second.state else { fatalError("not staged") }
    let actual = try Data(contentsOf: file)
    precondition(ready.notes == "示例更新说明" && actual == package)
    second.automatic = true
    let third = checker()
    third.launch()
    answers.removeFirst()(.success(manifest))
    guard case .ready = third.state else { fatalError("did not reuse valid cache") }
    try Data("corrupt".utf8).write(to: file)
    third.check()
    answers.removeFirst()(.success(manifest))
    precondition(requests.last == release.packageURL)
    third.cancel()
    answers.removeFirst()(.success(package))
    precondition(cancellations == 1)
    guard case .idle = third.state else { fatalError("late callback after cancel") }
    third.check()
    answers.removeFirst()(.failure(URLError(.notConnectedToInternet)))
    guard case .failed = third.state else { fatalError("offline status") }
    third.check()
    answers.removeFirst()(.success(try signed("0.18.0")))
    guard case .current = third.state else { fatalError("downgrade") }
    print("PASS: update preferences, launch once, manual checks, signed releases, cache, cancellation and offline retry")
}
