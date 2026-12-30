import AppKit
import SwiftUI
import UniformTypeIdentifiers

struct RemoteSettings: View {
    @Bindable var store: Store
    @Binding var showing: Bool
    @State private var editing = false
    @State private var target: RemoteSource?
    @State private var defaultKind = "ssh"
    @State private var confirmDeleteID: String?
    @State private var notice = ""
    @State private var noticeIsError = false

    var body: some View {
        if editing {
            RemoteEditor(
                store: store,
                existing: target,
                initialKind: defaultKind,
                onClose: { message, isError in
                    editing = false
                    target = nil
                    if let message {
                        notice = message
                        noticeIsError = isError
                    }
                }
            )
        } else {
            listView
        }
    }

    private var listView: some View {
        let online = store.snapshot.sources.filter(\.isOnlineSource)
        return VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 8) {
                Text("远程来源").font(.headline)
                Spacer()
                if !online.isEmpty {
                    Button(store.syncingRemotes ? "同步中…" : "全部同步", systemImage: "arrow.triangle.2.circlepath") {
                        Task {
                            let feedback = await store.syncRemotes(dueOnly: false)
                            notice = feedback.message
                            noticeIsError = feedback.isError
                        }
                    }.controlSize(.small).disabled(store.syncingRemotes)
                }
                Button("添加", systemImage: "plus") {
                    target = nil
                    defaultKind = "ssh"
                    confirmDeleteID = nil
                    editing = true
                }.controlSize(.small)
                Button("返回设置") { showing = false }.controlSize(.small)
            }
            Text("支持 SSH 拉取、HTTP(S) 接口和离线 JSON 快照。连接配置保存在本机，状态反映最近一次同步结果。")
                .font(.callout).foregroundStyle(.secondary)
            if !notice.isEmpty {
                Text(notice)
                    .font(.caption)
                    .foregroundStyle(noticeIsError ? Color.orange : Color.ink)
                    .lineLimit(2)
            }
            if store.snapshot.sources.isEmpty {
                VStack(spacing: 12) {
                    Image(systemName: "server.rack").font(.title).foregroundStyle(Color.ink)
                    Text("尚未接入远程服务器").font(.headline)
                    Text("添加后可为每台服务器自定义名称，并在看板顶部随时切换查看全部或单个来源。")
                        .font(.callout).foregroundStyle(.secondary).multilineTextAlignment(.center)
                    HStack(spacing: 10) {
                        Button("添加远程来源") {
                            target = nil
                            defaultKind = "ssh"
                            editing = true
                        }.buttonStyle(.borderedProminent)
                        Button("导入快照") {
                            target = nil
                            defaultKind = "snapshot"
                            editing = true
                        }
                    }
                }
                .padding(24)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .glassInset()
            } else {
                ScrollView {
                    LazyVStack(spacing: 8) {
                        if !online.isEmpty {
                            healthOverview(online)
                        }
                        ForEach(store.snapshot.sources) { item in
                            sourceCard(item)
                        }
                    }
                }
            }
        }
    }

    private func healthOverview(_ sources: [RemoteSource]) -> some View {
        let tokens = store.snapshot.remoteTodayTokens(calendar: store.calendar)
        let now = Int(Date.now.timeIntervalSince1970)
        return VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text("多机总览").font(.headline)
                Spacer()
                Text("全部智能体 · \(store.snapshot.today ?? dayKey(.now, calendar: store.calendar)) · \(store.zone.identifier)")
                    .foregroundStyle(.secondary)
            }
            Grid(horizontalSpacing: 10, verticalSpacing: 7) {
                GridRow {
                    Text("来源").frame(maxWidth: .infinity, alignment: .leading)
                    Text("今日 Token").gridColumnAlignment(.trailing)
                    Text("最近成功").frame(width: 90)
                    Text("最近尝试").frame(width: 90)
                    Text("同步状态").frame(width: 88, alignment: .trailing).gridColumnAlignment(.trailing)
                }
                .foregroundStyle(.secondary)
                ForEach(sources) { item in
                    let count = tokens[item.id, default: 0]
                    let known = item.hasUsageData || count > 0
                    GridRow {
                        Text(item.name).frame(maxWidth: .infinity, alignment: .leading).help(item.name)
                        Text(known ? store.countStyle.tokens(count) : "—")
                            .help(known ? count.formatted() : "暂无同步数据")
                        Text(formatSync(item.lastSync))
                        Text(formatSync(item.lastAttempt))
                        Text(item.syncLabel(at: now))
                            .foregroundStyle(item.syncWarning(at: now) ? Color.orange : Color.ink)
                    }
                    .accessibilityElement(children: .combine)
                }
            }
            .monospacedDigit()
        }
        .font(.caption)
        .lineLimit(1)
        .padding(12)
        .glassInset(radius: 12)
    }

    private func sourceCard(_ item: RemoteSource) -> some View {
        VStack(alignment: .leading, spacing: 7) {
            HStack(spacing: 8) {
                Text(item.name).font(.headline).lineLimit(1)
                Text(item.kindLabel)
                    .font(.caption2.weight(.medium))
                    .foregroundStyle(Color.ink)
                    .padding(.horizontal, 6).padding(.vertical, 2)
                    .background(Color.blue.opacity(0.1), in: Capsule())
                Spacer()
                Toggle("", isOn: Binding(
                    get: { item.enabled },
                    set: { enabled in
                        Task {
                            do {
                                try await store.setRemoteEnabled(id: item.id, enabled: enabled)
                                notice = enabled ? "已启用「\(item.name)」" : "已停用「\(item.name)」"
                                noticeIsError = false
                            } catch {
                                notice = error.localizedDescription
                                noticeIsError = true
                            }
                        }
                    }
                )).labelsHidden().toggleStyle(.switch).controlSize(.mini)
            }
            HStack(spacing: 8) {
                if !item.endpoint.isEmpty {
                    Text(item.endpoint).lineLimit(1).truncationMode(.middle)
                    Text("·")
                }
                Text("\(store.countStyle.records(item.records)) 条记录").monospacedDigit()
                Text("·")
                Text(item.lastSync > 0 ? "同步 \(formatSync(item.lastSync))" : "尚未同步").monospacedDigit()
            }.font(.caption).foregroundStyle(.secondary)
            if !item.lastError.isEmpty {
                Text(item.lastError).font(.caption).foregroundStyle(.orange).lineLimit(2)
            }
            HStack(spacing: 8) {
                Spacer()
                if item.kind == "snapshot" {
                    Button("导入") {
                        pickAndImport(into: item)
                    }.controlSize(.small)
                } else {
                    Button("同步") {
                        Task {
                            let feedback = await store.syncRemotes(id: item.id, dueOnly: false)
                            notice = feedback.ok ? "「\(item.name)」同步完成" : feedback.message
                            noticeIsError = feedback.isError
                        }
                    }.controlSize(.small).disabled(store.syncingRemotes)
                }
                Button("编辑") {
                    target = item
                    defaultKind = item.kind
                    confirmDeleteID = nil
                    editing = true
                }.controlSize(.small)
                if confirmDeleteID == item.id {
                    Button("确认删除", role: .destructive) {
                        Task {
                            do {
                                try await store.deleteRemote(id: item.id)
                                confirmDeleteID = nil
                                notice = "已删除「\(item.name)」"
                                noticeIsError = false
                            } catch {
                                notice = error.localizedDescription
                                noticeIsError = true
                            }
                        }
                    }.controlSize(.small)
                    Button("取消") { confirmDeleteID = nil }.controlSize(.small)
                } else {
                    Button("删除") { confirmDeleteID = item.id }.controlSize(.small)
                }
            }
        }
        .padding(12)
        .glassInset(radius: 12)
    }

    private func formatSync(_ unix: Int) -> String {
        guard unix > 0 else { return "—" }
        let date = Date(timeIntervalSince1970: TimeInterval(unix))
        let format: Date.FormatString = "\(month: .twoDigits)-\(day: .twoDigits) \(hour: .twoDigits(clock: .twentyFourHour, hourCycle: .zeroBased)):\(minute: .twoDigits)"
        return date.formatted(.verbatim(format, timeZone: store.zone, calendar: store.calendar))
    }

    private func pickAndImport(into item: RemoteSource) {
        guard let url = chooseSnapshotFile(store: store) else { return }
        Task {
            do {
                let res = try await store.importSnapshot(id: item.id, name: nil, file: url)
                notice = "已为「\(item.name)」导入 \(res.imported ?? 0) 条记录（共 \(res.total ?? 0) 条）"
                noticeIsError = false
            } catch {
                notice = error.localizedDescription
                noticeIsError = true
            }
        }
    }
}

@MainActor private func chooseSnapshotFile(store: Store) -> URL? {
    store.modalOpen = true
    defer { store.modalOpen = false }
    NSApp.activate(ignoringOtherApps: true)
    let panel = NSOpenPanel()
    panel.title = "选择 TokenBar 用量快照 JSON"
    panel.allowedContentTypes = [.json]
    panel.allowsMultipleSelection = false
    panel.canChooseDirectories = false
    return panel.runModal() == .OK ? panel.url : nil
}

private struct RemoteEditor: View {
    @Bindable var store: Store
    let existing: RemoteSource?
    let initialKind: String
    let onClose: (String?, Bool) -> Void

    @State private var name = ""
    @State private var kind = "ssh"
    @State private var url = ""
    @State private var token = ""
    @State private var clearToken = false
    @State private var allowInsecureHttp = false
    @State private var target = ""
    @State private var port = ""
    @State private var python = "python3"
    @State private var identity = ""
    @State private var autoSync = true
    @State private var snapshotFile: URL?
    @State private var testing = false
    @State private var saving = false
    @State private var detailLoaded = false
    @State private var status = ""
    @State private var statusError = false

    private var isEditing: Bool { existing != nil }
    private var needsDetail: Bool { existing?.isOnlineKind == true && !detailLoaded }

    private var canSave: Bool {
        let trimmedName = name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmedName.isEmpty, !saving, !testing, !needsDetail else { return false }
        if kind == "http" { return !url.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
        if kind == "ssh" { return !target.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
        return isEditing || snapshotFile != nil
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text(isEditing ? "编辑远程来源" : "添加远程来源").font(.headline)
                Spacer()
                Button("取消") { onClose(nil, false) }.controlSize(.small).disabled(saving)
            }
            if needsDetail {
                if statusError {
                    Text("读取连接配置失败，请返回列表后重试").foregroundStyle(.orange)
                } else {
                    ProgressView("正在读取连接配置…").controlSize(.small)
                }
                Spacer()
            } else {
                form
            }
        }
        .task(id: existing?.id) {
            guard let existing else { kind = initialKind; return }
            name = existing.name
            kind = existing.kind
            autoSync = existing.autoSync
            guard needsDetail else { return }
            do {
                let detail = try await store.fetchRemoteDetail(id: existing.id)
                guard !Task.isCancelled else { return }
                guard detail.id == existing.id, detail.kind == existing.kind, !detail.endpoint.isEmpty,
                      detail.kind != "ssh" || !detail.python.isEmpty else {
                    statusError = true
                    return
                }
                if detail.kind == "http" {
                    url = detail.endpoint
                    allowInsecureHttp = detail.allowInsecureHttp
                } else {
                    target = detail.endpoint
                    port = detail.port > 0 ? String(detail.port) : ""
                    python = detail.python
                    identity = detail.identity
                }
                detailLoaded = true
            } catch {
                statusError = true
            }
        }
    }

    @ViewBuilder private var form: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                VStack(alignment: .leading, spacing: 6) {
                    Text("自定义名称").font(.caption).foregroundStyle(.secondary)
                    TextField("如：公司 GPU 机 / 阿里云开发机", text: $name)
                        .textFieldStyle(.roundedBorder)
                    Text("接入方式").font(.caption).foregroundStyle(.secondary).padding(.top, 4)
                    Picker("接入方式", selection: $kind) {
                        Text("SSH 拉取").tag("ssh")
                        Text("HTTP 接口").tag("http")
                        Text("快照导入").tag("snapshot")
                    }.labelsHidden().pickerStyle(.segmented).disabled(isEditing)
                }.padding(12).glassInset(radius: 12)

                if kind == "http" {
                    httpFields
                } else if kind == "ssh" {
                    sshFields
                } else {
                    snapshotFields
                }

                if !status.isEmpty {
                    Text(status)
                        .font(.caption)
                        .foregroundStyle(statusError ? Color.orange : Color.ink)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
        HStack(spacing: 8) {
            if kind != "snapshot" {
                Button(testing ? "测试中…" : "测试连接") {
                    Task { await runTest() }
                }.disabled(testing || saving)
            }
            Spacer()
            Button("取消") { onClose(nil, false) }.disabled(saving)
            Button(saving ? "保存中…" : (kind == "snapshot" ? (isEditing ? "保存" : "导入并保存") : "保存并同步")) {
                Task { await runSave() }
            }.buttonStyle(.borderedProminent).disabled(!canSave)
        }
    }

    private var httpFields: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("接口地址（http:// 或 https://）").font(.caption).foregroundStyle(.secondary)
            TextField("https://your-server.example/v1/usage", text: $url)
                .textFieldStyle(.roundedBorder)
            Text(existing?.hasToken == true ? "Bearer 令牌（留空保留现有令牌）" : "Bearer 令牌（可选）")
                .font(.caption).foregroundStyle(.secondary)
            SecureField(existing?.hasToken == true ? "已保存令牌，输入可替换" : "可选", text: $token)
                .textFieldStyle(.roundedBorder)
                .disabled(clearToken)
            if existing?.hasToken == true {
                Toggle("清除已保存的令牌", isOn: $clearToken).font(.caption)
            }
            Toggle("允许内网 / Tailscale 明文 HTTP 传输令牌（仅限私有网段）", isOn: $allowInsecureHttp).font(.caption)
            Toggle("刷新时自动同步（每 5 分钟检查一次）", isOn: $autoSync).font(.callout)
        }.padding(12).glassInset(radius: 12)
    }

    private var sshFields: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("SSH 目标（user@host 或 ~/.ssh/config 别名）").font(.caption).foregroundStyle(.secondary)
            TextField("dev@example-server", text: $target)
                .textFieldStyle(.roundedBorder)
            HStack(spacing: 10) {
                VStack(alignment: .leading, spacing: 4) {
                    Text("端口").font(.caption).foregroundStyle(.secondary)
                    TextField("22", text: $port).textFieldStyle(.roundedBorder).frame(width: 90)
                }
                VStack(alignment: .leading, spacing: 4) {
                    Text("远程 Python 命令").font(.caption).foregroundStyle(.secondary)
                    TextField("python3", text: $python).textFieldStyle(.roundedBorder)
                }
            }
            Text("私钥路径（可选，默认使用系统 SSH 配置）").font(.caption).foregroundStyle(.secondary)
            TextField("~/.ssh/id_ed25519", text: $identity).textFieldStyle(.roundedBorder)
            Toggle("刷新时自动同步（每 5 分钟检查一次）", isOn: $autoSync).font(.callout)
            Text("通过 SSH 标准输入运行内置只读统计脚本，无需在服务器安装服务或开放端口，仅支持免密登录。")
                .font(.caption).foregroundStyle(.secondary)
        }.padding(12).glassInset(radius: 12)
    }

    private var snapshotFields: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("离线 JSON 快照").font(.caption).foregroundStyle(.secondary)
            HStack {
                Button("选择 JSON 快照文件") {
                    snapshotFile = chooseSnapshotFile(store: store)
                }
                if let snapshotFile {
                    Text(snapshotFile.lastPathComponent).font(.callout).lineLimit(1).truncationMode(.middle)
                } else {
                    Text(isEditing ? "不选择文件则仅修改名称" : "未选择文件").font(.callout).foregroundStyle(.secondary)
                }
            }
            Text("兼容 remote_agent.py 输出、旧版导出快照以及对象数组格式。")
                .font(.caption).foregroundStyle(.secondary)
        }.padding(12).glassInset(radius: 12)
    }

    private func parsedSSHPort() throws -> Int? {
        let raw = port.trimmingCharacters(in: .whitespacesAndNewlines)
        if raw.isEmpty { return nil }
        guard raw.allSatisfy({ $0.isASCII && $0.isNumber }), let num = Int(raw), (1...65535).contains(num) else {
            throw RemoteActionError(message: "SSH 端口需为 1–65535 的整数")
        }
        return num
    }

    private func buildRequest() throws -> RemoteSaveRequest {
        let trimmedName = name.trimmingCharacters(in: .whitespacesAndNewlines)
        if kind == "http" {
            return RemoteSaveRequest(
                name: trimmedName,
                kind: isEditing ? nil : "http",
                auto_sync: autoSync,
                url: url.trimmingCharacters(in: .whitespacesAndNewlines),
                token: clearToken ? "" : token,
                keep_token: !clearToken,
                clear_token: clearToken,
                allow_insecure_http: allowInsecureHttp,
                source_id: existing?.id
            )
        }
        if kind == "ssh" {
            return RemoteSaveRequest(
                name: trimmedName,
                kind: isEditing ? nil : "ssh",
                auto_sync: autoSync,
                target: target.trimmingCharacters(in: .whitespacesAndNewlines),
                port: try parsedSSHPort(),
                python: python.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? "python3" : python.trimmingCharacters(in: .whitespacesAndNewlines),
                identity: identity.trimmingCharacters(in: .whitespacesAndNewlines),
                source_id: existing?.id
            )
        }
        return RemoteSaveRequest(name: trimmedName, kind: isEditing ? nil : "snapshot", auto_sync: false)
    }

    private func runTest() async {
        testing = true
        defer { testing = false }
        do {
            var req = try buildRequest()
            req.kind = kind
            let res = try await store.testRemote(request: req)
            if res.ok {
                let list = (res.agents ?? []).map { names[$0] ?? $0 }.joined(separator: "、")
                status = "连接成功 · 读取到 \(res.records ?? 0) 条记录" + (list.isEmpty ? "" : "（\(list)）")
                statusError = false
            } else {
                status = res.error ?? "测试失败"
                statusError = true
            }
        } catch {
            status = error.localizedDescription
            statusError = true
        }
    }

    private func runSave() async {
        saving = true
        defer { saving = false }
        do {
            if kind == "snapshot" {
                let trimmedName = name.trimmingCharacters(in: .whitespacesAndNewlines)
                if let existing {
                    _ = try await store.saveRemote(id: existing.id, request: RemoteSaveRequest(name: trimmedName))
                    if let snapshotFile {
                        let res = try await store.importSnapshot(id: existing.id, name: nil, file: snapshotFile)
                        onClose("已更新「\(trimmedName)」并导入 \(res.imported ?? 0) 条记录", false)
                    } else {
                        onClose("已更新「\(trimmedName)」", false)
                    }
                } else if let snapshotFile {
                    let res = try await store.importSnapshot(id: nil, name: trimmedName, file: snapshotFile)
                    onClose("已导入「\(trimmedName)」（\(res.imported ?? 0) 条记录）", false)
                }
                return
            }
            let req = try buildRequest()
            let saved = try await store.saveRemote(id: existing?.id, request: req)
            let feedback = await store.syncRemotes(id: saved.id, dueOnly: false)
            if feedback.isError {
                onClose("已保存「\(saved.name)」，但首次同步失败：\(feedback.message)", true)
            } else if feedback.ok {
                onClose("已保存并同步「\(saved.name)」", false)
            } else {
                onClose("已保存「\(saved.name)」（\(feedback.message)）", false)
            }
        } catch {
            status = error.localizedDescription
            statusError = true
        }
    }
}
