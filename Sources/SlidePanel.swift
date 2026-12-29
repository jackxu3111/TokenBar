import SwiftUI
import QuartzCore

/// A non-activating window clips the moving card at the bottom of the menu bar.
@MainActor final class SlidePanel: NSPanel {
    override var canBecomeKey: Bool { true }
    private let card: NSHostingView<Panel>
    private let store: Store
    private let surface = NSView()
    private let backdrop: NSView
    private var anchor = NSRect.zero
    private var boundsOnScreen = NSRect.zero
    private var reduced: Bool { NSWorkspace.shared.accessibilityDisplayShouldReduceMotion }

    init(store: Store) {
        self.store = store
        card = NSHostingView(rootView: Panel(store: store))
        if #available(macOS 26.0, *) {
            let glass = NSGlassEffectView()
            glass.style = .clear
            glass.cornerRadius = 18
            glass.contentView = card
            backdrop = glass
        } else {
            let blur = NSVisualEffectView()
            blur.material = .popover
            blur.blendingMode = .behindWindow
            blur.state = .active
            blur.wantsLayer = true
            blur.layer?.cornerRadius = 18
            blur.layer?.masksToBounds = true
            blur.addSubview(card)
            backdrop = blur
        }
        super.init(contentRect: .zero, styleMask: [.borderless, .nonactivatingPanel],
                   backing: .buffered, defer: false)
        appearance = NSAppearance(named: .aqua)
        isOpaque = false
        backgroundColor = .clear
        hasShadow = false
        level = .popUpMenu
        animationBehavior = .none
        hidesOnDeactivate = false
        isReleasedWhenClosed = false
        collectionBehavior = [.transient, .fullScreenAuxiliary, .moveToActiveSpace]
        let clip = NSView()
        clip.wantsLayer = true
        clip.layer?.masksToBounds = true
        contentView = clip
        card.sizingOptions = []
        card.wantsLayer = true
        card.layer?.cornerRadius = 18
        card.layer?.masksToBounds = true
        surface.wantsLayer = true
        surface.layer?.shadowOpacity = 0.22
        surface.layer?.shadowRadius = 9
        surface.layer?.shadowOffset = CGSize(width: 0, height: -4)
        clip.addSubview(surface)
        surface.addSubview(backdrop)
        store.resize = { [weak self] in self?.layoutCard() }
    }


    static func placement(anchor: NSRect, screen: NSRect, height: CGFloat) -> NSRect {
        let x = min(max(anchor.midX - 298, screen.minX - 10), screen.maxX - 586)
        return NSRect(x: x.rounded(), y: anchor.minY - height - 24, width: 596, height: height + 24)
    }

    private func layoutCard() {
        guard !anchor.isEmpty else { return }
        let target = Self.placement(anchor: anchor, screen: boundsOnScreen, height: store.panelHeight)
        setFrame(target, display: false)
        surface.frame = NSRect(x: 16, y: 20, width: 564, height: store.panelHeight)
        backdrop.frame = surface.bounds
        card.frame = backdrop.bounds
        surface.layer?.shadowPath = CGPath(roundedRect: surface.bounds, cornerWidth: 18, cornerHeight: 18, transform: nil)
        card.layoutSubtreeIfNeeded()
    }

    func position(at button: NSRect, screenFrame: NSRect) {
        anchor = button
        boundsOnScreen = screenFrame
        layoutCard()
    }

    func present(at button: NSRect, on screen: NSScreen) {
        position(at: button, screenFrame: screen.frame)
        guard let layer = surface.layer else { return }
        layer.removeAllAnimations()
        // The parent is an unflipped AppKit view, so positive Y moves upward.
        if !reduced {
            let slide = CASpringAnimation(keyPath: "transform.translation.y")
            slide.fromValue = store.panelHeight + 12
            slide.toValue = 0
            slide.mass = 1
            slide.stiffness = 420
            slide.damping = 32
            slide.duration = slide.settlingDuration
            layer.add(slide, forKey: "slide")
        }
        let fade = CABasicAnimation(keyPath: "opacity")
        fade.fromValue = 0
        fade.toValue = 1
        fade.duration = 0.13
        layer.add(fade, forKey: "fade")
        orderFrontRegardless()
    }

    func retract() {
        guard let layer = surface.layer else { return }
        if !reduced {
            let slide = CABasicAnimation(keyPath: "transform.translation.y")
            slide.fromValue = layer.presentation()?.transform.m42 ?? 0
            slide.toValue = store.panelHeight + 12
            slide.duration = 0.19
            slide.timingFunction = CAMediaTimingFunction(name: .easeIn)
            slide.fillMode = .forwards
            slide.isRemovedOnCompletion = false
            layer.add(slide, forKey: "slide")
        }
        let fade = CABasicAnimation(keyPath: "opacity")
        fade.fromValue = layer.presentation()?.opacity ?? 1
        fade.toValue = 0
        fade.duration = 0.17
        fade.fillMode = .forwards
        fade.isRemovedOnCompletion = false
        layer.add(fade, forKey: "fade")
    }
}
