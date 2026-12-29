import SwiftUI

struct ProjectManager: View {
    @Bindable var store: Store

    var body: some View {
        VStack(spacing: 12) {
            // Sorting all history belongs outside the search field's update cycle.
            ProjectList(store: store, ids: store.allProjectIDs,
                        titles: ProjectNames(projects: store.snapshot.projects, aliases: store.projectAliases))
            HStack(spacing: 8) {
                VStack(alignment: .leading, spacing: 4) {
                    Text("记住自动识别的目录名").font(.headline)
                    Text("仅存文件夹名，不含路径；不保留时立即清除本地缓存")
                        .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                }
                Spacer(minLength: 0)
                Picker("记住自动识别的目录名", selection: $store.persistProjectLabels) {
                    Text("记住").tag(true)
                    Text("不保留并清除").tag(false)
                }.labelsHidden().pickerStyle(.segmented).frame(width: 204)
            }.padding(12).glassInset().help("此开关只影响自动识别的目录名。自定义名称和置顶顺序会继续保留。")
        }
    }
}

private struct ProjectList: View {
    let store: Store
    let ids: [String]
    let titles: ProjectNames
    @State private var query = ""

    var body: some View {
        let search = query.trimmingCharacters(in: .whitespacesAndNewlines)
        let matches = titles.matching(ids, query: search)
        let pins = Set(store.pinnedProjects)
        let pinned = matches.prefix(while: pins.contains)
        let others = matches.dropFirst(pinned.count)

        HStack(spacing: 7) {
            Image(systemName: "magnifyingglass").foregroundStyle(.secondary).accessibilityHidden(true)
            TextField("搜索项目名、原名或短码", text: $query).textFieldStyle(.plain)
            if !query.isEmpty {
                Button("清除搜索", systemImage: "xmark.circle.fill") { query = "" }
                    .labelStyle(.iconOnly).buttonStyle(.plain).foregroundStyle(.secondary)
            }
        }.padding(.horizontal, 12).frame(height: 34).glassInset(radius: 10)
        HStack {
            Label("已置顶 \(pins.count) 个", systemImage: "pin.fill").foregroundStyle(Color.ink).fontWeight(.medium)
            Spacer()
            Button("清空置顶", action: store.clearPinnedProjects).disabled(pins.isEmpty)
            Button("全部恢复原名", action: store.clearProjectAliases).disabled(store.projectAliases.isEmpty)
        }.controlSize(.small)
        if let pid = store.editingProjectID {
            ProjectEditor(store: store, pid: pid).id(pid)
        }
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 5) {
                    if !pinned.isEmpty {
                        Text("已置顶 · 自定义顺序").font(.caption).foregroundStyle(.secondary)
                        ForEach(pinned, id: \.self) { pid in
                            ProjectItem(store: store, pid: pid, title: titles[pid], pinned: true)
                        }
                    }
                    if !others.isEmpty {
                        Text(pins.isEmpty ? "全部项目 · 按累计 Token 排序" : "其他项目 · 按累计 Token 排序")
                            .font(.caption).foregroundStyle(.secondary).padding(.top, pinned.isEmpty ? 0 : 6)
                        ForEach(others, id: \.self) { pid in
                            ProjectItem(store: store, pid: pid, title: titles[pid], pinned: false)
                        }
                    }
                }
            }
            .overlay {
                if matches.isEmpty {
                    Label(search.isEmpty ? "暂无已识别的项目" : "没有匹配的项目", systemImage: "folder")
                        .foregroundStyle(.secondary)
                }
            }
            .onChange(of: store.editingProjectID, initial: true) {
                if let id = store.editingProjectID { proxy.scrollTo(id) }
            }
            .onChange(of: search) { if let id = matches.first { proxy.scrollTo(id, anchor: .top) } }
        }
    }
}

private struct ProjectEditor: View {
    let store: Store
    let pid: String
    @State private var draft: String
    @State private var selection: TextSelection?
    @FocusState private var focused: Bool

    init(store: Store, pid: String) {
        self.store = store
        self.pid = pid
        _draft = State(initialValue: store.projectAliases[pid] ?? store.snapshot.projects[pid]?.name ?? "")
    }

    private func save() {
        store.setProjectAlias(draft, for: pid)
        store.editingProjectID = nil
    }

    var body: some View {
        let name = store.snapshot.projects[pid]?.name ?? ""
        let original = name.isEmpty ? "项目 · " + projectCode(pid, projects: store.snapshot.projects) : name
        VStack(alignment: .leading, spacing: 7) {
            HStack {
                Text("原名：\(original)").lineLimit(1).truncationMode(.middle).help(original)
                Spacer()
                Text("最多 64 个字符").fixedSize()
            }.font(.caption).foregroundStyle(.secondary)
            HStack {
                TextField("自定义名称", text: $draft, selection: $selection)
                    .textFieldStyle(.roundedBorder).focused($focused).onSubmit(save)
                    .onAppear {
                        focused = true
                        selection = TextSelection(range: draft.startIndex..<draft.endIndex)
                    }
                Button("保存", action: save).buttonStyle(.borderedProminent)
                Button("恢复原名") {
                    store.setProjectAlias("", for: pid)
                    store.editingProjectID = nil
                }.disabled(store.projectAliases[pid] == nil)
                Button("取消") { store.editingProjectID = nil }
            }.controlSize(.small)
        }
        .padding(12).background(Color.ink.opacity(0.06), in: .rect(cornerRadius: 12)).glassInset(radius: 12)
        .onExitCommand { store.editingProjectID = nil }
    }
}

private struct ProjectItem: View {
    let store: Store
    let pid: String
    let title: String
    let pinned: Bool

    var body: some View {
        let original = store.snapshot.projects[pid]?.name ?? ""
        let code = projectCode(pid, projects: store.snapshot.projects)
        let pinAction = pinned ? "取消置顶" : "置顶到顶部"
        HStack(spacing: 9) {
            Button { store.togglePinProject(pid) } label: {
                Label(pinAction, systemImage: pinned ? "pin.fill" : "pin").labelStyle(.iconOnly)
                    .frame(width: 26, height: 32).contentShape(Rectangle())
            }.buttonStyle(.plain).foregroundStyle(pinned ? Color.ink : .secondary)
                .accessibilityLabel("\(pinAction)，\(title)").help(pinAction)
            VStack(alignment: .leading, spacing: 2) {
                Text(title).fontWeight(.medium).lineLimit(1).truncationMode(.middle).help(title)
                if let alias = store.projectAliases[pid], !original.isEmpty && original != alias {
                    Text("原名：\(original)").font(.caption).foregroundStyle(.secondary).lineLimit(1).help(original)
                } else {
                    Text("短码 · \(code)").font(.caption).foregroundStyle(.secondary)
                }
            }
            Spacer(minLength: 0)
            if pinned {
                Button("上移一位", systemImage: "arrow.up") { store.movePinnedProject(pid, by: -1) }
                    .labelStyle(.iconOnly).disabled(store.pinnedProjects.first == pid).help("上移一位")
                Button("下移一位", systemImage: "arrow.down") { store.movePinnedProject(pid, by: 1) }
                    .labelStyle(.iconOnly).disabled(store.pinnedProjects.last == pid).help("下移一位")
            }
            Button("改名") { store.editingProjectID = pid }
        }
        .controlSize(.small).padding(.horizontal, 10).frame(height: 47)
        .background(Color.ink.opacity(pinned ? 0.07 : 0), in: .rect(cornerRadius: 10))
        .glassInset(radius: 10)
    }
}
