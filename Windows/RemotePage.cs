using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using Microsoft.Win32;

namespace TokenBar
{
    sealed partial class Dashboard
    {
        string remoteNotice = "", confirmDeleteId = null;
        bool remoteNoticeError, editBusy, editClearToken, editHasToken, editAutoSync = true, editStatusError;
        string editSourceId = null, editName = "", editKind = "ssh", editUrl = "", editToken = "";
        string editTarget = "", editPort = "22", editPython = "python3", editIdentity = "", editSnapshotPath = "", editStatus = "";

        string FormatSyncTime(long unix)
        {
            if (unix <= 0) return "尚未同步";
            var dt = DateTimeOffset.FromUnixTimeSeconds(unix).LocalDateTime;
            return "同步 " + dt.ToString("MM-dd HH:mm");
        }

        void OpenRemoteEdit(RemoteSource item, string defaultKind = "ssh")
        {
            editSourceId = item != null ? item.id : null;
            editName = item != null ? item.name : "";
            editKind = item != null ? item.kind : defaultKind;
            editUrl = item != null && item.kind == "http" ? (item.endpoint ?? "") : "";
            editToken = "";
            editHasToken = item != null && item.has_token;
            editClearToken = false;
            editTarget = item != null && item.kind == "ssh" ? (item.endpoint ?? "") : "";
            editPort = item != null && item.port > 0 ? item.port.ToString() : "22";
            editPython = item != null && !String.IsNullOrEmpty(item.python) ? item.python : "python3";
            editIdentity = item != null ? (item.identity ?? "") : "";
            editAutoSync = item == null || item.auto_sync;
            editSnapshotPath = "";
            editStatus = "";
            editStatusError = false;
            confirmDeleteId = null;
            page = "remote-edit";
            Render();
        }

        string PickSnapshotFile()
        {
            dialogOpen = true;
            try
            {
                var dialog = new OpenFileDialog
                {
                    Title = "选择 TokenBar 用量快照 JSON",
                    Filter = "JSON 文件 (*.json)|*.json|所有文件 (*.*)|*.*",
                    Multiselect = false
                };
                return dialog.ShowDialog(this) == true ? dialog.FileName : null;
            }
            finally
            {
                dialogOpen = false;
            }
        }

        async Task ReloadSourcesAsync()
        {
            var reloaded = await Snapshot.Read(prefs.zone);
            if (reloaded.sources == null) reloaded.sources = new RemoteSource[0];
            data = reloaded;
            if (source != "" && source != "local" && !ActiveSources().Any(s => s.id == source)) source = "";
            if (agent != null && !VisibleAgents().Contains(agent)) agent = null;
            UpdateTray();
        }

        void RemotePage()
        {
            var p = canvas;
            var sources = AllSources();
            bool hasOnline = sources.Any(s => s.kind != "snapshot");
            TextAt(p, "支持任意服务器的 SSH 拉取、HTTP(S) 接口或离线 JSON 快照。", 20, 56, hasOnline ? 320 : 415, 12, Muted);
            if (hasOnline)
            {
                Chip(p, syncingRemotes ? "同步中…" : "全部同步", 352, 52, 92, () =>
                {
                    if (!syncingRemotes) _ = SyncAllAndNotify();
                });
            }
            Chip(p, "+ 添加来源", 452, 52, 93, () => OpenRemoteEdit(null, "ssh"), true);
            double top = 86;
            if (!String.IsNullOrEmpty(remoteNotice))
            {
                TextAt(p, remoteNotice, 20, 82, 524, 11, remoteNoticeError ? Brushes.DarkOrange : Blue);
                top = 104;
            }
            if (sources.Length == 0)
            {
                Box(p, 18, top + 8, 528, 220, Soft, 14);
                TextAt(p, "尚未接入远程服务器", 40, top + 58, 484, 16, Ink, true, TextAlignment.Center);
                TextAt(p, "添加后可为每台服务器自定义名称，并在看板顶部随时切换查看全部或单个来源。", 60, top + 92, 444, 12, Muted, false, TextAlignment.Center);
                Chip(p, "添加远程来源", 174, top + 138, 112, () => OpenRemoteEdit(null, "ssh"), true, 29);
                Chip(p, "导入快照", 296, top + 138, 96, () => OpenRemoteEdit(null, "snapshot"), false, 29);
                return;
            }
            var list = Scroll(18, top, 528, 632 - top);
            foreach (var item in sources)
            {
                var cardHeight = String.IsNullOrEmpty(item.last_error) ? 88 : 108;
                var row = new Canvas { Width = 508, Height = cardHeight };
                var card = new Border { Child = row, Margin = new Thickness(0, 0, 0, 8), Background = Soft, CornerRadius = new CornerRadius(12), BorderBrush = ColorOf("C0FFFFFF"), BorderThickness = new Thickness(1) };
                TextAt(row, item.name, 14, 10, 290, 14, Ink, true);
                var badge = Box(row, 312, 11, 74, 20, Hover, 10);
                badge.Child = new TextBlock { Text = item.KindLabel(), FontSize = 10, Foreground = Blue, HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center };
                var toggle = Put(row, new CheckBox { Content = "启用", IsChecked = item.enabled, FontSize = 11, Foreground = Muted }, 442, 11, 56, 20);
                toggle.Click += async (s, e) =>
                {
                    bool next = toggle.IsChecked == true;
                    var res = await RemoteClient.RunAsync(new[] { "update", item.id, "--json", "-" }, Json.Serialize(new Dictionary<string, object> { { "enabled", next } }));
                    if (res.ContainsKey("ok") && Convert.ToBoolean(res["ok"]))
                    {
                        remoteNotice = (next ? "已启用「" : "已停用「") + item.name + "」";
                        remoteNoticeError = false;
                        await ReloadSourcesAsync();
                    }
                    else
                    {
                        remoteNotice = res.ContainsKey("error") ? Convert.ToString(res["error"]) : "更新失败";
                        remoteNoticeError = true;
                    }
                    Render();
                };
                string meta = (String.IsNullOrEmpty(item.endpoint) ? "" : item.endpoint + "  ·  ") +
                    (prefs.chinese ? Count(item.records) : item.records.ToString("N0")) + " 条记录  ·  " + FormatSyncTime(item.last_sync);
                TextAt(row, meta, 14, 34, 480, 11, Muted).ToolTip = meta;
                double btnY = 56;
                if (!String.IsNullOrEmpty(item.last_error))
                {
                    TextAt(row, item.last_error, 14, 54, 480, 11, Brushes.DarkOrange).ToolTip = item.last_error;
                    btnY = 76;
                }
                if (item.kind == "snapshot")
                {
                    Chip(row, "导入", 282, btnY, 62, async () =>
                    {
                        var file = PickSnapshotFile();
                        if (String.IsNullOrEmpty(file)) return;
                        var res = await RemoteClient.RunAsync(new[] { "import", "--id", item.id, "--file", file });
                        if (res.ContainsKey("ok") && Convert.ToBoolean(res["ok"]))
                        {
                            remoteNotice = $"已为「{item.name}」导入 {res["imported"]} 条记录";
                            remoteNoticeError = false;
                            await ReloadSourcesAsync();
                        }
                        else
                        {
                            remoteNotice = res.ContainsKey("error") ? Convert.ToString(res["error"]) : "导入失败";
                            remoteNoticeError = true;
                        }
                        Render();
                    }, false, 23);
                }
                else
                {
                    Chip(row, "同步", 282, btnY, 62, async () =>
                    {
                        if (syncingRemotes) return;
                        await SyncRemotesAsync(item.id, false);
                        var updated = AllSources().FirstOrDefault(x => x.id == item.id);
                        if (updated != null && !String.IsNullOrEmpty(updated.last_error))
                        {
                            remoteNotice = updated.last_error;
                            remoteNoticeError = true;
                        }
                        else
                        {
                            remoteNotice = $"「{item.name}」同步完成";
                            remoteNoticeError = false;
                        }
                        Render();
                    }, false, 23);
                }
                Chip(row, "编辑", 352, btnY, 62, () => OpenRemoteEdit(item), false, 23);
                if (confirmDeleteId == item.id)
                {
                    Chip(row, "确认", 422, btnY, 44, async () =>
                    {
                        var res = await RemoteClient.RunAsync(new[] { "delete", item.id });
                        confirmDeleteId = null;
                        if (res.ContainsKey("ok") && Convert.ToBoolean(res["ok"]))
                        {
                            remoteNotice = $"已删除「{item.name}」";
                            remoteNoticeError = false;
                            await ReloadSourcesAsync();
                        }
                        else
                        {
                            remoteNotice = res.ContainsKey("error") ? Convert.ToString(res["error"]) : "删除失败";
                            remoteNoticeError = true;
                        }
                        Render();
                    }, true, 23);
                    Chip(row, "取消", 470, btnY, 34, () => { confirmDeleteId = null; Render(); }, false, 23);
                }
                else
                {
                    Chip(row, "删除", 422, btnY, 62, () => { confirmDeleteId = item.id; Render(); }, false, 23);
                }
                list.Children.Add(card);
            }
        }

        async Task SyncAllAndNotify()
        {
            await SyncRemotesAsync(null, false);
            remoteNotice = "已完成远程同步";
            remoteNoticeError = false;
            Render();
        }

        void RemoteEditPage()
        {
            var p = canvas;
            bool isEditing = !String.IsNullOrEmpty(editSourceId);
            TextAt(p, isEditing ? "编辑远程来源" : "添加远程来源", 20, 56, 300, 14, Ink, true);
            Box(p, 18, 82, 528, 108, Soft, 13);
            TextAt(p, "自定义名称", 32, 92, 200, 11, Muted);
            var nameBox = Put(p, new TextBox { Text = editName, VerticalContentAlignment = VerticalAlignment.Center, Padding = new Thickness(6, 0, 0, 0) }, 32, 110, 500, 26);
            nameBox.TextChanged += (s, e) => editName = nameBox.Text;
            TextAt(p, "接入方式", 32, 142, 120, 11, Muted);
            var kinds = new[] { "ssh", "http", "snapshot" };
            int curKind = Math.Max(0, Array.IndexOf(kinds, editKind));
            if (isEditing)
            {
                TextAt(p, editKind == "http" ? "HTTP 接口" : editKind == "ssh" ? "SSH 拉取" : "离线快照", 32, 160, 200, 12, Blue, true);
            }
            else
            {
                Segments(p, 32, 158, 300, new[] { "SSH 拉取", "HTTP 接口", "快照导入" }, curKind, i => { editKind = kinds[i]; editStatus = ""; Render(); });
            }

            PasswordBox tokenBox = null;
            if (editKind == "http")
            {
                Box(p, 18, 202, 528, 198, Soft, 13);
                TextAt(p, "接口地址（http:// 或 https://）", 32, 214, 300, 11, Muted);
                var urlBox = Put(p, new TextBox { Text = editUrl, VerticalContentAlignment = VerticalAlignment.Center, Padding = new Thickness(6, 0, 0, 0) }, 32, 232, 500, 26);
                urlBox.TextChanged += (s, e) => editUrl = urlBox.Text;
                TextAt(p, editHasToken ? "Bearer 令牌（留空保留现有令牌）" : "Bearer 令牌（可选）", 32, 268, 320, 11, Muted);
                tokenBox = Put(p, new PasswordBox { VerticalContentAlignment = VerticalAlignment.Center, Padding = new Thickness(6, 0, 0, 0), IsEnabled = !editClearToken }, 32, 286, 500, 26);
                if (!String.IsNullOrEmpty(editToken)) tokenBox.Password = editToken;
                tokenBox.PasswordChanged += (s, e) => editToken = tokenBox.Password;
                if (editHasToken)
                {
                    var clearChk = Put(p, new CheckBox { Content = "清除已保存的令牌", IsChecked = editClearToken, FontSize = 11 }, 32, 320, 200, 20);
                    clearChk.Click += (s, e) => { editClearToken = clearChk.IsChecked == true; tokenBox.IsEnabled = !editClearToken; };
                }
                var autoChk = Put(p, new CheckBox { Content = "刷新时自动同步（每 5 分钟检查一次）", IsChecked = editAutoSync, FontSize = 12 }, 32, 352, 320, 22);
                autoChk.Click += (s, e) => editAutoSync = autoChk.IsChecked == true;
            }
            else if (editKind == "ssh")
            {
                Box(p, 18, 202, 528, 240, Soft, 13);
                TextAt(p, "SSH 目标（user@host 或 ~/.ssh/config 别名）", 32, 214, 340, 11, Muted);
                var targetBox = Put(p, new TextBox { Text = editTarget, VerticalContentAlignment = VerticalAlignment.Center, Padding = new Thickness(6, 0, 0, 0) }, 32, 232, 500, 26);
                targetBox.TextChanged += (s, e) => editTarget = targetBox.Text;
                TextAt(p, "端口", 32, 268, 80, 11, Muted);
                var portBox = Put(p, new TextBox { Text = editPort, VerticalContentAlignment = VerticalAlignment.Center, Padding = new Thickness(6, 0, 0, 0) }, 32, 286, 95, 26);
                portBox.TextChanged += (s, e) => editPort = portBox.Text;
                TextAt(p, "远程 Python 命令", 142, 268, 200, 11, Muted);
                var pyBox = Put(p, new TextBox { Text = editPython, VerticalContentAlignment = VerticalAlignment.Center, Padding = new Thickness(6, 0, 0, 0) }, 142, 286, 390, 26);
                pyBox.TextChanged += (s, e) => editPython = pyBox.Text;
                TextAt(p, "私钥路径（可选，默认使用系统 SSH 配置）", 32, 322, 340, 11, Muted);
                var idBox = Put(p, new TextBox { Text = editIdentity, VerticalContentAlignment = VerticalAlignment.Center, Padding = new Thickness(6, 0, 0, 0) }, 32, 340, 500, 26);
                idBox.TextChanged += (s, e) => editIdentity = idBox.Text;
                var autoChk = Put(p, new CheckBox { Content = "刷新时自动同步（每 5 分钟检查一次）", IsChecked = editAutoSync, FontSize = 12 }, 32, 378, 320, 22);
                autoChk.Click += (s, e) => editAutoSync = autoChk.IsChecked == true;
                TextAt(p, "通过 SSH 标准输入运行内置只读统计脚本，无需在服务器开放端口。", 32, 408, 496, 11, Muted);
            }
            else
            {
                Box(p, 18, 202, 528, 130, Soft, 13);
                TextAt(p, "离线 JSON 快照", 32, 214, 240, 11, Muted);
                Chip(p, "选择 JSON 快照文件", 32, 238, 160, () =>
                {
                    var picked = PickSnapshotFile();
                    if (!String.IsNullOrEmpty(picked)) { editSnapshotPath = picked; Render(); }
                }, false, 28);
                TextAt(p, String.IsNullOrEmpty(editSnapshotPath) ? (isEditing ? "不选择文件则仅修改名称" : "未选择文件") : Path.GetFileName(editSnapshotPath), 204, 243, 320, 12, Muted);
                TextAt(p, "兼容 remote_agent.py 输出、旧版快照以及对象数组格式。", 32, 284, 496, 11, Muted);
            }

            if (!String.IsNullOrEmpty(editStatus))
                TextAt(p, editStatus, 20, 456, 524, 12, editStatusError ? Brushes.DarkOrange : Blue);

            if (editKind != "snapshot")
            {
                Chip(p, editBusy ? "测试中…" : "测试连接", 18, 592, 98, async () =>
                {
                    if (editBusy) return;
                    editBusy = true; editStatus = "正在测试连接…"; editStatusError = false; Render();
                    var res = await RemoteClient.RunAsync(new[] { "test", "--json", "-" }, Json.Serialize(BuildEditPayload(true)));
                    editBusy = false;
                    if (res.ContainsKey("ok") && Convert.ToBoolean(res["ok"]))
                    {
                        var rec = res.ContainsKey("records") ? Convert.ToInt64(res["records"]) : 0;
                        editStatus = $"连接成功 · 读取到 {rec} 条记录";
                        editStatusError = false;
                    }
                    else
                    {
                        editStatus = res.ContainsKey("error") ? Convert.ToString(res["error"]) : "测试失败";
                        editStatusError = true;
                    }
                    Render();
                }, false, 30);
            }
            Chip(p, "取消", 342, 592, 82, () => { page = "remotes"; Render(); }, false, 30);
            Chip(p, editBusy ? "保存中…" : (editKind == "snapshot" ? (isEditing ? "保存" : "导入并保存") : "保存并同步"), 432, 592, 114, async () =>
            {
                if (editBusy) return;
                await SaveRemoteEditAsync();
            }, true, 30);
        }

        Dictionary<string, object> BuildEditPayload(bool includeKind)
        {
            var payload = new Dictionary<string, object> { { "name", (editName ?? "").Trim() } };
            if (includeKind) payload["kind"] = editKind;
            if (!String.IsNullOrEmpty(editSourceId)) payload["source_id"] = editSourceId;
            if (editKind == "http")
            {
                payload["url"] = (editUrl ?? "").Trim();
                payload["auto_sync"] = editAutoSync;
                payload["token"] = editClearToken ? "" : (editToken ?? "");
                payload["keep_token"] = !editClearToken;
                payload["clear_token"] = editClearToken;
            }
            else if (editKind == "ssh")
            {
                int portNum;
                if (!Int32.TryParse((editPort ?? "").Trim(), out portNum)) portNum = 22;
                payload["target"] = (editTarget ?? "").Trim();
                payload["port"] = portNum;
                payload["python"] = String.IsNullOrWhiteSpace(editPython) ? "python3" : editPython.Trim();
                payload["identity"] = (editIdentity ?? "").Trim();
                payload["auto_sync"] = editAutoSync;
            }
            return payload;
        }

        async Task SaveRemoteEditAsync()
        {
            string trimmedName = (editName ?? "").Trim();
            if (trimmedName == "") { editStatus = "请输入自定义名称"; editStatusError = true; Render(); return; }
            editBusy = true; Render();
            try
            {
                if (editKind == "snapshot")
                {
                    if (!String.IsNullOrEmpty(editSourceId))
                    {
                        var upd = await RemoteClient.RunAsync(new[] { "update", editSourceId, "--json", "-" }, Json.Serialize(new Dictionary<string, object> { { "name", trimmedName } }));
                        if (!upd.ContainsKey("ok") || !Convert.ToBoolean(upd["ok"]))
                        {
                            editStatus = upd.ContainsKey("error") ? Convert.ToString(upd["error"]) : "保存失败";
                            editStatusError = true; return;
                        }
                        if (!String.IsNullOrEmpty(editSnapshotPath))
                        {
                            var imp = await RemoteClient.RunAsync(new[] { "import", "--id", editSourceId, "--file", editSnapshotPath });
                            if (!imp.ContainsKey("ok") || !Convert.ToBoolean(imp["ok"]))
                            {
                                editStatus = imp.ContainsKey("error") ? Convert.ToString(imp["error"]) : "导入失败";
                                editStatusError = true; return;
                            }
                            remoteNotice = $"已更新「{trimmedName}」并导入 {imp["imported"]} 条记录";
                        }
                        else remoteNotice = $"已更新「{trimmedName}」";
                    }
                    else
                    {
                        if (String.IsNullOrEmpty(editSnapshotPath)) { editStatus = "请选择 JSON 快照文件"; editStatusError = true; return; }
                        var imp = await RemoteClient.RunAsync(new[] { "import", "--name", trimmedName, "--file", editSnapshotPath });
                        if (!imp.ContainsKey("ok") || !Convert.ToBoolean(imp["ok"]))
                        {
                            editStatus = imp.ContainsKey("error") ? Convert.ToString(imp["error"]) : "导入失败";
                            editStatusError = true; return;
                        }
                        remoteNotice = $"已导入「{trimmedName}」（{imp["imported"]} 条记录）";
                    }
                    remoteNoticeError = false;
                    await ReloadSourcesAsync();
                    page = "remotes";
                    return;
                }

                bool isEditing = !String.IsNullOrEmpty(editSourceId);
                var args = isEditing ? new[] { "update", editSourceId, "--json", "-" } : new[] { "add", "--json", "-" };
                var res = await RemoteClient.RunAsync(args, Json.Serialize(BuildEditPayload(!isEditing)));
                if (!res.ContainsKey("ok") || !Convert.ToBoolean(res["ok"]))
                {
                    editStatus = res.ContainsKey("error") ? Convert.ToString(res["error"]) : "保存失败";
                    editStatusError = true; return;
                }
                var savedDict = res["source"] as Dictionary<string, object>;
                string savedId = savedDict != null && savedDict.ContainsKey("id") ? Convert.ToString(savedDict["id"]) : editSourceId;
                await ReloadSourcesAsync();
                await SyncRemotesAsync(savedId, false);
                var refreshed = AllSources().FirstOrDefault(x => x.id == savedId);
                if (refreshed != null && !String.IsNullOrEmpty(refreshed.last_error))
                {
                    remoteNotice = $"已保存「{trimmedName}」，但首次同步失败：{refreshed.last_error}";
                    remoteNoticeError = true;
                }
                else
                {
                    remoteNotice = $"已保存并同步「{trimmedName}」";
                    remoteNoticeError = false;
                }
                page = "remotes";
            }
            finally
            {
                editBusy = false;
                Render();
            }
        }
    }
}
