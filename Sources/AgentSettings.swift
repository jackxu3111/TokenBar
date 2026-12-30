import SwiftUI

struct AgentSettings: View {
    @Bindable var store: Store
    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency

    @State private var choosingZone = false
    @State private var managingRemotes = false
    @State private var showingTools = false

    var body: some View {
        Group {
            if store.managingProjects {
                ProjectManager(store: store)
            } else if choosingZone {
                ZonePicker(store: store, showing: $choosingZone)
            } else if managingRemotes {
                RemoteSettings(store: store, showing: $managingRemotes)
            } else if showingTools {
                ToolDirectory(snapshot: store.snapshot, showing: $showingTools)
            } else {
                settings
            }
        }
        .onAppear {
            if store.openRemoteSettings {
                store.closeProjectManager()
                choosingZone = false
                managingRemotes = true
                store.openRemoteSettings = false
            }
        }
        .onChange(of: store.openRemoteSettings) { _, open in
            if open {
                store.closeProjectManager()
                choosingZone = false
                managingRemotes = true
                store.openRemoteSettings = false
            }
        }
    }

    private var settings: some View {
        let available = store.available.union(store.manualAgents)
        let keys = store.ordered(available)
        let included = store.included
        return VStack(alignment: .leading, spacing: 11) {
            VStack(alignment: .leading, spacing: 7) {
                HStack {
                    Text("玻璃透明度").font(.headline)
                    Spacer()
                    Text(store.transparency, format: .percent.precision(.fractionLength(0))).monospacedDigit()
                    Button("恢复默认") { store.transparency = 0.56 }.controlSize(.small)
                }
                HStack {
                    Text("柔白")
                    Slider(value: $store.transparency, in: 0.2...0.8, step: 0.01)
                        .accessibilityLabel("玻璃透明度")
                    Text("通透")
                }.foregroundStyle(.secondary).font(.callout)
                Divider().padding(.vertical, 2)
                HStack {
                    Text("计数方式").font(.headline)
                    Text(store.countStyle.tokens(123_450_000)).font(.callout).monospacedDigit().foregroundStyle(Color.ink)
                    Spacer()
                    Picker("计数方式", selection: $store.countStyle) {
                        Text("中文 · 万 / 亿").tag(CountStyle.chinese)
                        Text("英文 · K / M / B").tag(CountStyle.english)
                    }.labelsHidden().pickerStyle(.segmented).frame(width: 243)
                }
                HStack {
                    Text("菜单栏显示").font(.headline)
                    Text(store.menuText).font(.callout).monospacedDigit().foregroundStyle(Color.ink)
                    Spacer()
                    Picker("菜单栏显示", selection: $store.showCost) {
                        Text("今日 Token").tag(false)
                        Text("今日费用").tag(true)
                    }.labelsHidden().pickerStyle(.segmented).frame(width: 243)
                }
                HStack {
                    Text("统计时区").font(.headline)
                    Text(dayKey(.now, calendar: store.calendar)).font(.callout).foregroundStyle(.secondary)
                    Spacer()
                    Button { choosingZone = true } label: {
                        HStack {
                            Text(ZonePicker.name(store.zoneID)).lineLimit(1)
                            Text(ZonePicker.offset(TimeZone(identifier: store.zoneID) ?? .current))
                            Image(systemName: "chevron.right")
                        }
                    }.buttonStyle(.borderless)
                }
                HStack {
                    Text("项目管理").font(.headline)
                    let pins = store.pinnedProjects.count, aliases = store.projectAliases.count
                    Text(pins + aliases == 0 ? "自命名、置顶与排序" : "已置顶 \(pins) 个 · 自命名 \(aliases) 个")
                        .font(.callout).foregroundStyle(.secondary)
                    Spacer()
                    Button { store.openProjectManager() } label: {
                        HStack { Text("管理项目"); Image(systemName: "chevron.right") }
                    }.buttonStyle(.borderless)
                }
                HStack {
                    Text("远程来源").font(.headline)
                    Text(store.snapshot.sources.isEmpty ? "未接入" : "已启用 \(store.activeSources.count) / \(store.snapshot.sources.count)")
                        .font(.callout).monospacedDigit().foregroundStyle(.secondary)
                    Spacer()
                    Button { managingRemotes = true } label: {
                        HStack(spacing: 4) {
                            Text("管理")
                            Image(systemName: "chevron.right")
                        }
                    }.buttonStyle(.borderless)
                }
                if reduceTransparency { Text("系统已开启「减少透明度」，当前使用实色背景。").font(.caption) }
            }.padding(12).glassInset()
            HStack {
                Text("统计智能体").font(.headline)
                Button("工具与额度", systemImage: "list.bullet.rectangle") { showingTools = true }
                    .buttonStyle(.borderless).controlSize(.small)
                Spacer()
                Picker("统计模式", selection: Binding(
                    get: { store.automaticAgents },
                    set: { auto in store.setAgents(auto ? nil : store.manualAgents.isEmpty ? available : store.manualAgents) }
                )) {
                    Text("自动识别").tag(true)
                    Text("手动选择").tag(false)
                }.labelsHidden().pickerStyle(.segmented).frame(width: 190)
            }
            Text(store.automaticAgents ? "自动纳入新发现的日志和历史记录。点选任一智能体即可改为手动选择。" : "仅统计勾选的智能体，取消勾选会保留原始记录。")
                .foregroundStyle(.secondary).font(.callout)
            HStack {
                Text("已选 \(included.count) / \(keys.count)").fontWeight(.medium)
                Spacer()
                Button("恢复图标顺序") { store.resetOrder() }
                Button("仅选本机日志（\(store.snapshot.detected.count)）") {
                    store.setAgents(store.snapshot.detected)
                }.disabled(store.snapshot.detected.isEmpty)
                Button("全选") { store.setAgents(available) }
                Button("清空") { store.setAgents([]) }
            }.controlSize(.small)
            ScrollView {
                LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: 8) {
                    ForEach(keys, id: \.self) { key in
                        let active = included.contains(key)
                        Button {
                            store.setAgents(included.symmetricDifference([key]))
                        } label: {
                            HStack(spacing: 10) {
                                AgentIcon(key: key).frame(width: 26)
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(names[key] ?? key).fontWeight(.medium).lineLimit(1)
                                    Text(store.snapshot.detected.contains(key) ? "本机日志" : store.available.contains(key) ? "历史记录" : "暂未检测到")
                                        .font(.caption).foregroundStyle(.secondary)
                                }
                                Spacer()
                                Image(systemName: active ? "checkmark.circle.fill" : "circle")
                                    .foregroundStyle(active ? Color.ink : Color.secondary)
                            }
                            .padding(.horizontal, 12).frame(height: 48)
                            .background(active ? Color.blue.opacity(0.09) : .clear, in: .rect(cornerRadius: 11))
                            .glassInset(radius: 11).contentShape(Rectangle())
                        }.buttonStyle(.plain).accessibilityAddTraits(active ? .isSelected : [])
                    }
                }
            }
        }
    }
}

struct ToolDirectory: View {
    let snapshot: Snapshot
    @Binding var showing: Bool
    @State private var query = ""

    var body: some View {
        let tools = snapshot.tools.filter {
            query.isEmpty || $0.name.localizedCaseInsensitiveContains(query)
                || $0.command.localizedCaseInsensitiveContains(query)
        }
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Button("返回设置", systemImage: "chevron.left") { showing = false }.controlSize(.small)
                Text("工具与额度").font(.headline)
                Spacer()
                TextField("搜索工具、命令或服务", text: $query).frame(width: 185)
            }
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 9) {
                    let readings = snapshot.quotas.filter { query.isEmpty || $0.name.localizedCaseInsensitiveContains(query) }
                    let gaps = snapshot.quotaGaps.filter { query.isEmpty || $0.name.localizedCaseInsensitiveContains(query) }
                    if !readings.isEmpty || !gaps.isEmpty {
                        Text("账户额度 · 本机").font(.headline)
                        ForEach(readings.indices, id: \.self) { i in
                            let quota = readings[i]
                            HStack {
                                Text(quota.name).fontWeight(.medium).frame(width: 110, alignment: .leading)
                                Text(quota.window).foregroundStyle(.secondary)
                                Spacer()
                                ProgressView(value: Double(quota.used), total: 100).frame(width: 70)
                                Text("已用 \(quota.used)%").frame(width: 70, alignment: .trailing)
                                Text((quota.stale ? "旧读数 " : "") + quota.sampled)
                                    .foregroundStyle(.secondary).font(.caption)
                                    .frame(width: 120, alignment: .trailing)
                            }.monospacedDigit()
                        }
                        ForEach(gaps, id: \.name) { gap in
                            HStack {
                                Text(gap.name).fontWeight(.medium)
                                Spacer()
                                Text(gap.status).font(.callout).foregroundStyle(.secondary)
                            }
                        }
                        Divider().padding(.vertical, 4)
                    }
                    if !tools.isEmpty {
                        Text("命令检测 · \(tools.filter(\.found).count) / \(tools.count) 项").font(.headline)
                    } else if readings.isEmpty && gaps.isEmpty {
                        Text("没有匹配的工具或服务").foregroundStyle(.secondary)
                    }
                    ForEach(tools, id: \.name) { tool in
                        HStack {
                            Image(systemName: tool.found ? "checkmark.circle.fill" : "minus.circle")
                                .foregroundStyle(tool.found ? Color.ink : .secondary)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(tool.name).fontWeight(.medium)
                                Text(tool.command).font(.caption.monospaced()).foregroundStyle(.secondary)
                            }
                            Spacer()
                            Text(tool.found ? "已找到命令" : "未找到命令")
                            Text(tool.status).frame(width: 145, alignment: .trailing)
                        }.font(.callout).padding(.vertical, 3)
                        Divider()
                    }
                }.padding(12).glassInset()
            }
        }
    }
}
