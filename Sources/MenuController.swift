import SwiftUI
import Observation

@MainActor final class MenuController: NSObject, NSApplicationDelegate {
    private let store = Store()
    private var item: NSStatusItem?
    private lazy var panel = SlidePanel(store: store)
    private var dismissTask: Task<Void, Never>?
    private var outsideClick: Any?
    private var escapeKey: Any?
    private var pending: Task<Void, Never>?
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
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        self.item = item
        guard let button = item.button else { return }
        let mark = NSImage(named: "TokenBar")?.copy() as? NSImage
        mark?.size = NSSize(width: 20, height: 20)
        button.image = mark ?? NSImage(systemSymbolName: "chart.bar.fill", accessibilityDescription: "TokenBar")
        button.imagePosition = .imageLeading
        button.target = self
        button.action = #selector(toggle)
        button.addTrackingArea(NSTrackingArea(rect: .zero,
            options: [.mouseEnteredAndExited, .activeAlways, .inVisibleRect], owner: self))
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

    @objc(mouseEntered:) func mouseEntered(with event: NSEvent) {
        guard !panel.isVisible || dismissTask != nil else { return }
        pending?.cancel()
        pending = Task { [weak self] in
            do { try await Task.sleep(for: .milliseconds(180)) } catch { return }
            guard let self, self.buttonFrame?.contains(NSEvent.mouseLocation) == true,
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

    private func show(preview: Bool) {
        guard let anchor = buttonFrame, let screen = item?.button?.window?.screen else { return }
        dismissTask?.cancel()
        dismissTask = nil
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
                guard let self, self.panel.isVisible, let anchor = self.buttonFrame else { return }
                // Keep editing and sheets open until dismissed explicitly.
                if self.store.settings || self.store.pricing || self.store.shareReport != nil || self.store.modalOpen || !self.trackingMenus.isEmpty ||
                    self.panel.attachedSheet != nil || NSEvent.pressedMouseButtons != 0 {
                    outsideSince = nil
                    continue
                }
                if HoverRegion.contains(NSEvent.mouseLocation, button: anchor, panel: self.panel.frame) {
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
