import SwiftUI
import Observation

@MainActor final class MenuController: NSObject, NSApplicationDelegate {
    private let store = Store()
    private var item: NSStatusItem?
    private lazy var panel = SlidePanel(store: store)
    private lazy var annualWindow = AnnualSummaryWindowController()
    private var annualTimer: Task<Void, Never>?
    private var dismissTask: Task<Void, Never>?
    private var outsideClick: Any?
    private var escapeKey: Any?
    private var pending: Task<Void, Never>?
    private var hoverMonitor: Task<Void, Never>?
    private var hovering = false
    private var watcher: Task<Void, Never>?
    private var trackingMenus = Set<ObjectIdentifier>()

    @objc private func menuTrackingChanged(_ notification: Notification) {
        guard let menu = notification.object as? NSMenu else { return }
        let id = ObjectIdentifier(menu)
        if notification.name == NSMenu.didBeginTrackingNotification {
            trackingMenus.insert(id)
        } else {
            trackingMenus.remove(id)
        }
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        for name in [NSMenu.didBeginTrackingNotification, NSMenu.didEndTrackingNotification] {
            NotificationCenter.default.addObserver(self, selector: #selector(menuTrackingChanged(_:)), name: name, object: nil)
        }
        NSWorkspace.shared.notificationCenter.addObserver(self, selector: #selector(recheckAnnualWindow),
                                                          name: NSWorkspace.didWakeNotification, object: nil)
        NotificationCenter.default.addObserver(self, selector: #selector(recheckAnnualWindow),
                                               name: NSNotification.Name.NSSystemClockDidChange, object: nil)
        store.onOpenAnnualSummary = { [weak self] in
            guard let self else { return }
            let screen = self.item?.button?.window?.screen
            self.dismiss()
            self.annualWindow.open(from: self.store, anchorScreen: screen)
        }
        scheduleAnnualBoundaryTimer()
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        self.item = item
        guard let button = item.button else { return }
        let mark = NSImage(named: "TokenBar")?.copy() as? NSImage
        mark?.size = NSSize(width: 20, height: 20)
        button.image = mark ?? NSImage(systemSymbolName: "chart.bar.fill", accessibilityDescription: "TokenBar")
        button.imagePosition = .imageLeading
        button.target = self
        button.action = #selector(toggle)
        if #available(macOS 27, *) {
            // Scene-hosted status items can miss tracking-area callbacks.
            hoverMonitor = Task { [weak self] in
                while self != nil {
                    do { try await Task.sleep(for: .milliseconds(100), tolerance: .milliseconds(20)) }
                    catch { return }
                    self?.updateHover()
                }
            }
        } else {
            button.addTrackingArea(NSTrackingArea(rect: .zero,
                options: [.mouseEnteredAndExited, .activeAlways, .inVisibleRect], owner: self))
        }
        updateTitle()
    }

    private func updateTitle() {
        let title = withObservationTracking {
            store.updated == nil ? "TokenBar" : store.menuText
        } onChange: { [weak self] in
            Task { @MainActor in self?.updateTitle() }
        }
        item?.button?.title = " " + title
    }

    private var buttonFrame: NSRect? {
        guard let button = item?.button, let window = button.window else { return nil }
        return window.convertToScreen(button.convert(button.bounds, to: nil))
    }

    private var hoverFrame: NSRect? {
        guard let frame = buttonFrame else { return nil }
        if #available(macOS 27, *) {
            guard let item, item.isVisible, let window = item.button?.window,
                  window.isVisible, let screen = window.screen else { return nil }
            return HoverRegion.statusFrame(button: frame, window: window.frame, screen: screen.frame)
        }
        return frame
    }

    private var pointerOnItem: Bool {
        guard let frame = hoverFrame else { return false }
        return HoverRegion.onButton(NSEvent.mouseLocation, button: frame)
    }

    private func updateHover() {
        let inside = pointerOnItem
        guard inside != hovering else { return }
        hovering = inside
        if inside {
            schedulePreview()
        } else {
            pending?.cancel()
        }
    }

    @objc(mouseEntered:) func mouseEntered(with event: NSEvent) {
        schedulePreview()
    }

    private func schedulePreview() {
        guard !panel.isVisible || dismissTask != nil else { return }
        pending?.cancel()
        pending = Task { [weak self] in
            do { try await Task.sleep(for: .milliseconds(180)) } catch { return }
            guard let self, self.pointerOnItem,
                  NSEvent.pressedMouseButtons == 0 else { return }
            self.show(preview: true)
        }
    }

    @objc(mouseExited:) func mouseExited(with event: NSEvent) {
        pending?.cancel()
    }

    @objc private func toggle() {
        pending?.cancel()
        if panel.isVisible && dismissTask == nil {
            dismiss()
        } else {
            show(preview: false)
        }
    }

    @objc private func recheckAnnualWindow() {
        store.recomputeAnnualBanner()
        annualWindow.recheckEligibility(now: store.nowProvider())
        scheduleAnnualBoundaryTimer()
    }

    private func scheduleAnnualBoundaryTimer() {
        annualTimer?.cancel()
        annualTimer = nil
        let now = store.nowProvider()
        guard let next = AnnualWindow.nextBoundary(after: now) else { return }
        let wait = max(0.05, next.timeIntervalSince(now))
        annualTimer = Task { [weak self] in
            do { try await Task.sleep(for: .seconds(wait)) } catch { return }
            await MainActor.run { self?.recheckAnnualWindow() }
        }
    }

    private func show(preview: Bool) {
        guard let anchor = buttonFrame, let screen = item?.button?.window?.screen else { return }
        dismissTask?.cancel()
        dismissTask = nil
        store.recomputeAnnualBanner()
        annualWindow.recheckEligibility(now: store.nowProvider())
        store.shareReport = nil
        store.expanded = false
        store.pricing = false
        store.settings = false
        panel.present(at: anchor, on: screen)
        outsideClick = NSEvent.addGlobalMonitorForEvents(matching: [.leftMouseDown, .rightMouseDown, .otherMouseDown]) { [weak self] _ in
            MainActor.assumeIsolated {
                guard let self, self.trackingMenus.isEmpty, !self.store.modalOpen else { return }
                self.dismiss()
            }
        }
        escapeKey = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
            guard event.keyCode == 53 else { return event }
            guard let self, self.trackingMenus.isEmpty, !self.store.modalOpen else { return event }
            if self.store.editingProjectID != nil {
                self.store.editingProjectID = nil
            } else {
                self.dismiss()
            }
            return nil
        }
        watcher = Task { [weak self] in
            do { try await Task.sleep(for: .milliseconds(380)) } catch { return }
            Task { [weak self] in await self?.store.refresh() }
            guard preview else { return }
            var outsideSince: ContinuousClock.Instant?
            while !Task.isCancelled {
                do { try await Task.sleep(for: .milliseconds(80)) } catch { return }
                guard let self, self.panel.isVisible else { return }
                // Keep editing and sheets open until dismissed explicitly.
                if self.store.settings || self.store.pricing || self.store.shareReport != nil || self.store.modalOpen || !self.trackingMenus.isEmpty ||
                    self.panel.attachedSheet != nil || NSEvent.pressedMouseButtons != 0 {
                    outsideSince = nil
                    continue
                }
                if let anchor = self.hoverFrame, HoverRegion.contains(NSEvent.mouseLocation, button: anchor, panel: self.panel.frame) {
                    outsideSince = nil
                } else if let start = outsideSince {
                    if start.duration(to: .now) >= .milliseconds(320) {
                        self.dismiss()
                        return
                    }
                } else {
                    outsideSince = .now
                }
            }
        }
    }

    private func dismiss() {
        guard panel.isVisible, dismissTask == nil else { return }
        watcher?.cancel()
        watcher = nil
        if let outsideClick { NSEvent.removeMonitor(outsideClick) }
        if let escapeKey { NSEvent.removeMonitor(escapeKey) }
        outsideClick = nil
        escapeKey = nil
        panel.retract()
        dismissTask = Task { [weak self] in
            do { try await Task.sleep(for: .milliseconds(200)) } catch { return }
            self?.panel.orderOut(nil)
            self?.dismissTask = nil
        }
    }
}
