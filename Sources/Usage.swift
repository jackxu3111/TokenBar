import Foundation

func normalizeProjectID(_ raw: String) -> String {
    guard raw.utf8.count == 16, raw.utf8.allSatisfy({ (48...57).contains($0) || (97...102).contains($0) }) else { return "" }
    return raw
}

struct ProjectInfo: Decodable, Sendable {
    var name: String
    let kind, code: String
}

extension ProjectInfo {
    private enum CodingKeys: CodingKey { case name, kind, code }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        name = try c.decodeIfPresent(String.self, forKey: .name) ?? ""
        let type = try c.decodeIfPresent(String.self, forKey: .kind) ?? "dir"
        kind = ["git", "gcp"].contains(type) ? type : "dir"
        code = try c.decodeIfPresent(String.self, forKey: .code) ?? ""
    }
}

enum ProjectScope: Equatable, Sendable {
    case all, unknown, project(String)

    func includes(_ pid: String) -> Bool {
        switch self {
        case .all: true
        case .unknown: pid.isEmpty
        case .project(let id): pid == id
        }
    }
}

func projectCode(_ pid: String, projects: [String: ProjectInfo]) -> String {
    let code = projects[pid]?.code ?? ""
    return code.isEmpty ? String(pid.prefix(4)) : code
}

func cleanProjectAlias(_ raw: String) -> String {
    let scalars = raw.unicodeScalars.filter {
        !$0.properties.isBidiControl && $0.properties.generalCategory != .control && !CharacterSet.newlines.contains($0)
    }
    return String(String(scalars).trimmingCharacters(in: .whitespacesAndNewlines).prefix(64))
}

// Resolve duplicates across the entire snapshot, including names saved for absent projects.
struct ProjectNames {
    private let projects: [String: ProjectInfo]
    private let bases: [String: String]
    private let duplicates: Set<String>

    init(projects: [String: ProjectInfo], aliases: [String: String]) {
        self.projects = projects
        var bases = projects.mapValues(\.name)
        for (pid, alias) in aliases where !alias.isEmpty { bases[pid] = alias }
        var seen = Set<String>(), duplicates = Set<String>()
        for name in bases.values where !name.isEmpty && !seen.insert(name).inserted {
            duplicates.insert(name)
        }
        self.bases = bases
        self.duplicates = duplicates
    }

    subscript(pid: String) -> String {
        guard !pid.isEmpty else { return "未归类" }
        let suffix = projectCode(pid, projects: projects)
        guard let name = bases[pid], !name.isEmpty else { return "项目 · " + suffix }
        return duplicates.contains(name) ? name + " · " + suffix : name
    }

    func matching(_ ids: [String], query: String) -> [String] {
        let search = query.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !search.isEmpty else { return ids }
        return ids.filter { id in
            self[id].localizedCaseInsensitiveContains(search) ||
                projects[id]?.name.localizedCaseInsensitiveContains(search) == true ||
                projectCode(id, projects: projects).localizedCaseInsensitiveContains(search)
        }
    }
}

func projectDisplayName(_ pid: String, projects: [String: ProjectInfo], aliases: [String: String] = [:]) -> String {
    ProjectNames(projects: projects, aliases: aliases)[pid]
}

struct Entry: Decodable, Sendable {
    let day, app, model, session: String
    let source: String
    let longContext: Bool
    let project: String
    let count: Int
    let tokens: [Int]
    let verifiedRead, verifiedWrite: Int
    init(from decoder: Decoder) throws {
        var c = try decoder.unkeyedContainer()
        day = try c.decode(String.self)
        app = try c.decode(String.self)
        model = try c.decode(String.self)
        session = try c.decode(String.self)
        count = try c.decode(Int.self)
        tokens = try (0..<4).map { _ in try c.decode(Int.self) }
        source = c.isAtEnd ? "local" : try c.decodeIfPresent(String.self) ?? "local"
        longContext = c.isAtEnd ? false : try c.decodeIfPresent(Bool.self) ?? false
        project = c.isAtEnd ? "" : normalizeProjectID((try? c.decode(String.self)) ?? "")
        // Legacy rows, remote events and unverified logs contribute only to volume.
        if source == "local", (app == "claude" || app == "codex"), !c.isAtEnd,
           let read = try? c.decode(Int.self), let write = try? c.decode(Int.self),
           read >= 0, read <= tokens[2], write >= 0, write <= tokens[3] {
            verifiedRead = read
            verifiedWrite = write
        } else {
            verifiedRead = 0
            verifiedWrite = 0
        }
    }
}

struct RemoteSource: Decodable, Sendable, Identifiable, Hashable {
    let id: String
    let name: String
    let kind: String
    let enabled: Bool
    let autoSync: Bool
    let lastSync: Int
    let lastAttempt: Int
    let syncStatus: String
    let lastError: String
    let records: Int
    let endpoint: String
    let hasToken: Bool
    let allowInsecureHttp: Bool
    let port: Int
    let python: String
    let identity: String

    init(
        id: String, name: String, kind: String, enabled: Bool, autoSync: Bool,
        lastSync: Int, lastError: String, records: Int, endpoint: String, hasToken: Bool,
        allowInsecureHttp: Bool = false, port: Int, python: String, identity: String,
        lastAttempt: Int = 0, syncStatus: String = ""
    ) {
        self.id = id
        self.name = name
        self.kind = kind
        self.enabled = enabled
        self.autoSync = autoSync
        self.lastSync = lastSync
        self.lastAttempt = lastAttempt
        self.syncStatus = syncStatus
        self.lastError = lastError
        self.records = records
        self.endpoint = endpoint
        self.hasToken = hasToken
        self.allowInsecureHttp = allowInsecureHttp
        self.port = port
        self.python = python
        self.identity = identity
    }

    enum CodingKeys: String, CodingKey {
        case id, name, kind, enabled
        case autoSync = "auto_sync"
        case lastSync = "last_sync"
        case lastAttempt = "last_attempt"
        case syncStatus = "sync_status"
        case lastError = "last_error"
        case records, endpoint
        case hasToken = "has_token"
        case allowInsecureHttp = "allow_insecure_http"
        case port, python, identity
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        name = try c.decode(String.self, forKey: .name)
        kind = try c.decode(String.self, forKey: .kind)
        enabled = try c.decode(Bool.self, forKey: .enabled)
        autoSync = try c.decode(Bool.self, forKey: .autoSync)
        lastSync = try c.decode(Int.self, forKey: .lastSync)
        lastAttempt = try c.decodeIfPresent(Int.self, forKey: .lastAttempt) ?? 0
        syncStatus = try c.decodeIfPresent(String.self, forKey: .syncStatus) ?? ""
        lastError = try c.decode(String.self, forKey: .lastError)
        records = try c.decode(Int.self, forKey: .records)
        endpoint = try c.decode(String.self, forKey: .endpoint)
        hasToken = try c.decode(Bool.self, forKey: .hasToken)
        allowInsecureHttp = try c.decodeIfPresent(Bool.self, forKey: .allowInsecureHttp) ?? false
        port = try c.decode(Int.self, forKey: .port)
        python = try c.decode(String.self, forKey: .python)
        identity = try c.decode(String.self, forKey: .identity)
    }

    var isOnlineKind: Bool { kind == "ssh" || kind == "http" }
    var isOnlineSource: Bool { enabled && isOnlineKind }

    var hasUsageData: Bool { lastSync > 0 || records > 0 }

    private func stale(at now: Int) -> Bool {
        lastSync > 0 && now - lastSync >= 86_400
    }

    func syncWarning(at now: Int) -> Bool {
        stale(at: now) || syncStatus == "partial" || syncStatus == "failed" || !lastError.isEmpty
    }

    func syncLabel(at now: Int) -> String {
        let result: String
        switch syncStatus {
        case "partial": result = "局部异常"
        case "failed": result = "同步失败"
        case "success": result = "成功"
        case "never": result = "尚未同步"
        default: // Older snapshots only have last_error and last_sync.
            if !lastError.isEmpty { result = "同步失败" }
            else { result = lastSync > 0 ? "成功" : "尚未同步" }
        }
        return stale(at: now) ? result + " · 过期" : result
    }

    var kindLabel: String {
        switch kind {
        case "http": return "HTTP 接口"
        case "ssh": return "SSH 拉取"
        case "snapshot": return "离线快照"
        default: return kind
        }
    }
}

struct AgentTool: Decodable, Sendable {
    let name, command, status: String
    let found: Bool
}

struct QuotaReading: Decodable, Sendable {
    let name, window, sampled: String
    let used: Int
    let stale: Bool
}

struct QuotaGap: Decodable, Sendable {
    let name, status: String
}

struct Snapshot: Decodable, Sendable {
    let rows: [Entry]
    let prices: [String:[Double]]
    let warnings: [String]
    let aliases: [String:String]
    let detected: Set<String>
    var tools: [AgentTool] = []
    var quotas: [QuotaReading] = []
    var quotaGaps: [QuotaGap] = []
    var projects: [String: ProjectInfo] = [:]
    var canonicalModels: [String: String] = [:]
    var sources: [RemoteSource] = []
    var today: String?

    // Status updates only need two totals, even when the dashboard is grouped by project.
    func statusTotals(from start: String, through end: String, source: String, included: Set<String>?,
                      overrides: [String: [Double]]) -> (currentDay: Total, sum: Total) {
        var currentDay = Total(), sum = Total()
        for row in rows where row.day >= start && row.day <= end {
            guard source.isEmpty || row.source == source, included?.contains(row.app) ?? true else { continue }
            let (rate, kind) = resolveRate(for: row.model, prices: prices, overrides: overrides,
                                           aliases: aliases, canonicalModels: canonicalModels)
            sum.add(row, rate: rate, source: kind)
            if row.day == end { currentDay.add(row, rate: rate, source: kind) }
        }
        return (currentDay, sum)
    }

    func remoteTodayTokens(calendar: Calendar) -> [String: Int] {
        let day = today ?? dayKey(.now, calendar: calendar)
        let remoteRows = rows.filter { $0.day == day && $0.source != "local" }
        return Report(rows: remoteRows, selected: day, calendar: calendar).sourceTokens
    }
}

extension Snapshot {
    private enum CodingKeys: CodingKey {
        case rows, prices, warnings, aliases, detected, tools, quotas, quotaGaps, projects, canonicalModels, sources, today
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        rows = try c.decode([Entry].self, forKey: .rows)
        prices = try c.decode([String: [Double]].self, forKey: .prices)
        warnings = try c.decode([String].self, forKey: .warnings)
        aliases = try c.decode([String: String].self, forKey: .aliases)
        detected = try c.decode(Set<String>.self, forKey: .detected)
        tools = try c.decodeIfPresent([AgentTool].self, forKey: .tools) ?? []
        quotas = try c.decodeIfPresent([QuotaReading].self, forKey: .quotas) ?? []
        quotaGaps = try c.decodeIfPresent([QuotaGap].self, forKey: .quotaGaps) ?? []
        let labels = try c.decodeIfPresent([String: ProjectInfo].self, forKey: .projects) ?? [:]
        projects = labels.filter { !normalizeProjectID($0.key).isEmpty }
        canonicalModels = try c.decodeIfPresent([String: String].self, forKey: .canonicalModels) ?? [:]
        sources = try c.decodeIfPresent([RemoteSource].self, forKey: .sources) ?? []
        today = try c.decodeIfPresent(String.self, forKey: .today)
    }
}

enum PriceSource: Equatable, Sendable {
    case custom, inheritedCustom, reference, fallback, missing
}

func resolveRate(for model: String, prices: [String: [Double]], overrides: [String: [Double]] = [:],
                 aliases: [String: String] = [:], canonicalModels: [String: String] = [:]) -> (rate: [Double]?, source: PriceSource) {
    if let custom = overrides[model] { return (custom, .custom) }
    let canonical = canonicalModels[model] ?? aliases[model]
    if let target = canonical, target != model, target != "*", let inherited = overrides[target] {
        return (inherited, .inheritedCustom)
    }
    if let alias = aliases[model], alias != model, alias != "*", alias != canonical, let inherited = overrides[alias] {
        return (inherited, .inheritedCustom)
    }
    if let ref = prices[model] { return (ref, .reference) }
    if let star = overrides["*"] ?? prices["*"] { return (star, .fallback) }
    return (nil, .missing)
}

func clampedAdd(_ a: Int, _ b: Int) -> Int {
    let (sum, overflow) = a.addingReportingOverflow(b)
    if overflow { return b >= 0 ? Int.max : 0 }
    return sum
}

struct Total {
    var tokens = 0, requests = 0, cached = 0, input = 0, unknown = 0, fallbackTokens = 0
    var cost = 0.0, fallbackCost = 0.0
    mutating func add(_ row: Entry, rate: [Double]?, source: PriceSource = .reference) {
        let amount = row.tokens.reduce(0, clampedAdd)
        tokens = clampedAdd(tokens, amount)
        requests = clampedAdd(requests, row.count)
        cached = clampedAdd(cached, row.tokens[2])
        input = clampedAdd(input, max(0, amount - row.tokens[1]))
        if let rate {
            let delta = zip(row.tokens,rate).reduce(0.0) { $0 + Double($1.0) * $1.1 } / 1e6
            cost += delta
            if source == .fallback {
                fallbackTokens = clampedAdd(fallbackTokens, amount)
                fallbackCost += delta
            }
        } else { unknown = clampedAdd(unknown, amount) }
    }
    var money: String { cost.formatted(.currency(code:"USD").locale(Locale(identifier:"en_US"))) }
    var hit: String { input == 0 ? "—" : (Double(cached)/Double(input)).formatted(.percent.precision(.fractionLength(1))) }
}

enum CountStyle: String {
    case english, chinese

    func tokens(_ count: Int) -> String {
        let units = self == .chinese
            ? [(100_000_000, "亿"), (10_000, "万")]
            : [(1_000_000_000, "B"), (1_000_000, "M"), (1_000, "K")]
        for (size, suffix) in units where count >= size {
            let scaled = Double(count) / Double(size)
            if self == .chinese && size == 10_000 && scaled >= 9999.995 { return "1亿" }
            return scaled.formatted(.number.grouping(.never).precision(.fractionLength(0...2))) + suffix
        }
        return count.formatted()
    }

    func records(_ count: Int) -> String {
        self == .chinese ? tokens(count) : count.formatted()
    }
}

let names = [
    "codex":"Codex", "agy":"Antigravity", "opencode":"OpenCode", "claude":"Claude Code",
    "copilot":"GitHub Copilot", "codebuddy":"CodeBuddy", "grokbuild":"Grok Build", "gemini":"Gemini CLI",
    "workbuddy":"WorkBuddy", "qoder":"Qoder CLI", "claude-desktop":"Claude Desktop", "zcode":"ZCode",
    "pi":"Pi", "omp":"OMP", "openclaw":"OpenClaw", "kimi":"Kimi", "minimax-code":"MiniMax Code",
    "muse":"Muse", "mistral-vibe":"Mistral Vibe"
]

func reportingCalendar(_ zone: TimeZone) -> Calendar {
    var calendar = Calendar(identifier: .gregorian)
    calendar.timeZone = zone
    return calendar
}

func dayKey(_ date: Date, calendar: Calendar = .current) -> String {
    let c = calendar.dateComponents([.year,.month,.day], from: date)
    return String(format:"%04d-%02d-%02d",c.year!,c.month!,c.day!)
}

struct Report {
    var sum = Total()
    var cache = CacheMetrics()
    var sourceTokens = [String:Int]()
    var remoteTokens = 0
    var lastSourceDay = [String:String]()
    var lastRemoteDay: String?
    var daily = [String:Total]()
    var groups = [String:Total]()
    var models = [String:Int]()
    var currentDay = Total()
    var today: Int { currentDay.tokens }
    var ranking: [String] = []
    var gitTokens = 0, dirTokens = 0, unassignedTokens = 0
    var assignedTokens: Int { sum.tokens - unassignedTokens }
    var projectAgents = [String: [String: Int]]()
    var projectCount: Int { gitProjectCount + dirProjectCount }
    var gitProjectCount = 0, dirProjectCount = 0
    var projectNames: ProjectNames?
    var firstAfterPins: String?
    var fallbackModels = Set<String>()

    init(rows: [Entry] = [], prices: [String:[Double]] = [:], days: Int = 0, selected: String = "",
         agent: String = "", group: Int = 0, source: String = "", sourceNames: [String: String] = [:],
         included: Set<String>? = nil, now: Date = .now, calendar: Calendar = .current,
         projectScope: ProjectScope = .all, sortByCost: Bool = false, projects: [String: ProjectInfo] = [:],
         pinnedProjects: [String] = [], modelAliases: [String: String] = [:], projectAliases: [String: String] = [:],
         overrides: [String: [Double]] = [:], canonicalModels: [String: String] = [:]) {
        let end = dayKey(now, calendar: calendar)
        let start = days == 0 ? "" : dayKey(calendar.date(byAdding:.day,value:1-days,to:now)!, calendar: calendar)
        for r in rows where included?.contains(r.app) ?? true {
            let value = r.tokens.reduce(0, clampedAdd)
            models[r.model,default:0] = clampedAdd(models[r.model,default:0], value)
            guard source.isEmpty || source == r.source else { continue }
            let (rate, priceSource) = resolveRate(for: r.model, prices: prices, overrides: overrides,
                                                  aliases: modelAliases, canonicalModels: canonicalModels)
            if r.day == end { currentDay.add(r, rate: rate, source: priceSource) }
            guard projectScope.includes(r.project), agent.isEmpty || agent == r.app else { continue }
            if r.source != "local" {
                if r.day > (lastSourceDay[r.source] ?? "") { lastSourceDay[r.source] = r.day }
                if r.day > (lastRemoteDay ?? "") { lastRemoteDay = r.day }
            }
            daily[r.day, default: Total()].add(r, rate: rate, source: priceSource)
            guard selected.isEmpty ? (r.day >= start && r.day <= end) : r.day == selected else { continue }
            sourceTokens[r.source, default: 0] = clampedAdd(sourceTokens[r.source, default: 0], value)
            if r.source != "local" { remoteTokens = clampedAdd(remoteTokens, value) }
            sum.add(r, rate: rate, source: priceSource)
            cache.add(r, rate: rate, source: priceSource)
            if priceSource == .fallback { fallbackModels.insert(r.model) }
            let first = projectAgents[r.project] == nil
            if r.project.isEmpty {
                unassignedTokens = clampedAdd(unassignedTokens, value)
            } else if projects[r.project]?.kind == "git" {
                gitTokens = clampedAdd(gitTokens, value)
                if first { gitProjectCount += 1 }
            } else {
                dirTokens = clampedAdd(dirTokens, value)
                if first { dirProjectCount += 1 }
            }
            projectAgents[r.project, default: [:]][r.app, default: 0] = clampedAdd(projectAgents[r.project, default: [:]][r.app, default: 0], value)
            let key: String
            switch group {
            case 1: key = r.model
            case 2:
                let sidShort = r.session.prefix(10)
                key = source.isEmpty && r.source != "local"
                    ? r.source + "\t" + r.app + "\t" + sidShort
                    : r.app + "\t" + sidShort
            case 3: key = r.project
            default: key = r.app
            }
            groups[key, default: Total()].add(r, rate: rate, source: priceSource)
        }
        var pins = [String: Int]()
        if group == 3 {
            projectNames = ProjectNames(projects: projects, aliases: projectAliases)
            for (index, pid) in pinnedProjects.enumerated() where !pid.isEmpty && groups[pid] != nil && pins[pid] == nil {
                pins[pid] = index
            }
        }
        ranking = groups.sorted { lhs, rhs in
            if group == 3 {
                if lhs.key.isEmpty != rhs.key.isEmpty { return rhs.key.isEmpty }
                let left = pins[lhs.key] ?? Int.max, right = pins[rhs.key] ?? Int.max
                if left != right { return left < right }
            }
            let a = lhs.value, b = rhs.value
            if sortByCost && abs(a.cost - b.cost) > 1e-12 { return a.cost > b.cost }
            if a.tokens != b.tokens { return a.tokens > b.tokens }
            if !sortByCost && a.cost != b.cost { return a.cost > b.cost }
            return lhs.key < rhs.key
        }.map(\.key)
        if !pins.isEmpty && pins.count < projectCount { firstAfterPins = ranking[pins.count] }
    }
}
