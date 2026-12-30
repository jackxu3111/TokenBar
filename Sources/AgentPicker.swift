import SwiftUI

struct AgentPicker: View {
    let store: Store
    @State private var hovered: String?

    static let order = ["claude", "codex", "grokbuild", "opencode", "agy", "copilot",
                        "codebuddy", "workbuddy", "qoder", "gemini", "claude-desktop", "zcode",
                        "minimax-code", "muse", "mistral-vibe", "kimi", "pi", "omp", "openclaw"]
    static let icons: [String: NSImage] = {
        let url = Bundle.main.resourceURL!.appendingPathComponent("Icons")
        var images = [String: NSImage]()
        for key in order {
            images[key] = NSImage(contentsOf: url.appendingPathComponent(key + ".png"))
                ?? NSImage(contentsOf: url.appendingPathComponent(key + ".svg"))
        }
        return images
    }()

    private struct Drag {
        let key: String
        let offset: CGFloat
        let slot: Int
    }
    @GestureState private var drag: Drag?
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    static func destination(from index: Int, offset: CGFloat, pitch: CGFloat, count: Int,
                            previous: Int? = nil) -> Int {
        guard count > 1, pitch > 0 else { return 0 }
        let position = CGFloat(index) + offset / pitch
        // A few points of hysteresis prevent oscillation around a slot boundary.
        if let previous, (0..<count).contains(previous),
           abs(position - CGFloat(previous)) < 0.5 + min(3 / pitch, 0.08) {
            return previous
        }
        return min(count - 1, max(0, Int(position.rounded())))
    }

    static func previewSlot(_ index: Int, from start: Int, to end: Int) -> Int {
        if index == start { return end }
        if index > start && index <= end { return index - 1 }
        if index < start && index >= end { return index + 1 }
        return index
    }

    private func position(_ index: Int, keys: [String], pitch: CGFloat) -> CGFloat {
        let resting = CGFloat(index) * pitch
        guard let drag, let start = keys.firstIndex(of: drag.key) else { return resting }
        if index == start {
            return min(CGFloat(keys.count - 1) * pitch, max(0, resting + drag.offset))
        }
        return CGFloat(Self.previewSlot(index, from: start, to: drag.slot)) * pitch
    }

    private func reorder(_ key: String, index: Int, pitch: CGFloat, apps: Set<String>) -> some Gesture {
        DragGesture(minimumDistance: 5, coordinateSpace: .global)
            .updating($drag) { value, state, _ in
                let offset = value.translation.width
                let slot = Self.destination(from: index, offset: offset, pitch: pitch,
                                            count: apps.count, previous: state?.slot)
                state = Drag(key: key, offset: offset, slot: slot)
            }
            .onEnded { value in
                let end = Self.destination(from: index, offset: value.translation.width,
                                           pitch: pitch, count: apps.count, previous: drag?.slot)
                store.moveAgent(key, to: end, within: apps)
            }
    }

    var body: some View {
        let apps = store.visibleAgents
        let keys = store.ordered(apps)
        HStack(spacing: 3) {
            tile("", name: "全部智能体").frame(width: 50)
            GeometryReader { geo in
                let pitch = (geo.size.width + 3) / CGFloat(max(1, keys.count))
                let width = max(1, pitch - 3)
                let glide: Animation? = reduceMotion ? nil : .spring(duration: 0.24, bounce: 0.09)
                // Absolute positions stay continuous when the persisted order changes on release.
                ZStack(alignment: .leading) {
                    if let drag {
                        RoundedRectangle(cornerRadius: 7)
                            .fill(Color.blue.opacity(0.10))
                            .overlay { RoundedRectangle(cornerRadius: 7).strokeBorder(Color.blue.opacity(0.24)) }
                            .frame(width: width, height: 31)
                            .offset(x: CGFloat(drag.slot) * pitch)
                            .animation(glide, value: drag.slot)
                            .allowsHitTesting(false)
                            .accessibilityHidden(true)
                    }
                    ForEach(keys, id: \.self) { key in
                        let index = keys.firstIndex(of: key) ?? 0
                        let moving = drag?.key == key
                        let x = position(index, keys: keys, pitch: pitch)
                        tile(key, name: names[key] ?? key)
                            .frame(width: width, height: 31)
                            .background(moving ? Color.white.opacity(0.96) : .clear, in: .rect(cornerRadius: 7))
                            .shadow(color: .black.opacity(moving ? 0.18 : 0), radius: 5, y: 3)
                            .scaleEffect(moving && !reduceMotion ? 1.055 : 1)
                            .offset(y: moving && !reduceMotion ? -2 : 0)
                            .animation(reduceMotion ? nil : .easeOut(duration: 0.13), value: moving)
                            .offset(x: x)
                            .animation(moving ? nil : glide, value: x)
                            .zIndex(moving ? 1 : 0)
                            .highPriorityGesture(reorder(key, index: index, pitch: pitch, apps: apps))
                            .accessibilityAdjustableAction { direction in
                                store.moveAgent(key, to: index + (direction == .increment ? 1 : -1), within: apps)
                            }
                    }
                }
            }.frame(height: 31)
        }
        .padding(3)
        .glassInset(radius: 10)
    }

    private func tile(_ key: String, name: String) -> some View {
        let active = store.agent == key
        return Button { store.agent = key } label: {
            Group {
                if key.isEmpty {
                    Text("全部").font(.callout.weight(.medium))
                } else {
                    AgentIcon(key: key)
                }
            }
            .frame(maxWidth: .infinity, minHeight: 31)
            .background(active ? Color.blue.opacity(0.17) : Color.primary.opacity(drag == nil && hovered == key ? 0.07 : 0), in: .rect(cornerRadius: 7))
            .overlay {
                if active { RoundedRectangle(cornerRadius: 7).strokeBorder(.blue.opacity(0.6)) }
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .help(key.isEmpty ? name : name + " · 拖动排序")
        .accessibilityLabel(name)
        .accessibilityAddTraits(active ? .isSelected : [])
        .onHover { inside in
            if inside { hovered = key } else if hovered == key { hovered = nil }
        }
    }
}
