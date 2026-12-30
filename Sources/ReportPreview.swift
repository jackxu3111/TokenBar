import SwiftUI

struct ReportPreview: View {
    let store: Store
    let digest: UsageDigest
    @State private var anonymousProjects = true
    @State private var anonymousSources = true
    @State private var includeCost = false
    @State private var feedback = ""

    var body: some View {
        let markdown = digest.markdown(anonymousProjects: anonymousProjects, anonymousSources: anonymousSources,
                                       includeCost: includeCost)
        VStack(alignment: .leading, spacing: 14) {
            HStack {
                Label("生成报告", systemImage: "doc.text").font(.title3.bold())
                Spacer()
                Button("返回看板") { store.shareReport = nil }.controlSize(.small)
            }
            Picker("统计周期", selection: Binding(get: { digest.period }, set: store.openReport)) {
                ForEach(ReportPeriod.allCases, id: \.self) { Text($0.rawValue).tag($0) }
            }.pickerStyle(.segmented)
            Text("按当前来源和设置中启用的智能体统计，周一开始。")
                .font(.callout).foregroundStyle(.secondary)
            HStack {
                Toggle("匿名化项目", isOn: $anonymousProjects)
                Spacer()
                Toggle("匿名化来源", isOn: $anonymousSources)
                Spacer()
                Toggle("包含美元估值", isOn: $includeCost)
            }.toggleStyle(.checkbox)
            HStack {
                Text("Markdown 预览").font(.headline)
                Spacer()
                if !anonymousProjects || !anonymousSources {
                    Text("请核对名称，敏感格式仍会匿名显示").font(.caption).foregroundStyle(.secondary)
                }
            }
            ScrollView {
                Text(verbatim: markdown)
                    .font(.system(.callout, design: .monospaced))
                    .lineSpacing(3)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(14)
            }
            .frame(maxHeight: .infinity)
            .glassInset(radius: 12)
            HStack {
                Text(digest.isEmpty ? "该时段暂无用量" : feedback).font(.callout).foregroundStyle(.secondary)
                Spacer()
                Button("复制 Markdown", systemImage: "doc.on.doc") {
                    feedback = Self.copy(markdown, to: .general) ? "已复制" : "复制失败，请重试"
                }
                    .buttonStyle(.borderedProminent).disabled(digest.isEmpty)
            }
        }
        .onChange(of: markdown) { feedback = "" }
    }

    static func copy(_ markdown: String, to pasteboard: NSPasteboard) -> Bool {
        pasteboard.clearContents()
        return pasteboard.setString(markdown, forType: .string)
    }
}
