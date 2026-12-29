import SwiftUI

struct Dashboard: View {
    @Bindable var store: Store
    var body: some View {
        @Bindable var exchange = store.fx
        let report = store.report
        let total = report.sum
        VStack(spacing: 12) {
            if store.visibleAgents.isEmpty && !store.busy {
                Button("当前范围没有智能体 · 打开设置", systemImage: "gearshape") { store.settings = true }
                    .buttonStyle(.borderless).frame(height: 37)
            } else {
                AgentPicker(store: store)
            }
            VStack(spacing: 12) {
                HStack {
                    Text("用量概览").font(.headline)
                    Picker("显示币种", selection: $exchange.yuan) {
                        Text("美元").tag(false)
                        Text("人民币").tag(true)
                    }.labelsHidden().pickerStyle(.segmented).controlSize(.small).frame(width: 113)
                        .help(store.fx.status)
                    Spacer()
                    if store.selected.isEmpty {
                        Picker("时段", selection: $store.days) {
                            Text("今天").tag(1)
                            Text("近 7 天").tag(7)
                            Text("近 30 天").tag(30)
                            Text("全部").tag(0)
                        }.labelsHidden().pickerStyle(.segmented).frame(width: 267).controlSize(.small)
                    } else {
                        Button(store.selected, systemImage: "xmark.circle.fill") { store.selected = "" }
                            .help("清除日期筛选")
                    }
                }
                HStack(alignment: .bottom, spacing: 12) {
                    Metric(label: "Token 总量", value: store.countStyle.tokens(total.tokens), size: 27)
                        .foregroundStyle(Color.ink).help(total.tokens.formatted())
                    Metric(label: "API 估值", value: total.tokens > 0 && total.tokens == total.unknown ? "待定价" : store.fx.money(total.cost), size: 22)
                        .frame(width: 145)
                    Metric(label: "用量记录", value: store.countStyle.records(total.requests), size: 18)
                    Metric(label: "缓存命中率", value: total.hit, size: 18)
                }
                HStack(spacing: 8) {
                    if store.activeSources.isEmpty && store.source.isEmpty {
                        Text("本机统计")
                        Spacer()
                        Button("接入远程来源") {
                            store.openRemoteSettings = true
                            store.settings = true
                        }.buttonStyle(.borderless)
                    } else if store.source == "local" {
                        Text("仅本机 · 已排除 \(store.activeSources.count) 个远程来源")
                        Spacer()
                    } else if !store.source.isEmpty {
                        let dates = report.daily.keys.sorted()
                        let latest = report.lastSourceDay[store.source]
                        Text(store.sourceName(store.source)).foregroundStyle(Color.ink)
                        if total.tokens > 0 && !dates.isEmpty {
                            Text("·  \(dates.first!) 至 \(dates.last!)  ·  \(dates.count) 个活跃日")
                        } else if let latest {
                            Text("·  本期无记录，最近 \(latest)")
                        } else {
                            Text("·  所选智能体无记录")
                        }
                        Spacer()
                        if total.tokens == 0 && latest != nil && (store.days != 0 || !store.selected.isEmpty) {
                            Button("看全部历史") { store.days = 0; store.selected = "" }.buttonStyle(.borderless)
                        }
                    } else {
                        let localTokens = report.sourceTokens["local"] ?? 0
                        let breakdown = store.activeSources
                            .map { "\($0.name)：\(store.countStyle.tokens(report.sourceTokens[$0.id] ?? 0))" }
                            .joined(separator: "\n")
                        Text("本机 \(store.countStyle.tokens(localTokens))")
                        if store.activeSources.count == 1, let single = store.activeSources.first {
                            let val = report.sourceTokens[single.id] ?? 0
                            if val > 0 {
                                Text("\(single.name) \(store.countStyle.tokens(val))").foregroundStyle(Color.ink).lineLimit(1)
                            } else if let latest = report.lastSourceDay[single.id] {
                                Text("·  本期 \(single.name) 为 0，最近 \(latest)").lineLimit(1)
                            } else {
                                Text("·  所选智能体无 \(single.name) 记录").lineLimit(1)
                            }
                        } else {
                            if report.remoteTokens > 0 {
                                Text("远程(\(store.activeSources.count)) \(store.countStyle.tokens(report.remoteTokens))")
                                    .foregroundStyle(Color.ink)
                                    .help(breakdown)
                            } else if let latest = report.lastRemoteDay {
                                Text("·  本期远程为 0，最近 \(latest)").help(breakdown)
                            } else {
                                Text("·  所选智能体无远程记录").help(breakdown)
                            }
                        }
                        Spacer()
                        if report.lastRemoteDay != nil && report.remoteTokens == 0 && (store.days != 0 || !store.selected.isEmpty) {
                            Button("看全部历史") { store.days = 0; store.selected = "" }.buttonStyle(.borderless)
                        }
                    }
                }.font(.caption).foregroundStyle(.secondary).monospacedDigit().frame(height: 14).padding(.top, -6)
                Divider()
                Heatmap(calendar: store.calendar, fx: store.fx, countStyle: store.countStyle, daily: report.daily, selected: $store.selected)
            }
            .padding(14)
            .glassInset()
            Button {
                store.expanded.toggle()
            } label: {
                HStack(spacing: 5) {
                    Text(store.expanded ? "收起明细" : "展开用量明细")
                    Image(systemName: store.expanded ? "chevron.up" : "chevron.down")
                }
                .font(.caption.weight(.medium))
                .foregroundStyle(Color.ink)
                .frame(maxWidth: .infinity).frame(height: 18)
                .contentShape(Rectangle())
            }.buttonStyle(.plain)
            if store.expanded {
                Ranking(store: store, report: report)
                HStack {
                    if total.unknown > 0 {
                        Button { store.openPricing(missing: true) } label: {
                            Label("\(store.countStyle.tokens(total.unknown)) Token 待定价 · 未计入估值",systemImage: "tag")
                        }.buttonStyle(.borderless).help("未计入 API 估值，点击设置价格")
                    } else if store.fx.yuan {
                        Text(store.fx.status).monospacedDigit().help("Frankfurter · 以最近参考汇率换算全部历史")
                    } else { Label("已按当前单价估算", systemImage: "checkmark.circle") }
                    Spacer()
                    Text(store.group == 2 ? "会话已匿名 · 早期仅有汇总" : "估值含 Free 模型，仅供参考")
                }.font(.caption).foregroundStyle(.secondary)
            }
        }
    }
}

private struct Metric: View {
    let label: String
    let value: String
    let size: CGFloat
    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(label).foregroundStyle(Color.secondary).font(.callout)
            Text(value).font(.system(size: size, weight: .semibold, design: .rounded))
                .monospacedDigit().lineLimit(1).minimumScaleFactor(0.66).frame(height: 32)
        }.frame(maxWidth: .infinity, alignment: .leading)
    }
}
