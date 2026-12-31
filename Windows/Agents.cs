using System;
using System.Collections.Generic;
using System.Linq;
using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Animation;
using Microsoft.Win32;

namespace TokenBar
{
    sealed partial class Dashboard
    {
        static readonly string[] Zones = new[] { "local", "Asia/Shanghai", "UTC", "America/Los_Angeles", "Asia/Tokyo", "America/New_York", "Europe/London" }
            .Concat(File.ReadAllLines(Path.Combine(Root, "zones.txt"))).Distinct().ToArray();
        static string ZoneName(string z)
        {
            switch (z)
            {
                case "local": return "跟随系统";
                case "Asia/Shanghai": return "北京时间";
                case "Asia/Tokyo": return "东京";
                case "America/Los_Angeles": return "洛杉矶";
                case "America/New_York": return "纽约";
                case "Europe/London": return "伦敦";
                case "Asia/Hong_Kong": return "香港";
                case "Asia/Singapore": return "新加坡";
                default: return z;
            }
        }
        void ZonePage()
        {
            var search = Put(canvas, new TextBox { Padding = new Thickness(7), VerticalContentAlignment = VerticalAlignment.Center }, 19, 57, 523, 34);
            TextAt(canvas, "搜索城市或时区 ID · 每天当地零点换日，早期仅有日期的记录保留原日期", 20, 103, 515, 12, Muted);
            var body = Scroll(18, 132, 526, 491);
            Action update = () =>
            {
                body.Children.Clear();
                foreach (var id in Zones.Where(z => (ZoneName(z) + " " + z).IndexOf(search.Text, StringComparison.OrdinalIgnoreCase) >= 0))
                {
                    var button = new Canvas { Width = 505, Height = 38, Cursor = Cursors.Hand, Background = id == prefs.zone ? Hover : Brushes.Transparent };
                    RoundRow(button);
                    TextAt(button, ZoneName(id), 10, 8, 258, 13, Ink, true);
                    TextAt(button, id == prefs.zone ? "✓   " + id : id, 270, 8, 224, 12, Blue, false, TextAlignment.Right);
                    button.MouseLeftButtonUp += (s, e) =>
                    {
                        prefs.zone = id; selected = null; page = "settings"; Save(); Render(); _ = RefreshUsage();
                    };
                    body.Children.Add(button);
                }
            };
            search.TextChanged += (s, e) => update(); update();
        }

        static void Move(List<string> order, string[] visible, int from, int to)
        {
            var sorted = visible.ToList();
            var key = sorted[from]; sorted.RemoveAt(from); sorted.Insert(to, key);
            int j = 0;
            for (int i = 0; i < order.Count; i++) if (visible.Contains(order[i])) order[i] = sorted[j++];
        }
        string AgentUsageHint(string key)
        {
            var total = new Report(data, Today, days, selected, key, 0, custom, source, Included, projectScope).Sum;
            string period = selected?.ToString("yyyy-MM-dd") ?? (days == 0 ? "全部历史" : days == 1 ? "今天" : $"近 {days} 天");
            return $"{NameOf(key)}  ·  {period}\n{total.Tokens:N0} Token  ·  {total.Records:N0} 次\nAPI 估值  {Money(total.Cost)}";
        }
        void AgentStrip(Canvas p, Report report)
        {
            var keys = VisibleAgents();
            var width = 528;
            Box(p, 17, 52, width, 37, Soft, 11);
            if (keys.Length == 0)
            {
                Chip(p, "智能体设置", 21, 57, 116, () => { page = "settings"; Render(); });
                return;
            }
            Chip(p, "全部", 21, 56, 48, () => { agent = null; Render(); }, agent == null, 29);
            const double minPitch = 28.0;
            double availWidth = width - 58.0;
            int maxSlots = Math.Max(1, (int)Math.Floor(availWidth / minPitch));
            int hiddenCount = 0;
            if (keys.Length > maxSlots)
            {
                int keep = Math.Max(1, (int)Math.Floor((availWidth - 40.0) / minPitch));
                var shown = keys.Take(keep).ToList();
                if (agent != null && !shown.Contains(agent) && keys.Contains(agent))
                    shown[shown.Count - 1] = agent;
                hiddenCount = keys.Length - shown.Count;
                keys = shown.ToArray();
                availWidth -= 40.0;
            }
            double pitch = Math.Max(minPitch, availWidth / keys.Length);
            var tiles = new List<Border>();
            var hole = Box(p, 0, 56, Math.Max(25.0, pitch - 3), 29, Hover); hole.Visibility = Visibility.Hidden;
            for (int n = 0; n < keys.Length; n++)
            {
                int start = n, slot = n; double x = 72 + n * pitch, origin = 0;
                string key = keys[n];
                var tile = Box(p, x, 56, Math.Max(25.0, pitch - 3), 29, agent == key ? Hover : Brushes.Transparent);
                tile.Child = Logo(key, key == "agy" ? 25 : 20);
                tile.Cursor = Cursors.Hand;
                var hint = new ToolTip { Placement = System.Windows.Controls.Primitives.PlacementMode.Bottom,
                    PlacementTarget = tile, VerticalOffset = 5, FontSize = 13 };
                tile.ToolTip = hint;
                ToolTipService.SetInitialShowDelay(tile, 160);
                ToolTipService.SetBetweenShowDelay(tile, 350);
                tile.ToolTipOpening += (s, e) =>
                {
                    if (dragging || Mouse.Captured != null) { e.Handled = true; return; }
                    hint.Content = AgentUsageHint(key);
                };
                tile.MouseEnter += (s, e) => { if (!dragging) tile.Background = Hover; };
                tile.MouseLeave += (s, e) => { if (!dragging && agent != key) tile.Background = Brushes.Transparent; };
                if (agent == key) { tile.BorderBrush = Blue; tile.BorderThickness = new Thickness(1); }
                tiles.Add(tile);
                tile.MouseLeftButtonDown += (s, e) =>
                {
                    origin = e.GetPosition(p).X; slot = start;
                    tile.CaptureMouse(); e.Handled = true;
                };
                tile.MouseMove += (s, e) =>
                {
                    if (!tile.IsMouseCaptured || e.LeftButton != MouseButtonState.Pressed) return;
                    double delta = e.GetPosition(p).X - origin;
                    if (!dragging && Math.Abs(delta) < 5) return;
                    dragging = true; Panel.SetZIndex(tile, 5); tile.Background = White;
                    Canvas.SetLeft(tile, Math.Max(72, Math.Min(72 + pitch * (keys.Length - 1), x + delta)));
                    double position = start + delta / pitch;
                    int next = Math.Abs(position - slot) < .56 ? slot : Math.Max(0, Math.Min(keys.Length - 1, (int)Math.Round(position)));
                    hole.Visibility = Visibility.Visible; Canvas.SetLeft(hole, 72 + pitch * next);
                    if (next == slot) return;
                    slot = next;
                    for (int j = 0; j < tiles.Count; j++)
                    {
                        if (j == start) continue;
                        int dest = j + (j > start && j <= slot ? -1 : j < start && j >= slot ? 1 : 0);
                        tiles[j].BeginAnimation(Canvas.LeftProperty, new DoubleAnimation(72 + pitch * dest, TimeSpan.FromMilliseconds(SystemParameters.ClientAreaAnimation ? 155 : 0))
                        {
                            EasingFunction = new CubicEase { EasingMode = EasingMode.EaseOut }
                        });
                    }
                };
                tile.MouseLeftButtonUp += (s, e) =>
                {
                    if (!tile.IsMouseCaptured) return;
                    bool moved = dragging; dragging = false; tile.ReleaseMouseCapture();
                    if (!moved) { agent = key; Render(); return; }
                    Move(prefs.order, keys, start, slot); Save();
                    var snap = new DoubleAnimation(72 + pitch * slot, TimeSpan.FromMilliseconds(SystemParameters.ClientAreaAnimation ? 140 : 0))
                    {
                        EasingFunction = new CubicEase { EasingMode = EasingMode.EaseOut }
                    };
                    snap.Completed += (a, b) => { if (canvas == p && !dragging) Render(); };
                    tile.BeginAnimation(Canvas.LeftProperty, snap);
                };
                tile.LostMouseCapture += (s, e) => { if (dragging) { dragging = false; Render(); } };
            }
            if (hiddenCount > 0)
            {
                Chip(p, "+" + hiddenCount, 17 + width - 40, 56, 36, () => { page = "settings"; Render(); }, false, 29).ToolTip = "在设置中管理全部智能体";
            }
        }
        void SelectAgents(IEnumerable<string> ids)
        {
            prefs.manual = ids != null;
            if (ids != null) prefs.selected = ids.Distinct().ToList();
            ValidateFilters();
            PublishStatus();
            Save(); Render();
        }
        void ToolDirectory()
        {
            TextAt(canvas, "工具与额度", 20, 61, 160, 15, Ink, true);
            var search = Put(canvas, new TextBox { Padding = new Thickness(6), ToolTip = "搜索工具、命令或服务" },
                             302, 55, 238, 31);
            var list = Scroll(19, 99, 526, 527);
            void UpdateList()
            {
                list.Children.Clear();
                string query = search.Text.Trim();
                bool Matches(string name) => name.IndexOf(query, StringComparison.OrdinalIgnoreCase) >= 0;
                var readings = data.quotas.Where(q => Matches(q.name)).ToArray();
                var gaps = data.quotaGaps.Where(g => Matches(g.name)).ToArray();
                if (readings.Length + gaps.Length > 0)
                {
                    list.Children.Add(new TextBlock { Text = "账户额度 · 本机", FontWeight = FontWeights.Bold });
                    foreach (var quota in readings)
                    {
                        var row = new Canvas { Height = 32 };
                        TextAt(row, quota.name, 0, 7, 112, 12, Ink, true);
                        TextAt(row, quota.window, 115, 7, 87, 12, Muted);
                        Box(row, 205, 14, 70, 5, Track, 2);
                        if (quota.used > 0) Box(row, 205, 14, .7 * quota.used, 5, Blue, 2);
                        TextAt(row, $"已用 {quota.used}%", 279, 7, 78, 12, Ink, false, TextAlignment.Right);
                        TextAt(row, (quota.stale ? "旧读数 " : "") + quota.sampled, 358, 8, 139, 11, Muted, false, TextAlignment.Right);
                        list.Children.Add(row);
                    }
                    foreach (var gap in gaps)
                    {
                        var row = new Canvas { Height = 30 };
                        TextAt(row, gap.name, 0, 6, 160, 12, Ink, true);
                        TextAt(row, gap.status, 165, 6, 332, 12, Muted, false, TextAlignment.Right);
                        list.Children.Add(row);
                    }
                }
                var matches = data.tools.Where(t => Matches(t.name) || Matches(t.command)).ToArray();
                if (matches.Length == 0)
                {
                    if (list.Children.Count == 0) list.Children.Add(new TextBlock { Text = "没有匹配的工具或服务", Foreground = Muted });
                    return;
                }
                list.Children.Add(new TextBlock {
                    Text = $"命令检测 · {matches.Count(t => t.found)} / {matches.Length} 项",
                    FontWeight = FontWeights.Bold, Margin = new Thickness(0, 10, 0, 7)
                });
                foreach (var tool in matches)
                {
                    var row = new Canvas { Height = 47 };
                    TextAt(row, tool.name, 0, 3, 205, 13, Ink, true);
                    TextAt(row, tool.command, 0, 23, 205, 11, Muted);
                    TextAt(row, tool.found ? "已找到命令" : "未找到命令", 216, 12, 100, 12, tool.found ? Blue : Muted);
                    TextAt(row, tool.status, 322, 12, 175, 12, Ink, false, TextAlignment.Right);
                    list.Children.Add(row);
                }
            }
            search.TextChanged += (s, e) => UpdateList();
            UpdateList();
        }

        static string FloatingEdgeName(string edge)
        {
            switch (edge)
            {
                case "left": return "左侧贴边";
                case "top": return "顶部贴边";
                case "free": return "自由位置";
                default: return "右侧贴边";
            }
        }
        string FloatingStatusSummary()
        {
            string keyText = prefs.hotkeyEnabled ? " · Alt+Shift+T" : "";
            if (!prefs.badge) return "已隐藏" + keyText;
            return FloatingEdgeName(prefs.badgeEdge) +
                (prefs.badgeAutoHide && prefs.badgeEdge != "free" ? " · 半隐藏" : "") + keyText;
        }
        void ResetBadgePosition()
        {
            prefs.badge = true;
            prefs.badgeEdge = "right";
            prefs.badgeEdgeRatio = 0.24;
            prefs.badgeX = -1;
            prefs.badgeY = -1;
            prefs.badgeAutoHide = true;
            prefs.badgeLocked = false;
            Save();
            UpdateTray();
            badge?.RepositionToCurrentScreen();
            if (IsVisible && (page == "floating" || page == "settings")) Render();
        }
        void FloatingPage()
        {
            var p = canvas;
            Box(p, 18, 53, 528, 224, Soft, 14);
            TextAt(p, "悬浮窗形态与位置", 31, 65, 160, 14, Ink, true);
            Segments(p, 355, 62, 174, new[] { "开启", "关闭" }, prefs.badge ? 0 : 1, i =>
            {
                prefs.badge = i == 0;
                Save();
                UpdateTray();
                Render();
            });
            TextAt(p, "停靠位置", 31, 108, 100, 13, Ink, true);
            string[] edges = { "right", "left", "top", "free" };
            int edgeIndex = Math.Max(0, Array.IndexOf(edges, prefs.badgeEdge));
            Segments(p, 200, 105, 329, new[] { "右侧中上", "左侧中上", "顶部", "自由" }, edgeIndex, i =>
            {
                string next = edges[i];
                if (next == prefs.badgeEdge) return;
                prefs.badgeEdge = next;
                prefs.badgeEdgeRatio = next == "top" ? 0.45 : 0.24;
                if (next != "free") { prefs.badgeX = -1; prefs.badgeY = -1; }
                Save();
                UpdateTray();
                Render();
            });
            TextAt(p, "贴边自动半隐藏", 31, 148, 120, 13, Ink, true);
            TextAt(p, "闲置缩为边缘细条，靠近滑出胶囊", 31, 168, 290, 11, Muted);
            Segments(p, 355, 146, 174, new[] { "开启", "关闭" }, prefs.badgeAutoHide ? 0 : 1, i =>
            {
                prefs.badgeAutoHide = i == 0;
                Save();
                UpdateTray();
                Render();
            });
            TextAt(p, "锁定位置", 31, 194, 120, 13, Ink, true);
            TextAt(p, "开启后不可拖动，防止误移", 31, 214, 290, 11, Muted);
            Segments(p, 355, 192, 174, new[] { "已锁定", "可拖动" }, prefs.badgeLocked ? 0 : 1, i =>
            {
                prefs.badgeLocked = i == 0;
                Save();
                UpdateTray();
                Render();
            });
            Chip(p, "恢复默认位置（右侧中上）", 31, 240, 192, ResetBadgePosition);
            TextAt(p, FloatingStatusSummary(), 238, 243, 290, 11, prefs.badge ? Blue : Muted, false, TextAlignment.Right);

            Box(p, 18, 291, 528, 178, Soft, 14);
            TextAt(p, "防误碰与快捷呼出", 31, 303, 180, 14, Ink, true);
            TextAt(p, "展开大看板方式", 31, 336, 130, 13, Ink, true);
            TextAt(p, "仅单击可彻底避免误碰；长悬停需停留 0.45 秒", 31, 356, 310, 11, Muted);
            Segments(p, 355, 334, 174, new[] { "仅单击", "长悬停" }, prefs.badgeHoverOpen ? 1 : 0, i =>
            {
                prefs.badgeHoverOpen = i == 1;
                Save();
                Render();
            });
            TextAt(p, "系统托盘图标", 31, 386, 100, 13, Ink, true);
            TextAt(p, "左键单击展开 · 右键快捷菜单 · 已关闭托盘悬停防误触", 134, 386, 394, 12, Muted);
            TextAt(p, "全局快捷键", 31, 422, 100, 13, Ink, true);
            string hkStatus = !prefs.hotkeyEnabled ? "已关闭" : smoke ? "Alt+Shift+T" : hotkeyConflict ? "Alt+Shift+T · 已被占用" : "Alt+Shift+T · 已生效";
            TextAt(p, hkStatus, 134, 422, 210, 12, hotkeyConflict && prefs.hotkeyEnabled ? Brushes.DarkRed : prefs.hotkeyEnabled ? Blue : Muted);
            Segments(p, 355, 419, 174, new[] { "开启", "关闭" }, prefs.hotkeyEnabled ? 0 : 1, i =>
            {
                prefs.hotkeyEnabled = i == 0;
                Save();
                SyncHotKey();
                Render();
            });

            Box(p, 18, 483, 528, 140, Soft, 14);
            TextAt(p, "使用说明", 31, 498, 140, 14, Ink, true);
            TextAt(p, "·  贴边半隐藏时，鼠标靠近细条仅滑出胶囊查看今日数字，单击才展开大看板。", 31, 528, 496, 12, Muted);
            TextAt(p, "·  悬浮窗开启时，从托盘或快捷键呼出会紧贴悬浮窗展开；关闭时从屏幕上方展开。", 31, 558, 496, 12, Muted);
            TextAt(p, "·  右键悬浮窗或系统托盘，可随时切换显示/隐藏、今日 Token/费用、锁定或重置位置。", 31, 588, 496, 12, Muted);
        }

        void SettingsPage()
        {
            var p = canvas;
            Box(p, 18, 53, 528, 275, Soft, 14);
            TextAt(p, "玻璃透明度", 31, 65, 120, 14, Ink, true);
            var pct = TextAt(p, prefs.transparency.ToString("P0"), 360, 65, 75, 12, Muted);
            Chip(p, "恢复默认", 442, 62, 87, () => { prefs.transparency = .56; Save(); Render(); });
            TextAt(p, "柔白", 32, 94, 42, 12, Muted); TextAt(p, "通透", 496, 94, 40, 12, Muted);
            var slider = Put(p, new Slider { Minimum = .2, Maximum = .8, Value = prefs.transparency, TickFrequency = .01, IsSnapToTickEnabled = true }, 75, 92, 410, 24);
            slider.ValueChanged += (s, e) => { prefs.transparency = slider.Value; pct.Text = slider.Value.ToString("P0"); PaintGlass(); };
            slider.LostMouseCapture += (s, e) => Save();
            slider.KeyUp += (s, e) => Save();
            TextAt(p, "计数方式", 31, 126, 120, 13, Ink, true);
            TextAt(p, Count(123450000), 134, 126, 135, 12, Blue);
            Segments(p, 284, 123, 245, new[] { "中文 · 万 / 亿", "英文 · K / M / B" }, prefs.chinese ? 0 : 1, i => { prefs.chinese = i == 0; Save(); Render(); });
            TextAt(p, "今日显示", 31, 159, 90, 13, Ink, true);
            var today = Current().Today;
            TextAt(p, prefs.cost ? Money(today.Cost) : Count(today.Tokens), 134, 159, 138, 12, Blue);
            Segments(p, 284, 156, 245, new[] { "今日 Token", "今日费用" }, prefs.cost ? 1 : 0, i => { prefs.cost = i == 1; Save(); Render(); });
            TextAt(p, "桌面悬浮窗", 31, 192, 90, 13, Ink, true);
            TextAt(p, FloatingStatusSummary(), 134, 192, 248, 12, prefs.badge ? Blue : Muted);
            Chip(p, "悬浮窗设置   ›", 390, 189, 137, () => { page = "floating"; Render(); });
            TextAt(p, "统计时区", 31, 225, 110, 13, Ink, true); TextAt(p, data.today, 134, 225, 125, 12, Muted);
            Chip(p, ZoneName(prefs.zone) + "   ›", 284, 222, 243, () => { page = "zone"; Render(); });
            TextAt(p, "项目管理", 31, 258, 90, 13, Ink, true);
            int pinnedCount = prefs.pinnedProjects.Count, aliasCount = prefs.projectAliases.Count;
            TextAt(p, pinnedCount + aliasCount == 0 ? "自命名、置顶与排序" : "已置顶 " + pinnedCount + " 个 · 自命名 " + aliasCount + " 个", 134, 258, 245, 12, Muted);
            Chip(p, "管理项目   ›", 390, 255, 137, () => OpenProjectManager());
            var allSources = AllSources();
            var activeCount = ActiveSources().Length;
            TextAt(p, "远程来源", 31, 291, 90, 13, Ink, true);
            TextAt(p, allSources.Length == 0 ? "未接入" : $"已启用 {activeCount} / {allSources.Length}", 134, 291, 245, 12, Muted);
            Chip(p, "管理远程来源   ›", 390, 288, 137, () => { remoteNotice = ""; page = "remotes"; Render(); });
            var available = Available();
            var keys = prefs.order.Where(k => available.Contains(k) || prefs.selected.Contains(k)).ToArray();
            TextAt(p, "统计智能体", 20, 342, 128, 15, Ink, true);
            Chip(p, "工具与额度   ›", 123, 339, 117, () => { page = "tools"; Render(); });
            Segments(p, 337, 339, 209, new[] { "自动识别", "手动选择" }, prefs.manual ? 1 : 0, i =>
                SelectAgents(i == 0 ? null : prefs.selected.Count > 0 ? prefs.selected.ToArray() : available));
            TextAt(p, prefs.manual ? "仅统计勾选的智能体，取消勾选保留原记录。" : "自动纳入新发现的日志和历史记录。点击智能体可切换到手动选择。", 20, 371, 523, 12, Muted);
            TextAt(p, $"已选 {(prefs.manual ? prefs.selected.Count : available.Length)} / {keys.Length}", 20, 402, 95, 12, Ink, true);
            Chip(p, "恢复图标顺序", 121, 397, 111, () => { prefs.order = Names.Keys.Concat(keys).Distinct().ToList(); Save(); Render(); });
            Chip(p, $"仅选本机日志（{data.detected.Length}）", 238, 397, 157, () => SelectAgents(data.detected));
            Chip(p, "全选", 401, 397, 69, () => SelectAgents(available));
            Chip(p, "清空", 476, 397, 69, () => SelectAgents(new string[0]));
            var list = Scroll(17, 431, 530, 201);
            var grid = new System.Windows.Controls.Primitives.UniformGrid { Columns = 2 };
            list.Children.Add(grid);
            foreach (var key in keys)
            {
                bool active = prefs.manual ? prefs.selected.Contains(key) : available.Contains(key);
                var row = new Canvas();
                var card = new Border { Child = row, Margin = new Thickness(3), Background = active ? ColorOf("DBEAF5FF") : Soft, Height = 46, CornerRadius = new CornerRadius(10), Cursor = Cursors.Hand };
                Put(row, Logo(key, 22), 13, 12, 22, 22);
                TextAt(row, NameOf(key), 45, 4, 159, 13, Ink, true);
                TextAt(row, data.detected.Contains(key) ? "本机日志" : available.Contains(key) ? "历史记录" : "暂未检测到", 45, 24, 150, 11, Muted);
                TextAt(row, active ? "✓" : "○", 215, 10, 25, 16, Blue, true);
                card.MouseLeftButtonUp += (s, e) =>
                {
                    var ids = new HashSet<string>(prefs.manual ? prefs.selected.ToArray() : available);
                    if (!ids.Add(key)) ids.Remove(key);
                    SelectAgents(ids);
                };
                grid.Children.Add(card);
            }
        }
        const string Run = @"Software\Microsoft\Windows\CurrentVersion\Run";
        void Footer()
        {
            Box(canvas, 18, 640, 528, 1, Track);
            TextAt(canvas, error != "" ? error : "●  同步  " + sync + " · " + lastZone, 20, 653, 328, 11, error == "" ? Muted : Brushes.DarkRed).ToolTip = error;
            if (!smoke)
            {
                var login = Put(canvas, new CheckBox { Content = "登录时自动启动", FontSize = 12, Foreground = Muted }, 365, 653, 135, 20);
                try
                {
                    using (var key = Registry.CurrentUser.OpenSubKey(Run)) login.IsChecked = key?.GetValue("TokenBar") != null;
                }
                catch (UnauthorizedAccessException) { login.IsEnabled = false; }
                login.Click += (s, e) =>
                {
                    try
                    {
                        using (var key = Registry.CurrentUser.CreateSubKey(Run))
                        {
                            if (login.IsChecked == true) key.SetValue("TokenBar", "\"" + FormsPath() + "\" --background");
                            else key.DeleteValue("TokenBar", false);
                        }
                    }
                    catch (Exception ex) { MessageBox.Show(ex.Message); Render(); }
                };
            }
            Chip(canvas, "⏻", 510, 647, 32, () => Close()).ToolTip = "退出 TokenBar";
        }
        static string FormsPath() => System.Windows.Forms.Application.ExecutablePath;
    }
}
