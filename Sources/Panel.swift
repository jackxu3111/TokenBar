import SwiftUI

struct Panel: View {
    @Bindable var store: Store
    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency
    var body: some View {
        VStack(spacing: 12) {
            HStack(spacing: 9) {
                Image(nsImage: NSImage(named: "TokenBar") ?? NSApp.applicationIconImage)
                    .resizable().scaledToFit().frame(width: 33, height: 33)
                    .frame(width: 27, height: 27).accessibilityHidden(true)
                Text(store.settings ? "设置" : store.pricing ? "模型定价" : "TokenBar").font(.title3.bold())
                if !store.pricing && !store.settings {
                    Divider().frame(height: 14)
                    if store.agent.isEmpty {
                        Text(store.automaticAgents ? "全部智能体" : "已选 \(store.visibleAgents.count) 个").foregroundStyle(.secondary)
                    } else {
                        Button(names[store.agent] ?? store.agent, systemImage: "chevron.left") {
                            store.showAgents()
                        }.buttonStyle(.borderless).help("返回全部智能体排行")
                    }
                }
                Spacer()
                if !store.settings && !store.pricing && (store.source == "gcp" || store.snapshot.rows.contains { $0.source == "gcp" }) {
                    Picker("来源", selection: $store.source) {
                        Text("全部来源").tag("")
                        Text("仅本机").tag("local")
                        Text("GCP 历史").tag("gcp")
                    }.labelsHidden().frame(width: 105).controlSize(.small)
                        .help("合并 GCP 服务器快照与 Claude 备份，离线可用")
                }
                if store.busy {
                    ProgressView().controlSize(.small)
                } else {
                    Button("刷新", systemImage: "arrow.clockwise") { Task { await store.refresh(forceFX: true) } }
                        .labelStyle(.iconOnly).buttonStyle(.borderless).help("刷新用量和汇率")
                }
                if !store.pricing {
                    Button(store.settings ? "完成" : "设置", systemImage: store.settings ? "checkmark" : "gearshape") {
                        store.settings.toggle()
                    }.controlSize(.small).help("智能体与玻璃透明度")
                }
                if !store.settings {
                    Button(store.pricing ? "返回看板" : "模型定价", systemImage: store.pricing ? "chevron.left" : "slider.horizontal.3") {
                        if store.pricing { store.pricing = false } else { store.openPricing() }
                    }.controlSize(.small)
                }
            }
            if store.settings { AgentSettings(store: store) } else if store.pricing { Pricing(store: store) } else { Dashboard(store: store) }
            if store.fullHeight {
                Divider()
                HStack(spacing: 7) {
                    if !store.error.isEmpty {
                        Label(store.error, systemImage: "exclamationmark.triangle").foregroundStyle(.orange)
                            .lineLimit(1).help(store.error)
                    } else if let updated = store.updated {
                        Circle().fill(Color.ink).frame(width: 6,height: 6)
                        Text("同步  \(store.clock(updated)) · \(store.zone.identifier)").monospacedDigit()
                    }
                    Spacer()
                    LoginItemToggle()
                    Divider().frame(height: 12).padding(.horizontal, 5)
                    Button("退出 TokenBar", systemImage:"power") { NSApplication.shared.terminate(nil) }
                        .buttonStyle(.plain).labelStyle(.iconOnly).help("退出 TokenBar")
                }.font(.caption).foregroundStyle(.secondary)
            }
        }
        .padding(.horizontal, 18).padding(.vertical, 15)
        .frame(width: 564, height: store.panelHeight, alignment: .top)
        .background {
            if reduceTransparency {
                Color(white: 0.96)
            } else {
                let white = 1 - store.transparency
                LinearGradient(colors: [.white.opacity(white + 0.12), .white.opacity(white - 0.05), .white.opacity(white + 0.02)],
                               startPoint: .topLeading, endPoint: .bottomTrailing)
            }
        }
        .clipShape(.rect(cornerRadius: 18, style: .continuous))
        .environment(\.colorScheme, .light)
        .tint(.ink)
    }
}
