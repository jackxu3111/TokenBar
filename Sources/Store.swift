import SwiftUI

@MainActor @Observable final class Store {
    let fx: Exchange
    var snapshot = Snapshot(rows:[], prices:[:], warnings:[], aliases:[:], detected:[])
    var overrides: [String:[Double]]
    var busy = false
    var expanded = false { didSet { if expanded != oldValue { resize?() } } }
    var pricing = false { didSet { if pricing != oldValue { resize?() } } }
    var settings = false { didSet { if settings != oldValue { resize?() } } }
    var fullHeight: Bool { expanded || pricing || settings }
    private let defaults: UserDefaults
    private(set) var agentOrder: [String]

    func ordered(_ keys: Set<String>) -> [String] {
        agentOrder.filter(keys.contains) + keys.subtracting(agentOrder).sorted()
    }

    func moveAgent(_ key: String, to destination: Int, within visible: Set<String>) {
        var keys = ordered(visible)
        guard let start = keys.firstIndex(of: key), keys.indices.contains(destination), start != destination else { return }
        keys.remove(at: start)
        keys.insert(key, at: destination)
        // Refill only the visible slots, preserving the position of hidden agents.
        var next = keys.makeIterator()
        let all = agentOrder + visible.subtracting(agentOrder).sorted()
        agentOrder = all.map { visible.contains($0) ? next.next()! : $0 }
        defaults.set(agentOrder, forKey: "agentOrder")
    }

    func resetOrder() {
        agentOrder = AgentPicker.order
        defaults.removeObject(forKey: "agentOrder")
    }

    var countStyle: CountStyle {
        didSet { defaults.set(countStyle.rawValue, forKey: "countStyle") }
    }

    var transparency: Double {
        didSet { defaults.set(transparency, forKey: "glassTransparency") }
    }
    private(set) var automaticAgents: Bool
    private(set) var manualAgents: Set<String>
    var available: Set<String> { Set(snapshot.rows.map(\.app)).union(snapshot.detected) }
    var included: Set<String> { automaticAgents ? available : manualAgents }
    var visibleAgents: Set<String> {
        if source.isEmpty { return included }
        let recorded = Set(snapshot.rows.lazy.filter { $0.source == self.source }.map(\.app))
        return included.intersection(source == "local" ? recorded.union(snapshot.detected) : recorded)
    }

    func setAgents(_ keys: Set<String>?) {
        if let keys {
            manualAgents = keys
            defaults.set(keys.sorted(), forKey: "manualAgents")
        }
        automaticAgents = keys == nil
        defaults.set(!automaticAgents, forKey: "manualAgentMode")
        showAgents()
    }

    var panelHeight: CGFloat { fullHeight ? 686 : 427 }
    @ObservationIgnored var resize: (() -> Void)?
    var missingOnly = false

    func openPricing(missing: Bool = false) {
        missingOnly = missing
        pricing = true
    }

    func showModels(for key: String) {
        agent = key
        group = 1
    }

    func showAgents() {
        agent = ""
        group = 0
    }

    var updated: Date?
    var error = ""
    var source = "" {
        didSet {
            guard source != oldValue else { return }
            if !agent.isEmpty && !visibleAgents.contains(agent) { agent = "" }
            if source == "gcp" {
                selected = ""
                showAgents()
                priorDays = days
                days = 0
                group = 1
            } else if oldValue == "gcp" {
                selected = ""
                showAgents()
                days = priorDays
            }
        }
    }
    private var priorDays = 7
    var days = 7
    var group = 0
    var agent = ""
    var selected = ""
    var rates: [String:[Double]] {
        var rates = snapshot.prices.merging(overrides) { _, new in new }
        for (alias, target) in snapshot.aliases {
            if overrides[alias] == nil, let custom = overrides[target] { rates[alias] = custom }
        }
        return rates
    }
    var report: Report { Report(rows:snapshot.rows, prices:rates,days:days,selected:selected,agent:agent,group:group,source:source,included:automaticAgents ? nil : manualAgents,calendar:calendar) }
    var today: Int { report.today }
    var showCost: Bool {
        didSet { defaults.set(showCost, forKey: "menuCost") }
    }
    private(set) var zoneID: String
    private(set) var zone: TimeZone
    var calendar: Calendar { reportingCalendar(zone) }
    var menuText: String {
        let usage = report.currentDay
        return showCost ? fx.money(usage.cost) : countStyle.tokens(usage.tokens)
    }
    func clock(_ date: Date) -> String {
        var style = Date.FormatStyle().hour(.twoDigits(amPM: .omitted)).minute().second()
        style.timeZone = zone
        return date.formatted(style.locale(Locale(identifier: "zh_CN")))
    }

    func chooseZone(_ id: String) {
        guard id != zoneID else { return }
        zoneID = id
        defaults.set(id, forKey: "reportZone")
        selected = ""
        Task { await refresh() }
    }
    private var requestedZone: TimeZone {
        TimeZone(identifier: zoneID) ?? .current
    }


    init(fx: Exchange = Exchange(), automatic: Bool = true, defaults: UserDefaults = .standard) {
        self.defaults = defaults
        overrides = (try? JSONDecoder().decode([String:[Double]].self, from: defaults.data(forKey:"rates") ?? Data())) ?? [:]
        showCost = defaults.bool(forKey: "menuCost")
        let id = defaults.string(forKey: "reportZone") ?? "Asia/Shanghai"
        zoneID = id
        zone = TimeZone(identifier: id) ?? .current
        countStyle = CountStyle(rawValue: defaults.string(forKey: "countStyle") ?? "") ?? .english
        let saved = defaults.stringArray(forKey: "agentOrder") ?? []
        var seen = Set<String>()
        agentOrder = (saved + AgentPicker.order).filter { !$0.isEmpty && seen.insert($0).inserted }
        automaticAgents = !defaults.bool(forKey: "manualAgentMode")
        manualAgents = Set(defaults.stringArray(forKey: "manualAgents") ?? [])
        transparency = defaults.object(forKey: "glassTransparency") as? Double ?? 0.56
        self.fx = fx
        guard automatic else { return }
        Task { [weak self] in
            while self != nil && !Task.isCancelled {
                await self?.refresh()
                let now = Date.now
                let midnight = self?.calendar.dateInterval(of: .day, for: now)?.end
                let wait = min(120, max(1, midnight?.timeIntervalSince(now) ?? 120))
                try? await Task.sleep(for: .seconds(wait))
            }
        }
    }

    func save(_ model: String, _ values: [Double]?) {
        overrides[model] = values
        defaults.set(try? JSONEncoder().encode(overrides),forKey:"rates")
    }
    static func collect(at script: URL, zone target: TimeZone) async throws -> Snapshot {
        try await Task.detached(priority:.utility) {
                let p = Process(), pipe = Pipe()
                p.executableURL = URL(fileURLWithPath:"/usr/bin/python3")
                p.arguments = ["-I",script.path,target.identifier]
                p.standardOutput = pipe
                try p.run()
                let data = pipe.fileHandleForReading.readDataToEndOfFile()
                p.waitUntilExit()
                guard p.terminationStatus == 0 else { throw CocoaError(.fileReadUnknown) }
                return try JSONDecoder().decode(Snapshot.self,from:data)
            }.value
    }

    func refresh(forceFX: Bool = false) async {
        Task { await fx.refresh(force: forceFX) }
        guard !busy else { return }
        busy = true
        let target = requestedZone
        defer {
            busy = false
            if requestedZone != target { Task { await refresh() } }
        }
        do {
            let loaded = try await Self.collect(at: Bundle.main.url(forResource: "collect", withExtension: "py")!, zone: target)
            guard requestedZone == target else { return }
            snapshot = loaded
            zone = target
            if !agent.isEmpty && !visibleAgents.contains(agent) { showAgents() }
            updated = .now
            error = snapshot.warnings.isEmpty ? "" : "部分记录异常 " + snapshot.warnings.joined(separator:", ")
        } catch { self.error = "读取失败，请检查 Python 和本地日志权限" }
    }
}
