import SwiftUI

struct Ranking: View {
    @Bindable var store: Store
    let report: Report
    @State private var hovered: String?

    var body: some View {
        VStack(spacing: 6) {
            HStack(spacing: 10) {
                Picker("分布",selection:$store.group) {
                    Text("智能体").tag(0)
                    Text("模型").tag(1)
                    Text("会话").tag(2)
                }.pickerStyle(.segmented).labelsHidden().frame(width: 183).controlSize(.small)
                Spacer()
                Text("Token").frame(width: 72, alignment: .trailing)
                Text("占比").frame(width: 51, alignment: .trailing)
                Text("API 估值").frame(width: 90, alignment: .trailing)
            }.font(.caption).foregroundStyle(.secondary).padding(.horizontal, 8)
            ScrollView {
                LazyVStack(spacing: 1) {
                    ForEach(report.ranking, id: \.self) { name in
                        if let item = report.groups[name] {
                            let share = Double(item.tokens) / Double(max(1, report.sum.tokens))
                            let agent = names.first { $0.value == name }?.key ?? name
                            let row = HStack(spacing: 10) {
                                HStack(spacing: 7) {
                                    if store.group == 0 {
                                        AgentIcon(key: agent).scaleEffect(0.8).frame(width: 20, height: 20)
                                    }
                                    Text(name).lineLimit(1).truncationMode(.middle)
                                }.frame(width: store.group == 0 ? 153 : 185, alignment: .leading)
                                GeometryReader { geo in
                                    Capsule().fill(.secondary.opacity(0.12))
                                        .overlay(alignment: .leading) {
                                            Capsule().fill(Color.barBlue)
                                                .frame(width: share > 0 ? max(2,share * geo.size.width) : 0)
                                        }
                                }.frame(height: 6)
                                Text(store.countStyle.tokens(item.tokens)).lineLimit(1).minimumScaleFactor(0.78).fontWeight(.medium).frame(width: 72, alignment: .trailing)
                                Text(share,format:.percent.precision(.fractionLength(1))).foregroundStyle(.secondary).frame(width: 51, alignment: .trailing)
                                Text(item.unknown == item.tokens && item.tokens > 0 ? "待定价" : store.fx.money(item.cost) + (item.unknown > 0 ? "*" : ""))
                                    .lineLimit(1).minimumScaleFactor(0.75).frame(width: 90, alignment: .trailing)
                            }.font(.callout).monospacedDigit().padding(.horizontal, 8).frame(height: 30)
                                .background(hovered == name ? Color.blue.opacity(0.1) : Color.clear, in: .rect(cornerRadius: 7))
                                .contentShape(Rectangle())
                                .onHover { over in hovered = over ? name : nil }
                                .help("\(name) · \(item.tokens.formatted()) Token · \(item.requests.formatted()) 条记录 · 缓存 \(item.hit)" + (store.group == 0 ? " · 点击查看模型" : ""))
                            if store.group == 0 {
                                Button {
                                    store.showModels(for: agent)
                                } label: { row }.buttonStyle(.plain)
                            } else { row }
                        }
                    }
                }
            }.id("\(store.group)-\(store.selected)-\(store.agent)-\(store.days)-\(store.source)")
            .overlay {
                if report.ranking.isEmpty {
                    Label(store.busy ? "正在汇总本机用量…" : "所选时段暂无用量", systemImage: "chart.bar")
                        .foregroundStyle(.secondary)
                }
            }
        }
    }
}
