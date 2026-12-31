using System;
using System.Collections.Generic;
using System.Linq;
using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Media.Animation;
using System.Windows.Input;
using Microsoft.Win32;

namespace TokenBar
{
    sealed partial class Dashboard
    {
        static Brush ColorOf(string hex)
        {
            var b = new SolidColorBrush((Color)ColorConverter.ConvertFromString("#" + hex)); b.Freeze(); return b;
        }
        static readonly Brush Blue = ColorOf("1157D1"), Ink = ColorOf("172033"), Muted = ColorOf("586579"),
            White = Brushes.White, Soft = ColorOf("C9FFFFFF"), Track = ColorOf("170E3362"), Hover = ColorOf("1F2472F8");
        readonly Border frame = new Border { CornerRadius = new CornerRadius(18), BorderBrush = ColorOf("DEFFFFFF"), BorderThickness = new Thickness(1) };
        readonly Dictionary<string, BitmapImage> images = new Dictionary<string, BitmapImage>();
        Canvas canvas;
        void PaintGlass()
        {
            var alpha = (byte)(blur && !SystemParameters.HighContrast ? 255 * (1 - prefs.transparency * .59) : 255);
            frame.Background = new LinearGradientBrush(Color.FromArgb(alpha, 255, 255, 255),
                Color.FromArgb((byte)Math.Min(255, alpha + 20), 242, 246, 253), 65);
        }
        static T Put<T>(Canvas parent, T view, double x, double y, double w, double h) where T : FrameworkElement
        {
            view.Width = Math.Max(0, w); view.Height = Math.Max(0, h); Canvas.SetLeft(view, x); Canvas.SetTop(view, y); parent.Children.Add(view); return view;
        }
        static Border Box(Canvas p, double x, double y, double w, double h, Brush color, double radius = 8) =>
            Put(p, new Border { Background = color, CornerRadius = new CornerRadius(radius) }, x, y, w, h);
        static TextBlock TextAt(Canvas p, string text, double x, double y, double w, double size = 13, Brush color = null,
                                bool bold = false, TextAlignment align = TextAlignment.Left)
        {
            return Put(p, new TextBlock
            {
                Text = text,
                Foreground = color ?? Ink,
                FontSize = size,
                FontWeight = bold ? FontWeights.SemiBold : FontWeights.Normal,
                TextAlignment = align,
                TextTrimming = TextTrimming.CharacterEllipsis
            }, x, y, w, size * 1.65);
        }
        static Border Chip(Canvas p, string text, double x, double y, double w, Action click, bool active = false, double h = 25)
        {
            var b = Box(p, x, y, w, h, active ? Blue : Track, 8);
            b.Child = new TextBlock
            {
                Text = text,
                FontSize = 12,
                FontWeight = FontWeights.Medium,
                Foreground = active ? White : Ink,
                TextAlignment = TextAlignment.Center,
                VerticalAlignment = VerticalAlignment.Center,
                TextTrimming = TextTrimming.CharacterEllipsis
            };
            b.Cursor = Cursors.Hand; b.Focusable = true;
            System.Windows.Automation.AutomationProperties.SetName(b, text);
            b.MouseLeftButtonUp += (s, e) => { e.Handled = true; click(); };
            b.KeyDown += (s, e) => { if (e.Key == Key.Enter || e.Key == Key.Space) { e.Handled = true; click(); } };
            b.MouseEnter += (s, e) => { if (!active) b.Background = Hover; };
            b.MouseLeave += (s, e) => { if (!active) b.Background = Track; };
            return b;
        }
        static void RoundRow(Canvas row)
        {
            row.SizeChanged += (s, e) => row.Clip = new RectangleGeometry(new Rect(e.NewSize), 8, 8);
        }
        void SettingsButton(Canvas p)
        {
            var button = Chip(p, "设置", 410, 14, 60, () => { page = "settings"; Render(); });
            var label = (TextBlock)button.Child;
            button.Child = null;
            var content = new StackPanel { Orientation = Orientation.Horizontal, HorizontalAlignment = HorizontalAlignment.Center };
            content.Children.Add(new System.Windows.Shapes.Path
            {
                Width = 15, Height = 15, Margin = new Thickness(0, 0, 5, 0), Stretch = Stretch.Uniform,
                Stroke = Ink, StrokeThickness = 1.45, StrokeLineJoin = PenLineJoin.Round,
                Data = Geometry.Parse("M9.5,2 H14.5 L15,4.6 17,5.8 19.6,5 22,9 20,11 V13 L22,15 19.6,19 17,18.2 15,19.4 14.5,22 H9.5 L9,19.4 7,18.2 4.4,19 2,15 4,13 V11 L2,9 4.4,5 7,5.8 9,4.6 Z M15.5,12 A3.5,3.5 0 1 1 8.5,12 A3.5,3.5 0 1 1 15.5,12 Z")
            });
            content.Children.Add(label);
            button.Child = content;
        }
        static void Segments(Canvas p, double x, double y, double w, string[] labels, int current, Action<int> change)
        {
            double step = w / labels.Length;
            for (int i = 0; i < labels.Length; i++)
            {
                int k = i; Chip(p, labels[i], x + i * step, y, step - 2, () => change(k), i == current, 23);
            }
        }
        FrameworkElement Logo(string key, double size)
        {
            if (!Names.ContainsKey(key) && key != "TokenBar") return new TextBlock { Text = "◈", Foreground = Blue, HorizontalAlignment = HorizontalAlignment.Center };
            if (!images.TryGetValue(key, out var image))
            {
                string iconPath = Path.Combine(Root, "Icons", key + ".png");
                if (!File.Exists(iconPath))
                    return new TextBlock { Text = "◈", Foreground = Blue, FontSize = Math.Max(11, size * 0.72), HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center };
                images[key] = image = new BitmapImage(new Uri(iconPath));
            }
            var icon = new Image { Source = image, Width = size, Height = size, Stretch = Stretch.Uniform };
            if (key != "claude") return icon;
            var stack = new Grid { Width = size, Height = size };
            stack.Children.Add(icon);
            stack.Children.Add(new TextBlock
            {
                Text = "›_",
                FontSize = 8,
                FontWeight = FontWeights.Bold,
                HorizontalAlignment = HorizontalAlignment.Right,
                VerticalAlignment = VerticalAlignment.Bottom,
                Background = Ink,
                Foreground = White
            });
            return stack;
        }
        void Render()
        {
            double bannerH = ShowCompactAnnualBanner() ? 60 : 0;
            int height = (expanded || page != "main") ? 686 : 427 + (int)bannerH;
            Place(height); PaintGlass();
            frame.RenderTransform = motion;
            var p = canvas = new Canvas { Width = 562, Height = height - 2 };
            frame.Child = p; frame.Margin = new Thickness(8);
            if (page == "report")
            {
                ReportPreview();
                return;
            }
            shareReport = null;
            Put(p, Logo("TokenBar", 32), 14, 10, 32, 32);
            TextAt(p, page == "main" ? "TokenBar" : page == "prices" ? "模型定价" : page == "zone" ? "统计时区" : page == "projects" ? "项目管理" : page == "floating" ? "桌面悬浮窗" : (page == "remotes" || page == "remote-edit") ? "远程来源" : "设置", 51, 14, page == "main" ? 94 : 116, 17, Ink, true);
            var report = Current();
            if (page == "main")
            {
                if (projectScope != null)
                    Chip(p, "‹ " + Snapshot.ProjectLabel(projectScope, data.projects, prefs.projectAliases), 139, 14, 104, () => { ExitProject(); Render(); });
                else if (agent != null)
                    Chip(p, "‹ " + NameOf(agent), 139, 14, 104, () => { agent = null; group = 0; Render(); });
                else TextAt(p, prefs.manual ? "已选 " + VisibleAgents().Length + " 个" : "全部智能体", 145, 18, 98, 12, Muted);
                var activeSources = ActiveSources();
                if (activeSources.Length > 0 || (source != "" && source != "local"))
                {
                    var items = new List<KeyValuePair<string, string>>
                    {
                        new KeyValuePair<string, string>("", "全部来源"),
                        new KeyValuePair<string, string>("local", "仅本机")
                    };
                    foreach (var s in activeSources) items.Add(new KeyValuePair<string, string>(s.id, s.name));
                    var selector = Put(p, new ComboBox
                    {
                        ItemsSource = items,
                        DisplayMemberPath = "Value",
                        SelectedValuePath = "Key",
                        SelectedValue = items.Any(i => i.Key == source) ? source : "",
                        FontSize = 12,
                        VerticalContentAlignment = VerticalAlignment.Center,
                        ToolTip = "切换本机与已接入的远程来源，离线可用"
                    }, 248, 14, 118, 25);
                    System.Windows.Automation.AutomationProperties.SetName(selector, "切换来源");
                    selector.DropDownOpened += (s, e) => menuOpen = true;
                    selector.DropDownClosed += (s, e) => menuOpen = false;
                    selector.SelectionChanged += (s, e) =>
                    {
                        var next = selector.SelectedValue as string ?? "";
                        if (next != source) ChangeSource(next);
                    };
                }
                Chip(p, busy || syncingRemotes ? "…" : "↻", 373, 14, 31, () => { _ = RefreshUsage(true); }).ToolTip = "刷新用量、远程来源和汇率";
                SettingsButton(p);
                Chip(p, "模型定价", 477, 14, 69, () => { page = "prices"; Render(); });
                Overview(report, bannerH);
            }
            else
            {
                bool backToSettings = page == "zone" || page == "projects" || page == "remotes" || page == "tools" || page == "floating";
                string backLabel = backToSettings ? "返回设置" : page == "remote-edit" ? "返回列表" : "完成";
                Chip(p, backLabel, 463, 14, 82, () =>
                {
                    if (page == "remote-edit" && editBusy) return;
                    if (backToSettings) { page = "settings"; editingProjectId = null; }
                    else if (page == "remote-edit") page = "remotes";
                    else { page = "main"; RecomputeAnnualBanner(); }
                    Render();
                }, true);
                if (page == "settings") SettingsPage();
                if (page == "floating") FloatingPage();
                if (page == "tools") ToolDirectory();
                if (page == "zone") ZonePage();
                if (page == "remotes") RemotePage();
                if (page == "remote-edit") RemoteEditPage();
                if (page == "prices") Prices(report);
                if (page == "projects") ProjectsPage();
            }
            if (expanded || page != "main") Footer();
            else if (error != "") TextAt(p, error, 18, 393 + bannerH, 182, 11, Brushes.DarkRed).ToolTip = error;
            else if (preview)
            {
                TextAt(p, $"今日 {report.Today.Tokens:N0} Token", 18, 393 + bannerH, 185, 11, Blue, true);
                TextAt(p, $"今日估值 {Money(report.Today.Cost)}", 360, 393 + bannerH, 184, 11, Muted, false, TextAlignment.Right);
            }
            UpdateTray();
        }
        void ChangeSource(string next)
        {
            if (next == source) return;
            source = next;
            ValidateFilters();
            RecomputeAnnualBanner();
            PublishStatus();
            Render();
        }
        bool cacheDetails;
        void Overview(Report r, double offset = 0)
        {
            var p = canvas;
            AgentStrip(p, r);
            if (offset > 0) DrawAnnualBanner(p);
            bool showExpandedPill = ShowExpandedAnnualPill();
            Box(p, 17, 101 + offset, 528, 279, Soft, 15);
            TextAt(p, "用量概览", 31, 117 + offset, 70, 14, Ink, true);
            Segments(p, showExpandedPill ? 100 : 108, 114 + offset, showExpandedPill ? 100 : 116, new[] { "美元", "人民币" }, prefs.yuan ? 1 : 0, i => { prefs.yuan = i == 1; Save(); Render(); });
            if (showExpandedPill) DrawAnnualExpandedChip(p);
            if (selected.HasValue) Chip(p, "×  " + selected.Value.ToString("yyyy-MM-dd"), 391, 114 + offset, 138, () => { selected = null; Render(); });
            else
            {
                int[] periods = { 1, 7, 30, 0 };
                Segments(p, showExpandedPill ? 292 : 260, 114 + offset, showExpandedPill ? 240 : 272, new[] { "今天", "近 7 天", "近 30 天", "全部" }, Array.IndexOf(periods, days), i => { days = periods[i]; Render(); });
            }
            var t = r.Sum;
            bool missingQoderTokens = r.Daily.Count == 0 && projectScope == null
                && (agent == "qoder" || (agent == null && VisibleAgents().SequenceEqual(new[] { "qoder" })))
                && (source == "" || source == "local") && data.detected.Contains("qoder");
            string[] values ={Count(t.Tokens),Money(t.Cost),prefs.chinese?Count(t.Records):t.Records.ToString("N0"),
                t.Input==0?"—":((double)t.Cached/t.Input*100).ToString("0.0")+"%"};
            if (missingQoderTokens) values[0] = values[1] = "—";
            double[] pos = { 31, 151, 309, 429, 540 };
            for (int i = 0; i < 4; i++)
            {
                TextAt(p, new[] { "Token 总量", "API 估值", "用量记录", "缓存命中率" }[i], pos[i], 148 + offset, 110, 12, Muted);
                if (i == 1 && t.FallbackTokens > 0)
                {
                    int pct = t.Cost > 0 ? (int)Math.Round(t.FallbackCost / t.Cost * 100) : 0;
                    string fbText = t.Cost > 0 ? (pct == 0 && t.FallbackCost > 0 ? "统一价 <1%" : "统一价占 " + pct + "%") : "统一价 " + Count(t.FallbackTokens);
                    var fbLabel = TextAt(p, fbText, 208, 149 + offset, 96, 10, Blue, false, TextAlignment.Right);
                    fbLabel.Cursor = Cursors.Hand;
                    fbLabel.ToolTip = "其中 " + Money(t.FallbackCost) + "（" + Count(t.FallbackTokens) + " Token）按统一价估算 · 点击筛选无单独价格的模型";
                    fbLabel.MouseLeftButtonUp += (s, e) => { missing = true; page = "prices"; Render(); };
                }
                var label = TextAt(p, values[i], pos[i], 166 + offset, pos[i + 1] - pos[i] - 3, 25 - i * 2, i == 0 ? Blue : Ink, true);
                label.FontFamily = new FontFamily("Segoe UI"); label.ToolTip = i == 0 && !missingQoderTokens ? t.Tokens.ToString("N0") : values[i];
                if (values[i].Length > 10) label.FontSize = 18;
            }
            var activeSources = ActiveSources();
            string split;
            string splitTip = null;
            bool showAllHistory = false;
            if (missingQoderTokens)
            {
                split = "已识别 Qoder CLI · 本机日志暂无有效 Token 数据，Credits 无法直接换算";
            }
            else if (activeSources.Length == 0 && source == "")
            {
                split = "本机统计";
                var connect = Chip(p, "接入远程", 448, 198 + offset, 81, () => { page = "remotes"; Render(); }, false, 20);
                connect.Background = Brushes.Transparent; ((TextBlock)connect.Child).Foreground = Blue;
            }
            else if (source == "local")
            {
                split = "仅本机 · 已排除 " + activeSources.Length + " 个远程来源";
            }
            else if (source != "")
            {
                DateTime latest;
                bool hasLatest = r.LastSourceDay.TryGetValue(source, out latest);
                if (t.Tokens > 0 && r.Daily.Count > 0)
                    split = $"{SourceName(source)} · {r.Daily.Keys.Min():yyyy-MM-dd} 至 {r.Daily.Keys.Max():yyyy-MM-dd} · {r.Daily.Count} 个活跃日";
                else if (hasLatest)
                    split = $"{SourceName(source)} · 本期无记录 · 最近 {latest:yyyy-MM-dd}";
                else
                    split = $"{SourceName(source)} · 所选智能体无记录";
                showAllHistory = t.Tokens == 0 && hasLatest && (days != 0 || selected.HasValue);
            }
            else
            {
                long localTokens = r.SourceTokens.ContainsKey("local") ? r.SourceTokens["local"] : 0;
                splitTip = $"本机：{localTokens:N0} Token\n" + String.Join("\n", activeSources.Select(s =>
                    $"{s.name}：{(r.SourceTokens.ContainsKey(s.id) ? r.SourceTokens[s.id] : 0):N0} Token"));
                if (activeSources.Length == 1)
                {
                    var single = activeSources[0];
                    long val = r.SourceTokens.ContainsKey(single.id) ? r.SourceTokens[single.id] : 0;
                    DateTime latest;
                    bool hasLatest = r.LastSourceDay.TryGetValue(single.id, out latest);
                    split = $"本机 {Count(localTokens)}    " + (val > 0 ? $"{single.name} {Count(val)}" : hasLatest ? $"本期 {single.name} 为 0 · 最近 {latest:yyyy-MM-dd}" : $"无 {single.name} 记录");
                }
                else
                {
                    split = $"本机 {Count(localTokens)}    " + (r.RemoteTokens > 0 ? $"远程({activeSources.Length}) {Count(r.RemoteTokens)}" : r.LastRemoteDay.HasValue ? $"本期远程为 0 · 最近 {r.LastRemoteDay.Value:yyyy-MM-dd}" : "无远程记录");
                }
                showAllHistory = r.LastRemoteDay.HasValue && r.RemoteTokens == 0 && (days != 0 || selected.HasValue);
            }
            var splitLabel = TextAt(p, split, 31, 201 + offset, showAllHistory ? 395 : 412, 11, Muted);
            if (!String.IsNullOrEmpty(splitTip)) splitLabel.ToolTip = splitTip;
            if (showAllHistory)
                Chip(p, "看全部历史", 436, 198 + offset, 93, () => { days = 0; selected = null; Render(); }, false, 20);
            Box(p, 31, 225 + offset, 500, 1, Track, 0);
            TextAt(p, "用量热力图", 31, 238 + offset, 92, 14, Ink, true);
            TextAt(p, "近 53 周", 118, 240 + offset, 100, 12, Muted);
            Segments(p, 415, 235 + offset, 116, new[] { "Token", "估值" }, byCost ? 1 : 0, i => { byCost = i == 1; Render(); });
            DrawHeatmap(r, offset);
            var expand = Chip(p, expanded ? "收起明细  ⌃" : "展开用量明细  ﹀", 205, 388 + offset, 154, () => { expanded = !expanded; Render(); }, false, 24);
            expand.Background = Brushes.Transparent; ((TextBlock)expand.Child).Foreground = Blue;
            if (expanded)
            {
                Chip(p, cacheDetails ? "‹ 返回排行" : "缓存价格差估算", 18, 388, 122,
                     () => { cacheDetails = !cacheDetails; Render(); }, false, 24);
                Chip(p, "生成报告", 456, 388, 88, () => OpenReport(), false, 24);
                if (cacheDetails) CacheBreakdown(r.Cache);
                else Ranking(r);
            }
            else cacheDetails = false;
        }
        static readonly Brush[] Palette = new[] { "DBEBFF", "BFDCFF", "9BC8FF", "74B2FF", "5099FA", "327FEF", "1B66E0", "114FC3", "103CA0", "0C2974" }.Select(ColorOf).ToArray();
        void DrawHeatmap(Report report, double offset = 0)
        {
            var p = canvas;
            DateTime first = Today.AddDays(-364 - ((int)Today.DayOfWeek + 6) % 7);
            var table = report.Daily;
            Func<Total, double> value = t => byCost ? t.Cost : t.Tokens;
            var sorted = table.Where(v => v.Key >= first && v.Key <= Today).Select(v => value(v.Value)).Where(v => v > 0).OrderBy(v => v).ToArray();
            var hint = "悬停查看每日用量 · 点击筛选";
            var info = TextAt(p, hint, 31, 350 + offset, 352, 11, Muted);
            TextAt(p, "少", 401, 350 + offset, 18, 11, Muted); TextAt(p, "多", 520, 350 + offset, 18, 11, Muted);
            for (int i = 0; i < 10; i++) Box(p, 417 + i * 10, 354 + offset, 8, 8, Palette[i], 2);
            for (int n = 0; n < 371; n++)
            {
                var d = first.AddDays(n); if (d > Today) break;
                double x = 31 + n / 7 * 9.45;
                if (n % 7 == 0 && d.Day <= 7 && n / 7 < 51) TextAt(p, d.Month + "月", x, 262 + offset, 34, 10, Muted);
                if (!table.TryGetValue(d, out var t)) t = new Total();
                double v = value(t); int level = 0;
                while (v > 0 && level < 9 && v > sorted[(sorted.Length * (level + 1) - 1) / 10]) level++;
                var cell = Box(p, x, 280 + offset + n % 7 * 9.5, 8, 8, v > 0 ? Palette[level] : ColorOf("150F2339"), 2);
                string detail = $"{d:yyyy-MM-dd}   {Count(t.Tokens)} Token   {t.Records:N0} 次   {Money(t.Cost)}";
                if (selected == d) { cell.BorderBrush = Ink; cell.BorderThickness = new Thickness(1); hint = info.Text = detail; }
                cell.Cursor = Cursors.Hand;
                cell.MouseEnter += (s, e) => { info.Text = detail; cell.Opacity = .66; };
                cell.MouseLeave += (s, e) => { info.Text = hint; cell.Opacity = 1; };
                cell.MouseLeftButtonUp += (s, e) => { selected = d == selected ? null : (DateTime?)d; Render(); };
            }
        }
        void SortHeader(Canvas p, string title, double x, double w, bool active, Action click)
        {
            var label = TextAt(p, active ? title + " ↓" : title, x, 426, w, 12, active ? Blue : Muted, false, TextAlignment.Right);
            label.Cursor = Cursors.Hand; label.Focusable = true;
            label.ToolTip = "按" + title + "降序排列";
            System.Windows.Automation.AutomationProperties.SetName(label, title);
            label.MouseLeftButtonUp += (s, e) => { e.Handled = true; click(); };
            label.KeyDown += (s, e) => { if (e.Key == Key.Enter || e.Key == Key.Space) { e.Handled = true; click(); } };
        }
        void Ranking(Report report)
        {
            int[] values = { 3, 0, 1, 2 };
            Segments(canvas, 23, 422, 224, new[] { "项目", "智能体", "模型", "会话" }, Array.IndexOf(values, group),
                i => { SelectGroup(values[i]); Render(); });
            SortHeader(canvas, "Token", 306, 62, !sortByCost, () => { sortByCost = false; Render(); });
            TextAt(canvas, "占比", 372, 426, 57, 12, Muted, false, TextAlignment.Right);
            SortHeader(canvas, "API 估值", 439, 86, sortByCost, () => { sortByCost = true; Render(); });
            var list = Scroll(18, 452, 527, 155);
            var rows = report.OrderedGroups(group, sortByCost, prefs.pinnedProjects);
            bool pinnedSeen = false, pinnedDividerDrawn = false;
            foreach (var pair in rows)
            {
                string key = pair.Key;
                var t = pair.Value;
                double share = (double)t.Tokens / Math.Max(1, report.Sum.Tokens);
                var row = new Canvas { Width = 510, Height = 31, Background = Brushes.Transparent, HorizontalAlignment = HorizontalAlignment.Left };
                RoundRow(row);
                list.Children.Add(row);
                string title = key;
                bool unknown = group == 3 && key == "";
                bool pinned = group == 3 && !unknown && IsProjectPinned(key);
                if (pinned) pinnedSeen = true;
                if (group == 0)
                {
                    Put(row, Logo(key, 18), 4, 6, 18, 18);
                    title = NameOf(title);
                    row.Cursor = Cursors.Hand;
                    row.MouseLeftButtonUp += (s, e) => { agent = key; group = 1; Render(); };
                }
                else if (group == 2)
                {
                    string[] parts = key.Split('\t');
                    if (parts.Length >= 3)
                        title = SourceName(parts[0]) + " · " + NameOf(parts[1]) + " · " + (parts[2].Length == 0 ? "会话未知" : parts[2]);
                    else
                    {
                        string missingLabel = (!String.IsNullOrEmpty(source) && source != "local") ? "会话未知" : "历史汇总";
                        title = NameOf(parts[0]) + " · " + (parts.Length > 1 && parts[1].Length > 0 ? parts[1] : missingLabel);
                    }
                }
                else if (group == 3)
                {
                    if (unknown) TextAt(row, "○", 4, 5, 20, 13, Muted, false, TextAlignment.Center);
                    else if (pinned) Put(row, PinGlyph(Blue, true), 7, 8, 14, 14);
                    else Put(row, FolderGlyph(Blue), 7, 8, 14, 14);
                    title = Snapshot.ProjectLabel(key, data.projects, prefs.projectAliases);
                    if (unknown) Box(row, 4, 0, 502, 1, ColorOf("330E3362"), 0);
                    else if (!pinned && pinnedSeen && !pinnedDividerDrawn)
                    {
                        Box(row, 4, 0, 502, 1, ColorOf("330E3362"), 0);
                        pinnedDividerDrawn = true;
                    }
                    row.Cursor = Cursors.Hand;
                    row.MouseLeftButtonUp += (s, e) => { FocusProject(key); Render(); };
                    if (!unknown) row.ContextMenu = ProjectContextMenu(key);
                }
                row.MouseEnter += (s, e) => row.Background = Hover;
                row.MouseLeave += (s, e) => row.Background = Brushes.Transparent;
                string tip = title + " · " + t.Tokens.ToString("N0") + " Token · " + t.Records.ToString("N0") + " 条记录" +
                    " · 缓存命中率 " + (t.Input == 0 ? "—" : (100.0 * t.Cached / t.Input).ToString("0.0") + "%");
                if (group == 3)
                {
                    ProjectInfo info = null;
                    string kind = key != "" && data.projects != null && data.projects.TryGetValue(key, out info) && info != null ? info.kind : "";
                    string typeText = unknown ? "未归类（含历史汇总或无目录记录）" : kind == "git" ? "Git 仓库" :
                        kind == "gcp" ? "GCP 云端项目" : "工作目录（按启动目录统计，可能包含多个项目）";
                    string alias;
                    if (!unknown && info != null && !String.IsNullOrEmpty(info.name) &&
                        prefs.projectAliases.TryGetValue(key, out alias) && !String.IsNullOrEmpty(alias) && alias != info.name)
                        typeText += "\n原名：" + info.name;
                    Dictionary<string, long> agents;
                    string top = report.ProjectAgents.TryGetValue(key, out agents) ? String.Join(" · ", agents
                        .OrderByDescending(kv => kv.Value).ThenBy(kv => kv.Key, StringComparer.Ordinal).Take(2)
                        .Select(kv => NameOf(kv.Key) + " " + Count(kv.Value))) : "";
                    row.ToolTip = tip + "\n" + typeText + (top.Length > 0 ? "\n" + top : "");
                }
                else row.ToolTip = tip + (group == 0 ? " · 点击查看模型" : "");
                TextAt(row, title, group == 0 ? 30 : group == 3 ? 28 : 4, 6, group == 0 ? 130 : group == 3 ? 162 : 186);
                double start = group == 0 ? 163 : 194;
                Box(row, start, 13, 268 - start, 6, Track);
                if (share > 0) Box(row, start, 13, Math.Max(2, share * (268 - start)), 6, unknown ? ColorOf("A3AEC2") : Blue);
                TextAt(row, Count(t.Tokens), 273, 6, 77, 12, Ink, true, TextAlignment.Right);
                TextAt(row, (100 * share).ToString("0.0") + "%", 353, 6, 58, 12, Muted, false, TextAlignment.Right);
                TextAt(row, Money(t.Cost), 417, 6, 90, 12, Ink, false, TextAlignment.Right);
            }
            if (rows.Count == 0) TextAt(canvas, "所选时段暂无用量", 180, 510, 204, 13, Muted, false, TextAlignment.Center);
            TextAt(canvas, prefs.yuan ? FxText() : "✓  已按当前单价估算", 20, 615, 270, 11, Muted);
            Func<long, string> pct = v => report.Sum.Tokens > 0 ? (100.0 * v / report.Sum.Tokens).ToString("0.0") + "%" : "—";
            if (projectScope != null)
                TextAt(canvas, "项目内分布 · 今日仍为全局合计", 295, 615, 240, 11, Muted, false, TextAlignment.Right);
            else if (group == 3)
            {
                var coverage = TextAt(canvas, "已识别 " + report.ProjectCount + " 个 · 已归类 " + pct(report.AssignedTokens),
                    295, 615, 240, 11, Muted, false, TextAlignment.Right);
                coverage.ToolTip = "Git 仓库 " + pct(report.GitTokens) + " (" + report.GitProjectCount + "个) · 工作目录 " +
                    pct(report.DirTokens) + " (" + report.DirProjectCount + "个) · 未归类 " + pct(report.UnassignedTokens);
            }
            else TextAt(canvas, group == 2 ? "会话已匿名 · 早期仅有汇总" : "估值含 Free 模型，仅供参考", 295, 615, 240, 11, Muted, false, TextAlignment.Right);
        }
        ContextMenu ProjectContextMenu(string key)
        {
            var menu = new ContextMenu();
            menu.Opened += (s, e) => menuOpen = true;
            menu.Closed += (s, e) => menuOpen = false;
            bool pinned = IsProjectPinned(key);
            var pin = new MenuItem { Header = pinned ? "取消置顶" : "置顶到顶部" };
            pin.Click += (s, e) => { TogglePinProject(key); Render(); };
            menu.Items.Add(pin);
            if (pinned)
            {
                int index = prefs.pinnedProjects.IndexOf(key);
                if (index > 0)
                {
                    var up = new MenuItem { Header = "上移一位" };
                    up.Click += (s, e) => { MovePinnedProject(key, -1); Render(); };
                    menu.Items.Add(up);
                }
                if (index >= 0 && index < prefs.pinnedProjects.Count - 1)
                {
                    var down = new MenuItem { Header = "下移一位" };
                    down.Click += (s, e) => { MovePinnedProject(key, 1); Render(); };
                    menu.Items.Add(down);
                }
            }
            menu.Items.Add(new Separator());
            var rename = new MenuItem { Header = "自定义名称…" };
            rename.Click += (s, e) => OpenProjectManager(key);
            menu.Items.Add(rename);
            if (prefs.projectAliases.ContainsKey(key))
            {
                var restore = new MenuItem { Header = "恢复原名" };
                restore.Click += (s, e) => { SetProjectAlias(key, ""); Render(); };
                menu.Items.Add(restore);
            }
            return menu;
        }
        StackPanel Scroll(double x, double y, double w, double h)
        {
            var list = new StackPanel();
            Put(canvas, new ScrollViewer
            {
                Content = list,
                VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
                HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled
            }, x, y, w, h);
            return list;
        }
    }
}
