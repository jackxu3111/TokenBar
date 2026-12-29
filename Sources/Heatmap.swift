import SwiftUI

struct Heatmap: View {
    let calendar: Calendar
    let fx: Exchange
    let countStyle: CountStyle
    let daily: [String:Total]
    @Binding var selected: String
    @State private var hover = ""
    @State private var money = false

    private let palette: [Color] = [
        0xDBEBFF, 0xBFDCFF, 0x9BC8FF, 0x74B2FF, 0x5099FA,
        0x327FEF, 0x1B66E0, 0x114FC3, 0x103CA0, 0x0C2974
    ].map { rgb in
        Color(red: Double(rgb >> 16) / 255, green: Double((rgb >> 8) & 255) / 255,
              blue: Double(rgb & 255) / 255)
    }

    private var dates: [String] {
        let cal = calendar, now = Date.now
        let weekday = (cal.component(.weekday,from:now)+5)%7
        return (0..<371).map { i in
            let offset = i-364-weekday
            return offset > 0 ? "" : dayKey(cal.date(byAdding:.day,value:offset,to:now)!, calendar: cal)
        }
    }
    private func value(_ key: String) -> Double {
        guard let total = daily[key] else { return 0 }
        return money ? total.cost : Double(total.tokens)
    }
    var body: some View {
        let dates = self.dates
        let values = dates.map(value).filter { $0 > 0 }.sorted()
        let shades = palette
        let cuts = values.isEmpty ? [] : (1..<shades.count).map {
            values[(values.count * $0 - 1) / shades.count]
        }
        let focus = hover.isEmpty ? selected : hover
        let data = daily[focus] ?? Total()
        VStack(spacing:7) {
            HStack {
                Text("用量热力图").font(.headline)
                Text("近 53 周").font(.caption).foregroundStyle(.secondary)
                Spacer()
                Picker("热力图",selection:$money) {
                    Text("Token").tag(false)
                    Text("估值").tag(true)
                }.labelsHidden().pickerStyle(.segmented).frame(width:115).controlSize(.small)
            }
            GeometryReader { geo in
                let pitch = geo.size.width / 53
                ZStack(alignment:.topLeading) {
                    ForEach(0..<53,id:\.self) { w in
                        let key = dates[w*7]
                        if String(key.suffix(2)) <= "07", w < 51 {
                            Text("\(Int(key.dropFirst(5).prefix(2)) ?? 0)月").font(.caption2).foregroundStyle(.secondary)
                                .fixedSize().offset(x:CGFloat(w)*pitch)
                        }
                    }
                    ForEach(0..<371,id:\.self) { i in
                        let key = dates[i]
                        if !key.isEmpty {
                            let v = value(key)
                            let level = cuts.firstIndex { v <= $0 } ?? cuts.count
                            Button {
                                selected = key == selected ? "" : key
                            } label: {
                                RoundedRectangle(cornerRadius:2).fill(v == 0 ? Color.secondary.opacity(0.13) : shades[level])
                                    .overlay { if key == focus { RoundedRectangle(cornerRadius:2).stroke(.primary,lineWidth:1.2) } }
                                    .frame(width:pitch-1.6,height:pitch-1.6)
                            }.buttonStyle(.plain)
                                .accessibilityLabel("\(key) · \(daily[key]?.tokens ?? 0) Token")
                                .onHover { over in if over { hover = key } else if hover == key { hover = "" } }
                                .offset(x:CGFloat(i/7)*pitch,y:16+CGFloat(i%7)*pitch)
                        }
                    }
                }.frame(width:geo.size.width,height:geo.size.height,alignment:.topLeading)
            }.frame(height:83)
            HStack {
                if focus.isEmpty { Text("悬停查看每日用量 · 点击筛选") }
                else { Text("\(focus)   \(countStyle.tokens(data.tokens)) Token   \(countStyle.records(data.requests)) 次   \(fx.money(data.cost))") }
                Spacer()
                Text("少")
                HStack(spacing:2) {
                    ForEach(shades.indices, id: \.self) { n in
                        RoundedRectangle(cornerRadius:2).fill(shades[n]).frame(width:8,height:8)
                    }
                }
                Text("多")
            }.font(.caption).foregroundStyle(.secondary)
        }
    }
}
