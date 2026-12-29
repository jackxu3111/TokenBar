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
            view.Width = w; view.Height = h; Canvas.SetLeft(view, x); Canvas.SetTop(view, y); parent.Children.Add(view); return view;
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
            var b = Box(p, x, y, w, h, active ? Blue : Track, 6);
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
                images[key] = image = new BitmapImage(new Uri(Path.Combine(Root, "Icons", key + ".png")));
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
            int height = expanded || page != "main" ? 686 : 427;
            Place(height); PaintGlass();
            frame.RenderTransform = motion;
            var p = canvas = new Canvas { Width = 562, Height = height - 2 };
            frame.Child = p; frame.Margin = new Thickness(8);
            Put(p, Logo("TokenBar", 32), 14, 10, 32, 32);
            TextAt(p, page == "main" ? "TokenBar" : page == "prices" ? "模型定价" : page == "zone" ? "统计时区" : "设置", 51, 14, 94, 17, Ink, true);
            var report = Current();
            if (page == "main")
            {
                if (agent == null) TextAt(p, prefs.manual ? "已选 " + VisibleAgents().Length + " 个" : "全部智能体", 145, 18, 110, 12, Muted);
                else Chip(p, "‹ " + NameOf(agent), 139, 14, 118, () => { agent = null; group = 0; Render(); });
                if (data.rows.Any(r => r.Length > 9 && (string)r[9] == "gcp"))
                {
                    var selector = Put(p, new ComboBox
                    {
                        ItemsSource = new[] { "全部来源", "仅本机", "GCP 历史" },
                        SelectedIndex = source == "" ? 0 : source == "local" ? 1 : 2,
                        FontSize = 12,
                        VerticalContentAlignment = VerticalAlignment.Center
                    }, 266, 14, 100, 25);
                    selector.SelectionChanged += (s, e) => ChangeSource(new[] { "", "local", "gcp" }[selector.SelectedIndex]);
                }
                Chip(p, busy ? "…" : "↻", 373, 14, 31, () => { _ = RefreshUsage(true); }).ToolTip = "刷新用量和汇率";
                Chip(p, "⚙ 设置", 410, 14, 60, () => { page = "settings"; Render(); });
                Chip(p, "模型定价", 477, 14, 69, () => { page = "prices"; Render(); });
                Overview(report);
            }
            else
            {
                Chip(p, page == "zone" ? "返回设置" : "完成", 463, 14, 82, () =>
                {
                    page = page == "zone" ? "settings" : "main"; Render();
                }, true);
                if (page == "settings") SettingsPage();
                if (page == "zone") ZonePage();
                if (page == "prices") Prices(report);
            }
            if (height > 427) Footer();
            else if (error != "") TextAt(p, error, 18, 393, 182, 11, Brushes.DarkRed).ToolTip = error;
            UpdateTray();
        }
        void ChangeSource(string next)
        {
            if (next == "gcp") { prior = days; days = 0; group = 1; agent = null; selected = null; }
            else if (source == "gcp") { days = prior; group = 0; agent = null; selected = null; }
            source = next;
            if (!VisibleAgents().Contains(agent)) agent = null;
            Render();
        }
        void Overview(Report r)
        {
            var p = canvas;
            AgentStrip(p, r);
            Box(p, 17, 101, 528, 279, Soft, 15);
            TextAt(p, "用量概览", 31, 117, 80, 14, Ink, true);
            Segments(p, 108, 114, 116, new[] { "美元", "人民币" }, prefs.yuan ? 1 : 0, i => { prefs.yuan = i == 1; Save(); Render(); });
            if (selected.HasValue) Chip(p, "×  " + selected.Value.ToString("yyyy-MM-dd"), 391, 114, 138, () => { selected = null; Render(); });
            else
            {
                int[] periods = { 1, 7, 30, 0 };
                Segments(p, 260, 114, 272, new[] { "今天", "近 7 天", "近 30 天", "全部" }, Array.IndexOf(periods, days), i => { days = periods[i]; Render(); });
            }
            var t = r.Sum;
            string[] values ={Count(t.Tokens),Money(t.Cost),prefs.chinese?Count(t.Records):t.Records.ToString("N0"),
                t.Input==0?"—":((double)t.Cached/t.Input*100).ToString("0.0")+"%"};
            double[] pos = { 31, 151, 309, 429, 540 };
            for (int i = 0; i < 4; i++)
            {
                TextAt(p, new[] { "Token 总量", "API 估值", "用量记录", "缓存命中率" }[i], pos[i], 148, 110, 12, Muted);
                var label = TextAt(p, values[i], pos[i], 166, pos[i + 1] - pos[i] - 3, 25 - i * 2, i == 0 ? Blue : Ink, true);
                label.FontFamily = new FontFamily("Segoe UI"); label.ToolTip = i == 0 ? t.Tokens.ToString("N0") : values[i];
                if (values[i].Length > 10) label.FontSize = 18;
            }
            string split = source == "local" ? "仅本机 · 已排除 GCP 历史" :
                (source == "" ? "本机 " + Count(t.Tokens - r.GcpTokens) + "    " : "") +
                (r.GcpTokens > 0 ? "GCP " + Count(r.GcpTokens) : r.LastGcp.HasValue ? "本期 GCP 为 0 · 最近记录 " + r.LastGcp.Value.ToString("yyyy-MM-dd") : "无 GCP 记录");
            TextAt(p, split, 31, 201, 383, 11, Muted);
            if (r.LastGcp.HasValue && r.GcpTokens == 0 && (days != 0 || selected.HasValue))
                Chip(p, "看全部历史", 436, 198, 93, () => { days = 0; selected = null; Render(); }, false, 20);
            Box(p, 31, 225, 500, 1, Track, 0);
            TextAt(p, "用量热力图", 31, 238, 92, 14, Ink, true);
            TextAt(p, "近 53 周", 118, 240, 100, 12, Muted);
            Segments(p, 415, 235, 116, new[] { "Token", "估值" }, byCost ? 1 : 0, i => { byCost = i == 1; Render(); });
            DrawHeatmap(r);
            var expand = Chip(p, expanded ? "收起明细  ⌃" : "展开用量明细  ﹀", 205, 388, 154, () => { expanded = !expanded; Render(); }, false, 24);
            expand.Background = Brushes.Transparent; ((TextBlock)expand.Child).Foreground = Blue;
            if (expanded) Ranking(r);
        }
        static readonly Brush[] Palette = new[] { "DBEBFF", "BFDCFF", "9BC8FF", "74B2FF", "5099FA", "327FEF", "1B66E0", "114FC3", "103CA0", "0C2974" }.Select(ColorOf).ToArray();
        void DrawHeatmap(Report report)
        {
            var p = canvas;
            DateTime first = Today.AddDays(-364 - ((int)Today.DayOfWeek + 6) % 7);
            var table = report.Daily;
            Func<Total, double> value = t => byCost ? t.Cost : t.Tokens;
            var sorted = table.Where(v => v.Key >= first && v.Key <= Today).Select(v => value(v.Value)).Where(v => v > 0).OrderBy(v => v).ToArray();
            var hint = "悬停查看每日用量 · 点击筛选";
            var info = TextAt(p, hint, 31, 350, 352, 11, Muted);
            TextAt(p, "少", 401, 350, 18, 11, Muted); TextAt(p, "多", 520, 350, 18, 11, Muted);
            for (int i = 0; i < 10; i++) Box(p, 417 + i * 10, 354, 8, 8, Palette[i], 2);
            for (int n = 0; n < 371; n++)
            {
                var d = first.AddDays(n); if (d > Today) break;
                double x = 31 + n / 7 * 9.45;
                if (n % 7 == 0 && d.Day <= 7 && n / 7 < 51) TextAt(p, d.Month + "月", x, 262, 34, 10, Muted);
                if (!table.TryGetValue(d, out var t)) t = new Total();
                double v = value(t); int level = 0;
                while (v > 0 && level < 9 && v > sorted[(sorted.Length * (level + 1) - 1) / 10]) level++;
                var cell = Box(p, x, 280 + n % 7 * 9.5, 8, 8, v > 0 ? Palette[level] : ColorOf("150F2339"), 2);
                string detail = $"{d:yyyy-MM-dd}   {Count(t.Tokens)} Token   {t.Records:N0} 次   {Money(t.Cost)}";
                if (selected == d) { cell.BorderBrush = Ink; cell.BorderThickness = new Thickness(1); hint = info.Text = detail; }
                cell.Cursor = Cursors.Hand;
                cell.MouseEnter += (s, e) => { info.Text = detail; cell.Opacity = .66; };
                cell.MouseLeave += (s, e) => { info.Text = hint; cell.Opacity = 1; };
                cell.MouseLeftButtonUp += (s, e) => { selected = d == selected ? null : (DateTime?)d; Render(); };
            }
        }
        void Ranking(Report report)
        {
            Segments(canvas, 23, 422, 191, new[] { "智能体", "模型", "会话" }, group, i => { group = i; Render(); });
            TextAt(canvas, "Token", 306, 426, 62, 12, Muted, false, TextAlignment.Right);
            TextAt(canvas, "占比", 372, 426, 57, 12, Muted, false, TextAlignment.Right);
            TextAt(canvas, "API 估值", 439, 426, 86, 12, Muted, false, TextAlignment.Right);
            var list = Scroll(18, 452, 527, 155);
            int index = 0;
            foreach (var pair in report.Groups.OrderByDescending(x => x.Value.Tokens))
            {
                var t = pair.Value;
                double share = (double)t.Tokens / Math.Max(1, report.Sum.Tokens);
                var row = new Canvas { Width = 510, Height = 31, Background = Brushes.Transparent, HorizontalAlignment = HorizontalAlignment.Left };
                list.Children.Add(row);
                if (group == 0)
                {
                    Put(row, Logo(pair.Key, 18), 4, 6, 18, 18);
                    row.Cursor = Cursors.Hand;
                    row.MouseLeftButtonUp += (s, e) => { agent = pair.Key; group = 1; Render(); };
                }
                row.MouseEnter += (s, e) => row.Background = Hover;
                row.MouseLeave += (s, e) => row.Background = Brushes.Transparent;
                row.ToolTip = $"{pair.Key} · {t.Tokens:N0} Token · {t.Records:N0} 条记录";
                string title = pair.Key;
                if (group == 0) title = NameOf(title);
                int end = title.IndexOf(' ');
                if (group == 2 && end > 0)
                    title = NameOf(title.Substring(0, end)) + title.Substring(end);
                TextAt(row, title, group == 0 ? 30 : 4, 6, group == 0 ? 130 : 184);
                double start = group == 0 ? 163 : 194;
                Box(row, start, 13, 268 - start, 6, Track);
                if (share > 0) Box(row, start, 13, Math.Max(2, share * (268 - start)), 6, Blue);
                TextAt(row, Count(t.Tokens), 273, 6, 77, 12, Ink, true, TextAlignment.Right);
                TextAt(row, (100 * share).ToString("0.0") + "%", 353, 6, 58, 12, Muted, false, TextAlignment.Right);
                TextAt(row, Money(t.Cost), 417, 6, 90, 12, Ink, false, TextAlignment.Right);
                index++;
            }
            if (index == 0) TextAt(canvas, "所选时段暂无用量", 180, 510, 204, 13, Muted, false, TextAlignment.Center);
            TextAt(canvas, prefs.yuan ? FxText() : "✓  已按当前单价估算", 20, 615, 286, 11, Muted);
            TextAt(canvas, group == 2 ? "会话已匿名 · 早期仅有汇总" : "估值含 Free 模型，仅供参考", 300, 615, 235, 11, Muted, false, TextAlignment.Right);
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
