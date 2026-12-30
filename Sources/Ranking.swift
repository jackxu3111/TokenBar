import SwiftUI

struct Ranking: View {
    let store: Store
    let report: Report

    var body: some View {
        VStack(spacing: 6) {
            HStack(spacing: 10) {
                Picker("分布", selection: Binding(get: { store.group }, set: store.selectGroup)) {
                    Text("项目").tag(3)
                    Text("智能体").tag(0)
                    Text("模型").tag(1)
                    Text("会话").tag(2)
                }.pickerStyle(.segmented).labelsHidden().frame(width: 224).controlSize(.small)
                Spacer(minLength: 0)
                sortButton("Token", cost: false).frame(width: 72, alignment: .trailing)
                Text("占比").frame(width: 51, alignment: .trailing)
                sortButton("API 估值", cost: true).frame(width: 90, alignment: .trailing)
            }.font(.caption).foregroundStyle(.secondary).padding(.horizontal, 8)
            ScrollView {
                LazyVStack(spacing: 1) {
                    ForEach(report.ranking, id: \.self) { key in
                        if let item = report.groups[key] {
                            if report.firstAfterPins == key { Divider() }
                            RankingRow(store: store, key: key, item: item, total: report.sum.tokens,
                                       agents: report.projectAgents[key] ?? [:], projectName: report.projectNames?[key])
                        }
                    }
                }
            }
            .id("\(store.group)-\(store.selected)-\(store.agent)-\(store.days)-\(store.source)-\(store.projectScope)-\(store.sortByCost)")
            .id(store.pinnedProjects)
            .id(store.projectAliases)
            .overlay {
                if report.ranking.isEmpty {
                    Label(store.busy ? "正在汇总本机用量…" : "所选时段暂无用量", systemImage: "chart.bar")
                        .foregroundStyle(.secondary)
                }
            }
        }
    }

    private func sortButton(_ title: String, cost: Bool) -> some View {
        let active = store.sortByCost == cost
        return Button { store.sortByCost = cost } label: {
            Text(active ? title + " ↓" : title)
                .foregroundStyle(active ? Color.ink : .secondary)
                .frame(height: 20).contentShape(Rectangle())
        }.buttonStyle(.plain).accessibilityAddTraits(active ? .isSelected : [])
            .help("按\(title)降序排列")
    }
}

private struct RankingRow: View {
    let store: Store
    let key: String
    let item: Total
    let total: Int
    let agents: [String: Int]
    let projectName: String?
    @State private var hovered = false

    private var title: String {
        switch store.group {
        case 0: return names[key] ?? key
        case 2:
            let parts = key.components(separatedBy: "\t")
            if parts.count >= 3 {
                let origin = parts[0], app = parts[1], session = parts[2]
                return "\(store.sourceName(origin)) · \(names[app] ?? app) · \(session.isEmpty ? "会话未知" : session)"
            }
            let app = parts[0], session = parts.count > 1 ? parts[1] : ""
            let missingLabel = (!store.source.isEmpty && store.source != "local") ? "会话未知" : "历史汇总"
            return (names[app] ?? app) + " · " + (session.isEmpty ? missingLabel : session)
        case 3: return projectName ?? projectDisplayName(key, projects: store.snapshot.projects, aliases: store.projectAliases)
        default: return key
        }
    }

    private var projectType: String {
        if key.isEmpty { return "未归类（含历史汇总或无目录记录）" }
        switch store.snapshot.projects[key]?.kind {
        case "git": return "Git 仓库"
        case "gcp": return "GCP 云端项目"
        default: return "工作目录（按启动目录统计，可能包含多个项目）"
        }
    }

    private func tooltip(_ name: String) -> String {
        let summary = "\(name) · \(item.tokens.formatted()) Token · \(item.requests.formatted()) 条记录 · 缓存命中率 \(item.hit)"
        guard store.group == 3 else { return summary + (store.group == 0 ? " · 点击查看模型" : "") }
        let top = agents.sorted { $0.value == $1.value ? $0.key < $1.key : $0.value > $1.value }
            .prefix(2).map { "\(names[$0.key] ?? $0.key) \(store.countStyle.tokens($0.value))" }
        var lines = [summary, projectType]
        if let alias = store.projectAliases[key], let original = store.snapshot.projects[key]?.name,
           !original.isEmpty && original != alias {
            lines.append("原名：\(original)")
        }
        lines.append(top.joined(separator: " · "))
        return lines.joined(separator: "\n")
    }

    @ViewBuilder private var projectMenu: some View {
        let index = store.pinnedProjects.firstIndex(of: key)
        Button(index == nil ? "置顶到顶部" : "取消置顶") { store.togglePinProject(key) }
        if let index {
            if index > 0 { Button("上移一位") { store.movePinnedProject(key, by: -1) } }
            if index + 1 < store.pinnedProjects.count { Button("下移一位") { store.movePinnedProject(key, by: 1) } }
        }
        Divider()
        Button("自定义名称…") { store.openProjectManager(editing: key) }
        if store.projectAliases[key] != nil {
            Button("恢复原名") { store.setProjectAlias("", for: key) }
        }
    }

    var body: some View {
        let project = store.group == 3
        let unknown = project && key.isEmpty
        let name = title
        let share = Double(item.tokens) / Double(max(1, total))
        let row = HStack(spacing: 10) {
            HStack(spacing: 7) {
                if store.group == 0 {
                    AgentIcon(key: key).scaleEffect(0.8).frame(width: 20, height: 20)
                } else if project {
                    Image(systemName: unknown ? "circle.dashed" : store.isProjectPinned(key) ? "pin.fill" : "folder")
                        .foregroundStyle(unknown ? Color.secondary : Color.ink)
                        .frame(width: 20).accessibilityHidden(true)
                }
                if project && !unknown {
                    ViewThatFits(in: .horizontal) {
                        Text(name).fixedSize()
                        Text(name).font(.caption).fixedSize()
                        Text("项目 · \(projectCode(key, projects: store.snapshot.projects))")
                            .lineLimit(1).minimumScaleFactor(0.8)
                    }
                } else {
                    Text(name).lineLimit(1).truncationMode(.middle).minimumScaleFactor(0.88)
                }
            }.frame(width: store.group == 0 ? 153 : 185, alignment: .leading)
            GeometryReader { geo in
                Capsule().fill(.secondary.opacity(0.12))
                    .overlay(alignment: .leading) {
                        Capsule().fill(unknown ? AnyShapeStyle(Color.secondary.opacity(0.35)) : AnyShapeStyle(Color.barBlue))
                            .frame(width: share > 0 ? max(2, share * geo.size.width) : 0)
                    }
            }.frame(height: 6)
            Text(store.countStyle.tokens(item.tokens)).lineLimit(1).minimumScaleFactor(0.78)
                .fontWeight(.medium).frame(width: 72, alignment: .trailing)
            Text(share, format: .percent.precision(.fractionLength(1))).foregroundStyle(.secondary)
                .frame(width: 51, alignment: .trailing)
            Text(item.unknown == item.tokens && item.tokens > 0 ? "待定价" : store.fx.money(item.cost) + (item.unknown > 0 ? "*" : ""))
                .lineLimit(1).minimumScaleFactor(0.75).frame(width: 90, alignment: .trailing)
        }.font(.callout).monospacedDigit().padding(.horizontal, 8).frame(height: 27)
            .background(hovered ? Color.blue.opacity(0.1) : Color.clear, in: .rect(cornerRadius: 7))
            .contentShape(Rectangle()).onHover { hovered = $0 }.help(tooltip(name))
        if unknown { Divider() }
        if project || store.group == 0 {
            let button = Button {
                if project { store.focusProject(key) } else { store.showModels(for: key) }
            } label: { row }.buttonStyle(.plain)
            if project && !unknown {
                button.contextMenu { projectMenu }
            } else { button }
        } else { row }
    }
}
