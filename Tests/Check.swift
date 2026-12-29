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
        let long = try JSONDecoder().decode(Entry.self, from: Data(#"["2025-01-01","opencode","muse-ember","abc",1,1000000,0,0,0,"local",true]"#.utf8))
        let tier = Report(rows:[long], prices:["muse-ember":[1,0,0,0]])
        precondition(tier.sum.cost == 3 && tier.sum.tokens == 1000000)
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
        precondition(snapshot.aliases["*"] == "deepseek-v4-flash" && report.sum.unknown == 0)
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
        for days in [1,7,30,0] {
            let all = Report(rows: snapshot.rows, days: days)
            let local = Report(rows: snapshot.rows, days: days, source: "local")
            let cloud = Report(rows: snapshot.rows, days: days, source: "gcp")
            precondition(all.gcpTokens == cloud.sum.tokens && local.gcpTokens == 0)
            precondition(all.sum.tokens == local.sum.tokens + cloud.sum.tokens)
        }
        if let cloud = snapshot.rows.first(where: { $0.source == "gcp" }) {
            store.selected = cloud.day
            store.agent = cloud.app
            let combined = store.report
            store.source = "local"
            precondition(store.agent == cloud.app && store.selected == cloud.day)
            precondition(combined.sum.tokens - store.report.sum.tokens == combined.gcpTokens)
            store.source = ""
            store.selected = ""
            store.showAgents()
        }
        store.overrides = ["deepseek-v4-flash":[1,2,3,4]]
        precondition(store.rates["*"] == [1,2,3,4])
        store.overrides["*"] = [4,3,2,1]
        precondition(store.rates["*"] == [4,3,2,1])
        store.overrides = ["claude-opus-5-5":[2,3,4,5],"smart":[4,5,6,7]]
        precondition(store.rates["smart:high"] == [2,3,4,5] && store.rates["smart"] == [4,5,6,7])
        store.overrides = ["deepseek-v4-pro":[1,2,3,4], "gpt-5.6-luna":[5,6,7,8]]
        precondition(store.rates["big-pickle"] == [1,2,3,4])
        precondition(store.rates["codex-auto-review"] == [5,6,7,8])
        store.overrides = original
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
        let local = store.report.daily.values.reduce(0) { $0 + $1.tokens }
        store.source = "gcp"
        precondition(store.days == 0 && local + store.report.sum.tokens == report.sum.tokens)
        store.source = ""
        precondition(store.days == 7)
        store.pricing = false
        let subset: Set<String> = ["codex","claude"]
        let expected = Report(rows: snapshot.rows.filter { subset.contains($0.app) }, prices: store.rates, days: 7, calendar: store.calendar)
        store.setAgents(subset)
        precondition(store.today == expected.today)
        precondition(store.report.sum.tokens == expected.sum.tokens && store.report.sum.cost == expected.sum.cost)
        precondition(store.report.daily.mapValues(\.tokens) == expected.daily.mapValues(\.tokens))
        precondition(store.report.groups.keys.sorted() == expected.groups.keys.sorted())
        store.source = "gcp"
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
        let path = URL(fileURLWithPath:CommandLine.arguments[1])
        for (file, dark, pricing) in [("compact",false,false),("dashboard",false,false),("dark",true,false),("prices",false,true),("gcp",false,false),("settings",false,false),("subset",false,false)] {
            store.countStyle = file == "compact" ? .english : .chinese
            fx.yuan = dark || pricing
            store.expanded = file != "compact"
            store.pricing = pricing
            store.group = dark ? 1 : 0
            store.source = file == "gcp" ? "gcp" : ""
            store.settings = file == "settings"
            if file == "subset" { store.setAgents(subset) }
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
