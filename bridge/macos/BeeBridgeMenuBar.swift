import Cocoa
import Foundation
import SwiftUI

// MARK: - Pure Flat Dark-Gold Palette (Zero Borders, Zero Blue/Purple, Zero Arrow Popover)

enum FlatTheme {
    static let panelBg = Color(red: 13 / 255, green: 13 / 255, blue: 15 / 255)       // #0D0D0F
    static let sidebarBg = Color(red: 11 / 255, green: 11 / 255, blue: 13 / 255)     // #0B0B0D
    static let stageBg = Color(red: 15 / 255, green: 15 / 255, blue: 18 / 255)       // #0F0F12
    static let surface = Color(red: 22 / 255, green: 22 / 255, blue: 26 / 255)       // #16161A
    static let surfaceHover = Color(red: 30 / 255, green: 30 / 255, blue: 36 / 255)  // #1E1E24
    static let surfaceSubtle = Color.white.opacity(0.035)

    static let amber = Color(red: 245 / 255, green: 158 / 255, blue: 11 / 255)       // #F59E0B
    static let amberBright = Color(red: 251 / 255, green: 191 / 255, blue: 36 / 255) // #FBBF24
    static let amberSoft = Color(red: 245 / 255, green: 158 / 255, blue: 11 / 255).opacity(0.14)

    static let emerald = Color(red: 16 / 255, green: 185 / 255, blue: 129 / 255)     // #10B981
    static let red = Color(red: 239 / 255, green: 68 / 255, blue: 68 / 255)          // #EF4444

    static let textPrimary = Color(red: 244 / 255, green: 244 / 255, blue: 246 / 255)
    static let textSecondary = Color(red: 161 / 255, green: 161 / 255, blue: 170 / 255)
    static let textMuted = Color(red: 104 / 255, green: 104 / 255, blue: 115 / 255)

    static let nsAmber = NSColor(calibratedRed: 245 / 255, green: 158 / 255, blue: 11 / 255, alpha: 1.0)
    static let nsEmerald = NSColor(calibratedRed: 16 / 255, green: 185 / 255, blue: 129 / 255, alpha: 1.0)
    static let nsRed = NSColor(calibratedRed: 239 / 255, green: 68 / 255, blue: 68 / 255, alpha: 1.0)
    static let nsStageBg = NSColor(calibratedRed: 15 / 255, green: 15 / 255, blue: 18 / 255, alpha: 1.0)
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
    let cli_label: String?
    let cli_installed: Bool?
    let cli_version: String?
    let can_install_cli: Bool?
    let cli_auth_cmd: String?
    let drivers: [DriverItem]

    var id: String { provider_id }
}

struct CliInstallJob: Decodable {
    let provider_id: String
    let cli_label: String
    let status: String
    let log: String?
    let exit_code: Int?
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
    let cli_install_jobs: [String: CliInstallJob]?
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
        case .daemonDown: return "离线"
        case .reconnecting: return "重连中"
        case .ready: return "在线"
        case .busy: return "运行中"
        }
    }

    var color: Color {
        switch self {
        case .daemonDown: return FlatTheme.red
        case .reconnecting: return FlatTheme.amber
        case .ready: return FlatTheme.emerald
        case .busy: return FlatTheme.amberBright
        }
    }
}

enum ConsoleSection: String, CaseIterable, Identifiable {
    case sessions = "工蜂会话"
    case skills = "共享技能"
    case overview = "节点与目录"
    case logs = "运行日志"

    var id: String { rawValue }

    var symbol: String {
        switch self {
        case .sessions: return "terminal"
        case .skills: return "square.stack.3d.up"
        case .overview: return "cpu"
        case .logs: return "doc.text"
        }
    }
}

// MARK: - Shared Store

final class BridgeStore: ObservableObject {
    @Published var daemonReachable = false
    @Published var connected = false
    @Published var lastError = ""
    @Published var providers: [ProviderItem] = []
    @Published var cliInstallJobs: [String: CliInstallJob] = [:]
    @Published var focusedInstallProviderId: String? = nil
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

    @Published var selectedSection: ConsoleSection = .sessions
    @Published var logKind: String = "err"
    @Published var logText: String = ""

    var statusPort: Int = 4519
    var onOpenConsole: ((ConsoleSection?) -> Void)?
    var onStatusAppearanceChange: (() -> Void)?
    private var fastInstallTimer: Timer?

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

    var sharedSessionCount: Int { sessions.filter(\.shared).count }
    var sharedSkillCount: Int { skills.filter(\.shared).count }

    var serverHostDisplay: String {
        guard let comps = URLComponents(string: serverURL), let host = comps.host else {
            return serverURL.isEmpty ? "未配置服务端" : serverURL
        }
        if let port = comps.port { return "\(host):\(port)" }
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
                    self.cliInstallJobs = st.cli_install_jobs ?? [:]
                    self.activeTurns = Array((st.active_turns ?? [:]).values)
                    self.sessions = st.local_sessions ?? []
                    self.skills = st.local_skills ?? []
                    if !self.cliInstallJobs.values.contains(where: { $0.status == "running" }) {
                        self.stopFastInstallPolling()
                    }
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

    var focusedInstallJob: CliInstallJob? {
        if let pid = focusedInstallProviderId, let job = cliInstallJobs[pid] {
            return job
        }
        return cliInstallJobs.values.first(where: { $0.status == "running" })
    }

    func installOrUpdateCli(for provider: ProviderItem, openOverview: Bool = false) {
        let label = provider.cli_label ?? "\(provider.display_name) CLI"
        focusedInstallProviderId = provider.provider_id
        cliInstallJobs[provider.provider_id] = CliInstallJob(
            provider_id: provider.provider_id,
            cli_label: label,
            status: "running",
            log: "正在启动 \(label) 官方安装/升级流程...\n",
            exit_code: nil
        )
        if openOverview {
            onOpenConsole?(.overview)
        }
        startFastInstallPolling()
        postJSON(path: "/api/local/cli/install", payload: ["provider_id": provider.provider_id]) { [weak self] in
            self?.fetchStatus()
        }
    }

    private func startFastInstallPolling() {
        guard fastInstallTimer == nil else { return }
        fastInstallTimer = Timer.scheduledTimer(withTimeInterval: 0.9, repeats: true) { [weak self] _ in
            self?.fetchStatus()
        }
    }

    private func stopFastInstallPolling() {
        fastInstallTimer?.invalidate()
        fastInstallTimer = nil
    }

    func openInteractiveCliInTerminal(_ command: String) {
        let trimmed = command.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        let scriptURL = FileManager.default.temporaryDirectory
            .appendingPathComponent("beebridge-cli-\(UUID().uuidString.prefix(8)).command")
        let content = """
        #!/bin/zsh
        rm -f "$0"
        export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
        clear
        echo "正在启动 \(trimmed)..."
        exec \(trimmed)
        """
        try? content.write(to: scriptURL, atomically: true, encoding: .utf8)
        try? FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: scriptURL.path)
        NSWorkspace.shared.open(scriptURL)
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
        ) { [weak self] in self?.fetchStatus() }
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
            ["provider_id": $0.provider_id, "external_session_id": $0.external_session_id, "shared": shared]
        }
        postJSON(path: "/api/local/sessions/share", payload: ["items": entries]) { [weak self] in
            self?.fetchStatus()
        }
    }

    func toggleSkill(_ item: LocalSkillItem, shared: Bool) {
        if let idx = skills.firstIndex(where: { $0.slug == item.slug }) {
            skills[idx].shared = shared
        }
        postJSON(path: "/api/local/skills/share", payload: ["slug": item.slug, "shared": shared]) { [weak self] in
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
        NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: expanded)])
    }

    func openLogsFolder() {
        let logsURL = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".bee-work/logs")
        try? FileManager.default.createDirectory(at: logsURL, withIntermediateDirectories: true)
        NSWorkspace.shared.open(logsURL)
    }

    func reloadLogs() {
        let candidates = (logKind == "out")
            ? ["bridge.stdout.log", "bridge.out.log"]
            : ["bridge.stderr.log", "bridge.err.log"]
        let logsDir = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent(".bee-work/logs")
        DispatchQueue.global(qos: .utility).async { [weak self] in
            var chosenData: Data?
            for name in candidates {
                let candidateURL = logsDir.appendingPathComponent(name)
                if let d = try? Data(contentsOf: candidateURL), !d.isEmpty {
                    chosenData = d
                    break
                }
            }
            guard let data = chosenData else {
                DispatchQueue.main.async { self?.logText = "暂无日志记录" }
                return
            }
            let slice = data.count > 48_000 ? data.suffix(48_000) : data
            let text = String(decoding: slice, as: UTF8.self)
            DispatchQueue.main.async { self?.logText = text }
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

// MARK: - Borderless Flat UI Primitives

struct FlatToggle: View {
    let isOn: Bool
    let action: (Bool) -> Void

    var body: some View {
        Button {
            action(!isOn)
        } label: {
            ZStack(alignment: isOn ? .trailing : .leading) {
                RoundedRectangle(cornerRadius: 2, style: .continuous)
                    .fill(isOn ? FlatTheme.amberSoft : Color.white.opacity(0.06))
                    .frame(width: 28, height: 14)

                RoundedRectangle(cornerRadius: 1.5, style: .continuous)
                    .fill(isOn ? FlatTheme.amber : FlatTheme.textMuted.opacity(0.6))
                    .frame(width: 11, height: 8)
                    .padding(.horizontal, 3)
            }
            .animation(.easeOut(duration: 0.12), value: isOn)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }
}

struct FlatButton: View {
    let title: String
    var symbol: String? = nil
    var primary: Bool = false
    var compact: Bool = false
    let action: () -> Void

    @State private var hovered = false

    var body: some View {
        Button(action: action) {
            HStack(spacing: 5) {
                if let symbol {
                    Image(systemName: symbol)
                        .font(.system(size: compact ? 10 : 11, weight: .medium))
                }
                Text(title)
                    .font(.system(size: compact ? 11 : 12, weight: .medium))
                    .lineLimit(1)
            }
            .fixedSize(horizontal: true, vertical: false)
            .foregroundColor(
                primary
                    ? Color.black.opacity(0.92)
                    : (hovered ? FlatTheme.textPrimary : FlatTheme.textSecondary)
            )
            .padding(.horizontal, compact ? 10 : 13)
            .padding(.vertical, compact ? 5 : 6.5)
            .background(
                RoundedRectangle(cornerRadius: 4, style: .continuous)
                    .fill(
                        primary
                            ? (hovered ? FlatTheme.amberBright : FlatTheme.amber)
                            : (hovered ? FlatTheme.surfaceHover : FlatTheme.surface)
                    )
            )
        }
        .buttonStyle(.plain)
        .onHover { hovered = $0 }
    }
}

struct FlatTag: View {
    let text: String
    var accent: Bool = false

    var body: some View {
        Text(text)
            .font(.system(size: 10, weight: .medium, design: .monospaced))
            .lineLimit(1)
            .fixedSize(horizontal: true, vertical: false)
            .foregroundColor(accent ? FlatTheme.amberBright : FlatTheme.textSecondary)
            .padding(.horizontal, 6)
            .padding(.vertical, 2)
            .background(
                RoundedRectangle(cornerRadius: 3, style: .continuous)
                    .fill(accent ? FlatTheme.amberSoft : Color.white.opacity(0.05))
            )
    }
}

struct FlatModeTabs: View {
    let mode: String
    let onSelect: (String) -> Void

    var body: some View {
        HStack(spacing: 2) {
            tab(key: "all", label: "默认共享全部")
            tab(key: "allowlist", label: "仅白名单")
        }
        .padding(2)
        .background(
            RoundedRectangle(cornerRadius: 4, style: .continuous)
                .fill(FlatTheme.surface)
        )
    }

    private func tab(key: String, label: String) -> some View {
        let active = (mode == key)
        return Button {
            if !active { onSelect(key) }
        } label: {
            Text(label)
                .font(.system(size: 11, weight: active ? .medium : .regular))
                .lineLimit(1)
                .fixedSize(horizontal: true, vertical: false)
                .foregroundColor(active ? FlatTheme.amberBright : FlatTheme.textMuted)
                .padding(.horizontal, 9)
                .padding(.vertical, 4)
                .background(
                    RoundedRectangle(cornerRadius: 3, style: .continuous)
                        .fill(active ? FlatTheme.amberSoft : Color.clear)
                )
        }
        .buttonStyle(.plain)
    }
}

struct FlatSearchInput: View {
    let placeholder: String
    @Binding var text: String

    var body: some View {
        HStack(spacing: 7) {
            Image(systemName: "magnifyingglass")
                .font(.system(size: 11))
                .foregroundColor(FlatTheme.textMuted)
            TextField(placeholder, text: $text)
                .textFieldStyle(.plain)
                .font(.system(size: 12))
                .foregroundColor(FlatTheme.textPrimary)
            if !text.isEmpty {
                Button { text = "" } label: {
                    Image(systemName: "xmark")
                        .font(.system(size: 9.5))
                        .foregroundColor(FlatTheme.textMuted)
                }
                .buttonStyle(.plain)
            }
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 6)
        .background(
            RoundedRectangle(cornerRadius: 4, style: .continuous)
                .fill(FlatTheme.surface)
        )
    }
}

// MARK: - Surface 1: Borderless Flat Menu Bar Dropdown (No Top Triangle, No Outer Border)

struct MenuBarDropdownView: View {
    @ObservedObject var store: BridgeStore

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            // 1. Clean Flat Header
            HStack(alignment: .firstTextBaseline) {
                VStack(alignment: .leading, spacing: 3) {
                    Text(store.deviceName.isEmpty ? "BeeBridge" : store.deviceName)
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundColor(FlatTheme.textPrimary)

                    Text(store.serverHostDisplay)
                        .font(.system(size: 10.5, design: .monospaced))
                        .foregroundColor(FlatTheme.textMuted)
                        .lineLimit(1)
                }

                Spacer()

                HStack(spacing: 5) {
                    Circle()
                        .fill(store.overallState.color)
                        .frame(width: 6, height: 6)
                    Text(store.overallState.label)
                        .font(.system(size: 11, weight: .medium))
                        .foregroundColor(store.overallState.color)
                }
            }

            // 2. Flat Agent Channels
            if !store.daemonReachable {
                HStack {
                    Text("后台服务未启动")
                        .font(.system(size: 11.5))
                        .foregroundColor(FlatTheme.textSecondary)
                    Spacer()
                    FlatButton(title: "启动", primary: true, compact: true) {
                        store.restartDaemon()
                    }
                }
                .padding(10)
                .background(
                    RoundedRectangle(cornerRadius: 5, style: .continuous)
                        .fill(FlatTheme.surface)
                )
            } else if !store.providers.isEmpty {
                VStack(spacing: 7) {
                    ForEach(store.providers) { p in
                        let job = store.cliInstallJobs[p.provider_id]
                        let isInstalling = (job?.status == "running")
                        HStack(spacing: 8) {
                            Circle()
                                .fill(
                                    isInstalling
                                        ? FlatTheme.amber
                                        : (p.available ? FlatTheme.emerald : FlatTheme.textMuted.opacity(0.35))
                                )
                                .frame(width: 5, height: 5)
                            Text(p.display_name)
                                .font(.system(size: 12))
                                .foregroundColor(p.available ? FlatTheme.textPrimary : FlatTheme.textSecondary)
                                .lineLimit(1)
                            Spacer()
                            if isInstalling {
                                Text("安装中...")
                                    .font(.system(size: 10.5, design: .monospaced))
                                    .foregroundColor(FlatTheme.amber)
                            } else if p.available {
                                Text("就绪")
                                    .font(.system(size: 10.5, design: .monospaced))
                                    .foregroundColor(FlatTheme.emerald)
                            } else if p.can_install_cli == true {
                                Button {
                                    store.installOrUpdateCli(for: p, openOverview: true)
                                } label: {
                                    Text("安装 CLI")
                                        .font(.system(size: 10, weight: .medium))
                                        .foregroundColor(Color.black.opacity(0.9))
                                        .padding(.horizontal, 7)
                                        .padding(.vertical, 2.5)
                                        .background(
                                            RoundedRectangle(cornerRadius: 3, style: .continuous)
                                                .fill(FlatTheme.amber)
                                        )
                                }
                                .buttonStyle(.plain)
                            } else {
                                Text("待机")
                                    .font(.system(size: 10.5, design: .monospaced))
                                    .foregroundColor(FlatTheme.textMuted)
                            }
                        }
                    }
                }
                .padding(.vertical, 2)
            }

            // 3. Two Flat Tonal Metric Tiles (Zero Borders)
            HStack(spacing: 8) {
                FlatMetricBlock(
                    label: "工蜂会话",
                    activeCount: store.sharedSessionCount,
                    totalCount: store.sessions.count
                ) {
                    store.onOpenConsole?(.sessions)
                }

                FlatMetricBlock(
                    label: "共享技能",
                    activeCount: store.sharedSkillCount,
                    totalCount: store.skills.count
                ) {
                    store.onOpenConsole?(.skills)
                }
            }

            // 4. Flat Bottom Actions
            HStack(spacing: 6) {
                FlatButton(title: "打开控制台", primary: true, compact: true) {
                    store.onOpenConsole?(.sessions)
                }

                Spacer()

                FlatIconBtn(symbol: "arrow.clockwise", help: "刷新探针") {
                    store.refreshProbe()
                }

                FlatIconBtn(symbol: "bolt.horizontal", help: "重启后台服务") {
                    store.restartDaemon()
                }

                FlatGhostTextBtn(title: "退出") {
                    NSApplication.shared.terminate(nil)
                }
            }
        }
        .padding(16)
        .frame(width: 288)
        .background(
            RoundedRectangle(cornerRadius: 8, style: .continuous)
                .fill(FlatTheme.panelBg)
        )
        .preferredColorScheme(.dark)
    }
}

private struct FlatMetricBlock: View {
    let label: String
    let activeCount: Int
    let totalCount: Int
    let action: () -> Void

    @State private var hovered = false

    var body: some View {
        Button(action: action) {
            VStack(alignment: .leading, spacing: 6) {
                HStack {
                    Text(label)
                        .font(.system(size: 11))
                        .foregroundColor(hovered ? FlatTheme.textPrimary : FlatTheme.textSecondary)
                    Spacer()
                    Image(systemName: "chevron.right")
                        .font(.system(size: 9, weight: .medium))
                        .foregroundColor(hovered ? FlatTheme.amber : FlatTheme.textMuted)
                }

                HStack(alignment: .firstTextBaseline, spacing: 3) {
                    Text("\(activeCount)")
                        .font(.system(size: 21, weight: .medium, design: .monospaced))
                        .foregroundColor(FlatTheme.textPrimary)
                    Text("/ \(totalCount)")
                        .font(.system(size: 11, design: .monospaced))
                        .foregroundColor(FlatTheme.textMuted)
                }
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 10)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(
                RoundedRectangle(cornerRadius: 5, style: .continuous)
                    .fill(hovered ? FlatTheme.surfaceHover : FlatTheme.surface)
            )
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { hovered = $0 }
    }
}

private struct FlatIconBtn: View {
    let symbol: String
    let help: String
    let action: () -> Void

    @State private var hovered = false

    var body: some View {
        Button(action: action) {
            Image(systemName: symbol)
                .font(.system(size: 11))
                .foregroundColor(hovered ? FlatTheme.textPrimary : FlatTheme.textSecondary)
                .frame(width: 26, height: 26)
                .background(
                    RoundedRectangle(cornerRadius: 4, style: .continuous)
                        .fill(hovered ? FlatTheme.surfaceHover : Color.clear)
                )
        }
        .buttonStyle(.plain)
        .help(help)
        .onHover { hovered = $0 }
    }
}

private struct FlatGhostTextBtn: View {
    let title: String
    let action: () -> Void

    @State private var hovered = false

    var body: some View {
        Button(action: action) {
            Text(title)
                .font(.system(size: 11))
                .foregroundColor(hovered ? FlatTheme.textPrimary : FlatTheme.textMuted)
                .padding(.horizontal, 7)
                .padding(.vertical, 5)
                .background(
                    RoundedRectangle(cornerRadius: 4, style: .continuous)
                        .fill(hovered ? FlatTheme.surfaceHover : Color.clear)
                )
        }
        .buttonStyle(.plain)
        .onHover { hovered = $0 }
    }
}

// MARK: - Surface 2: Borderless Flat Native Console Window

struct BridgeConsoleWindowView: View {
    @ObservedObject var store: BridgeStore
    @State private var sessionSearch = ""
    @State private var sessionProviderFilter = "all"
    @State private var skillSearch = ""
    @State private var skillScopeFilter = "all"

    var body: some View {
        HStack(spacing: 0) {
            // Flat Left Navigation Sidebar (No Right Border Line — Pure Tonal Separation)
            VStack(alignment: .leading, spacing: 0) {
                VStack(alignment: .leading, spacing: 4) {
                    HStack(spacing: 6) {
                        Circle()
                            .fill(store.overallState.color)
                            .frame(width: 6, height: 6)
                        Text(store.deviceName.isEmpty ? "BeeBridge" : store.deviceName)
                            .font(.system(size: 13, weight: .semibold))
                            .foregroundColor(FlatTheme.textPrimary)
                            .lineLimit(1)
                    }
                    Text(store.serverHostDisplay)
                        .font(.system(size: 10.5, design: .monospaced))
                        .foregroundColor(FlatTheme.textMuted)
                        .lineLimit(1)
                }
                .padding(.horizontal, 16)
                .padding(.top, 38)
                .padding(.bottom, 20)

                VStack(spacing: 3) {
                    ForEach(ConsoleSection.allCases) { sec in
                        sidebarItem(sec)
                    }
                }
                .padding(.horizontal, 10)

                Spacer()

                HStack(spacing: 6) {
                    FlatButton(
                        title: store.refreshing ? "同步中" : "刷新",
                        symbol: "arrow.clockwise",
                        compact: true
                    ) {
                        store.refreshProbe()
                    }

                    FlatButton(
                        title: store.restarting ? "重启中" : "重启服务",
                        symbol: "bolt.horizontal",
                        compact: true
                    ) {
                        store.restartDaemon()
                    }
                }
                .padding(14)
            }
            .frame(width: 196)
            .background(FlatTheme.sidebarBg)

            // Main Flat Content Stage
            ZStack {
                FlatTheme.stageBg.ignoresSafeArea()

                switch store.selectedSection {
                case .sessions:
                    sessionsPane
                case .skills:
                    skillsPane
                case .overview:
                    overviewPane
                case .logs:
                    logsPane
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
        .frame(minWidth: 840, minHeight: 560)
        .background(FlatTheme.stageBg)
        .preferredColorScheme(.dark)
        .onChange(of: store.selectedSection) {
            if store.selectedSection == .logs {
                store.reloadLogs()
            }
        }
    }

    private func sidebarItem(_ sec: ConsoleSection) -> some View {
        let active = (store.selectedSection == sec)
        let countText: String? = {
            switch sec {
            case .sessions: return "\(store.sharedSessionCount)/\(store.sessions.count)"
            case .skills: return "\(store.sharedSkillCount)/\(store.skills.count)"
            default: return nil
            }
        }()

        return Button {
            store.selectedSection = sec
        } label: {
            HStack(spacing: 9) {
                Image(systemName: sec.symbol)
                    .font(.system(size: 11.5, weight: .medium))
                    .foregroundColor(active ? FlatTheme.amber : FlatTheme.textMuted)
                    .frame(width: 16)

                Text(sec.rawValue)
                    .font(.system(size: 12.5, weight: active ? .medium : .regular))
                    .foregroundColor(active ? FlatTheme.textPrimary : FlatTheme.textSecondary)

                Spacer()

                if let countText {
                    Text(countText)
                        .font(.system(size: 10.5, design: .monospaced))
                        .foregroundColor(active ? FlatTheme.amberBright : FlatTheme.textMuted)
                }
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 8)
            .background(
                RoundedRectangle(cornerRadius: 5, style: .continuous)
                    .fill(active ? FlatTheme.surface : Color.clear)
            )
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }

    // MARK: Pane 1 - Flat Sessions List

    private var sessionProviders: [String] {
        Array(Set(store.sessions.map(\.provider_id))).sorted()
    }

    private var filteredConsoleSessions: [LocalSessionItem] {
        let q = sessionSearch.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        return store.sessions.filter { s in
            if sessionProviderFilter != "all" && s.provider_id != sessionProviderFilter { return false }
            if q.isEmpty { return true }
            return s.title.lowercased().contains(q)
                || s.working_dir.lowercased().contains(q)
                || s.external_session_id.lowercased().contains(q)
                || s.provider_id.lowercased().contains(q)
        }
    }

    private var sessionsPane: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack(alignment: .center) {
                HStack(alignment: .firstTextBaseline, spacing: 10) {
                    Text("工蜂会话")
                        .font(.system(size: 17, weight: .semibold))
                        .foregroundColor(FlatTheme.textPrimary)
                    Text("\(store.sharedSessionCount) / \(store.sessions.count) 已共享")
                        .font(.system(size: 12, design: .monospaced))
                        .foregroundColor(FlatTheme.amber)
                }
                Spacer()
                FlatModeTabs(mode: store.sessionShareMode) { m in
                    store.setSessionMode(m)
                }
            }

            HStack(spacing: 8) {
                FlatSearchInput(placeholder: "搜索会话标题、目录或 ID...", text: $sessionSearch)
                    .frame(maxWidth: 260)

                filterChip(title: "全部", active: sessionProviderFilter == "all") {
                    sessionProviderFilter = "all"
                }
                ForEach(sessionProviders, id: \.self) { pid in
                    filterChip(title: pid, active: sessionProviderFilter == pid) {
                        sessionProviderFilter = pid
                    }
                }

                Spacer()

                FlatButton(title: "全部开启", compact: true) {
                    store.batchSetSessions(filteredConsoleSessions, shared: true)
                }
                FlatButton(title: "全部关闭", compact: true) {
                    store.batchSetSessions(filteredConsoleSessions, shared: false)
                }
            }

            ScrollView {
                LazyVStack(spacing: 4) {
                    if filteredConsoleSessions.isEmpty {
                        emptyHint("暂无匹配的本机会话")
                    } else {
                        ForEach(filteredConsoleSessions) { item in
                            FlatSessionRow(
                                item: item,
                                onReveal: { store.revealPath(item.working_dir) },
                                onToggle: { store.toggleSession(item, shared: $0) }
                            )
                        }
                    }
                }
            }
        }
        .padding(24)
    }

    // MARK: Pane 2 - Flat Skills List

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
            if skillScopeFilter != "all" && !(sk.scopes ?? []).contains(skillScopeFilter) { return false }
            if q.isEmpty { return true }
            return sk.name.lowercased().contains(q)
                || sk.slug.lowercased().contains(q)
                || (sk.description ?? "").lowercased().contains(q)
        }
    }

    private var skillsPane: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack(alignment: .center) {
                HStack(alignment: .firstTextBaseline, spacing: 10) {
                    Text("共享技能")
                        .font(.system(size: 17, weight: .semibold))
                        .foregroundColor(FlatTheme.textPrimary)
                    Text("\(store.sharedSkillCount) / \(store.skills.count) 已共享")
                        .font(.system(size: 12, design: .monospaced))
                        .foregroundColor(FlatTheme.amber)
                }
                Spacer()
                FlatModeTabs(mode: store.skillShareMode) { m in
                    store.setSkillMode(m)
                }
            }

            HStack(spacing: 8) {
                FlatSearchInput(placeholder: "搜索技能名称、slug 或说明...", text: $skillSearch)
                    .frame(maxWidth: 260)

                filterChip(title: "全部", active: skillScopeFilter == "all") {
                    skillScopeFilter = "all"
                }
                ForEach(skillScopes, id: \.self) { sc in
                    filterChip(title: sc, active: skillScopeFilter == sc) {
                        skillScopeFilter = sc
                    }
                }

                Spacer()

                FlatButton(title: "全部开启", compact: true) {
                    store.batchSetSkills(filteredConsoleSkills, shared: true)
                }
                FlatButton(title: "全部关闭", compact: true) {
                    store.batchSetSkills(filteredConsoleSkills, shared: false)
                }
            }

            ScrollView {
                LazyVStack(spacing: 4) {
                    if filteredConsoleSkills.isEmpty {
                        emptyHint("暂无匹配的本机技能")
                    } else {
                        ForEach(filteredConsoleSkills) { sk in
                            FlatSkillRow(
                                item: sk,
                                onReveal: {
                                    if let d = sk.skill_dir, !d.isEmpty { store.revealPath(d) }
                                },
                                onToggle: { store.toggleSkill(sk, shared: $0) }
                            )
                        }
                    }
                }
            }
        }
        .padding(24)
    }

    // MARK: Pane 3 - Node & Directories

    private var overviewPane: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 22) {
                HStack(alignment: .firstTextBaseline, spacing: 10) {
                    Text("节点与目录")
                        .font(.system(size: 17, weight: .semibold))
                        .foregroundColor(FlatTheme.textPrimary)
                    Text(store.overallState.label)
                        .font(.system(size: 12, weight: .medium))
                        .foregroundColor(store.overallState.color)
                }

                if !store.lastError.isEmpty && !store.connected {
                    Text(store.lastError)
                        .font(.system(size: 11.5, design: .monospaced))
                        .foregroundColor(FlatTheme.red)
                        .padding(12)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background(
                            RoundedRectangle(cornerRadius: 5, style: .continuous)
                                .fill(FlatTheme.red.opacity(0.1))
                        )
                }

                // Providers + One-Click CLI Install / Upgrade
                VStack(alignment: .leading, spacing: 10) {
                    Text("本机 Agent 通道与 CLI 管理")
                        .font(.system(size: 12, weight: .medium))
                        .foregroundColor(FlatTheme.textSecondary)

                    HStack(alignment: .top, spacing: 10) {
                        ForEach(store.providers) { p in
                            let job = store.cliInstallJobs[p.provider_id]
                            let isInstalling = (job?.status == "running")
                            let cliInstalled = (p.cli_installed ?? false)
                            let cliLabel = p.cli_label ?? "\(p.display_name) CLI"

                            VStack(alignment: .leading, spacing: 10) {
                                HStack {
                                    Circle()
                                        .fill(
                                            isInstalling
                                                ? FlatTheme.amber
                                                : (p.available ? FlatTheme.emerald : FlatTheme.textMuted.opacity(0.4))
                                        )
                                        .frame(width: 6, height: 6)
                                    Text(p.display_name)
                                        .font(.system(size: 13, weight: .semibold))
                                        .foregroundColor(FlatTheme.textPrimary)
                                        .lineLimit(1)
                                    Spacer()
                                    Text(isInstalling ? "安装中" : (p.available ? "就绪" : "待机"))
                                        .font(.system(size: 11, weight: .medium, design: .monospaced))
                                        .foregroundColor(
                                            isInstalling
                                                ? FlatTheme.amber
                                                : (p.available ? FlatTheme.emerald : FlatTheme.textMuted)
                                        )
                                        .lineLimit(1)
                                        .fixedSize(horizontal: true, vertical: false)
                                }

                                // CLI Version Summary
                                HStack(spacing: 6) {
                                    Text(cliLabel)
                                        .font(.system(size: 11))
                                        .foregroundColor(FlatTheme.textSecondary)
                                        .lineLimit(1)
                                    Spacer()
                                    Text(
                                        cliInstalled
                                            ? ((p.cli_version ?? "").isEmpty ? "已安装" : (p.cli_version ?? "已安装"))
                                            : "未安装"
                                    )
                                    .font(.system(size: 10, design: .monospaced))
                                    .foregroundColor(cliInstalled ? FlatTheme.textSecondary : FlatTheme.textMuted)
                                    .lineLimit(1)
                                }

                                // Clean Single-Line Drivers (No Mid-Word Wrapping)
                                VStack(alignment: .leading, spacing: 4) {
                                    ForEach(p.drivers) { dr in
                                        HStack(spacing: 6) {
                                            Text(shortDriverName(dr.driver_id, providerId: p.provider_id))
                                                .font(.system(size: 10.5, design: .monospaced))
                                                .foregroundColor(FlatTheme.textMuted)
                                                .lineLimit(1)
                                            Spacer()
                                            Text(shortDriverStatus(dr.status))
                                                .font(.system(size: 10, design: .monospaced))
                                                .foregroundColor(dr.available ? FlatTheme.emerald : FlatTheme.textMuted)
                                                .lineLimit(1)
                                                .fixedSize(horizontal: true, vertical: false)
                                        }
                                    }
                                }

                                Spacer(minLength: 2)

                                // Interactive One-Click Install / Upgrade Latest CLI Row
                                if p.can_install_cli == true {
                                    HStack(spacing: 6) {
                                        if isInstalling {
                                            FlatButton(
                                                title: "正在安装...",
                                                symbol: "arrow.down.circle",
                                                compact: true
                                            ) {
                                                store.focusedInstallProviderId = p.provider_id
                                            }
                                        } else if !cliInstalled {
                                            FlatButton(
                                                title: "安装 \(cliLabel)",
                                                symbol: "arrow.down.to.line",
                                                primary: true,
                                                compact: true
                                            ) {
                                                store.installOrUpdateCli(for: p)
                                            }
                                        } else {
                                            FlatButton(
                                                title: "更新至最新",
                                                symbol: "arrow.triangle.2.circlepath",
                                                compact: true
                                            ) {
                                                store.installOrUpdateCli(for: p)
                                            }

                                            if let authCmd = p.cli_auth_cmd, !authCmd.isEmpty {
                                                FlatIconBtn(
                                                    symbol: "terminal",
                                                    help: "在终端启动 \(cliLabel) 完成登录或配置"
                                                ) {
                                                    store.openInteractiveCliInTerminal(authCmd)
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                            .padding(14)
                            .frame(maxWidth: .infinity, minHeight: 170, alignment: .topLeading)
                            .background(
                                RoundedRectangle(cornerRadius: 6, style: .continuous)
                                    .fill(FlatTheme.surface)
                            )
                        }
                    }

                    // Live CLI Installer Output Drawer
                    if let job = store.focusedInstallJob {
                        VStack(alignment: .leading, spacing: 8) {
                            HStack(spacing: 8) {
                                Circle()
                                    .fill(
                                        job.status == "running"
                                            ? FlatTheme.amber
                                            : (job.status == "succeeded" ? FlatTheme.emerald : FlatTheme.red)
                                    )
                                    .frame(width: 6, height: 6)

                                Text("\(job.cli_label) 安装输出")
                                    .font(.system(size: 11.5, weight: .medium))
                                    .foregroundColor(FlatTheme.textPrimary)

                                Text(
                                    job.status == "running"
                                        ? "执行中..."
                                        : (job.status == "succeeded" ? "已完成" : "执行失败")
                                )
                                .font(.system(size: 10.5, design: .monospaced))
                                .foregroundColor(
                                    job.status == "running"
                                        ? FlatTheme.amber
                                        : (job.status == "succeeded" ? FlatTheme.emerald : FlatTheme.red)
                                )

                                Spacer()

                                if job.status != "running" {
                                    FlatGhostTextBtn(title: "收起") {
                                        store.focusedInstallProviderId = nil
                                    }
                                }
                            }

                            ScrollView {
                                Text(job.log ?? "")
                                    .font(.system(size: 11, design: .monospaced))
                                    .foregroundColor(FlatTheme.textSecondary)
                                    .textSelection(.enabled)
                                    .frame(maxWidth: .infinity, alignment: .leading)
                                    .padding(10)
                            }
                            .frame(maxHeight: 160)
                            .background(
                                RoundedRectangle(cornerRadius: 5, style: .continuous)
                                    .fill(FlatTheme.sidebarBg)
                            )
                        }
                        .padding(12)
                        .background(
                            RoundedRectangle(cornerRadius: 6, style: .continuous)
                                .fill(FlatTheme.surface)
                        )
                    }
                }

                // Connection Config
                VStack(alignment: .leading, spacing: 8) {
                    Text("服务端连接")
                        .font(.system(size: 12, weight: .medium))
                        .foregroundColor(FlatTheme.textSecondary)

                    VStack(spacing: 12) {
                        HStack(spacing: 12) {
                            flatField(label: "节点名称", placeholder: "macmini", text: $store.editDeviceName)
                            flatField(label: "服务端地址", placeholder: "https://bee-work.example.com", text: $store.editServerURL, mono: true)
                        }

                        flatField(
                            label: "更新配对令牌 (留空保持现有 \(store.tokenMasked))",
                            placeholder: "粘贴新配对 Token...",
                            text: $store.editToken,
                            mono: true
                        )

                        HStack(spacing: 8) {
                            Spacer()
                            FlatButton(title: "保存配置") {
                                store.saveConnectionConfig(restartAfter: false)
                            }
                            FlatButton(title: "保存并重连", primary: true) {
                                store.saveConnectionConfig(restartAfter: true)
                            }
                        }
                    }
                    .padding(14)
                    .background(
                        RoundedRectangle(cornerRadius: 6, style: .continuous)
                            .fill(FlatTheme.surface)
                    )
                }

                // Directories
                HStack(alignment: .top, spacing: 12) {
                    flatDirSection(
                        title: "授权工作目录",
                        paths: store.allowedRoots,
                        canRemoveLast: false,
                        onAdd: { store.addAllowedRoot() },
                        onRemove: { store.removeAllowedRoot($0) }
                    )

                    flatDirSection(
                        title: "额外技能目录",
                        paths: store.extraSkillDirs,
                        canRemoveLast: true,
                        onAdd: { store.addExtraSkillDir() },
                        onRemove: { store.removeExtraSkillDir($0) }
                    )
                }
            }
            .padding(24)
        }
    }

    // MARK: Pane 4 - Logs

    private var logsPane: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack {
                Text("运行日志")
                    .font(.system(size: 17, weight: .semibold))
                    .foregroundColor(FlatTheme.textPrimary)
                Spacer()
                filterChip(title: "运行事件", active: store.logKind == "err") {
                    store.logKind = "err"
                    store.reloadLogs()
                }
                filterChip(title: "标准输出", active: store.logKind == "out") {
                    store.logKind = "out"
                    store.reloadLogs()
                }
                FlatButton(title: "刷新", symbol: "arrow.clockwise", compact: true) {
                    store.reloadLogs()
                }
                FlatButton(title: "打开目录", symbol: "folder", compact: true) {
                    store.openLogsFolder()
                }
            }

            ScrollView {
                Text(store.logText.isEmpty ? "正在读取日志..." : store.logText)
                    .font(.system(size: 11, design: .monospaced))
                    .foregroundColor(FlatTheme.textSecondary)
                    .textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(14)
            }
            .background(
                RoundedRectangle(cornerRadius: 6, style: .continuous)
                    .fill(FlatTheme.surface)
            )
        }
        .padding(24)
        .onAppear {
            store.reloadLogs()
        }
    }

    private func flatField(label: String, placeholder: String, text: Binding<String>, mono: Bool = false) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            Text(label)
                .font(.system(size: 11))
                .foregroundColor(FlatTheme.textMuted)
            TextField(placeholder, text: text)
                .textFieldStyle(.plain)
                .font(.system(size: 12, design: mono ? .monospaced : .default))
                .foregroundColor(FlatTheme.textPrimary)
                .padding(.horizontal, 10)
                .padding(.vertical, 6.5)
                .background(
                    RoundedRectangle(cornerRadius: 4, style: .continuous)
                        .fill(FlatTheme.stageBg)
                )
                .onChange(of: text.wrappedValue) {
                    store.configDirty = true
                }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func flatDirSection(
        title: String,
        paths: [String],
        canRemoveLast: Bool,
        onAdd: @escaping () -> Void,
        onRemove: @escaping (String) -> Void
    ) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text(title)
                    .font(.system(size: 12, weight: .medium))
                    .foregroundColor(FlatTheme.textSecondary)
                Spacer()
                FlatButton(title: "添加", symbol: "plus", compact: true, action: onAdd)
            }

            VStack(spacing: 4) {
                if paths.isEmpty {
                    Text("未配置额外目录")
                        .font(.system(size: 11.5))
                        .foregroundColor(FlatTheme.textMuted)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(12)
                        .background(
                            RoundedRectangle(cornerRadius: 5, style: .continuous)
                                .fill(FlatTheme.surface)
                        )
                } else {
                    ForEach(paths, id: \.self) { p in
                        HStack(spacing: 8) {
                            Text(p)
                                .font(.system(size: 11, design: .monospaced))
                                .foregroundColor(FlatTheme.textPrimary)
                                .lineLimit(1)
                            Spacer()
                            Button { store.revealPath(p) } label: {
                                Image(systemName: "arrow.up.right")
                                    .font(.system(size: 10.5))
                                    .foregroundColor(FlatTheme.textMuted)
                            }
                            .buttonStyle(.plain)

                            if canRemoveLast || paths.count > 1 {
                                Button { onRemove(p) } label: {
                                    Image(systemName: "xmark")
                                        .font(.system(size: 10.5))
                                        .foregroundColor(FlatTheme.textMuted)
                                }
                                .buttonStyle(.plain)
                            }
                        }
                        .padding(.horizontal, 12)
                        .padding(.vertical, 9)
                        .background(
                            RoundedRectangle(cornerRadius: 5, style: .continuous)
                                .fill(FlatTheme.surface)
                        )
                    }
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func filterChip(title: String, active: Bool, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Text(title)
                .font(.system(size: 11, weight: active ? .medium : .regular, design: .monospaced))
                .lineLimit(1)
                .fixedSize(horizontal: true, vertical: false)
                .foregroundColor(active ? FlatTheme.amberBright : FlatTheme.textMuted)
                .padding(.horizontal, 9)
                .padding(.vertical, 5)
                .background(
                    RoundedRectangle(cornerRadius: 4, style: .continuous)
                        .fill(active ? FlatTheme.amberSoft : FlatTheme.surface)
                )
        }
        .buttonStyle(.plain)
    }

    private func emptyHint(_ text: String) -> some View {
        Text(text)
            .font(.system(size: 12))
            .foregroundColor(FlatTheme.textMuted)
            .frame(maxWidth: .infinity)
            .padding(.vertical, 64)
    }
}

private struct FlatSessionRow: View {
    let item: LocalSessionItem
    let onReveal: () -> Void
    let onToggle: (Bool) -> Void

    @State private var hovered = false

    var body: some View {
        HStack(spacing: 12) {
            FlatTag(text: item.provider_id, accent: item.shared)
                .frame(minWidth: 92, alignment: .leading)

            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 8) {
                    Text(item.title)
                        .font(.system(size: 12.5, weight: .medium))
                        .foregroundColor(item.shared ? FlatTheme.textPrimary : FlatTheme.textSecondary)
                        .lineLimit(1)
                    Text("#\(String(item.external_session_id.prefix(8)))")
                        .font(.system(size: 10.5, design: .monospaced))
                        .foregroundColor(FlatTheme.textMuted)
                        .lineLimit(1)
                        .fixedSize(horizontal: true, vertical: false)
                }

                Text(compactPath(item.working_dir))
                    .font(.system(size: 11, design: .monospaced))
                    .foregroundColor(FlatTheme.textMuted)
                    .lineLimit(1)
            }

            Spacer()

            if hovered {
                FlatIconBtn(symbol: "folder", help: "在访达中打开", action: onReveal)
            }

            FlatToggle(isOn: item.shared, action: onToggle)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 9)
        .background(
            RoundedRectangle(cornerRadius: 5, style: .continuous)
                .fill(hovered ? FlatTheme.surfaceHover : FlatTheme.surface)
        )
        .onHover { hovered = $0 }
    }
}

private struct FlatSkillRow: View {
    let item: LocalSkillItem
    let onReveal: () -> Void
    let onToggle: (Bool) -> Void

    @State private var hovered = false

    var body: some View {
        HStack(spacing: 12) {
            VStack(alignment: .leading, spacing: 3) {
                HStack(spacing: 7) {
                    Text(item.name)
                        .font(.system(size: 12.5, weight: .medium))
                        .foregroundColor(item.shared ? FlatTheme.textPrimary : FlatTheme.textSecondary)
                        .lineLimit(1)
                    Text(item.slug)
                        .font(.system(size: 10.5, design: .monospaced))
                        .foregroundColor(FlatTheme.textMuted)
                        .lineLimit(1)
                    ForEach(item.scopes ?? [], id: \.self) { sc in
                        FlatTag(text: sc, accent: item.shared)
                    }
                }

                if let desc = item.description, !desc.isEmpty {
                    Text(desc)
                        .font(.system(size: 11))
                        .foregroundColor(FlatTheme.textMuted)
                        .lineLimit(1)
                }
            }

            Spacer()

            if hovered, let d = item.skill_dir, !d.isEmpty {
                FlatIconBtn(symbol: "folder", help: "在访达中定位", action: onReveal)
            }

            FlatToggle(isOn: item.shared, action: onToggle)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 9)
        .background(
            RoundedRectangle(cornerRadius: 5, style: .continuous)
                .fill(hovered ? FlatTheme.surfaceHover : FlatTheme.surface)
        )
        .onHover { hovered = $0 }
    }
}

private func shortDriverName(_ driverId: String, providerId: String) -> String {
    let prefix = "\(providerId)."
    if driverId.hasPrefix(prefix) {
        return String(driverId.dropFirst(prefix.count))
    }
    return driverId
}

private func shortDriverStatus(_ status: String) -> String {
    switch status {
    case "ready": return "ready"
    case "installed_no_rpc": return "app_detected"
    case "not_installed": return "not_installed"
    default: return status
    }
}

private func compactPath(_ path: String) -> String {
    let home = FileManager.default.homeDirectoryForCurrentUser.path
    if path.hasPrefix(home) {
        return "~" + path.dropFirst(home.count)
    }
    return path
}

// MARK: - Borderless Floating Dropdown NSPanel (Zero Top-Center Arrow Triangle, Zero System Bezel)

final class BorderlessDropdownPanel: NSPanel {
    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { false }
}

final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate {
    private let store = BridgeStore()
    private var statusItem: NSStatusItem!
    private var dropdownPanel: BorderlessDropdownPanel?
    private var consoleWindow: NSWindow?
    private var pollTimer: Timer?
    private var globalClickMonitor: Any?
    private var localKeyMonitor: Any?

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.accessory)
        NSApp.appearance = NSAppearance(named: .darkAqua)
        if let iconURL = Bundle.main.url(forResource: "AppIcon", withExtension: "icns"),
           let appIcon = NSImage(contentsOf: iconURL) {
            NSApp.applicationIconImage = appIcon
        }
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

        setupDropdownPanel()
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

    private func setupDropdownPanel() {
        let hosting = NSHostingView(rootView: MenuBarDropdownView(store: store))
        hosting.frame = NSRect(x: 0, y: 0, width: 288, height: 240)

        let panel = BorderlessDropdownPanel(
            contentRect: hosting.frame,
            styleMask: [.borderless, .nonactivatingPanel],
            backing: .buffered,
            defer: false
        )
        panel.level = .popUpMenu
        panel.backgroundColor = .clear
        panel.isOpaque = false
        panel.hasShadow = true
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .transient]
        panel.appearance = NSAppearance(named: .darkAqua)
        panel.delegate = self
        panel.contentView = hosting
        dropdownPanel = panel
    }

    @objc private func handleStatusBarClick(_ sender: NSStatusBarButton) {
        if dropdownPanel?.isVisible == true {
            closeDropdownPanel()
        } else {
            showDropdownPanel(relativeTo: sender)
        }
    }

    private func showDropdownPanel(relativeTo button: NSStatusBarButton) {
        guard let panel = dropdownPanel,
              let hosting = panel.contentView,
              let btnWindow = button.window else { return }

        store.fetchStatus()
        let fitting = hosting.fittingSize
        let width: CGFloat = 288
        let height = max(fitting.height, 180)
        panel.setContentSize(NSSize(width: width, height: height))

        let btnRectInWindow = button.convert(button.bounds, to: nil)
        let btnRectInScreen = btnWindow.convertToScreen(btnRectInWindow)

        var originX = round(btnRectInScreen.midX - width * 0.5)
        if let screen = btnWindow.screen ?? NSScreen.main {
            let visible = screen.visibleFrame
            originX = max(visible.minX + 8, min(originX, visible.maxX - width - 8))
        }
        let originY = round(btnRectInScreen.minY - height - 5)

        panel.setFrameOrigin(NSPoint(x: originX, y: originY))
        panel.makeKeyAndOrderFront(nil)
        installDismissMonitors()
    }

    private func closeDropdownPanel() {
        removeDismissMonitors()
        dropdownPanel?.orderOut(nil)
    }

    private func installDismissMonitors() {
        removeDismissMonitors()
        globalClickMonitor = NSEvent.addGlobalMonitorForEvents(
            matching: [.leftMouseDown, .rightMouseDown, .otherMouseDown]
        ) { [weak self] _ in
            self?.closeDropdownPanel()
        }
        localKeyMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
            if event.keyCode == 53 && self?.dropdownPanel?.isVisible == true {
                self?.closeDropdownPanel()
                return nil
            }
            return event
        }
    }

    private func removeDismissMonitors() {
        if let globalClickMonitor {
            NSEvent.removeMonitor(globalClickMonitor)
            self.globalClickMonitor = nil
        }
        if let localKeyMonitor {
            NSEvent.removeMonitor(localKeyMonitor)
            self.localKeyMonitor = nil
        }
    }

    func windowDidResignKey(_ notification: Notification) {
        if (notification.object as? NSWindow) === dropdownPanel {
            closeDropdownPanel()
        }
    }

    func openNativeConsoleWindow(section: ConsoleSection?) {
        closeDropdownPanel()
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
            win.title = ""
            win.titleVisibility = .hidden
            win.titlebarAppearsTransparent = true
            win.isMovableByWindowBackground = true
            win.backgroundColor = FlatTheme.nsStageBg
            win.appearance = NSAppearance(named: .darkAqua)
            win.isReleasedWhenClosed = false
            win.minSize = NSSize(width: 840, height: 560)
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
            dotColor = FlatTheme.nsRed
        case .reconnecting, .busy:
            dotColor = FlatTheme.nsAmber
        case .ready:
            dotColor = FlatTheme.nsEmerald
        }

        let canvasSize = NSSize(width: 20, height: 18)
        let img = NSImage(size: canvasSize)
        img.lockFocus()

        let drawBlock = {
            let glyphColor = (state == .busy) ? FlatTheme.nsAmber : NSColor.labelColor
            let cx: CGFloat = 9.0
            let cy: CGFloat = 9.5

            let outer = NSBezierPath()
            let outerR: CGFloat = 6.3
            for i in 0..<6 {
                let angle = (CGFloat.pi / 3.0) * CGFloat(i) + CGFloat.pi / 6.0
                let pt = NSPoint(x: cx + outerR * cos(angle), y: cy + outerR * sin(angle))
                if i == 0 { outer.move(to: pt) } else { outer.line(to: pt) }
            }
            outer.close()
            outer.lineWidth = 1.3
            glyphColor.setStroke()
            outer.stroke()

            let coreRect = NSRect(x: cx - 1.5, y: cy - 1.5, width: 3.0, height: 3.0)
            glyphColor.setFill()
            NSBezierPath(rect: coreRect).fill()

            NSColor.windowBackgroundColor.withAlphaComponent(0.9).setFill()
            NSBezierPath(ovalIn: NSRect(x: 12.3, y: 1.3, width: 7.0, height: 7.0)).fill()

            dotColor.setFill()
            NSBezierPath(ovalIn: NSRect(x: 13.3, y: 2.3, width: 5.0, height: 5.0)).fill()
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
            button.toolTip = "BeeBridge: 运行任务中 (\(store.activeTurns.count))"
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
