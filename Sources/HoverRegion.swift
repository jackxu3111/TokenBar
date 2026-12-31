import Foundation

enum HoverRegion {
    static func statusFrame(button: CGRect, window: CGRect, screen: CGRect) -> CGRect? {
        guard !button.isEmpty, !window.isEmpty, window.intersects(screen) else { return nil }
        let frame = CGRect(x: button.minX, y: window.minY, width: button.width, height: window.height)
        return frame.intersection(window).intersection(screen)
    }

    static func onButton(_ point: CGPoint, button: CGRect) -> Bool {
        // A pointer pushed against the top screen edge can equal maxY.
        point.x >= button.minX && point.x < button.maxX && point.y >= button.minY && point.y <= button.maxY
    }

    static func contains(_ point: CGPoint, button: CGRect, panel: CGRect) -> Bool {
        if onButton(point, button: button) || panel.contains(point) { return true }
        // Allow crossing the gap between the menu bar and the popover arrow.
        let bridge = CGRect(x: button.minX - 10, y: panel.maxY - 1,
                            width: button.width + 20, height: max(0, button.minY - panel.maxY + 2))
        return bridge.contains(point)
    }
}
