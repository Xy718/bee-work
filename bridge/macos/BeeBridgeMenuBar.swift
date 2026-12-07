import Cocoa
import Foundation

struct DriverItem: Decodable {
    let driver_id: String
    let driver_kind: String
    let available: Bool
    let status: String
    let version: String?
}

struct ProviderItem: Decodable {
    let provider_id: String
    let display_name: String
    let available: Bool
    let preferred_driver_id: String?
    let drivers: [DriverItem]
}

struct ActiveTurnItem: Decodable {
    let turn_id: String?
    let provider_id: String?
    let working_dir: String?
    let state: String?
}

struct ConfigSummary: Decodable {
    let server_url: String?
    let device_name: String?
    let allowed_roots: [String]?
    let local_status_port: Int?
    let session_share_mode: String?
    let skill_share_mode: String?
}

struct LocalSessionItem: Decodable {
    let external_session_id: String
    let provider_id: String
    let title: String
    let working_dir: String
    let shared: Bool
}

struct LocalSkillItem: Decodable {
    let slug: String
    let name: String
    let scopes: [String]?
    let shared: Bool
}

struct BridgeStatusResponse: Decodable {
    let connected: Bool
    let last_error: String?
    let last_heartbeat_at: String?
    let active_turns: [String: ActiveTurnItem]?
    let providers_report: [ProviderItem]?
    let local_sessions: [LocalSessionItem]?
    let local_skills: [LocalSkillItem]?
    let config: ConfigSummary?
}

struct LocalBridgeConfigFile: Decodable {
    let local_status_port: Int?
}

enum OverallState {
    case daemonDown
    case reconnecting
    case ready
    case busy
}

final class AppDelegate: NSObject, NSApplicationDelegate, NSMenuDelegate {
    private var statusItem: NSStatusItem!
    private var menu: NSMenu!
    private var pollTimer: Timer?
    private var currentStatus: BridgeStatusResponse?
    private var daemonReachable = false
    private var statusPort = 4519

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApplication.shared.setActivationPolicy(.accessory)
        statusPort = readLocalStatusPort()

        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        menu = NSMenu()
        menu.delegate = self
        statusItem.menu = menu

        updateStatusItemAppearance()
        rebuildMenu()
        fetchStatus()

        pollTimer = Timer.scheduledTimer(withTimeInterval: 3.0, repeats: true) { [weak self] _ in
            self?.fetchStatus()
        }
    }

    func menuWillOpen(_ menu: NSMenu) {
        fetchStatus()
    }

    private func readLocalStatusPort() -> Int {
        let cfgURL = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent(".bee-work/bridge.json")
        guard let data = try? Data(contentsOf: cfgURL),
              let cfg = try? JSONDecoder().decode(LocalBridgeConfigFile.self, from: data),
              let port = cfg.local_status_port,
              port > 0 else {
            return 4519
        }
        return port
    }

    private func computeState() -> OverallState {
        guard daemonReachable, let st = currentStatus else {
            return .daemonDown
        }
        if !st.connected {
            return .reconnecting
        }
        if let turns = st.active_turns, !turns.isEmpty {
            return .busy
        }
        return .ready
    }

    private func makeDotImage(color: NSColor, size: CGFloat = 8) -> NSImage {
        let img = NSImage(size: NSSize(width: size, height: size))
        img.lockFocus()
        color.setFill()
        NSBezierPath(ovalIn: NSRect(x: 0, y: 0, width: size, height: size)).fill()
        img.unlockFocus()
        img.isTemplate = false
        return img
    }

    private func makeStatusBarIcon(state: OverallState) -> NSImage {
        let symbolName: String
        let dotColor: NSColor
        switch state {
        case .daemonDown:
            symbolName = "antenna.radiowaves.left.and.right.slash"
            dotColor = .systemRed
        case .reconnecting:
            symbolName = "exclamationmark.triangle.fill"
            dotColor = .systemOrange
        case .ready:
            symbolName = "antenna.radiowaves.left.and.right"
            dotColor = .systemGreen
        case .busy:
            symbolName = "bolt.horizontal.circle.fill"
            dotColor = .systemBlue
        }

        let canvasSize = NSSize(width: 22, height: 18)
        let img = NSImage(size: canvasSize)
        img.lockFocus()

        if let sym = NSImage(systemSymbolName: symbolName, accessibilityDescription: "bee-bridge") {
            let tinted = sym.withSymbolConfiguration(
                NSImage.SymbolConfiguration(pointSize: 13, weight: .medium)
            ) ?? sym
            let drawRect = NSRect(x: 1, y: 2, width: 15, height: 14)
            tinted.draw(in: drawRect)
        }

        dotColor.setFill()
        let dotRect = NSRect(x: 15, y: 2, width: 6, height: 6)
        NSBezierPath(ovalIn: dotRect).fill()

        img.unlockFocus()
        img.isTemplate = false
        return img
    }

    private func updateStatusItemAppearance() {
        guard let button = statusItem.button else { return }
        let state = computeState()
        button.image = makeStatusBarIcon(state: state)
        button.imagePosition = .imageLeading

        switch state {
        case .daemonDown:
            button.title = " Bee (离线)"
            button.toolTip = "bee-bridge: 后台守护未运行"
        case .reconnecting:
            button.title = " Bee (重连中)"
            button.toolTip = "bee-bridge: 正在连接服务端"
        case .ready:
            button.title = " Bee"
            button.toolTip = "bee-bridge: 已连接服务端，待命中"
        case .busy:
            let count = currentStatus?.active_turns?.count ?? 1
            button.title = " Bee (\(count))"
            button.toolTip = "bee-bridge: 正在执行任务"
        }
    }

    private func makeInfoItem(_ title: String, iconColor: NSColor? = nil) -> NSMenuItem {
        let item = NSMenuItem(title: title, action: nil, keyEquivalent: "")
        item.isEnabled = false
        if let color = iconColor {
            item.image = makeDotImage(color: color)
        }
        return item
    }

    private func rebuildMenu() {
        menu.removeAllItems()
        let state = computeState()

        menu.addItem(makeInfoItem("bee-bridge 本地桥接客户端"))

        switch state {
        case .daemonDown:
            menu.addItem(makeInfoItem("连接状态: 后台守护未运行", iconColor: .systemRed))
        case .reconnecting:
            let err = currentStatus?.last_error ?? ""
            let suffix = err.isEmpty ? "" : " (\(err.prefix(40)))"
            menu.addItem(makeInfoItem("连接状态: 重连服务端中\(suffix)", iconColor: .systemOrange))
        case .ready:
            menu.addItem(makeInfoItem("连接状态: 已连接就绪", iconColor: .systemGreen))
        case .busy:
            menu.addItem(makeInfoItem("连接状态: 正在执行 Agent 任务", iconColor: .systemBlue))
        }

        if let cfg = currentStatus?.config {
            if let dev = cfg.device_name, !dev.isEmpty {
                menu.addItem(makeInfoItem("设备名称: \(dev)"))
            }
            if let srv = cfg.server_url, !srv.isEmpty {
                menu.addItem(makeInfoItem("服务端: \(srv)"))
            }
        }

        if let turns = currentStatus?.active_turns, !turns.isEmpty {
            for (_, t) in turns {
                let prov = t.provider_id ?? "agent"
                let st = t.state ?? "running"
                menu.addItem(makeInfoItem("活跃任务: \(prov) (\(st))", iconColor: .systemBlue))
            }
        } else {
            menu.addItem(makeInfoItem("活跃任务: 空闲"))
        }

        menu.addItem(NSMenuItem.separator())
        menu.addItem(makeInfoItem("个人 Agent 通道状态"))

        if let providers = currentStatus?.providers_report, !providers.isEmpty {
            for p in providers {
                let color: NSColor = p.available ? .systemGreen : .systemGray
                let detail: String
                if p.available, let pref = p.preferred_driver_id {
                    detail = "就绪 (\(pref))"
                } else if let appDr = p.drivers.first(where: { $0.status == "installed_no_rpc" }) {
                    detail = "桌面端已检测 (\(appDr.driver_id))"
                } else {
                    detail = "未就绪"
                }
                menu.addItem(makeInfoItem("\(p.display_name): \(detail)", iconColor: color))
            }
        } else {
            menu.addItem(makeInfoItem("暂无探针数据", iconColor: .systemGray))
        }

        menu.addItem(NSMenuItem.separator())

        let localSessions = currentStatus?.local_sessions ?? []
        let sharedCount = localSessions.filter { $0.shared }.count
        let shareRootItem = NSMenuItem(
            title: "分享会话权限 (\(sharedCount)/\(localSessions.count) 已分享)",
            action: nil,
            keyEquivalent: ""
        )
        let shareSub = NSMenu()
        let curMode = currentStatus?.config?.session_share_mode ?? "all"

        let modeAll = NSMenuItem(title: "默认分享授权目录下全部会话", action: #selector(handleSetModeAll), keyEquivalent: "")
        modeAll.target = self
        modeAll.state = (curMode == "all") ? .on : .off
        shareSub.addItem(modeAll)

        let modeAllow = NSMenuItem(title: "仅分享手动勾选的会话", action: #selector(handleSetModeAllowlist), keyEquivalent: "")
        modeAllow.target = self
        modeAllow.state = (curMode == "allowlist") ? .on : .off
        shareSub.addItem(modeAllow)

        shareSub.addItem(NSMenuItem.separator())

        if localSessions.isEmpty {
            shareSub.addItem(makeInfoItem("暂无扫描到的本地会话"))
        } else {
            for s in localSessions.prefix(16) {
                let shortSid = String(s.external_session_id.prefix(8))
                let sItem = NSMenuItem(
                    title: "[\(s.provider_id)] \(s.title) (#\(shortSid))",
                    action: #selector(handleToggleSessionShare(_:)),
                    keyEquivalent: ""
                )
                sItem.target = self
                sItem.state = s.shared ? .on : .off
                sItem.representedObject = [
                    "provider_id": s.provider_id,
                    "external_session_id": s.external_session_id,
                    "shared": !s.shared
                ] as [String: Any]
                shareSub.addItem(sItem)
            }
        }
        shareRootItem.submenu = shareSub
        menu.addItem(shareRootItem)

        let localSkills = currentStatus?.local_skills ?? []
        let sharedSkillsCount = localSkills.filter { $0.shared }.count
        let skillRootItem = NSMenuItem(
            title: "共享技能权限 (\(sharedSkillsCount)/\(localSkills.count) 已共享)",
            action: nil,
            keyEquivalent: ""
        )
        let skillSub = NSMenu()
        let curSkillMode = currentStatus?.config?.skill_share_mode ?? "all"

        let skModeAll = NSMenuItem(title: "默认共享本机全部技能", action: #selector(handleSetSkillModeAll), keyEquivalent: "")
        skModeAll.target = self
        skModeAll.state = (curSkillMode == "all") ? .on : .off
        skillSub.addItem(skModeAll)

        let skModeAllow = NSMenuItem(title: "仅共享手动勾选的技能", action: #selector(handleSetSkillModeAllowlist), keyEquivalent: "")
        skModeAllow.target = self
        skModeAllow.state = (curSkillMode == "allowlist") ? .on : .off
        skillSub.addItem(skModeAllow)

        skillSub.addItem(NSMenuItem.separator())

        if localSkills.isEmpty {
            skillSub.addItem(makeInfoItem("未扫描到本机技能"))
        } else {
            for sk in localSkills.prefix(24) {
                let scopeTag = (sk.scopes ?? []).joined(separator: ",")
                let prefix = scopeTag.isEmpty ? "" : "[\(scopeTag)] "
                let skItem = NSMenuItem(
                    title: "\(prefix)\(sk.name) (\(sk.slug))",
                    action: #selector(handleToggleSkillShare(_:)),
                    keyEquivalent: ""
                )
                skItem.target = self
                skItem.state = sk.shared ? .on : .off
                skItem.representedObject = [
                    "slug": sk.slug,
                    "shared": !sk.shared
                ] as [String: Any]
                skillSub.addItem(skItem)
            }
        }
        skillRootItem.submenu = skillSub
        menu.addItem(skillRootItem)

        menu.addItem(NSMenuItem.separator())

        let openPanel = NSMenuItem(title: "打开本地会话分享与状态面板", action: #selector(handleOpenPanel), keyEquivalent: "o")
        openPanel.target = self
        menu.addItem(openPanel)

        let refreshProbe = NSMenuItem(title: "立即刷新 Agent 探针", action: #selector(handleRefreshProbe), keyEquivalent: "r")
        refreshProbe.target = self
        menu.addItem(refreshProbe)

        let restartDaemon = NSMenuItem(title: "启动 / 重启 Bridge 后台服务", action: #selector(handleRestartDaemon), keyEquivalent: "")
        restartDaemon.target = self
        menu.addItem(restartDaemon)

        let openLogs = NSMenuItem(title: "打开日志目录", action: #selector(handleOpenLogs), keyEquivalent: "l")
        openLogs.target = self
        menu.addItem(openLogs)

        menu.addItem(NSMenuItem.separator())

        let quitItem = NSMenuItem(title: "退出状态栏图标", action: #selector(handleQuit), keyEquivalent: "q")
        quitItem.target = self
        menu.addItem(quitItem)
    }

    private func fetchStatus() {
        guard let url = URL(string: "http://127.0.0.1:\(statusPort)/status") else { return }
        var req = URLRequest(url: url)
        req.timeoutInterval = 2.0

        URLSession.shared.dataTask(with: req) { [weak self] data, response, _ in
            guard let self else { return }
            let httpOk = (response as? HTTPURLResponse)?.statusCode == 200
            let decoded = data.flatMap { try? JSONDecoder().decode(BridgeStatusResponse.self, from: $0) }
            DispatchQueue.main.async {
                self.daemonReachable = httpOk && decoded != nil
                if let decoded {
                    self.currentStatus = decoded
                }
                self.updateStatusItemAppearance()
                self.rebuildMenu()
            }
        }.resume()
    }

    @objc private func handleOpenPanel() {
        if let url = URL(string: "http://127.0.0.1:\(statusPort)") {
            NSWorkspace.shared.open(url)
        }
    }

    private func postSharePayload(_ payload: [String: Any]) {
        guard let url = URL(string: "http://127.0.0.1:\(statusPort)/api/local/sessions/share"),
              let body = try? JSONSerialization.data(withJSONObject: payload) else { return }
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = body
        req.timeoutInterval = 4.0
        URLSession.shared.dataTask(with: req) { [weak self] _, _, _ in
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) {
                self?.fetchStatus()
            }
        }.resume()
    }

    @objc private func handleSetModeAll() {
        postSharePayload(["mode": "all"])
    }

    @objc private func handleSetModeAllowlist() {
        postSharePayload(["mode": "allowlist"])
    }

    @objc private func handleToggleSessionShare(_ sender: NSMenuItem) {
        guard let info = sender.representedObject as? [String: Any] else { return }
        postSharePayload(info)
    }

    private func postSkillSharePayload(_ payload: [String: Any]) {
        guard let url = URL(string: "http://127.0.0.1:\(statusPort)/api/local/skills/share"),
              let body = try? JSONSerialization.data(withJSONObject: payload) else { return }
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = body
        req.timeoutInterval = 4.0
        URLSession.shared.dataTask(with: req) { [weak self] _, _, _ in
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) {
                self?.fetchStatus()
            }
        }.resume()
    }

    @objc private func handleSetSkillModeAll() {
        postSkillSharePayload(["mode": "all"])
    }

    @objc private func handleSetSkillModeAllowlist() {
        postSkillSharePayload(["mode": "allowlist"])
    }

    @objc private func handleToggleSkillShare(_ sender: NSMenuItem) {
        guard let info = sender.representedObject as? [String: Any] else { return }
        postSkillSharePayload(info)
    }

    @objc private func handleRefreshProbe() {
        guard let url = URL(string: "http://127.0.0.1:\(statusPort)/api/local/probe-refresh") else { return }
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.timeoutInterval = 5.0
        URLSession.shared.dataTask(with: req) { [weak self] _, _, _ in
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) {
                self?.fetchStatus()
            }
        }.resume()
    }

    @objc private func handleRestartDaemon() {
        let uid = getuid()
        let plistPath = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/LaunchAgents/com.beework.bridge.plist").path

        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            let kick = Process()
            kick.executableURL = URL(fileURLWithPath: "/bin/launchctl")
            kick.arguments = ["kickstart", "-k", "gui/\(uid)/com.beework.bridge"]
            try? kick.run()
            kick.waitUntilExit()

            if kick.terminationStatus != 0 && FileManager.default.fileExists(atPath: plistPath) {
                let boot = Process()
                boot.executableURL = URL(fileURLWithPath: "/bin/launchctl")
                boot.arguments = ["bootstrap", "gui/\(uid)", plistPath]
                try? boot.run()
                boot.waitUntilExit()
            }

            DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) {
                self?.fetchStatus()
            }
        }
    }

    @objc private func handleOpenLogs() {
        let logsURL = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".bee-work/logs")
        try? FileManager.default.createDirectory(at: logsURL, withIntermediateDirectories: true)
        NSWorkspace.shared.open(logsURL)
    }

    @objc private func handleQuit() {
        NSApplication.shared.terminate(nil)
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.run()
