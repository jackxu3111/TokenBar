using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using Forms = System.Windows.Forms;

namespace TokenBar
{
    public sealed class AnnualSession
    {
        public readonly Snapshot FrozenSnapshot;
        public readonly Dictionary<string, double[]> FrozenCustom;
        public readonly Dictionary<string, string> FrozenAliases;
        public readonly HashSet<string> FrozenIncluded;
        public readonly bool FrozenChinese;
        public readonly bool FrozenYuan;
        public readonly double FrozenFx;
        public readonly string ZoneId;
        public readonly List<AnnualScopeOption> ScopeOptions;

        public AnnualWindow Window { get; private set; }
        public string SelectedScope { get; private set; }
        public AnnualSummary Summary { get; private set; }
        public int Page;
        public int ChartMode; // 0 = monthly bars, 1 = 2026 heatmap strip
        public bool AnonProjects;
        public bool AnonSources;
        public bool IncludeCost;
        public bool ModalOpen;
        public string Feedback = "";

        static Snapshot CloneSnapshot(Snapshot src)
        {
            if (src == null) return new Snapshot { rows = new object[0][], detected = new string[0], prices = new Dictionary<string, double[]>(), aliases = new Dictionary<string, string>(), canonicalModels = new Dictionary<string, string>(), sources = new RemoteSource[0], warnings = new string[0], projects = new Dictionary<string, ProjectInfo>() };
            var rows = src.rows != null
                ? src.rows.Select(r => r != null ? (object[])r.Clone() : new object[0]).ToArray()
                : new object[0][];
            var prices = CloneRates(src.prices);
            var aliases = src.aliases != null ? new Dictionary<string, string>(src.aliases) : new Dictionary<string, string>();
            var canonical = src.canonicalModels != null ? new Dictionary<string, string>(src.canonicalModels) : new Dictionary<string, string>();
            var projects = new Dictionary<string, ProjectInfo>();
            if (src.projects != null)
            {
                foreach (var kv in src.projects)
                {
                    if (kv.Value != null)
                        projects[kv.Key] = new ProjectInfo { name = kv.Value.name, kind = kv.Value.kind, code = kv.Value.code };
                }
            }
            var sources = src.sources != null
                ? src.sources.Select(s => s == null ? null : new RemoteSource
                {
                    id = s.id, name = s.name, kind = s.kind, enabled = s.enabled, auto_sync = s.auto_sync,
                    last_sync = s.last_sync, last_attempt = s.last_attempt, last_sync_time = s.last_sync_time,
                    last_attempt_time = s.last_attempt_time, sync_status = s.sync_status, last_error = s.last_error,
                    records = s.records, endpoint = s.endpoint, has_token = s.has_token,
                    allow_insecure_http = s.allow_insecure_http, port = s.port, python = s.python, identity = s.identity
                }).Where(s => s != null).ToArray()
                : new RemoteSource[0];
            return new Snapshot
            {
                detected = src.detected != null ? (string[])src.detected.Clone() : new string[0],
                clock = src.clock,
                today = src.today,
                rows = rows,
                prices = prices,
                aliases = aliases,
                canonicalModels = canonical,
                sources = sources,
                warnings = src.warnings != null ? (string[])src.warnings.Clone() : new string[0],
                projects = projects
            };
        }

        static Dictionary<string, double[]> CloneRates(Dictionary<string, double[]> src)
        {
            var copy = new Dictionary<string, double[]>();
            if (src == null) return copy;
            foreach (var kv in src)
                copy[kv.Key] = kv.Value != null ? (double[])kv.Value.Clone() : null;
            return copy;
        }

        public AnnualSession(
            Snapshot data,
            AnnualWindow window,
            string zoneId,
            string source,
            HashSet<string> included,
            Dictionary<string, double[]> custom,
            Dictionary<string, string> aliases,
            bool chinese = false,
            bool yuan = false,
            double fx = 0,
            bool anonymousProjects = true,
            bool anonymousSources = true,
            bool includeCost = false)
        {
            FrozenSnapshot = CloneSnapshot(data);
            FrozenCustom = CloneRates(custom);
            FrozenAliases = aliases != null ? new Dictionary<string, string>(aliases) : new Dictionary<string, string>();
            FrozenIncluded = included != null ? new HashSet<string>(included) : null;
            FrozenChinese = chinese;
            FrozenYuan = yuan;
            FrozenFx = fx;
            ZoneId = String.IsNullOrEmpty(zoneId) ? "Asia/Shanghai" : zoneId;
            Window = window;
            AnonProjects = anonymousProjects;
            AnonSources = anonymousSources;
            IncludeCost = includeCost;

            ScopeOptions = AnnualSummary.ScopeOptions(FrozenSnapshot.sources, source ?? "");
            string target = ScopeOptions.Any(o => o.Id == (source ?? "")) ? (source ?? "") : (ScopeOptions.Count > 0 ? ScopeOptions[0].Id : "");
            SelectedScope = target;
            Summary = new AnnualSummary(window, FrozenSnapshot, ZoneId, target, FrozenIncluded, FrozenCustom, FrozenAliases);
        }

        public string Count(long n)
        {
            var units = FrozenChinese ? new[] { "亿", "万" } : new[] { "B", "M", "K" };
            var sizes = FrozenChinese ? new[] { 1e8, 1e4 } : new[] { 1e9, 1e6, 1e3 };
            if (FrozenChinese && n >= 99999950 && n < 100000000) return "1亿";
            for (int i = 0; i < sizes.Length; i++)
                if (n >= sizes[i]) return (n / sizes[i]).ToString("0.##", CultureInfo.InvariantCulture) + units[i];
            return n.ToString("N0", CultureInfo.InvariantCulture);
        }

        public string Money(double usd, bool unit = false)
        {
            bool cny = FrozenYuan && FrozenFx > 0;
            return (cny ? "¥" : "$") + (usd * (cny ? FrozenFx : 1)).ToString(unit ? "0.00######" : "N2", CultureInfo.InvariantCulture);
        }

        public bool SelectScope(string scope, DateTime? nowUtc = null)
        {
            var active = AnnualWindow.Active(nowUtc ?? DateTime.UtcNow, FrozenSnapshot.today, ZoneId);
            if (active == null) return false;
            Window = active;
            SelectedScope = ScopeOptions.Any(o => o.Id == scope) ? scope : "";
            Feedback = "";
            Summary = new AnnualSummary(active, FrozenSnapshot, ZoneId, SelectedScope, FrozenIncluded, FrozenCustom, FrozenAliases);
            return true;
        }

        public void StepPage(int delta)
        {
            int next = Math.Min(4, Math.Max(0, Page + delta));
            if (next != Page)
            {
                Page = next;
                Feedback = "";
            }
        }

        public AnnualExportModel BuildExportModel()
        {
            return Summary.BuildExportModel(AnonProjects, AnonSources, IncludeCost, Count, v => Money(v));
        }
    }

    public sealed class AnnualSummaryWindow : Window
    {
        static readonly CultureInfo Invariant = CultureInfo.InvariantCulture;
        static readonly string[] PageTitles = { "总账", "高光", "搭档", "版图", "纪念卡" };
        static readonly string[] Weekdays = { "一", "二", "三", "四", "五", "六", "日" };
        static readonly Brush Blue = MakeBrush("1157D1");
        static readonly Brush Ink = MakeBrush("172033");
        static readonly Brush Muted = MakeBrush("586579");
        static readonly Brush White = Brushes.White;
        static readonly Brush CardBg = MakeBrush("EBFFFFFF");
        static readonly Brush Track = MakeBrush("170E3362");
        static readonly Brush Hover = MakeBrush("1F2472F8");
        static readonly Brush[] HeatPalette = new[] { "DBEBFF", "BFDCFF", "9BC8FF", "74B2FF", "5099FA", "327FEF", "1B66E0", "114FC3", "103CA0", "0C2974" }.Select(MakeBrush).ToArray();

        static Brush MakeBrush(string hex)
        {
            var b = new SolidColorBrush((Color)ColorConverter.ConvertFromString("#" + hex));
            b.Freeze();
            return b;
        }

        const int WM_MOUSEHWHEEL = 0x020E;

        public readonly AnnualSession Session;
        readonly Func<string, double, FrameworkElement> logoFactory;
        readonly Func<bool> checkActive;
        readonly Func<DateTime> nowUtcProvider;
        readonly Border rootShell;
        HwndSource hwndSource;
        int hWheelAccum;
        long lastHWheelTick = -400;
        long lastSwipeFlipTick = -260;

        public AnnualSummaryWindow(
            AnnualSession session,
            Func<string, double, FrameworkElement> logoFactory,
            Func<bool> checkActive = null,
            Func<DateTime> nowUtcProvider = null)
        {
            Session = session;
            this.logoFactory = logoFactory ?? FallbackLogo;
            this.nowUtcProvider = nowUtcProvider ?? (() => DateTime.UtcNow);
            this.checkActive = checkActive ?? (() => AnnualWindow.Active(this.nowUtcProvider(), Session.FrozenSnapshot.today, Session.ZoneId) != null);

            Title = "TokenBar · 2026 年度总结";
            WindowStyle = WindowStyle.SingleBorderWindow;
            ResizeMode = ResizeMode.CanMinimize;
            ShowInTaskbar = true;
            Topmost = false;
            Width = 720;
            Height = 760;
            WindowStartupLocation = WindowStartupLocation.Manual;
            FontFamily = new FontFamily("Segoe UI, Microsoft YaHei UI");
            FontSize = 13;
            Background = new LinearGradientBrush(Color.FromRgb(238, 244, 253), Color.FromRgb(226, 236, 251), 50);

            rootShell = new Border
            {
                Background = new LinearGradientBrush(Color.FromRgb(242, 247, 255), Color.FromRgb(228, 238, 253), 50)
            };
            Content = rootShell;

            PreviewKeyDown += (s, e) =>
            {
                if (Session.ModalOpen) return;
                if (e.Key == Key.Left)
                {
                    if (EnsureActive()) { Session.StepPage(-1); RenderContent(); }
                    e.Handled = true;
                }
                else if (e.Key == Key.Right)
                {
                    if (EnsureActive()) { Session.StepPage(1); RenderContent(); }
                    e.Handled = true;
                }
                else if (e.Key == Key.Escape)
                {
                    Close();
                    e.Handled = true;
                }
            };

            SourceInitialized += (s, e) =>
            {
                hwndSource = HwndSource.FromVisual(this) as HwndSource;
                if (hwndSource != null) hwndSource.AddHook(WndProc);
            };
            Closed += (s, e) =>
            {
                if (hwndSource != null)
                {
                    hwndSource.RemoveHook(WndProc);
                    hwndSource = null;
                }
            };

            RenderContent();
        }

        IntPtr WndProc(IntPtr hwnd, int msg, IntPtr wParam, IntPtr lParam, ref bool handled)
        {
            if (msg != WM_MOUSEHWHEEL || Session.ModalOpen) return IntPtr.Zero;
            int delta = (short)((wParam.ToInt64() >> 16) & 0xFFFF);
            if (delta == 0) return IntPtr.Zero;
            long nowMs = (long)(System.Diagnostics.Stopwatch.GetTimestamp() * 1000.0 / System.Diagnostics.Stopwatch.Frequency);
            if (nowMs - lastSwipeFlipTick < 260)
            {
                hWheelAccum = 0;
                lastHWheelTick = nowMs;
                handled = true;
                return IntPtr.Zero;
            }
            if (nowMs - lastHWheelTick > 400 || (hWheelAccum != 0 && Math.Sign(delta) != Math.Sign(hWheelAccum)))
                hWheelAccum = 0;
            hWheelAccum += delta;
            lastHWheelTick = nowMs;
            int step = hWheelAccum >= 120 ? 1 : hWheelAccum <= -120 ? -1 : 0;
            if (step != 0)
            {
                hWheelAccum = 0;
                lastSwipeFlipTick = nowMs;
                if (EnsureActive())
                {
                    Session.StepPage(step);
                    RenderContent();
                }
                handled = true;
            }
            return IntPtr.Zero;
        }

        static FrameworkElement FallbackLogo(string key, double size)
        {
            return new TextBlock
            {
                Text = "◈",
                Foreground = Blue,
                FontSize = Math.Max(11, size * 0.72),
                HorizontalAlignment = HorizontalAlignment.Center,
                VerticalAlignment = VerticalAlignment.Center
            };
        }

        static string CoverageText(double? coverage)
        {
            if (!coverage.HasValue) return "—";
            double ratio = coverage.Value;
            if (ratio > 0 && ratio < 0.001) return "<0.1%";
            if (ratio > 0.999 && ratio < 1) return ">99.9%";
            return (ratio * 100).ToString("0.0", Invariant) + "%";
        }

        public static Rect ComputeBounds(System.Drawing.Rectangle workingArea, double dpiX, double dpiY)
        {
            double sx = dpiX > 0 ? dpiX : 1.0;
            double sy = dpiY > 0 ? dpiY : 1.0;
            double minX = workingArea.Left / sx;
            double minY = workingArea.Top / sy;
            double workW = Math.Max(0.0, workingArea.Width / sx);
            double workH = Math.Max(0.0, workingArea.Height / sy);
            double availW = workW > 24.0 ? workW - 24.0 : workW;
            double availH = workH > 24.0 ? workH - 24.0 : workH;
            double w = Math.Max(0.0, Math.Min(workW, Math.Floor(Math.Min(720.0, availW))));
            double h = Math.Max(0.0, Math.Min(workH, Math.Floor(Math.Min(760.0, availH))));
            double left = Math.Max(minX, Math.Min(Math.Round(minX + (workW - w) / 2.0), minX + workW - w));
            double top = Math.Max(minY, Math.Min(Math.Round(minY + (workH - h) / 2.0), minY + workH - h));
            return new Rect(left, top, w, h);
        }

        public void PositionOnScreen(System.Drawing.Point anchorPoint)
        {
            var area = Forms.Screen.FromPoint(anchorPoint).WorkingArea;
            var dpi = VisualTreeHelper.GetDpi(this);
            var bounds = ComputeBounds(area, dpi.DpiScaleX, dpi.DpiScaleY);
            Left = bounds.Left;
            Top = bounds.Top;
            Width = bounds.Width;
            Height = bounds.Height;
        }

        bool EnsureActive()
        {
            if (checkActive()) return true;
            Close();
            return false;
        }

        public void RenderContent()
        {
            var s = Session.Summary;
            var dock = new DockPanel { Margin = new Thickness(20, 16, 20, 14) };
            rootShell.Child = dock;

            // Fixed Header
            var topStack = new StackPanel();
            DockPanel.SetDock(topStack, Dock.Top);
            topStack.Children.Add(BuildHeader(s));
            topStack.Children.Add(BuildProgressStrip());
            dock.Children.Add(topStack);

            // Fixed Footer Nav
            var footer = BuildFooter();
            DockPanel.SetDock(footer, Dock.Bottom);
            dock.Children.Add(footer);

            // Scrollable Body
            var bodyHost = new Border { Margin = new Thickness(0, 10, 0, 10) };
            FrameworkElement body;
            switch (Session.Page)
            {
                case 0: body = BuildPage1Scale(s); break;
                case 1: body = BuildPage2Peak(s); break;
                case 2: body = BuildPage3Partners(s); break;
                case 3: body = BuildPage4Landscape(s); break;
                default: body = BuildPage5Share(s); break;
            }
            bodyHost.Child = body;
            dock.Children.Add(new ScrollViewer
            {
                Content = bodyHost,
                VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
                HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled
            });
        }

        public void RenderPageToPng(int pageIndex, string outputPath)
        {
            int prev = Session.Page;
            try
            {
                Session.Page = Math.Min(4, Math.Max(0, pageIndex));
                RenderContent();
                rootShell.Measure(new Size(720, 760));
                rootShell.Arrange(new Rect(0, 0, 720, 760));
                rootShell.UpdateLayout();
                var bmp = new RenderTargetBitmap(720, 760, 96, 96, PixelFormats.Pbgra32);
                bmp.Render(rootShell);
                bmp.Freeze();
                Dashboard.AtomicWritePng(outputPath, bmp);
            }
            finally
            {
                Session.Page = prev;
            }
        }

        static T Place<T>(Canvas parent, T el, double x, double y, double w, double h) where T : FrameworkElement
        {
            el.Width = Math.Max(0, w);
            el.Height = Math.Max(0, h);
            Canvas.SetLeft(el, x);
            Canvas.SetTop(el, y);
            parent.Children.Add(el);
            return el;
        }

        static Border RectBox(Canvas parent, double x, double y, double w, double h, Brush bg, double radius = 10)
        {
            return Place(parent, new Border { Background = bg, CornerRadius = new CornerRadius(radius) }, x, y, w, h);
        }

        static TextBlock LabelAt(Canvas parent, string text, double x, double y, double w, double size = 12.5,
            Brush fg = null, bool bold = false, TextAlignment align = TextAlignment.Left)
        {
            return Place(parent, new TextBlock
            {
                Text = text,
                Foreground = fg ?? Ink,
                FontSize = size,
                FontWeight = bold ? FontWeights.SemiBold : FontWeights.Normal,
                TextAlignment = align,
                TextTrimming = TextTrimming.CharacterEllipsis
            }, x, y, w, size * 1.6);
        }

        static Border PillBtn(string text, Action click, bool primary = false, double width = double.NaN, double height = 28)
        {
            var b = new Border
            {
                Background = primary ? Blue : Track,
                CornerRadius = new CornerRadius(7),
                Height = height,
                Padding = new Thickness(12, 0, 12, 0),
                Cursor = Cursors.Hand,
                Focusable = true
            };
            if (!double.IsNaN(width)) b.Width = width;
            b.Child = new TextBlock
            {
                Text = text,
                FontSize = 12,
                FontWeight = FontWeights.SemiBold,
                Foreground = primary ? White : Ink,
                HorizontalAlignment = HorizontalAlignment.Center,
                VerticalAlignment = VerticalAlignment.Center,
                TextTrimming = TextTrimming.CharacterEllipsis
            };
            b.MouseLeftButtonUp += (s, e) => { e.Handled = true; click(); };
            b.KeyDown += (s, e) => { if (e.Key == Key.Enter || e.Key == Key.Space) { e.Handled = true; click(); } };
            b.MouseEnter += (s, e) => { if (!primary) b.Background = Hover; };
            b.MouseLeave += (s, e) => { if (!primary) b.Background = Track; };
            return b;
        }

        FrameworkElement BuildHeader(AnnualSummary s)
        {
            var row = new DockPanel { Margin = new Thickness(0, 0, 0, 10) };

            var right = new StackPanel { Orientation = Orientation.Horizontal, VerticalAlignment = VerticalAlignment.Center };
            DockPanel.SetDock(right, Dock.Right);
            if (Session.ScopeOptions.Count > 1)
            {
                var combo = new ComboBox
                {
                    ItemsSource = Session.ScopeOptions,
                    DisplayMemberPath = "Label",
                    SelectedValuePath = "Id",
                    SelectedValue = Session.SelectedScope,
                    Width = 126,
                    Height = 26,
                    FontSize = 12,
                    Margin = new Thickness(0, 0, 8, 0),
                    VerticalContentAlignment = VerticalAlignment.Center
                };
                combo.SelectionChanged += (sender, e) =>
                {
                    string next = combo.SelectedValue as string ?? "";
                    if (next == Session.SelectedScope) return;
                    if (!EnsureActive()) return;
                    if (!Session.SelectScope(next, nowUtcProvider())) { Close(); return; }
                    RenderContent();
                };
                right.Children.Add(combo);
            }
            right.Children.Add(PillBtn("关闭", Close, false, 64, 26));
            row.Children.Add(right);

            var left = new StackPanel { Orientation = Orientation.Horizontal, VerticalAlignment = VerticalAlignment.Center };
            var logo = logoFactory("TokenBar", 26);
            logo.Margin = new Thickness(0, 0, 8, 0);
            left.Children.Add(logo);
            left.Children.Add(new TextBlock
            {
                Text = "2026 年度总结",
                FontSize = 18,
                FontWeight = FontWeights.Bold,
                Foreground = MakeBrush("0F244D"),
                VerticalAlignment = VerticalAlignment.Center,
                Margin = new Thickness(0, 0, 10, 0)
            });
            left.Children.Add(new Border
            {
                Background = MakeBrush("1A1157D1"),
                CornerRadius = new CornerRadius(11),
                Padding = new Thickness(9, 3, 9, 3),
                Margin = new Thickness(0, 0, 8, 0),
                VerticalAlignment = VerticalAlignment.Center,
                Child = new TextBlock { Text = s.Window.CoverageBadge, FontSize = 11, FontWeight = FontWeights.SemiBold, Foreground = Blue }
            });
            left.Children.Add(new TextBlock
            {
                Text = s.ScopeLabel,
                FontSize = 12,
                Foreground = Muted,
                VerticalAlignment = VerticalAlignment.Center,
                TextTrimming = TextTrimming.CharacterEllipsis
            });
            row.Children.Add(left);
            return row;
        }

        FrameworkElement BuildProgressStrip()
        {
            var grid = new Grid { Height = 30 };
            for (int i = 0; i < 5; i++) grid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            grid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(42) });

            for (int i = 0; i < 5; i++)
            {
                int idx = i;
                bool active = Session.Page == i;
                bool visited = Session.Page > i;
                var sp = new StackPanel { Margin = new Thickness(0, 0, 6, 0), Cursor = Cursors.Hand, Background = Brushes.Transparent };
                sp.Children.Add(new Border
                {
                    Height = 5,
                    CornerRadius = new CornerRadius(2.5),
                    Background = active ? Blue : visited ? MakeBrush("731157D1") : MakeBrush("241157D1"),
                    Margin = new Thickness(0, 2, 0, 4)
                });
                sp.Children.Add(new TextBlock
                {
                    Text = (i + 1) + ". " + PageTitles[i],
                    FontSize = 10.5,
                    FontWeight = active ? FontWeights.SemiBold : FontWeights.Normal,
                    Foreground = active ? Blue : Muted,
                    TextAlignment = TextAlignment.Center
                });
                sp.MouseLeftButtonUp += (s, e) =>
                {
                    if (!EnsureActive()) return;
                    Session.Page = idx;
                    Session.Feedback = "";
                    RenderContent();
                };
                Grid.SetColumn(sp, i);
                grid.Children.Add(sp);
            }

            var counter = new TextBlock
            {
                Text = (Session.Page + 1) + " / 5",
                FontSize = 12,
                FontWeight = FontWeights.SemiBold,
                Foreground = Blue,
                TextAlignment = TextAlignment.Right,
                VerticalAlignment = VerticalAlignment.Top
            };
            Grid.SetColumn(counter, 5);
            grid.Children.Add(counter);
            return grid;
        }

        FrameworkElement BuildFooter()
        {
            var dock = new DockPanel { Height = 34 };
            var prev = PillBtn("‹ 上一页", () => { if (EnsureActive()) { Session.StepPage(-1); RenderContent(); } }, false, 92, 30);
            if (Session.Page == 0) { prev.IsEnabled = false; prev.Opacity = 0.45; }
            DockPanel.SetDock(prev, Dock.Left);
            dock.Children.Add(prev);

            var next = Session.Page < 4
                ? PillBtn("下一页 ›", () => { if (EnsureActive()) { Session.StepPage(1); RenderContent(); } }, true, 96, 30)
                : PillBtn("回到第 1 页", () => { if (EnsureActive()) { Session.Page = 0; Session.Feedback = ""; RenderContent(); } }, false, 108, 30);
            DockPanel.SetDock(next, Dock.Right);
            dock.Children.Add(next);

            var center = new StackPanel { Orientation = Orientation.Horizontal, HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center };
            for (int i = 0; i < 5; i++)
            {
                int idx = i;
                bool active = Session.Page == i;
                double d = active ? 8 : 6;
                var dot = new Border
                {
                    Width = d,
                    Height = d,
                    CornerRadius = new CornerRadius(d / 2),
                    Background = active ? Blue : MakeBrush("331157D1"),
                    Margin = new Thickness(4, 0, 4, 0),
                    Cursor = Cursors.Hand
                };
                dot.MouseLeftButtonUp += (s, e) => { if (EnsureActive()) { Session.Page = idx; Session.Feedback = ""; RenderContent(); } };
                center.Children.Add(dot);
            }
            center.Children.Add(new TextBlock
            {
                Text = "支持双指左右滑或 ← / → 翻页 · Esc 关闭",
                FontSize = 10.5,
                Foreground = Muted,
                Margin = new Thickness(10, 0, 0, 0),
                VerticalAlignment = VerticalAlignment.Center
            });
            dock.Children.Add(center);
            return dock;
        }

        static void StatTile(Canvas parent, double x, double y, double w, double h, string label, string value, string sub, Brush valBrush = null)
        {
            var box = RectBox(parent, x, y, w, h, MakeBrush("EFF5FF"), 10);
            box.BorderBrush = MakeBrush("171157D1");
            box.BorderThickness = new Thickness(0.8);
            var c = new Canvas { Width = w, Height = h };
            box.Child = c;
            LabelAt(c, label, 11, 8, w - 22, 11, Muted);
            var vt = LabelAt(c, value, 11, 25, w - 22, 18.5, valBrush ?? Ink, true);
            if (value.Length > 10) vt.FontSize = 14.5;
            if (!String.IsNullOrEmpty(sub)) LabelAt(c, sub, 11, h - 20, w - 22, 10, Muted);
        }

        FrameworkElement BuildPage1Scale(AnnualSummary s)
        {
            var stack = new StackPanel();
            var top = new Border { Background = CardBg, CornerRadius = new CornerRadius(15), Padding = new Thickness(18), Margin = new Thickness(0, 0, 0, 14) };
            var tc = new Canvas { Width = 626, Height = 210 };
            top.Child = tc;

            LabelAt(tc, "01 · 2026 蓝水晶总账", 0, 0, 220, 11.5, Blue, true);
            LabelAt(tc, "这一年，你与 AI 并肩消耗了", 0, 20, 280, 12.5, Muted);
            var span = RectBox(tc, 418, 0, 208, 22, MakeBrush("A8FFFFFF"), 11);
            span.Child = new TextBlock { Text = s.CoverageSpanText, FontSize = 10.5, Foreground = Muted, HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center };

            string totalText = s.IsEmpty ? "0" : Session.Count(s.Total.Tokens);
            LabelAt(tc, totalText, 0, 46, 360, 44, Blue, true);
            LabelAt(tc, "Token", Math.Min(260, totalText.Length * 27 + 14), 70, 90, 18, MakeBrush("BF1157D1"), true);
            LabelAt(tc, "API 等价估值", 456, 52, 170, 11.5, Muted, false, TextAlignment.Right);
            string costText = s.Total.Tokens > 0 && s.Total.Tokens == s.Total.Unknown ? "待定价" : Session.Money(s.Total.Cost);
            LabelAt(tc, costText, 456, 70, 170, 21, Ink, true, TextAlignment.Right);

            string streakSub = String.IsNullOrEmpty(s.LongestStreakStart) ? "暂无连击"
                : (s.LongestStreakStart == s.LongestStreakEnd ? s.LongestStreakStart.Substring(5) : s.LongestStreakStart.Substring(5) + " 至 " + s.LongestStreakEnd.Substring(5));
            string hitText = s.CacheHitRate.HasValue ? (s.CacheHitRate.Value * 100).ToString("0.0", Invariant) + "%" : "—";
            StatTile(tc, 0, 134, 148, 74, "活跃天数", s.ActiveDays + " 天", s.ActiveDays > 0 ? "日均 " + Session.Count(s.AvgActiveDayTokens) : "等待开启");
            StatTile(tc, 159, 134, 148, 74, "最长连击", s.LongestStreak + " 天", streakSub);
            StatTile(tc, 318, 134, 148, 74, "用量记录", Session.FrozenChinese ? Session.Count(s.Total.Records) : s.Total.Records.ToString("N0", Invariant), s.SessionCount > 0 ? s.SessionCount + " 个匿名会话" : "含按日汇总");
            StatTile(tc, 477, 134, 149, 74, "缓存命中率", hitText, s.Total.Cached > 0 ? "读取 " + Session.Count(s.Total.Cached) : "暂无缓存读取");
            stack.Children.Add(top);

            // Single Primary Chart with switcher
            var chartCard = new Border { Background = CardBg, CornerRadius = new CornerRadius(15), Padding = new Thickness(18) };
            var cc = new Canvas { Width = 626, Height = 264 };
            chartCard.Child = cc;
            LabelAt(cc, Session.ChartMode == 0 ? "月度走势（1 – 12 月）" : "2026 年度热力带", 0, 2, 200, 14, Ink, true);
            if (Session.ChartMode == 0 && s.PeakMonth > 0)
            {
                var pk = RectBox(cc, 184, 2, 160, 21, MakeBrush("181157D1"), 10.5);
                pk.Child = new TextBlock { Text = "峰值 " + s.PeakMonth + " 月 · " + Session.Count(s.MonthlyTokens[s.PeakMonth - 1]), FontSize = 11, Foreground = Blue, FontWeight = FontWeights.SemiBold, HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center };
            }
            var mBtn = PillBtn("月度走势", () => { Session.ChartMode = 0; RenderContent(); }, Session.ChartMode == 0, 74, 24);
            var hBtn = PillBtn("年度热力", () => { Session.ChartMode = 1; RenderContent(); }, Session.ChartMode == 1, 74, 24);
            Canvas.SetLeft(mBtn, 472); Canvas.SetTop(mBtn, 0); cc.Children.Add(mBtn);
            Canvas.SetLeft(hBtn, 552); Canvas.SetTop(hBtn, 0); cc.Children.Add(hBtn);

            if (Session.ChartMode == 0)
            {
                long maxM = Math.Max(1, s.MonthlyTokens.Max());
                double slot = 626.0 / 12.0;
                for (int i = 0; i < 12; i++)
                {
                    long v = s.MonthlyTokens[i];
                    bool isPeak = s.PeakMonth == i + 1;
                    double x = i * slot + 5;
                    double w = slot - 10;
                    double h = v == 0 ? 5 : Math.Max(8, (double)v / maxM * 165);
                    if (isPeak && v > 0) LabelAt(cc, Session.Count(v), x - 10, 232 - h - 20, w + 20, 10, Blue, true, TextAlignment.Center);
                    var bar = RectBox(cc, x, 232 - h, w, h, v == 0 ? MakeBrush("24586579") : isPeak ? Blue : MakeBrush("8C1157D1"), 5);
                    bar.ToolTip = (i + 1) + "月：" + v.ToString("N0", Invariant) + " Token";
                    LabelAt(cc, (i + 1) + "月", x - 4, 238, w + 8, 11, isPeak ? Blue : Muted, isPeak, TextAlignment.Center);
                }
            }
            else
            {
                var nonZero = s.DailyTokens.Values.Where(v => v > 0).OrderBy(v => v).ToArray();
                var jan1 = new DateTime(2026, 1, 1);
                int lead = AnnualWindow.WeekdayIndex(jan1);
                double pitch = 626.0 / 53.0;
                for (int d = 0; d < 365; d++)
                {
                    var date = jan1.AddDays(d);
                    string key = date.ToString("yyyy-MM-dd", Invariant);
                    int idx = lead + d;
                    double cx = (idx / 7) * pitch;
                    double cy = 62 + (idx % 7) * 16;
                    long v = 0;
                    s.DailyTokens.TryGetValue(key, out v);
                    int level = 0;
                    while (v > 0 && level < 9 && nonZero.Length > 0 && v > nonZero[(nonZero.Length * (level + 1) - 1) / 10]) level++;
                    var cell = RectBox(cc, cx, cy, pitch - 2, 13.5, v > 0 ? HeatPalette[level] : MakeBrush("1F586579"), 2);
                    cell.ToolTip = key + "：" + v.ToString("N0", Invariant) + " Token";
                }
                LabelAt(cc, "覆盖 2026-01-01 至 2026-12-31（按统计时区归日）", 0, 198, 360, 11, Muted);
                LabelAt(cc, "少", 522, 198, 18, 10.5, Muted);
                int[] legend = { 0, 2, 4, 6, 8, 9 };
                for (int i = 0; i < legend.Length; i++) RectBox(cc, 539 + i * 11, 201, 9, 9, HeatPalette[legend[i]], 2);
                LabelAt(cc, "多", 607, 198, 18, 10.5, Muted);
            }
            stack.Children.Add(chartCard);
            return stack;
        }

        FrameworkElement BuildPage2Peak(AnnualSummary s)
        {
            var stack = new StackPanel();
            stack.Children.Add(PageHeading("02 · 年度高光与节奏", "那些火力全开的日子，与你最顺手的开发节律"));

            var cards = new Grid { Margin = new Thickness(0, 0, 0, 14) };
            cards.ColumnDefinitions.Add(new ColumnDefinition());
            cards.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(14) });
            cards.ColumnDefinitions.Add(new ColumnDefinition());

            var lc = new Canvas { Width = 288, Height = 190 };
            var left = new Border { Background = CardBg, CornerRadius = new CornerRadius(15), Padding = new Thickness(18), Child = lc };
            LabelAt(lc, "🔥 全年最猛一天", 0, 0, 220, 14, Blue, true);
            if (s.PeakDay != null)
            {
                LabelAt(lc, s.PeakDay.Day, 0, 32, 260, 24, Ink, true);
                LabelAt(lc, Session.Count(s.PeakDay.Tokens) + " Token", 0, 68, 280, 30, Blue, true);
                LabelAt(lc, "占全年 " + (s.PeakDay.ShareOfYear * 100).ToString("0.0", Invariant) + "% · " + s.PeakDay.Requests.ToString("N0", Invariant) + " 条记录", 0, 112, 280, 12, Muted);
                var pill = RectBox(lc, 0, 152, 286, 32, MakeBrush("A8FFFFFF"), 16);
                var pc = new Canvas { Width = 286, Height = 32 };
                pill.Child = pc;
                if (!String.IsNullOrEmpty(s.PeakDay.TopAgentKey)) Place(pc, logoFactory(s.PeakDay.TopAgentKey, 18), 10, 7, 18, 18);
                LabelAt(pc, s.PeakDay.TopAgentName + (!String.IsNullOrEmpty(s.PeakDay.TopModel) ? " · " + s.PeakDay.TopModel : ""), 34, 8, 242, 11.5, Ink, true);
            }
            else LabelAt(lc, "暂无高光日期", 0, 50, 220, 18, Muted, true);
            Grid.SetColumn(left, 0); cards.Children.Add(left);

            var rc = new Canvas { Width = 288, Height = 190 };
            var right = new Border { Background = CardBg, CornerRadius = new CornerRadius(15), Padding = new Thickness(18), Child = rc };
            if (s.HeaviestSession != null)
            {
                LabelAt(rc, "⚡ 最大可识别会话", 0, 0, 220, 14, Blue, true);
                LabelAt(rc, s.HeaviestSession.Day, 0, 32, 260, 24, Ink, true);
                LabelAt(rc, Session.Count(s.HeaviestSession.Tokens) + " Token", 0, 68, 280, 30, Blue, true);
                LabelAt(rc, s.HeaviestSession.Requests.ToString("N0", Invariant) + " 条记录 · 已匿名保护会话 ID", 0, 112, 280, 12, Muted);
                var pill = RectBox(rc, 0, 152, 286, 32, MakeBrush("A8FFFFFF"), 16);
                var pc = new Canvas { Width = 286, Height = 32 };
                pill.Child = pc;
                Place(pc, logoFactory(s.HeaviestSession.App, 18), 10, 7, 18, 18);
                LabelAt(pc, s.HeaviestSession.AgentName + (!String.IsNullOrEmpty(s.HeaviestSession.Model) ? " · " + s.HeaviestSession.Model : ""), 34, 8, 242, 11.5, Ink, true);
            }
            else
            {
                LabelAt(rc, "📊 日均输出基准", 0, 0, 220, 14, Blue, true);
                LabelAt(rc, "历史汇总", 0, 32, 260, 24, Muted, true);
                LabelAt(rc, Session.Count(s.AvgActiveDayTokens) + " / 天", 0, 68, 280, 30, Blue, true);
                string desc = s.PeakDay != null && s.AvgActiveDayTokens > 0
                    ? "峰值日是活跃日均值的 " + ((double)s.PeakDay.Tokens / s.AvgActiveDayTokens).ToString("0.0", Invariant) + " 倍"
                    : "早期汇总记录不包含独立会话 ID";
                LabelAt(rc, desc, 0, 112, 280, 12, Muted);
            }
            Grid.SetColumn(right, 2); cards.Children.Add(right);
            stack.Children.Add(cards);

            var wb = new Border { Background = CardBg, CornerRadius = new CornerRadius(15), Padding = new Thickness(18) };
            var wc = new Canvas { Width = 626, Height = 282 };
            wb.Child = wc;
            LabelAt(wc, "星期节奏分布（周一 – 周日）", 0, 0, 240, 14, Ink, true);
            if (s.BusiestWeekday >= 0)
            {
                var pk = RectBox(wc, 228, 0, 76, 21, MakeBrush("181157D1"), 10.5);
                pk.Child = new TextBlock { Text = "周" + Weekdays[s.BusiestWeekday] + "最拼", FontSize = 11, Foreground = Blue, FontWeight = FontWeights.SemiBold, HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center };
            }
            LabelAt(wc, "周末占比 " + (s.WeekendShare * 100).ToString("0.0", Invariant) + "%", 460, 2, 166, 12, Muted, false, TextAlignment.Right);

            long maxW = Math.Max(1, s.WeekdayTokens.Max());
            double slot = 626.0 / 7.0;
            for (int i = 0; i < 7; i++)
            {
                long v = s.WeekdayTokens[i];
                bool isPeak = s.BusiestWeekday == i;
                bool isWeekend = i >= 5;
                double x = i * slot + 12;
                double w = slot - 24;
                double h = v == 0 ? 5 : Math.Max(8, (double)v / maxW * 138);
                LabelAt(wc, v > 0 ? Session.Count(v) : "—", x - 12, 188 - h - 20, w + 24, 10.5, isPeak ? Blue : Muted, isPeak, TextAlignment.Center);
                RectBox(wc, x, 188 - h, w, h, v == 0 ? MakeBrush("24586579") : isPeak ? Blue : isWeekend ? MakeBrush("C7599EF5") : MakeBrush("731157D1"), 6);
                LabelAt(wc, "周" + Weekdays[i], x - 8, 194, w + 16, 12, isPeak ? Blue : Muted, isPeak, TextAlignment.Center);
            }
            StatTile(wc, 0, 228, 200, 52, "日均活跃用量", Session.Count(s.AvgActiveDayTokens) + " Token", "");
            int wk = (int)Math.Round((1 - s.WeekendShare) * 100);
            int we = (int)Math.Round(s.WeekendShare * 100);
            StatTile(wc, 213, 228, 200, 52, "工作日 vs 周末", wk + "% / " + we + "%", "");
            StatTile(wc, 426, 228, 200, 52, "峰值月份", s.PeakMonth > 0 ? s.PeakMonth + " 月" : "—", "");
            stack.Children.Add(wb);
            return stack;
        }

        FrameworkElement BuildPage3Partners(AnnualSummary s)
        {
            var stack = new StackPanel();
            stack.Children.Add(PageHeading("03 · 年度主力搭档与进化史", "共协作 " + s.ActiveAgentCount + " 款智能体、" + s.ActiveModelCount + " 个模型"));

            var cards = new Grid { Margin = new Thickness(0, 0, 0, 14) };
            cards.ColumnDefinitions.Add(new ColumnDefinition());
            cards.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(14) });
            cards.ColumnDefinitions.Add(new ColumnDefinition());

            var ac = new Canvas { Width = 288, Height = 230 };
            var aBox = new Border { Background = CardBg, CornerRadius = new CornerRadius(15), Padding = new Thickness(18), Child = ac };
            LabelAt(ac, "本命智能体 Top 4", 0, 0, 220, 14, Ink, true);
            for (int i = 0; i < s.TopAgents.Count; i++)
            {
                var a = s.TopAgents[i];
                double y = 36 + i * 48;
                LabelAt(ac, "#" + (i + 1), 0, y, 22, 11.5, i == 0 ? Blue : Muted, true);
                Place(ac, logoFactory(a.Key, 18), 24, y, 18, 18);
                LabelAt(ac, a.Name, 48, y, 124, 12.5, Ink, i == 0);
                LabelAt(ac, Session.Count(a.Tokens), 176, y, 62, 11.5, Ink, true, TextAlignment.Right);
                LabelAt(ac, (a.Share * 100).ToString("0.0", Invariant) + "%", 242, y, 44, 11, Muted, false, TextAlignment.Right);
                RectBox(ac, 0, y + 24, 286, 6, MakeBrush("171157D1"), 3);
                RectBox(ac, 0, y + 24, Math.Max(4, 286 * a.Share), 6, i == 0 ? Blue : MakeBrush("6E1157D1"), 3);
            }
            if (s.TopAgents.Count == 0) LabelAt(ac, "暂无智能体记录", 0, 42, 220, 12, Muted);
            Grid.SetColumn(aBox, 0); cards.Children.Add(aBox);

            var mc = new Canvas { Width = 288, Height = 230 };
            var mBox = new Border { Background = CardBg, CornerRadius = new CornerRadius(15), Padding = new Thickness(18), Child = mc };
            LabelAt(mc, "年度主力模型 Top 4", 0, 0, 220, 14, Ink, true);
            for (int i = 0; i < s.TopModels.Count; i++)
            {
                var m = s.TopModels[i];
                double y = 36 + i * 48;
                LabelAt(mc, "#" + (i + 1), 0, y, 22, 11.5, i == 0 ? Blue : Muted, true);
                var nt = LabelAt(mc, m.Name, 24, y, 148, 11.5, Ink, i == 0);
                nt.FontFamily = new FontFamily("Consolas, Microsoft YaHei UI");
                nt.ToolTip = m.Name;
                LabelAt(mc, Session.Count(m.Tokens), 176, y, 62, 11.5, Ink, true, TextAlignment.Right);
                LabelAt(mc, (m.Share * 100).ToString("0.0", Invariant) + "%", 242, y, 44, 11, Muted, false, TextAlignment.Right);
                RectBox(mc, 0, y + 24, 286, 6, MakeBrush("171157D1"), 3);
                RectBox(mc, 0, y + 24, Math.Max(4, 286 * m.Share), 6, i == 0 ? Blue : MakeBrush("6E1157D1"), 3);
            }
            if (s.TopModels.Count == 0) LabelAt(mc, "暂无模型记录", 0, 42, 220, 12, Muted);
            Grid.SetColumn(mBox, 2); cards.Children.Add(mBox);
            stack.Children.Add(cards);

            var qb = new Border { Background = CardBg, CornerRadius = new CornerRadius(15), Padding = new Thickness(18) };
            var qc = new Canvas { Width = 626, Height = 212 };
            qb.Child = qc;
            LabelAt(qc, "Q1 → Q4 主力工具进化史", 0, 0, 240, 14, Ink, true);
            LabelAt(qc, "每季用量第一的智能体与模型", 418, 2, 208, 11.5, Muted, false, TextAlignment.Right);
            for (int i = 0; i < 4; i++)
            {
                var q = s.Quarters[i];
                var card = new Border
                {
                    Background = q.Tokens > 0 ? MakeBrush("A8FFFFFF") : MakeBrush("4DFFFFFF"),
                    BorderBrush = q.Tokens > 0 ? MakeBrush("2E1157D1") : MakeBrush("14000000"),
                    BorderThickness = new Thickness(1),
                    CornerRadius = new CornerRadius(12)
                };
                var cc = new Canvas { Width = 144, Height = 166 };
                card.Child = cc;
                Place(qc, card, i * 160, 38, 146, 168);
                LabelAt(cc, "Q" + q.Quarter, 12, 12, 48, 14, q.Tokens > 0 ? Blue : Muted, true);
                if (q.Tokens > 0)
                {
                    LabelAt(cc, q.ActiveDays + "天", 78, 14, 54, 11, Muted, false, TextAlignment.Right);
                    if (!String.IsNullOrEmpty(q.TopAgentKey)) Place(cc, logoFactory(q.TopAgentKey, 22), 12, 46, 22, 22);
                    LabelAt(cc, q.TopAgentName, 40, 47, 94, 12.5, Ink, true);
                    Place(cc, new TextBlock
                    {
                        Text = String.IsNullOrEmpty(q.TopModel) ? "—" : q.TopModel,
                        FontFamily = new FontFamily("Consolas, Microsoft YaHei UI"),
                        FontSize = 10.5,
                        Foreground = Muted,
                        TextWrapping = TextWrapping.Wrap
                    }, 12, 78, 120, 46);
                    LabelAt(cc, Session.Count(q.Tokens) + " Token", 12, 136, 120, 12, Blue, true);
                }
                else LabelAt(cc, "本季暂无记录", 12, 74, 120, 11.5, Muted, false, TextAlignment.Center);
            }
            stack.Children.Add(qb);
            return stack;
        }

        FrameworkElement BuildPage4Landscape(AnnualSummary s)
        {
            var stack = new StackPanel();
            stack.Children.Add(PageHeading("04 · 效率红利与项目版图", "统计范围：" + s.ScopeLabel + " · 缓存收益仅覆盖可核验口径"));

            var cb = new Border { Background = CardBg, CornerRadius = new CornerRadius(15), Padding = new Thickness(18), Margin = new Thickness(0, 0, 0, 14) };
            var cc = new Canvas { Width = 626, Height = 152 };
            cb.Child = cc;
            LabelAt(cc, "缓存成绩单", 0, 0, 180, 14, Ink, true);
            LabelAt(cc, "可验证覆盖率  " + CoverageText(s.Cache.Coverage), 390, 2, 236, 11.5, Muted, false, TextAlignment.Right);

            string hitText = s.CacheHitRate.HasValue ? (s.CacheHitRate.Value * 100).ToString("0.0", Invariant) + "%" : "—";
            double? delta = s.Cache.Delta;
            string deltaText = delta.HasValue ? ((delta.Value < 0 ? "−" : delta.Value > 0 ? "+" : "") + Session.Money(Math.Abs(delta.Value), true)) : "—";
            Brush deltaBrush = !delta.HasValue ? Muted : (delta.Value < 0 ? Brushes.Firebrick : Blue);

            StatTile(cc, 0, 36, 200, 78, "全年缓存命中率", hitText, "读取 " + Session.Count(s.Cache.Reads));
            StatTile(cc, 213, 36, 200, 78, "可验证缓存价格差", deltaText, delta.HasValue ? "按当前单价估算" : "无覆盖时显示 —", deltaBrush);
            StatTile(cc, 426, 36, 200, 78, "缓存写入量", Session.Count(s.Cache.Writes), "计入 " + Session.Count(s.Cache.PricedWrites));
            LabelAt(cc, "口径说明：与「缓存价格差估算」一致，仅对可追溯本机记录且具备明确缓存单价的部分估值；负值表示缓存价高于普通输入价。", 0, 128, 626, 11, Muted);
            stack.Children.Add(cb);

            var cards = new Grid();
            cards.ColumnDefinitions.Add(new ColumnDefinition());
            cards.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(14) });
            cards.ColumnDefinitions.Add(new ColumnDefinition());

            var pc = new Canvas { Width = 288, Height = 252 };
            var pBox = new Border { Background = CardBg, CornerRadius = new CornerRadius(15), Padding = new Thickness(18), Child = pc };
            LabelAt(pc, "深耕项目 Top 3", 0, 0, 160, 14, Ink, true);
            LabelAt(pc, s.ProjectCount + " 个 · Git " + s.GitProjectCount, 170, 2, 116, 11.5, Muted, false, TextAlignment.Right);
            for (int i = 0; i < s.TopProjects.Count; i++)
            {
                var proj = s.TopProjects[i];
                double y = 42 + i * 54;
                LabelAt(pc, proj.Kind == "git" ? "◆" : "◇", 0, y, 16, 11.5, Blue, true);
                LabelAt(pc, proj.DisplayName, 20, y, 188, 13, Ink, i == 0);
                LabelAt(pc, Session.Count(proj.Tokens), 210, y, 76, 12, Ink, true, TextAlignment.Right);
                RectBox(pc, 0, y + 26, 286, 6, MakeBrush("171157D1"), 3);
                RectBox(pc, 0, y + 26, Math.Max(4, 286 * proj.Share), 6, i == 0 ? Blue : MakeBrush("731157D1"), 3);
            }
            if (s.TopProjects.Count == 0) LabelAt(pc, "暂无已归类项目记录", 0, 48, 260, 12, Muted);
            RectBox(pc, 0, 212, 286, 1, Track, 0);
            LabelAt(pc, "已归类占比", 0, 224, 120, 11.5, Muted);
            LabelAt(pc, s.IsEmpty ? "—" : (s.AssignedShare * 100).ToString("0.0", Invariant) + "%", 170, 224, 116, 12, Ink, true, TextAlignment.Right);
            Grid.SetColumn(pBox, 0); cards.Children.Add(pBox);

            var rc = new Canvas { Width = 288, Height = 252 };
            var rBox = new Border { Background = CardBg, CornerRadius = new CornerRadius(15), Padding = new Thickness(18), Child = rc };
            LabelAt(rc, (s.HasRemoteData ? "来源分布（" : "来源概览（") + s.ScopeLabel + "）", 0, 0, 286, 14, Ink, true);
            if (s.HasRemoteData)
            {
                int lPct = s.IsEmpty ? 0 : (int)Math.Round((double)s.LocalTokens / s.Total.Tokens * 100);
                int rPct = s.IsEmpty ? 0 : (int)Math.Round((double)s.RemoteTokens / s.Total.Tokens * 100);
                StatTile(rc, 0, 38, 138, 72, "本机", Session.Count(s.LocalTokens), lPct + "%");
                StatTile(rc, 148, 38, 138, 72, "远程", Session.Count(s.RemoteTokens), rPct + "%");
                for (int i = 0; i < s.TopSources.Count; i++)
                {
                    var src = s.TopSources[i];
                    double y = 132 + i * 36;
                    LabelAt(rc, src.DisplayName, 0, y, 166, 13, Ink, i == 0);
                    LabelAt(rc, Session.Count(src.Tokens), 170, y, 74, 12, Ink, true, TextAlignment.Right);
                    LabelAt(rc, (src.Share * 100).ToString("0", Invariant) + "%", 248, y, 38, 11.5, Muted, false, TextAlignment.Right);
                }
            }
            else
            {
                Place(rc, new TextBlock
                {
                    Text = "当前范围用量均在本机离线采集完成，原始对话与项目路径始终留在你的设备中。",
                    FontSize = 12.5,
                    Foreground = Muted,
                    TextWrapping = TextWrapping.Wrap,
                    LineHeight = 20
                }, 0, 42, 286, 68);
                StatTile(rc, 0, 132, 286, 54, "已归类项目 Token", Session.Count(s.AssignedTokens), "");
                StatTile(rc, 0, 196, 286, 54, "未归类 / 历史汇总", Session.Count(s.UnassignedTokens), "");
            }
            Grid.SetColumn(rBox, 2); cards.Children.Add(rBox);
            stack.Children.Add(cards);
            return stack;
        }

        FrameworkElement BuildPage5Share(AnnualSummary s)
        {
            var export = Session.BuildExportModel();
            var grid = new Grid();
            grid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(368) });
            grid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(14) });
            grid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });

            // Left: Poster Preview strictly consuming AnnualExportModel
            var leftCard = new Border { Background = CardBg, CornerRadius = new CornerRadius(15), Padding = new Thickness(16), Height = 548 };
            var lStack = new StackPanel { VerticalAlignment = VerticalAlignment.Center };
            var poster = Dashboard.BuildAnnualPosterElement(export, logoFactory);
            poster.LayoutTransform = new ScaleTransform(0.7, 0.7);
            lStack.Children.Add(new Border { Width = 336, Height = 420, CornerRadius = new CornerRadius(14), ClipToBounds = true, Child = poster, HorizontalAlignment = HorizontalAlignment.Center });
            lStack.Children.Add(new TextBlock { Text = "导出分辨率 960 × 1200 px（2× 高清 PNG）· 预览与导出同源脱敏", FontSize = 10, Foreground = Muted, TextAlignment = TextAlignment.Center, Margin = new Thickness(0, 10, 0, 0) });
            leftCard.Child = lStack;
            Grid.SetColumn(leftCard, 0); grid.Children.Add(leftCard);

            // Right: Persona + Options + Actions
            var rightCard = new Border { Background = CardBg, CornerRadius = new CornerRadius(15), Padding = new Thickness(18), Height = 548 };
            var rc = new Canvas { Width = 244, Height = 512 };
            rightCard.Child = rc;
            LabelAt(rc, "05 · 年度称号与分享纪念卡", 0, 0, 244, 11.5, Blue, true);
            LabelAt(rc, export.PersonaTitle, 0, 24, 244, 28, Blue, true);
            Place(rc, new TextBlock { Text = export.PersonaSubtitle, FontSize = 12.5, Foreground = Muted, TextWrapping = TextWrapping.Wrap, LineHeight = 19 }, 0, 68, 244, 42);

            double bx = 0;
            foreach (var b in export.Badges)
            {
                double bw = Math.Min(118, b.Length * 11 + 18);
                if (bx + bw > 244) break;
                var pill = RectBox(rc, bx, 116, bw, 22, MakeBrush("1A1157D1"), 11);
                pill.Child = new TextBlock { Text = b, Foreground = Blue, FontSize = 10, FontWeight = FontWeights.SemiBold, HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center };
                bx += bw + 6;
            }

            RectBox(rc, 0, 156, 244, 1, Track, 0);
            LabelAt(rc, "导出隐私设置", 0, 174, 200, 14, Ink, true);
            void Opt(string label, double y, bool val, Action<bool> set)
            {
                var cb = Place(rc, new CheckBox { Content = label, IsChecked = val, Foreground = Ink, FontSize = 13 }, 0, y, 244, 24);
                cb.Click += (sender, e) => { set(cb.IsChecked == true); Session.Feedback = ""; RenderContent(); };
            }
            Opt("匿名化项目名称", 206, Session.AnonProjects, v => Session.AnonProjects = v);
            Opt("匿名化远程来源名称", 238, Session.AnonSources, v => Session.AnonSources = v);
            Opt("显示 API 等价估值", 270, Session.IncludeCost, v => Session.IncludeCost = v);
            Place(rc, new TextBlock { Text = "未知智能体与私有模型自动归类，路径、网址、哈希与主机名始终过滤。", FontSize = 10.5, Foreground = Muted, TextWrapping = TextWrapping.Wrap }, 0, 304, 244, 38);

            var saveBtn = PillBtn("保存纪念图 PNG", () => SavePoster(export), true, 244, 38);
            Canvas.SetLeft(saveBtn, 0); Canvas.SetTop(saveBtn, 396); rc.Children.Add(saveBtn);
            var copyImgBtn = PillBtn("复制图片", () => CopyPoster(export), false, 118, 32);
            Canvas.SetLeft(copyImgBtn, 0); Canvas.SetTop(copyImgBtn, 444); rc.Children.Add(copyImgBtn);
            var copyMdBtn = PillBtn("复制 Markdown", () => CopyMarkdown(export), false, 118, 32);
            Canvas.SetLeft(copyMdBtn, 126); Canvas.SetTop(copyMdBtn, 444); rc.Children.Add(copyMdBtn);
            if (export.IsEmpty)
            {
                saveBtn.IsEnabled = copyImgBtn.IsEnabled = copyMdBtn.IsEnabled = false;
                saveBtn.Opacity = copyImgBtn.Opacity = copyMdBtn.Opacity = 0.45;
            }
            string fb = export.IsEmpty ? "2026 年暂无可导出用量" : (String.IsNullOrEmpty(Session.Feedback) ? "数据 100% 本地生成，打开期间快照已冻结" : Session.Feedback);
            LabelAt(rc, fb, 0, 488, 244, 11, Session.Feedback.Contains("失败") ? Brushes.Firebrick : Muted, false, TextAlignment.Center);

            Grid.SetColumn(rightCard, 2); grid.Children.Add(rightCard);
            return grid;
        }

        static FrameworkElement PageHeading(string eyebrow, string sub)
        {
            var sp = new StackPanel { Margin = new Thickness(4, 0, 0, 12) };
            sp.Children.Add(new TextBlock { Text = eyebrow, FontSize = 11.5, FontWeight = FontWeights.SemiBold, Foreground = Blue });
            sp.Children.Add(new TextBlock { Text = sub, FontSize = 12.5, Foreground = Muted, Margin = new Thickness(0, 2, 0, 0) });
            return sp;
        }

        void SavePoster(AnnualExportModel export)
        {
            if (export.IsEmpty || !EnsureActive()) return;
            var bmp = Dashboard.RenderAnnualPosterBitmap(export, logoFactory);
            if (bmp == null) { Session.Feedback = "生成图片失败，请重试"; RenderContent(); return; }
            Session.ModalOpen = true;
            try
            {
                var dlg = new Microsoft.Win32.SaveFileDialog
                {
                    Filter = "PNG 图片 (*.png)|*.png",
                    FileName = "TokenBar-" + export.Year + "-Annual-Summary.png"
                };
                if (dlg.ShowDialog(this) == true)
                {
                    if (!EnsureActive()) return;
                    Dashboard.AtomicWritePng(dlg.FileName, bmp);
                    Session.Feedback = "已保存纪念图";
                }
            }
            catch (Exception)
            {
                Session.Feedback = "保存失败，请检查目录权限";
            }
            finally
            {
                Session.ModalOpen = false;
                if (IsVisible) RenderContent();
            }
        }

        void CopyPoster(AnnualExportModel export)
        {
            if (export.IsEmpty || !EnsureActive()) return;
            var bmp = Dashboard.RenderAnnualPosterBitmap(export, logoFactory);
            if (bmp == null) { Session.Feedback = "生成图片失败，请重试"; RenderContent(); return; }
            try
            {
                System.Windows.Clipboard.SetImage(bmp);
                Session.Feedback = "已复制高清图片";
            }
            catch (ExternalException) { Session.Feedback = "复制失败，请重试"; }
            RenderContent();
        }

        void CopyMarkdown(AnnualExportModel export)
        {
            if (export.IsEmpty || !EnsureActive()) return;
            try
            {
                System.Windows.Clipboard.SetText(export.Markdown());
                Session.Feedback = "已复制 Markdown";
            }
            catch (ExternalException) { Session.Feedback = "复制失败，请重试"; }
            RenderContent();
        }
    }
}
