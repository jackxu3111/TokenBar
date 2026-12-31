import SwiftUI
@main struct Check {
    @MainActor static func main() async throws {
        let data = FileHandle.standardInput.readDataToEndOfFile()
        let snapshot = try JSONDecoder().decode(Snapshot.self,from:data)
        let path = URL(fileURLWithPath:CommandLine.arguments[1])
        let probe = path.deletingLastPathComponent().appendingPathComponent(UUID().uuidString + ".py")
        defer { try? FileManager.default.removeItem(at: probe) }
        try "import sys,json;print(json.dumps(dict(rows=[],prices={},warnings=[sys.argv[1]],aliases={},detected=[])))".write(to:probe,atomically:true,encoding:.utf8)
        for id in ["Asia/Shanghai","America/Los_Angeles","Asia/Kathmandu"] {
            let result = try await Store.collect(at:probe,zone:TimeZone(identifier:id)!)
            precondition(result.warnings == [id] && result.projects.isEmpty)
        }
        let fixture = try projectFixture()
        try checkRemoteHealth()
        try checkProjects(fixture)
        try checkProjectPreferences(fixture)
        try await checkProjectStore(fixture, probe: probe)
        let report = Report(rows:snapshot.rows, prices:snapshot.prices, calendar: reportingCalendar(TimeZone(identifier:"Asia/Shanghai")!))
        precondition(report.sum.tokens == snapshot.rows.reduce(0) { $0 + $1.tokens.reduce(0,+) })
        precondition(report.groups.values.reduce(0) { $0+$1.tokens } == report.sum.tokens)
        let split = Report(rows: snapshot.rows, prices: snapshot.prices, group: 3,
                           calendar: reportingCalendar(TimeZone(identifier: "Asia/Shanghai")!), projects: snapshot.projects)
        checkTotals(split, against: report.sum)
        print(report.sum.tokens,report.sum.requests,report.sum.money,report.sum.unknown,report.today)
        let sample = try JSONDecoder().decode(Entry.self, from: Data(#"["2025-01-01","opencode","foo","abc",1,1000000,1000000,1000000,1000000]"#.utf8))
        let long = try JSONDecoder().decode(Entry.self, from: Data(#"["2025-01-01","opencode","demo-legacy","abc",1,1000000,0,0,0,"local",true]"#.utf8))
        let tier = Report(rows:[long], prices:["demo-legacy":[1,0,0,0]])
        precondition(tier.sum.cost == 1 && tier.sum.tokens == 1000000)
        let base = Report(rows:[sample],prices:["*":[1,2,3,4]])
        precondition(base.sum.cost == 10 && base.sum.unknown == 0)
        precondition(Report(rows:[sample],prices:["*":[1,2,3,4],"foo":[1,1,1,1]]).sum.cost == 4)
        precondition(Report(rows:[sample],agent:"codex").sum.tokens == 0)
        precondition(Report(rows:[sample],selected:"2025-01-02").sum.tokens == 0)
        let _ = NSApplication.shared
        try Check.checkAnnualSummary(output: path.deletingLastPathComponent())
        precondition(MenuController.instancesRespond(to: #selector(NSResponder.mouseEntered(with:))))
        precondition(MenuController.instancesRespond(to: #selector(NSResponder.mouseExited(with:))))
        let statusScreen = CGRect(x: 0, y: 0, width: 1512, height: 982)
        let status = CGRect(x: 921, y: 949, width: 66, height: 33)
        let icon = status.insetBy(dx: 0, dy: 5.5)
        precondition(HoverRegion.statusFrame(button: icon, window: status, screen: statusScreen) == status)
        precondition(HoverRegion.statusFrame(button: icon, window: .zero, screen: statusScreen) == nil)
        precondition(HoverRegion.statusFrame(button: icon, window: status.offsetBy(dx: 0, dy: 33), screen: statusScreen) == nil)
        precondition(HoverRegion.onButton(CGPoint(x: 950, y: 982), button: status))
        precondition(!HoverRegion.onButton(CGPoint(x: 987, y: 982), button: status))
        let button = CGRect(x: 900, y: 700, width: 80, height: 24)
        let panel = CGRect(x: 450, y: 50, width: 564, height: 640)
        for point in [CGPoint(x: 940, y: 715), CGPoint(x: 940, y: 695), CGPoint(x: 520, y: 130)] {
            precondition(HoverRegion.contains(point, button: button, panel: panel))
        }
        precondition(!HoverRegion.contains(CGPoint(x: 888, y: 710), button: button, panel: panel))
        precondition(!HoverRegion.contains(CGPoint(x: 445, y: 400), button: button, panel: panel))
        precondition(Set(AgentPicker.icons.keys) == Set(AgentPicker.order))
        let suite = "TokenBar.Tests." + UUID().uuidString
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        let fx = Exchange(defaults: defaults)
        fx.yuan = true
        precondition(fx.money(1) == "$1.00")
        await fx.refresh { Data(#"{"base":"USD","quote":"CNY","date":"2026-01-05","rate":7.1}"#.utf8) }
        precondition(fx.money(10).contains("71.00"))
        let restored = Exchange(defaults: defaults)
        precondition(restored.yuan && restored.quote?.rate == 7.1)
        await restored.refresh { fatalError("Should use cache") }
        await restored.refresh(force: true) { throw URLError(.notConnectedToInternet) }
        precondition(restored.failed && restored.money(10).contains("71.00"))
        await restored.refresh(force: true) { Data(#"{"base":"CNY","quote":"USD","date":"2026-01-06","rate":0.14}"#.utf8) }
        precondition(restored.quote?.rate == 7.1)
        fx.yuan = false
        let store = Store(fx: fx, automatic: false, defaults: defaults)
        store.nowProvider = { AnnualWindow.closeAt }
        store.recomputeAnnualBanner()
        store.snapshot = Snapshot(rows: [], prices: [:], warnings: [], aliases: [:], detected: ["qoder"])
        precondition(names["qoder"] == "Qoder CLI" && AgentPicker.icons["qoder"] != nil)
        precondition(store.visibleAgents == ["qoder"] && store.report.daily.isEmpty)
        store.snapshot = snapshot
        precondition(store.group == 3 && store.projectScope == .all && !store.sortByCost)
        precondition(snapshot.prices["*"] == [0.3,1.2,0.006,0] && snapshot.aliases["*"] == nil && report.sum.unknown == 0)
        precondition(store.countStyle == .english)
        precondition(CountStyle.english.tokens(1_000) == "1K")
        precondition(CountStyle.english.tokens(1_000_000) == "1M")
        precondition(CountStyle.english.tokens(1_000_000_000) == "1B")
        precondition(CountStyle.chinese.tokens(9999) == 9999.formatted())
        precondition(CountStyle.chinese.tokens(10_000) == "1万")
        precondition(CountStyle.chinese.tokens(99_999_999) == "1亿")
        precondition(CountStyle.chinese.tokens(100_000_000) == "1亿")
        precondition(CountStyle.chinese.records(120_000) == "12万")
        store.countStyle = .chinese
        precondition(Store(fx: fx, automatic: false, defaults: defaults).countStyle == .chinese)
        precondition(store.zoneID == "Asia/Shanghai")
        let before = ISO8601DateFormatter().date(from:"2026-12-28T15:59:59Z")!
        precondition(dayKey(before,calendar:store.calendar) == "2026-12-28")
        precondition(dayKey(before.addingTimeInterval(1),calendar:store.calendar) == "2026-12-29")
        precondition(store.menuText == store.countStyle.tokens(store.today))
        store.showCost = true
        let today = Report(rows:snapshot.rows,prices:store.rates,days:1,calendar:store.calendar)
        precondition(store.menuText == fx.money(today.sum.cost))
        precondition(Store(fx:fx,automatic:false,defaults:defaults).showCost)
        fx.yuan = true
        precondition(store.menuText == fx.money(today.sum.cost))
        fx.yuan = false
        let original = store.overrides
        let visible: Set<String> = ["claude","codex","agy"]
        let hidden = store.agentOrder[2]
        store.agent = "codex"
        store.moveAgent("agy", to: 0, within: visible)
        precondition(store.ordered(visible) == ["agy","claude","codex"])
        precondition(store.agent == "codex" && store.agentOrder[2] == hidden)
        let relaunched = Store(fx: fx, automatic: false, defaults: defaults)
        precondition(relaunched.agentOrder == store.agentOrder)
        store.moveAgent("agy", to: 2, within: visible)
        precondition(store.ordered(visible) == ["claude","codex","agy"])
        precondition(AgentPicker.destination(from: 1, offset: 200, pitch: 40, count: 3) == 2)
        precondition(AgentPicker.destination(from: 1, offset: -200, pitch: 40, count: 3) == 0)
        precondition(AgentPicker.destination(from: 1, offset: 12, pitch: 40, count: 3) == 1)
        // Cross a boundary, jitter, then reverse direction.
        var slot = 2
        for (offset, expected) in [(25,3),(19,3),(15,2),(-65,0),(150,5),(0,2)] {
            slot = AgentPicker.destination(from: 2, offset: CGFloat(offset), pitch: 40, count: 6, previous: slot)
            precondition(slot == expected)
        }
        for count in 1...11 {
            for start in 0..<count {
                for end in 0..<count {
                    var order = Array(0..<count)
                    order.remove(at: start)
                    order.insert(start, at: end)
                    for i in 0..<count {
                        precondition(order[AgentPicker.previewSlot(i, from: start, to: end)] == i)
                    }
                }
            }
        }
        store.resetOrder()
        precondition(store.agentOrder == AgentPicker.order)
        store.showAgents()
        let todayStr = dayKey(.now, calendar: store.calendar)
        let cacheFixture = try checkCacheMetrics(day: todayStr, calendar: store.calendar)
        let localRow = try JSONDecoder().decode(Entry.self, from: Data("[\"\(todayStr)\",\"claude\",\"claude-sonnet-4-6\",\"local123456\",1,1000,200,300,0,\"local\"]".utf8))
        let remoteARow = try JSONDecoder().decode(Entry.self, from: Data("[\"\(todayStr)\",\"claude\",\"claude-sonnet-4-6\",\"remA1234567\",2,5000,1000,2000,0,\"remote-a\"]".utf8))
        let remoteBRow = try JSONDecoder().decode(Entry.self, from: Data("[\"2026-01-10\",\"codex\",\"gpt-5.6-luna\",\"remB1234567\",1,3000,500,0,0,\"remote-b\"]".utf8))
        let recent = Int(Date.now.timeIntervalSince1970) - 120
        let mockSources = [
            RemoteSource(id: "remote-a", name: "公司 GPU 机", kind: "ssh", enabled: true, autoSync: true,
                         lastSync: recent, lastError: "", records: 2, endpoint: "dev@gpu-box", hasToken: false,
                         port: 22, python: "python3", identity: "", lastAttempt: recent, syncStatus: "success"),
            RemoteSource(id: "remote-b", name: "阿里云开发机", kind: "http", enabled: true, autoSync: false,
                         lastSync: recent - 90000, lastError: "连接超时", records: 1, endpoint: "https://example.com/v1/usage",
                         hasToken: true, port: 22, python: "python3", identity: "", lastAttempt: recent, syncStatus: "failed")
        ]
        let multiNames = ["remote-a": "公司 GPU 机", "remote-b": "阿里云开发机"]
        let multiRows = [localRow, remoteARow, remoteBRow]
        for days in [1,7,30,0] {
            let all = Report(rows: multiRows, days: days, sourceNames: multiNames, calendar: store.calendar)
            let local = Report(rows: multiRows, days: days, source: "local", sourceNames: multiNames, calendar: store.calendar)
            let ra = Report(rows: multiRows, days: days, source: "remote-a", sourceNames: multiNames, calendar: store.calendar)
            let rb = Report(rows: multiRows, days: days, source: "remote-b", sourceNames: multiNames, calendar: store.calendar)
            precondition(all.remoteTokens == ra.sum.tokens + rb.sum.tokens)
            precondition(all.sum.tokens == local.sum.tokens + all.remoteTokens)
            precondition(all.sourceTokens["remote-a", default: 0] == ra.sum.tokens)
            precondition(all.sourceTokens["remote-b", default: 0] == rb.sum.tokens)
        }
        let sessionReport = Report(rows: multiRows, days: 0, group: 2, sourceNames: multiNames, calendar: store.calendar)
        precondition(sessionReport.groups.keys.contains("remote-a\tclaude\tremA123456"))
        precondition(sessionReport.groups.keys.contains("remote-b\tcodex\tremB123456"))
        precondition(sessionReport.groups.keys.contains("claude\tlocal12345"))
        let onlyRemoteB = Report(rows: multiRows, days: 7, source: "remote-b", sourceNames: multiNames, calendar: store.calendar)
        precondition(onlyRemoteB.sum.tokens == 0 && onlyRemoteB.lastSourceDay["remote-b"] == "2026-01-10")
        store.snapshot = Snapshot(rows:[sample], prices:["*":[0.3,1.2,0.006,0]], warnings:[],
                                  aliases:["demo-high":"demo", "demo-low":"demo"], detected:[])
        store.overrides = ["demo":[2,3,4,5],"demo-low":[4,5,6,7]]
        precondition(store.rates["demo-high"] == [2,3,4,5] && store.rates["demo-low"] == [4,5,6,7])
        precondition(store.rates["*"] == [0.3,1.2,0.006,0])
        store.save("*", [4,3,2,1])
        precondition(Store(fx:fx, automatic:false, defaults:defaults).rates["*"] == [4,3,2,1])
        store.save("*", nil)
        precondition(store.rates["*"] == [0.3,1.2,0.006,0])
        // canonicalModels override priority, explicit zero custom rate, and fallbackTokens/fallbackCost.
        let variantEntry = try JSONDecoder().decode(Entry.self, from: Data(#"["2025-01-01","codex","var-high","s",1,1000000,0,0,0]"#.utf8))
        let unpricedEntry = try JSONDecoder().decode(Entry.self, from: Data(#"["2025-01-01","codex","unpriced-high","s",1,1000000,0,0,0]"#.utf8))
        let canonReport = Report(rows: [variantEntry, unpricedEntry],
                                 prices: ["var-high": [9, 9, 9, 9], "*": [0.5, 0, 0, 0]],
                                 overrides: ["var": [2, 0, 0, 0]],
                                 canonicalModels: ["var-high": "var", "unpriced-high": "unpriced"])
        precondition(abs(canonReport.sum.cost - 2.5) < 1e-12)
        precondition(canonReport.sum.fallbackTokens == 1000000 && abs(canonReport.sum.fallbackCost - 0.5) < 1e-12)
        precondition(canonReport.fallbackModels == ["unpriced-high"])
        let zeroCustom = resolveRate(for: "var-high", prices: ["var-high": [9,9,9,9], "*": [1,1,1,1]], overrides: ["var-high": [0,0,0,0]])
        precondition(zeroCustom.source == .custom && zeroCustom.rate == [0,0,0,0])
        let zeroCostReport = Report(rows: [unpricedEntry], prices: ["*": [0, 0, 0, 0]])
        precondition(zeroCostReport.sum.cost == 0 && zeroCostReport.sum.fallbackTokens == 1000000)
        // CDX-05: Store.report must use snapshot.aliases for pricing and projectAliases for project titles.
        let aliasPid = "0123456789abcdef"
        let aliasEntry = try JSONDecoder().decode(Entry.self, from: Data("[\"2025-01-01\",\"gemini\",\"gemini-3-pro\",\"s\",1,1000000,0,0,0,\"local\",false,\"\(aliasPid)\"]".utf8))
        let aliasSnap = Snapshot(
            rows: [aliasEntry],
            prices: ["gemini-3-pro": [1, 1, 1, 1], "gemini-3-pro-preview": [2, 2, 2, 2], "*": [0.3, 1.2, 0.006, 0]],
            warnings: [],
            aliases: ["gemini-3-pro": "gemini-3-pro-preview"],
            detected: [],
            projects: [aliasPid: ProjectInfo(name: "Orig", kind: "git", code: "aaaa")]
        )
        let aliasStore = Store(fx: fx, automatic: false, defaults: defaults)
        aliasStore.snapshot = aliasSnap
        aliasStore.days = 0
        aliasStore.group = 3
        aliasStore.overrides = ["gemini-3-pro-preview": [5, 20, 0.5, 0]]
        aliasStore.setProjectAlias("我的项目", for: aliasPid)
        precondition(aliasStore.priceResolution(for: "gemini-3-pro").source == .inheritedCustom)
        let aliasReport = aliasStore.report
        precondition(abs(aliasReport.sum.cost - 5.0) < 1e-12)
        precondition(aliasReport.projectNames?[aliasPid] == "我的项目")
        // CDX-06: clampedAdd avoids signed 64-bit overflow trap.
        let hugeEntry = try JSONDecoder().decode(Entry.self, from: Data("[\"2025-01-01\",\"codex\",\"m\",\"s\",1,\(Int.max - 10),100,0,0]".utf8))
        var hugeTotal = Total()
        hugeTotal.add(hugeEntry, rate: nil)
        precondition(hugeTotal.tokens == Int.max)
        // AUD-12: subprocess timeout cancels hung script promptly.
        let slowProbe = path.deletingLastPathComponent().appendingPathComponent(UUID().uuidString + "-slow.py")
        defer { try? FileManager.default.removeItem(at: slowProbe) }
        try "import time; time.sleep(5)".write(to: slowProbe, atomically: true, encoding: .utf8)
        let started = ContinuousClock.now
        var didTimeout = false
        do {
            _ = try await Store.runRemote(at: slowProbe, args: [], timeout: .milliseconds(300))
        } catch {
            didTimeout = true
        }
        precondition(didTimeout && started.duration(to: .now) < .seconds(2))
        store.snapshot = snapshot
        store.overrides = original
        defaults.removeObject(forKey:"rates")
        store.selectGroup(0)
        for agent in Set(snapshot.rows.map(\.app)) {
            store.agent = agent
            precondition(store.report.groups.keys.allSatisfy { $0 == agent })
        }
        store.showModels(for: "opencode")
        precondition(store.agent == "opencode" && store.group == 1)
        store.showAgents()
        precondition(store.group == 0 && store.agent.isEmpty)
        store.openPricing(missing: true)
        precondition(store.pricing && store.missingOnly)
        store.openPricing()
        precondition(!store.missingOnly)
        store.source = "local"
        precondition(store.days == 7)
        store.source = "remote-a"
        precondition(store.source == "remote-a")
        store.source = ""
        store.pricing = false
        let subset: Set<String> = ["codex","claude"]
        let expected = Report(rows: snapshot.rows.filter { subset.contains($0.app) }, prices: store.rates, days: 7, calendar: store.calendar)
        store.setAgents(subset)
        precondition(store.today == expected.today)
        precondition(store.report.sum.tokens == expected.sum.tokens && store.report.sum.cost == expected.sum.cost)
        precondition(store.report.daily.mapValues(\.tokens) == expected.daily.mapValues(\.tokens))
        precondition(store.report.groups.keys.sorted() == expected.groups.keys.sorted())
        store.source = "remote-a"
        precondition(store.visibleAgents.isSubset(of: subset))
        store.source = ""
        store.transparency = 0.7
        let saved = Store(fx: fx, automatic: false, defaults: defaults)
        precondition(!saved.automaticAgents && saved.included == subset && saved.transparency == 0.7)
        store.setAgents([])
        precondition(store.report.sum.tokens == 0 && store.today == 0)
        store.setAgents(nil)
        store.transparency = 0.56
        precondition(store.included == store.available)
        let slide = SlidePanel(store: store)
        let screen = NSRect(x: -1440, y: 0, width: 1440, height: 900)
        for x in [-1439, -700, -80] {
            slide.position(at: NSRect(x: x, y: 875, width: 80, height: 25), screenFrame: screen)
            if #available(macOS 26.0, *) {
                let glass = slide.contentView?.subviews.first?.subviews.first as? NSGlassEffectView
                precondition(glass?.style == .clear && glass?.contentView != nil && glass?.bounds.height == store.panelHeight)
                precondition(slide.appearance?.name == .aqua)
            }
            let compact = slide.frame
            precondition(compact.minX + 16 >= screen.minX && compact.maxX - 16 <= screen.maxX)
            precondition(compact.maxY == 875 && !store.fullHeight)
            store.expanded = true
            precondition(slide.frame.maxY == compact.maxY && slide.frame.height > compact.height)
            store.expanded = false
            precondition(slide.frame == compact)
            store.pricing = true
            precondition(slide.frame.maxY == compact.maxY && slide.frame.height > compact.height)
            store.pricing = false
        }
        store.updated = .now
        let previewSnap = Snapshot(rows: multiRows, prices: snapshot.prices, warnings: [], aliases: snapshot.aliases, detected: snapshot.detected, sources: mockSources)
        let panels = ["compact", "dashboard", "dark", "prices", "settings", "subset",
                      "projects", "projects-cost", "project-focus", "project-long", "project-unknown",
                      "projects-pinned", "project-manager", "remote", "remotes", "cache", "tools", "report"]
        for file in panels {
            let dark = file == "dark", pricing = file == "prices"
            store.snapshot = (file == "remote" || file == "remotes") ? previewSnap : snapshot
            store.countStyle = file == "compact" ? .english : .chinese
            fx.yuan = dark || pricing
            store.expanded = file != "compact"
            store.cacheDetails = file == "cache"
            if store.cacheDetails {
                store.snapshot = cacheFixture
                store.overrides = ["base": [3, 1, 0.3, 6]]
                store.days = 7
                store.selected = ""
                store.agent = ""
            }
            store.pricing = pricing
            store.exitProject()
            store.selectGroup(dark ? 1 : 0)
            store.source = file == "remote" ? "remote-a" : ""
            store.settings = file == "settings" || file == "remotes"
            if file == "subset" { store.setAgents(subset) } else { store.setAgents(nil) }
            store.sortByCost = file == "projects-cost"
            if file == "projects" || file == "projects-cost" {
                store.setAgents(nil)
                store.days = 0
                store.selectGroup(3)
                if !snapshot.rows.contains(where: { !$0.project.isEmpty }) { store.snapshot = fixture }
            }
            if file == "project-focus" || file == "project-long" {
                store.selectGroup(3)
                let report = store.report
                let id = report.ranking.first { !$0.isEmpty && (report.projectAgents[$0]?.count ?? 0) > 1 }
                    ?? report.ranking.first { !$0.isEmpty }!
                if file == "project-long" {
                    let code = projectCode(id, projects: store.snapshot.projects)
                    store.snapshot.projects[id] = ProjectInfo(name: String(repeating: "项目", count: 32), kind: "git", code: code)
                }
                store.focusProject(id)
            }
            if file == "project-unknown" { store.focusProject("") }
            if file == "projects-pinned" {
                store.snapshot = snapshot
                store.selectGroup(3)
                if store.report.projectCount < 3 { store.snapshot = fixture }
                let ids = store.report.ranking.filter { !$0.isEmpty }
                let main = ids.first { !(store.snapshot.projects[$0]?.name ?? "").isEmpty } ?? ids[0]
                let second = ids.last { $0 != main }!
                store.togglePinProject(second)
                store.togglePinProject(main)
                store.setProjectAlias("TokenBar 桌面端", for: main)
                store.setProjectAlias("云端工具箱", for: second)
                precondition(store.report.firstAfterPins != nil)
            }
            if file == "project-manager" { store.openProjectManager(editing: store.pinnedProjects.first) }
            if file == "report" {
                store.snapshot = fixture
                store.openReport()
            }
            precondition(store.panelHeight == (file == "compact" ? 427 : 686))
            // Offscreen rendering can capture AgentSettings before its onAppear navigation runs.
            let preview = Group {
                if file == "tools" {
                    ToolDirectory(snapshot: snapshot, showing: .constant(true)).padding(.horizontal, 18).padding(.vertical, 58)
                } else if file == "remotes" {
                    RemoteSettings(store: store, showing: .constant(true)).padding(.horizontal, 18).padding(.vertical, 58)
                } else {
                    Panel(store: store)
                }
            }
            let view = NSHostingView(rootView: preview.background(Color(nsColor:.windowBackgroundColor)))
            view.appearance = NSAppearance(named: dark ? .darkAqua : .aqua)
            view.frame = NSRect(x:0,y:0,width:564,height:store.panelHeight)
            view.layoutSubtreeIfNeeded()
            let bitmap=view.bitmapImageRepForCachingDisplay(in:view.bounds)!
            view.cacheDisplay(in:view.bounds,to:bitmap)
            try bitmap.representation(using:.png,properties:[:])!.write(to:path.deletingLastPathComponent().appendingPathComponent(file+".png"))
        }
        try await checkStatus(probe: probe, fx: fx)
        print("Project decoding, aggregation, ranking, aliases, pin order, navigation, status and privacy checks passed. Rendered \(panels.count) panels.")
    }
}

private extension Check {
    static func checkCacheMetrics(day: String, calendar: Calendar) throws -> Snapshot {
        let json = """
        {"prices":{"*":[2,1,1,1],"partial":[2,1,0.5,0]},"aliases":{"variant":"base"},"warnings":[],"detected":[],
         "sources":[{"id":"srv","name":"测试来源","kind":"snapshot","enabled":true,"auto_sync":false,
                     "last_sync":0,"last_error":"","records":1,"endpoint":"","has_token":false,"port":0,"python":"","identity":""}],
         "rows":[["\(day)","claude","variant","a",1,100,10,1000000,2000000,"local",false,"\(git)",1000000,2000000],
                 ["\(day)","claude","partial","b",1,100,10,1000000,1000000,"local",false,"",1000000,1000000],
                 ["\(day)","codex","unknown","c",1,100,10,1000000,0,"local",false,"",1000000,0],
                 ["\(day)","claude","variant","d",1,100,10,1000000,0,"srv",false,"",1000000,0],
                 ["\(day)","claude","variant","e",1,100,10,1000000,0]]}
        """
        let snap = try JSONDecoder().decode(Snapshot.self, from: Data(json.utf8))
        let rates = ["base": [3.0, 1, 0.3, 6]]
        let report = Report(rows: snap.rows, prices: snap.prices, days: 1, calendar: calendar,
                            modelAliases: snap.aliases, overrides: rates)
        let cache = report.cache
        precondition(cache.reads == 5_000_000 && cache.writes == 3_000_000)
        precondition(cache.pricedReads == 2_000_000 && cache.pricedWrites == 2_000_000)
        precondition(cache.unverified == 2_000_000 && cache.missing == 1_000_000 && cache.fallback == 1_000_000)
        precondition(cache.coverage == 0.5 && abs(cache.readDelta - 4.2) < 1e-10)
        precondition(cache.writeDelta == -6 && abs(cache.delta! + 1.8) < 1e-10)
        let scoped = Report(rows: snap.rows, selected: day, agent: "claude", source: "local", calendar: calendar,
                            projectScope: .project(git), modelAliases: snap.aliases, overrides: rates).cache
        precondition(scoped.coverage == 1 && abs(scoped.delta! + 3.3) < 1e-10)
        let zero = Report(rows: [snap.rows[0]], calendar: calendar, overrides: ["variant": [0,0,0,0]]).cache
        precondition(zero.delta == 0 && zero.coverage == 1)
        let missing = Report(rows: [snap.rows[0]], calendar: calendar).cache
        precondition(missing.coverage == 0 && missing.delta == nil && missing.missing == 3_000_000)
        let empty = Report(rows: snap.rows, included: [], calendar: calendar).cache
        precondition(empty.coverage == nil && empty.delta == nil)
        let hugeRow = try JSONDecoder().decode(Entry.self, from: Data("""
        ["\(day)","claude","m","",1,0,0,\(Int.max),\(Int.max),"local",false,"",\(Int.max),0]
        """.utf8))
        let huge = Report(rows: [hugeRow, hugeRow], calendar: calendar, overrides: ["m": [0,0,0,0]]).cache
        precondition(huge.reads == Int.max && huge.unverified == Int.max && huge.coverage == 0.5)
        return snap
    }

    @MainActor static func checkStatus(probe: URL, fx: Exchange) async throws {
        let path = probe.appendingPathExtension("json")
        let suite = "TokenBar.Status." + UUID().uuidString
        let defaults = UserDefaults(suiteName: suite)!
        defaults.set(try JSONEncoder().encode(["bad": [1.0], "negative": [-1,1,1,1], "free": [0,0,0,0]]), forKey: "rates")
        defer {
            defaults.removePersistentDomain(forName: suite)
            try? FileManager.default.removeItem(at: path)
        }
        let store = Store(fx: fx, automatic: false, defaults: defaults, script: probe, statusURL: path)
        precondition(store.overrides == ["free": [0,0,0,0]])
        store.setAgents(["codex"])
        precondition(!FileManager.default.fileExists(atPath: path.path))
        let json = """
        {"prices":{"*":[1,1,1,1]},"aliases":{"variant":"base"},"warnings":[],"detected":[],
         "rows":[["2026-03-01","codex","variant","private",1,9000000,0,0,0],
                 ["2026-03-02","codex","variant","private",1,1000000,0,0,0,"local",false,"\(git)"],
                 ["2026-03-08","codex","variant","private",1,1000000,500000,100000,50000,"local",false,"\(git)"],
                 ["2026-03-08","claude","other","private",1,7,0,0,0],
                 ["2026-03-08","codex","variant","private",1,100000,0,0,0,"private-remote"],
                 ["2026-03-09","codex","variant","private",1,9000000,0,0,0]]}
        """
        try "print('''\(json)''')".write(to: probe, atomically: true, encoding: .utf8)
        await store.refresh(allowAutoRemoteSync: false)
        func read() throws -> [String: Any] {
            let bytes = try Data(contentsOf: path)
            let attributes = try FileManager.default.attributesOfItem(atPath: path.path)
            precondition((attributes[.posixPermissions] as? NSNumber)?.intValue == 0o600)
            precondition(!String(decoding: bytes, as: UTF8.self).contains("private"))
            let record = try JSONSerialization.jsonObject(with: bytes) as! [String: Any]
            precondition(Set(record.keys) == ["version", "date", "timezone", "updated_at", "today_tokens",
                                              "week_tokens", "today_cost_usd", "week_cost_usd"])
            return record
        }
        let initial = try read()
        precondition(initial["timezone"] as? String == "Asia/Shanghai")
        store.updated = ISO8601DateFormatter().date(from: "2026-03-08T15:30:00Z")!
        store.source = "local"
        store.selected = "2026-03-01"
        store.agent = "claude"
        store.save("base", [2, 4, 1, 6])
        let local = try read()
        precondition(local["date"] as? String == "2026-03-08" && local["updated_at"] as? String == "2026-03-08T15:30:00Z")
        precondition(local["today_tokens"] as? Int == 1_650_000 && local["week_tokens"] as? Int == 2_650_000)
        precondition(abs((local["today_cost_usd"] as! Double) - 4.4) < 1e-9)
        precondition(abs((local["week_cost_usd"] as! Double) - 6.4) < 1e-9)
        store.openReport()
        precondition(store.shareReport!.markdown(includeCost: true).contains("USD 6.4000"))
        store.source = ""
        let all = try read()
        precondition(all["today_tokens"] as? Int == 1_750_000)
        checkDigest(store)
        store.setAgents([])
        let empty = try read()
        precondition(empty["week_tokens"] as? Int == 0 && empty["updated_at"] as? String == "2026-03-08T15:30:00Z")
        store.updated = ISO8601DateFormatter().date(from: "2026-03-08T16:00:00Z")!
        store.setAgents(nil)
        let monday = try read()
        precondition(monday["week_tokens"] as? Int == 9_000_000 && monday["today_tokens"] as? Int == 9_000_000)
        let saved = try Data(contentsOf: path)
        try "raise SystemExit(1)".write(to: probe, atomically: true, encoding: .utf8)
        await store.refresh(allowAutoRemoteSync: false)
        let afterFailure = try Data(contentsOf: path)
        precondition(!store.error.isEmpty && saved == afterFailure)
    }

    @MainActor static func checkDigest(_ store: Store) {
        store.snapshot.projects[git] = ProjectInfo(name: "private", kind: "git", code: "private")
        store.setProjectAlias("演示项目", for: git)
        store.snapshot.sources = [
            RemoteSource(id: "private-remote", name: "开发机", kind: "ssh", enabled: true, autoSync: false,
                         lastSync: 0, lastError: "private", records: 1, endpoint: "dev@private",
                         hasToken: false, port: 22, python: "python3", identity: "/private")
        ]
        store.focusProject(git)
        store.openReport()
        let digest = store.shareReport!
        let expected = """
        # AI 用量周报

        2026-03-02 至 2026-03-08（Asia/Shanghai）

        - 总用量 · 2,750,000 Token
        - 活跃天数 · 2 天
        - 涉及项目 · 1 个

        ## 项目分布

        - 项目 A · 2,650,000 Token
        - 未归类 · 100,000 Token

        ## 来源分布

        - 来源 A · 2,650,000 Token
        - 来源 B · 100,000 Token
        """
        precondition(digest.markdown() == expected)
        let pasteboard = NSPasteboard.withUniqueName()
        defer { pasteboard.releaseGlobally() }
        precondition(ReportPreview.copy(digest.markdown(), to: pasteboard))
        precondition(pasteboard.string(forType: .string) == expected)
        let named = digest.markdown(anonymousProjects: false, anonymousSources: false, includeCost: true)
        precondition(named.contains("演示项目") && named.contains("开发机") && named.contains("USD 6.6000"))
        precondition(!named.contains("private") && !named.contains("variant") && !named.contains(git))
        precondition(!digest.markdown(anonymousSources: false).contains("演示项目"))
        precondition(!digest.markdown(anonymousProjects: false).contains("开发机"))
        for unsafe in ["/private/path", "https://private/?q=1", "abcdef0123456789", "[private](x)",
                       "0123-4567-89ab-cdef", "0123 4567 89ab cdef", "PRIVATE", "PRIVATE-REMOTE"] {
            store.setProjectAlias(unsafe, for: git)
            store.snapshot.sources[0] = RemoteSource(id: "private-remote", name: unsafe, kind: "http",
                enabled: true, autoSync: false, lastSync: 0, lastError: "", records: 1,
                endpoint: "https://private", hasToken: false, port: 0, python: "", identity: "")
            store.openReport()
            precondition(store.shareReport!.markdown(anonymousProjects: false) == expected)
            precondition(!store.shareReport!.markdown(anonymousSources: false).contains(unsafe))
        }
        store.snapshot.sources[0] = RemoteSource(id: "private-remote", name: "private", kind: "ssh",
            enabled: true, autoSync: false, lastSync: 0, lastError: "", records: 1,
            endpoint: "dev@private", hasToken: false, port: 22, python: "", identity: "")
        store.openReport()
        precondition(!store.shareReport!.markdown(anonymousSources: false).contains("private"))
        store.openReport(.lastWeek)
        precondition(store.shareReport!.markdown().contains("2026-02-23 至 2026-03-01"))
        store.openReport(.thisMonth)
        precondition(store.shareReport!.markdown().contains("11,750,000 Token"))
        store.openReport(.lastMonth)
        precondition(store.shareReport!.isEmpty && store.shareReport!.markdown().contains("2026-02-01 至 2026-02-28"))
        store.snapshot.today = "2024-03-01"
        store.openReport(.lastMonth)
        precondition(store.shareReport!.markdown().contains("2024-02-01 至 2024-02-29"))
        store.snapshot.today = "2026-01-01"
        store.openReport()
        precondition(store.shareReport!.markdown().contains("2025-12-29 至 2026-01-01"))
        store.snapshot.today = nil
        precondition(digest.markdown() == expected)
        store.shareReport = nil
    }

    static func checkRemoteHealth() throws {
        let json = """
        {"today":"2026-06-02","prices":{},"warnings":[],"aliases":{},"detected":[],
         "rows":[["2026-06-02","claude","m","",1,10,2,3,4,"a"],
                 ["2026-06-02","ext","m","",1,5,0,0,0,"a"],
                 ["2026-06-01","claude","m","",1,90,0,0,0,"a"],
                 ["2026-06-02","claude","m","",1,99,0,0,0,"local"],
                 ["2026-06-02","codex","m","",1,9223372036854775807,1,0,0,"b"]],
         "sources":[{"id":"a","name":"A","kind":"http","enabled":true,"auto_sync":false,
                     "last_sync":100,"last_attempt":160,"sync_status":"partial","last_error":"warning",
                     "records":3,"endpoint":"","has_token":false,"port":0,"python":"","identity":""},
                    {"id":"b","name":"B","kind":"ssh","enabled":true,"auto_sync":true,
                     "last_sync":0,"last_error":"","records":0,"endpoint":"","has_token":false,
                     "port":22,"python":"python3","identity":""}]}
        """
        let sample = try JSONDecoder().decode(Snapshot.self, from: Data(json.utf8))
        let tokens = sample.remoteTodayTokens(calendar: reportingCalendar(TimeZone(identifier: "Asia/Shanghai")!))
        precondition(tokens == ["a": 24, "b": Int.max])
        let partial = sample.sources[0], legacy = sample.sources[1]
        precondition(partial.isOnlineSource && partial.lastSync == 100 && partial.lastAttempt == 160)
        precondition(partial.syncLabel(at: 86_499) == "局部异常" && partial.syncLabel(at: 86_500) == "局部异常 · 过期")
        precondition(legacy.isOnlineSource && legacy.lastAttempt == 0 && !legacy.hasUsageData)
        precondition(legacy.syncLabel(at: 100) == "尚未同步")
        func source(_ kind: String, enabled: Bool = true, error: String = "") -> RemoteSource {
            RemoteSource(id: "c", name: "C", kind: kind, enabled: enabled, autoSync: false,
                         lastSync: 100, lastError: error, records: 0, endpoint: "", hasToken: false,
                         port: 0, python: "", identity: "")
        }
        precondition(!source("ssh", enabled: false).isOnlineSource && !source("snapshot").isOnlineSource)
        precondition(source("ssh").hasUsageData && source("ssh").syncLabel(at: 101) == "成功")
        precondition(source("http", error: "timeout").syncLabel(at: 101) == "同步失败")
    }

    static let git = "aaaa110000000001", dir = "aaaa220000000002"
    static let other = "cccc000000000003", cloud = "dddd000000000004"
    static let unlabeled = "eeee000000000005"

    static func projectFixture() throws -> Snapshot {
        let today = dayKey(.now, calendar: reportingCalendar(TimeZone(identifier: "Asia/Shanghai")!))
        let json = """
        {
          "rows": [
            ["2025-01-01","codex","unit","",2,500,0,0,0],
            ["\(today)","claude","unit","",1,22,0,0,0,"gcp"],
            ["\(today)","codex","unit","",1,10,0,0,0,"local",true],
            ["\(today)","codex","unit","1234567890abc",1,100,0,0,0,"local",false,"\(git)"],
            ["\(today)","claude","premium","1234567890xyz",1,10,0,0,0,"local",true,"\(git)"],
            ["\(today)","claude","missing","",1,5,0,0,0,"local",false,"\(git)"],
            ["\(today)","claude","unit","",1,115,0,0,0,"local",false,"\(dir)"],
            ["\(today)","codex","max","",1,20,0,0,0,"local",false,"\(other)"],
            ["\(today)","claude","max","",1,20,0,0,0,"gcp",false,"\(cloud)"],
            ["\(today)","opencode","excluded","",1,13,0,0,0,"local",false,"\(unlabeled)"],
            ["\(today)","codex","unit","",1,2000,0,0,0,"local",false,"AAAA110000000001"]
          ],
          "projects": {
            "\(git)": {"name":"Demo","kind":"git","code":"aaaa11"},
            "\(dir)": {"name":"Demo","kind":"dir","code":"aaaa22"},
            "\(other)": {"kind":"future","code":"cccc00"},
            "\(cloud)": {"name":"Cloud","kind":"gcp"},
            "\(unlabeled)": {}
          },
          "prices":{"unit":[1,0,0,0],"premium":[10,0,0,0],"max":[50,0,0,0]},
          "warnings":[],"aliases":{},"detected":["codex","claude"]
        }
        """
        return try JSONDecoder().decode(Snapshot.self, from: Data(json.utf8))
    }

    static func checkTotals(_ byProject: Report, against overview: Total) {
        let totals = byProject.groups.values
        precondition(byProject.assignedTokens + byProject.unassignedTokens == overview.tokens)
        precondition(byProject.gitTokens + byProject.dirTokens == byProject.assignedTokens)
        precondition(totals.reduce(0) { $0 + $1.tokens } == overview.tokens)
        precondition(totals.reduce(0) { $0 + $1.unknown } == overview.unknown)
        let difference = abs(totals.reduce(0) { $0 + $1.cost } - overview.cost)
        precondition(difference <= 1e-8 + 1e-12 * max(1, abs(overview.cost)))
    }

    static func checkProjects(_ snapshot: Snapshot) throws {
        let rows = snapshot.rows, labels = snapshot.projects
        let empty = try JSONDecoder().decode(Snapshot.self, from: Data(#"{"rows":[],"projects":null,"prices":{},"aliases":{},"warnings":[],"detected":[]}"#.utf8))
        precondition(empty.projects.isEmpty)
        precondition(rows[0].source == "local" && !rows[0].longContext && rows[0].project.isEmpty)
        precondition(rows[1].source == "gcp" && !rows[1].longContext && rows[1].project.isEmpty)
        precondition(rows[2].source == "local" && rows[2].longContext && rows[2].project.isEmpty)
        precondition(rows[3].project == git && rows[4].longContext && rows[10].project.isEmpty)
        for invalid in ["", "1234", git + "0", git.uppercased(), "zzzz000000000000", "０123456789abcdef"] {
            precondition(normalizeProjectID(invalid).isEmpty)
        }
        precondition(labels[other]?.kind == "dir" && labels[unlabeled]?.code == "")
        precondition(projectDisplayName("", projects: labels) == "未归类")
        precondition(projectDisplayName(git, projects: labels) == "Demo · aaaa11")
        precondition(projectDisplayName(dir, projects: labels) == "Demo · aaaa22")
        precondition(projectDisplayName(cloud, projects: labels) == "Cloud")
        precondition(projectDisplayName(other, projects: labels) == "项目 · cccc00")
        precondition(projectDisplayName(unlabeled, projects: labels) == "项目 · eeee")
        precondition(projectDisplayName(git, projects: [:]) == "项目 · aaaa")

        let calendar = reportingCalendar(TimeZone(identifier: "Asia/Shanghai")!)
        let agents: Set<String> = ["codex", "claude"]
        let filtered = Report(rows: rows, prices: snapshot.prices, days: 1, agent: "claude", group: 1,
                              source: "local", included: agents, calendar: calendar, projectScope: .project(git), projects: labels)
        precondition(filtered.models["excluded"] == nil && filtered.models["max"] == 40)
        precondition(filtered.today == 2260 && filtered.currentDay.unknown == 5)
        precondition(filtered.sum.tokens == 15 && filtered.sum.unknown == 5 && abs(filtered.sum.cost - 0.0001) < 1e-12)
        precondition(filtered.daily.count == 1 && filtered.daily[rows[1].day]?.tokens == 15)
        precondition(filtered.lastSourceDay["gcp"] == nil && filtered.groups["premium"]?.tokens == 10)
        let history = Report(rows: rows, days: 1, selected: rows[0].day, calendar: calendar, projectScope: .unknown)
        precondition(history.sum.tokens == 500 && history.daily.count == 2 && history.unassignedTokens == 500)
        precondition(history.lastSourceDay["gcp"] == rows[1].day && history.sourceTokens["gcp", default: 0] == 0)
        let sessions = Report(rows: rows, group: 2, calendar: calendar, projectScope: .project(git))
        precondition(Set(sessions.ranking) == ["codex\t1234567890", "claude\t1234567890", "claude\t"])
        let all = Report(rows: rows, prices: snapshot.prices, group: 3, calendar: calendar, projects: labels)
        precondition(all.gitTokens == 115 && all.dirTokens == 168 && all.unassignedTokens == 2532)
        precondition(all.projectCount == 5 && all.gitProjectCount == 1 && all.dirProjectCount == 4)
        precondition(all.projectAgents[git] == ["codex": 100, "claude": 15] && all.remoteTokens == 42)
        precondition(all.ranking == [git, dir, other, cloud, unlabeled, ""])
        let cost = Report(rows: rows.reversed(), prices: snapshot.prices, group: 3, calendar: calendar,
                          sortByCost: true, projects: labels)
        precondition(cost.ranking == [other, cloud, git, dir, unlabeled, ""])
        let nearTie = Report(rows: [rows[3], rows[7]], prices: ["unit": [1,0,0,0], "max": [5.00000001,0,0,0]],
                             group: 3, calendar: calendar, sortByCost: true)
        precondition(nearTie.ranking == [git, other])

        for source in ["", "local", "gcp"] {
            for selected in ["", rows[0].day, rows[1].day, "1999-01-01"] {
                for agent in ["", "claude"] {
                    let overview = Report(rows: rows, prices: snapshot.prices, selected: selected, agent: agent,
                                          source: source, included: agents, calendar: calendar)
                    let byProject = Report(rows: rows, prices: snapshot.prices, selected: selected, agent: agent,
                                           group: 3, source: source, included: agents, calendar: calendar, projects: labels)
                    checkTotals(byProject, against: overview.sum)
                    for (key, value) in byProject.groups {
                        let focus = Report(rows: rows, prices: snapshot.prices, selected: selected, agent: agent,
                                           source: source, included: agents, calendar: calendar,
                                           projectScope: key.isEmpty ? .unknown : .project(key), projects: labels)
                        precondition(focus.sum.tokens == value.tokens && focus.sum.unknown == value.unknown)
                        precondition(focus.sum.cost == value.cost && focus.today == overview.today)
                        precondition(focus.currentDay.cost == overview.currentDay.cost && focus.models == overview.models)
                    }
                }
            }
        }
    }

    @MainActor static func checkProjectPreferences(_ fixture: Snapshot) throws {
        let suite = "TokenBar.ProjectPreferences." + UUID().uuidString
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        let fx = Exchange(defaults: defaults)
        func launch() -> Store { Store(fx: fx, automatic: false, defaults: defaults, script: nil) }
        let archive = "ff00000000000009", absent = "0000111122223333"
        let bidi = "\u{202A}\u{202B}\u{202C}\u{202D}\u{202E}\u{2066}\u{2067}\u{2068}\u{2069}\u{200E}\u{200F}\u{061C}"
        precondition(cleanProjectAlias("  开\n发\u{0}\t\(bidi)测试\r ") == "开发测试")
        precondition(cleanProjectAlias(" \t\(bidi)\u{0085} ") == "")
        let long = String(repeating: "👩‍💻", count: 64)
        precondition(cleanProjectAlias(" " + long + "超长") == long)
        let invalid = ["", "BAD", git.uppercased(), git + "0"]
        defaults.set(invalid + [dir, git, dir, absent, git], forKey: "pinnedProjects")
        var aliases = [archive: " Cloud\n", git: " \(bidi) ", dir: "\t前端\(bidi) "]
        for id in invalid { aliases[id] = "不可用" }
        defaults.set(try JSONEncoder().encode(aliases), forKey: "projectAliases")
        let store = launch()
        store.nowProvider = { AnnualWindow.closeAt }
        store.recomputeAnnualBanner()
        store.snapshot = fixture
        store.days = 0
        precondition(store.pinnedProjects == [dir, git, absent])
        precondition(store.projectAliases == [dir: "前端", archive: "Cloud"])
        for id in invalid {
            store.togglePinProject(id)
            store.setProjectAlias("测试", for: id)
            precondition(!store.isProjectPinned(id) && store.projectAliases[id] == nil)
        }
        func title(_ pid: String) -> String {
            projectDisplayName(pid, projects: fixture.projects, aliases: store.projectAliases)
        }
        precondition(title("") == "未归类" && title(dir) == "前端" && title(git) == "Demo")
        precondition(title(archive) == "Cloud · ff00" && title(cloud) == "Cloud · dddd")
        store.setProjectAlias(" Demo\n", for: other)
        precondition(title(git) == "Demo · aaaa11" && title(other) == "Demo · cccc00")
        store.setProjectAlias("  \(bidi)", for: other)
        precondition(title(other) == "项目 · cccc00" && store.projectAliases[other] == nil)
        store.setProjectAlias("", for: dir)
        precondition(title(dir) == "Demo · aaaa22" && title(git) == "Demo · aaaa11")
        store.setProjectAlias("  主\t项目 ", for: git)
        precondition(store.report.projectNames?[git] == "主项目" && store.report.projectNames?[dir] == "Demo")
        let titles = ProjectNames(projects: fixture.projects, aliases: store.projectAliases)
        precondition(titles.matching(store.allProjectIDs, query: " 主项 ") == [git])
        precondition(titles.matching(store.allProjectIDs, query: "dEmO") == [dir, git])
        precondition(titles.matching(store.allProjectIDs, query: "AAAA11") == [git])
        precondition(titles.matching(store.allProjectIDs, query: "不存在").isEmpty)
        precondition(store.projectTotals[git] == 115 && store.projectTotals[""] == nil)
        precondition(Set(store.allProjectIDs) == Set(fixture.projects.keys).union([archive, absent]))
        precondition(store.allProjectIDs.prefix(3) == [dir, git, absent])
        let overview = Report(rows: fixture.rows, prices: fixture.prices, calendar: store.calendar).sum
        store.togglePinProject(unlabeled)
        precondition(store.pinnedProjects == [unlabeled, dir, git, absent])
        store.movePinnedProject(unlabeled, by: -1)
        store.movePinnedProject(absent, by: 1)
        store.movePinnedProject(git, by: Int.max)
        store.movePinnedProject(other, by: -1)
        precondition(store.pinnedProjects == [unlabeled, dir, git, absent])
        store.movePinnedProject(git, by: -1)
        precondition(store.pinnedProjects == [unlabeled, git, dir, absent])
        store.movePinnedProject(git, by: 1)
        store.togglePinProject(git)
        let restored = launch()
        precondition(restored.pinnedProjects == [unlabeled, dir, absent])
        precondition(restored.projectAliases == [archive: "Cloud", git: "主项目"])
        for cost in [false, true] {
            store.sortByCost = cost
            let report = store.report
            let normal = cost ? [other, cloud, git] : [git, other, cloud]
            precondition(report.ranking == [unlabeled, dir] + normal + [""])
            precondition(report.firstAfterPins == normal.first && report.groups[absent] == nil)
            checkTotals(report, against: overview)
        }
        store.source = "local"
        store.setAgents(["codex"])
        precondition(store.report.firstAfterPins == nil && store.report.ranking == [other, git, ""])
        store.setAgents(["opencode"])
        precondition(store.report.ranking == [unlabeled] && store.report.firstAfterPins == nil)
        store.setAgents([])
        precondition(store.report.groups.isEmpty && store.report.sum.tokens == 0 && store.allProjectIDs.count == 7)
        store.setAgents(nil)
        store.source = ""
        store.clearPinnedProjects()
        store.clearProjectAliases()
        precondition(store.report.ranking == [other, cloud, git, dir, unlabeled, ""])
        precondition(store.allProjectIDs == [git, dir, cloud, other, unlabeled])
        store.snapshot.projects.removeValue(forKey: other)
        store.snapshot.projects[archive] = ProjectInfo(name: "Archive", kind: "dir", code: "ff00")
        precondition(store.allProjectIDs.contains(other) && store.allProjectIDs.last == archive)
        precondition(launch().pinnedProjects.isEmpty && launch().projectAliases.isEmpty)
        store.openProjectManager(editing: git)
        precondition(store.settings && store.managingProjects && store.editingProjectID == git && store.panelHeight == 686)
        store.closeProjectManager()
        precondition(store.settings && !store.managingProjects && store.editingProjectID == nil)
        store.openProjectManager(editing: "")
        precondition(store.editingProjectID == nil)
        store.openProjectManager(editing: dir)
        store.settings = false
        precondition(!store.managingProjects && store.editingProjectID == nil && store.panelHeight == 427)
    }

    @MainActor static func checkProjectStore(_ fixture: Snapshot, probe: URL) async throws {
        let suite = "TokenBar.ProjectTests." + UUID().uuidString
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        let fx = Exchange(defaults: defaults)
        await fx.refresh { Data(#"{"base":"USD","quote":"CNY","date":"2026-01-05","rate":7.1}"#.utf8) }
        let store = Store(fx: fx, automatic: false, defaults: defaults, script: probe)
        store.snapshot = fixture
        precondition(store.persistProjectLabels && store.group == 3)
        let menu = store.menuText
        store.days = 30
        store.selected = fixture.rows[1].day
        store.agent = "codex"
        store.focusProject(git)
        precondition(store.projectScope == .project(git) && store.group == 0 && store.agent == "codex")
        precondition(store.report.ranking == ["codex"] && store.menuText == menu)
        store.selectGroup(0)
        precondition(store.agent.isEmpty && Set(store.report.ranking) == ["codex", "claude"])
        store.showModels(for: "claude")
        precondition(store.group == 1 && store.agent == "claude" && store.projectScope == .project(git))
        precondition(store.menuText == menu && store.report.sum.tokens == 15)
        store.selectGroup(0)
        precondition(store.agent.isEmpty && store.group == 0 && store.projectScope == .project(git))
        store.selectGroup(3)
        precondition(store.projectScope == .all && store.agent == "codex" && store.group == 3)
        precondition(store.days == 30 && store.selected == fixture.rows[1].day)
        store.focusProject("")
        precondition(store.projectScope == .unknown && store.report.sum.tokens == 2010)
        store.showModels(for: "claude")
        store.exitProject()
        precondition(store.agent == "codex" && store.group == 3 && store.projectScope == .all)
        store.focusProject(git)
        store.selected = "1999-01-01"
        for source in ["local", ""] {
            store.source = source
            precondition(store.projectScope == .project(git) && store.selected == "1999-01-01")
            precondition(store.report.sum.tokens == 0 && store.agent == "codex")
        }
        store.setAgents(["claude"])
        precondition(store.agent.isEmpty && store.projectScope == .project(git))
        store.exitProject()
        precondition(store.agent.isEmpty)
        store.focusProject(git)
        store.setAgents(["opencode"])
        precondition(store.projectScope == .all && store.group == 3)
        store.focusProject("")
        store.setAgents([])
        precondition(store.projectScope == .unknown && store.report.groups.isEmpty)
        store.setAgents(nil)
        store.exitProject()
        store.focusProject(cloud)
        store.source = "local"
        precondition(store.projectScope == .all && store.group == 3 && store.selected == "1999-01-01")
        store.agent = "codex"
        store.focusProject(git)
        store.source = "gcp"
        precondition(store.projectScope == .all && store.group == 3 && store.days == 30 && store.selected == "1999-01-01")
        precondition(store.agent.isEmpty && store.today == 42)
        store.source = ""
        precondition(store.days == 30 && store.group == 3 && store.selected == "1999-01-01")
        precondition(store.projectScope == .all && store.agent.isEmpty)
        store.focusProject(git)
        store.exitProject()
        precondition(store.agent.isEmpty)

        // A stand-in collector echoes its actual command line and only emits synthetic rows.
        func writeProbe(name: String, code: String = "aaaa", present: Bool = true) throws {
            let program = """
            import json, sys
            rows = [["2025-01-01","codex","unit","",1,12,0,0,0,"local",False,"\(git)"]] if \(present ? "True" : "False") else []
            projects = {"\(git)":dict(name="\(name)",kind="git",code="\(code)")} if rows else {}
            print(json.dumps(dict(rows=rows,projects=projects,prices={},warnings=sys.argv[1:],aliases={},detected=[])))
            """
            try program.write(to: probe, atomically: true, encoding: .utf8)
        }
        func toggleLabels(_ enabled: Bool) async throws {
            let previous = store.updated
            store.persistProjectLabels = enabled
            precondition(defaults.bool(forKey: "persistProjectLabels") == enabled)
            let deadline = ContinuousClock.now + .seconds(5)
            while store.updated == previous && ContinuousClock.now < deadline {
                try await Task.sleep(for: .milliseconds(10))
            }
            precondition(store.updated != previous && !store.busy)
            precondition(store.snapshot.warnings == (enabled ? ["Asia/Shanghai"] : ["Asia/Shanghai", "--no-project-labels"]))
        }
        store.selected = "1999-01-01"
        store.focusProject(git)
        try writeProbe(name: "")
        try await toggleLabels(false)
        precondition(store.projectScope == .project(git) && store.snapshot.projects[git]?.name == "")
        try writeProbe(name: "Live")
        await store.refresh()
        try writeProbe(name: "", code: "aaaa11")
        await store.refresh()
        precondition(store.snapshot.projects[git]?.name == "Live" && store.snapshot.projects[git]?.code == "aaaa11")
        let relaunched = Store(fx: fx, automatic: false, defaults: defaults, script: probe)
        precondition(!relaunched.persistProjectLabels)
        await relaunched.refresh()
        precondition(relaunched.snapshot.projects[git]?.name == "")
        try await toggleLabels(true)
        precondition(store.snapshot.projects[git]?.name == "")
        try await toggleLabels(false)
        precondition(store.snapshot.projects[git]?.name == "")
        try writeProbe(name: "", present: false)
        await store.refresh()
        precondition(store.projectScope == .all && store.group == 3 && store.selected == "1999-01-01")
        // Verify -IB (dont_write_bytecode) for collect and runRemote, and activeSource reconciliation.
        let bcProbe = """
        import json, sys
        print(json.dumps(dict(rows=[],projects={},prices={"*":[0.3,1.2,0.006,0]},warnings=["B=" + str(sys.dont_write_bytecode)],aliases={},detected=[])))
        """
        try bcProbe.write(to: probe, atomically: true, encoding: .utf8)
        let bcSnap = try await Store.collect(at: probe, zone: TimeZone(identifier: "UTC")!)
        precondition(bcSnap.warnings == ["B=True"])
        let remoteBC = try await Store.runRemote(at: probe, args: ["list"])
        let remoteBCSnap = try JSONDecoder().decode(Snapshot.self, from: remoteBC)
        precondition(remoteBCSnap.warnings == ["B=True"])
        store.days = 14
        store.group = 0
        var fixtureWithRemote = fixture
        fixtureWithRemote.sources = [RemoteSource(id: "gcp", name: "GCP 历史", kind: "snapshot", enabled: true, autoSync: false, lastSync: 0, lastError: "", records: 2, endpoint: "", hasToken: false, port: 22, python: "python3", identity: "")]
        store.snapshot = fixtureWithRemote
        store.source = "gcp"
        precondition(store.source == "gcp" && store.days == 14)
        try writeProbe(name: "LocalOnly", code: "aaaa11", present: true)
        await store.refresh()
        precondition(store.activeSources.isEmpty && store.source == "" && store.days == 14 && store.group == 0)
        store.focusProject("")
        await store.refresh()
        precondition(store.projectScope == .unknown && store.report.sum.tokens == 0)
    }
}

private extension Check {
    @MainActor static func checkAnnualSummary(output: URL) throws {
        let calendar = reportingCalendar(TimeZone(identifier: "Asia/Shanghai")!)
        let iso = ISO8601DateFormatter()
        let start = iso.date(from: "2026-12-28T16:00:00Z")!
        let end = iso.date(from: "2027-01-07T16:00:00Z")!
        let now = end.addingTimeInterval(-1)
        func window(_ date: Date, _ today: String? = nil) -> AnnualWindow? {
            AnnualWindow.active(now: date, snapshotToday: today, calendar: calendar)
        }
        precondition(AnnualWindow.nextBoundary(after: start.addingTimeInterval(-1)) == start)
        precondition(AnnualWindow.nextBoundary(after: start) == end && AnnualWindow.nextBoundary(after: end) == nil)
        precondition(window(start.addingTimeInterval(-1), "2026-12-30") == nil)
        precondition(window(end, "2027-01-07") == nil)
        let first = window(start, "2027-01-01")!
        precondition(first.daysLeft == 10 && first.endDay == "2026-12-29" && !first.isFinal)
        let west = reportingCalendar(TimeZone(identifier: "America/Los_Angeles")!)
        precondition(AnnualWindow.active(now: start, calendar: west)?.endDay == "2026-12-28")
        precondition(window(now, "2026-12-30")?.endDay == "2026-12-30")
        precondition(window(start, "invalid")?.endDay == "2026-12-29")
        precondition(window(iso.date(from: "2026-12-31T16:00:00Z")!)!.isFinal)
        let final = window(now, "2027-01-07")!
        precondition(final.daysLeft == 1 && final.closesAt == end && final.endDay == "2026-12-31" && final.isFinal)
        precondition(AnnualWindow.weekdayIndex(for: "2026-01-01") == 3)
        precondition(AnnualWindow.parseDay("2026-02-29") == nil)
        for frame in [NSRect(x: -1366, y: -120, width: 1366, height: 728),
                      NSRect(x: 150, y: 90, width: 683, height: 384),
                      NSRect(x: 0, y: 0, width: 1440, height: 900)] {
            let rect = AnnualSummaryWindowController.windowRect(for: frame)
            precondition(frame.contains(rect) && rect.width <= 720 && rect.height <= 760)
            precondition(abs(rect.midX - frame.midX) <= 1 && abs(rect.midY - frame.midY) <= 1)
        }

        // Mirror Windows Smoke.CheckAnnual with one legacy row and one verified cache row.
        let rows = try JSONDecoder().decode([Entry].self, from: Data(#"""
        [
          ["2025-12-31","codex","gpt-5","before",1,999,0,0,0],
          ["2026-01-01","codex","gpt-5","private-session",1,60,20,20,0,"local",false,"aaaaaaaaaaaaaaaa",20,0],
          ["2026-01-02","codex","gpt-5","private-session",1,100,0,0,0,"srv-id",false,"bbbbbbbbbbbbbbbb"],
          ["2026-01-03","qoder","auto","credits",1,0,0,0,0],
          ["2026-02-29","codex","bad","bad",1,999,0,0,0],
          ["2026-04-02","claude","claude-sonnet-4-6","",2,10,10,0,0],
          ["2026-07-01","qoder","auto","q",1,5,5,0,0],
          ["2026-12-30","private-agent","private-model","private-session",1,700,150,50,0,"srv-id",false,"cccccccccccccccc"],
          ["2027-01-01","codex","future","after",1,999,0,0,0]
        ]
        """#.utf8))
        let source = RemoteSource(id: "srv-id", name: "Cloud Lab", kind: "ssh", enabled: true,
                                  autoSync: false, lastSync: 0, lastError: "", records: 2,
                                  endpoint: "login@secret-host:22", hasToken: false, port: 22, python: "", identity: "")
        let prices = ["*":[1.0, 1, 1, 1], "gpt-5":[2.0, 1, 0.5, 1]]
        let projects = ["aaaaaaaaaaaaaaaa":ProjectInfo(name:"本地项目", kind:"git", code:"aaaa"),
                        "bbbbbbbbbbbbbbbb":ProjectInfo(name:"secret-host", kind:"dir", code:"bbbb"),
                        "cccccccccccccccc":ProjectInfo(name:"云端项目", kind:"dir", code:"cccc")]
        let sample = Snapshot(rows: rows, prices: prices, warnings: [], aliases: [:], detected: ["qoder"],
                              projects: projects, sources: [source], today: "2027-01-07")
        let suite = "TokenBar.Annual." + UUID().uuidString
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        let store = Store(fx: Exchange(defaults: defaults), automatic: false, defaults: defaults, script: nil)
        store.nowProvider = { now }
        store.snapshot = sample
        store.source = source.id
        store.recomputeAnnualBanner()
        precondition(store.panelHeight == 487 && store.showCompactAnnualBanner)
        precondition(store.annualBannerTeaser?.tokens == 1000 && store.annualBannerTeaser?.activeDays == 2)
        store.expanded = true
        precondition(store.panelHeight == 686 && store.showExpandedAnnualPill)
        store.expanded = false
        let session = AnnualSession(store: store, window: final)
        precondition(session.selectedScope == source.id && session.summary.total.tokens == 1000)
        precondition(session.scopeOptions.map(\.id) == ["", "local", "srv-id"])
        precondition(session.summary.heaviestSession?.tokens == 900)
        let hidden = session.exportModel()
        precondition(hidden.scopeLabel == "来源 A" && hidden.costText == nil)
        precondition(hidden.topAgents.first?.label == "其他智能体" && hidden.topModels.first?.label == "其他模型")
        precondition(hidden.quarters.last?.agentName == "其他智能体")
        precondition(!hidden.markdown().contains("Cloud Lab") && !hidden.markdown().contains("云端项目"))
        session.anonymousSources = false
        session.anonymousProjects = false
        session.includeCost = true
        let shared = session.exportModel()
        precondition(shared.scopeLabel == "Cloud Lab" && shared.costText != nil)
        precondition(shared.markdown().contains("云端项目"))
        for item in ["private-", "login", "secret-host", "srv-id", "cccccccccccccccc"] {
            precondition(!shared.markdown().contains(item) && !hidden.markdown().contains(item))
        }
        for item in ["x/y", "C:\\test", "https://host", "192.0.2.1", "example.com", "ab-cd-ef-01-23", "**A**",
                     "a\nb", "a\u{202E}b", "[link]", "SERVER"] {
            precondition(AnnualSummary.safeName(item, reserved: ["server"]) == nil)
        }
        store.nowProvider = { end }
        store.recomputeAnnualBanner()
        precondition(store.panelHeight == 427 && store.annualBannerTeaser == nil)
        precondition(!session.selectScope("local", now: end))
        store.snapshot.projects.removeAll()
        store.overrides = ["gpt-5":[0,0,0,0]]
        store.countStyle = .chinese
        precondition(session.selectScope("local", now: now) && session.summary.total.tokens == 130)
        precondition(session.selectScope("", now: now))
        let summary = session.summary
        precondition(summary.total.tokens == 1130 && summary.total.requests == 6 && summary.activeDays == 5)
        precondition(summary.sessionCount == 4 && summary.heaviestSession?.tokens == 900)
        precondition(summary.peakMonth == 12 && summary.peakDay?.day == "2026-12-30")
        precondition(summary.longestStreak == 2 && summary.longestStreakEnd == "2026-01-02")
        precondition(summary.monthlyTokens.reduce(0,+) == 1130 && summary.weekdayTokens.reduce(0,+) == 1130)
        precondition(summary.quarters.map(\.tokens) == [200,20,10,900])
        precondition(summary.localTokens == 130 && summary.remoteTokens == 1000)
        precondition(summary.assignedTokens == 1100 && summary.unassignedTokens == 30 && summary.gitProjectCount == 1)
        precondition(summary.cache.pricedReads == 20 && summary.cache.unverified == 50)
        precondition(abs((summary.cache.delta ?? 0) - 0.00003) < 1e-10 && abs(summary.total.cost - 0.00128) < 1e-10)
        precondition(session.exportModel().shortTokensText == "1.13K")
        precondition(session.exportModel().topModels.contains { $0.label == "gpt-5" })
        let early = AnnualSummary(window: first, rows: rows, prices: prices, included: ["codex"])
        precondition(early.total.tokens == 200 && early.peakDay?.day == "2026-01-01")
        let empty = AnnualSummary(window: first, rows: rows, prices: prices, sourceScope: "missing")
        precondition(empty.isEmpty && empty.activeDays == 0 && empty.topAgents.isEmpty && empty.cache.delta == nil)
        session.anonymousProjects = true
        session.anonymousSources = true
        session.includeCost = false
        session.stepPage(-1)
        precondition(session.page == 0)
        for page in 0..<5 {
            precondition(session.page == page)
            let view = NSHostingView(rootView: AnnualSummaryView(session: session).background(Color.white))
            view.appearance = NSAppearance(named: .aqua)
            view.frame = NSRect(x: 0, y: 0, width: 720, height: 760)
            view.layoutSubtreeIfNeeded()
            let bitmap = view.bitmapImageRepForCachingDisplay(in: view.bounds)!
            view.cacheDisplay(in: view.bounds, to: bitmap)
            try bitmap.representation(using: .png, properties: [:])!.write(to: output.appendingPathComponent("annual-\(page+1).png"))
            session.stepPage(1)
        }
        precondition(session.page == 4)
        let poster = AnnualPosterCard(export: session.exportModel())
        let png = AnnualPosterRenderer.pngData(for: poster)!
        let bitmap = NSBitmapImageRep(data: png)!
        precondition(bitmap.pixelsWide == 960 && bitmap.pixelsHigh == 1200)
        try png.write(to: output.appendingPathComponent("annual-poster.png"), options: .atomic)

        // Verify duplicate unknown agents and private models merge into single public labels.
        let dupRows = try JSONDecoder().decode([Entry].self, from: Data(#"""
        [
          ["2026-05-01","unknown-a","priv-1","s1",1,500,0,0,0],
          ["2026-05-02","unknown-b","priv-2","s2",1,300,0,0,0],
          ["2026-05-03","codex","gpt-5","s3",1,200,0,0,0]
        ]
        """#.utf8))
        let dupSummary = AnnualSummary(window: final, rows: dupRows, prices: prices)
        let dupExport = dupSummary.exportModel()
        precondition(dupExport.topAgents.filter { $0.label == "其他智能体" }.count == 1)
        precondition(dupExport.topAgents.first { $0.label == "其他智能体" }?.tokens == 800)
        precondition(dupExport.topModels.filter { $0.label == "其他模型" }.count == 1)
        precondition(dupExport.topModels.first { $0.label == "其他模型" }?.tokens == 800)

        // Verify standalone window controller single-instance reuse and cutoff auto-close.
        var swipe = AnnualSwipeTracker()
        precondition(swipe.handle(deltaX: -20, deltaY: 0, phase: .began, momentumPhase: [], hasPreciseDeltas: true) == nil)
        precondition(swipe.handle(deltaX: -20, deltaY: 0, phase: .changed, momentumPhase: [], hasPreciseDeltas: true) == nil)
        precondition(swipe.isHorizontalLocked)
        precondition(swipe.handle(deltaX: -20, deltaY: 0, phase: .changed, momentumPhase: [], hasPreciseDeltas: true) == nil)
        precondition(swipe.handle(deltaX: -15, deltaY: 0, phase: .changed, momentumPhase: [], hasPreciseDeltas: true) == 1)
        precondition(swipe.handle(deltaX: -30, deltaY: 0, phase: .changed, momentumPhase: [], hasPreciseDeltas: true) == nil)
        precondition(swipe.handle(deltaX: -60, deltaY: 0, phase: [], momentumPhase: .changed, hasPreciseDeltas: true) == nil)
        precondition(swipe.handle(deltaX: 0, deltaY: 0, phase: .ended, momentumPhase: [], hasPreciseDeltas: true) == nil)
        precondition(!swipe.isHorizontalLocked)
        precondition(swipe.handle(deltaX: 0, deltaY: 0, phase: .began, momentumPhase: [], hasPreciseDeltas: true) == nil)
        precondition(swipe.handle(deltaX: 25, deltaY: 2, phase: .changed, momentumPhase: [], hasPreciseDeltas: true) == nil)
        precondition(swipe.handle(deltaX: 30, deltaY: -1, phase: .changed, momentumPhase: [], hasPreciseDeltas: true) == -1)
        precondition(swipe.handle(deltaX: 0, deltaY: 0, phase: .ended, momentumPhase: [], hasPreciseDeltas: true) == nil)
        precondition(swipe.handle(deltaX: -10, deltaY: -40, phase: .changed, momentumPhase: [], hasPreciseDeltas: true) == nil)
        precondition(!swipe.isHorizontalLocked)
        precondition(swipe.handle(deltaX: -60, deltaY: -10, phase: .changed, momentumPhase: [], hasPreciseDeltas: true) == nil)
        precondition(swipe.handle(deltaX: -60, deltaY: 0, phase: .changed, momentumPhase: [], hasPreciseDeltas: false) == nil)

        store.nowProvider = { now }
        store.source = ""
        store.snapshot = sample
        store.recomputeAnnualBanner()
        let controller = AnnualSummaryWindowController()
        controller.open(from: store, anchorScreen: nil)
        precondition(controller.isOpen)
        let openedSession = controller.session!
        controller.open(from: store, anchorScreen: nil)
        precondition(controller.session === openedSession)
        precondition(!controller.recheckEligibility(now: end) && !controller.isOpen && controller.session == nil)

        // Render active-window compact banner, expanded header pill, and heatmap strip states for visual QA.
        store.updated = now
        store.expanded = false
        precondition(store.panelHeight == 487 && store.showCompactAnnualBanner)
        let compactView = NSHostingView(rootView: Panel(store: store).background(Color(nsColor: .windowBackgroundColor)))
        compactView.appearance = NSAppearance(named: .aqua)
        compactView.frame = NSRect(x: 0, y: 0, width: 564, height: store.panelHeight)
        compactView.layoutSubtreeIfNeeded()
        let compactBmp = compactView.bitmapImageRepForCachingDisplay(in: compactView.bounds)!
        compactView.cacheDisplay(in: compactView.bounds, to: compactBmp)
        try compactBmp.representation(using: .png, properties: [:])!.write(to: output.appendingPathComponent("annual-compact-banner.png"))

        store.expanded = true
        precondition(store.panelHeight == 686 && store.showExpandedAnnualPill)
        let expandedView = NSHostingView(rootView: Panel(store: store).background(Color(nsColor: .windowBackgroundColor)))
        expandedView.appearance = NSAppearance(named: .aqua)
        expandedView.frame = NSRect(x: 0, y: 0, width: 564, height: store.panelHeight)
        expandedView.layoutSubtreeIfNeeded()
        let expandedBmp = expandedView.bitmapImageRepForCachingDisplay(in: expandedView.bounds)!
        expandedView.cacheDisplay(in: expandedView.bounds, to: expandedBmp)
        try expandedBmp.representation(using: .png, properties: [:])!.write(to: output.appendingPathComponent("annual-expanded-pill.png"))

        session.page = 0
        session.chartMode = 1
        let heatView = NSHostingView(rootView: AnnualSummaryView(session: session).background(Color.white))
        heatView.appearance = NSAppearance(named: .aqua)
        heatView.frame = NSRect(x: 0, y: 0, width: 720, height: 760)
        heatView.layoutSubtreeIfNeeded()
        let heatBmp = heatView.bitmapImageRepForCachingDisplay(in: heatView.bounds)!
        heatView.cacheDisplay(in: heatView.bounds, to: heatBmp)
        try heatBmp.representation(using: .png, properties: [:])!.write(to: output.appendingPathComponent("annual-1-heatmap.png"))
        session.chartMode = 0
    }
}
