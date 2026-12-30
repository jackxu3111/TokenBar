import Foundation

struct AnnualWindow: Equatable, Sendable {
    static let targetYear = 2026
    // Beijing midnight, inclusive start and exclusive end.
    static let openAt = Date(timeIntervalSince1970: 1_798_473_600) // 2026-12-28 16:00 UTC
    static let closeAt = openAt.addingTimeInterval(10 * 86_400)
    static let yearStart = "2026-01-01"
    static let yearEnd = "2026-12-31"

    let closesAt = Self.closeAt
    let year: Int
    let startDay: String
    let endDay: String
    let isFinal: Bool
    let daysLeft: Int

    var coverageBadge: String {
        isFinal ? "\(year) 完整年度" : "截至 \(String(endDay.suffix(5))) · 统计中"
    }

    var teaserExpiry: String {
        daysLeft <= 1 ? "今日最后一天开放" : "限时开放至 1 月 7 日（剩 \(daysLeft) 天）"
    }

    private static let utcCalendar: Calendar = {
        var cal = Calendar(identifier: .gregorian)
        cal.timeZone = TimeZone(identifier: "UTC")!
        return cal
    }()

    static func parseDay(_ raw: String) -> Date? {
        let bytes = Array(raw.utf8)
        guard bytes.count == 10,
              bytes[4] == 45, bytes[7] == 45,
              bytes.enumerated().allSatisfy({ $0.offset == 4 || $0.offset == 7 || (48...57).contains($0.element) }),
              let y = Int(raw.prefix(4)),
              let m = Int(raw.dropFirst(5).prefix(2)),
              let d = Int(raw.suffix(2)),
              (1...12).contains(m), (1...31).contains(d) else { return nil }
        var comps = DateComponents()
        comps.calendar = utcCalendar
        comps.timeZone = utcCalendar.timeZone
        comps.year = y
        comps.month = m
        comps.day = d
        comps.hour = 12
        guard let date = utcCalendar.date(from: comps) else { return nil }
        let check = utcCalendar.dateComponents([.year, .month, .day], from: date)
        guard check.year == y, check.month == m, check.day == d else { return nil }
        return date
    }

    static func active(now: Date = .now, snapshotToday: String? = nil, calendar: Calendar) -> AnnualWindow? {
        guard now >= openAt && now < closeAt else { return nil }
        // The reporting day limits the data, never the lifetime of the feature.
        let reportDay = dayKey(now, calendar: calendar)
        let validDay = snapshotToday.flatMap { parseDay($0) == nil ? nil : $0 }
        let through = min(reportDay, validDay ?? reportDay)
        let daysLeft = Int(ceil(closeAt.timeIntervalSince(now) / 86_400))
        return AnnualWindow(year: targetYear, startDay: yearStart, endDay: min(through, yearEnd),
                            isFinal: through > yearEnd, daysLeft: daysLeft)
    }

    static func nextBoundary(after now: Date = .now) -> Date? {
        if now < openAt { return openAt }
        return now < closeAt ? closeAt : nil
    }

    static func weekdayIndex(for day: String) -> Int? {
        guard let date = parseDay(day) else { return nil }
        // Sunday = 1 .. Saturday = 7  ->  Monday = 0 .. Sunday = 6
        return (utcCalendar.component(.weekday, from: date) + 5) % 7
    }

    static func daysBetween(_ start: String, _ end: String) -> Int? {
        guard let d1 = parseDay(start), let d2 = parseDay(end) else { return nil }
        return utcCalendar.dateComponents([.day], from: d1, to: d2).day
    }

    static func monthIndex(for day: String) -> Int? {
        guard parseDay(day) != nil, let m = Int(day.dropFirst(5).prefix(2)), (1...12).contains(m) else { return nil }
        return m - 1
    }
}

struct AnnualBannerTeaser: Equatable, Sendable {
    let window: AnnualWindow
    let tokens: Int
    let activeDays: Int

    let scopeLabel: String

    static func build(window: AnnualWindow, rows: [Entry], source: String, sourceLabel: String,
                      included: Set<String>?) -> AnnualBannerTeaser {
        var tokens = 0
        var active = Set<String>()
        for row in rows where row.day >= window.startDay && row.day <= window.endDay {
            guard source.isEmpty || row.source == source, included?.contains(row.app) ?? true else { continue }
            let amount = row.tokens.reduce(0, clampedAdd)
            guard amount > 0, active.contains(row.day) || AnnualWindow.parseDay(row.day) != nil else { continue }
            tokens = clampedAdd(tokens, amount)
            active.insert(row.day)
        }
        return AnnualBannerTeaser(window: window, tokens: tokens, activeDays: active.count, scopeLabel: sourceLabel)
    }
}

struct AnnualScopeOption: Equatable, Sendable, Identifiable {
    let id: String
    let label: String
}

struct AnnualSummary: Sendable {
    struct PeakDay: Equatable, Sendable {
        let day: String
        let tokens: Int
        let cost: Double
        let requests: Int
        let shareOfYear: Double
        let topAgentKey: String
        let topAgentName: String
        let topModel: String
    }

    struct HeavySession: Equatable, Sendable {
        let app: String
        let agentName: String
        let model: String
        let tokens: Int
        let requests: Int
        let day: String
    }

    struct RankedAgent: Equatable, Sendable {
        let key: String
        let name: String
        let tokens: Int
        let cost: Double
        let requests: Int
        let share: Double
    }

    struct RankedModel: Equatable, Sendable {
        let key: String
        let name: String
        let tokens: Int
        let cost: Double
        let share: Double
    }

    struct QuarterMilestone: Equatable, Sendable {
        let quarter: Int
        let tokens: Int
        let activeDays: Int
        let topAgentKey: String
        let topAgentName: String
        let topModel: String
    }

    struct SafeBreakdownItem: Equatable, Sendable {
        let id: String
        let displayName: String
        let kind: String
        let tokens: Int
        let share: Double
        let anonymousLabel: String
        let safePublicName: String?

        func label(anonymous: Bool) -> String {
            anonymous ? anonymousLabel : (safePublicName ?? anonymousLabel)
        }
    }

    struct Persona: Equatable, Sendable {
        let title: String
        let subtitle: String
        let badges: [String]
    }

    private struct SessionKey: Hashable {
        let source: String
        let app: String
        let session: String
    }

    private struct SessionAccum {
        var tokens = 0
        var requests = 0
        var day = ""
        var models = [String: Int]()
    }

    private struct DayAccum {
        var tokens = 0
        var cost = 0.0
        var requests = 0
        var agents = [String: Int]()
        var models = [String: Int]()
    }

    private struct QuarterAccum {
        var tokens = 0
        var days = Set<String>()
        var agents = [String: Int]()
        var models = [String: Int]()
    }

    let window: AnnualWindow
    let zoneID: String
    let sourceScope: String
    let scopeLabel: String
    let hasRemoteSources: Bool

    // Page 1: Scale
    let total: Total
    let activeDays: Int
    let firstActiveDay: String?
    let lastActiveDay: String?
    let longestStreak: Int
    let longestStreakStart: String?
    let longestStreakEnd: String?
    let sessionCount: Int
    let monthlyTokens: [Int]
    let peakMonth: Int?
    let dailyTokens: [String: Int]

    // Page 2: Peak & Rhythm
    let peakDay: PeakDay?
    let heaviestSession: HeavySession?
    let weekdayTokens: [Int]
    let busiestWeekday: Int?
    let weekendShare: Double
    let avgActiveDayTokens: Int

    // Page 3: Agents, Models & Quarterly Evolution
    let activeAgentCount: Int
    let topAgents: [RankedAgent]
    let activeModelCount: Int
    let topModels: [RankedModel]
    let quarters: [QuarterMilestone]

    // Page 4: Cache, Projects & Multi-machine
    let cache: CacheMetrics
    let cacheHitRate: Double?
    let projectCount: Int
    let gitProjectCount: Int
    let dirProjectCount: Int
    let assignedTokens: Int
    let unassignedTokens: Int
    let assignedShare: Double
    let topProjects: [SafeBreakdownItem]
    let localTokens: Int
    let remoteTokens: Int
    let hasRemoteData: Bool
    let topSources: [SafeBreakdownItem]

    // Page 5: Persona
    let persona: Persona

    var isEmpty: Bool { total.tokens == 0 }

    var coverageSpanText: String {
        guard let first = firstActiveDay, let last = lastActiveDay else {
            return "\(window.startDay) 至 \(window.endDay)"
        }
        return first == last ? "记录于 \(first)" : "记录覆盖 \(first) 至 \(last)"
    }

    static func scopeOptions(sources: [RemoteSource], currentSource: String) -> [AnnualScopeOption] {
        var options = [AnnualScopeOption(id: "", label: "全部来源"),
                       AnnualScopeOption(id: "local", label: "仅本机")]
        var seen: Set<String> = ["", "local"]
        for source in sources where source.enabled && seen.insert(source.id).inserted {
            options.append(AnnualScopeOption(id: source.id, label: source.name.isEmpty ? "远程来源" : source.name))
        }
        // A removed source must never silently expand a selection to all machines.
        if !seen.contains(currentSource) {
            options.append(AnnualScopeOption(id: currentSource, label: "远程来源"))
        }
        return options
    }

    static func safeName(_ raw: String?, reserved: Set<String>) -> String? {
        guard let raw, !raw.isEmpty, raw.utf16.count <= 64,
              !reserved.contains(raw.lowercased()), !raw.contains("  "),
              raw.range(of: #"^[\p{L}\p{N}][\p{L}\p{N} -]*\z"#, options: .regularExpression) != nil,
              !raw.hasSuffix(" "),
              raw.range(of: #"[0-9a-fA-F](?:[ -]*[0-9a-fA-F]){9}"#, options: .regularExpression) == nil else { return nil }
        return raw
    }

    static func reservedNames(for sources: [RemoteSource]) -> Set<String> {
        var reserved = Set(sources.map { $0.id.lowercased() })
        for source in sources {
            let host = source.kind == "ssh"
                ? source.endpoint.split(separator: "@").last.map(String.init)
                : URL(string: source.endpoint)?.host
            if let host {
                let normalized = host.lowercased().split(separator: ":").first.map(String.init) ?? ""
                reserved.insert(normalized)
                if let short = normalized.split(separator: ".").first { reserved.insert(String(short)) }
            }
        }
        return reserved
    }

    init(
        window: AnnualWindow,
        rows: [Entry],
        prices: [String: [Double]],
        overrides: [String: [Double]] = [:],
        modelAliases: [String: String] = [:],
        canonicalModels: [String: String] = [:],
        projects: [String: ProjectInfo] = [:],
        projectAliases: [String: String] = [:],
        sources: [RemoteSource] = [],
        zoneID: String = "Asia/Shanghai",
        sourceScope: String = "",
        included: Set<String>? = nil
    ) {
        self.window = window
        self.zoneID = zoneID
        self.scopeLabel = Self.scopeOptions(sources: sources, currentSource: sourceScope)
            .first { $0.id == sourceScope }?.label ?? "远程来源"
        self.sourceScope = sourceScope
        self.hasRemoteSources = sources.contains(where: \.enabled)

        var total = Total()
        var cache = CacheMetrics()
        var daily = [String: DayAccum]()
        var monthly = Array(repeating: 0, count: 12)
        var weekdays = Array(repeating: 0, count: 7)
        var sessions = [SessionKey: SessionAccum]()
        var agentTotals = [String: (tokens: Int, cost: Double, requests: Int)]()
        var modelTotals = [String: (tokens: Int, cost: Double)]()
        var quarterData = Array(repeating: QuarterAccum(), count: 4)
        var projectTotals = [String: Int]()
        var sourceTotals = [String: Int]()
        var unassigned = 0
        var local = 0
        var remote = 0

        var calendarIndices = [String: (month: Int, weekday: Int)]()
        for row in rows where row.day >= window.startDay && row.day <= window.endDay {
            guard sourceScope.isEmpty || row.source == sourceScope,
                  included?.contains(row.app) ?? true else { continue }
            let amount = row.tokens.reduce(0, clampedAdd)
            guard amount > 0 else { continue }
            if calendarIndices[row.day] == nil, let month = AnnualWindow.monthIndex(for: row.day),
               let weekday = AnnualWindow.weekdayIndex(for: row.day) {
                calendarIndices[row.day] = (month, weekday)
            }
            guard let (mIdx, wdIdx) = calendarIndices[row.day] else { continue }
            let (rate, priceSource) = resolveRate(
                for: row.model,
                prices: prices,
                overrides: overrides,
                aliases: modelAliases,
                canonicalModels: canonicalModels
            )
            let deltaCost = rate.map { zip(row.tokens, $0).reduce(0.0) { $0 + Double($1.0) * $1.1 } / 1e6 } ?? 0
            total.add(row, rate: rate, source: priceSource)
            cache.add(row, rate: rate, source: priceSource)

            let groupedModel = canonicalModels[row.model] ?? row.model

            var d = daily[row.day] ?? DayAccum()
            d.tokens = clampedAdd(d.tokens, amount)
            d.cost += deltaCost
            d.requests = clampedAdd(d.requests, row.count)
            d.agents[row.app] = clampedAdd(d.agents[row.app, default: 0], amount)
            d.models[groupedModel] = clampedAdd(d.models[groupedModel, default: 0], amount)
            daily[row.day] = d

            monthly[mIdx] = clampedAdd(monthly[mIdx], amount)
            weekdays[wdIdx] = clampedAdd(weekdays[wdIdx], amount)

            let qIdx = mIdx / 3
            quarterData[qIdx].tokens = clampedAdd(quarterData[qIdx].tokens, amount)
            quarterData[qIdx].days.insert(row.day)
            quarterData[qIdx].agents[row.app] = clampedAdd(quarterData[qIdx].agents[row.app, default: 0], amount)
            quarterData[qIdx].models[groupedModel] = clampedAdd(quarterData[qIdx].models[groupedModel, default: 0], amount)

            let a = agentTotals[row.app] ?? (0, 0, 0)
            agentTotals[row.app] = (clampedAdd(a.tokens, amount), a.cost + deltaCost, clampedAdd(a.requests, row.count))

            let m = modelTotals[groupedModel] ?? (0, 0)
            modelTotals[groupedModel] = (clampedAdd(m.tokens, amount), m.cost + deltaCost)

            if !row.session.isEmpty {
                let key = SessionKey(source: row.source, app: row.app, session: row.session)
                var s = sessions[key] ?? SessionAccum()
                s.tokens = clampedAdd(s.tokens, amount)
                s.requests = clampedAdd(s.requests, row.count)
                if s.day.isEmpty || row.day > s.day { s.day = row.day }
                s.models[groupedModel] = clampedAdd(s.models[groupedModel, default: 0], amount)
                sessions[key] = s
            }

            if row.project.isEmpty {
                unassigned = clampedAdd(unassigned, amount)
            } else {
                projectTotals[row.project] = clampedAdd(projectTotals[row.project, default: 0], amount)
            }

            sourceTotals[row.source] = clampedAdd(sourceTotals[row.source, default: 0], amount)
            if row.source == "local" {
                local = clampedAdd(local, amount)
            } else {
                remote = clampedAdd(remote, amount)
            }
        }

        self.total = total
        self.cache = cache
        self.cacheHitRate = total.input > 0 ? Double(total.cached) / Double(total.input) : nil
        self.monthlyTokens = monthly
        self.weekdayTokens = weekdays

        var dailyMap = [String: Int]()
        for (day, acc) in daily where acc.tokens > 0 {
            dailyMap[day] = acc.tokens
        }
        self.dailyTokens = dailyMap

        let activeDates = dailyMap.keys.sorted()
        self.activeDays = activeDates.count
        self.firstActiveDay = activeDates.first
        self.lastActiveDay = activeDates.last
        self.avgActiveDayTokens = activeDates.isEmpty ? 0 : total.tokens / activeDates.count

        // Longest consecutive calendar-day streak
        var bestLen = 0
        var bestStart: String?
        var bestEnd: String?
        var curLen = 0
        var curStart: String?
        var prevDay: String?
        for day in activeDates {
            if let prev = prevDay, AnnualWindow.daysBetween(prev, day) == 1 {
                curLen += 1
            } else {
                curLen = 1
                curStart = day
            }
            if curLen > bestLen {
                bestLen = curLen
                bestStart = curStart
                bestEnd = day
            }
            prevDay = day
        }
        self.longestStreak = bestLen
        self.longestStreakStart = bestStart
        self.longestStreakEnd = bestEnd

        if let maxMonth = monthly.enumerated().filter({ $0.element > 0 }).max(by: {
            $0.element == $1.element ? $0.offset > $1.offset : $0.element < $1.element
        }) {
            self.peakMonth = maxMonth.offset + 1
        } else {
            self.peakMonth = nil
        }

        if let maxDayPair = daily.filter({ $0.value.tokens > 0 }).max(by: {
            $0.value.tokens == $1.value.tokens ? $0.key > $1.key : $0.value.tokens < $1.value.tokens
        }) {
            let acc = maxDayPair.value
            let topAgentKey = acc.agents.max(by: { $0.value == $1.value ? $0.key > $1.key : $0.value < $1.value })?.key ?? ""
            let topModel = acc.models.max(by: { $0.value == $1.value ? $0.key > $1.key : $0.value < $1.value })?.key ?? ""
            self.peakDay = PeakDay(
                day: maxDayPair.key,
                tokens: acc.tokens,
                cost: acc.cost,
                requests: acc.requests,
                shareOfYear: total.tokens > 0 ? Double(acc.tokens) / Double(total.tokens) : 0,
                topAgentKey: topAgentKey,
                topAgentName: names[topAgentKey] ?? "其他智能体",
                topModel: topModel
            )
        } else {
            self.peakDay = nil
        }

        let validSessions = sessions.filter { $0.value.tokens > 0 }
        self.sessionCount = validSessions.count
        if let maxSession = validSessions.max(by: {
            if $0.value.tokens != $1.value.tokens { return $0.value.tokens < $1.value.tokens }
            if $0.value.day != $1.value.day { return $0.value.day > $1.value.day }
            return ($0.key.source, $0.key.app, $0.key.session) > ($1.key.source, $1.key.app, $1.key.session)
        }) {
            let topModel = maxSession.value.models.max(by: {
                $0.value == $1.value ? $0.key > $1.key : $0.value < $1.value
            })?.key ?? ""
            self.heaviestSession = HeavySession(
                app: maxSession.key.app,
                agentName: names[maxSession.key.app] ?? "其他智能体",
                model: topModel,
                tokens: maxSession.value.tokens,
                requests: maxSession.value.requests,
                day: maxSession.value.day
            )
        } else {
            self.heaviestSession = nil
        }

        if let maxWD = weekdays.enumerated().filter({ $0.element > 0 }).max(by: {
            $0.element == $1.element ? $0.offset > $1.offset : $0.element < $1.element
        }) {
            self.busiestWeekday = maxWD.offset
        } else {
            self.busiestWeekday = nil
        }
        let weekendTokens = clampedAdd(weekdays[5], weekdays[6])
        self.weekendShare = total.tokens > 0 ? Double(weekendTokens) / Double(total.tokens) : 0

        let positiveAgents = agentTotals.filter { $0.value.tokens > 0 }.sorted {
            $0.value.tokens == $1.value.tokens ? $0.key < $1.key : $0.value.tokens > $1.value.tokens
        }
        self.activeAgentCount = positiveAgents.count
        self.topAgents = positiveAgents.prefix(4).map { item in
            RankedAgent(
                key: item.key,
                name: names[item.key] ?? "其他智能体",
                tokens: item.value.tokens,
                cost: item.value.cost,
                requests: item.value.requests,
                share: total.tokens > 0 ? Double(item.value.tokens) / Double(total.tokens) : 0
            )
        }

        let positiveModels = modelTotals.filter { $0.value.tokens > 0 }.sorted {
            $0.value.tokens == $1.value.tokens ? $0.key < $1.key : $0.value.tokens > $1.value.tokens
        }
        self.activeModelCount = positiveModels.count
        self.topModels = positiveModels.prefix(4).map { item in
            RankedModel(
                key: item.key,
                name: item.key,
                tokens: item.value.tokens,
                cost: item.value.cost,
                share: total.tokens > 0 ? Double(item.value.tokens) / Double(total.tokens) : 0
            )
        }

        self.quarters = (0..<4).map { idx in
            let q = quarterData[idx]
            let topAgentKey = q.agents.filter { $0.value > 0 }.max(by: {
                $0.value == $1.value ? $0.key > $1.key : $0.value < $1.value
            })?.key ?? ""
            let topModel = q.models.filter { $0.value > 0 }.max(by: {
                $0.value == $1.value ? $0.key > $1.key : $0.value < $1.value
            })?.key ?? ""
            return QuarterMilestone(
                quarter: idx + 1,
                tokens: q.tokens,
                activeDays: q.days.count,
                topAgentKey: topAgentKey,
                topAgentName: topAgentKey.isEmpty ? "" : (names[topAgentKey] ?? "其他智能体"),
                topModel: topModel
            )
        }

        let reserved = Self.reservedNames(for: sources).union(sourceTotals.keys.map { $0.lowercased() })
        let projectNamesMap = ProjectNames(projects: projects, aliases: projectAliases)
        let activeProjects = projectTotals.filter { $0.value > 0 }.sorted {
            $0.value == $1.value ? $0.key < $1.key : $0.value > $1.value
        }
        var gitCount = 0
        var dirCount = 0
        for (pid, _) in activeProjects {
            if projects[pid]?.kind == "git" { gitCount += 1 } else { dirCount += 1 }
        }
        self.projectCount = activeProjects.count
        self.gitProjectCount = gitCount
        self.dirProjectCount = dirCount
        let assigned = activeProjects.reduce(0) { clampedAdd($0, $1.value) }
        self.assignedTokens = assigned
        self.unassignedTokens = unassigned
        self.assignedShare = total.tokens > 0 ? Double(assigned) / Double(total.tokens) : 0

        let letters = ["A", "B", "C"]
        self.topProjects = activeProjects.prefix(3).enumerated().map { idx, item in
            let rawAliasOrName = projectAliases[item.key] ?? projects[item.key]?.name
            return SafeBreakdownItem(
                id: item.key,
                displayName: projectNamesMap[item.key],
                kind: projects[item.key]?.kind ?? "dir",
                tokens: item.value,
                share: total.tokens > 0 ? Double(item.value) / Double(total.tokens) : 0,
                anonymousLabel: "项目 \(letters[idx])",
                safePublicName: Self.safeName(rawAliasOrName, reserved: reserved)
            )
        }

        self.localTokens = local
        self.remoteTokens = remote
        self.hasRemoteData = remote > 0
        let sourceNameByID = Dictionary(sources.map { ($0.id, $0.name) }, uniquingKeysWith: { first, _ in first })
        let activeSourcesList = sourceTotals.filter { $0.value > 0 }.sorted {
            $0.value == $1.value ? $0.key < $1.key : $0.value > $1.value
        }
        self.topSources = activeSourcesList.prefix(3).enumerated().map { idx, item in
            let rawName = item.key == "local" ? "本机" : sourceNameByID[item.key]
            return SafeBreakdownItem(
                id: item.key,
                displayName: rawName ?? item.key,
                kind: item.key == "local" ? "local" : "remote",
                tokens: item.value,
                share: total.tokens > 0 ? Double(item.value) / Double(total.tokens) : 0,
                anonymousLabel: "来源 \(letters[idx])",
                safePublicName: Self.safeName(rawName, reserved: reserved)
            )
        }

        self.persona = Self.derivePersona(
            totalTokens: total.tokens,
            activeAgentCount: activeAgentCount,
            topAgent: topAgents.first,
            longestStreak: longestStreak,
            cacheHitRate: cacheHitRate,
            cachedTokens: total.cached,
            weekendShare: weekendShare,
            projectCount: projectCount,
            hasRemoteData: activeSourcesList.count > 1,
            peakDayTokens: peakDay?.tokens ?? 0
        )
    }

    private static func derivePersona(
        totalTokens: Int,
        activeAgentCount: Int,
        topAgent: RankedAgent?,
        longestStreak: Int,
        cacheHitRate: Double?,
        cachedTokens: Int,
        weekendShare: Double,
        projectCount: Int,
        hasRemoteData: Bool,
        peakDayTokens: Int
    ) -> Persona {
        let title: String
        let subtitle: String
        if totalTokens == 0 {
            title = "暂无用量"
            subtitle = "2026 年暂未记录到本机或远程 AI 用量"
        } else if activeAgentCount >= 4 && (topAgent?.share ?? 0) < 0.55 {
            title = "多刃协奏者"
            subtitle = "熟练调度多款 AI 编程助手协同作战"
        } else if longestStreak >= 30 {
            title = "永动编码者"
            subtitle = "连续 \(longestStreak) 天保持与 AI 并肩输出"
        } else if let hit = cacheHitRate, hit >= 0.85 && cachedTokens > 0 {
            title = "上下文精算师"
            subtitle = "超高缓存命中率，把每一轮上下文用到极致"
        } else if totalTokens >= 1_000_000_000 {
            title = "十亿级炼金师"
            subtitle = "十亿 Token 级吞吐，重度 AI 原生开发"
        } else if totalTokens >= 100_000_000 {
            title = "亿级 Token 炼金师"
            subtitle = "步入亿级 Token 俱乐部，生产力全速引擎"
        } else if let top = topAgent, top.share >= 0.80 {
            title = "专注搭档"
            subtitle = "\(top.name) 深度拍档，专精致胜"
        } else if weekendShare >= 0.32 {
            title = "周末创造者"
            subtitle = "周末同样笔耕不辍，把灵感落成代码"
        } else {
            title = "AI 协作先驱"
            subtitle = "在 2026 年与 AI 一起稳步推进每一次构建"
        }

        var badges = [String]()
        if longestStreak >= 3 { badges.append("最长连击 \(longestStreak) 天") }
        if let hit = cacheHitRate, cachedTokens > 0 {
            badges.append("缓存命中 \((hit * 100).formatted(.number.precision(.fractionLength(1))))%")
        }
        if activeAgentCount >= 2 { badges.append("驾驭 \(activeAgentCount) 款智能体") }
        if projectCount >= 2 { badges.append("深耕 \(projectCount) 个项目") }
        if hasRemoteData { badges.append("多机协同") }
        if peakDayTokens > 0 && badges.count < 3 {
            badges.append("单日峰值 \(CountStyle.english.tokens(peakDayTokens))")
        }
        return Persona(title: title, subtitle: subtitle, badges: Array(badges.prefix(3)))
    }

    // Pricing overrides and imported model IDs are private. Only the shipped catalog is public.
    private static let publicModels: Set<String> = {
        guard let url = Bundle.main.url(forResource: "builtin_prices", withExtension: "json"),
              let data = try? Data(contentsOf: url),
              let file = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let models = file["models"] as? [String: Any] else { return [] }
        return Set(models.keys.filter {
            $0.range(of: #"^[a-z0-9][a-z0-9.-]{0,79}\z"#, options: .regularExpression) != nil
        })
    }()

    func exportModel(anonymousProjects: Bool = true, anonymousSources: Bool = true, includeCost: Bool = false,
                     countStyle: CountStyle = .english, moneyFormatter: (Double) -> String = {
                         $0.formatted(.currency(code: "USD").locale(Locale(identifier: "en_US")))
                     }) -> AnnualExportModel {
        let locale = Locale(identifier: "en_US")
        func percent(_ share: Double) -> String {
            String(format: "%.1f%%", locale: locale, share * 100)
        }
        func line(_ label: String, _ tokens: Int, _ share: Double) -> AnnualExportLine {
            AnnualExportLine(label: label, tokens: tokens, tokensText: countStyle.tokens(tokens),
                             share: share, shareText: percent(share))
        }
        let projectLines = topProjects.map { line($0.label(anonymous: anonymousProjects), $0.tokens, $0.share) }
        let sourceLines = topSources.map { line($0.label(anonymous: anonymousSources), $0.tokens, $0.share) }
        let scope: String
        switch sourceScope {
        case "": scope = "全部来源"
        case "local": scope = "仅本机"
        default: scope = sourceLines.first?.label ?? "远程来源"
        }
        let cost: String?
        if includeCost && !isEmpty {
            cost = total.unknown == total.tokens ? "待定价"
                : moneyFormatter(total.cost) + (total.unknown > 0 ? "（仅已定价部分）" : "")
        } else {
            cost = nil
        }
        let zone = TimeZone.knownTimeZoneIdentifiers.contains(zoneID) || ["UTC", "GMT"].contains(zoneID)
            ? zoneID : "本地时区"
        func mergeLines(_ pairs: [(label: String, tokens: Int)]) -> [AnnualExportLine] {
            var grouped = [String: Int]()
            for pair in pairs where pair.tokens > 0 {
                grouped[pair.label] = clampedAdd(grouped[pair.label, default: 0], pair.tokens)
            }
            return grouped.sorted {
                $0.value == $1.value ? $0.key < $1.key : $0.value > $1.value
            }.map {
                let share = total.tokens > 0 ? Double($0.value) / Double(total.tokens) : 0
                return line($0.key, $0.value, share)
            }
        }
        let mergedAgents = mergeLines(topAgents.map { (names[$0.key] ?? "其他智能体", $0.tokens) })
        let mergedModels = mergeLines(topModels.map { (Self.publicModels.contains($0.key) ? $0.key : "其他模型", $0.tokens) })
        return AnnualExportModel(
            year: window.year, statusBadge: window.coverageBadge, coverageText: coverageSpanText,
            zoneLabel: zone, scopeLabel: scope, personaTitle: persona.title, personaSubtitle: persona.subtitle,
            badges: persona.badges, isEmpty: isEmpty, exactTokensText: total.tokens.formatted(.number.locale(locale)),
            shortTokensText: countStyle.tokens(total.tokens), costText: cost, activeDays: activeDays,
            longestStreak: longestStreak, requestsText: countStyle.records(total.requests), sessionCount: sessionCount,
            cacheHitText: cacheHitRate.map(percent) ?? "—", activeAgentCount: activeAgentCount,
            monthlyTokens: monthlyTokens, peakMonth: peakMonth,
            peakDayLine: peakDay.map { "\($0.day) · \(countStyle.tokens($0.tokens)) Token" },
            topAgents: mergedAgents,
            topModels: mergedModels,
            quarters: quarters.map {
                AnnualExportQuarter(quarter: $0.quarter, agentName: $0.tokens == 0 ? "—" : names[$0.topAgentKey] ?? "其他智能体",
                                    tokensText: countStyle.tokens($0.tokens), activeDays: $0.activeDays)
            },
            projects: projectLines, sources: sourceLines, showSourcesSection: hasRemoteData)
    }
}

struct AnnualExportLine: Equatable, Sendable {
    let label: String
    let tokens: Int
    let tokensText: String
    let share: Double
    let shareText: String
}

struct AnnualExportQuarter: Equatable, Sendable {
    let quarter: Int
    let agentName: String
    let tokensText: String
    let activeDays: Int
}

struct AnnualExportModel: Equatable, Sendable {
    let year: Int
    let statusBadge, coverageText, zoneLabel, scopeLabel: String
    let personaTitle, personaSubtitle: String
    let badges: [String]
    let isEmpty: Bool
    let exactTokensText, shortTokensText: String
    let costText: String?
    let activeDays, longestStreak: Int
    let requestsText: String
    let sessionCount: Int
    let cacheHitText: String
    let activeAgentCount: Int
    let monthlyTokens: [Int]
    let peakMonth: Int?
    let peakDayLine: String?
    let topAgents, topModels: [AnnualExportLine]
    let quarters: [AnnualExportQuarter]
    let projects, sources: [AnnualExportLine]
    let showSourcesSection: Bool

    func markdown() -> String {
        var lines = [
            "# TokenBar \(year) 年度 AI 用量总结", "",
            "\(statusBadge) · \(coverageText) · \(zoneLabel) · \(scopeLabel)", "",
            "> **\(personaTitle)** · \(personaSubtitle)", "",
            "## 年度总账", "",
            "- 年度总用量 · \(exactTokensText) Token（\(shortTokensText)）",
            "- 活跃天数 · \(activeDays) 天",
            "- 最长连续活跃 · \(longestStreak) 天",
            "- 用量记录 · \(requestsText) 条"
        ]
        if sessionCount > 0 { lines.append("- 匿名会话 · \(sessionCount) 个") }
        if cacheHitText != "—" { lines.append("- 缓存命中率 · \(cacheHitText)") }
        if let costText { lines.append("- API 等价估值 · \(costText)") }
        if let peakDayLine { lines.append("- 单日峰值 · \(peakDayLine)") }
        func appendSection(_ title: String, _ items: [AnnualExportLine]) {
            guard !items.isEmpty else { return }
            lines += ["", "## " + title, ""]
            for item in items {
                lines.append("- \(item.label) · \(item.tokensText) Token（\(item.shareText)）")
            }
        }
        appendSection("主力智能体", topAgents)
        appendSection("主力模型", topModels)
        if !isEmpty {
            lines += ["", "## 季度回顾", ""]
            for q in quarters where q.activeDays > 0 {
                lines.append("- Q\(q.quarter) · \(q.agentName) · \(q.tokensText) Token（\(q.activeDays) 天）")
            }
        }
        appendSection("项目分布", projects)
        if showSourcesSection { appendSection("来源分布", sources) }
        if !badges.isEmpty { lines += ["", "---", "", badges.joined(separator: " · ")] }
        return lines.joined(separator: "\n")
    }
}
