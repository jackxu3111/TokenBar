import SwiftUI

struct ZonePicker: View {
    let store: Store
    @Binding var showing: Bool
    @State private var query = ""

    static let zones = TimeZone.knownTimeZoneIdentifiers.sorted()
    static func name(_ id: String) -> String {
        switch id {
        case "system": return "跟随系统"
        case "Asia/Shanghai": return "北京时间"
        case "UTC": return "协调世界时"
        default: return TimeZone(identifier: id)?.localizedName(for: .generic, locale: Locale(identifier: "zh_CN")) ?? id
        }
    }
    static func offset(_ zone: TimeZone) -> String {
        let minutes = zone.secondsFromGMT() / 60
        return String(format: "UTC%@%02d:%02d", minutes < 0 ? "−" : "+", abs(minutes)/60, abs(minutes)%60)
    }
    var body: some View {
        let quick = ["Asia/Shanghai", "system", "UTC", "America/Los_Angeles", "Asia/Tokyo", "America/New_York", "Europe/London"]
        let ids = quick + Self.zones.filter { !quick.contains($0) }
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text("统计时区").font(.headline)
                Spacer()
                Button("返回设置") { showing = false }
            }
            TextField("搜索时区，如 北京、东京、London、UTC+08:00", text: $query)
                .textFieldStyle(.roundedBorder)
            Text("每天按所选时区的零点换日。只有日期的旧汇总保留原日期。")
                .font(.callout).foregroundStyle(.secondary)
            ScrollView {
                LazyVStack(spacing: 3) {
                    ForEach(ids.filter { id in
                        query.isEmpty || (id + " " + Self.name(id) + " " + Self.offset(TimeZone(identifier: id) ?? .current))
                            .localizedCaseInsensitiveContains(query)
                    }, id: \.self) { id in
                        let zone = TimeZone(identifier: id) ?? .current
                        Button {
                            store.chooseZone(id)
                            showing = false
                        } label: {
                            HStack {
                                VStack(alignment: .leading) {
                                    Text(Self.name(id)).fontWeight(.medium)
                                    Text(zone.identifier).font(.caption).foregroundStyle(.secondary)
                                }
                                Spacer()
                                Text(Self.offset(zone)).monospacedDigit()
                                Image(systemName: "checkmark").foregroundStyle(Color.ink).opacity(id == store.zoneID ? 1 : 0)
                            }.padding(8)
                                .background(id == store.zoneID ? Color.blue.opacity(0.12) : .clear, in: .rect(cornerRadius: 9))
                                .contentShape(Rectangle())
                        }.buttonStyle(.plain)
                    }
                }
            }
        }
    }
}
