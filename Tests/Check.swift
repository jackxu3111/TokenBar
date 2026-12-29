import SwiftUI
@main struct Check {
    @MainActor static func main() async throws {
        let data = FileHandle.standardInput.readDataToEndOfFile()
        let snapshot = try JSONDecoder().decode(Snapshot.self,from:data)
        let probe = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString + ".py")
        defer { try? FileManager.default.removeItem(at: probe) }
        try "import sys,json;print(json.dumps(dict(rows=[],prices={},warnings=[sys.argv[1]],aliases={},detected=[])))".write(to:probe,atomically:true,encoding:.utf8)
        for id in ["Asia/Shanghai","America/Los_Angeles","Asia/Kathmandu"] {
            let result = try await Store.collect(at:probe,zone:TimeZone(identifier:id)!)
            precondition(result.warnings == [id])
        }
        let report = Report(rows:snapshot.rows, prices:snapshot.prices, calendar: reportingCalendar(TimeZone(identifier:"Asia/Shanghai")!))
        precondition(report.sum.tokens == snapshot.rows.reduce(0) { $0 + $1.tokens.reduce(0,+) })
        precondition(report.groups.values.reduce(0) { $0+$1.tokens } == report.sum.tokens)
        print(report.sum.tokens,report.sum.requests,report.sum.money,report.sum.unknown,report.today)
        let sample = try JSONDecoder().decode(Entry.self, from: Data(#"["2025-01-01","opencode","foo","abc",1,1000000,1000000,1000000,1000000]"#.utf8))
        let base = Report(rows:[sample],prices:["*":[1,2,3,4]])
        precondition(base.sum.cost == 10 && base.sum.unknown == 0)
        precondition(Report(rows:[sample],prices:["*":[1,2,3,4],"foo":[1,1,1,1]]).sum.cost == 4)
        precondition(Report(rows:[sample],agent:"codex").sum.tokens == 0)
        precondition(Report(rows:[sample],selected:"2025-01-02").sum.tokens == 0)
        let _ = NSApplication.shared
        precondition(MenuController.instancesRespond(to: #selector(NSResponder.mouseEntered(with:))))
        precondition(MenuController.instancesRespond(to: #selector(NSResponder.mouseExited(with:))))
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
        store.snapshot = snapshot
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
        let localRow = try JSONDecoder().decode(Entry.self, from: Data("[\"\(todayStr)\",\"claude\",\"claude-sonnet-4-6\",\"local123456\",1,1000,200,300,0,\"local\"]".utf8))
        let remoteARow = try JSONDecoder().decode(Entry.self, from: Data("[\"\(todayStr)\",\"claude\",\"claude-sonnet-4-6\",\"remA1234567\",2,5000,1000,2000,0,\"remote-a\"]".utf8))
        let remoteBRow = try JSONDecoder().decode(Entry.self, from: Data("[\"2026-01-10\",\"codex\",\"gpt-5.6-luna\",\"remB1234567\",1,3000,500,0,0,\"remote-b\"]".utf8))
        let mockSources = [
            RemoteSource(id: "remote-a", name: "公司 GPU 机", kind: "ssh", enabled: true, autoSync: true, lastSync: 1767000000, lastError: "", records: 2, endpoint: "dev@gpu-box", hasToken: false, port: 22, python: "python3", identity: ""),
            RemoteSource(id: "remote-b", name: "阿里云开发机", kind: "http", enabled: true, autoSync: false, lastSync: 1766900000, lastError: "连接超时", records: 1, endpoint: "https://example.com/v1/usage", hasToken: true, port: 22, python: "python3", identity: "")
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
        precondition(sessionReport.groups.keys.contains("公司 GPU 机 · Claude Code · remA123456"))
        precondition(sessionReport.groups.keys.contains("阿里云开发机 · Codex · remB123456"))
        precondition(sessionReport.groups.keys.contains("Claude Code · local12345"))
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
        store.snapshot = snapshot
        store.overrides = original
        defaults.removeObject(forKey:"rates")
        for agent in Set(snapshot.rows.map(\.app)) {
            store.agent = agent
            precondition(store.report.groups.keys.allSatisfy { $0 == (names[agent] ?? agent) })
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
        let path = URL(fileURLWithPath:CommandLine.arguments[1])
        for (file, dark, pricing) in [("compact",false,false),("dashboard",false,false),("dark",true,false),("prices",false,true),("remote",false,false),("settings",false,false),("remotes",false,false),("subset",false,false)] {
            store.snapshot = (file == "remote" || file == "remotes") ? previewSnap : snapshot
            store.countStyle = file == "compact" ? .english : .chinese
            fx.yuan = dark || pricing
            store.expanded = file != "compact"
            store.pricing = pricing
            store.group = dark ? 1 : 0
            store.source = file == "remote" ? "remote-a" : ""
            store.openRemoteSettings = file == "remotes"
            store.settings = file == "settings" || file == "remotes"
            if file == "subset" { store.setAgents(subset) } else { store.setAgents(nil) }
            let view = NSHostingView(rootView: Panel(store:store).background(Color(nsColor:.windowBackgroundColor)))
            view.appearance = NSAppearance(named: dark ? .darkAqua : .aqua)
            view.frame = NSRect(x:0,y:0,width:564,height:store.panelHeight)
            view.layoutSubtreeIfNeeded()
            let bitmap=view.bitmapImageRepForCachingDisplay(in:view.bounds)!
            view.cacheDisplay(in:view.bounds,to:bitmap)
            try bitmap.representation(using:.png,properties:[:])!.write(to:path.deletingLastPathComponent().appendingPathComponent(file+".png"))
        }
    }
}
