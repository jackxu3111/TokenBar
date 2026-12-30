import SwiftUI

struct RemoteSaveRequest: Encodable, Sendable {
    var name: String?
    var kind: String?
    var enabled: Bool?
    var auto_sync: Bool?
    var url: String?
    var token: String?
    var keep_token: Bool?
    var clear_token: Bool?
    var allow_insecure_http: Bool?
    var target: String?
    var port: Int?
    var python: String?
    var identity: String?
    var source_id: String?
}

struct RemoteEnvelope: Decodable, Sendable {
    let ok: Bool
    let error: String?
    let source: RemoteSource?
}

struct RemoteTestResult: Decodable, Sendable {
    let ok: Bool
    let records: Int?
    let agents: [String]?
    let error: String?
}

struct RemoteSyncResult: Decodable, Sendable {
    let ok: Bool
    let attempted: Int?
    let synced: [String]?
    let skipped: Int?
    let updated: Bool?
    let errors: [String:String]?
    let sources: [RemoteSource]?
    let error: String?
}

struct SyncFeedback: Sendable {
    let ok: Bool
    let message: String
    let isError: Bool
}

private final class ProcessResultBox: @unchecked Sendable {
    let lock = NSLock()
    var output = Data()
    var overflow = false
    var finished = false
}

private final class ProcessHolder: @unchecked Sendable {
    let process: Process
    init(_ process: Process) { self.process = process }
    func stop() {
        guard process.isRunning else { return }
        process.terminate()
        let pid = process.processIdentifier
        DispatchQueue.global(qos: .utility).asyncAfter(deadline: .now() + 0.25) { [process] in
            if process.isRunning && pid > 0 {
                kill(pid, SIGKILL)
            }
        }
    }
}

struct RemoteImportResult: Decodable, Sendable {
    let ok: Bool
    let source: RemoteSource?
    let imported: Int?
    let total: Int?
    let error: String?
}

struct RemoteActionError: LocalizedError, Sendable {
    let message: String
    var errorDescription: String? { message }
}

@MainActor @Observable final class Store {
    let fx: Exchange
    var snapshot = Snapshot(rows:[], prices:[:], warnings:[], aliases:[:], detected:[]) {
        didSet {
            if snapshot.today != oldValue.today || snapshot.rows.count != oldValue.rows.count {
                recomputeAnnualBanner()
            }
        }
    }
    var overrides: [String: [Double]]
    var busy = false
    @ObservationIgnored private var pendingRefresh = false
    @ObservationIgnored private var pendingSyncRemote = false
    var cacheDetails = false
    var expanded = false {
        didSet {
            if !expanded { cacheDetails = false }
            if expanded != oldValue { resize?() }
        }
    }
    var pricing = false { didSet { if pricing != oldValue { resize?() } } }
    var settings = false {
        didSet {
            if !settings { closeProjectManager() }
            if settings != oldValue { resize?() }
        }
    }
    private(set) var managingProjects = false
    var editingProjectID: String?
    var modalOpen = false
    var shareReport: UsageDigest? {
        didSet {
            if (shareReport != nil) != (oldValue != nil) { resize?() }
        }
    }
    var openRemoteSettings = false
    var syncingRemotes = false
    var fullHeight: Bool { expanded || pricing || settings || shareReport != nil }
    @ObservationIgnored var nowProvider: () -> Date = { .now }
    @ObservationIgnored var onOpenAnnualSummary: (() -> Void)?
    private(set) var annualWindow: AnnualWindow?
    private(set) var annualBannerTeaser: AnnualBannerTeaser?
    var showCompactAnnualBanner: Bool {
        !fullHeight && annualWindow != nil && annualBannerTeaser != nil
    }
    var showExpandedAnnualPill: Bool {
        expanded && !settings && !pricing && shareReport == nil && annualWindow != nil
    }
    var activeSources: [RemoteSource] { snapshot.sources.filter(\.enabled) }
    var sourceNames: [String:String] {
        Dictionary(uniqueKeysWithValues: snapshot.sources.map { ($0.id, $0.name) })
    }
    func sourceName(_ id: String) -> String {
        if id.isEmpty { return "全部来源" }
        if id == "local" { return "仅本机" }
        return sourceNames[id] ?? id
    }
    private let defaults: UserDefaults
    private let script: URL?
    private(set) var projectAliases: [String: String] {
        didSet { defaults.set(try? JSONEncoder().encode(projectAliases), forKey: "projectAliases") }
    }
    private(set) var pinnedProjects: [String] {
        didSet { defaults.set(pinnedProjects, forKey: "pinnedProjects") }
    }
    @ObservationIgnored private var memoryLabels: [String: ProjectInfo] = [:]
    @ObservationIgnored private var pendingLabelClear = false
    var persistProjectLabels: Bool {
        didSet {
            guard persistProjectLabels != oldValue else { return }
            defaults.set(persistProjectLabels, forKey: "persistProjectLabels")
            if !persistProjectLabels {
                memoryLabels.removeAll()
                // A normal collection already in flight must not swallow the clear request.
                pendingLabelClear = true
            }
            Task { await refresh() }
        }
    }
    private(set) var agentOrder: [String]

    func openProjectManager(editing pid: String? = nil) {
        settings = true
        managingProjects = true
        editingProjectID = pid.flatMap { normalizeProjectID($0).isEmpty ? nil : $0 }
    }

    func closeProjectManager() {
        managingProjects = false
        editingProjectID = nil
    }

    func setProjectAlias(_ raw: String, for pid: String) {
        guard !normalizeProjectID(pid).isEmpty else { return }
        let name = cleanProjectAlias(raw)
        projectAliases[pid] = name.isEmpty ? nil : name
    }

    func clearProjectAliases() {
        projectAliases.removeAll()
        editingProjectID = nil
    }

    func isProjectPinned(_ pid: String) -> Bool { pinnedProjects.contains(pid) }

    func togglePinProject(_ pid: String) {
        guard !normalizeProjectID(pid).isEmpty else { return }
        if let index = pinnedProjects.firstIndex(of: pid) {
            pinnedProjects.remove(at: index)
        } else {
            pinnedProjects.insert(pid, at: 0)
        }
    }

    func movePinnedProject(_ pid: String, by delta: Int) {
        guard delta == -1 || delta == 1, let index = pinnedProjects.firstIndex(of: pid),
              pinnedProjects.indices.contains(index + delta) else { return }
        pinnedProjects.swapAt(index, index + delta)
    }

    func clearPinnedProjects() { pinnedProjects.removeAll() }

    // Management covers all history, independent of the current dashboard filters.
    var projectTotals: [String: Int] {
        var totals = [String: Int]()
        for row in snapshot.rows where !row.project.isEmpty {
            totals[row.project, default: 0] += row.tokens.reduce(0, +)
        }
        return totals
    }

    var allProjectIDs: [String] {
        let totals = projectTotals
        let titles = ProjectNames(projects: snapshot.projects, aliases: projectAliases)
        let others = Set(totals.keys).union(snapshot.projects.keys).union(projectAliases.keys).subtracting(pinnedProjects)
        return pinnedProjects + others.sorted { lhs, rhs in
            let a = totals[lhs, default: 0], b = totals[rhs, default: 0]
            if a != b { return a > b }
            let left = titles[lhs], right = titles[rhs]
            return left == right ? lhs < rhs : left < right
        }
    }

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
        validateFilters()
        recomputeAnnualBanner()
        publishStatus()
    }

    var panelHeight: CGFloat { fullHeight ? 686 : (showCompactAnnualBanner ? 487 : 427) }
    @ObservationIgnored var resize: (() -> Void)?
    var missingOnly = false

    func recomputeAnnualBanner(now: Date? = nil) {
        let hadCompactBanner = showCompactAnnualBanner
        let active = AnnualWindow.active(now: now ?? nowProvider(), snapshotToday: snapshot.today, calendar: calendar)
        annualWindow = active
        if let active {
            let scopeLabel = source == "local" ? "仅本机" : source.isEmpty ? "全部来源" : sourceName(source)
            annualBannerTeaser = AnnualBannerTeaser.build(
                window: active,
                rows: snapshot.rows,
                source: source,
                sourceLabel: scopeLabel,
                included: automaticAgents ? nil : manualAgents
            )
        } else {
            annualBannerTeaser = nil
        }
        if showCompactAnnualBanner != hadCompactBanner { resize?() }
    }

    func openAnnualSummary() {
        recomputeAnnualBanner()
        guard annualWindow != nil else { return }
        onOpenAnnualSummary?()
    }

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

    func focusProject(_ pid: String) {
        if projectScope == .all { priorAgentBeforeProject = agent }
        let id = normalizeProjectID(pid)
        projectScope = id.isEmpty ? .unknown : .project(id)
        group = 0
    }

    func exitProject() {
        guard projectScope != .all else { return }
        projectScope = .all
        group = 3
        agent = visibleAgents.contains(priorAgentBeforeProject) ? priorAgentBeforeProject : ""
        priorAgentBeforeProject = ""
    }

    func selectGroup(_ value: Int) {
        if projectScope != .all {
            if value == 3 { exitProject(); return }
            if value == 0 { showAgents(); return }
        }
        group = value
    }

    private func validateFilters() {
        if !agent.isEmpty && !visibleAgents.contains(agent) { agent = "" }
        // An empty day or an agent with no activity in the project is still a valid focus.
        guard case .project(let pid) = projectScope else { return }
        let agents = included
        if !snapshot.rows.contains(where: {
            $0.project == pid && agents.contains($0.app) && (source.isEmpty || $0.source == source)
        }) { exitProject() }
    }

    var updated: Date?
    var error = ""
    var source = "" {
        didSet {
            guard source != oldValue else { return }
            validateFilters()
            recomputeAnnualBanner()
            publishStatus()
        }
    }
    private var priorAgentBeforeProject = ""
    var days = 7
    var group = 3
    private(set) var projectScope: ProjectScope = .all
    var sortByCost = false
    var agent = ""
    var selected = ""
    func priceResolution(for model: String) -> (rate: [Double]?, source: PriceSource) {
        resolveRate(for: model, prices: snapshot.prices, overrides: overrides,
                    aliases: snapshot.aliases, canonicalModels: snapshot.canonicalModels)
    }
    var rates: [String:[Double]] {
        var rates = snapshot.prices
        for (alias, target) in snapshot.aliases {
            if overrides[alias] == nil, target != alias, target != "*", let custom = overrides[target] {
                rates[alias] = custom
            }
        }
        for (variant, target) in snapshot.canonicalModels {
            if overrides[variant] == nil, target != variant, target != "*", let custom = overrides[target] {
                rates[variant] = custom
            }
        }
        for (key, custom) in overrides { rates[key] = custom }
        return rates
    }
    var report: Report {
        Report(rows: snapshot.rows, prices: snapshot.prices, days: days, selected: selected, agent: agent,
               group: group, source: source, sourceNames: sourceNames, included: automaticAgents ? nil : manualAgents,
               calendar: calendar, projectScope: projectScope, sortByCost: sortByCost, projects: snapshot.projects,
               pinnedProjects: pinnedProjects, modelAliases: snapshot.aliases, projectAliases: projectAliases,
               overrides: overrides, canonicalModels: snapshot.canonicalModels)
    }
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


    init(fx: Exchange = Exchange(), automatic: Bool = true, defaults: UserDefaults = .standard,
         script: URL? = Bundle.main.url(forResource: "collect", withExtension: "py"), statusURL: URL? = nil) {
        self.defaults = defaults
        self.script = script
        self.statusURL = statusURL ?? (automatic ? URL.applicationSupportDirectory.appending(path: "TokenBar/status.json") : nil)
        let savedRates = (try? JSONDecoder().decode([String: [Double]].self, from: defaults.data(forKey: "rates") ?? Data())) ?? [:]
        overrides = savedRates.filter { $0.value.count == 4 && $0.value.allSatisfy { $0 >= 0 && $0 < 1e9 } }
        persistProjectLabels = defaults.object(forKey: "persistProjectLabels") as? Bool ?? true
        let storedAliases = defaults.data(forKey: "projectAliases") ?? Data()
        let aliases = (try? JSONDecoder().decode([String: String].self, from: storedAliases)) ?? [:]
        projectAliases = aliases.mapValues(cleanProjectAlias).filter { !normalizeProjectID($0.key).isEmpty && !$0.value.isEmpty }
        var seenPins = Set<String>()
        pinnedProjects = (defaults.stringArray(forKey: "pinnedProjects") ?? []).filter {
            !normalizeProjectID($0).isEmpty && seenPins.insert($0).inserted
        }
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
        recomputeAnnualBanner()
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
        publishStatus()
    }

    private let statusURL: URL?

    private struct StatusSummary: Encodable {
        let version = 1
        let date, timezone: String
        let today_tokens, week_tokens: Int
        let today_cost_usd, week_cost_usd: Double
        let updated_at: Date
    }

    private func publishStatus() {
        guard let statusURL, let updated, zone == requestedZone else { return }
        // Repricing keeps the original collection day, even after midnight.
        let calendar = self.calendar
        let day = dayKey(updated, calendar: calendar)
        guard snapshot.today == nil || snapshot.today == day else { return }
        let dates = ReportPeriod.thisWeek.dates(through: updated, calendar: calendar)
        let week = snapshot.statusTotals(from: dayKey(dates.lowerBound, calendar: calendar), through: day,
                                         source: source, included: automaticAgents ? nil : manualAgents, overrides: overrides)
        let summary = StatusSummary(date: day, timezone: zone.identifier,
                                    today_tokens: week.currentDay.tokens, week_tokens: week.sum.tokens,
                                    today_cost_usd: week.currentDay.cost, week_cost_usd: week.sum.cost,
                                    updated_at: updated)
        do {
            let encoder = JSONEncoder()
            encoder.dateEncodingStrategy = .iso8601
            let bytes = try encoder.encode(summary)
            let temp = statusURL.deletingLastPathComponent().appendingPathComponent(".status-\(UUID().uuidString)")
            guard FileManager.default.createFile(atPath: temp.path, contents: nil,
                                                 attributes: [.posixPermissions: 0o600]) else {
                throw CocoaError(.fileWriteUnknown)
            }
            defer { try? FileManager.default.removeItem(at: temp) }
            try bytes.write(to: temp)
            guard rename(temp.path, statusURL.path) == 0 else { throw CocoaError(.fileWriteUnknown) }
        } catch {
            if self.error.isEmpty { self.error = "无法保存本地用量摘要" }
        }
    }

    nonisolated private static func runProcess(
        executable: String,
        arguments: [String],
        stdin: Data? = nil,
        timeout: Duration,
        maxOutputBytes: Int
    ) async throws -> (data: Data, status: Int32) {
        let p = Process()
        let outPipe = Pipe()
        let errPipe = Pipe()
        let inPipe = Pipe()
        p.executableURL = URL(fileURLWithPath: executable)
        p.arguments = arguments
        p.standardOutput = outPipe
        p.standardError = errPipe
        p.standardInput = inPipe
        let holder = ProcessHolder(p)
        let box = ProcessResultBox()
        let timedOut = ProcessResultBox()

        return try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { continuation in
                let ioGroup = DispatchGroup()
                let doneOnce = ProcessResultBox()

                @Sendable func finish(_ result: Result<(data: Data, status: Int32), Error>) {
                    doneOnce.lock.lock()
                    let first = !doneOnce.finished
                    doneOnce.finished = true
                    doneOnce.lock.unlock()
                    if first { continuation.resume(with: result) }
                }

                let timeoutSeconds = max(0.05, Double(timeout.components.seconds) + Double(timeout.components.attoseconds) / 1e18)
                let timer = DispatchSource.makeTimerSource(queue: DispatchQueue.global(qos: .utility))
                timer.schedule(deadline: .now() + timeoutSeconds)
                timer.setEventHandler {
                    timedOut.lock.lock()
                    timedOut.finished = true
                    timedOut.lock.unlock()
                    holder.stop()
                }

                p.terminationHandler = { proc in
                    timer.cancel()
                    ioGroup.wait()
                    box.lock.lock()
                    let data = box.output
                    let didOverflow = box.overflow
                    box.lock.unlock()
                    timedOut.lock.lock()
                    let didTimeout = timedOut.finished
                    timedOut.lock.unlock()
                    try? outPipe.fileHandleForReading.close()
                    try? errPipe.fileHandleForReading.close()
                    if didTimeout {
                        finish(.failure(RemoteActionError(message: "操作超时")))
                    } else if didOverflow {
                        finish(.failure(RemoteActionError(message: "输出超过上限")))
                    } else {
                        finish(.success((data: data, status: proc.terminationStatus)))
                    }
                }

                do {
                    try p.run()
                } catch {
                    timer.cancel()
                    try? inPipe.fileHandleForWriting.close()
                    try? outPipe.fileHandleForReading.close()
                    try? errPipe.fileHandleForReading.close()
                    finish(.failure(error))
                    return
                }

                timer.resume()

                ioGroup.enter()
                DispatchQueue.global(qos: .utility).async {
                    defer { ioGroup.leave() }
                    if let stdin {
                        try? inPipe.fileHandleForWriting.write(contentsOf: stdin)
                    }
                    try? inPipe.fileHandleForWriting.close()
                }

                ioGroup.enter()
                DispatchQueue.global(qos: .utility).async {
                    defer { ioGroup.leave() }
                    let handle = outPipe.fileHandleForReading
                    while true {
                        let chunk = handle.availableData
                        if chunk.isEmpty { break }
                        box.lock.lock()
                        if box.output.count + chunk.count > maxOutputBytes {
                            box.overflow = true
                            box.lock.unlock()
                            holder.stop()
                            break
                        }
                        box.output.append(chunk)
                        box.lock.unlock()
                    }
                }

                ioGroup.enter()
                DispatchQueue.global(qos: .utility).async {
                    defer { ioGroup.leave() }
                    let handle = errPipe.fileHandleForReading
                    var drained = 0
                    while true {
                        let chunk = handle.availableData
                        if chunk.isEmpty { break }
                        drained += chunk.count
                        if drained > 65536 {
                            // Keep draining without buffering to avoid blocking child stderr.
                            continue
                        }
                    }
                }
            }
        } onCancel: {
            timedOut.lock.lock()
            timedOut.finished = true
            timedOut.lock.unlock()
            holder.stop()
        }
    }

    static func collect(at script: URL, zone target: TimeZone, persistProjectLabels: Bool = true) async throws -> Snapshot {
        let args = ["-IB", script.path, target.identifier] + (persistProjectLabels ? [] : ["--no-project-labels"])
        let res = try await runProcess(
            executable: "/usr/bin/python3",
            arguments: args,
            timeout: .seconds(180),
            maxOutputBytes: 128 * 1024 * 1024
        )
        guard res.status == 0 else { throw CocoaError(.fileReadUnknown) }
        return try JSONDecoder().decode(Snapshot.self, from: res.data)
    }

    private func restoreMemoryLabels(in loaded: inout Snapshot) {
        for (pid, info) in loaded.projects {
            if !info.name.isEmpty {
                memoryLabels[pid] = info
            } else if let previous = memoryLabels[pid] {
                // Keep this snapshot's collision-free code and kind.
                loaded.projects[pid]?.name = previous.name
            }
        }
        for row in loaded.rows where !row.project.isEmpty && loaded.projects[row.project] == nil {
            loaded.projects[row.project] = memoryLabels[row.project]
        }
    }

    static func runRemote(at script: URL, args: [String], stdin: Data? = nil, timeout: Duration = .seconds(45)) async throws -> Data {
        let res = try await runProcess(
            executable: "/usr/bin/python3",
            arguments: ["-IB", script.path] + args,
            stdin: stdin,
            timeout: timeout,
            maxOutputBytes: 64 * 1024 * 1024
        )
        if res.data.isEmpty && res.status != 0 {
            throw RemoteActionError(message: "远程来源操作失败，请检查 Python 环境")
        }
        return res.data
    }

    private func remoteScriptURL() throws -> URL {
        guard let url = Bundle.main.url(forResource: "remote", withExtension: "py") else {
            throw RemoteActionError(message: "缺少内置脚本 remote.py")
        }
        return url
    }

    func fetchRemoteDetail(id: String) async throws -> RemoteSource {
        let script = try remoteScriptURL()
        let data = try await Self.runRemote(at: script, args: ["get", id])
        let decoded = try JSONDecoder().decode(RemoteEnvelope.self, from: data)
        guard decoded.ok, let detail = decoded.source else {
            throw RemoteActionError(message: decoded.error ?? "读取远程来源详情失败")
        }
        return detail
    }

    func saveRemote(id: String?, request: RemoteSaveRequest) async throws -> RemoteSource {
        let script = try remoteScriptURL()
        let body = try JSONEncoder().encode(request)
        let args = id.map { ["update", $0, "--json", "-"] } ?? ["add", "--json", "-"]
        let data = try await Self.runRemote(at: script, args: args, stdin: body)
        let decoded = try JSONDecoder().decode(RemoteEnvelope.self, from: data)
        guard decoded.ok, let saved = decoded.source else {
            throw RemoteActionError(message: decoded.error ?? "保存远程来源失败")
        }
        await refresh(syncRemote: false, allowAutoRemoteSync: false)
        return saved
    }

    func deleteRemote(id: String) async throws {
        let script = try remoteScriptURL()
        let data = try await Self.runRemote(at: script, args: ["delete", id])
        let decoded = try JSONDecoder().decode(RemoteEnvelope.self, from: data)
        guard decoded.ok else {
            throw RemoteActionError(message: decoded.error ?? "删除远程来源失败")
        }
        if source == id { source = "" }
        await refresh(syncRemote: false, allowAutoRemoteSync: false)
    }

    func setRemoteEnabled(id: String, enabled: Bool) async throws {
        _ = try await saveRemote(id: id, request: RemoteSaveRequest(enabled: enabled))
        if !enabled && source == id { source = "" }
    }

    func testRemote(request: RemoteSaveRequest) async throws -> RemoteTestResult {
        let script = try remoteScriptURL()
        let body = try JSONEncoder().encode(request)
        let data = try await Self.runRemote(at: script, args: ["test", "--json", "-"], stdin: body)
        return try JSONDecoder().decode(RemoteTestResult.self, from: data)
    }

    func importSnapshot(id: String?, name: String?, file: URL) async throws -> RemoteImportResult {
        let script = try remoteScriptURL()
        var args = ["import"]
        if let id { args += ["--id", id] }
        else if let name { args += ["--name", name] }
        args += ["--file", file.path]
        let data = try await Self.runRemote(at: script, args: args)
        let decoded = try JSONDecoder().decode(RemoteImportResult.self, from: data)
        guard decoded.ok else {
            throw RemoteActionError(message: decoded.error ?? "导入快照失败")
        }
        await refresh(syncRemote: false, allowAutoRemoteSync: false)
        return decoded
    }

    @discardableResult
    func syncRemotes(id: String? = nil, dueOnly: Bool = false) async -> SyncFeedback {
        guard !syncingRemotes else {
            return SyncFeedback(ok: false, message: "正在同步远程来源，请稍候", isError: false)
        }
        guard let script = Bundle.main.url(forResource: "remote", withExtension: "py") else {
            return SyncFeedback(ok: false, message: "缺少内置脚本 remote.py", isError: true)
        }
        syncingRemotes = true
        defer { syncingRemotes = false }
        var args = ["sync"]
        if let id { args.append(id) }
        else if dueOnly { args.append("--due-only") }
        let onlineCount = activeSources.filter { $0.kind != "snapshot" }.count
        let timeoutSec = id != nil ? 45 : min(300, max(60, onlineCount * 30 + 15))
        do {
            let data = try await Self.runRemote(at: script, args: args, timeout: .seconds(timeoutSec))
            let result = try JSONDecoder().decode(RemoteSyncResult.self, from: data)
            if result.updated == true || id != nil {
                await refresh(syncRemote: false, allowAutoRemoteSync: false)
            }
            guard result.ok else {
                let msg = result.error ?? "远程同步失败"
                if id != nil { self.error = msg }
                return SyncFeedback(ok: false, message: msg, isError: true)
            }
            let syncedCount = result.synced?.count ?? 0
            let errs = result.errors ?? [:]
            let attempted = result.attempted ?? (syncedCount + errs.count)
            if attempted == 0 {
                return SyncFeedback(ok: true, message: "没有可同步的已启用在线来源", isError: false)
            }
            if errs.isEmpty {
                return SyncFeedback(ok: true, message: "已完成同步（\(syncedCount) 个来源）", isError: false)
            }
            if syncedCount == 0 {
                let firstErr = errs.values.sorted().first ?? "远程同步失败"
                let msg = id != nil ? firstErr : "同步失败（\(errs.count) 个来源）：\(firstErr)"
                if id != nil { self.error = msg }
                return SyncFeedback(ok: false, message: msg, isError: true)
            }
            return SyncFeedback(ok: false, message: "同步完成：成功 \(syncedCount) 个，失败 \(errs.count) 个", isError: true)
        } catch {
            let msg = "远程同步失败：\(error.localizedDescription)"
            if id != nil {
                self.error = msg
            }
            return SyncFeedback(ok: false, message: msg, isError: true)
        }
    }

    func refresh(forceFX: Bool = false, syncRemote: Bool = false, allowAutoRemoteSync: Bool = true) async {
        Task { await fx.refresh(force: forceFX) }
        guard !busy else {
            pendingRefresh = true
            if syncRemote { pendingSyncRemote = true }
            return
        }
        busy = true
        let target = requestedZone
        let persist = persistProjectLabels && !pendingLabelClear
        pendingLabelClear = false
        pendingRefresh = false
        let queuedSync = pendingSyncRemote
        pendingSyncRemote = false
        defer {
            busy = false
            if pendingRefresh || requestedZone != target || persist != persistProjectLabels || pendingLabelClear {
                let nextSync = pendingSyncRemote || queuedSync
                pendingSyncRemote = false
                Task { await refresh(syncRemote: nextSync, allowAutoRemoteSync: nextSync) }
            }
        }
        do {
            guard let script else { throw CocoaError(.fileNoSuchFile) }
            var loaded = try await Self.collect(at: script, zone: target, persistProjectLabels: persist)
            guard requestedZone == target, persist == persistProjectLabels, !pendingLabelClear else { return }
            if !persist { restoreMemoryLabels(in: &loaded) }
            snapshot = loaded
            zone = target
            updated = .now
            recomputeAnnualBanner()
            error = snapshot.warnings.isEmpty ? "" : "部分记录异常 " + snapshot.warnings.joined(separator:", ")
            if !source.isEmpty && source != "local" && !activeSources.contains(where: { $0.id == source }) {
                source = "" // didSet validates filters and publishes the new snapshot.
            } else {
                validateFilters()
                publishStatus()
            }
            if syncRemote {
                Task { await self.syncRemotes(dueOnly: false) }
            } else if allowAutoRemoteSync && snapshot.sources.contains(where: { $0.enabled && $0.autoSync && $0.kind != "snapshot" }) {
                Task { await self.syncRemotes(dueOnly: true) }
            }
        } catch { self.error = "读取失败，请检查 Python 和本地日志权限" }
    }
}
