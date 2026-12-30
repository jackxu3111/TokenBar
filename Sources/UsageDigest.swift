import Foundation

enum ReportPeriod: String, CaseIterable {
    case thisWeek = "本周", lastWeek = "上周", thisMonth = "本月", lastMonth = "上月"

    func dates(through day: Date, calendar: Calendar) -> ClosedRange<Date> {
        var calendar = calendar
        calendar.firstWeekday = 2
        let unit: Calendar.Component = self == .thisWeek || self == .lastWeek ? .weekOfYear : .month
        let start = calendar.dateInterval(of: unit, for: day)!.start
        if self == .thisWeek || self == .thisMonth { return start...day }
        let previous = calendar.date(byAdding: unit, value: -1, to: start)!
        return previous...calendar.date(byAdding: .day, value: -1, to: start)!
    }
}

extension Store {
    func periodReport(_ dates: ClosedRange<Date>) -> Report {
        let first = dayKey(dates.lowerBound, calendar: calendar)
        let last = dayKey(dates.upperBound, calendar: calendar)
        return Report(rows: snapshot.rows.filter { $0.day >= first && $0.day <= last },
                      prices: snapshot.prices, group: 3, source: source,
                      included: automaticAgents ? nil : manualAgents, now: dates.upperBound, calendar: calendar,
                      modelAliases: snapshot.aliases, overrides: overrides, canonicalModels: snapshot.canonicalModels)
    }

    func openReport(_ period: ReportPeriod = .thisWeek) {
        let day = ISO8601DateFormatter()
        day.formatOptions = [.withFullDate]
        day.timeZone = zone
        let reference = snapshot.today.flatMap(day.date(from:)) ?? updated ?? .now
        let dates = period.dates(through: reference, calendar: calendar)
        shareReport = UsageDigest(period: period, dates: dates, calendar: calendar,
                                  report: periodReport(dates), projects: snapshot.projects,
                                  aliases: projectAliases, sources: snapshot.sources)
    }
}

/// Only display-safe aggregates cross into the preview. Never retain the source rows.
struct UsageDigest {
    private struct Line {
        let label: String
        let name: String?
        let tokens: Int

        func markdown(anonymous: Bool) -> String {
            let title = anonymous ? label : (name ?? label)
            return "- \(title) · \(tokens.formatted(.number.locale(UsageDigest.locale))) Token"
        }
    }

    private static let locale = Locale(identifier: "en_US")
    let period: ReportPeriod
    private let interval, zone: String
    private let total: Total
    private let activeDays, projectCount: Int
    private let projects, sources: [Line]

    init(period: ReportPeriod, dates: ClosedRange<Date>, calendar: Calendar, report: Report,
         projects: [String: ProjectInfo], aliases: [String: String], sources: [RemoteSource]) {
        self.period = period
        interval = dayKey(dates.lowerBound, calendar: calendar) + " 至 " + dayKey(dates.upperBound, calendar: calendar)
        zone = calendar.timeZone.identifier
        total = report.sum
        activeDays = report.daily.values.filter { $0.tokens > 0 }.count
        // A project alias may also be a connection target, including a different source's host.
        var reserved = Set(sources.map { $0.id.lowercased() })
        for source in sources {
            let host = source.kind == "ssh" ? source.endpoint.split(separator: "@").last.map(String.init)
                                             : URL(string: source.endpoint)?.host
            if let host { reserved.insert(host.lowercased()) }
        }
        let assigned = report.groups.filter { !$0.key.isEmpty && $0.value.tokens > 0 }.mapValues(\.tokens)
        projectCount = assigned.count
        var projectLines = Self.breakdown("项目", counts: assigned, reserved: reserved) { id in
            aliases[id] ?? projects[id]?.name
        }
        if report.unassignedTokens > 0 {
            projectLines.append(Line(label: "未归类", name: nil, tokens: report.unassignedTokens))
        }
        self.projects = projectLines
        self.sources = Self.breakdown("来源", counts: report.sourceTokens, reserved: reserved) { id in
            if id == "local" { return "本机" }
            return sources.first(where: { $0.id == id })?.name
        }
    }

    // Unknown names, paths, hosts, hash-like IDs and Markdown syntax stay anonymous.
    private static func safeName(_ raw: String?, reserved: Set<String>) -> String? {
        guard let raw, !raw.isEmpty, raw.utf16.count <= 64,
              !reserved.contains(raw.lowercased()),
              raw.range(of: #"^[\p{L}\p{N}][\p{L}\p{N} -]*\z"#, options: .regularExpression) != nil,
              !raw.hasSuffix(" "),
              raw.range(of: #"[0-9a-fA-F](?:[ -]*[0-9a-fA-F]){9}"#, options: .regularExpression) == nil else { return nil }
        return raw
    }

    private static func breakdown(_ kind: String, counts: [String: Int], reserved: Set<String>,
                                  name: (String) -> String?) -> [Line] {
        let ranked = counts.filter { $0.value > 0 }.sorted {
            $0.value == $1.value ? $0.key < $1.key : $0.value > $1.value
        }
        let letters = ["A", "B", "C"]
        var lines = ranked.prefix(letters.count).enumerated().map { index, item in
            Line(label: kind + " " + letters[index], name: safeName(name(item.key), reserved: reserved), tokens: item.value)
        }
        let rest = ranked.dropFirst(letters.count).reduce(0) { clampedAdd($0, $1.value) }
        if rest > 0 { lines.append(Line(label: "其他" + kind, name: nil, tokens: rest)) }
        return lines
    }

    var isEmpty: Bool { total.tokens == 0 }

    func markdown(anonymousProjects: Bool = true, anonymousSources: Bool = true, includeCost: Bool = false) -> String {
        let weekly = period == .thisWeek || period == .lastWeek
        var lines = [weekly ? "# AI 用量周报" : "# AI 用量月报", "", "\(interval)（\(zone)）", "",
                     "- 总用量 · \(total.tokens.formatted(.number.locale(Self.locale))) Token",
                     "- 活跃天数 · \(activeDays) 天", "- 涉及项目 · \(projectCount) 个"]
        if includeCost {
            let amount = String(format: "%.4f", locale: Self.locale, total.cost)
            lines.append("- API 等价估值 · USD \(amount)" + (total.unknown > 0 ? "（仅含已定价用量）" : ""))
        }
        if !projects.isEmpty {
            lines += ["", "## 项目分布", ""] + projects.map { $0.markdown(anonymous: anonymousProjects) }
        }
        if !sources.isEmpty {
            lines += ["", "## 来源分布", ""] + sources.map { $0.markdown(anonymous: anonymousSources) }
        }
        return lines.joined(separator: "\n")
    }
}
