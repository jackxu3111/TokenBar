import SwiftUI

struct Pricing: View {
    @Bindable var store: Store
    @State private var query = ""
    @State private var model = "*"
    @State private var values = ["","","",""]

    private var priceNote: String {
        switch model {
        case "*": return store.overrides["*"] == nil
            ? "默认跟随 DeepSeek V4 Flash，仅用于没有单独价格的模型。"
            : "仅用于没有单独价格的模型。恢复默认后跟随 DeepSeek V4 Flash。"
        case "smart", "smart:high": return "按 Claude Opus 5.5 对标估算，可单独覆盖。"
        case "router": return "按 Claude Sonnet 4.6 对标估算，可单独覆盖。"
        case "gpt-reserve": return "Luna Reserve 按 GPT-5.6 Luna 的基础 API 单价估算。"
        case "muse-ember", "muse-ember-1.0": return "Muse Ember 1.0 基础价。单次输入含缓存超过 20 万时整次按 3 倍计价，自定义价同样适用。"
        case "mai-code-2-flash": return "GitHub Copilot 公布的促销参考价，优惠期至 2027 年 5 月 17 日。"
        case "big-pickle": return "按 DeepSeek V4 Pro 对标估算，可单独覆盖。"
        case "codex-auto-review": return "Codex 自动审批按 GPT-5.6 Luna 对标估算，可单独覆盖。"
        case "k-exaone_v2.5": return "LG 官方免费，按 Core.Today 付费参考价估算。"
        case "beam", "nemotron-3.5-lightning": return "按 OpenRouter 同型号付费线路的价格快照估算。"
        case "nemotron-3.5-super-vl": return "按 OpenCode 同型号付费线路估算。"
        case "glm-5.2-maas": return "按 Google Cloud 上的 GLM-5.2 单价估算。"
        case "inkling-2-small": return "按 Thinking Machines Tinker 的 Inkling 2 Small 参考价估算。"
        default:
            if let base = store.snapshot.aliases[model] {
                return "参考 \(base) 估算。单独设置价格后优先使用自定义价。"
            }
            return "同名模型的 Free 和付费版本共用单价。统一单价只用于没有参考价或自定义价格的模型。"
        }
    }

    func load(_ key: String) {
        model = key
        values = (store.rates[key] ?? store.rates["*"])?.map { String($0) } ?? ["","","",""]
    }
    var body: some View {
        let usage = store.report.models
        let rates = store.rates
        let list = usage.keys.filter { (query.isEmpty || $0.localizedCaseInsensitiveContains(query)) && (!store.missingOnly || rates[$0] == nil) }.sorted { usage[$0]! > usage[$1]! }
        let numbers = values.compactMap { Double($0) }.filter { $0.isFinite && $0 >= 0 && $0 < 1e9 }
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
                    Text(store.overrides[model] != nil ? "已自定义" : store.snapshot.prices[model] != nil ? "参考价" : "未单独定价").foregroundStyle(.secondary)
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
                TextField("搜索模型，如 deepseek",text:$query).textFieldStyle(.roundedBorder)
                Toggle("无单独价格",isOn:$store.missingOnly)
                Button("统一单价") { load("*") }
            }
            ScrollView {
                LazyVStack(spacing:3) {
                    ForEach(list,id:\.self) { key in
                        Button { load(key) } label: {
                            HStack {
                                Text(key).lineLimit(1)
                                Spacer()
                                Text(store.countStyle.tokens(usage[key] ?? 0)).monospacedDigit().padding(.trailing, 6)
                                Text(store.overrides[key] != nil ? "自定义" : rates[key] != nil ? "参考价" : rates["*"] != nil ? "统一价" : "待定价").font(.caption).foregroundStyle(rates[key] == nil && rates["*"] == nil ? Color.orange : Color.ink).frame(width: 52).padding(.vertical, 3).background(.secondary.opacity(0.09), in: Capsule())
                            }.padding(7).background(model == key ? Color.blue.opacity(0.16) : Color.clear,in:.rect(cornerRadius:7)).contentShape(Rectangle())
                        }.buttonStyle(.plain)
                    }
                }
            }.overlay { if list.isEmpty { Text("没有匹配的模型").foregroundStyle(.secondary) } }
        }.onAppear { load(model) }
    }
}
