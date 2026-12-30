import SwiftUI

struct Panel: View {
    @Bindable var store: Store
    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency
    var body: some View {
        Group {
            if let digest = store.shareReport {
                ReportPreview(store: store, digest: digest)
            } else {
                content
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

    private var content: some View {
        VStack(spacing: 12) {
            HStack(spacing: 6) {
                Image(nsImage: NSImage(named: "TokenBar") ?? NSApp.applicationIconImage)
                    .resizable().scaledToFit().frame(width: 33, height: 33)
                    .frame(width: 27, height: 27).accessibilityHidden(true)
                Text(store.managingProjects ? "项目管理" : store.settings ? "设置" : store.pricing ? "模型定价" : "TokenBar")
                    .font(.title3.bold()).fixedSize()
                if !store.pricing && !store.settings {
                    Divider().frame(height: 14)
                    if store.projectScope == .all && store.agent.isEmpty {
                        Text(store.automaticAgents ? "全部智能体" : "已选 \(store.visibleAgents.count) 个").foregroundStyle(.secondary)
                            .lineLimit(1).fixedSize(horizontal: true, vertical: false)
                    } else {
                        ReturnButton(store: store)
                    }
                }
                Spacer(minLength: 4)
                if !store.settings && !store.pricing && (!store.activeSources.isEmpty || (!store.source.isEmpty && store.source != "local")) {
                    Picker("来源", selection: $store.source) {
                        Text("全部来源").tag("")
                        Text("仅本机").tag("local")
                        ForEach(store.activeSources) { item in
                            Text(item.name).tag(item.id)
                        }
                    }.labelsHidden().frame(width: 104).controlSize(.small)
                        .help("切换本机与已接入的远程来源，离线可用")
                }
                if store.busy || store.syncingRemotes {
                    ProgressView().controlSize(.small)
                } else {
                    Button("刷新", systemImage: "arrow.clockwise") { Task { await store.refresh(forceFX: true, syncRemote: true) } }
                        .labelStyle(.iconOnly).buttonStyle(.borderless).help("刷新用量、远程来源和汇率")
                }
                if store.managingProjects {
                    Button("返回设置", systemImage: "chevron.left", action: store.closeProjectManager)
                        .controlSize(.small).fixedSize()
                } else if !store.pricing {
                    Button(store.settings ? "完成" : "设置", systemImage: store.settings ? "checkmark" : "gearshape") {
                        store.settings.toggle()
                    }.controlSize(.small).fixedSize().help("智能体、项目管理、远程来源与玻璃透明度")
                }
                if !store.settings {
                    Button(store.pricing ? "返回看板" : "模型定价", systemImage: store.pricing ? "chevron.left" : "slider.horizontal.3") {
                        if store.pricing { store.pricing = false } else { store.openPricing() }
                    }.controlSize(.small).fixedSize()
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
    }
}

private struct ReturnButton: View {
    let store: Store

    private var title: String {
        switch store.projectScope {
        case .all: names[store.agent] ?? store.agent
        case .unknown: projectDisplayName("", projects: store.snapshot.projects)
        case .project(let id): projectDisplayName(id, projects: store.snapshot.projects, aliases: store.projectAliases)
        }
    }

    var body: some View {
        let project = store.projectScope != .all
        let label = title
        let action = project ? "返回项目排行" : "返回全部智能体排行"
        Button {
            if project { store.exitProject() } else { store.showAgents() }
        } label: {
            HStack(spacing: 3) {
                Image(systemName: "chevron.left").font(.caption.bold())
                ViewThatFits(in: .horizontal) {
                    Text(label).fixedSize()
                    Text(label).font(.caption.weight(.medium)).fixedSize()
                    if case .project(let pid) = store.projectScope {
                        Text("项目 · \(projectCode(pid, projects: store.snapshot.projects))")
                            .font(.caption).lineLimit(1).minimumScaleFactor(0.7)
                    } else {
                        Text(label).lineLimit(1).minimumScaleFactor(0.75)
                    }
                }
            }
            .font(.callout.weight(.medium)).foregroundStyle(Color.ink)
            .padding(.horizontal, 8).padding(.vertical, 4)
            .background(Color.ink.opacity(0.09), in: Capsule())
            .contentShape(Capsule())
        }
        .buttonStyle(.plain).frame(maxWidth: 132, alignment: .leading)
        .accessibilityLabel("\(label)，\(action)").help("\(label) · \(action)")
    }
}
