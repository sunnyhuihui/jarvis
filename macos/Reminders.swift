import AppKit
import UserNotifications

/// Titles, note content and project names never enter the system notification queue.
struct AgendaSchedule: Decodable {
    struct Fire: Decodable {
        let id: String
        let at: String
        let kind: String
    }
    let vault_id: String
    let enabled: Bool
    let schedule: [Fire]
    static func prefix(_ vault: String) -> String { "jarvis.agenda." + vault + "." }

    func requests(vaultID: String, now: Date) throws -> [String: UNNotificationRequest] {
        guard vaultID == vault_id, schedule.count <= 48 else { throw DesktopError("待办与当前知识库不匹配。") }
        guard enabled else { return [:] }
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(secondsFromGMT: 8 * 3600)!
        let formatter = DateFormatter()
        formatter.calendar = calendar
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.dateFormat = "yyyy-MM-dd'T'HH:mm"
        formatter.timeZone = calendar.timeZone
        var result: [String: UNNotificationRequest] = [:]
        for fire in schedule {
            guard fire.id.count == 32, fire.id.allSatisfy({ $0.isASCII && $0.isHexDigit }),
                  ["todo", "briefing", "health", "morning", "evening"].contains(fire.kind),
                  let date = formatter.date(from: fire.at), formatter.string(from: date) == fire.at else {
                throw DesktopError("提醒时间或类型无效。")
            }
            if date <= now { continue }
            let content = UNMutableNotificationContent()
            content.title = "Jarvis"
            content.body = fire.kind == "todo" ? "有一项待办到时间了。打开个人助理查看。" : "定时任务已到执行时间。打开个人助理查看进度。"
            content.sound = .default
            let parts = calendar.dateComponents([.year, .month, .day, .hour, .minute, .timeZone], from: date)
            let trigger = UNCalendarNotificationTrigger(dateMatching: parts, repeats: false)
            let identifier = Self.prefix(vaultID) + fire.id + "." + fire.at + "." + fire.kind
            result[identifier] = UNNotificationRequest(identifier: identifier, content: content, trigger: trigger)
        }
        return result
    }
}

final class Reminders: NSObject, UNUserNotificationCenterDelegate {
    private let service: Service
    private let center = UNUserNotificationCenter.current()
    private let preference: String
    private var timer: Timer?
    private var generation = 0
    private let status: (String) -> Void
    private let reveal: () -> Void

    init(_ service: Service, status: @escaping (String) -> Void, reveal: @escaping () -> Void) {
        self.service = service
        self.preference = "localNotifications." + service.settings.vaultID
        self.status = status
        self.reveal = reveal
        super.init()
        center.delegate = self
        timer = Timer.scheduledTimer(withTimeInterval: 20, repeats: true) { [weak self] _ in
            if let self = self, self.active { self.sync() }
        }
        timer?.tolerance = 2
    }

    private var active: Bool { UserDefaults.standard.bool(forKey: preference) }

    func enable() {
        center.getNotificationSettings { settings in
            DispatchQueue.main.async {
                if settings.authorizationStatus == .denied {
                    self.status("denied")
                    if let url = URL(string: "x-apple.systempreferences:com.apple.Notifications-Settings.extension") {
                        NSWorkspace.shared.open(url)
                    }
                    return
                }
                self.center.requestAuthorization(options: [.alert, .sound]) { granted, error in
                    DispatchQueue.main.async {
                        guard error == nil else { self.status("error"); return }
                        UserDefaults.standard.set(granted, forKey: self.preference)
                        if granted { self.sync() } else { self.status("denied") }
                    }
                }
            }
        }
    }

    func disable() {
        UserDefaults.standard.set(false, forKey: preference)
        sync()
    }

    func sync() {
        generation += 1
        let key = generation
        if !active {
            reconcile([:], key: key, state: "off")
            return
        }
        center.getNotificationSettings { settings in
            DispatchQueue.main.async {
                guard key == self.generation else { return }
                guard settings.authorizationStatus == .authorized || settings.authorizationStatus == .provisional else {
                    self.reconcile([:], key: key, state: settings.authorizationStatus == .denied ? "denied" : "off")
                    return
                }
                self.service.loadAgenda { data in
                    guard key == self.generation else { return }
                    guard let data = data, let agenda = try? JSONDecoder().decode(AgendaSchedule.self, from: data),
                          let requests = try? agenda.requests(vaultID: self.service.settings.vaultID, now: Date()) else {
                        self.status("error")
                        return
                    }
                    self.reconcile(requests, key: key, state: agenda.enabled ? "enabled" : "off")
                }
            }
        }
    }

    private func reconcile(_ requests: [String: UNNotificationRequest], key: Int, state: String) {
        center.getPendingNotificationRequests { scheduled in
            DispatchQueue.main.async {
                guard key == self.generation else { return }
                let prefix = AgendaSchedule.prefix(self.service.settings.vaultID)
                let existing = Set(scheduled.map(\.identifier).filter { $0.hasPrefix(prefix) })
                let removed = existing.subtracting(requests.keys)
                if !removed.isEmpty { self.center.removePendingNotificationRequests(withIdentifiers: Array(removed)) }
                self.status(state)
                for (id, request) in requests where !existing.contains(id) {
                    self.center.add(request) { error in
                        if error != nil {
                            DispatchQueue.main.async { if key == self.generation { self.status("error") } }
                        }
                    }
                }
            }
        }
    }

    func stop() {
        generation += 1
        timer?.invalidate()
    }

    func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification,
                                withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void) {
        // The visible workspace already has an actionable banner.
        DispatchQueue.main.async { completionHandler(NSApp.isActive && NSApp.keyWindow != nil ? [] : [.banner, .sound]) }
    }

    func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse,
                                withCompletionHandler completionHandler: @escaping () -> Void) {
        if response.actionIdentifier == UNNotificationDefaultActionIdentifier {
            DispatchQueue.main.async { self.reveal() }
        }
        completionHandler()
    }
}
