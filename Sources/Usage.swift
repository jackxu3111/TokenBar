import Foundation

struct Entry: Decodable, Sendable {
    let day, app, model, session: String
    let source: String
    let count: Int
    let tokens: [Int]
    init(from decoder: Decoder) throws {
        var c = try decoder.unkeyedContainer()
        day = try c.decode(String.self)
        app = try c.decode(String.self)
        model = try c.decode(String.self)
        session = try c.decode(String.self)
        count = try c.decode(Int.self)
        tokens = try (0..<4).map { _ in try c.decode(Int.self) }
        source = c.isAtEnd ? "local" : try c.decode(String.self)
    }
}

struct RemoteSource: Decodable, Sendable, Identifiable, Hashable {
    let id: String
    let name: String
    let kind: String
    let enabled: Bool
    let autoSync: Bool
    let lastSync: Int
    let lastError: String
    let records: Int
    let endpoint: String
    let hasToken: Bool
    let port: Int
    let python: String
    let identity: String

    enum CodingKeys: String, CodingKey {
        case id, name, kind, enabled
        case autoSync = "auto_sync"
        case lastSync = "last_sync"
        case lastError = "last_error"
        case records, endpoint
        case hasToken = "has_token"
        case port, python, identity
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

struct Snapshot: Decodable, Sendable {
    let rows: [Entry]
    let prices: [String:[Double]]
    let warnings: [String]
    let aliases: [String:String]
    let detected: Set<String>
    let sources: [RemoteSource]

    enum CodingKeys: String, CodingKey {
        case rows, prices, warnings, aliases, detected, sources
    }

    init(rows: [Entry], prices: [String:[Double]], warnings: [String], aliases: [String:String], detected: Set<String>, sources: [RemoteSource] = []) {
        self.rows = rows
        self.prices = prices
        self.warnings = warnings
        self.aliases = aliases
        self.detected = detected
        self.sources = sources
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        rows = try c.decode([Entry].self, forKey: .rows)
        prices = try c.decode([String:[Double]].self, forKey: .prices)
        warnings = try c.decode([String].self, forKey: .warnings)
        aliases = try c.decode([String:String].self, forKey: .aliases)
        detected = try c.decode(Set<String>.self, forKey: .detected)
        sources = try c.decodeIfPresent([RemoteSource].self, forKey: .sources) ?? []
    }
}

struct Total {
    var tokens = 0, requests = 0, cached = 0, input = 0, unknown = 0
    var cost = 0.0
    mutating func add(_ row: Entry, rate: [Double]?) {
        let amount = row.tokens.reduce(0,+)
        tokens += amount
        requests += row.count
        cached += row.tokens[2]
        input += amount - row.tokens[1]
        if let rate {
            cost += zip(row.tokens,rate).reduce(0.0) { $0 + Double($1.0) * $1.1 } / 1e6
        } else { unknown += amount }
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

let names = ["codex":"Codex","agy":"Antigravity","opencode":"OpenCode","claude":"Claude Code","copilot":"GitHub Copilot","codebuddy":"CodeBuddy","grokbuild":"Grok Build","gemini":"Gemini CLI","workbuddy":"WorkBuddy","claude-desktop":"Claude Desktop","zcode":"ZCode"]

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
    init(rows: [Entry] = [], prices: [String:[Double]] = [:], days: Int = 0, selected: String = "", agent: String = "", group: Int = 0, source: String = "", sourceNames: [String:String] = [:], included: Set<String>? = nil, now: Date = .now, calendar: Calendar = .current) {
        let end = dayKey(now, calendar: calendar)
        let start = days == 0 ? "" : dayKey(calendar.date(byAdding:.day,value:1-days,to:now)!, calendar: calendar)
        for r in rows where included?.contains(r.app) ?? true {
            let value = r.tokens.reduce(0,+)
            models[r.model,default:0] += value
            guard source.isEmpty || source == r.source else { continue }
            let rate = prices[r.model] ?? prices["*"]
            if r.day == end { currentDay.add(r,rate:rate) }
            guard agent.isEmpty || agent == r.app else { continue }
            if r.source != "local" {
                if r.day > (lastSourceDay[r.source] ?? "") { lastSourceDay[r.source] = r.day }
                if r.day > (lastRemoteDay ?? "") { lastRemoteDay = r.day }
            }
            daily[r.day,default:Total()].add(r,rate:rate)
            guard selected.isEmpty ? (r.day >= start && r.day <= end) : r.day == selected else { continue }
            sourceTokens[r.source,default:0] += value
            if r.source != "local" { remoteTokens += value }
            sum.add(r,rate:rate)
            let name = names[r.app] ?? r.app
            let sidLabel = r.session.isEmpty ? "历史汇总" : String(r.session.prefix(10))
            let sessionTitle = source.isEmpty && r.source != "local"
                ? "\(sourceNames[r.source] ?? r.source) · \(name) · \(sidLabel)"
                : "\(name) · \(sidLabel)"
            let title = group == 0 ? name : group == 1 ? r.model : sessionTitle
            groups[title,default:Total()].add(r,rate:rate)
        }
        ranking = groups.keys.sorted { groups[$0]!.tokens > groups[$1]!.tokens }
    }
}
