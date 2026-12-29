import Foundation

enum HoverRegion {
    static func contains(_ point: CGPoint, button: CGRect, panel: CGRect) -> Bool {
        if button.contains(point) || panel.contains(point) { return true }
        // Allow crossing the gap between the menu bar and the popover arrow.
        let bridge = CGRect(x: button.minX - 10, y: panel.maxY - 1,
                            width: button.width + 20, height: max(0, button.minY - panel.maxY + 2))
        return bridge.contains(point)
    }
}
