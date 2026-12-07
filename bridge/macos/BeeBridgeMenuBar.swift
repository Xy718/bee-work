import Cocoa
import Foundation
import SwiftUI

// MARK: - SHD / ISAC Ultra-Thin Tactical Palette (Zero Blue / Zero Purple / Zero Heavy Blobs)

enum SHDTheme {
    static let canvasWash = Color(red: 9 / 255, green: 9 / 255, blue: 11 / 255).opacity(0.86)
    static let sidebarWash = Color(red: 7 / 255, green: 7 / 255, blue: 9 / 255).opacity(0.92)
    static let glassRow = Color.white.opacity(0.022)
    static let glassHover = Color.white.opacity(0.045)
    static let hairline = Color.white.opacity(0.085)
    static let hairlineSubtle = Color.white.opacity(0.055)
    static let hairlineStrong = Color.white.opacity(0.16)

    // SHD Tactical Amber-Orange
    static let shd = Color(red: 245 / 255, green: 148 / 255, blue: 12 / 255)        // #F5940C
    static let shdBright = Color(red: 252 / 255, green: 186 / 255, blue: 48 / 255)  // #FCBA30
    static let shdWash = Color(red: 245 / 255, green: 148 / 255, blue: 12 / 255).opacity(0.11)
    static let shdHairline = Color(red: 245 / 255, green: 148 / 255, blue: 12 / 255).opacity(0.52)

    static let emerald = Color(red: 16 / 255, green: 185 / 255, blue: 129 / 255)    // #10B981
    static let red = Color(red: 239 / 255, green: 68 / 255, blue: 68 / 255)         // #EF4444

    static let textPrimary = Color(red: 244 / 255, green: 244 / 255, blue: 246 / 255)
    static let textSecondary = Color(red: 168 / 255, green: 168 / 255, blue: 178 / 255)
    static let textMuted = Color(red: 108 / 255, green: 108 / 255, blue: 118 / 255)

    static let nsSHD = NSColor(calibratedRed: 245 / 255, green: 148 / 255, blue: 12 / 255, alpha: 1.0)
    static let nsEmerald = NSColor(calibratedRed: 16 / 255, green: 185 / 255, blue: 129 / 255, alpha: 1.0)
    static let nsRed = NSColor(calibratedRed: 239 / 255, green: 68 / 255, blue: 68 / 255, alpha: 1.0)
    static let nsBg = NSColor(calibratedRed: 9 / 255, green: 9 / 255, blue: 11 / 255, alpha: 1.0)
}

// MARK: - Native Smoked HUD Glass Backdrop

struct SmokedHUDGlass: NSViewRepresentable {
    var material: NSVisualEffectView.Material = .hudWindow
    var blendingMode: NSVisualEffectView.BlendingMode = .behindWindow

    func makeNSView(context: Context) -> NSVisualEffectView {
        let v = NSVisualEffectView()
        v.material = material
        v.blendingMode = blendingMode
        v.state = .active
        v.appearance = NSAppearance(named: .darkAqua)
        return v
    }

    func updateNSView(_ nsView: NSVisualEffectView, context: Context) {
        nsView.material = material
        nsView.blendingMode = blendingMode
        nsView.state = .active
    }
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
        case .daemonDown: return "离线"
        case .reconnecting: return "重连中"
        case .ready: return "在线"
        case .busy: return "运行中"
        }
    }

    var code: String {
        switch self {
        case .daemonDown: return "OFFLINE"
        case .reconnecting: return "SYNCING"
        case .ready: return "ONLINE"
        case .busy: return "ACTIVE"
        }
    }

    var color: Color {
        switch self {
        case .daemonDown: return SHDTheme.red
        case .reconnecting: return SHDTheme.shd
        case .ready: return SHDTheme.emerald
        case .busy: return SHDTheme.shdBright
        }
    }
}

enum ConsoleSection: String, CaseIterable, Identifiable {
    case overview = "节点与通道"
    case sessions = "工蜂会话"
    case skills = "共享技能"
    case logs = "运行日志"

    var id: String { rawValue }

    var code: String {
        switch self {
        case .overview: return "01"
        case .sessions: return "02"
        case .skills: return "03"
        case .logs: return "04"
        }
    }
}

// MARK: - Shared Store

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

    @Published var selectedSection: ConsoleSection = .sessions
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
        let fileName = (logKind == "out") ? "bridge.out.log" : "bridge.err.log"
        let logURL = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent(".bee-work/logs/\(fileName)")
        DispatchQueue.global(qos: .utility).async { [weak self] in
            guard let data = try? Data(contentsOf: logURL), !data.isEmpty else {
                DispatchQueue.main.async { self?.logText = "暂无日志记录 (\(fileName))" }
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

// MARK: - SHD / ISAC Razor-Thin Geometric Primitives

/// Delicate hollow hexagonal SHD reticle (never a heavy solid block)
struct SHDHexReticle: View {
    var size: CGFloat = 18
    var color: Color = SHDTheme.shd

    var body: some View {
        Canvas { ctx, sz in
            let cx = sz.width * 0.5
            let cy = sz.height * 0.5
            let r = min(cx, cy) - 1.2
            var hex = Path()
            for i in 0..<6 {
                let a = (Double.pi / 3.0) * Double(i) + Double.pi / 6.0
                let pt = CGPoint(x: cx + r * cos(a), y: cy + r * sin(a))
                if i == 0 { hex.move(to: pt) } else { hex.addLine(to: pt) }
            }
            hex.closeSubpath()
            ctx.stroke(hex, with: .color(color), lineWidth: 1.1)

            let core = Path(CGRect(x: cx - 1.6, y: cy - 1.6, width: 3.2, height: 3.2))
            ctx.fill(core, with: .color(color))
        }
        .frame(width: size, height: size)
    }
}

/// Hairline horizontal rule with a subtle 10pt SHD orange tick at the left anchor
struct SHDDivider: View {
    var accentTick: Bool = true

    var body: some View {
        ZStack(alignment: .leading) {
            Rectangle()
                .fill(SHDTheme.hairline)
                .frame(height: 0.5)
            if accentTick {
                Rectangle()
                    .fill(SHDTheme.shd.opacity(0.8))
                    .frame(width: 10, height: 1)
            }
        }
    }
}

/// Delicate 4-corner L-reticle brackets (signature The Division HUD framing)
struct SHDCornerBrackets: View {
    var color: Color = SHDTheme.hairlineStrong
    var length: CGFloat = 5
    var lineWidth: CGFloat = 0.8

    var body: some View {
        GeometryReader { geo in
            let w = geo.size.width
            let h = geo.size.height
            Path { p in
                // Top-left
                p.move(to: CGPoint(x: 0, y: length))
                p.addLine(to: CGPoint(x: 0, y: 0))
                p.addLine(to: CGPoint(x: length, y: 0))
                // Top-right
                p.move(to: CGPoint(x: w - length, y: 0))
                p.addLine(to: CGPoint(x: w, y: 0))
                p.addLine(to: CGPoint(x: w, y: length))
                // Bottom-left
                p.move(to: CGPoint(x: 0, y: h - length))
                p.addLine(to: CGPoint(x: 0, y: h))
                p.addLine(to: CGPoint(x: length, y: h))
                // Bottom-right
                p.move(to: CGPoint(x: w - length, y: h))
                p.addLine(to: CGPoint(x: w, y: h))
                p.addLine(to: CGPoint(x: w, y: h - length))
            }
            .stroke(color, lineWidth: lineWidth)
        }
        .allowsHitTesting(false)
    }
}

/// Slim, angular SHD wireframe toggle (replaces heavy rounded iOS pill switch)
struct SHDToggle: View {
    let isOn: Bool
    let action: (Bool) -> Void

    var body: some View {
        Button {
            action(!isOn)
        } label: {
            ZStack(alignment: isOn ? .trailing : .leading) {
                Rectangle()
                    .fill(isOn ? SHDTheme.shdWash : Color.white.opacity(0.02))
                    .frame(width: 28, height: 13)
                    .overlay(
                        Rectangle()
                            .stroke(isOn ? SHDTheme.shdHairline : SHDTheme.hairlineStrong, lineWidth: 0.75)
                    )

                Rectangle()
                    .fill(isOn ? SHDTheme.shd : SHDTheme.textMuted.opacity(0.55))
                    .frame(width: 11, height: 7)
                    .padding(.horizontal, 3)
            }
            .animation(.easeOut(duration: 0.12), value: isOn)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }
}

/// Razor-thin SHD ghost wireframe button with 1.5pt left tactical bar (never a fat filled orange pill)
struct SHDButton: View {
    let title: String
    var symbol: String? = nil
    var accent: Bool = false
    var compact: Bool = false
    let action: () -> Void

    @State private var hovered = false

    var body: some View {
        Button(action: action) {
            HStack(spacing: 6) {
                if let symbol {
                    Image(systemName: symbol)
                        .font(.system(size: compact ? 10 : 10.5, weight: .regular))
                }
                Text(title)
                    .font(.system(size: compact ? 11 : 11.5, weight: .medium))
                    .kerning(0.4)
            }
            .foregroundColor(
                accent
                    ? (hovered ? SHDTheme.shdBright : SHDTheme.textPrimary)
                    : (hovered ? SHDTheme.textPrimary : SHDTheme.textSecondary)
            )
            .padding(.horizontal, compact ? 9 : 12)
            .padding(.vertical, compact ? 4.5 : 6)
            .background(
                ZStack(alignment: .leading) {
                    Rectangle()
                        .fill(
                            accent
                                ? (hovered ? SHDTheme.shd.opacity(0.18) : SHDTheme.shdWash)
                                : (hovered ? SHDTheme.glassHover : SHDTheme.glassRow)
                        )
                    if accent {
                        Rectangle()
                            .fill(SHDTheme.shd)
                            .frame(width: 2)
                    }
                }
            )
            .overlay(
                Rectangle()
                    .stroke(accent ? SHDTheme.shdHairline : SHDTheme.hairline, lineWidth: 0.5)
            )
        }
        .buttonStyle(.plain)
        .onHover { hovered = $0 }
    }
}

/// Hairline micro-tag
struct SHDTag: View {
    let text: String
    var accent: Bool = false

    var body: some View {
        Text(text.uppercased())
            .font(.system(size: 9.5, weight: .regular, design: .monospaced))
            .kerning(0.6)
            .foregroundColor(accent ? SHDTheme.shdBright : SHDTheme.textMuted)
            .padding(.horizontal, 5)
            .padding(.vertical, 1.5)
            .overlay(
                Rectangle()
                    .stroke(accent ? SHDTheme.shd.opacity(0.35) : SHDTheme.hairline, lineWidth: 0.5)
            )
    }
}

/// Minimalist SHD policy switcher (underline hairline style, zero chunky box)
struct SHDModeSelector: View {
    let mode: String
    let onSelect: (String) -> Void

    var body: some View {
        HStack(spacing: 14) {
            item(key: "all", label: "默认共享全部")
            item(key: "allowlist", label: "仅白名单")
        }
    }

    private func item(key: String, label: String) -> some View {
        let active = (mode == key)
        return Button {
            if !active { onSelect(key) }
        } label: {
            VStack(spacing: 3) {
                Text(label)
                    .font(.system(size: 11, weight: active ? .medium : .regular))
                    .foregroundColor(active ? SHDTheme.shdBright : SHDTheme.textMuted)
                Rectangle()
                    .fill(active ? SHDTheme.shd : Color.clear)
                    .frame(height: 1.5)
            }
            .fixedSize()
        }
        .buttonStyle(.plain)
    }
}

/// Feather-light bottom-hairline search input
struct SHDSearchField: View {
    let placeholder: String
    @Binding var text: String

    var body: some View {
        HStack(spacing: 7) {
            Image(systemName: "magnifyingglass")
                .font(.system(size: 10.5, weight: .light))
                .foregroundColor(SHDTheme.textMuted)
            TextField(placeholder, text: $text)
                .textFieldStyle(.plain)
                .font(.system(size: 11.5, weight: .regular))
                .foregroundColor(SHDTheme.textPrimary)
            if !text.isEmpty {
                Button { text = "" } label: {
                    Image(systemName: "xmark")
                        .font(.system(size: 9.5, weight: .regular))
                        .foregroundColor(SHDTheme.textMuted)
                }
                .buttonStyle(.plain)
            }
        }
        .padding(.horizontal, 8)
        .padding(.vertical, 5)
        .background(Color.white.opacity(0.02))
        .overlay(
            Rectangle().stroke(SHDTheme.hairline, lineWidth: 0.5)
        )
    }
}

// MARK: - Surface 1: Airy SHD Telemetry HUD Popover (No Lists — Lists Live in Console)

struct MenuBarPopoverView: View {
    @ObservedObject var store: BridgeStore

    var body: some View {
        ZStack {
            SmokedHUDGlass()
            SHDTheme.canvasWash

            VStack(alignment: .leading, spacing: 0) {
                // Ultra-thin 1pt SHD top telemetry beam
                GeometryReader { geo in
                    HStack(spacing: 0) {
                        Rectangle()
                            .fill(SHDTheme.shd)
                            .frame(width: geo.size.width * 0.28, height: 1.5)
                        Rectangle()
                            .fill(SHDTheme.hairline)
                            .frame(height: 0.5)
                    }
                }
                .frame(height: 1.5)

                // 1. Header Telemetry
                VStack(alignment: .leading, spacing: 6) {
                    HStack(alignment: .center, spacing: 9) {
                        SHDHexReticle(size: 17, color: SHDTheme.shd)

                        Text("BEE-BRIDGE")
                            .font(.system(size: 11.5, weight: .medium, design: .monospaced))
                            .kerning(2.2)
                            .foregroundColor(SHDTheme.textPrimary)

                        Spacer()

                        HStack(spacing: 5) {
                            Rectangle()
                                .fill(store.overallState.color)
                                .frame(width: 4.5, height: 4.5)
                            Text(store.overallState.label)
                                .font(.system(size: 10.5, weight: .regular))
                                .kerning(0.8)
                                .foregroundColor(store.overallState.color)
                        }
                    }

                    HStack(spacing: 6) {
                        Text(store.deviceName.isEmpty ? "LOCAL NODE" : store.deviceName)
                            .foregroundColor(SHDTheme.textSecondary)
                        Text("//")
                            .foregroundColor(SHDTheme.shd.opacity(0.65))
                        Text(store.serverHostDisplay)
                            .foregroundColor(SHDTheme.textMuted)
                            .lineLimit(1)
                    }
                    .font(.system(size: 10, weight: .regular, design: .monospaced))
                }
                .padding(.horizontal, 18)
                .padding(.top, 15)
                .padding(.bottom, 13)

                SHDDivider()
                    .padding(.horizontal, 18)

                // 2. Frameless Agent Channel Readout
                VStack(alignment: .leading, spacing: 8) {
                    if !store.daemonReachable {
                        HStack {
                            Text("后台守护进程未运行")
                                .font(.system(size: 11.5, weight: .regular))
                                .foregroundColor(SHDTheme.textSecondary)
                            Spacer()
                            SHDButton(title: "启动", symbol: "bolt", accent: true, compact: true) {
                                store.restartDaemon()
                            }
                        }
                        .padding(.vertical, 6)
                    } else if store.providers.isEmpty {
                        Text("正在同步通道状态...")
                            .font(.system(size: 11, weight: .light))
                            .foregroundColor(SHDTheme.textMuted)
                            .padding(.vertical, 6)
                    } else {
                        ForEach(store.providers) { p in
                            HStack(spacing: 8) {
                                Rectangle()
                                    .fill(p.available ? SHDTheme.emerald : SHDTheme.textMuted.opacity(0.35))
                                    .frame(width: 4, height: 4)

                                Text(p.display_name)
                                    .font(.system(size: 11.5, weight: .regular))
                                    .foregroundColor(p.available ? SHDTheme.textPrimary : SHDTheme.textMuted)

                                GeometryReader { g in
                                    Path { path in
                                        let y = g.size.height * 0.58
                                        path.move(to: CGPoint(x: 4, y: y))
                                        path.addLine(to: CGPoint(x: max(4, g.size.width - 4), y: y))
                                    }
                    .stroke(SHDTheme.hairlineSubtle, style: StrokeStyle(lineWidth: 0.5, dash: [2, 3]))
                                }
                                .frame(height: 12)

                                Text(p.available ? "就绪" : "待机")
                                    .font(.system(size: 10, weight: .regular, design: .monospaced))
                                    .foregroundColor(p.available ? SHDTheme.emerald : SHDTheme.textMuted)
                            }
                        }
                    }
                }
                .padding(.horizontal, 18)
                .padding(.vertical, 13)

                SHDDivider(accentTick: false)
                    .padding(.horizontal, 18)

                // 3. Two Airy SHD Metric Readout Tiles (Click jumps straight to Console section)
                HStack(spacing: 0) {
                    PopoverMetricTile(
                        label: "工蜂会话",
                        activeCount: store.sharedSessionCount,
                        totalCount: store.sessions.count
                    ) {
                        store.onOpenConsole?(.sessions)
                    }

                    Rectangle()
                        .fill(SHDTheme.hairline)
                        .frame(width: 0.5, height: 46)

                    PopoverMetricTile(
                        label: "共享技能",
                        activeCount: store.sharedSkillCount,
                        totalCount: store.skills.count
                    ) {
                        store.onOpenConsole?(.skills)
                    }
                }
                .padding(.horizontal, 12)
                .padding(.vertical, 8)

                SHDDivider(accentTick: false)

                // 4. Feather-Light Command Strip
                HStack(spacing: 10) {
                    SHDButton(title: "打开控制台", symbol: "slider.horizontal.3", accent: true, compact: true) {
                        store.onOpenConsole?(.sessions)
                    }

                    Spacer()

                    PopoverIconAction(symbol: "arrow.clockwise", help: "刷新探针") {
                        store.refreshProbe()
                    }

                    PopoverIconAction(symbol: "bolt.horizontal", help: "重启后台服务") {
                        store.restartDaemon()
                    }

                    Button {
                        NSApplication.shared.terminate(nil)
                    } label: {
                        Text("退出")
                            .font(.system(size: 10.5, weight: .regular))
                            .foregroundColor(SHDTheme.textMuted)
                            .padding(.horizontal, 4)
                            .padding(.vertical, 3)
                    }
                    .buttonStyle(.plain)
                }
                .padding(.horizontal, 16)
                .padding(.vertical, 10)
            }

            SHDCornerBrackets(color: SHDTheme.shd.opacity(0.42), length: 6, lineWidth: 1)
                .padding(3)
        }
        .frame(width: 312)
        .fixedSize(horizontal: false, vertical: true)
        .preferredColorScheme(.dark)
    }
}

private struct PopoverMetricTile: View {
    let label: String
    let activeCount: Int
    let totalCount: Int
    let action: () -> Void

    @State private var hovered = false

    var body: some View {
        Button(action: action) {
            HStack(alignment: .center, spacing: 10) {
                Rectangle()
                    .fill(hovered ? SHDTheme.shdBright : SHDTheme.shd.opacity(0.75))
                    .frame(width: 1.5, height: 30)

                VStack(alignment: .leading, spacing: 2) {
                    HStack(alignment: .firstTextBaseline, spacing: 3) {
                        Text(String(format: "%02d", activeCount))
                            .font(.system(size: 23, weight: .light, design: .monospaced))
                            .foregroundColor(SHDTheme.textPrimary)
                        Text("/\(String(format: "%02d", totalCount))")
                            .font(.system(size: 11, weight: .light, design: .monospaced))
                            .foregroundColor(SHDTheme.textMuted)
                    }

                    HStack(spacing: 4) {
                        Text(label)
                            .font(.system(size: 10.5, weight: .regular))
                            .foregroundColor(hovered ? SHDTheme.shdBright : SHDTheme.textSecondary)
                        Image(systemName: "chevron.right")
                            .font(.system(size: 8.5, weight: .medium))
                            .foregroundColor(hovered ? SHDTheme.shdBright : SHDTheme.textMuted)
                    }
                }

                Spacer(minLength: 0)
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 6)
            .background(hovered ? SHDTheme.glassHover : Color.clear)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { hovered = $0 }
    }
}

private struct PopoverIconAction: View {
    let symbol: String
    let help: String
    let action: () -> Void

    @State private var hovered = false

    var body: some View {
        Button(action: action) {
            Image(systemName: symbol)
                .font(.system(size: 11, weight: .regular))
                .foregroundColor(hovered ? SHDTheme.shdBright : SHDTheme.textSecondary)
                .frame(width: 24, height: 24)
                .background(hovered ? SHDTheme.glassHover : Color.clear)
                .overlay(
                    Rectangle().stroke(hovered ? SHDTheme.hairlineStrong : Color.clear, lineWidth: 0.5)
                )
        }
        .buttonStyle(.plain)
        .help(help)
        .onHover { hovered = $0 }
    }
}

// MARK: - Surface 2: SHD / ISAC Native Desktop Console Window

struct BridgeConsoleWindowView: View {
    @ObservedObject var store: BridgeStore
    @State private var sessionSearch = ""
    @State private var sessionProviderFilter = "all"
    @State private var skillSearch = ""
    @State private var skillScopeFilter = "all"

    var body: some View {
        ZStack {
            SmokedHUDGlass()
            SHDTheme.canvasWash

            HStack(spacing: 0) {
                // Left Minimalist SHD Navigation Rail
                VStack(alignment: .leading, spacing: 0) {
                    // Top Window Safe Clearance + Brand Mark
                    HStack(spacing: 9) {
                        SHDHexReticle(size: 18, color: SHDTheme.shd)
                        VStack(alignment: .leading, spacing: 1) {
                            Text("BEE-BRIDGE")
                                .font(.system(size: 11.5, weight: .medium, design: .monospaced))
                                .kerning(2.0)
                                .foregroundColor(SHDTheme.textPrimary)
                            Text("SHD LOCAL CONSOLE")
                                .font(.system(size: 8.5, weight: .regular, design: .monospaced))
                                .kerning(1.4)
                                .foregroundColor(SHDTheme.shd.opacity(0.85))
                        }
                    }
                    .padding(.horizontal, 18)
                    .padding(.top, 36)
                    .padding(.bottom, 18)

                    SHDDivider()
                        .padding(.horizontal, 18)

                    // Node Telemetry Summary
                    VStack(alignment: .leading, spacing: 5) {
                        HStack(spacing: 6) {
                            Rectangle()
                                .fill(store.overallState.color)
                                .frame(width: 4.5, height: 4.5)
                            Text(store.overallState.code)
                                .font(.system(size: 9.5, weight: .medium, design: .monospaced))
                                .kerning(1.4)
                                .foregroundColor(store.overallState.color)
                            Spacer()
                            Text(store.overallState.label)
                                .font(.system(size: 10, weight: .regular))
                                .foregroundColor(SHDTheme.textSecondary)
                        }
                        Text(store.deviceName.isEmpty ? "LOCAL NODE" : store.deviceName)
                            .font(.system(size: 11, weight: .regular, design: .monospaced))
                            .foregroundColor(SHDTheme.textPrimary)
                            .lineLimit(1)
                        Text(store.serverHostDisplay)
                            .font(.system(size: 10, weight: .light, design: .monospaced))
                            .foregroundColor(SHDTheme.textMuted)
                            .lineLimit(1)
                    }
                    .padding(.horizontal, 18)
                    .padding(.vertical, 14)

                    SHDDivider(accentTick: false)
                        .padding(.horizontal, 18)
                        .padding(.bottom, 12)

                    // Nav Items (Hairline left-bar indicator, zero boxy backgrounds)
                    VStack(spacing: 2) {
                        ForEach(ConsoleSection.allCases) { sec in
                            sidebarItem(sec)
                        }
                    }

                    Spacer()

                    SHDDivider(accentTick: false)
                        .padding(.horizontal, 18)

                    HStack(spacing: 8) {
                        SHDButton(
                            title: store.refreshing ? "同步中" : "刷新",
                            symbol: "arrow.clockwise",
                            compact: true
                        ) {
                            store.refreshProbe()
                        }

                        SHDButton(
                            title: store.restarting ? "重启中" : "重启守护",
                            symbol: "bolt.horizontal",
                            compact: true
                        ) {
                            store.restartDaemon()
                        }
                    }
                    .padding(16)
                }
                .frame(width: 204)
                .background(SHDTheme.sidebarWash)

                Rectangle()
                    .fill(SHDTheme.hairline)
                    .frame(width: 0.5)

                // Right Stage
                VStack(spacing: 0) {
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
        }
        .frame(minWidth: 840, minHeight: 560)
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
            HStack(spacing: 10) {
                Rectangle()
                    .fill(active ? SHDTheme.shd : Color.clear)
                    .frame(width: 2, height: 28)

                Text(sec.code)
                    .font(.system(size: 10, weight: .light, design: .monospaced))
                    .foregroundColor(active ? SHDTheme.shd : SHDTheme.textMuted)

                Text(sec.rawValue)
                    .font(.system(size: 12.5, weight: active ? .medium : .regular))
                    .foregroundColor(active ? SHDTheme.textPrimary : SHDTheme.textSecondary)

                Spacer()

                if let countText {
                    Text(countText)
                        .font(.system(size: 10.5, weight: .light, design: .monospaced))
                        .foregroundColor(active ? SHDTheme.shdBright : SHDTheme.textMuted)
                }
            }
            .padding(.trailing, 18)
            .background(active ? SHDTheme.shdWash : Color.clear)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }

    // MARK: Pane 1 - Overview & Directories

    private var overviewPane: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 26) {
                paneHeader(code: "01 // TELEMETRY", title: "节点与通道", metric: store.overallState.label)

                if !store.lastError.isEmpty && !store.connected {
                    HStack(spacing: 8) {
                        Rectangle().fill(SHDTheme.red).frame(width: 2, height: 18)
                        Text(store.lastError)
                            .font(.system(size: 11, design: .monospaced))
                            .foregroundColor(SHDTheme.red)
                    }
                    .padding(10)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .overlay(Rectangle().stroke(SHDTheme.red.opacity(0.35), lineWidth: 0.5))
                }

                // Agent Channels Matrix (Hairline architectural grid, zero bulky cards)
                VStack(alignment: .leading, spacing: 10) {
                    microSectionHeader("AGENT CHANNELS // 本机通道")

                    HStack(spacing: 12) {
                        ForEach(store.providers) { p in
                            VStack(alignment: .leading, spacing: 10) {
                                HStack {
                                    HStack(spacing: 6) {
                                        Rectangle()
                                            .fill(p.available ? SHDTheme.emerald : SHDTheme.textMuted.opacity(0.4))
                                            .frame(width: 5, height: 5)
                                        Text(p.display_name)
                                            .font(.system(size: 13, weight: .medium))
                                            .foregroundColor(SHDTheme.textPrimary)
                                    }
                                    Spacer()
                                    SHDTag(text: p.available ? "READY" : "STANDBY", accent: p.available)
                                }

                                SHDDivider(accentTick: p.available)

                                VStack(alignment: .leading, spacing: 5) {
                                    ForEach(p.drivers) { dr in
                                        HStack {
                                            Text(dr.driver_id)
                                                .font(.system(size: 10.5, weight: .light, design: .monospaced))
                                                .foregroundColor(dr.available ? SHDTheme.textSecondary : SHDTheme.textMuted)
                                            Spacer()
                                            Text(dr.status)
                                                .font(.system(size: 10, weight: .light, design: .monospaced))
                                                .foregroundColor(dr.available ? SHDTheme.emerald : SHDTheme.textMuted)
                                        }
                                    }
                                }
                            }
                            .padding(14)
                            .frame(maxWidth: .infinity, alignment: .topLeading)
                            .background(SHDTheme.glassRow)
                            .overlay(Rectangle().stroke(SHDTheme.hairline, lineWidth: 0.5))
                            .overlay(SHDCornerBrackets(color: p.available ? SHDTheme.shd.opacity(0.4) : SHDTheme.hairlineStrong))
                        }
                    }
                }

                // Connection Config
                VStack(alignment: .leading, spacing: 12) {
                    microSectionHeader("LINK CONFIG // 服务端连接")

                    VStack(spacing: 14) {
                        HStack(spacing: 16) {
                            shdTextField(label: "节点名称", placeholder: "macmini", text: $store.editDeviceName)
                            shdTextField(label: "服务端地址", placeholder: "https://bee-work.example.com", text: $store.editServerURL, mono: true)
                        }

                        shdTextField(
                            label: "更新配对令牌 (留空保持现有 \(store.tokenMasked))",
                            placeholder: "粘贴新配对 Token...",
                            text: $store.editToken,
                            mono: true
                        )

                        HStack(spacing: 10) {
                            Spacer()
                            SHDButton(title: "保存配置", symbol: "checkmark") {
                                store.saveConnectionConfig(restartAfter: false)
                            }
                            SHDButton(title: "保存并重连", symbol: "bolt", accent: true) {
                                store.saveConnectionConfig(restartAfter: true)
                            }
                        }
                    }
                    .padding(16)
                    .background(SHDTheme.glassRow)
                    .overlay(Rectangle().stroke(SHDTheme.hairline, lineWidth: 0.5))
                }

                // Directories
                HStack(alignment: .top, spacing: 16) {
                    directoryPanel(
                        code: "WORKSPACE ROOTS",
                        title: "授权工作目录",
                        paths: store.allowedRoots,
                        canRemoveLast: false,
                        onAdd: { store.addAllowedRoot() },
                        onRemove: { store.removeAllowedRoot($0) }
                    )

                    directoryPanel(
                        code: "EXTRA SKILL ROOTS",
                        title: "额外技能目录",
                        paths: store.extraSkillDirs,
                        canRemoveLast: true,
                        onAdd: { store.addExtraSkillDir() },
                        onRemove: { store.removeExtraSkillDir($0) }
                    )
                }
            }
            .padding(26)
        }
    }

    private func shdTextField(label: String, placeholder: String, text: Binding<String>, mono: Bool = false) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(label)
                .font(.system(size: 10.5, weight: .regular))
                .foregroundColor(SHDTheme.textMuted)
            TextField(placeholder, text: text)
                .textFieldStyle(.plain)
                .font(.system(size: 12, weight: .regular, design: mono ? .monospaced : .default))
                .foregroundColor(SHDTheme.textPrimary)
                .padding(.horizontal, 9)
                .padding(.vertical, 6)
                .background(Color.white.opacity(0.02))
                .overlay(Rectangle().stroke(SHDTheme.hairline, lineWidth: 0.5))
                .onChange(of: text.wrappedValue) {
                    store.configDirty = true
                }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func directoryPanel(
        code: String,
        title: String,
        paths: [String],
        canRemoveLast: Bool,
        onAdd: @escaping () -> Void,
        onRemove: @escaping (String) -> Void
    ) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                microSectionHeader("\(code) // \(title)")
                Spacer()
                SHDButton(title: "添加", symbol: "plus", compact: true, action: onAdd)
            }

            VStack(spacing: 0) {
                if paths.isEmpty {
                    Text("未配置额外目录")
                        .font(.system(size: 11.5, weight: .light))
                        .foregroundColor(SHDTheme.textMuted)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(14)
                } else {
                    ForEach(Array(paths.enumerated()), id: \.element) { idx, p in
                        HStack(spacing: 10) {
                            Rectangle()
                                .fill(SHDTheme.shd.opacity(0.75))
                                .frame(width: 1.5, height: 14)
                            Text(p)
                                .font(.system(size: 11, weight: .regular, design: .monospaced))
                                .foregroundColor(SHDTheme.textPrimary)
                                .lineLimit(1)
                            Spacer()
                            Button { store.revealPath(p) } label: {
                                Image(systemName: "arrow.up.right")
                                    .font(.system(size: 10))
                                    .foregroundColor(SHDTheme.textMuted)
                            }
                            .buttonStyle(.plain)
                            .help("在访达中显示")

                            if canRemoveLast || paths.count > 1 {
                                Button { onRemove(p) } label: {
                                    Image(systemName: "xmark")
                                        .font(.system(size: 10))
                                        .foregroundColor(SHDTheme.textMuted)
                                }
                                .buttonStyle(.plain)
                                .help("移除")
                            }
                        }
                        .padding(.horizontal, 12)
                        .padding(.vertical, 9)

                        if idx < paths.count - 1 {
                            Rectangle().fill(SHDTheme.hairlineSubtle).frame(height: 0.5)
                        }
                    }
                }
            }
            .background(SHDTheme.glassRow)
            .overlay(Rectangle().stroke(SHDTheme.hairline, lineWidth: 0.5))
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    // MARK: Pane 2 - Clean Hairline Sessions Table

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
        VStack(alignment: .leading, spacing: 16) {
            HStack(alignment: .bottom) {
                paneHeader(
                    code: "02 // WORKER SESSIONS",
                    title: "工蜂会话权限",
                    metric: "\(String(format: "%02d", store.sharedSessionCount)) / \(String(format: "%02d", store.sessions.count))"
                )
                Spacer()
                SHDModeSelector(mode: store.sessionShareMode) { m in
                    store.setSessionMode(m)
                }
            }

            HStack(spacing: 10) {
                SHDSearchField(placeholder: "检索会话标题、目录或 ID...", text: $sessionSearch)
                    .frame(maxWidth: 260)

                HStack(spacing: 12) {
                    filterTab(title: "ALL", active: sessionProviderFilter == "all") {
                        sessionProviderFilter = "all"
                    }
                    ForEach(sessionProviders, id: \.self) { pid in
                        filterTab(title: pid.uppercased(), active: sessionProviderFilter == pid) {
                            sessionProviderFilter = pid
                        }
                    }
                }
                .padding(.leading, 6)

                Spacer()

                SHDButton(title: "全部开启", compact: true) {
                    store.batchSetSessions(filteredConsoleSessions, shared: true)
                }
                SHDButton(title: "全部关闭", compact: true) {
                    store.batchSetSessions(filteredConsoleSessions, shared: false)
                }
            }

            SHDDivider()

            ScrollView {
                LazyVStack(spacing: 0) {
                    if filteredConsoleSessions.isEmpty {
                        emptyTableState("未检索到匹配的本机会话")
                    } else {
                        ForEach(filteredConsoleSessions) { item in
                            SHDSessionRow(
                                item: item,
                                onReveal: { store.revealPath(item.working_dir) },
                                onToggle: { store.toggleSession(item, shared: $0) }
                            )
                        }
                    }
                }
            }
        }
        .padding(26)
    }

    // MARK: Pane 3 - Clean Hairline Skills Table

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
        VStack(alignment: .leading, spacing: 16) {
            HStack(alignment: .bottom) {
                paneHeader(
                    code: "03 // SHARED SKILLS",
                    title: "共享技能权限",
                    metric: "\(String(format: "%02d", store.sharedSkillCount)) / \(String(format: "%02d", store.skills.count))"
                )
                Spacer()
                SHDModeSelector(mode: store.skillShareMode) { m in
                    store.setSkillMode(m)
                }
            }

            HStack(spacing: 10) {
                SHDSearchField(placeholder: "检索技能名称、slug 或说明...", text: $skillSearch)
                    .frame(maxWidth: 260)

                HStack(spacing: 12) {
                    filterTab(title: "ALL", active: skillScopeFilter == "all") {
                        skillScopeFilter = "all"
                    }
                    ForEach(skillScopes, id: \.self) { sc in
                        filterTab(title: sc.uppercased(), active: skillScopeFilter == sc) {
                            skillScopeFilter = sc
                        }
                    }
                }
                .padding(.leading, 6)

                Spacer()

                SHDButton(title: "全部开启", compact: true) {
                    store.batchSetSkills(filteredConsoleSkills, shared: true)
                }
                SHDButton(title: "全部关闭", compact: true) {
                    store.batchSetSkills(filteredConsoleSkills, shared: false)
                }
            }

            SHDDivider()

            ScrollView {
                LazyVStack(spacing: 0) {
                    if filteredConsoleSkills.isEmpty {
                        emptyTableState("未检索到匹配的本机技能")
                    } else {
                        ForEach(filteredConsoleSkills) { sk in
                            SHDSkillRow(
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
        .padding(26)
    }

    // MARK: Pane 4 - Logs

    private var logsPane: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack(alignment: .bottom) {
                paneHeader(
                    code: "04 // DIAGNOSTICS",
                    title: "运行日志",
                    metric: store.logKind == "err" ? "ERR" : "OUT"
                )
                Spacer()
                HStack(spacing: 14) {
                    filterTab(title: "运行事件 (ERR)", active: store.logKind == "err") {
                        store.logKind = "err"
                        store.reloadLogs()
                    }
                    filterTab(title: "标准输出 (OUT)", active: store.logKind == "out") {
                        store.logKind = "out"
                        store.reloadLogs()
                    }
                }
                .padding(.trailing, 8)

                SHDButton(title: "刷新", symbol: "arrow.clockwise", compact: true) {
                    store.reloadLogs()
                }
                SHDButton(title: "访达打开", symbol: "arrow.up.right", compact: true) {
                    store.openLogsFolder()
                }
            }

            SHDDivider()

            ScrollView {
                Text(store.logText.isEmpty ? "正在读取日志..." : store.logText)
                    .font(.system(size: 11, weight: .light, design: .monospaced))
                    .foregroundColor(SHDTheme.textSecondary)
                    .textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(14)
            }
            .background(SHDTheme.glassRow)
            .overlay(Rectangle().stroke(SHDTheme.hairline, lineWidth: 0.5))
        }
        .padding(26)
        .onAppear {
            store.reloadLogs()
        }
    }

    // MARK: Shared Typography Helpers

    private func paneHeader(code: String, title: String, metric: String) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(code)
                .font(.system(size: 9.5, weight: .regular, design: .monospaced))
                .kerning(1.8)
                .foregroundColor(SHDTheme.shd)
            HStack(alignment: .firstTextBaseline, spacing: 12) {
                Text(title)
                    .font(.system(size: 18, weight: .light))
                    .kerning(0.6)
                    .foregroundColor(SHDTheme.textPrimary)
                Text(metric)
                    .font(.system(size: 15, weight: .light, design: .monospaced))
                    .foregroundColor(SHDTheme.shdBright)
            }
        }
    }

    private func microSectionHeader(_ title: String) -> some View {
        Text(title)
            .font(.system(size: 10, weight: .regular, design: .monospaced))
            .kerning(1.5)
            .foregroundColor(SHDTheme.textMuted)
    }

    private func filterTab(title: String, active: Bool, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            VStack(spacing: 3) {
                Text(title)
                    .font(.system(size: 10.5, weight: active ? .medium : .regular, design: .monospaced))
                    .kerning(0.8)
                    .foregroundColor(active ? SHDTheme.textPrimary : SHDTheme.textMuted)
                Rectangle()
                    .fill(active ? SHDTheme.shd : Color.clear)
                    .frame(height: 1)
            }
            .fixedSize()
        }
        .buttonStyle(.plain)
    }

    private func emptyTableState(_ text: String) -> some View {
        Text(text)
            .font(.system(size: 12, weight: .light))
            .foregroundColor(SHDTheme.textMuted)
            .frame(maxWidth: .infinity)
            .padding(.vertical, 72)
    }
}

// MARK: - Feather-Light Hairline Table Rows (Zero Heavy Card Boxes)

private struct SHDSessionRow: View {
    let item: LocalSessionItem
    let onReveal: () -> Void
    let onToggle: (Bool) -> Void

    @State private var hovered = false

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 14) {
                Rectangle()
                    .fill(item.shared ? SHDTheme.shd : SHDTheme.hairlineStrong)
                    .frame(width: 1.5, height: 26)

                SHDTag(text: item.provider_id, accent: item.shared)
                    .frame(width: 82, alignment: .leading)

                VStack(alignment: .leading, spacing: 3) {
                    HStack(spacing: 8) {
                        Text(item.title)
                            .font(.system(size: 12.5, weight: .regular))
                            .foregroundColor(item.shared ? SHDTheme.textPrimary : SHDTheme.textSecondary)
                            .lineLimit(1)
                        Text("#\(String(item.external_session_id.prefix(8)))")
                            .font(.system(size: 10, weight: .light, design: .monospaced))
                            .foregroundColor(SHDTheme.textMuted)
                        if let cnt = item.message_count, cnt > 0 {
                            Text("\(cnt) MSG")
                                .font(.system(size: 9.5, weight: .light, design: .monospaced))
                                .foregroundColor(SHDTheme.textMuted)
                        }
                    }

                    Text(compactPath(item.working_dir))
                        .font(.system(size: 10.5, weight: .light, design: .monospaced))
                        .foregroundColor(SHDTheme.textMuted)
                        .lineLimit(1)
                }

                Spacer()

                if hovered {
                    Button(action: onReveal) {
                        Image(systemName: "arrow.up.right")
                            .font(.system(size: 10.5))
                            .foregroundColor(SHDTheme.textSecondary)
                            .frame(width: 22, height: 22)
                    }
                    .buttonStyle(.plain)
                    .help("在访达中定位目录")
                }

                SHDToggle(isOn: item.shared, action: onToggle)
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 11)
            .background(hovered ? SHDTheme.glassHover : Color.clear)

            Rectangle()
                .fill(SHDTheme.hairlineSubtle)
                .frame(height: 0.5)
        }
        .onHover { hovered = $0 }
    }
}

private struct SHDSkillRow: View {
    let item: LocalSkillItem
    let onReveal: () -> Void
    let onToggle: (Bool) -> Void

    @State private var hovered = false

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 14) {
                Rectangle()
                    .fill(item.shared ? SHDTheme.shd : SHDTheme.hairlineStrong)
                    .frame(width: 1.5, height: 26)

                VStack(alignment: .leading, spacing: 4) {
                    HStack(spacing: 8) {
                        Text(item.name)
                            .font(.system(size: 12.5, weight: .regular))
                            .foregroundColor(item.shared ? SHDTheme.textPrimary : SHDTheme.textSecondary)
                        Text(item.slug)
                            .font(.system(size: 10.5, weight: .light, design: .monospaced))
                            .foregroundColor(SHDTheme.textMuted)
                        ForEach(item.scopes ?? [], id: \.self) { sc in
                            SHDTag(text: sc, accent: item.shared)
                        }
                    }

                    if let desc = item.description, !desc.isEmpty {
                        Text(desc)
                            .font(.system(size: 11, weight: .light))
                            .foregroundColor(SHDTheme.textMuted)
                            .lineLimit(1)
                    }
                }

                Spacer()

                if hovered, let dir = item.skill_dir, !dir.isEmpty {
                    Button(action: onReveal) {
                        Image(systemName: "arrow.up.right")
                            .font(.system(size: 10.5))
                            .foregroundColor(SHDTheme.textSecondary)
                            .frame(width: 22, height: 22)
                    }
                    .buttonStyle(.plain)
                    .help("在访达中定位 SKILL.md")
                }

                SHDToggle(isOn: item.shared, action: onToggle)
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 11)
            .background(hovered ? SHDTheme.glassHover : Color.clear)

            Rectangle()
                .fill(SHDTheme.hairlineSubtle)
                .frame(height: 0.5)
        }
        .onHover { hovered = $0 }
    }
}

private func compactPath(_ path: String) -> String {
    let home = FileManager.default.homeDirectoryForCurrentUser.path
    if path.hasPrefix(home) {
        return "~" + path.dropFirst(home.count)
    }
    return path
}

// MARK: - AppKit Host (Lightweight Popover + Native Smoked-Glass Console Window)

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
            win.title = ""
            win.titleVisibility = .hidden
            win.titlebarAppearsTransparent = true
            win.isMovableByWindowBackground = true
            win.backgroundColor = .clear
            win.isOpaque = false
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
            dotColor = SHDTheme.nsRed
        case .reconnecting, .busy:
            dotColor = SHDTheme.nsSHD
        case .ready:
            dotColor = SHDTheme.nsEmerald
        }

        let canvasSize = NSSize(width: 20, height: 18)
        let img = NSImage(size: canvasSize)
        img.lockFocus()

        let drawBlock = {
            let glyphColor = (state == .busy) ? SHDTheme.nsSHD : NSColor.labelColor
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
            outer.lineWidth = 1.25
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
