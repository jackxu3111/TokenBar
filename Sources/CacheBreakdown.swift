import SwiftUI

struct CacheBreakdown: View {
    let store: Store
    let metrics: CacheMetrics

    private var coverage: String {
        guard let ratio = metrics.coverage else { return "—" }
        if ratio > 0 && ratio < 0.001 { return "<0.1%" }
        if ratio > 0.999 && ratio < 1 { return ">99.9%" }
        return ratio.formatted(.percent.precision(.fractionLength(1)))
    }

    @ViewBuilder private func amount(_ delta: Double?) -> some View {
        if let delta {
            let sign = delta < 0 ? "−" : delta > 0 ? "+" : ""
            Text(sign + store.fx.money(abs(delta), unit: true))
                .foregroundStyle(delta < 0 ? Color.red : Color.ink)
        } else {
            Text("—").foregroundStyle(.secondary)
        }
    }

    private func count(_ value: Int) -> some View {
        Text(store.countStyle.tokens(value)).help(value.formatted() + " Token")
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text("缓存价格差估算").font(.headline)
                amount(metrics.delta).font(.headline)
                Spacer()
                Text("可验证覆盖率  \(coverage)").font(.callout)
                    .help("计入估算的缓存读写 Token 占全部缓存读写 Token 的比例")
            }
            Grid(horizontalSpacing: 12, verticalSpacing: 7) {
                GridRow {
                    Text("分项").frame(maxWidth: .infinity, alignment: .leading)
                    Text("全部 Token").gridColumnAlignment(.trailing)
                    Text("计入 Token").gridColumnAlignment(.trailing)
                    Text("估算差额").frame(minWidth: 126, alignment: .trailing).gridColumnAlignment(.trailing)
                }.foregroundStyle(.secondary).font(.caption)
                GridRow {
                    Text("缓存读取").frame(maxWidth: .infinity, alignment: .leading)
                    count(metrics.reads)
                    count(metrics.pricedReads)
                    amount(metrics.pricedReads > 0 ? metrics.readDelta : nil)
                }
                GridRow {
                    Text("缓存写入").frame(maxWidth: .infinity, alignment: .leading)
                    count(metrics.writes)
                    count(metrics.pricedWrites)
                    amount(metrics.pricedWrites > 0 ? metrics.writeDelta : nil)
                }
            }
            Divider()
            HStack {
                Text("未计入 Token")
                Spacer()
                Text("口径未验证")
                count(metrics.unverified)
                Spacer()
                Text("统一价")
                count(metrics.fallback)
                Spacer()
                Text("缺价")
                count(metrics.missing)
            }.font(.caption).foregroundStyle(.secondary)
            Text("按普通输入价与缓存价之差估算。负值表示缓存价更高，金额仅覆盖可验证部分。")
                .font(.caption).foregroundStyle(.secondary)
        }
        .font(.callout)
        .monospacedDigit()
        .lineLimit(1)
        .minimumScaleFactor(0.75)
        .padding(14)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .glassInset()
    }
}
