import AppKit
import WebKit

/// First-party buttons only. The isolated content world ignores synthesized clicks, links and subframes.
enum WorkspaceBridge {
    static var appearance: String {
        let saved = UserDefaults.standard.string(forKey: "appearance") ?? "system"
        return ["light", "dark"].contains(saved) ? saved : "system"
    }

    static func install(in controller: WKUserContentController, handler: WKScriptMessageHandler) {
        let windowPicker: Bool
        if #available(macOS 14.0, *) { windowPicker = true } else { windowPicker = false }
        controller.add(handler, contentWorld: .defaultClient, name: "workspace")
        controller.addUserScript(WKUserScript(source: """
            try { localStorage.setItem('jarvis.theme', '\(appearance)') } catch {}
            const publish = (action, target='') => window.webkit.messageHandlers.workspace.postMessage({action,target});
            document.addEventListener('DOMContentLoaded', () => {
              document.documentElement.dataset.native = 'mac';
              if (\(windowPicker)) document.documentElement.dataset.windowPicker = 'yes';
            }, {once:true});
            document.addEventListener('click', e => {
              if (!e.isTrusted || e.button !== 0) return;
              const button = e.target.closest('button[data-host]');
              if (!button || button.disabled) return;
              const {host, target, voice} = button.dataset;
              if (host === 'voice' && button.matches('.voice-input .voice-mic')) {
                publish(host, voice || '');
              } else if (host === 'check-update' && button.closest('dialog.guide[open] .gd-intro')) {
                publish(host);
              } else if (['notify','mute-notifications'].includes(host) && button.closest('dialog.alarm-center[open]')) {
                publish(host);
              } else if (host === 'open' && ['codex','workbuddy','claude'].includes(target) &&
                         button.closest('dialog.handoff[open] .handoff-launch')) {
                publish(host, target);
              } else if (['sequence','read-window','read-image'].includes(host) && button.closest('dialog.mac-panel[open]')) {
                publish(host, target || '');
              }
            }, true);
            window.addEventListener('jarvis-appearance', () => publish('appearance', document.documentElement.dataset.appearance));
            window.addEventListener('jarvis-notification-status', () => publish('ready'));
            window.addEventListener('jarvis-stop-mac', () => publish('stop-mac'));
            window.addEventListener('jarvis-sync-agenda', () => publish('sync'));
            window.addEventListener('jarvis-end-speech', () => publish('end'));
            window.addEventListener('jarvis-cancel-speech', () => publish('cancel'));
            """, injectionTime: .atDocumentStart, forMainFrameOnly: true, in: .defaultClient))
    }
}

extension WKWebView {
    func sendJarvisEvent(_ name: String, _ detail: Any = "") {
        callAsyncJavaScript("window.dispatchEvent(new CustomEvent(eventName,{detail:info}))",
                            arguments: ["eventName": name, "info": detail], in: nil, in: .page)
    }
}
