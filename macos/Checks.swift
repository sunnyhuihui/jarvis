import AppKit
import UserNotifications

/// No system permissions, screen access, notifications or user preferences.
@main
enum Checks {
    static func main() throws {
        if CommandLine.arguments.count == 3 {
            // The Python smoke test supplies only a disposable service and temporary settings.
            let file = URL(fileURLWithPath: CommandLine.arguments[1])
            try checkUpdateService(Settings.load(file), owned: CommandLine.arguments[2] == "owned")
            return
        }
        try checkUpdates()
        for app in MacAction.apps.keys {
            precondition(MacAction("open", app) != nil && MacAction("tile", app) != nil)
        }
        for name in ["downloads", "desktop", "vault", "documents"] {
            precondition(MacAction("folder", name) != nil)
        }
        for (action, target) in [("open", "terminal"), ("open", "/Applications/Calendar.app"),
                                 ("tile", "folder"), ("folder", "../../"), ("shell", "say hello"),
                                 ("find", ""), ("find", "two\nlines"), ("find", String(repeating: "a", count: 81))] {
            precondition(MacAction(action, target) == nil)
        }
        precondition(MacAction("find", "项目计划") != nil)
        let steps = #"[{"action":"open","target":"notes"},{"action":"find","target":"计划"}]"#
        let jobs = MacAction.parse("sequence", steps)!
        precondition(jobs.map(\.target) == ["notes", "计划"])
        precondition(MacAction.parse("open", "calendar")?.count == 1)
        for bad in ["[]", "[{}]", "[null]", steps.replacingOccurrences(of: "find", with: "read-window"),
                    steps.replacingOccurrences(of: "计划", with: "\\u202e"),
                    steps.replacingOccurrences(of: "notes", with: "terminal"),
                    #"[{"action":"open","target":"notes","more":""}]"#,
                    "[" + Array(repeating: #"{"action":"open","target":"notes"}"#, count: 7).joined(separator: ",") + "]"] {
            precondition(MacAction.parse("sequence", bad) == nil)
        }

        // No real workspace actions. Simulate cancellation while waiting for an asynchronous launch.
        var results = [Bool](), actions = [String]()
        var late: MacRun.Reply?, active: (() -> Bool)?
        let run = MacRun(jobs) { ok, _ in results.append(ok) }
        run.start { action, valid, done in
            actions.append(action.target)
            late = done
            active = valid
        }
        precondition(active?() == true)
        run.cancel()
        late?(true, "delayed")
        run.cancel()
        precondition(active?() == false && results == [false] && actions == ["notes"])
        results.removeAll()
        actions.removeAll()
        let fail = MacRun(jobs) { ok, _ in results.append(ok) }
        fail.start { action, _, done in
            actions.append(action.target)
            done(false, "failed")
        }
        precondition(results == [false] && actions == ["notes"])
        results.removeAll()
        actions.removeAll()
        let success = MacRun(jobs) { ok, _ in results.append(ok) }
        success.start { action, valid, done in
            precondition(valid())
            actions.append(action.target)
            done(true, "ok")
            precondition(!valid())
            done(false, "duplicate callback")
        }
        precondition(results == [true] && actions == ["notes", "计划"])
        print("PASS: Mac sequence validation, stale callbacks, stop, abort and ordered completion")
        let sample = "不应带出\n  明天开会  "
        let selection = (sample as NSString).range(of: "  明天开会  ")
        precondition(ScreenText.excerpt(sample, selection: selection) == "明天开会")
        let empty = NSRange(location: 0, length: 0)
        precondition(ScreenText.excerpt("  ", selection: empty) == nil)
        precondition(ScreenText.excerpt(String(repeating: "😀", count: 1901), selection: empty) == nil)
        if CommandLine.arguments.count == 3 {
            let file = URL(fileURLWithPath: CommandLine.arguments[1])
            let image = ScreenText.image(file)!
            let text = ScreenText.recognize(image)
            let png = ScreenText.encode(image)!
            let source = CGImageSourceCreateWithData(Data(base64Encoded: png)! as CFData, nil)!
            let copy = CGImageSourceCreateImageAtIndex(source, 0, nil)!
            precondition(image.width == copy.width && image.height == copy.height)
            precondition(ScreenText.recognize(copy) == text && png.hasPrefix("iVBORw0KGgo"))
            precondition(text?.contains(CommandLine.arguments[2]) == true)
            print("PASS: local screenshot recognition and native excerpt bounds")
        }
        let pair = MacAction.layout(visible: CGRect(x: -1600, y: 150, width: 1600, height: 850),
                                    primaryTop: 900)
        precondition(pair.left == CGRect(x: -1600, y: 150, width: 796, height: 850))
        precondition(pair.right == CGRect(x: -796, y: -100, width: 796, height: 850))

        let now = Date(timeIntervalSince1970: 1767225600) // 2026-01-01 08:00 in Beijing
        let id = String(repeating: "a", count: 32)
        let event = AgendaSchedule.Fire(id: id, at: "2026-01-01T08:01", kind: "todo")
        let past = AgendaSchedule.Fire(id: id, at: "2026-01-01T07:59", kind: "health")
        let plan = AgendaSchedule(vault_id: "sample", enabled: true, schedule: [event, past, event])
        let requests = try plan.requests(vaultID: "sample", now: now)
        precondition(requests.count == 1)
        let notification = requests.values.first!
        let trigger = notification.trigger as! UNCalendarNotificationTrigger
        let parts = trigger.dateComponents
        precondition(!trigger.repeats && parts.timeZone?.secondsFromGMT() == 28800)
        precondition(parts.year == 2026 && parts.month == 1 && parts.day == 1 && parts.hour == 8 && parts.minute == 1)
        precondition(notification.content.title == "Jarvis" && !notification.content.body.contains(id))
        precondition((try? plan.requests(vaultID: "other", now: now)) == nil)
        let invalid = AgendaSchedule.Fire(id: "wrong", at: "2026-02-31T08:30", kind: "screen")
        for invalidList in [[invalid], Array(repeating: event, count: 49)] {
            let payload = AgendaSchedule(vault_id: "sample", enabled: true, schedule: invalidList)
            precondition((try? payload.requests(vaultID: "sample", now: now)) == nil)
        }
        print("PASS: action allowlist, dual-display geometry, notification bounds, privacy and Beijing delivery time")
    }
}
