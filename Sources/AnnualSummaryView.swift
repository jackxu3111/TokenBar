import SwiftUI
import UniformTypeIdentifiers

struct AnnualEntryBanner: View {
    let store: Store
    let teaser: AnnualBannerTeaser
    @State private var hovered = false

    var body: some View {
        Button {
            store.openAnnualSummary()
        } label: {
            HStack(spacing: 10) {
                ZStack {
                    RoundedRectangle(cornerRadius: 8.5, style: .continuous)
                        .fill(
                            LinearGradient(
                                colors: [Color(red: 0.24, green: 0.56, blue: 0.98), Color.ink],
                                startPoint: .topLeading,
                                endPoint: .bottomTrailing
                            )
                        )
                        .frame(width: 30, height: 30)
                    Image(systemName: "sparkles")
                        .font(.system(size: 13.5, weight: .semibold))
                        .foregroundStyle(.white)
                }
                VStack(alignment: .leading, spacing: 1.5) {
                    HStack(spacing: 5) {
                        Text("2026 年度 AI 用量总结")
                            .font(.system(size: 13, weight: .semibold))
                            .foregroundStyle(Color(red: 0.06, green: 0.14, blue: 0.30))
                        Text(teaser.window.isFinal ? "完整年度" : "限时开放")
                            .font(.system(size: 9.5, weight: .semibold))
                            .foregroundStyle(Color.ink)
                            .padding(.horizontal, 5.5)
                            .padding(.vertical, 1)
                            .background(Color.ink.opacity(0.11), in: Capsule())
                    }
                    HStack(spacing: 5) {
                        if teaser.tokens > 0 {
                            Text("已累计 \(store.countStyle.tokens(teaser.tokens)) Token")
                                .monospacedDigit()
                        } else {
                            Text(teaser.window.teaserExpiry)
                        }
                        if teaser.scopeLabel != "全部来源" {
                            Text("· \(teaser.scopeLabel)")
                        }
                    }
                    .font(.caption)
                    .foregroundStyle(Color(red: 0.22, green: 0.31, blue: 0.46))
                    .lineLimit(1)
                }
                Spacer(minLength: 6)
                HStack(spacing: 3) {
                    Text("查看回顾")
                    Image(systemName: "arrow.right")
                        .font(.system(size: 9.5, weight: .bold))
                }
                .font(.system(size: 11.5, weight: .semibold))
                .foregroundStyle(.white)
                .padding(.horizontal, 10)
                .padding(.vertical, 5.5)
                .background(Color.barBlue, in: Capsule())
                .shadow(color: Color.ink.opacity(hovered ? 0.32 : 0.18), radius: hovered ? 6 : 3, y: 2)
            }
            .padding(.horizontal, 10)
            .frame(height: 48)
            .background {
                RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .fill(
                        LinearGradient(
                            colors: [
                                Color(red: 0.87, green: 0.93, blue: 1.0).opacity(hovered ? 0.98 : 0.95),
                                Color(red: 0.95, green: 0.98, blue: 1.0).opacity(hovered ? 0.96 : 0.92),
                                Color(red: 0.82, green: 0.90, blue: 1.0).opacity(hovered ? 0.94 : 0.90),
                            ],
                            startPoint: .topLeading,
                            endPoint: .bottomTrailing
                        )
                    )
            }
            .overlay {
                RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .strokeBorder(
                        LinearGradient(
                            colors: [.white.opacity(0.95), Color.ink.opacity(hovered ? 0.44 : 0.28), .white.opacity(0.85)],
                            startPoint: .topLeading,
                            endPoint: .bottomTrailing
                        ),
                        lineWidth: 1.15
                    )
            }
            .contentShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
        }
        .buttonStyle(.plain)
        .onHover { hovered = $0 }
        .accessibilityLabel("打开 2026 年度 AI 用量总结")
    }
}

struct AnnualHeaderPill: View {
    let store: Store

    var body: some View {
        Button {
            store.openAnnualSummary()
        } label: {
            HStack(spacing: 3) {
                Image(systemName: "sparkles")
                    .font(.system(size: 10, weight: .semibold))
                Text("2026 总结")
                    .font(.system(size: 11, weight: .semibold))
            }
            .foregroundStyle(Color.ink)
            .padding(.horizontal, 8)
            .padding(.vertical, 3.5)
            .background(
                LinearGradient(
                    colors: [Color(red: 0.85, green: 0.92, blue: 1.0), Color.white.opacity(0.9)],
                    startPoint: .topLeading,
                    endPoint: .bottomTrailing
                ),
                in: Capsule()
            )
            .overlay {
                Capsule().strokeBorder(Color.ink.opacity(0.28), lineWidth: 0.8)
            }
        }
        .buttonStyle(.plain)
        .fixedSize()
        .help("打开 2026 年度 AI 用量总结（限时开放至 1 月 7 日）")
    }
}

struct AnnualSummaryView: View {
    @Bindable var session: AnnualSession
    let onDismiss: () -> Void
    let checkActive: () -> Bool

    init(session: AnnualSession, onDismiss: @escaping () -> Void = {}, checkActive: @escaping () -> Bool = { true }) {
        self.session = session
        self.onDismiss = onDismiss
        self.checkActive = checkActive
    }
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private static let pageTitles = ["总账", "高光", "搭档", "版图", "纪念卡"]
    private static let weekdayLabels = ["一", "二", "三", "四", "五", "六", "日"]
    private static let heatmapPalette: [Color] = [
        0xDBEBFF, 0xBFDCFF, 0x9BC8FF, 0x74B2FF, 0x5099FA,
        0x327FEF, 0x1B66E0, 0x114FC3, 0x103CA0, 0x0C2974
    ].map { rgb in
        Color(
            red: Double(rgb >> 16) / 255,
            green: Double((rgb >> 8) & 255) / 255,
            blue: Double(rgb & 255) / 255
        )
    }

    private var summary: AnnualSummary { session.summary }

    var body: some View {
        VStack(spacing: 12) {
            header
            progressStrip
            ScrollView(.vertical, showsIndicators: false) {
                Group {
                    switch session.page {
                    case 0: page1Scale
                    case 1: page2PeakAndRhythm
                    case 2: page3PartnersAndEvolution
                    case 3: page4EfficiencyAndLandscape
                    default: page5PersonaAndShare
                    }
                }
                .frame(maxWidth: .infinity, alignment: .top)
                .id(session.page)
                .transition(reduceMotion ? .opacity : .opacity.combined(with: .scale(scale: 0.985)))
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            footerNav
        }
        .animation(reduceMotion ? nil : .easeOut(duration: 0.18), value: session.page)
        .onChange(of: session.anonymousProjects) { session.feedback = "" }
        .onChange(of: session.anonymousSources) { session.feedback = "" }
        .onChange(of: session.includeCost) { session.feedback = "" }
    }

    private var header: some View {
        HStack(spacing: 8) {
            CrystalMark(size: 26)
            Text("2026 年度总结")
                .font(.system(size: 18, weight: .bold))
                .foregroundStyle(Color(red: 0.06, green: 0.14, blue: 0.30))
                .fixedSize()
            Text(summary.window.coverageBadge)
                .font(.caption.weight(.medium))
                .foregroundStyle(Color.ink)
                .padding(.horizontal, 8)
                .padding(.vertical, 3)
                .background(Color.ink.opacity(0.1), in: Capsule())
                .fixedSize()
            Text(summary.scopeLabel)
                .font(.caption)
                .foregroundStyle(.secondary)
                .lineLimit(1)
            Spacer(minLength: 6)
            if session.scopeOptions.count > 1 {
                Picker("统计范围", selection: Binding(
                    get: { session.selectedScope },
                    set: { next in
                        if !session.selectScope(next) {
                            onDismiss()
                        }
                    }
                )) {
                    ForEach(session.scopeOptions) { option in
                        Text(option.label).tag(option.id)
                    }
                }
                .labelsHidden()
                .controlSize(.small)
                .frame(width: 118)
            }
            Button("关闭") {
                onDismiss()
            }
            .controlSize(.small)
            .fixedSize()
        }
    }

    private var progressStrip: some View {
        HStack(spacing: 8) {
            ForEach(0..<5, id: \.self) { index in
                let active = session.page == index
                let visited = session.page > index
                Button {
                    guard checkActive() else { return }
                    session.feedback = ""
                    session.page = index
                } label: {
                    VStack(spacing: 4) {
                        Capsule()
                            .fill(active ? Color.ink : visited ? Color.ink.opacity(0.45) : Color.ink.opacity(0.14))
                            .frame(height: 5)
                        Text("\(index + 1). \(Self.pageTitles[index])")
                            .font(.system(size: 10.5, weight: active ? .semibold : .regular))
                            .foregroundStyle(active ? Color.ink : .secondary)
                    }
                    .frame(maxWidth: .infinity)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
            }
            Text("\(session.page + 1) / 5")
                .font(.caption.weight(.semibold).monospacedDigit())
                .foregroundStyle(Color.ink)
                .frame(width: 34, alignment: .trailing)
        }
    }

    // MARK: - Page 1: Scale (One Primary Chart with Toggle)

    private var page1Scale: some View {
        VStack(spacing: 14) {
            VStack(alignment: .leading, spacing: 14) {
                HStack(alignment: .top) {
                    VStack(alignment: .leading, spacing: 3) {
                        Text("01 · 2026 蓝水晶总账")
                            .font(.caption.weight(.semibold))
                            .foregroundStyle(Color.ink)
                        Text("这一年，你与 AI 并肩消耗了")
                            .font(.callout)
                            .foregroundStyle(.secondary)
                    }
                    Spacer()
                    Text(summary.coverageSpanText)
                        .font(.caption.monospacedDigit())
                        .foregroundStyle(.secondary)
                        .padding(.horizontal, 9)
                        .padding(.vertical, 4)
                        .background(Color(red: 0.93, green: 0.96, blue: 1.0).opacity(0.88), in: Capsule())
                }

                HStack(alignment: .firstTextBaseline, spacing: 12) {
                    Text(summary.isEmpty ? "0" : session.frozenCountStyle.tokens(summary.total.tokens))
                        .font(.system(size: 48, weight: .bold, design: .rounded))
                        .foregroundStyle(Color.ink)
                        .monospacedDigit()
                        .lineLimit(1)
                        .minimumScaleFactor(0.65)
                    Text("Token")
                        .font(.title3.weight(.semibold))
                        .foregroundStyle(Color.ink.opacity(0.75))
                    Spacer()
                    VStack(alignment: .trailing, spacing: 2) {
                        Text("API 等价估值")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                        Text(summary.total.tokens > 0 && summary.total.tokens == summary.total.unknown
                             ? "待定价" : session.money(summary.total.cost))
                            .font(.system(size: 22, weight: .semibold, design: .rounded))
                            .monospacedDigit()
                    }
                }

                if summary.isEmpty {
                    Text("2026 年在当前来源与智能体范围内暂无有效 Token 记录。0 Token、Credits 或额度缓存不计入年度统计。")
                        .font(.callout)
                        .foregroundStyle(.secondary)
                        .padding(.vertical, 6)
                }

                LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 10), count: 4), spacing: 10) {
                    statTile(label: "活跃天数", value: "\(summary.activeDays) 天",
                             sub: summary.activeDays > 0 ? "日均 \(session.frozenCountStyle.tokens(summary.avgActiveDayTokens))" : "等待开启")
                    statTile(label: "最长连击", value: "\(summary.longestStreak) 天",
                             sub: streakRangeText)
                    statTile(label: "用量记录", value: session.frozenCountStyle.records(summary.total.requests),
                             sub: summary.sessionCount > 0 ? "\(session.frozenCountStyle.records(summary.sessionCount)) 个匿名会话" : "含按日汇总")
                    statTile(label: "缓存命中率", value: summary.cacheHitRate.map { "\(($0 * 100).formatted(.number.precision(.fractionLength(1))))%" } ?? "—",
                             sub: summary.total.cached > 0 ? "读取 \(session.frozenCountStyle.tokens(summary.total.cached))" : "暂无缓存读取")
                }
            }
            .padding(18)
            .annualCard()

            // Single spacious primary chart with switcher
            VStack(alignment: .leading, spacing: 14) {
                HStack {
                    Text(session.chartMode == 0 ? "月度走势（1 – 12 月）" : "2026 年度热力带")
                        .font(.headline)
                    if session.chartMode == 0, let peakM = summary.peakMonth {
                        Text("峰值 \(peakM) 月 · \(session.frozenCountStyle.tokens(summary.monthlyTokens[peakM - 1]))")
                            .font(.caption.weight(.medium))
                            .foregroundStyle(Color.ink)
                            .padding(.horizontal, 7)
                            .padding(.vertical, 2)
                            .background(Color.ink.opacity(0.09), in: Capsule())
                    }
                    Spacer()
                    Picker("主图", selection: $session.chartMode) {
                        Text("月度走势").tag(0)
                        Text("年度热力").tag(1)
                    }
                    .labelsHidden()
                    .pickerStyle(.segmented)
                    .controlSize(.small)
                    .frame(width: 148)
                }

                if session.chartMode == 0 {
                    monthlyBarChart
                } else {
                    VStack(alignment: .leading, spacing: 10) {
                        yearHeatmapStrip
                        HStack {
                            Text("覆盖 2026-01-01 至 2026-12-31（按统计时区归日）")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                            Spacer()
                            HStack(spacing: 3) {
                                Text("少").font(.caption2).foregroundStyle(.secondary)
                                ForEach([0, 2, 4, 6, 8, 9], id: \.self) { idx in
                                    RoundedRectangle(cornerRadius: 2)
                                        .fill(Self.heatmapPalette[idx])
                                        .frame(width: 9, height: 9)
                                }
                                Text("多").font(.caption2).foregroundStyle(.secondary)
                            }
                        }
                    }
                    .padding(.vertical, 24)
                }
            }
            .padding(18)
            .annualCard()
        }
    }

    private var streakRangeText: String {
        guard let start = summary.longestStreakStart, let end = summary.longestStreakEnd else { return "暂无连击" }
        return start == end ? String(start.suffix(5)) : "\(start.suffix(5)) 至 \(end.suffix(5))"
    }

    private var monthlyBarChart: some View {
        let maxVal = max(1, summary.monthlyTokens.max() ?? 1)
        return HStack(alignment: .bottom, spacing: 9) {
            ForEach(0..<12, id: \.self) { idx in
                let value = summary.monthlyTokens[idx]
                let isPeak = summary.peakMonth == idx + 1
                let ratio = value > 0 ? max(0.06, Double(value) / Double(maxVal)) : 0.0
                VStack(spacing: 6) {
                    Spacer(minLength: 0)
                    if isPeak && value > 0 {
                        Text(session.frozenCountStyle.tokens(value))
                            .font(.system(size: 9.5, weight: .semibold).monospacedDigit())
                            .foregroundStyle(Color.ink)
                            .lineLimit(1)
                            .minimumScaleFactor(0.6)
                    }
                    RoundedRectangle(cornerRadius: 5, style: .continuous)
                        .fill(value == 0 ? AnyShapeStyle(Color.secondary.opacity(0.14))
                              : isPeak ? AnyShapeStyle(Color.barBlue)
                              : AnyShapeStyle(Color.ink.opacity(0.55)))
                        .frame(height: value == 0 ? 5 : max(8, CGFloat(ratio) * 165))
                    Text("\(idx + 1)月")
                        .font(.system(size: 11, weight: isPeak ? .semibold : .regular))
                        .foregroundStyle(isPeak ? Color.ink : .secondary)
                }
                .frame(maxWidth: .infinity)
                .help("\(idx + 1)月：\(value.formatted()) Token")
            }
        }
        .frame(height: 214)
    }

    private var yearHeatmapStrip: some View {
        let days = Self.year2026Days
        let nonZero = summary.dailyTokens.values.filter { $0 > 0 }.sorted()
        let cuts = nonZero.isEmpty ? [] : (1..<Self.heatmapPalette.count).map {
            nonZero[(nonZero.count * $0 - 1) / Self.heatmapPalette.count]
        }
        return GeometryReader { geo in
            let pitch = geo.size.width / 53
            let cell = max(3, pitch - 1.8)
            ZStack(alignment: .topLeading) {
                ForEach(0..<days.count, id: \.self) { idx in
                    let key = days[idx]
                    if !key.isEmpty {
                        let v = summary.dailyTokens[key] ?? 0
                        let level = cuts.firstIndex { v <= $0 } ?? cuts.count
                        RoundedRectangle(cornerRadius: 2)
                            .fill(v == 0 ? Color.secondary.opacity(0.12) : Self.heatmapPalette[level])
                            .frame(width: cell, height: cell)
                            .offset(x: CGFloat(idx / 7) * pitch, y: CGFloat(idx % 7) * pitch)
                            .help("\(key)：\(v.formatted()) Token")
                    }
                }
            }
        }
        .frame(height: 112)
    }

    private static let year2026Days: [String] = {
        var cal = Calendar(identifier: .gregorian)
        cal.timeZone = TimeZone(identifier: "UTC")!
        guard let jan1 = AnnualWindow.parseDay("2026-01-01") else { return [] }
        let lead = (cal.component(.weekday, from: jan1) + 5) % 7
        var result = Array(repeating: "", count: lead)
        for dayOffset in 0..<365 {
            guard let d = cal.date(byAdding: .day, value: dayOffset, to: jan1) else { continue }
            result.append(dayKey(d, calendar: cal))
        }
        return result
    }()

    // MARK: - Page 2: Peak & Rhythm

    private var page2PeakAndRhythm: some View {
        VStack(spacing: 14) {
            VStack(alignment: .leading, spacing: 3) {
                Text("02 · 年度高光与节奏")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(Color.ink)
                Text("那些火力全开的日子，与你最顺手的开发节律")
                    .font(.callout)
                    .foregroundStyle(.secondary)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 4)

            HStack(spacing: 14) {
                peakDayCard
                heaviestSessionCard
            }

            VStack(alignment: .leading, spacing: 14) {
                HStack {
                    Text("星期节奏分布（周一 – 周日）")
                        .font(.headline)
                    if let wd = summary.busiestWeekday {
                        Text("周\(Self.weekdayLabels[wd])最拼")
                            .font(.caption.weight(.medium))
                            .foregroundStyle(Color.ink)
                            .padding(.horizontal, 7)
                            .padding(.vertical, 2)
                            .background(Color.ink.opacity(0.09), in: Capsule())
                    }
                    Spacer()
                    Text("周末占比 \((summary.weekendShare * 100).formatted(.number.precision(.fractionLength(1))))%")
                        .font(.callout.monospacedDigit())
                        .foregroundStyle(.secondary)
                }

                weekdayBarChart

                HStack(spacing: 12) {
                    miniPill(label: "日均活跃用量", value: "\(session.frozenCountStyle.tokens(summary.avgActiveDayTokens)) Token")
                    miniPill(
                        label: "工作日 vs 周末",
                        value: "\(Int(((1 - summary.weekendShare) * 100).rounded()))% / \(Int((summary.weekendShare * 100).rounded()))%"
                    )
                    miniPill(label: "峰值月", value: summary.peakMonth.map { "\($0) 月" } ?? "—")
                }
            }
            .padding(18)
            .annualCard()
        }
    }

    private var peakDayCard: some View {
        VStack(alignment: .leading, spacing: 10) {
            Label("全年最猛一天", systemImage: "flame.fill")
                .font(.headline)
                .foregroundStyle(Color.ink)
            if let peak = summary.peakDay {
                Text(peak.day)
                    .font(.system(size: 25, weight: .bold, design: .rounded).monospacedDigit())
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Text(session.frozenCountStyle.tokens(peak.tokens))
                        .font(.system(size: 34, weight: .bold, design: .rounded).monospacedDigit())
                        .foregroundStyle(Color.ink)
                    Text("Token")
                        .font(.callout.weight(.medium))
                        .foregroundStyle(.secondary)
                }
                Text("占全年 \((peak.shareOfYear * 100).formatted(.number.precision(.fractionLength(1))))% · \(session.frozenCountStyle.records(peak.requests)) 条记录")
                    .font(.callout)
                    .foregroundStyle(.secondary)
                Spacer(minLength: 0)
                HStack(spacing: 6) {
                    if !peak.topAgentKey.isEmpty {
                        AgentIcon(key: peak.topAgentKey).scaleEffect(0.75).frame(width: 18, height: 18)
                        Text(peak.topAgentName).font(.caption.weight(.medium))
                    }
                    if !peak.topModel.isEmpty {
                        Text("· \(peak.topModel)")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                            .lineLimit(1)
                    }
                }
                .padding(.horizontal, 9)
                .padding(.vertical, 5)
                .background(Color(red: 0.93, green: 0.96, blue: 1.0).opacity(0.88), in: Capsule())
            } else {
                Text("暂无高光日期")
                    .font(.title3.weight(.semibold))
                    .foregroundStyle(.secondary)
                Spacer()
            }
        }
        .padding(18)
        .frame(maxWidth: .infinity, minHeight: 224, maxHeight: 224, alignment: .topLeading)
        .annualCard()
    }

    private var heaviestSessionCard: some View {
        VStack(alignment: .leading, spacing: 10) {
            Label(summary.heaviestSession != nil ? "最大可识别会话" : "日均输出基准",
                  systemImage: summary.heaviestSession != nil ? "bolt.fill" : "chart.bar.fill")
                .font(.headline)
                .foregroundStyle(Color.ink)
            if let s = summary.heaviestSession {
                Text(s.day)
                    .font(.system(size: 25, weight: .bold, design: .rounded).monospacedDigit())
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Text(session.frozenCountStyle.tokens(s.tokens))
                        .font(.system(size: 34, weight: .bold, design: .rounded).monospacedDigit())
                        .foregroundStyle(Color.ink)
                    Text("Token")
                        .font(.callout.weight(.medium))
                        .foregroundStyle(.secondary)
                }
                Text("\(session.frozenCountStyle.records(s.requests)) 条记录 · 已匿名保护会话 ID")
                    .font(.callout)
                    .foregroundStyle(.secondary)
                Spacer(minLength: 0)
                HStack(spacing: 6) {
                    AgentIcon(key: s.app).scaleEffect(0.75).frame(width: 18, height: 18)
                    Text(s.agentName).font(.caption.weight(.medium))
                    if !s.model.isEmpty {
                        Text("· \(s.model)")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                            .lineLimit(1)
                    }
                }
                .padding(.horizontal, 9)
                .padding(.vertical, 5)
                .background(Color(red: 0.93, green: 0.96, blue: 1.0).opacity(0.88), in: Capsule())
            } else {
                Text("历史汇总")
                    .font(.system(size: 24, weight: .bold, design: .rounded))
                    .foregroundStyle(.secondary)
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Text(session.frozenCountStyle.tokens(summary.avgActiveDayTokens))
                        .font(.system(size: 34, weight: .bold, design: .rounded).monospacedDigit())
                        .foregroundStyle(Color.ink)
                    Text("Token / 天")
                        .font(.callout)
                        .foregroundStyle(.secondary)
                }
                Text(summary.peakDay.map {
                    let ratio = summary.avgActiveDayTokens > 0 ? Double($0.tokens) / Double(summary.avgActiveDayTokens) : 0
                    return "峰值日是活跃日均值的 \(ratio.formatted(.number.precision(.fractionLength(1)))) 倍"
                } ?? "早期汇总记录不包含独立会话 ID")
                .font(.callout)
                .foregroundStyle(.secondary)
                Spacer(minLength: 0)
            }
        }
        .padding(18)
        .frame(maxWidth: .infinity, minHeight: 224, maxHeight: 224, alignment: .topLeading)
        .annualCard()
    }

    private var weekdayBarChart: some View {
        let maxVal = max(1, summary.weekdayTokens.max() ?? 1)
        return HStack(alignment: .bottom, spacing: 16) {
            ForEach(0..<7, id: \.self) { idx in
                let value = summary.weekdayTokens[idx]
                let isPeak = summary.busiestWeekday == idx
                let isWeekend = idx >= 5
                let ratio = value > 0 ? max(0.08, Double(value) / Double(maxVal)) : 0
                VStack(spacing: 6) {
                    Spacer(minLength: 0)
                    Text(value > 0 ? session.frozenCountStyle.tokens(value) : "—")
                        .font(.system(size: 10.5, weight: isPeak ? .semibold : .regular).monospacedDigit())
                        .foregroundStyle(isPeak ? Color.ink : .secondary)
                        .lineLimit(1)
                        .minimumScaleFactor(0.75)
                    RoundedRectangle(cornerRadius: 6, style: .continuous)
                        .fill(value == 0 ? AnyShapeStyle(Color.secondary.opacity(0.14))
                              : isPeak ? AnyShapeStyle(Color.barBlue)
                              : isWeekend ? AnyShapeStyle(Color(red: 0.35, green: 0.62, blue: 0.96).opacity(0.78))
                              : AnyShapeStyle(Color.ink.opacity(0.45)))
                        .frame(height: value == 0 ? 5 : max(8, CGFloat(ratio) * 140))
                    Text("周\(Self.weekdayLabels[idx])")
                        .font(.caption.weight(isPeak ? .semibold : .regular))
                        .foregroundStyle(isPeak ? Color.ink : .secondary)
                }
                .frame(maxWidth: .infinity)
            }
        }
        .frame(height: 192)
    }

    // MARK: - Page 3: Partners & Evolution

    private var page3PartnersAndEvolution: some View {
        VStack(spacing: 14) {
            VStack(alignment: .leading, spacing: 3) {
                Text("03 · 年度主力搭档与进化史")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(Color.ink)
                Text("共协作 \(summary.activeAgentCount) 款智能体、\(summary.activeModelCount) 个模型")
                    .font(.callout)
                    .foregroundStyle(.secondary)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 4)

            HStack(spacing: 14) {
                VStack(alignment: .leading, spacing: 12) {
                    Text("本命智能体 Top 4").font(.headline)
                    if summary.topAgents.isEmpty {
                        Text("暂无智能体记录").font(.callout).foregroundStyle(.secondary)
                        Spacer()
                    } else {
                        ForEach(Array(summary.topAgents.enumerated()), id: \.offset) { idx, item in
                            VStack(alignment: .leading, spacing: 5) {
                                HStack(spacing: 8) {
                                    Text("#\(idx + 1)")
                                        .font(.caption.weight(.bold).monospacedDigit())
                                        .foregroundStyle(idx == 0 ? Color.ink : .secondary)
                                        .frame(width: 20, alignment: .leading)
                                    AgentIcon(key: item.key).scaleEffect(0.82).frame(width: 20, height: 20)
                                    Text(item.name).font(.callout.weight(idx == 0 ? .semibold : .regular)).lineLimit(1)
                                    Spacer()
                                    Text(session.frozenCountStyle.tokens(item.tokens))
                                        .font(.caption.weight(.semibold).monospacedDigit())
                                    Text("\((item.share * 100).formatted(.number.precision(.fractionLength(1))))%")
                                        .font(.caption.monospacedDigit())
                                        .foregroundStyle(.secondary)
                                        .frame(width: 44, alignment: .trailing)
                                }
                                GeometryReader { geo in
                                    ZStack(alignment: .leading) {
                                        Capsule().fill(Color.ink.opacity(0.08))
                                        Capsule()
                                            .fill(idx == 0 ? AnyShapeStyle(Color.barBlue) : AnyShapeStyle(Color.ink.opacity(0.42)))
                                            .frame(width: max(4, geo.size.width * CGFloat(item.share)))
                                    }
                                }
                                .frame(height: 6)
                            }
                        }
                        Spacer(minLength: 0)
                    }
                }
                .padding(16)
                .frame(maxWidth: .infinity, minHeight: 262, maxHeight: 262, alignment: .topLeading)
                .annualCard()

                VStack(alignment: .leading, spacing: 12) {
                    Text("年度主力模型 Top 4").font(.headline)
                    if summary.topModels.isEmpty {
                        Text("暂无模型记录").font(.callout).foregroundStyle(.secondary)
                        Spacer()
                    } else {
                        ForEach(Array(summary.topModels.enumerated()), id: \.offset) { idx, item in
                            VStack(alignment: .leading, spacing: 5) {
                                HStack(spacing: 6) {
                                    Text("#\(idx + 1)")
                                        .font(.caption.weight(.bold).monospacedDigit())
                                        .foregroundStyle(idx == 0 ? Color.ink : .secondary)
                                        .frame(width: 20, alignment: .leading)
                                    Text(item.name)
                                        .font(.system(.callout, design: .monospaced).weight(idx == 0 ? .semibold : .regular))
                                        .lineLimit(1)
                                        .truncationMode(.middle)
                                    Spacer()
                                    Text(session.frozenCountStyle.tokens(item.tokens))
                                        .font(.caption.weight(.semibold).monospacedDigit())
                                    Text("\((item.share * 100).formatted(.number.precision(.fractionLength(1))))%")
                                        .font(.caption.monospacedDigit())
                                        .foregroundStyle(.secondary)
                                        .frame(width: 44, alignment: .trailing)
                                }
                                GeometryReader { geo in
                                    ZStack(alignment: .leading) {
                                        Capsule().fill(Color.ink.opacity(0.08))
                                        Capsule()
                                            .fill(idx == 0 ? AnyShapeStyle(Color.barBlue) : AnyShapeStyle(Color.ink.opacity(0.42)))
                                            .frame(width: max(4, geo.size.width * CGFloat(item.share)))
                                    }
                                }
                                .frame(height: 6)
                            }
                        }
                        Spacer(minLength: 0)
                    }
                }
                .padding(16)
                .frame(maxWidth: .infinity, minHeight: 262, maxHeight: 262, alignment: .topLeading)
                .annualCard()
            }

            VStack(alignment: .leading, spacing: 12) {
                HStack {
                    Text("Q1 → Q4 主力工具进化史")
                        .font(.headline)
                    Spacer()
                    Text("每季用量第一的智能体与模型")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                HStack(spacing: 12) {
                    ForEach(summary.quarters, id: \.quarter) { q in
                        VStack(alignment: .leading, spacing: 8) {
                            HStack {
                                Text("Q\(q.quarter)")
                                    .font(.system(size: 13.5, weight: .bold))
                                    .foregroundStyle(q.tokens > 0 ? Color.ink : .secondary)
                                Spacer()
                                if q.tokens > 0 {
                                    Text("\(q.activeDays)天")
                                        .font(.caption2.monospacedDigit())
                                        .foregroundStyle(.secondary)
                                }
                            }
                            if q.tokens > 0 {
                                HStack(spacing: 6) {
                                    AgentIcon(key: q.topAgentKey).scaleEffect(0.85).frame(width: 22, height: 22)
                                    Text(q.topAgentName)
                                        .font(.callout.weight(.semibold))
                                        .lineLimit(1)
                                }
                                Text(q.topModel.isEmpty ? "—" : q.topModel)
                                    .font(.system(size: 10.5, design: .monospaced))
                                    .foregroundStyle(.secondary)
                                    .lineLimit(2)
                                    .minimumScaleFactor(0.8)
                                Spacer(minLength: 0)
                                Text(session.frozenCountStyle.tokens(q.tokens) + " Token")
                                    .font(.caption.weight(.semibold).monospacedDigit())
                                    .foregroundStyle(Color.ink)
                            } else {
                                Spacer(minLength: 0)
                                Text("本季暂无记录")
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                                Spacer(minLength: 0)
                            }
                        }
                        .padding(13)
                        .frame(maxWidth: .infinity, minHeight: 158, maxHeight: 158, alignment: .topLeading)
                        .background(
                            RoundedRectangle(cornerRadius: 12, style: .continuous)
                                .fill(q.tokens > 0 ? Color(red: 0.94, green: 0.97, blue: 1.0).opacity(0.85) : Color(red: 0.96, green: 0.97, blue: 0.99).opacity(0.75))
                        )
                        .overlay {
                            RoundedRectangle(cornerRadius: 12, style: .continuous)
                                .strokeBorder(q.tokens > 0 ? Color.ink.opacity(0.18) : Color.black.opacity(0.05))
                        }
                    }
                }
            }
            .padding(16)
            .annualCard()
        }
    }

    // MARK: - Page 4: Efficiency & Landscape

    private var page4EfficiencyAndLandscape: some View {
        VStack(spacing: 14) {
            VStack(alignment: .leading, spacing: 3) {
                Text("04 · 效率红利与项目版图")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(Color.ink)
                Text("统计范围：\(summary.scopeLabel) · 缓存收益仅覆盖可核验口径")
                    .font(.callout)
                    .foregroundStyle(.secondary)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 4)

            VStack(alignment: .leading, spacing: 12) {
                HStack(alignment: .firstTextBaseline) {
                    Text("缓存成绩单").font(.headline)
                    Spacer()
                    Text(cacheCoverageLabel)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                HStack(spacing: 14) {
                    statTile(
                        label: "全年缓存命中率",
                        value: summary.cacheHitRate.map { "\(($0 * 100).formatted(.number.precision(.fractionLength(1))))%" } ?? "—",
                        sub: "读取 \(session.frozenCountStyle.tokens(summary.cache.reads))"
                    )
                    statTile(
                        label: "可验证缓存价格差",
                        value: cacheDeltaText,
                        sub: summary.cache.delta == nil ? "无覆盖时显示 —" : "按当前单价估算",
                        valueColor: (summary.cache.delta ?? 0) < 0 ? .red : Color.ink
                    )
                    statTile(
                        label: "缓存写入量",
                        value: session.frozenCountStyle.tokens(summary.cache.writes),
                        sub: "计入 \(session.frozenCountStyle.tokens(summary.cache.pricedWrites))"
                    )
                }
                Text("口径说明：与「缓存价格差估算」一致，仅对可追溯本机记录且具备明确缓存单价的部分估值；负值表示缓存价高于普通输入价。")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(2)
            }
            .padding(18)
            .annualCard()

            HStack(spacing: 14) {
                VStack(alignment: .leading, spacing: 12) {
                    HStack {
                        Text("深耕项目 Top 3").font(.headline)
                        Spacer()
                        Text("\(summary.projectCount) 个 · Git \(summary.gitProjectCount)")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                    if summary.topProjects.isEmpty {
                        Text("暂无已归类项目记录（可识别 Git 仓库与工作目录）")
                            .font(.callout)
                            .foregroundStyle(.secondary)
                        Spacer()
                    } else {
                        ForEach(Array(summary.topProjects.enumerated()), id: \.offset) { idx, item in
                            VStack(alignment: .leading, spacing: 5) {
                                HStack {
                                    Image(systemName: item.kind == "git" ? "folder.fill" : "folder")
                                        .font(.caption)
                                        .foregroundStyle(Color.ink)
                                    Text(item.displayName).font(.callout.weight(idx == 0 ? .semibold : .regular)).lineLimit(1)
                                    Spacer()
                                    Text(session.frozenCountStyle.tokens(item.tokens))
                                        .font(.caption.weight(.semibold).monospacedDigit())
                                }
                                GeometryReader { geo in
                                    ZStack(alignment: .leading) {
                                        Capsule().fill(Color.ink.opacity(0.08))
                                        Capsule()
                                            .fill(idx == 0 ? AnyShapeStyle(Color.barBlue) : AnyShapeStyle(Color.ink.opacity(0.45)))
                                            .frame(width: max(4, geo.size.width * CGFloat(item.share)))
                                    }
                                }
                                .frame(height: 6)
                            }
                        }
                        Spacer(minLength: 0)
                    }
                    Divider()
                    HStack {
                        Text("已归类占比")
                        Spacer()
                        Text(summary.isEmpty ? "—" : "\((summary.assignedShare * 100).formatted(.number.precision(.fractionLength(1))))%")
                            .fontWeight(.semibold).monospacedDigit()
                    }
                    .font(.caption)
                    .foregroundStyle(.secondary)
                }
                .padding(18)
                .frame(maxWidth: .infinity, minHeight: 288, maxHeight: 288, alignment: .topLeading)
                .annualCard()

                VStack(alignment: .leading, spacing: 12) {
                    Text(summary.hasRemoteData ? "来源分布（\(summary.scopeLabel)）" : "来源概览（\(summary.scopeLabel)）")
                        .font(.headline)
                    if summary.hasRemoteData {
                        HStack(spacing: 10) {
                            statTile(label: "本机", value: session.frozenCountStyle.tokens(summary.localTokens),
                                     sub: summary.isEmpty ? "—" : "\(Int((Double(summary.localTokens) / Double(summary.total.tokens) * 100).rounded()))%")
                            statTile(label: "远程", value: session.frozenCountStyle.tokens(summary.remoteTokens),
                                     sub: summary.isEmpty ? "—" : "\(Int((Double(summary.remoteTokens) / Double(summary.total.tokens) * 100).rounded()))%")
                        }
                        ForEach(Array(summary.topSources.enumerated()), id: \.offset) { idx, item in
                            HStack {
                                Text(item.displayName).font(.callout.weight(idx == 0 ? .semibold : .regular)).lineLimit(1)
                                Spacer()
                                Text(session.frozenCountStyle.tokens(item.tokens))
                                    .font(.caption.weight(.semibold).monospacedDigit())
                                Text("\((item.share * 100).formatted(.number.precision(.fractionLength(0))))%")
                                    .font(.caption.monospacedDigit())
                                    .foregroundStyle(.secondary)
                                    .frame(width: 34, alignment: .trailing)
                            }
                        }
                        Spacer(minLength: 0)
                    } else {
                        Text("当前范围用量均在本机离线采集完成，原始对话与项目路径始终留在你的设备中。")
                            .font(.callout)
                            .foregroundStyle(.secondary)
                        Spacer(minLength: 0)
                        miniPill(label: "已归类项目 Token", value: session.frozenCountStyle.tokens(summary.assignedTokens))
                        miniPill(label: "未归类 / 历史汇总", value: session.frozenCountStyle.tokens(summary.unassignedTokens))
                    }
                }
                .padding(18)
                .frame(maxWidth: .infinity, minHeight: 288, maxHeight: 288, alignment: .topLeading)
                .annualCard()
            }
        }
    }

    private var cacheCoverageLabel: String {
        guard let ratio = summary.cache.coverage else { return "覆盖率 —" }
        if ratio > 0 && ratio < 0.001 { return "覆盖率 <0.1%" }
        if ratio > 0.999 && ratio < 1 { return "覆盖率 >99.9%" }
        return "可验证覆盖率 \((ratio * 100).formatted(.number.precision(.fractionLength(1))))%"
    }

    private var cacheDeltaText: String {
        guard let delta = summary.cache.delta else { return "—" }
        let sign = delta < 0 ? "−" : delta > 0 ? "+" : ""
        return sign + session.money(abs(delta), unit: true)
    }

    // MARK: - Page 5: Persona & Export (Strictly Reads AnnualExportModel)

    private var page5PersonaAndShare: some View {
        let export = session.exportModel()
        let poster = AnnualPosterCard(export: export)
        return HStack(spacing: 14) {
            VStack(spacing: 10) {
                poster
                    .scaleEffect(0.7, anchor: .topLeading)
                    .frame(width: 336, height: 420, alignment: .topLeading)
                    .clipShape(RoundedRectangle(cornerRadius: 16, style: .continuous))
                    .shadow(color: Color.ink.opacity(0.18), radius: 14, y: 6)
                Text("导出分辨率 960 × 1200 px（2× 高清 PNG）· 预览与导出同源脱敏")
                    .font(.caption2)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }
            .padding(16)
            .frame(width: 368, height: 552)
            .annualCard()

            VStack(alignment: .leading, spacing: 14) {
                VStack(alignment: .leading, spacing: 6) {
                    Text("05 · 年度称号与分享纪念卡")
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(Color.ink)
                    Text(export.personaTitle)
                        .font(.system(size: 30, weight: .bold, design: .rounded))
                        .foregroundStyle(Color.ink)
                    Text(export.personaSubtitle)
                        .font(.callout)
                        .foregroundStyle(.secondary)
                    if !export.badges.isEmpty {
                        HStack(spacing: 6) {
                            ForEach(export.badges, id: \.self) { badge in
                                Text(badge)
                                    .font(.caption2.weight(.semibold))
                                    .foregroundStyle(Color.ink)
                                    .padding(.horizontal, 8)
                                    .padding(.vertical, 4)
                                    .background(Color.ink.opacity(0.1), in: Capsule())
                            }
                        }
                        .padding(.top, 2)
                    }
                }

                Divider()

                VStack(alignment: .leading, spacing: 9) {
                    Text("导出隐私设置")
                        .font(.headline)
                    Toggle("匿名化项目名称", isOn: $session.anonymousProjects)
                    Toggle("匿名化远程来源名称", isOn: $session.anonymousSources)
                    Toggle("显示 API 等价估值", isOn: $session.includeCost)
                    Text("未知智能体与私有模型自动归类，路径、网址、哈希与主机名始终过滤。")
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                }
                .toggleStyle(.checkbox)

                Spacer(minLength: 0)

                VStack(spacing: 8) {
                    Button {
                        savePoster(poster)
                    } label: {
                        Label("保存纪念图 PNG", systemImage: "square.and.arrow.down")
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 4)
                    }
                    .buttonStyle(.borderedProminent)
                    .controlSize(.large)
                    .disabled(export.isEmpty)

                    HStack(spacing: 8) {
                        Button {
                            copyPoster(poster)
                        } label: {
                            Label("复制图片", systemImage: "photo.on.rectangle")
                                .frame(maxWidth: .infinity)
                        }
                        .controlSize(.regular)
                        .disabled(export.isEmpty)

                        Button {
                            copyMarkdown(export)
                        } label: {
                            Label("复制 Markdown", systemImage: "doc.on.doc")
                                .frame(maxWidth: .infinity)
                        }
                        .controlSize(.regular)
                        .disabled(export.isEmpty)
                    }
                }

                Text(export.isEmpty ? "2026 年暂无可导出用量" : (session.feedback.isEmpty ? "数据 100% 本地生成，打开期间快照已冻结" : session.feedback))
                    .font(.caption)
                    .foregroundStyle(session.feedback.contains("失败") ? Color.red : .secondary)
                    .lineLimit(1)
            }
            .padding(18)
            .frame(maxWidth: .infinity, minHeight: 552, maxHeight: 552, alignment: .topLeading)
            .annualCard()
        }
    }

    private var footerNav: some View {
        HStack {
            Button {
                guard checkActive() else { return }
                session.stepPage(-1)
            } label: {
                Label("上一页", systemImage: "chevron.left")
            }
            .controlSize(.regular)
            .disabled(session.page == 0)

            Spacer()

            HStack(spacing: 7) {
                ForEach(0..<5, id: \.self) { idx in
                    Circle()
                        .fill(session.page == idx ? Color.ink : Color.ink.opacity(0.2))
                        .frame(width: session.page == idx ? 8 : 6, height: session.page == idx ? 8 : 6)
                        .onTapGesture {
                            guard checkActive() else { return }
                            session.feedback = ""
                            session.page = idx
                        }
                }
            }
            Text("支持双指左右滑或 ← / → 翻页 · Esc 关闭")
                .font(.caption2)
                .foregroundStyle(.secondary)
                .padding(.leading, 8)

            Spacer()

            if session.page < 4 {
                Button {
                    guard checkActive() else { return }
                    session.stepPage(1)
                } label: {
                    HStack(spacing: 4) {
                        Text("下一页")
                        Image(systemName: "chevron.right")
                    }
                }
                .buttonStyle(.borderedProminent)
                .controlSize(.regular)
            } else {
                Button("回到第 1 页", systemImage: "arrow.counterclockwise") {
                    guard checkActive() else { return }
                    session.feedback = ""
                    session.page = 0
                }
                .controlSize(.regular)
            }
        }
    }

    // MARK: - Helpers

    private func statTile(label: String, value: String, sub: String, valueColor: Color = .primary) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(label)
                .font(.caption)
                .foregroundStyle(.secondary)
                .lineLimit(1)
            Text(value)
                .font(.system(size: 19, weight: .bold, design: .rounded).monospacedDigit())
                .foregroundStyle(valueColor)
                .lineLimit(1)
                .minimumScaleFactor(0.7)
            Text(sub)
                .font(.caption2.monospacedDigit())
                .foregroundStyle(.secondary)
                .lineLimit(1)
                .minimumScaleFactor(0.8)
        }
        .padding(11)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color(red: 0.93, green: 0.96, blue: 1.0).opacity(0.86), in: RoundedRectangle(cornerRadius: 10, style: .continuous))
        .overlay {
            RoundedRectangle(cornerRadius: 10, style: .continuous)
                .strokeBorder(Color.ink.opacity(0.09), lineWidth: 0.8)
        }
    }

    private func miniPill(label: String, value: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(label).font(.caption2).foregroundStyle(.secondary)
            Text(value).font(.callout.weight(.semibold).monospacedDigit()).lineLimit(1).minimumScaleFactor(0.75)
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 7)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color(red: 0.93, green: 0.96, blue: 1.0).opacity(0.86), in: RoundedRectangle(cornerRadius: 9, style: .continuous))
        .overlay {
            RoundedRectangle(cornerRadius: 9, style: .continuous)
                .strokeBorder(Color.ink.opacity(0.09), lineWidth: 0.8)
        }
    }

    @MainActor private func savePoster(_ poster: AnnualPosterCard) {
        guard checkActive() else { return }
        guard let png = AnnualPosterRenderer.pngData(for: poster) else {
            session.feedback = "生成图片失败，请重试"
            return
        }
        let panel = NSSavePanel()
        panel.allowedContentTypes = [.png]
        panel.nameFieldStringValue = "TokenBar-\(session.window.year)-Annual-Summary.png"
        panel.canCreateDirectories = true
        session.modalOpen = true
        defer { session.modalOpen = false }
        if panel.runModal() == .OK, let url = panel.url {
            guard checkActive() else { return }
            do {
                try png.write(to: url, options: .atomic)
                session.feedback = "已保存纪念图"
            } catch {
                session.feedback = "保存失败，请检查目录权限"
            }
        }
    }

    @MainActor private func copyPoster(_ poster: AnnualPosterCard) {
        guard checkActive() else { return }
        guard let png = AnnualPosterRenderer.pngData(for: poster) else {
            session.feedback = "生成图片失败，请重试"
            return
        }
        let pb = NSPasteboard.general
        pb.clearContents()
        session.feedback = pb.setData(png, forType: .png) ? "已复制高清图片" : "复制失败，请重试"
    }

    private func copyMarkdown(_ export: AnnualExportModel) {
        guard checkActive() else { return }
        session.feedback = ReportPreview.copy(export.markdown(), to: .general) ? "已复制 Markdown" : "复制失败，请重试"
    }
}

struct CrystalMark: View {
    let size: CGFloat

    var body: some View {
        if let icon = NSImage(named: "TokenBar") {
            Image(nsImage: icon)
                .resizable()
                .scaledToFit()
                .frame(width: size, height: size)
        } else {
            ZStack {
                Circle()
                    .fill(
                        LinearGradient(
                            colors: [Color(red: 0.32, green: 0.67, blue: 1), Color.ink],
                            startPoint: .topLeading,
                            endPoint: .bottomTrailing
                        )
                    )
                Image(systemName: "diamond.fill")
                    .font(.system(size: size * 0.48, weight: .semibold))
                    .foregroundStyle(.white)
            }
            .frame(width: size, height: size)
        }
    }
}

struct AnnualPosterCard: View {
    static let size = CGSize(width: 480, height: 600)

    let export: AnnualExportModel

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                CrystalMark(size: 32)
                VStack(alignment: .leading, spacing: 1) {
                    Text("TokenBar")
                        .font(.system(size: 16, weight: .bold))
                        .foregroundStyle(Color(red: 0.06, green: 0.14, blue: 0.30))
                    Text("\(String(export.year)) 年度 AI 用量纪念卡")
                        .font(.system(size: 11, weight: .medium))
                        .foregroundStyle(Color(red: 0.25, green: 0.36, blue: 0.54))
                }
                Spacer()
                Text(export.statusBadge)
                    .font(.system(size: 10.5, weight: .semibold))
                    .foregroundStyle(Color.ink)
                    .padding(.horizontal, 9)
                    .padding(.vertical, 4)
                    .background(Color.ink.opacity(0.1), in: Capsule())
            }

            VStack(alignment: .leading, spacing: 5) {
                Text(export.personaTitle)
                    .font(.system(size: 25, weight: .bold, design: .rounded))
                    .foregroundStyle(Color.ink)
                Text(export.personaSubtitle)
                    .font(.system(size: 12))
                    .foregroundStyle(Color(red: 0.25, green: 0.34, blue: 0.48))
                if !export.badges.isEmpty {
                    HStack(spacing: 6) {
                        ForEach(export.badges, id: \.self) { badge in
                            Text(badge)
                                .font(.system(size: 10, weight: .semibold))
                                .foregroundStyle(Color.ink)
                                .padding(.horizontal, 8)
                                .padding(.vertical, 3)
                                .background(Color.white.opacity(0.75), in: Capsule())
                        }
                    }
                    .padding(.top, 2)
                }
            }
            .padding(14)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(
                RoundedRectangle(cornerRadius: 16, style: .continuous)
                    .fill(
                        LinearGradient(
                            colors: [Color(red: 0.84, green: 0.91, blue: 1.0), Color.white.opacity(0.88)],
                            startPoint: .topLeading,
                            endPoint: .bottomTrailing
                        )
                    )
            )
            .overlay {
                RoundedRectangle(cornerRadius: 16, style: .continuous)
                    .strokeBorder(.white.opacity(0.92), lineWidth: 1.2)
            }

            HStack(alignment: .firstTextBaseline) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("年度总用量 · \(export.scopeLabel)")
                        .font(.system(size: 11.5, weight: .medium))
                        .foregroundStyle(Color(red: 0.31, green: 0.40, blue: 0.54))
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        Text(export.shortTokensText)
                            .font(.system(size: 36, weight: .bold, design: .rounded).monospacedDigit())
                            .foregroundStyle(Color.ink)
                        Text("Token")
                            .font(.system(size: 14, weight: .semibold))
                            .foregroundStyle(Color.ink.opacity(0.72))
                    }
                }
                Spacer()
                if let costText = export.costText {
                    VStack(alignment: .trailing, spacing: 2) {
                        Text("API 等价估值")
                            .font(.system(size: 10.5))
                            .foregroundStyle(Color(red: 0.31, green: 0.40, blue: 0.54))
                        Text(costText)
                            .font(.system(size: 18, weight: .bold, design: .rounded).monospacedDigit())
                            .foregroundStyle(Color(red: 0.08, green: 0.16, blue: 0.32))
                    }
                }
            }

            HStack(spacing: 10) {
                posterStat("活跃天数", "\(export.activeDays) 天")
                posterStat("最长连击", "\(export.longestStreak) 天")
                posterStat("缓存命中", export.cacheHitText)
                posterStat("协作智能体", "\(export.activeAgentCount) 款")
            }

            let maxVal = max(1, export.monthlyTokens.max() ?? 1)
            VStack(alignment: .leading, spacing: 5) {
                Text("\(String(export.year)) 月度能量曲线")
                    .font(.system(size: 10.5, weight: .semibold))
                    .foregroundStyle(Color(red: 0.31, green: 0.40, blue: 0.54))
                HStack(alignment: .bottom, spacing: 6) {
                    ForEach(0..<12, id: \.self) { idx in
                        let v = idx < export.monthlyTokens.count ? export.monthlyTokens[idx] : 0
                        let isPeak = export.peakMonth == idx + 1
                        RoundedRectangle(cornerRadius: 3, style: .continuous)
                            .fill(v == 0 ? AnyShapeStyle(Color.ink.opacity(0.1))
                                  : isPeak ? AnyShapeStyle(Color.barBlue)
                                  : AnyShapeStyle(Color.ink.opacity(0.45)))
                            .frame(maxWidth: .infinity)
                            .frame(height: v == 0 ? 4 : max(6, CGFloat(Double(v) / Double(maxVal)) * 46))
                    }
                }
                .frame(height: 48, alignment: .bottom)
            }

            VStack(alignment: .leading, spacing: 6) {
                if !export.topAgents.isEmpty {
                    posterRow(label: "主力智能体",
                              value: export.topAgents.prefix(2).map(\.label).joined(separator: " · "))
                }
                if !export.projects.isEmpty {
                    posterRow(label: "核心项目",
                              value: export.projects.prefix(2).map(\.label).joined(separator: " · "))
                }
                if export.showSourcesSection, let first = export.sources.first {
                    posterRow(label: "主力来源", value: first.label)
                }
                if let peakLine = export.peakDayLine {
                    posterRow(label: "峰值日期", value: peakLine)
                }
            }
            .padding(12)
            .background(Color.white.opacity(0.68), in: RoundedRectangle(cornerRadius: 14, style: .continuous))

            Spacer(minLength: 0)

            HStack {
                Text(export.coverageText)
                Spacer()
                Text("本地生成 · 隐私安全")
            }
            .font(.system(size: 10))
            .foregroundStyle(Color(red: 0.35, green: 0.43, blue: 0.56))
        }
        .padding(.horizontal, 26)
        .padding(.vertical, 22)
        .frame(width: Self.size.width, height: Self.size.height, alignment: .topLeading)
        .background(
            LinearGradient(
                colors: [
                    Color(red: 0.93, green: 0.96, blue: 1.0),
                    Color(red: 0.98, green: 0.99, blue: 1.0),
                    Color(red: 0.87, green: 0.93, blue: 1.0)
                ],
                startPoint: .topLeading,
                endPoint: .bottomTrailing
            )
        )
        .environment(\.colorScheme, .light)
    }

    private func posterStat(_ label: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(label)
                .font(.system(size: 9.5))
                .foregroundStyle(Color(red: 0.34, green: 0.42, blue: 0.56))
            Text(value)
                .font(.system(size: 15, weight: .bold, design: .rounded).monospacedDigit())
                .foregroundStyle(Color(red: 0.08, green: 0.16, blue: 0.32))
                .lineLimit(1)
                .minimumScaleFactor(0.75)
        }
        .padding(9)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color.white.opacity(0.7), in: RoundedRectangle(cornerRadius: 10, style: .continuous))
    }

    private func posterRow(label: String, value: String) -> some View {
        HStack {
            Text(label)
                .font(.system(size: 11))
                .foregroundStyle(Color(red: 0.34, green: 0.42, blue: 0.56))
            Spacer()
            Text(value)
                .font(.system(size: 11.5, weight: .semibold).monospacedDigit())
                .foregroundStyle(Color(red: 0.08, green: 0.16, blue: 0.32))
                .lineLimit(1)
                .truncationMode(.tail)
        }
    }
}

enum AnnualPosterRenderer {
    @MainActor static func pngData(for card: AnnualPosterCard) -> Data? {
        let renderer = ImageRenderer(content: card)
        renderer.scale = 2.0
        renderer.proposedSize = ProposedViewSize(AnnualPosterCard.size)
        guard let nsImage = renderer.nsImage,
              let tiff = nsImage.tiffRepresentation,
              let rep = NSBitmapImageRep(data: tiff) else { return nil }
        return rep.representation(using: .png, properties: [:])
    }
}

private extension View {
    func annualCard(radius: CGFloat = 15) -> some View {
        let shape = RoundedRectangle(cornerRadius: radius, style: .continuous)
        return background(
            LinearGradient(
                colors: [Color.white.opacity(0.94), Color(red: 0.97, green: 0.99, blue: 1.0).opacity(0.88)],
                startPoint: .topLeading,
                endPoint: .bottomTrailing
            ),
            in: shape
        )
        .overlay {
            shape.strokeBorder(
                LinearGradient(
                    colors: [Color.white, Color.ink.opacity(0.12), Color.white.opacity(0.9)],
                    startPoint: .topLeading,
                    endPoint: .bottomTrailing
                ),
                lineWidth: 1
            )
            .allowsHitTesting(false)
        }
        .shadow(color: Color(red: 0.06, green: 0.16, blue: 0.36).opacity(0.06), radius: 8, y: 3)
    }
}
