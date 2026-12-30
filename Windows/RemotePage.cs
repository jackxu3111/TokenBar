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
        bool remoteNoticeError, editBusy, editClearToken, editHasToken, editAllowInsecureHttp, editAutoSync = true, editStatusError;
        string editSourceId = null, editName = "", editKind = "ssh", editUrl = "", editToken = "";
        string editTarget = "", editPort = "", editPython = "python3", editIdentity = "", editSnapshotPath = "", editStatus = "";
        int editSession = 0;
        bool needsDetail;

        static string FormatSyncTime(long unix, string reportTime)
        {
            if (unix <= 0 || unix > 253402300799L) return "—";
            if (!String.IsNullOrEmpty(reportTime)) return reportTime;
            return DateTimeOffset.FromUnixTimeSeconds(unix).ToString("MM-dd HH:mm'Z'", System.Globalization.CultureInfo.InvariantCulture);
        }

        void AddHealthOverview(StackPanel list, RemoteSource[] sources)
        {
            var tokens = data.RemoteTodayTokens();
            long now = DateTimeOffset.UtcNow.ToUnixTimeSeconds();
            var table = new Canvas { Width = 508, Height = 65 + 24.0 * sources.Length };
            list.Children.Add(new Border
            {
                Child = table, Margin = new Thickness(0, 0, 0, 8),
                Background = Soft, CornerRadius = new CornerRadius(12)
            });
            TextAt(table, "多机总览", 14, 9, 100, 14, Ink, true);
            TextAt(table, "全部智能体 · " + data.today + " · " + (String.IsNullOrEmpty(lastZone) ? prefs.zone : lastZone),
                   120, 12, 374, 11, Muted, false, TextAlignment.Right);
            TextAt(table, "来源", 14, 35, 115, 11, Muted);
            TextAt(table, "今日 Token", 133, 35, 72, 11, Muted, false, TextAlignment.Right);
            TextAt(table, "最近成功", 215, 35, 90, 11, Muted, false, TextAlignment.Center);
            TextAt(table, "最近尝试", 311, 35, 90, 11, Muted, false, TextAlignment.Center);
            TextAt(table, "同步状态", 405, 35, 89, 11, Muted, false, TextAlignment.Right);
            double y = 57;
            foreach (var item in sources)
            {
                long value;
                tokens.TryGetValue(item.id, out value);
                bool known = item.HasUsageData || value > 0;
                string count = known ? Count(value) : "—";
                var color = item.SyncWarning(now) ? Brushes.DarkOrange : Blue;
                TextAt(table, item.name, 14, y, 115, 12, Ink).ToolTip = item.name;
                TextAt(table, count, 133, y, 72, 12, Ink, false, TextAlignment.Right).ToolTip = known ? value.ToString("N0") : "暂无同步数据";
                TextAt(table, FormatSyncTime(item.last_sync, item.last_sync_time), 215, y, 90, 11, Ink, false, TextAlignment.Center);
                TextAt(table, FormatSyncTime(item.last_attempt, item.last_attempt_time), 311, y, 90, 11, Ink, false, TextAlignment.Center);
                TextAt(table, item.SyncLabel(now), 405, y, 89, 11, color, false, TextAlignment.Right);
                y += 24;
            }
        }

        void OpenRemoteEdit(RemoteSource item, string defaultKind = "ssh")
        {
            int token = ++editSession;
            editSourceId = item != null ? item.id : null;
            editName = item != null ? item.name : "";
            editKind = item != null ? item.kind : defaultKind;
            needsDetail = item != null && item.kind != "snapshot";
            editUrl = "";
            editToken = "";
            editHasToken = item != null && item.has_token;
            editAllowInsecureHttp = item != null && item.allow_insecure_http;
            editClearToken = false;
            editTarget = "";
            editPort = item != null && item.port > 0 ? item.port.ToString() : "";
            editPython = "python3";
            editIdentity = "";
            editAutoSync = item == null || item.auto_sync;
            editSnapshotPath = "";
            editStatus = "";
            editStatusError = false;
            confirmDeleteId = null;
            page = "remote-edit";
            Render();
            if (needsDetail)
            {
                _ = LoadRemoteEditDetailAsync(item.id, token);
            }
        }

        async Task LoadRemoteEditDetailAsync(string sourceId, int token)
        {
            try
            {
                var res = await RemoteClient.RunAsync(new[] { "get", sourceId });
                if (token != editSession || page != "remote-edit" || editSourceId != sourceId) return;
                if (!res.ContainsKey("ok") || !Convert.ToBoolean(res["ok"])) throw new InvalidDataException();
                var detail = Json.ConvertToType<RemoteSource>(res["source"]);
                if (detail == null || detail.id != sourceId || detail.kind != editKind ||
                    String.IsNullOrWhiteSpace(detail.endpoint)) throw new InvalidDataException();
                if (editKind == "http")
                {
                    editUrl = detail.endpoint;
                    editAllowInsecureHttp = detail.allow_insecure_http;
                }
                else if (editKind == "ssh")
                {
                    if (detail.identity == null || String.IsNullOrWhiteSpace(detail.python)) throw new InvalidDataException();
                    editTarget = detail.endpoint;
                    editIdentity = detail.identity;
                    editPort = detail.port > 0 ? detail.port.ToString() : "";
                    editPython = detail.python;
                }
                needsDetail = false;
            }
            catch (Exception)
            {
                if (token != editSession || page != "remote-edit" || editSourceId != sourceId) return;
                editStatusError = true;
            }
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
            await ReloadAfterRemoteAsync();
        }

        void RemotePage()
        {
            var p = canvas;
            var sources = AllSources();
            var online = sources.Where(s => s.IsOnlineSource).ToArray();
            bool hasOnline = online.Length > 0;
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
            if (hasOnline) AddHealthOverview(list, online);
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
                    try
                    {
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
                    }
                    catch (Exception)
                    {
                        remoteNotice = "更新失败，请检查运行环境";
                        remoteNoticeError = true;
                    }
                    Render();
                };
                string lastSync = item.last_sync > 0 ? "同步 " + FormatSyncTime(item.last_sync, item.last_sync_time) : "尚未同步";
                string meta = (String.IsNullOrEmpty(item.endpoint) ? "" : item.endpoint + "  ·  ") +
                    (prefs.chinese ? Count(item.records) : item.records.ToString("N0")) + " 条记录  ·  " + lastSync;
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
                        try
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
                        }
                        catch (Exception)
                        {
                            remoteNotice = "导入失败，请检查文件和运行环境";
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
                        try
                        {
                            var fb = await SyncRemotesAsync(item.id, false);
                            remoteNotice = fb.Ok ? $"「{item.name}」同步完成" : fb.Message;
                            remoteNoticeError = fb.IsError;
                        }
                        catch (Exception)
                        {
                            remoteNotice = "同步失败";
                            remoteNoticeError = true;
                        }
                        Render();
                    }, false, 23);
                }
                Chip(row, "编辑", 352, btnY, 62, () => OpenRemoteEdit(item), false, 23);
                if (confirmDeleteId == item.id)
                {
                    Chip(row, "确认", 422, btnY, 44, async () =>
                    {
                        try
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
                        }
                        catch (Exception)
                        {
                            confirmDeleteId = null;
                            remoteNotice = "删除失败，请检查运行环境";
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
            try
            {
                var fb = await SyncRemotesAsync(null, false);
                remoteNotice = fb.Message;
                remoteNoticeError = fb.IsError;
            }
            catch (Exception)
            {
                remoteNotice = "远程同步失败";
                remoteNoticeError = true;
            }
            Render();
        }

        void RemoteEditPage()
        {
            var p = canvas;
            bool isEditing = !String.IsNullOrEmpty(editSourceId);
            TextAt(p, isEditing ? "编辑远程来源" : "添加远程来源", 20, 56, 300, 14, Ink, true);
            if (needsDetail)
            {
                TextAt(p, editStatusError ? "读取连接配置失败，请返回列表后重试" : "正在读取连接配置…",
                       20, 98, 510, 13, editStatusError ? Brushes.DarkOrange : Muted);
                return;
            }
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
                Box(p, 18, 202, 528, 224, Soft, 13);
                TextAt(p, "接口地址（http:// 或 https://）", 32, 214, 300, 11, Muted);
                var urlBox = Put(p, new TextBox { Text = editUrl, VerticalContentAlignment = VerticalAlignment.Center, Padding = new Thickness(6, 0, 0, 0) }, 32, 232, 500, 26);
                urlBox.TextChanged += (s, e) => editUrl = urlBox.Text;
                TextAt(p, editHasToken ? "Bearer 令牌（留空保留现有令牌）" : "Bearer 令牌（可选）", 32, 268, 320, 11, Muted);
                tokenBox = Put(p, new PasswordBox { VerticalContentAlignment = VerticalAlignment.Center, Padding = new Thickness(6, 0, 0, 0), IsEnabled = !editClearToken }, 32, 286, 500, 26);
                if (!String.IsNullOrEmpty(editToken)) tokenBox.Password = editToken;
                tokenBox.PasswordChanged += (s, e) => editToken = tokenBox.Password;
                double optY = 320;
                if (editHasToken)
                {
                    var clearChk = Put(p, new CheckBox { Content = "清除已保存的令牌", IsChecked = editClearToken, FontSize = 11 }, 32, optY, 200, 20);
                    clearChk.Click += (s, e) => { editClearToken = clearChk.IsChecked == true; tokenBox.IsEnabled = !editClearToken; };
                    optY += 26;
                }
                var insecureChk = Put(p, new CheckBox { Content = "允许内网 / Tailscale 明文 HTTP 传输令牌（仅限私有网段）", IsChecked = editAllowInsecureHttp, FontSize = 11 }, 32, optY, 460, 20);
                insecureChk.Click += (s, e) => editAllowInsecureHttp = insecureChk.IsChecked == true;
                var autoChk = Put(p, new CheckBox { Content = "刷新时自动同步（每 5 分钟检查一次）", IsChecked = editAutoSync, FontSize = 12 }, 32, optY + 28, 320, 22);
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
                    string payloadError;
                    var payload = BuildEditPayload(true, out payloadError);
                    if (payloadError != null) { editStatus = payloadError; editStatusError = true; Render(); return; }
                    int session = editSession;
                    editBusy = true; editStatus = "正在测试连接…"; editStatusError = false; Render();
                    try
                    {
                        var res = await RemoteClient.RunAsync(new[] { "test", "--json", "-" }, Json.Serialize(payload));
                        if (session != editSession) return;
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
                    }
                    catch (Exception)
                    {
                        if (session != editSession) return;
                        editStatus = "测试失败，请检查运行环境";
                        editStatusError = true;
                    }
                    finally
                    {
                        if (session == editSession) { editBusy = false; Render(); }
                    }
                }, false, 30);
            }
            var cancelBtn = Chip(p, "取消", 342, 592, 82, () => { if (!editBusy) { page = "remotes"; Render(); } }, false, 30);
            if (editBusy) { cancelBtn.Opacity = 0.5; cancelBtn.IsEnabled = false; }
            Chip(p, editBusy ? "保存中…" : (editKind == "snapshot" ? (isEditing ? "保存" : "导入并保存") : "保存并同步"), 432, 592, 114, async () =>
            {
                if (editBusy) return;
                await SaveRemoteEditAsync();
            }, true, 30);
        }

        Dictionary<string, object> BuildEditPayload(bool includeKind, out string validationError)
        {
            validationError = null;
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
                payload["allow_insecure_http"] = editAllowInsecureHttp;
            }
            else if (editKind == "ssh")
            {
                string rawPort = (editPort ?? "").Trim();
                if (rawPort == "")
                {
                    payload["port"] = null;
                }
                else
                {
                    int portNum;
                    if (!rawPort.All(ch => ch >= '0' && ch <= '9') || !Int32.TryParse(rawPort, out portNum) || portNum < 1 || portNum > 65535)
                    {
                        validationError = "SSH 端口需为 1–65535 的整数";
                        return null;
                    }
                    payload["port"] = portNum;
                }
                payload["target"] = (editTarget ?? "").Trim();
                payload["python"] = String.IsNullOrWhiteSpace(editPython) ? "python3" : editPython.Trim();
                payload["identity"] = (editIdentity ?? "").Trim();
                payload["auto_sync"] = editAutoSync;
            }
            return payload;
        }

        async Task SaveRemoteEditAsync()
        {
            string frozenSourceId = editSourceId;
            string frozenKind = editKind;
            string frozenName = (editName ?? "").Trim();
            string frozenSnapshotPath = editSnapshotPath;
            int session = editSession;
            if (frozenName == "") { editStatus = "请输入自定义名称"; editStatusError = true; Render(); return; }
            string payloadError = null;
            Dictionary<string, object> frozenPayload = null;
            if (frozenKind != "snapshot")
            {
                frozenPayload = BuildEditPayload(String.IsNullOrEmpty(frozenSourceId), out payloadError);
                if (payloadError != null) { editStatus = payloadError; editStatusError = true; Render(); return; }
            }
            editBusy = true; Render();
            try
            {
                if (frozenKind == "snapshot")
                {
                    if (!String.IsNullOrEmpty(frozenSourceId))
                    {
                        var upd = await RemoteClient.RunAsync(new[] { "update", frozenSourceId, "--json", "-" }, Json.Serialize(new Dictionary<string, object> { { "name", frozenName } }));
                        if (session != editSession) return;
                        if (!upd.ContainsKey("ok") || !Convert.ToBoolean(upd["ok"]))
                        {
                            editStatus = upd.ContainsKey("error") ? Convert.ToString(upd["error"]) : "保存失败";
                            editStatusError = true; return;
                        }
                        if (!String.IsNullOrEmpty(frozenSnapshotPath))
                        {
                            var imp = await RemoteClient.RunAsync(new[] { "import", "--id", frozenSourceId, "--file", frozenSnapshotPath });
                            if (session != editSession) return;
                            if (!imp.ContainsKey("ok") || !Convert.ToBoolean(imp["ok"]))
                            {
                                editStatus = imp.ContainsKey("error") ? Convert.ToString(imp["error"]) : "导入失败";
                                editStatusError = true; return;
                            }
                            remoteNotice = $"已更新「{frozenName}」并导入 {imp["imported"]} 条记录";
                        }
                        else remoteNotice = $"已更新「{frozenName}」";
                    }
                    else
                    {
                        if (String.IsNullOrEmpty(frozenSnapshotPath)) { editStatus = "请选择 JSON 快照文件"; editStatusError = true; return; }
                        var imp = await RemoteClient.RunAsync(new[] { "import", "--name", frozenName, "--file", frozenSnapshotPath });
                        if (session != editSession) return;
                        if (!imp.ContainsKey("ok") || !Convert.ToBoolean(imp["ok"]))
                        {
                            editStatus = imp.ContainsKey("error") ? Convert.ToString(imp["error"]) : "导入失败";
                            editStatusError = true; return;
                        }
                        remoteNotice = $"已导入「{frozenName}」（{imp["imported"]} 条记录）";
                    }
                    remoteNoticeError = false;
                    await ReloadSourcesAsync();
                    if (session == editSession) page = "remotes";
                    return;
                }

                bool isEditing = !String.IsNullOrEmpty(frozenSourceId);
                var args = isEditing ? new[] { "update", frozenSourceId, "--json", "-" } : new[] { "add", "--json", "-" };
                var res = await RemoteClient.RunAsync(args, Json.Serialize(frozenPayload));
                if (session != editSession) return;
                if (!res.ContainsKey("ok") || !Convert.ToBoolean(res["ok"]))
                {
                    editStatus = res.ContainsKey("error") ? Convert.ToString(res["error"]) : "保存失败";
                    editStatusError = true; return;
                }
                var savedDict = res.ContainsKey("source") ? res["source"] as Dictionary<string, object> : null;
                string savedId = savedDict != null && savedDict.ContainsKey("id") ? Convert.ToString(savedDict["id"]) : frozenSourceId;
                await ReloadSourcesAsync();
                if (session != editSession) return;
                var fb = await SyncRemotesAsync(savedId, false);
                if (session != editSession) return;
                if (fb.IsError)
                {
                    remoteNotice = $"已保存「{frozenName}」，但首次同步失败：{fb.Message}";
                    remoteNoticeError = true;
                }
                else if (fb.Ok)
                {
                    remoteNotice = $"已保存并同步「{frozenName}」";
                    remoteNoticeError = false;
                }
                else
                {
                    remoteNotice = $"已保存「{frozenName}」（{fb.Message}）";
                    remoteNoticeError = false;
                }
                page = "remotes";
            }
            catch (Exception)
            {
                if (session == editSession)
                {
                    editStatus = "保存失败，请检查运行环境";
                    editStatusError = true;
                }
            }
            finally
            {
                if (session == editSession)
                {
                    editBusy = false;
                    Render();
                }
            }
        }
    }
}
