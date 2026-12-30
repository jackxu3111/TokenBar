import AppKit
import SwiftUI

@MainActor @Observable final class AnnualSession {
    let frozenSnapshot: Snapshot
    let frozenOverrides: [String: [Double]]
    let frozenProjectAliases: [String: String]
    let frozenIncluded: Set<String>?
    let frozenCountStyle: CountStyle
    let frozenYuan: Bool
    let frozenRate: Double?
    let zoneID: String
    let calendar: Calendar
    let scopeOptions: [AnnualScopeOption]

    private(set) var window: AnnualWindow
    private(set) var selectedScope: String
    private(set) var summary: AnnualSummary
    var page = 0
    var chartMode = 0 // 0 = monthly bars, 1 = 2026 heatmap strip
    var anonymousProjects = true
    var anonymousSources = true
    var includeCost = false
    var modalOpen = false
    var feedback = ""

    init(
        window: AnnualWindow,
        snapshot: Snapshot,
        overrides: [String: [Double]],
        projectAliases: [String: String],
        included: Set<String>?,
        countStyle: CountStyle,
        yuan: Bool,
        fxRate: Double?,
        zoneID: String,
        calendar: Calendar,
        initialScope: String
    ) {
        self.window = window
        self.frozenSnapshot = snapshot
        self.frozenOverrides = overrides
        self.frozenProjectAliases = projectAliases
        self.frozenIncluded = included
        self.frozenCountStyle = countStyle
        self.frozenYuan = yuan
        self.frozenRate = fxRate
        self.zoneID = zoneID
        self.calendar = calendar
        let options = AnnualSummary.scopeOptions(sources: snapshot.sources, currentSource: initialScope)
        self.scopeOptions = options
        let resolvedScope = options.contains(where: { $0.id == initialScope }) ? initialScope : (options.first?.id ?? "")
        self.selectedScope = resolvedScope
        self.summary = AnnualSummary(
            window: window,
            rows: snapshot.rows,
            prices: snapshot.prices,
            overrides: overrides,
            modelAliases: snapshot.aliases,
            canonicalModels: snapshot.canonicalModels,
            projects: snapshot.projects,
            projectAliases: projectAliases,
            sources: snapshot.sources,
            zoneID: zoneID,
            sourceScope: resolvedScope,
            included: included
        )
    }

    convenience init(store: Store, window: AnnualWindow, initialScope: String? = nil) {
        self.init(
            window: window,
            snapshot: store.snapshot,
            overrides: store.overrides,
            projectAliases: store.projectAliases,
            included: store.automaticAgents ? nil : store.manualAgents,
            countStyle: store.countStyle,
            yuan: store.fx.yuan,
            fxRate: store.fx.quote?.rate,
            zoneID: store.zone.identifier,
            calendar: store.calendar,
            initialScope: initialScope ?? store.source
        )
    }

    func money(_ usd: Double, unit: Bool = false) -> String {
        if frozenYuan, let rate = frozenRate, rate > 0 {
            let value = usd * rate
            if unit {
                return value.formatted(.currency(code: "CNY").locale(Locale(identifier: "zh_CN")).precision(.fractionLength(2...6)))
            }
            return value.formatted(.currency(code: "CNY").locale(Locale(identifier: "zh_CN")))
        }
        if unit {
            return usd.formatted(.currency(code: "USD").locale(Locale(identifier: "en_US")).precision(.fractionLength(2...6)))
        }
        return usd.formatted(.currency(code: "USD").locale(Locale(identifier: "en_US")))
    }

    @discardableResult
    func selectScope(_ scope: String, now: Date = .now) -> Bool {
        guard let active = AnnualWindow.active(now: now, snapshotToday: frozenSnapshot.today, calendar: calendar) else {
            return false
        }
        let target = scopeOptions.contains(where: { $0.id == scope }) ? scope : ""
        window = active
        selectedScope = target
        feedback = ""
        summary = AnnualSummary(
            window: active,
            rows: frozenSnapshot.rows,
            prices: frozenSnapshot.prices,
            overrides: frozenOverrides,
            modelAliases: frozenSnapshot.aliases,
            canonicalModels: frozenSnapshot.canonicalModels,
            projects: frozenSnapshot.projects,
            projectAliases: frozenProjectAliases,
            sources: frozenSnapshot.sources,
            zoneID: zoneID,
            sourceScope: target,
            included: frozenIncluded
        )
        return true
    }

    func exportModel() -> AnnualExportModel {
        summary.exportModel(
            anonymousProjects: anonymousProjects,
            anonymousSources: anonymousSources,
            includeCost: includeCost,
            countStyle: frozenCountStyle,
            moneyFormatter: { self.money($0) }
        )
    }

    func stepPage(_ delta: Int) {
        let next = min(4, max(0, page + delta))
        if next != page {
            page = next
            feedback = ""
        }
    }
}

struct AnnualSwipeTracker {
    enum Axis {
        case none
        case horizontal
        case vertical
    }

    private(set) var accumX: CGFloat = 0
    private(set) var accumY: CGFloat = 0
    private(set) var lockedAxis: Axis = .none
    private(set) var didTrigger = false

    var isHorizontalLocked: Bool { lockedAxis == .horizontal }

    mutating func reset() {
        accumX = 0
        accumY = 0
        lockedAxis = .none
        didTrigger = false
    }

    mutating func handle(
        deltaX: CGFloat,
        deltaY: CGFloat,
        phase: NSEvent.Phase,
        momentumPhase: NSEvent.Phase,
        hasPreciseDeltas: Bool
    ) -> Int? {
        guard momentumPhase.isEmpty, hasPreciseDeltas else { return nil }
        if phase.contains(.began) || phase.contains(.mayBegin) || phase.contains(.ended) || phase.contains(.cancelled) {
            reset()
            return nil
        }
        if didTrigger { return nil }
        accumX += deltaX
        accumY += deltaY
        if lockedAxis == .none && (abs(accumX) + abs(accumY)) >= 10 {
            lockedAxis = abs(accumX) > abs(accumY) * 1.35 ? .horizontal : .vertical
        }
        if lockedAxis == .horizontal && abs(accumX) >= 48 {
            didTrigger = true
            return accumX < 0 ? 1 : -1
        }
        return nil
    }
}

@MainActor final class AnnualSummaryWindowController: NSObject, NSWindowDelegate {
    private var window: NSWindow?
    private var keyMonitor: Any?
    private var scrollMonitor: Any?
    private var swipeTracker = AnnualSwipeTracker()
    private var nowProvider: () -> Date = { .now }
    private(set) var session: AnnualSession?

    var isOpen: Bool { window?.isVisible == true && session != nil }

    static func windowRect(for visibleFrame: NSRect) -> NSRect {
        let workW = max(0, visibleFrame.width)
        let workH = max(0, visibleFrame.height)
        let availW = workW > 32 ? workW - 32 : workW
        let availH = workH > 32 ? workH - 32 : workH
        let width = max(0, min(workW, floor(min(720, availW))))
        let height = max(0, min(workH, floor(min(760, availH))))
        let x = max(visibleFrame.minX, min((visibleFrame.minX + (workW - width) / 2).rounded(), visibleFrame.maxX - width))
        let y = max(visibleFrame.minY, min((visibleFrame.minY + (workH - height) / 2).rounded(), visibleFrame.maxY - height))
        return NSRect(x: x, y: y, width: width, height: height)
    }

    func open(from store: Store, anchorScreen: NSScreen? = nil) {
        nowProvider = store.nowProvider
        guard let activeWindow = AnnualWindow.active(
            now: nowProvider(),
            snapshotToday: store.snapshot.today,
            calendar: store.calendar
        ) else {
            closeAndRelease()
            return
        }

        if let existing = window, session != nil {
            if !recheckEligibility(now: nowProvider()) { return }
            let screen = anchorScreen ?? existing.screen ?? NSScreen.main
            if let visible = screen?.visibleFrame {
                existing.setFrame(Self.windowRect(for: visible), display: true)
            }
            NSApp.activate(ignoringOtherApps: true)
            existing.orderFrontRegardless()
            existing.makeKeyAndOrderFront(nil)
            return
        }

        let created = AnnualSession(
            window: activeWindow,
            snapshot: store.snapshot,
            overrides: store.overrides,
            projectAliases: store.projectAliases,
            included: store.automaticAgents ? nil : store.manualAgents,
            countStyle: store.countStyle,
            yuan: store.fx.yuan,
            fxRate: store.fx.quote?.rate,
            zoneID: store.zone.identifier,
            calendar: store.calendar,
            initialScope: store.source
        )
        session = created

        let targetScreen = anchorScreen ?? NSScreen.main
        let rect = targetScreen.map { Self.windowRect(for: $0.visibleFrame) }
            ?? NSRect(x: 120, y: 120, width: 720, height: 760)

        let win = NSWindow(
            contentRect: rect,
            styleMask: [.titled, .closable, .fullSizeContentView],
            backing: .buffered,
            defer: false
        )
        win.title = "TokenBar · 2026 年度总结"
        win.titleVisibility = .hidden
        win.titlebarAppearsTransparent = true
        win.appearance = NSAppearance(named: .aqua)
        win.isReleasedWhenClosed = false
        win.isOpaque = false
        win.backgroundColor = .clear
        win.standardWindowButton(.miniaturizeButton)?.isHidden = true
        win.standardWindowButton(.zoomButton)?.isHidden = true
        win.collectionBehavior = [.moveToActiveSpace]
        win.delegate = self

        let rootView = AnnualWindowHostView(
            session: created,
            onDismiss: { [weak self] in self?.closeAndRelease() },
            checkActive: { [weak self] in
                guard let self else { return false }
                return self.recheckEligibility(now: self.nowProvider())
            }
        )
        let hosting = NSHostingView(rootView: rootView)
        hosting.sizingOptions = []

        let blur = NSVisualEffectView()
        blur.material = .popover
        blur.blendingMode = .behindWindow
        blur.state = .active
        blur.wantsLayer = true
        blur.layer?.cornerRadius = 16
        blur.layer?.masksToBounds = true
        hosting.autoresizingMask = [.width, .height]
        hosting.frame = blur.bounds
        blur.addSubview(hosting)
        win.contentView = blur

        win.setFrame(rect, display: false)
        window = win
        installKeyMonitor(for: win)
        installScrollMonitor(for: win)
        NSApp.activate(ignoringOtherApps: true)
        win.orderFrontRegardless()
        win.makeKeyAndOrderFront(nil)
    }

    @discardableResult
    func recheckEligibility(now: Date = .now) -> Bool {
        guard let session else { return false }
        guard AnnualWindow.active(now: now, snapshotToday: session.frozenSnapshot.today, calendar: session.calendar) != nil else {
            closeAndRelease()
            return false
        }
        return true
    }

    func closeAndRelease() {
        removeMonitors()
        let win = window
        window = nil
        session = nil
        win?.delegate = nil
        win?.contentView = nil
        win?.orderOut(nil)
        win?.close()
    }

    func windowWillClose(_ notification: Notification) {
        removeMonitors()
        window?.delegate = nil
        window?.contentView = nil
        window = nil
        session = nil
    }

    private func removeMonitors() {
        if let keyMonitor {
            NSEvent.removeMonitor(keyMonitor)
            self.keyMonitor = nil
        }
        if let scrollMonitor {
            NSEvent.removeMonitor(scrollMonitor)
            self.scrollMonitor = nil
        }
        swipeTracker.reset()
    }

    private func installScrollMonitor(for targetWindow: NSWindow) {
        if let scrollMonitor { NSEvent.removeMonitor(scrollMonitor) }
        swipeTracker.reset()
        scrollMonitor = NSEvent.addLocalMonitorForEvents(matching: .scrollWheel) { [weak self, weak targetWindow] event in
            guard let self, let targetWindow, event.window === targetWindow,
                  let session = self.session, !session.modalOpen else { return event }
            if let step = self.swipeTracker.handle(
                deltaX: event.scrollingDeltaX,
                deltaY: event.scrollingDeltaY,
                phase: event.phase,
                momentumPhase: event.momentumPhase,
                hasPreciseDeltas: event.hasPreciseScrollingDeltas
            ) {
                guard self.recheckEligibility(now: self.nowProvider()) else { return nil }
                session.stepPage(step)
                return nil
            }
            if self.swipeTracker.isHorizontalLocked && event.momentumPhase.isEmpty {
                return nil
            }
            return event
        }
    }

    private func installKeyMonitor(for targetWindow: NSWindow) {
        if let keyMonitor { NSEvent.removeMonitor(keyMonitor) }
        keyMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self, weak targetWindow] event in
            guard let self, let targetWindow, event.window === targetWindow,
                  let session = self.session, !session.modalOpen else { return event }
            if event.keyCode == 123 { // Left arrow
                guard self.recheckEligibility(now: self.nowProvider()) else { return nil }
                session.stepPage(-1)
                return nil
            }
            if event.keyCode == 124 { // Right arrow
                guard self.recheckEligibility(now: self.nowProvider()) else { return nil }
                session.stepPage(1)
                return nil
            }
            if event.keyCode == 53 { // Escape
                self.closeAndRelease()
                return nil
            }
            return event
        }
    }
}

private struct AnnualWindowHostView: View {
    let session: AnnualSession
    let onDismiss: () -> Void
    let checkActive: () -> Bool
    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency

    var body: some View {
        AnnualSummaryView(session: session, onDismiss: onDismiss, checkActive: checkActive)
            .padding(.top, 26)
            .padding(.horizontal, 22)
            .padding(.bottom, 18)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
            .background {
                if reduceTransparency {
                    Color(red: 0.96, green: 0.97, blue: 0.99)
                } else {
                    LinearGradient(
                        colors: [
                            Color(red: 0.95, green: 0.97, blue: 1.0).opacity(0.92),
                            Color.white.opacity(0.90),
                            Color(red: 0.91, green: 0.95, blue: 1.0).opacity(0.93)
                        ],
                        startPoint: .topLeading,
                        endPoint: .bottomTrailing
                    )
                }
            }
            .environment(\.colorScheme, .light)
            .tint(.ink)
    }
}
