import SwiftUI

struct Pricing: View {
    @Bindable var store: Store
    @State private var query = ""
    @State private var model = "*"
    @State private var values = ["","","",""]

    private var priceNote: String {
        if model == "*" { return "统一单价仅用于没有参考价或自定义价格的模型。" }
        if let base = store.snapshot.aliases[model] {
            return "参考 \(base) 估算。单独设置价格后优先使用自定义价。"
        }
        if let canonical = store.snapshot.canonicalModels[model], canonical != model {
            return "归属基础模型 \(canonical)，修改基础模型自定义价会联动生效，也可单独覆盖。"
        }
        return "同名模型的 Free 和付费版本共用单价。统一单价只用于没有参考价或自定义价格的模型。"
    }

    private func badge(for source: PriceSource) -> String {
        switch source {
        case .custom: "自定义"
        case .inheritedCustom: "继承"
        case .reference: "参考价"
        case .fallback: "统一价"
        case .missing: "待定价"
        }
    }

    func load(_ key: String) {
        model = key
        values = (store.priceResolution(for: key).rate ?? store.rates["*"])?.map { String($0) } ?? ["","","",""]
    }
    var body: some View {
        let usage = store.report.models
        let list = usage.keys.filter { key in
            let src = store.priceResolution(for: key).source
            return (query.isEmpty || key.localizedCaseInsensitiveContains(query)) &&
                (!store.missingOnly || src == .fallback || src == .missing)
        }.sorted { usage[$0]! > usage[$1]! }
        let numbers = values.compactMap { Double($0) }.filter { $0.isFinite && $0 >= 0 && $0 < 1e9 }
        let currentSource = store.priceResolution(for: model).source
        VStack(alignment:.leading,spacing:12) {
            VStack(alignment: .leading, spacing: 12) {
                HStack {
                    Text("美元 / 百万 Token").font(.callout).foregroundStyle(.secondary)
                    Spacer()
                    Text(store.fx.yuan ? store.fx.status : "保存后重算全部历史").font(.caption).foregroundStyle(.secondary)
                }
                Text(model == "*" ? "未匹配模型的统一单价" : model).font(.title3.bold()).lineLimit(1).truncationMode(.middle).help(model)
                HStack {
                    ForEach(0..<4,id:\.self) { i in
                        VStack(alignment:.leading) {
                            Text(["普通输入","输出","缓存读取","缓存写入"][i]).font(.caption)
                            TextField("0.00",text:$values[i]).textFieldStyle(.roundedBorder)
                            if store.fx.yuan, store.fx.quote != nil {
                                Text(Double(values[i]).map { store.fx.money($0, unit: true) } ?? "—")
                                    .font(.caption).foregroundStyle(Color.ink).lineLimit(1).minimumScaleFactor(0.7)
                            }
                        }
                    }
                }
                HStack {
                    Text(currentSource == .custom ? "已自定义" : currentSource == .inheritedCustom ? "继承自定义" : currentSource == .reference ? "参考价" : currentSource == .fallback ? "统一价" : "未单独定价").foregroundStyle(.secondary)
                    Spacer()
                    Button("恢复默认") { store.save(model,nil); load(model) }.disabled(store.overrides[model] == nil)
                    Button("保存单价") { store.save(model,numbers); load(model) }.buttonStyle(.borderedProminent).disabled(numbers.count != 4)
                }
                Text(priceNote).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
            }
            .padding(16)
            .glassInset()
            HStack {
                Text("模型列表").font(.headline)
                Text("\(list.count) 个").foregroundStyle(.secondary)
                Spacer()
                Text("按累计 Token 排序").font(.caption).foregroundStyle(.secondary)
            }
            HStack {
                TextField("搜索模型",text:$query).textFieldStyle(.roundedBorder)
                Toggle("无单独价格",isOn:$store.missingOnly)
                Button("统一单价") { load("*") }
            }
            ScrollView {
                LazyVStack(spacing:3) {
                    ForEach(list,id:\.self) { key in
                        let src = store.priceResolution(for: key).source
                        Button { load(key) } label: {
                            HStack {
                                Text(key).lineLimit(1)
                                Spacer()
                                Text(store.countStyle.tokens(usage[key] ?? 0)).monospacedDigit().padding(.trailing, 6)
                                Text(badge(for: src)).font(.caption).foregroundStyle(src == .missing ? Color.orange : Color.ink).frame(width: 52).padding(.vertical, 3).background(.secondary.opacity(0.09), in: Capsule())
                            }.padding(7).background(model == key ? Color.blue.opacity(0.16) : Color.clear,in:.rect(cornerRadius:7)).contentShape(Rectangle())
                        }.buttonStyle(.plain)
                    }
                }
            }.overlay { if list.isEmpty { Text("没有匹配的模型").foregroundStyle(.secondary) } }
        }.onAppear { load(model) }
    }
}
