import Cocoa
import Foundation
import SwiftUI

// MARK: - Tactical Black-Gold Carbon Palette (Zero Blue / Zero Purple)

enum TacticalTheme {
    static let bgBase = Color(red: 10 / 255, green: 10 / 255, blue: 11 / 255)       // #0a0a0b
    static let bgSidebar = Color(red: 14 / 255, green: 14 / 255, blue: 17 / 255)    // #0e0e11
    static let bgSurface = Color(red: 20 / 255, green: 20 / 255, blue: 23 / 255)    // #141417
    static let bgElevated = Color(red: 26 / 255, green: 26 / 255, blue: 31 / 255)   // #1a1a1f
    static let border = Color(red: 39 / 255, green: 39 / 255, blue: 44 / 255)       // #27272c
    static let borderStrong = Color(red: 63 / 255, green: 63 / 255, blue: 70 / 255) // #3f3f46

    static let amber = Color(red: 245 / 255, green: 158 / 255, blue: 11 / 255)      // #f59e0b
    static let amberBright = Color(red: 251 / 255, green: 191 / 255, blue: 36 / 255)// #fbbf24
    static let amberDim = Color(red: 245 / 255, green: 158 / 255, blue: 11 / 255).opacity(0.14)

    static let emerald = Color(red: 16 / 255, green: 185 / 255, blue: 129 / 255)    // #10b981
    static let red = Color(red: 239 / 255, green: 68 / 255, blue: 68 / 255)         // #ef4444

    static let textPrimary = Color(red: 244 / 255, green: 244 / 255, blue: 245 / 255)
    static let textSecondary = Color(red: 161 / 255, green: 161 / 255, blue: 170 / 255)
    static let textMuted = Color(red: 113 / 255, green: 113 / 255, blue: 122 / 255)

    static let nsAmber = NSColor(calibratedRed: 245 / 255, green: 158 / 255, blue: 11 / 255, alpha: 1.0)
    static let nsEmerald = NSColor(calibratedRed: 16 / 255, green: 185 / 255, blue: 129 / 255, alpha: 1.0)
    static let nsRed = NSColor(calibratedRed: 239 / 255, green: 68 / 255, blue: 68 / 255, alpha: 1.0)
    static let nsBg = NSColor(calibratedRed: 10 / 255, green: 10 / 255, blue: 11 / 255, alpha: 1.0)
}

// MARK: - IPC Data Models

struct DriverItem: Decodable, Identifiable {
    let driver_id: String
    let driver_kind: String
    let available: Bool
    let status: String
    let version: String?

    var id: String { driver_id }
}

struct ProviderItem: Decodable, Identifiable {
    let provider_id: String
    let display_name: String
    let available: Bool
    let preferred_driver_id: String?
    let drivers: [DriverItem]

    var id: String { provider_id }
}

struct ActiveTurnItem: Decodable {
    let turn_id: String?
    let provider_id: String?
    let working_dir: String?
    let state: String?
}

struct ConfigSummary: Decodable {
    let server_url: String?
    let connect_host: String?
    let device_name: String?
    let token_masked: String?
    let allowed_roots: [String]?
    let extra_skill_dirs: [String]?
    let local_status_port: Int?
    let session_share_mode: String?
    let skill_share_mode: String?
}

struct LocalSessionItem: Decodable, Identifiable {
    let external_session_id: String
    let provider_id: String
    let title: String
    let working_dir: String
    let updated_at: String?
    let message_count: Int?
    var shared: Bool

    var id: String { "\(provider_id):\(external_session_id)" }
}

struct LocalSkillItem: Decodable, Identifiable {
    let slug: String
    let name: String
    let description: String?
    let scopes: [String]?
    let location_scope: String?
    let skill_dir: String?
    let files: [String]?
    var shared: Bool

    var id: String { slug }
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

    var label: String {
        switch self {
        case .daemonDown: return "未运行"
        case .reconnecting: return "重连中"
        case .ready: return "在线"
        case .busy: return "执行中"
        }
    }

    var color: Color {
        switch self {
        case .daemonDown: return TacticalTheme.red
        case .reconnecting: return TacticalTheme.amber
        case .ready: return TacticalTheme.emerald
        case .busy: return TacticalTheme.amberBright
        }
    }
}

enum ConsoleSection: String, CaseIterable, Identifiable {
    case overview = "节点与通道"
    case sessions = "工蜂会话"
    case skills = "共享技能"
    case logs = "运行日志"

    var id: String { rawValue }

    var symbol: String {
        switch self {
        case .overview: return "cpu"
        case .sessions: return "terminal"
        case .skills: return "square.stack.3d.up"
        case .logs: return "doc.text.magnifyingglass"
        }
    }
}

// MARK: - Shared ViewModel

final class BridgeStore: ObservableObject {
    @Published var daemonReachable = false
    @Published var connected = false
    @Published var lastError = ""
    @Published var providers: [ProviderItem] = []
    @Published var activeTurns: [ActiveTurnItem] = []
    @Published var sessions: [LocalSessionItem] = []
    @Published var skills: [LocalSkillItem] = []

    @Published var serverURL = ""
    @Published var deviceName = ""
    @Published var tokenMasked = ""
    @Published var allowedRoots: [String] = []
    @Published var extraSkillDirs: [String] = []
    @Published var sessionShareMode = "all"
    @Published var skillShareMode = "all"

    @Published var editDeviceName = ""
    @Published var editServerURL = ""
    @Published var editToken = ""
    @Published var configDirty = false
    @Published var savingConfig = false
    @Published var refreshing = false
    @Published var restarting = false

    @Published var selectedSection: ConsoleSection = .overview
    @Published var logKind: String = "err"
    @Published var logText: String = ""

    var statusPort: Int = 4519
    var onOpenConsole: ((ConsoleSection?) -> Void)?
    var onStatusAppearanceChange: (() -> Void)?

    init() {
        statusPort = Self.readLocalStatusPort()
    }

    static func readLocalStatusPort() -> Int {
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

    var overallState: OverallState {
        guard daemonReachable else { return .daemonDown }
        if !connected { return .reconnecting }
        if !activeTurns.isEmpty { return .busy }
        return .ready
    }

    var sharedSessionCount: Int {
        sessions.filter(\.shared).count
    }

    var sharedSkillCount: Int {
        skills.filter(\.shared).count
    }

    var serverHostDisplay: String {
        guard let comps = URLComponents(string: serverURL), let host = comps.host else {
            return serverURL.isEmpty ? "未配置服务端" : serverURL
        }
        if let port = comps.port {
            return "\(host):\(port)"
        }
        return host
    }

    func fetchStatus() {
        statusPort = Self.readLocalStatusPort()
        guard let url = URL(string: "http://127.0.0.1:\(statusPort)/status") else { return }
        var req = URLRequest(url: url)
        req.timeoutInterval = 2.2

        URLSession.shared.dataTask(with: req) { [weak self] data, response, _ in
            guard let self else { return }
            let httpOk = (response as? HTTPURLResponse)?.statusCode == 200
            let decoded = data.flatMap { try? JSONDecoder().decode(BridgeStatusResponse.self, from: $0) }
            DispatchQueue.main.async {
                self.daemonReachable = httpOk && decoded != nil
                if let st = decoded {
                    self.connected = st.connected
                    self.lastError = st.last_error ?? ""
                    self.providers = st.providers_report ?? []
                    self.activeTurns = Array((st.active_turns ?? [:]).values)
                    self.sessions = st.local_sessions ?? []
                    self.skills = st.local_skills ?? []
                    if let cfg = st.config {
                        self.serverURL = cfg.server_url ?? ""
                        self.deviceName = cfg.device_name ?? ""
                        self.tokenMasked = cfg.token_masked ?? ""
                        self.allowedRoots = cfg.allowed_roots ?? []
                        self.extraSkillDirs = cfg.extra_skill_dirs ?? []
                        self.sessionShareMode = cfg.session_share_mode ?? "all"
                        self.skillShareMode = cfg.skill_share_mode ?? "all"

                        if !self.configDirty {
                            self.editDeviceName = self.deviceName
                            self.editServerURL = self.serverURL
                        }
                    }
                }
                self.onStatusAppearanceChange?()
            }
        }.resume()
    }

    func refreshProbe() {
        refreshing = true
        postJSON(path: "/api/local/probe-refresh", payload: [:]) { [weak self] in
            self?.refreshing = false
            self?.fetchStatus()
        }
    }

    func toggleSession(_ item: LocalSessionItem, shared: Bool) {
        if let idx = sessions.firstIndex(where: { $0.id == item.id }) {
            sessions[idx].shared = shared
        }
        postJSON(
            path: "/api/local/sessions/share",
            payload: [
                "provider_id": item.provider_id,
                "external_session_id": item.external_session_id,
                "shared": shared,
            ]
        ) { [weak self] in
            self?.fetchStatus()
        }
    }

    func setSessionMode(_ mode: String) {
        sessionShareMode = mode
        postJSON(path: "/api/local/sessions/share", payload: ["mode": mode]) { [weak self] in
            self?.fetchStatus()
        }
    }

    func batchSetSessions(_ targets: [LocalSessionItem], shared: Bool) {
        let targetIds = Set(targets.map(\.id))
        for i in sessions.indices where targetIds.contains(sessions[i].id) {
            sessions[i].shared = shared
        }
        let entries: [[String: Any]] = targets.map {
            [
                "provider_id": $0.provider_id,
                "external_session_id": $0.external_session_id,
                "shared": shared,
            ]
        }
        postJSON(path: "/api/local/sessions/share", payload: ["items": entries]) { [weak self] in
            self?.fetchStatus()
        }
    }

    func toggleSkill(_ item: LocalSkillItem, shared: Bool) {
        if let idx = skills.firstIndex(where: { $0.slug == item.slug }) {
            skills[idx].shared = shared
        }
        postJSON(
            path: "/api/local/skills/share",
            payload: ["slug": item.slug, "shared": shared]
        ) { [weak self] in
            self?.fetchStatus()
        }
    }

    func setSkillMode(_ mode: String) {
        skillShareMode = mode
        postJSON(path: "/api/local/skills/share", payload: ["mode": mode]) { [weak self] in
            self?.fetchStatus()
        }
    }

    func batchSetSkills(_ targets: [LocalSkillItem], shared: Bool) {
        let slugs = Set(targets.map(\.slug))
        for i in skills.indices where slugs.contains(skills[i].slug) {
            skills[i].shared = shared
        }
        let entries: [[String: Any]] = targets.map { ["slug": $0.slug, "shared": shared] }
        postJSON(path: "/api/local/skills/share", payload: ["items": entries]) { [weak self] in
            self?.fetchStatus()
        }
    }

    func saveConnectionConfig(restartAfter: Bool = false) {
        savingConfig = true
        var payload: [String: Any] = [
            "device_name": editDeviceName.trimmingCharacters(in: .whitespacesAndNewlines),
            "server_url": editServerURL.trimmingCharacters(in: .whitespacesAndNewlines),
        ]
        let trimmedToken = editToken.trimmingCharacters(in: .whitespacesAndNewlines)
        if !trimmedToken.isEmpty {
            payload["token"] = trimmedToken
        }
        postJSON(path: "/api/local/config", payload: payload) { [weak self] in
            guard let self else { return }
            self.savingConfig = false
            self.configDirty = false
            self.editToken = ""
            if restartAfter {
                self.restartDaemon()
            } else {
                self.fetchStatus()
            }
        }
    }

    func addAllowedRoot() {
        pickDirectory(prompt: "选择授权目录") { [weak self] selectedPath in
            guard let self, !self.allowedRoots.contains(selectedPath) else { return }
            var updated = self.allowedRoots
            updated.append(selectedPath)
            self.allowedRoots = updated
            self.postJSON(path: "/api/local/config", payload: ["allowed_roots": updated]) {
                self.fetchStatus()
            }
        }
    }

    func removeAllowedRoot(_ path: String) {
        guard allowedRoots.count > 1 else { return }
        let updated = allowedRoots.filter { $0 != path }
        allowedRoots = updated
        postJSON(path: "/api/local/config", payload: ["allowed_roots": updated]) { [weak self] in
            self?.fetchStatus()
        }
    }

    func addExtraSkillDir() {
        pickDirectory(prompt: "选择技能目录") { [weak self] selectedPath in
            guard let self, !self.extraSkillDirs.contains(selectedPath) else { return }
            var updated = self.extraSkillDirs
            updated.append(selectedPath)
            self.extraSkillDirs = updated
            self.postJSON(path: "/api/local/config", payload: ["extra_skill_dirs": updated]) {
                self.fetchStatus()
            }
        }
    }

    func removeExtraSkillDir(_ path: String) {
        let updated = extraSkillDirs.filter { $0 != path }
        extraSkillDirs = updated
        postJSON(path: "/api/local/config", payload: ["extra_skill_dirs": updated]) { [weak self] in
            self?.fetchStatus()
        }
    }

    private func pickDirectory(prompt: String, onPick: @escaping (String) -> Void) {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.allowsMultipleSelection = false
        panel.canCreateDirectories = false
        panel.prompt = prompt
        panel.appearance = NSAppearance(named: .darkAqua)
        if panel.runModal() == .OK, let url = panel.url {
            onPick(url.path)
        }
    }

    func restartDaemon() {
        restarting = true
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

            DispatchQueue.main.asyncAfter(deadline: .now() + 1.4) {
                self?.restarting = false
                self?.fetchStatus()
                self?.reloadLogs()
            }
        }
    }

    func revealPath(_ rawPath: String) {
        let expanded = (rawPath as NSString).expandingTildeInPath
        let url = URL(fileURLWithPath: expanded)
        NSWorkspace.shared.activateFileViewerSelecting([url])
    }

    func openLogsFolder() {
        let logsURL = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".bee-work/logs")
        try? FileManager.default.createDirectory(at: logsURL, withIntermediateDirectories: true)
        NSWorkspace.shared.open(logsURL)
    }

    func reloadLogs() {
        let fileName = (logKind == "out") ? "bridge.out.log" : "bridge.err.log"
        let logURL = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent(".bee-work/logs/\(fileName)")
        DispatchQueue.global(qos: .utility).async { [weak self] in
            guard let data = try? Data(contentsOf: logURL), !data.isEmpty else {
                DispatchQueue.main.async {
                    self?.logText = "暂无日志输出 (\(fileName))"
                }
                return
            }
            let slice = data.count > 48_000 ? data.suffix(48_000) : data
            let text = String(decoding: slice, as: UTF8.self)
            DispatchQueue.main.async {
                self?.logText = text
            }
        }
    }

    private func postJSON(path: String, payload: [String: Any], completion: @escaping () -> Void) {
        guard let url = URL(string: "http://127.0.0.1:\(statusPort)\(path)"),
              let body = try? JSONSerialization.data(withJSONObject: payload) else {
            DispatchQueue.main.async { completion() }
            return
        }
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = body
        req.timeoutInterval = 4.5
        URLSession.shared.dataTask(with: req) { _, _, _ in
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.15) {
                completion()
            }
        }.resume()
    }
}

// MARK: - Reusable Tactical UI Components

struct TacticalSwitch: View {
    let isOn: Bool
    let action: (Bool) -> Void

    var body: some View {
        Button {
            action(!isOn)
        } label: {
            ZStack(alignment: isOn ? .trailing : .leading) {
                RoundedRectangle(cornerRadius: 9, style: .continuous)
                    .fill(isOn ? TacticalTheme.amber : TacticalTheme.bgElevated)
                    .overlay(
                        RoundedRectangle(cornerRadius: 9, style: .continuous)
                            .stroke(isOn ? TacticalTheme.amberBright.opacity(0.6) : TacticalTheme.borderStrong, lineWidth: 1)
                    )
                    .frame(width: 32, height: 18)

                Circle()
                    .fill(isOn ? TacticalTheme.bgBase : TacticalTheme.textSecondary)
                    .frame(width: 12, height: 12)
                    .padding(.horizontal, 3)
            }
            .animation(.easeOut(duration: 0.14), value: isOn)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }
}

struct TacticalBadge: View {
    let text: String
    var amber: Bool = false

    var body: some View {
        Text(text)
            .font(.system(size: 10, weight: .semibold, design: .monospaced))
            .foregroundColor(amber ? TacticalTheme.amberBright : TacticalTheme.textSecondary)
            .padding(.horizontal, 6)
            .padding(.vertical, 2)
            .background(
                RoundedRectangle(cornerRadius: 4, style: .continuous)
                    .fill(amber ? TacticalTheme.amberDim : TacticalTheme.bgElevated)
            )
            .overlay(
                RoundedRectangle(cornerRadius: 4, style: .continuous)
                    .stroke(amber ? TacticalTheme.amber.opacity(0.35) : TacticalTheme.border, lineWidth: 1)
            )
    }
}

struct TacticalActionButton: View {
    let title: String
    var symbol: String? = nil
    var primary: Bool = false
    var compact: Bool = false
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 5) {
                if let symbol {
                    Image(systemName: symbol)
                        .font(.system(size: compact ? 10 : 11, weight: .semibold))
                }
                Text(title)
                    .font(.system(size: compact ? 11 : 12, weight: .semibold))
            }
            .foregroundColor(primary ? TacticalTheme.bgBase : TacticalTheme.textPrimary)
            .padding(.horizontal, compact ? 8 : 11)
            .padding(.vertical, compact ? 4 : 6)
            .background(
                RoundedRectangle(cornerRadius: 5, style: .continuous)
                    .fill(primary ? TacticalTheme.amber : TacticalTheme.bgElevated)
            )
            .overlay(
                RoundedRectangle(cornerRadius: 5, style: .continuous)
                    .stroke(primary ? TacticalTheme.amberBright.opacity(0.5) : TacticalTheme.borderStrong, lineWidth: 1)
            )
        }
        .buttonStyle(.plain)
    }
}

struct ShareModeSegmented: View {
    let mode: String
    let onSelect: (String) -> Void

    var body: some View {
        HStack(spacing: 2) {
            modeBtn(key: "all", label: "默认共享全部")
            modeBtn(key: "allowlist", label: "仅白名单")
        }
        .padding(2)
        .background(
            RoundedRectangle(cornerRadius: 6, style: .continuous)
                .fill(TacticalTheme.bgBase)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 6, style: .continuous)
                .stroke(TacticalTheme.border, lineWidth: 1)
        )
    }

    private func modeBtn(key: String, label: String) -> some View {
        let active = (mode == key)
        return Button {
            if !active { onSelect(key) }
        } label: {
            Text(label)
                .font(.system(size: 11, weight: active ? .semibold : .medium))
                .foregroundColor(active ? TacticalTheme.amberBright : TacticalTheme.textMuted)
                .padding(.horizontal, 8)
                .padding(.vertical, 3.5)
                .background(
                    RoundedRectangle(cornerRadius: 4, style: .continuous)
                        .fill(active ? TacticalTheme.amberDim : Color.clear)
                )
        }
        .buttonStyle(.plain)
    }
}

struct TacticalSearchField: View {
    let placeholder: String
    @Binding var text: String

    var body: some View {
        HStack(spacing: 6) {
            Image(systemName: "magnifyingglass")
                .font(.system(size: 11, weight: .medium))
                .foregroundColor(TacticalTheme.textMuted)
            TextField(placeholder, text: $text)
                .textFieldStyle(.plain)
                .font(.system(size: 12))
                .foregroundColor(TacticalTheme.textPrimary)
            if !text.isEmpty {
                Button {
                    text = ""
                } label: {
                    Image(systemName: "xmark.circle.fill")
                        .font(.system(size: 11))
                        .foregroundColor(TacticalTheme.textMuted)
                }
                .buttonStyle(.plain)
            }
        }
        .padding(.horizontal, 9)
        .padding(.vertical, 6)
        .background(
            RoundedRectangle(cornerRadius: 6, style: .continuous)
                .fill(TacticalTheme.bgBase)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 6, style: .continuous)
                .stroke(TacticalTheme.border, lineWidth: 1)
        )
    }
}

// MARK: - Surface 1: Menu Bar Tactical Popover

struct MenuBarPopoverView: View {
    @ObservedObject var store: BridgeStore
    @State private var activeTab: String = "sessions"
    @State private var query: String = ""

    private var filteredSessions: [LocalSessionItem] {
        let q = query.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        guard !q.isEmpty else { return store.sessions }
        return store.sessions.filter {
            $0.title.lowercased().contains(q)
                || $0.provider_id.lowercased().contains(q)
                || $0.working_dir.lowercased().contains(q)
                || $0.external_session_id.lowercased().contains(q)
        }
    }

    private var filteredSkills: [LocalSkillItem] {
        let q = query.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        guard !q.isEmpty else { return store.skills }
        return store.skills.filter {
            $0.name.lowercased().contains(q)
                || $0.slug.lowercased().contains(q)
                || ($0.scopes ?? []).joined(separator: " ").lowercased().contains(q)
        }
    }

    var body: some View {
        VStack(spacing: 0) {
            // Top Amber Hairline
            Rectangle()
                .fill(
                    LinearGradient(
                        colors: [TacticalTheme.amber.opacity(0.85), TacticalTheme.amber.opacity(0.15)],
                        startPoint: .leading,
                        endPoint: .trailing
                    )
                )
                .frame(height: 2)

            // Header
            HStack(spacing: 10) {
                ZStack {
                    RoundedRectangle(cornerRadius: 6, style: .continuous)
                        .fill(TacticalTheme.amber)
                        .frame(width: 26, height: 26)
                    Image(systemName: "hexagon.fill")
                        .font(.system(size: 13, weight: .bold))
                        .foregroundColor(TacticalTheme.bgBase)
                }

                VStack(alignment: .leading, spacing: 2) {
                    HStack(spacing: 6) {
                        Text("BEE-BRIDGE")
                            .font(.system(size: 12, weight: .bold, design: .monospaced))
                            .foregroundColor(TacticalTheme.textPrimary)

                        HStack(spacing: 4) {
                            Circle()
                                .fill(store.overallState.color)
                                .frame(width: 6, height: 6)
                            Text(store.overallState.label)
                                .font(.system(size: 10, weight: .semibold))
                                .foregroundColor(store.overallState.color)
                        }
                        .padding(.horizontal, 6)
                        .padding(.vertical, 1.5)
                        .background(
                            Capsule().fill(store.overallState.color.opacity(0.14))
                        )
                    }

                    Text(store.deviceName.isEmpty ? "本地桥接节点" : "\(store.deviceName) / \(store.serverHostDisplay)")
                        .font(.system(size: 10, design: .monospaced))
                        .foregroundColor(TacticalTheme.textMuted)
                        .lineLimit(1)
                }

                Spacer()

                Button {
                    store.refreshProbe()
                } label: {
                    Image(systemName: "arrow.clockwise")
                        .font(.system(size: 11, weight: .semibold))
                        .foregroundColor(TacticalTheme.textSecondary)
                        .frame(width: 26, height: 26)
                        .background(RoundedRectangle(cornerRadius: 5).fill(TacticalTheme.bgElevated))
                        .overlay(RoundedRectangle(cornerRadius: 5).stroke(TacticalTheme.border, lineWidth: 1))
                }
                .buttonStyle(.plain)
                .help("刷新探针")

                Button {
                    store.onOpenConsole?(.overview)
                } label: {
                    Image(systemName: "macwindow")
                        .font(.system(size: 11, weight: .semibold))
                        .foregroundColor(TacticalTheme.amberBright)
                        .frame(width: 26, height: 26)
                        .background(RoundedRectangle(cornerRadius: 5).fill(TacticalTheme.amberDim))
                        .overlay(RoundedRectangle(cornerRadius: 5).stroke(TacticalTheme.amber.opacity(0.4), lineWidth: 1))
                }
                .buttonStyle(.plain)
                .help("打开本地控制台窗口")
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 10)
            .background(TacticalTheme.bgSurface)

            Divider().overlay(TacticalTheme.border)

            // Agent Channels Strip
            if !store.providers.isEmpty {
                HStack(spacing: 6) {
                    ForEach(store.providers) { p in
                        HStack(spacing: 5) {
                            Circle()
                                .fill(p.available ? TacticalTheme.emerald : TacticalTheme.textMuted.opacity(0.5))
                                .frame(width: 5.5, height: 5.5)
                            Text(p.display_name)
                                .font(.system(size: 11, weight: .medium))
                                .foregroundColor(p.available ? TacticalTheme.textPrimary : TacticalTheme.textMuted)
                                .lineLimit(1)
                            Spacer(minLength: 0)
                            Text(p.available ? "就绪" : "待机")
                                .font(.system(size: 9.5, weight: .medium, design: .monospaced))
                                .foregroundColor(p.available ? TacticalTheme.emerald : TacticalTheme.textMuted)
                        }
                        .padding(.horizontal, 8)
                        .padding(.vertical, 6)
                        .frame(maxWidth: .infinity)
                        .background(
                            RoundedRectangle(cornerRadius: 5, style: .continuous)
                                .fill(TacticalTheme.bgSurface)
                        )
                        .overlay(
                            RoundedRectangle(cornerRadius: 5, style: .continuous)
                                .stroke(TacticalTheme.border, lineWidth: 1)
                        )
                    }
                }
                .padding(.horizontal, 12)
                .padding(.vertical, 8)
            }

            // Tab Switcher + Search
            VStack(spacing: 8) {
                HStack(spacing: 6) {
                    popoverTabButton(
                        key: "sessions",
                        title: "工蜂会话",
                        countText: "\(store.sharedSessionCount)/\(store.sessions.count)"
                    )
                    popoverTabButton(
                        key: "skills",
                        title: "共享技能",
                        countText: "\(store.sharedSkillCount)/\(store.skills.count)"
                    )
                }

                HStack(spacing: 6) {
                    TacticalSearchField(
                        placeholder: activeTab == "sessions" ? "筛选会话..." : "筛选技能...",
                        text: $query
                    )

                    ShareModeSegmented(
                        mode: activeTab == "sessions" ? store.sessionShareMode : store.skillShareMode,
                        onSelect: { m in
                            if activeTab == "sessions" {
                                store.setSessionMode(m)
                            } else {
                                store.setSkillMode(m)
                            }
                        }
                    )
                }
            }
            .padding(.horizontal, 12)
            .padding(.bottom, 8)

            Divider().overlay(TacticalTheme.border)

            // Quick Share List
            ScrollView {
                LazyVStack(spacing: 5) {
                    if !store.daemonReachable {
                        VStack(spacing: 8) {
                            Text("后台守护服务未运行")
                                .font(.system(size: 12, weight: .medium))
                                .foregroundColor(TacticalTheme.textSecondary)
                            TacticalActionButton(title: "启动后台服务", symbol: "bolt.fill", primary: true) {
                                store.restartDaemon()
                            }
                        }
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 40)
                    } else if activeTab == "sessions" {
                        if filteredSessions.isEmpty {
                            emptyHint("无匹配本地会话")
                        } else {
                            ForEach(filteredSessions) { item in
                                HStack(spacing: 8) {
                                    VStack(alignment: .leading, spacing: 2) {
                                        HStack(spacing: 5) {
                                            TacticalBadge(text: item.provider_id, amber: true)
                                            Text(item.title)
                                                .font(.system(size: 12, weight: .medium))
                                                .foregroundColor(TacticalTheme.textPrimary)
                                                .lineLimit(1)
                                        }
                                        Text(compactPath(item.working_dir))
                                            .font(.system(size: 10.5, design: .monospaced))
                                            .foregroundColor(TacticalTheme.textMuted)
                                            .lineLimit(1)
                                    }
                                    Spacer(minLength: 4)
                                    TacticalSwitch(isOn: item.shared) { val in
                                        store.toggleSession(item, shared: val)
                                    }
                                }
                                .padding(.horizontal, 9)
                                .padding(.vertical, 7)
                                .background(
                                    RoundedRectangle(cornerRadius: 6, style: .continuous)
                                        .fill(TacticalTheme.bgSurface)
                                )
                                .overlay(
                                    RoundedRectangle(cornerRadius: 6, style: .continuous)
                                        .stroke(item.shared ? TacticalTheme.borderStrong.opacity(0.65) : TacticalTheme.border, lineWidth: 1)
                                )
                            }
                        }
                    } else {
                        if filteredSkills.isEmpty {
                            emptyHint("无匹配本机技能")
                        } else {
                            ForEach(filteredSkills) { sk in
                                HStack(spacing: 8) {
                                    VStack(alignment: .leading, spacing: 2) {
                                        HStack(spacing: 5) {
                                            Text(sk.name)
                                                .font(.system(size: 12, weight: .medium))
                                                .foregroundColor(TacticalTheme.textPrimary)
                                                .lineLimit(1)
                                            ForEach((sk.scopes ?? []).prefix(2), id: \.self) { sc in
                                                TacticalBadge(text: sc, amber: false)
                                            }
                                        }
                                        Text(sk.slug)
                                            .font(.system(size: 10.5, design: .monospaced))
                                            .foregroundColor(TacticalTheme.textMuted)
                                            .lineLimit(1)
                                    }
                                    Spacer(minLength: 4)
                                    TacticalSwitch(isOn: sk.shared) { val in
                                        store.toggleSkill(sk, shared: val)
                                    }
                                }
                                .padding(.horizontal, 9)
                                .padding(.vertical, 7)
                                .background(
                                    RoundedRectangle(cornerRadius: 6, style: .continuous)
                                        .fill(TacticalTheme.bgSurface)
                                )
                                .overlay(
                                    RoundedRectangle(cornerRadius: 6, style: .continuous)
                                        .stroke(sk.shared ? TacticalTheme.borderStrong.opacity(0.65) : TacticalTheme.border, lineWidth: 1)
                                )
                            }
                        }
                    }
                }
                .padding(10)
            }

            Divider().overlay(TacticalTheme.border)

            // Footer Actions (100% Native App Window, zero browser URL)
            HStack(spacing: 8) {
                TacticalActionButton(title: "打开控制台", symbol: "macwindow", primary: true, compact: true) {
                    store.onOpenConsole?(activeTab == "skills" ? .skills : .sessions)
                }

                TacticalActionButton(
                    title: store.restarting ? "重启中" : "重启服务",
                    symbol: "arrow.triangle.2.circlepath",
                    compact: true
                ) {
                    store.restartDaemon()
                }

                Spacer()

                Button {
                    NSApplication.shared.terminate(nil)
                } label: {
                    Text("退出")
                        .font(.system(size: 11, weight: .medium))
                        .foregroundColor(TacticalTheme.textMuted)
                        .padding(.horizontal, 6)
                        .padding(.vertical, 4)
                }
                .buttonStyle(.plain)
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 8)
            .background(TacticalTheme.bgSurface)
        }
        .frame(width: 400, height: 530)
        .background(TacticalTheme.bgBase)
        .preferredColorScheme(.dark)
    }

    private func popoverTabButton(key: String, title: String, countText: String) -> some View {
        let active = (activeTab == key)
        return Button {
            activeTab = key
        } label: {
            HStack(spacing: 6) {
                Text(title)
                    .font(.system(size: 11.5, weight: .semibold))
                    .foregroundColor(active ? TacticalTheme.textPrimary : TacticalTheme.textMuted)
                Text(countText)
                    .font(.system(size: 10.5, weight: .semibold, design: .monospaced))
                    .foregroundColor(active ? TacticalTheme.amberBright : TacticalTheme.textMuted)
            }
            .frame(maxWidth: .infinity)
            .padding(.vertical, 6)
            .background(
                RoundedRectangle(cornerRadius: 6, style: .continuous)
                    .fill(active ? TacticalTheme.amberDim : TacticalTheme.bgSurface)
            )
            .overlay(
                RoundedRectangle(cornerRadius: 6, style: .continuous)
                    .stroke(active ? TacticalTheme.amber.opacity(0.45) : TacticalTheme.border, lineWidth: 1)
            )
        }
        .buttonStyle(.plain)
    }

    private func emptyHint(_ text: String) -> some View {
        Text(text)
            .font(.system(size: 12))
            .foregroundColor(TacticalTheme.textMuted)
            .frame(maxWidth: .infinity)
            .padding(.vertical, 36)
    }
}

// MARK: - Surface 2: Standalone Native Desktop Console Window

struct BridgeConsoleWindowView: View {
    @ObservedObject var store: BridgeStore
    @State private var sessionSearch = ""
    @State private var sessionProviderFilter = "all"
    @State private var skillSearch = ""
    @State private var skillScopeFilter = "all"

    var body: some View {
        HStack(spacing: 0) {
            // Left Tactical Sidebar
            VStack(alignment: .leading, spacing: 0) {
                // Brand Header
                HStack(spacing: 10) {
                    ZStack {
                        RoundedRectangle(cornerRadius: 7, style: .continuous)
                            .fill(TacticalTheme.amber)
                            .frame(width: 28, height: 28)
                        Image(systemName: "hexagon.fill")
                            .font(.system(size: 14, weight: .bold))
                            .foregroundColor(TacticalTheme.bgBase)
                    }
                    VStack(alignment: .leading, spacing: 1) {
                        Text("BEE-BRIDGE")
                            .font(.system(size: 13, weight: .bold, design: .monospaced))
                            .foregroundColor(TacticalTheme.textPrimary)
                        Text("LOCAL CLIENT")
                            .font(.system(size: 9.5, weight: .semibold, design: .monospaced))
                            .foregroundColor(TacticalTheme.amber)
                    }
                }
                .padding(.horizontal, 14)
                .padding(.top, 16)
                .padding(.bottom, 14)

                // Live Node Status Pill Card
                VStack(alignment: .leading, spacing: 6) {
                    HStack(spacing: 6) {
                        Circle()
                            .fill(store.overallState.color)
                            .frame(width: 7, height: 7)
                        Text(store.overallState.label)
                            .font(.system(size: 11.5, weight: .semibold))
                            .foregroundColor(store.overallState.color)
                        Spacer()
                        if !store.activeTurns.isEmpty {
                            TacticalBadge(text: "\(store.activeTurns.count) 任务", amber: true)
                        }
                    }
                    Text(store.deviceName.isEmpty ? "未命名节点" : store.deviceName)
                        .font(.system(size: 11, weight: .medium, design: .monospaced))
                        .foregroundColor(TacticalTheme.textPrimary)
                        .lineLimit(1)
                    Text(store.serverHostDisplay)
                        .font(.system(size: 10, design: .monospaced))
                        .foregroundColor(TacticalTheme.textMuted)
                        .lineLimit(1)
                }
                .padding(10)
                .background(
                    RoundedRectangle(cornerRadius: 7, style: .continuous)
                        .fill(TacticalTheme.bgSurface)
                )
                .overlay(
                    RoundedRectangle(cornerRadius: 7, style: .continuous)
                        .stroke(TacticalTheme.border, lineWidth: 1)
                )
                .padding(.horizontal, 12)
                .padding(.bottom, 14)

                // Navigation Rail
                VStack(spacing: 4) {
                    ForEach(ConsoleSection.allCases) { sec in
                        sidebarNavButton(sec)
                    }
                }
                .padding(.horizontal, 10)

                Spacer()

                Divider().overlay(TacticalTheme.border)

                VStack(spacing: 6) {
                    Button {
                        store.refreshProbe()
                    } label: {
                        HStack(spacing: 6) {
                            Image(systemName: "arrow.clockwise")
                                .font(.system(size: 11, weight: .semibold))
                            Text(store.refreshing ? "刷新中..." : "刷新探针与目录")
                                .font(.system(size: 11.5, weight: .medium))
                            Spacer()
                        }
                        .foregroundColor(TacticalTheme.textSecondary)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 6)
                        .background(RoundedRectangle(cornerRadius: 5).fill(TacticalTheme.bgSurface))
                        .overlay(RoundedRectangle(cornerRadius: 5).stroke(TacticalTheme.border, lineWidth: 1))
                    }
                    .buttonStyle(.plain)

                    Button {
                        store.restartDaemon()
                    } label: {
                        HStack(spacing: 6) {
                            Image(systemName: "bolt.horizontal.fill")
                                .font(.system(size: 11, weight: .semibold))
                                .foregroundColor(TacticalTheme.amber)
                            Text(store.restarting ? "正在重启..." : "重启后台守护")
                                .font(.system(size: 11.5, weight: .medium))
                            Spacer()
                        }
                        .foregroundColor(TacticalTheme.textPrimary)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 6)
                        .background(RoundedRectangle(cornerRadius: 5).fill(TacticalTheme.bgSurface))
                        .overlay(RoundedRectangle(cornerRadius: 5).stroke(TacticalTheme.border, lineWidth: 1))
                    }
                    .buttonStyle(.plain)
                }
                .padding(12)
            }
            .frame(width: 210)
            .background(TacticalTheme.bgSidebar)

            Rectangle()
                .fill(TacticalTheme.border)
                .frame(width: 1)

            // Main Content Stage
            ZStack {
                TacticalTheme.bgBase.ignoresSafeArea()

                switch store.selectedSection {
                case .overview:
                    overviewPane
                case .sessions:
                    sessionsPane
                case .skills:
                    skillsPane
                case .logs:
                    logsPane
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
        .frame(minWidth: 820, minHeight: 540)
        .background(TacticalTheme.bgBase)
        .preferredColorScheme(.dark)
        .onChange(of: store.selectedSection) {
            if store.selectedSection == .logs {
                store.reloadLogs()
            }
        }
    }

    private func sidebarNavButton(_ sec: ConsoleSection) -> some View {
        let active = (store.selectedSection == sec)
        let badge: String? = {
            switch sec {
            case .sessions: return "\(store.sharedSessionCount)/\(store.sessions.count)"
            case .skills: return "\(store.sharedSkillCount)/\(store.skills.count)"
            default: return nil
            }
        }()

        return Button {
            store.selectedSection = sec
        } label: {
            HStack(spacing: 8) {
                Rectangle()
                    .fill(active ? TacticalTheme.amber : Color.clear)
                    .frame(width: 2.5, height: 15)
                    .cornerRadius(1.5)

                Image(systemName: sec.symbol)
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundColor(active ? TacticalTheme.amberBright : TacticalTheme.textMuted)
                    .frame(width: 16)

                Text(sec.rawValue)
                    .font(.system(size: 12.5, weight: active ? .semibold : .medium))
                    .foregroundColor(active ? TacticalTheme.textPrimary : TacticalTheme.textSecondary)

                Spacer()

                if let badge {
                    Text(badge)
                        .font(.system(size: 10, weight: .semibold, design: .monospaced))
                        .foregroundColor(active ? TacticalTheme.amberBright : TacticalTheme.textMuted)
                }
            }
            .padding(.trailing, 10)
            .padding(.vertical, 7)
            .background(
                RoundedRectangle(cornerRadius: 6, style: .continuous)
                    .fill(active ? TacticalTheme.amberDim : Color.clear)
            )
            .overlay(
                RoundedRectangle(cornerRadius: 6, style: .continuous)
                    .stroke(active ? TacticalTheme.amber.opacity(0.35) : Color.clear, lineWidth: 1)
            )
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }

    // MARK: Pane 1 - Overview & Directories

    private var overviewPane: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                paneHeader(title: "节点与通道", tag: store.overallState.label)

                if !store.lastError.isEmpty && !store.connected {
                    HStack(spacing: 8) {
                        Image(systemName: "exclamationmark.triangle.fill")
                            .foregroundColor(TacticalTheme.red)
                        Text(store.lastError)
                            .font(.system(size: 11.5, design: .monospaced))
                            .foregroundColor(TacticalTheme.red)
                            .lineLimit(2)
                    }
                    .padding(10)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(RoundedRectangle(cornerRadius: 6).fill(TacticalTheme.red.opacity(0.1)))
                    .overlay(RoundedRectangle(cornerRadius: 6).stroke(TacticalTheme.red.opacity(0.35), lineWidth: 1))
                }

                // Agent Providers Grid
                VStack(alignment: .leading, spacing: 10) {
                    sectionTitle("本机 Agent 通道")

                    LazyVGrid(
                        columns: [GridItem(.flexible(), spacing: 10), GridItem(.flexible(), spacing: 10), GridItem(.flexible(), spacing: 10)],
                        spacing: 10
                    ) {
                        ForEach(store.providers) { p in
                            VStack(alignment: .leading, spacing: 8) {
                                HStack {
                                    HStack(spacing: 6) {
                                        Circle()
                                            .fill(p.available ? TacticalTheme.emerald : TacticalTheme.textMuted.opacity(0.5))
                                            .frame(width: 7, height: 7)
                                        Text(p.display_name)
                                            .font(.system(size: 13, weight: .semibold))
                                            .foregroundColor(TacticalTheme.textPrimary)
                                    }
                                    Spacer()
                                    TacticalBadge(text: p.available ? "就绪" : "待机", amber: p.available)
                                }

                                VStack(alignment: .leading, spacing: 4) {
                                    ForEach(p.drivers) { dr in
                                        HStack {
                                            Text(dr.driver_id)
                                                .font(.system(size: 10.5, design: .monospaced))
                                                .foregroundColor(dr.available ? TacticalTheme.textSecondary : TacticalTheme.textMuted)
                                            Spacer()
                                            Text(dr.status)
                                                .font(.system(size: 10, design: .monospaced))
                                                .foregroundColor(dr.available ? TacticalTheme.emerald : TacticalTheme.textMuted)
                                        }
                                    }
                                }
                            }
                            .padding(12)
                            .background(RoundedRectangle(cornerRadius: 7).fill(TacticalTheme.bgSurface))
                            .overlay(RoundedRectangle(cornerRadius: 7).stroke(TacticalTheme.border, lineWidth: 1))
                        }
                    }
                }

                // Connection Config Card
                VStack(alignment: .leading, spacing: 10) {
                    sectionTitle("服务端连接配置")

                    VStack(spacing: 10) {
                        HStack(spacing: 12) {
                            configField(label: "节点名称", placeholder: "macmini", text: $store.editDeviceName)
                            configField(label: "服务端地址", placeholder: "https://bee-work.example.com", text: $store.editServerURL, mono: true)
                        }

                        HStack(spacing: 12) {
                            configField(
                                label: "更新配对令牌 (留空保持现有 \(store.tokenMasked))",
                                placeholder: "粘贴新配对 Token...",
                                text: $store.editToken,
                                mono: true
                            )
                        }

                        HStack {
                            Spacer()
                            TacticalActionButton(title: "保存配置", symbol: "checkmark") {
                                store.saveConnectionConfig(restartAfter: false)
                            }
                            TacticalActionButton(title: "保存并重连", symbol: "bolt.fill", primary: true) {
                                store.saveConnectionConfig(restartAfter: true)
                            }
                        }
                    }
                    .padding(14)
                    .background(RoundedRectangle(cornerRadius: 7).fill(TacticalTheme.bgSurface))
                    .overlay(RoundedRectangle(cornerRadius: 7).stroke(TacticalTheme.border, lineWidth: 1))
                }

                // Allowed Workspace Roots + Extra Skill Dirs
                HStack(alignment: .top, spacing: 12) {
                    directoryListCard(
                        title: "授权工作目录",
                        paths: store.allowedRoots,
                        canRemoveLast: false,
                        onAdd: { store.addAllowedRoot() },
                        onRemove: { store.removeAllowedRoot($0) }
                    )

                    directoryListCard(
                        title: "额外技能扫描目录",
                        paths: store.extraSkillDirs,
                        canRemoveLast: true,
                        onAdd: { store.addExtraSkillDir() },
                        onRemove: { store.removeExtraSkillDir($0) }
                    )
                }
            }
            .padding(20)
        }
    }

    private func configField(label: String, placeholder: String, text: Binding<String>, mono: Bool = false) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            Text(label)
                .font(.system(size: 11, weight: .medium))
                .foregroundColor(TacticalTheme.textSecondary)
            TextField(placeholder, text: text)
                .textFieldStyle(.plain)
                .font(.system(size: 12, design: mono ? .monospaced : .default))
                .foregroundColor(TacticalTheme.textPrimary)
                .padding(.horizontal, 9)
                .padding(.vertical, 6)
                .background(RoundedRectangle(cornerRadius: 5).fill(TacticalTheme.bgBase))
                .overlay(RoundedRectangle(cornerRadius: 5).stroke(TacticalTheme.border, lineWidth: 1))
                .onChange(of: text.wrappedValue) {
                    store.configDirty = true
                }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func directoryListCard(
        title: String,
        paths: [String],
        canRemoveLast: Bool,
        onAdd: @escaping () -> Void,
        onRemove: @escaping (String) -> Void
    ) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                sectionTitle(title)
                Spacer()
                TacticalActionButton(title: "添加目录", symbol: "plus", compact: true, action: onAdd)
            }

            VStack(spacing: 6) {
                if paths.isEmpty {
                    Text("暂未配置额外目录")
                        .font(.system(size: 11.5))
                        .foregroundColor(TacticalTheme.textMuted)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(.vertical, 8)
                } else {
                    ForEach(paths, id: \.self) { p in
                        HStack(spacing: 8) {
                            Image(systemName: "folder")
                                .font(.system(size: 11))
                                .foregroundColor(TacticalTheme.amber)
                            Text(p)
                                .font(.system(size: 11, design: .monospaced))
                                .foregroundColor(TacticalTheme.textPrimary)
                                .lineLimit(1)
                            Spacer()
                            Button {
                                store.revealPath(p)
                            } label: {
                                Image(systemName: "arrow.up.forward.square")
                                    .font(.system(size: 11))
                                    .foregroundColor(TacticalTheme.textMuted)
                            }
                            .buttonStyle(.plain)
                            .help("在访达中显示")

                            if canRemoveLast || paths.count > 1 {
                                Button {
                                    onRemove(p)
                                } label: {
                                    Image(systemName: "trash")
                                        .font(.system(size: 11))
                                        .foregroundColor(TacticalTheme.textMuted)
                                }
                                .buttonStyle(.plain)
                                .help("移除目录")
                            }
                        }
                        .padding(.horizontal, 9)
                        .padding(.vertical, 6)
                        .background(RoundedRectangle(cornerRadius: 5).fill(TacticalTheme.bgBase))
                        .overlay(RoundedRectangle(cornerRadius: 5).stroke(TacticalTheme.border, lineWidth: 1))
                    }
                }
            }
            .padding(12)
            .background(RoundedRectangle(cornerRadius: 7).fill(TacticalTheme.bgSurface))
            .overlay(RoundedRectangle(cornerRadius: 7).stroke(TacticalTheme.border, lineWidth: 1))
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    // MARK: Pane 2 - Sessions Sharing

    private var sessionProviders: [String] {
        Array(Set(store.sessions.map(\.provider_id))).sorted()
    }

    private var filteredConsoleSessions: [LocalSessionItem] {
        let q = sessionSearch.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        return store.sessions.filter { s in
            if sessionProviderFilter != "all" && s.provider_id != sessionProviderFilter {
                return false
            }
            if q.isEmpty { return true }
            return s.title.lowercased().contains(q)
                || s.working_dir.lowercased().contains(q)
                || s.external_session_id.lowercased().contains(q)
                || s.provider_id.lowercased().contains(q)
        }
    }

    private var sessionsPane: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                paneHeader(
                    title: "工蜂会话权限",
                    tag: "\(store.sharedSessionCount) / \(store.sessions.count) 已共享"
                )
                Spacer()
                ShareModeSegmented(mode: store.sessionShareMode) { m in
                    store.setSessionMode(m)
                }
            }

            HStack(spacing: 8) {
                TacticalSearchField(placeholder: "搜索会话标题 / 目录 / ID...", text: $sessionSearch)
                    .frame(maxWidth: 280)

                filterPill(title: "全部", active: sessionProviderFilter == "all") {
                    sessionProviderFilter = "all"
                }
                ForEach(sessionProviders, id: \.self) { pid in
                    filterPill(title: pid, active: sessionProviderFilter == pid) {
                        sessionProviderFilter = pid
                    }
                }

                Spacer()

                TacticalActionButton(title: "当前全开", compact: true) {
                    store.batchSetSessions(filteredConsoleSessions, shared: true)
                }
                TacticalActionButton(title: "当前全关", compact: true) {
                    store.batchSetSessions(filteredConsoleSessions, shared: false)
                }
            }

            ScrollView {
                LazyVStack(spacing: 6) {
                    if filteredConsoleSessions.isEmpty {
                        Text("暂无匹配会话")
                            .font(.system(size: 12.5))
                            .foregroundColor(TacticalTheme.textMuted)
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 60)
                    } else {
                        ForEach(filteredConsoleSessions) { item in
                            HStack(spacing: 12) {
                                TacticalBadge(text: item.provider_id, amber: true)
                                    .frame(width: 68, alignment: .leading)

                                VStack(alignment: .leading, spacing: 3) {
                                    HStack(spacing: 8) {
                                        Text(item.title)
                                            .font(.system(size: 12.5, weight: .semibold))
                                            .foregroundColor(TacticalTheme.textPrimary)
                                            .lineLimit(1)
                                        Text("#\(String(item.external_session_id.prefix(8)))")
                                            .font(.system(size: 10.5, design: .monospaced))
                                            .foregroundColor(TacticalTheme.textMuted)
                                        if let cnt = item.message_count, cnt > 0 {
                                            TacticalBadge(text: "\(cnt) 条", amber: false)
                                        }
                                    }
                                    Text(item.working_dir)
                                        .font(.system(size: 11, design: .monospaced))
                                        .foregroundColor(TacticalTheme.textSecondary)
                                        .lineLimit(1)
                                }

                                Spacer()

                                Button {
                                    store.revealPath(item.working_dir)
                                } label: {
                                    Image(systemName: "folder")
                                        .font(.system(size: 11.5))
                                        .foregroundColor(TacticalTheme.textMuted)
                                        .frame(width: 26, height: 26)
                                        .background(RoundedRectangle(cornerRadius: 5).fill(TacticalTheme.bgElevated))
                                }
                                .buttonStyle(.plain)
                                .help("在访达中打开工作目录")

                                TacticalSwitch(isOn: item.shared) { val in
                                    store.toggleSession(item, shared: val)
                                }
                            }
                            .padding(.horizontal, 12)
                            .padding(.vertical, 9)
                            .background(RoundedRectangle(cornerRadius: 7).fill(TacticalTheme.bgSurface))
                            .overlay(
                                RoundedRectangle(cornerRadius: 7)
                                    .stroke(item.shared ? TacticalTheme.borderStrong.opacity(0.6) : TacticalTheme.border, lineWidth: 1)
                            )
                        }
                    }
                }
                .padding(.bottom, 8)
            }
        }
        .padding(20)
    }

    // MARK: Pane 3 - Skills Sharing

    private var skillScopes: [String] {
        var set = Set<String>()
        for sk in store.skills {
            for sc in sk.scopes ?? [] { set.insert(sc) }
        }
        return set.sorted()
    }

    private var filteredConsoleSkills: [LocalSkillItem] {
        let q = skillSearch.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        return store.skills.filter { sk in
            if skillScopeFilter != "all" && !(sk.scopes ?? []).contains(skillScopeFilter) {
                return false
            }
            if q.isEmpty { return true }
            return sk.name.lowercased().contains(q)
                || sk.slug.lowercased().contains(q)
                || (sk.description ?? "").lowercased().contains(q)
        }
    }

    private var skillsPane: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                paneHeader(
                    title: "共享技能权限",
                    tag: "\(store.sharedSkillCount) / \(store.skills.count) 已共享"
                )
                Spacer()
                ShareModeSegmented(mode: store.skillShareMode) { m in
                    store.setSkillMode(m)
                }
            }

            HStack(spacing: 8) {
                TacticalSearchField(placeholder: "搜索技能名称 / slug / 描述...", text: $skillSearch)
                    .frame(maxWidth: 280)

                filterPill(title: "全部", active: skillScopeFilter == "all") {
                    skillScopeFilter = "all"
                }
                ForEach(skillScopes, id: \.self) { sc in
                    filterPill(title: sc, active: skillScopeFilter == sc) {
                        skillScopeFilter = sc
                    }
                }

                Spacer()

                TacticalActionButton(title: "当前全开", compact: true) {
                    store.batchSetSkills(filteredConsoleSkills, shared: true)
                }
                TacticalActionButton(title: "当前全关", compact: true) {
                    store.batchSetSkills(filteredConsoleSkills, shared: false)
                }
            }

            ScrollView {
                LazyVStack(spacing: 6) {
                    if filteredConsoleSkills.isEmpty {
                        Text("暂无匹配本机技能")
                            .font(.system(size: 12.5))
                            .foregroundColor(TacticalTheme.textMuted)
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 60)
                    } else {
                        ForEach(filteredConsoleSkills) { sk in
                            HStack(spacing: 12) {
                                VStack(alignment: .leading, spacing: 4) {
                                    HStack(spacing: 6) {
                                        Text(sk.name)
                                            .font(.system(size: 12.5, weight: .semibold))
                                            .foregroundColor(TacticalTheme.textPrimary)
                                        Text(sk.slug)
                                            .font(.system(size: 11, design: .monospaced))
                                            .foregroundColor(TacticalTheme.textMuted)
                                        ForEach(sk.scopes ?? [], id: \.self) { sc in
                                            TacticalBadge(text: sc, amber: true)
                                        }
                                        if let files = sk.files, !files.isEmpty {
                                            TacticalBadge(text: "\(files.count) 附属文件", amber: false)
                                        }
                                    }

                                    if let desc = sk.description, !desc.isEmpty {
                                        Text(desc)
                                            .font(.system(size: 11.5))
                                            .foregroundColor(TacticalTheme.textSecondary)
                                            .lineLimit(2)
                                    }
                                }

                                Spacer()

                                if let dir = sk.skill_dir, !dir.isEmpty {
                                    Button {
                                        store.revealPath(dir)
                                    } label: {
                                        Image(systemName: "folder")
                                            .font(.system(size: 11.5))
                                            .foregroundColor(TacticalTheme.textMuted)
                                            .frame(width: 26, height: 26)
                                            .background(RoundedRectangle(cornerRadius: 5).fill(TacticalTheme.bgElevated))
                                    }
                                    .buttonStyle(.plain)
                                    .help("在访达中定位 SKILL.md 目录")
                                }

                                TacticalSwitch(isOn: sk.shared) { val in
                                    store.toggleSkill(sk, shared: val)
                                }
                            }
                            .padding(.horizontal, 12)
                            .padding(.vertical, 9)
                            .background(RoundedRectangle(cornerRadius: 7).fill(TacticalTheme.bgSurface))
                            .overlay(
                                RoundedRectangle(cornerRadius: 7)
                                    .stroke(sk.shared ? TacticalTheme.borderStrong.opacity(0.6) : TacticalTheme.border, lineWidth: 1)
                            )
                        }
                    }
                }
                .padding(.bottom, 8)
            }
        }
        .padding(20)
    }

    // MARK: Pane 4 - Native Logs Viewer

    private var logsPane: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                paneHeader(title: "运行日志", tag: store.logKind == "err" ? "bridge.err.log" : "bridge.out.log")
                Spacer()
                HStack(spacing: 4) {
                    filterPill(title: "标准错误 / 运行事件", active: store.logKind == "err") {
                        store.logKind = "err"
                        store.reloadLogs()
                    }
                    filterPill(title: "标准输出", active: store.logKind == "out") {
                        store.logKind = "out"
                        store.reloadLogs()
                    }
                }
                TacticalActionButton(title: "刷新", symbol: "arrow.clockwise", compact: true) {
                    store.reloadLogs()
                }
                TacticalActionButton(title: "打开目录", symbol: "folder", compact: true) {
                    store.openLogsFolder()
                }
            }

            ScrollView {
                Text(store.logText.isEmpty ? "正在读取日志..." : store.logText)
                    .font(.system(size: 11, design: .monospaced))
                    .foregroundColor(TacticalTheme.textSecondary)
                    .textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(12)
            }
            .background(RoundedRectangle(cornerRadius: 7).fill(TacticalTheme.bgSurface))
            .overlay(RoundedRectangle(cornerRadius: 7).stroke(TacticalTheme.border, lineWidth: 1))
        }
        .padding(20)
        .onAppear {
            store.reloadLogs()
        }
    }

    // MARK: Helpers

    private func paneHeader(title: String, tag: String) -> some View {
        HStack(spacing: 10) {
            Text(title)
                .font(.system(size: 16, weight: .bold))
                .foregroundColor(TacticalTheme.textPrimary)
            TacticalBadge(text: tag, amber: true)
        }
    }

    private func sectionTitle(_ title: String) -> some View {
        Text(title)
            .font(.system(size: 12, weight: .semibold))
            .foregroundColor(TacticalTheme.textSecondary)
    }

    private func filterPill(title: String, active: Bool, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Text(title)
                .font(.system(size: 11, weight: active ? .semibold : .medium, design: .monospaced))
                .foregroundColor(active ? TacticalTheme.amberBright : TacticalTheme.textMuted)
                .padding(.horizontal, 8)
                .padding(.vertical, 4.5)
                .background(
                    RoundedRectangle(cornerRadius: 5, style: .continuous)
                        .fill(active ? TacticalTheme.amberDim : TacticalTheme.bgSurface)
                )
                .overlay(
                    RoundedRectangle(cornerRadius: 5, style: .continuous)
                        .stroke(active ? TacticalTheme.amber.opacity(0.4) : TacticalTheme.border, lineWidth: 1)
                )
        }
        .buttonStyle(.plain)
    }
}

private func compactPath(_ path: String) -> String {
    let home = FileManager.default.homeDirectoryForCurrentUser.path
    if path.hasPrefix(home) {
        return "~" + path.dropFirst(home.count)
    }
    return path
}

// MARK: - AppKit Host (NSPopover + Native NSWindow, Zero Web Views)

final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate {
    private let store = BridgeStore()
    private var statusItem: NSStatusItem!
    private var popover: NSPopover!
    private var consoleWindow: NSWindow?
    private var pollTimer: Timer?

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.accessory)
        NSApp.appearance = NSAppearance(named: .darkAqua)
        installStandardMainMenu()

        store.onOpenConsole = { [weak self] section in
            self?.openNativeConsoleWindow(section: section)
        }
        store.onStatusAppearanceChange = { [weak self] in
            self?.updateStatusItemAppearance()
        }

        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        if let button = statusItem.button {
            button.target = self
            button.action = #selector(handleStatusBarClick(_:))
            button.sendAction(on: [.leftMouseUp, .rightMouseUp])
        }

        popover = NSPopover()
        popover.contentSize = NSSize(width: 400, height: 530)
        popover.behavior = .transient
        popover.animates = true
        popover.appearance = NSAppearance(named: .darkAqua)
        popover.contentViewController = NSHostingController(rootView: MenuBarPopoverView(store: store))

        updateStatusItemAppearance()
        store.fetchStatus()

        pollTimer = Timer.scheduledTimer(withTimeInterval: 3.0, repeats: true) { [weak self] _ in
            self?.store.fetchStatus()
        }
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        openNativeConsoleWindow(section: nil)
        return true
    }

    @objc private func handleStatusBarClick(_ sender: NSStatusBarButton) {
        if popover.isShown {
            popover.performClose(sender)
        } else {
            store.fetchStatus()
            popover.show(relativeTo: sender.bounds, of: sender, preferredEdge: .minY)
            popover.contentViewController?.view.window?.makeKey()
        }
    }

    func openNativeConsoleWindow(section: ConsoleSection?) {
        if popover.isShown {
            popover.performClose(nil)
        }
        if let section {
            store.selectedSection = section
        }

        if consoleWindow == nil {
            let win = NSWindow(
                contentRect: NSRect(x: 0, y: 0, width: 920, height: 600),
                styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
                backing: .buffered,
                defer: false
            )
            win.title = "BeeBridge 本地控制台"
            win.titlebarAppearsTransparent = true
            win.backgroundColor = TacticalTheme.nsBg
            win.appearance = NSAppearance(named: .darkAqua)
            win.isReleasedWhenClosed = false
            win.minSize = NSSize(width: 820, height: 540)
            win.delegate = self
            win.contentView = NSHostingView(rootView: BridgeConsoleWindowView(store: store))
            win.center()
            consoleWindow = win
        }

        NSApp.setActivationPolicy(.regular)
        consoleWindow?.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    func windowWillClose(_ notification: Notification) {
        if (notification.object as? NSWindow) === consoleWindow {
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.1) {
                NSApp.setActivationPolicy(.accessory)
            }
        }
    }

    private func makeStatusBarIcon(state: OverallState, appearance: NSAppearance?) -> NSImage {
        let dotColor: NSColor
        switch state {
        case .daemonDown:
            dotColor = TacticalTheme.nsRed
        case .reconnecting, .busy:
            dotColor = TacticalTheme.nsAmber
        case .ready:
            dotColor = TacticalTheme.nsEmerald
        }

        let canvasSize = NSSize(width: 20, height: 18)
        let img = NSImage(size: canvasSize)
        img.lockFocus()

        let drawBlock = {
            let glyphColor = (state == .busy) ? TacticalTheme.nsAmber : NSColor.labelColor
            let cx: CGFloat = 9.0
            let cy: CGFloat = 9.5

            // Outer tactical hexagon stroke
            let outer = NSBezierPath()
            let outerR: CGFloat = 6.4
            for i in 0..<6 {
                let angle = (CGFloat.pi / 3.0) * CGFloat(i) + CGFloat.pi / 6.0
                let pt = NSPoint(x: cx + outerR * cos(angle), y: cy + outerR * sin(angle))
                if i == 0 { outer.move(to: pt) } else { outer.line(to: pt) }
            }
            outer.close()
            outer.lineWidth = 1.5
            glyphColor.setStroke()
            outer.stroke()

            // Inner core hexagon node
            let inner = NSBezierPath()
            let innerR: CGFloat = 2.4
            for i in 0..<6 {
                let angle = (CGFloat.pi / 3.0) * CGFloat(i) + CGFloat.pi / 6.0
                let pt = NSPoint(x: cx + innerR * cos(angle), y: cy + innerR * sin(angle))
                if i == 0 { inner.move(to: pt) } else { inner.line(to: pt) }
            }
            inner.close()
            glyphColor.setFill()
            inner.fill()

            // Status indicator dot (bottom-right)
            NSColor.windowBackgroundColor.withAlphaComponent(0.9).setFill()
            NSBezierPath(ovalIn: NSRect(x: 12.2, y: 1.2, width: 7.2, height: 7.2)).fill()

            dotColor.setFill()
            NSBezierPath(ovalIn: NSRect(x: 13.2, y: 2.2, width: 5.2, height: 5.2)).fill()
        }

        if let appearance {
            appearance.performAsCurrentDrawingAppearance(drawBlock)
        } else {
            drawBlock()
        }

        img.unlockFocus()
        img.isTemplate = false
        return img
    }

    private func updateStatusItemAppearance() {
        guard let button = statusItem.button else { return }
        let state = store.overallState
        button.title = ""
        button.imagePosition = .imageOnly
        button.image = makeStatusBarIcon(state: state, appearance: button.effectiveAppearance)

        switch state {
        case .daemonDown:
            button.toolTip = "BeeBridge: 后台守护未运行"
        case .reconnecting:
            button.toolTip = "BeeBridge: 重连服务端中"
        case .ready:
            button.toolTip = "BeeBridge: 在线"
        case .busy:
            button.toolTip = "BeeBridge: 执行任务中 (\(store.activeTurns.count))"
        }
    }

    private func installStandardMainMenu() {
        let mainMenu = NSMenu()

        let appMenuItem = NSMenuItem()
        mainMenu.addItem(appMenuItem)
        let appMenu = NSMenu()
        appMenuItem.submenu = appMenu

        let openItem = NSMenuItem(title: "打开控制台", action: #selector(handleMenuOpenConsole), keyEquivalent: "o")
        openItem.target = self
        appMenu.addItem(openItem)

        let closeItem = NSMenuItem(title: "关闭窗口", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        appMenu.addItem(closeItem)

        appMenu.addItem(NSMenuItem.separator())
        appMenu.addItem(NSMenuItem(title: "退出 BeeBridge", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q"))

        let editMenuItem = NSMenuItem()
        mainMenu.addItem(editMenuItem)
        let editMenu = NSMenu(title: "编辑")
        editMenuItem.submenu = editMenu
        editMenu.addItem(NSMenuItem(title: "撤销", action: Selector(("undo:")), keyEquivalent: "z"))
        editMenu.addItem(NSMenuItem(title: "重做", action: Selector(("redo:")), keyEquivalent: "Z"))
        editMenu.addItem(NSMenuItem.separator())
        editMenu.addItem(NSMenuItem(title: "剪切", action: #selector(NSText.cut(_:)), keyEquivalent: "x"))
        editMenu.addItem(NSMenuItem(title: "拷贝", action: #selector(NSText.copy(_:)), keyEquivalent: "c"))
        editMenu.addItem(NSMenuItem(title: "粘贴", action: #selector(NSText.paste(_:)), keyEquivalent: "v"))
        editMenu.addItem(NSMenuItem(title: "全选", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a"))

        NSApp.mainMenu = mainMenu
    }

    @objc private func handleMenuOpenConsole() {
        openNativeConsoleWindow(section: nil)
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.run()
