using System;
using System.IO;
using System.Linq;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace TokenBar
{
    sealed partial class Dashboard
    {
        void DrawAnnualBanner(Canvas p)
        {
            var teaser = annualTeaser;
            if (teaser == null) return;

            var bg = new LinearGradientBrush(
                Color.FromArgb(232, 222, 237, 255),
                Color.FromArgb(224, 240, 247, 255),
                20
            );
            var banner = new Border
            {
                Background = bg,
                BorderBrush = ColorOf("551157D1"),
                BorderThickness = new Thickness(1),
                CornerRadius = new CornerRadius(12),
                Cursor = Cursors.Hand
            };
            var inner = new Canvas { Width = 526, Height = 46 };
            banner.Child = inner;
            Put(p, banner, 17, 100, 528, 48);

            var iconBox = Box(inner, 10, 8, 30, 30, new LinearGradientBrush(Color.FromRgb(61, 143, 250), Color.FromRgb(14, 85, 205), 45), 8.5);
            iconBox.Child = new TextBlock
            {
                Text = "✦",
                Foreground = White,
                FontSize = 14,
                FontWeight = FontWeights.Bold,
                HorizontalAlignment = HorizontalAlignment.Center,
                VerticalAlignment = VerticalAlignment.Center
            };

            TextAt(inner, "2026 年度 AI 用量总结", 50, 5, 168, 13, ColorOf("0F244D"), true);
            var tag = Box(inner, 218, 7, 56, 16, ColorOf("1C1157D1"), 8);
            tag.Child = new TextBlock
            {
                Text = teaser.Window.IsFinal ? "完整年度" : "限时开放",
                Foreground = Blue,
                FontSize = 9.5,
                FontWeight = FontWeights.SemiBold,
                HorizontalAlignment = HorizontalAlignment.Center,
                VerticalAlignment = VerticalAlignment.Center
            };

            string metric = teaser.Tokens > 0 ? "已累计 " + Count(teaser.Tokens) + " Token" : teaser.Window.TeaserExpiry;
            string sub = teaser.ScopeLabel != "全部来源" ? metric + " · " + teaser.ScopeLabel : metric;
            TextAt(inner, sub, 50, 24, 360, 11, ColorOf("384F75"));

            var cta = Box(inner, 424, 11, 90, 24, new LinearGradientBrush(Color.FromRgb(82, 171, 255), Color.FromRgb(20, 94, 240), 0), 12);
            cta.Child = new TextBlock
            {
                Text = "查看回顾 →",
                Foreground = White,
                FontSize = 11.5,
                FontWeight = FontWeights.SemiBold,
                HorizontalAlignment = HorizontalAlignment.Center,
                VerticalAlignment = VerticalAlignment.Center
            };

            banner.MouseLeftButtonUp += (s, e) => { e.Handled = true; OpenAnnualSummaryWindow(); };
            banner.MouseEnter += (s, e) => { banner.BorderBrush = Blue; };
            banner.MouseLeave += (s, e) => { banner.BorderBrush = ColorOf("551157D1"); };
        }

        void DrawAnnualExpandedChip(Canvas p)
        {
            var pill = new Border
            {
                Background = new LinearGradientBrush(Color.FromRgb(218, 234, 255), Color.FromArgb(232, 255, 255, 255), 25),
                BorderBrush = ColorOf("471157D1"),
                BorderThickness = new Thickness(1),
                CornerRadius = new CornerRadius(11.5),
                Cursor = Cursors.Hand,
                ToolTip = "打开 2026 年度 AI 用量总结（限时开放至 1 月 7 日）"
            };
            pill.Child = new TextBlock
            {
                Text = "✦ 2026 总结",
                Foreground = Blue,
                FontSize = 11,
                FontWeight = FontWeights.SemiBold,
                HorizontalAlignment = HorizontalAlignment.Center,
                VerticalAlignment = VerticalAlignment.Center
            };
            Put(p, pill, 206, 114, 80, 23);
            pill.MouseLeftButtonUp += (s, e) => { e.Handled = true; OpenAnnualSummaryWindow(); };
            pill.MouseEnter += (s, e) => { pill.BorderBrush = Blue; };
            pill.MouseLeave += (s, e) => { pill.BorderBrush = ColorOf("471157D1"); };
        }

        internal static Border BuildAnnualPosterElement(AnnualExportModel export, Func<string, double, FrameworkElement> logoFactory = null)
        {
            var bg = new LinearGradientBrush(Color.FromRgb(237, 245, 255), Color.FromRgb(222, 237, 255), 50);
            var card = new Border { Width = 480, Height = 600, Background = bg };
            var c = new Canvas { Width = 480, Height = 600 };
            card.Child = c;

            FrameworkElement logo = logoFactory != null
                ? logoFactory("TokenBar", 32)
                : new TextBlock { Text = "◈", Foreground = Blue, FontSize = 24, HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center };
            Put(c, logo, 28, 28, 32, 32);
            TextAt(c, "TokenBar", 68, 26, 180, 16, ColorOf("0F244D"), true);
            TextAt(c, export.Year + " 年度 AI 用量纪念卡", 68, 46, 220, 11, ColorOf("405C8A"));
            var stPill = Box(c, 378, 32, 74, 24, ColorOf("1A1157D1"), 12);
            stPill.Child = new TextBlock
            {
                Text = export.StatusBadge,
                Foreground = Blue,
                FontSize = 10.5,
                FontWeight = FontWeights.SemiBold,
                HorizontalAlignment = HorizontalAlignment.Center,
                VerticalAlignment = VerticalAlignment.Center
            };

            var hero = new Border
            {
                Background = new LinearGradientBrush(Color.FromRgb(214, 232, 255), Color.FromArgb(228, 255, 255, 255), 35),
                BorderBrush = ColorOf("EBFFFFFF"),
                BorderThickness = new Thickness(1.2),
                CornerRadius = new CornerRadius(18)
            };
            var hc = new Canvas { Width = 424, Height = 114 };
            hero.Child = hc;
            Put(c, hero, 28, 82, 424, 116);
            TextAt(hc, export.PersonaTitle, 18, 16, 388, 28, Blue, true);
            TextAt(hc, export.PersonaSubtitle, 18, 56, 388, 12.5, ColorOf("40577A"));
            double bx = 18;
            foreach (var b in export.Badges)
            {
                double bw = Math.Min(132, b.Length * 11 + 18);
                var bp = Box(hc, bx, 82, bw, 22, ColorOf("CCFFFFFF"), 11);
                bp.Child = new TextBlock
                {
                    Text = b,
                    Foreground = Blue,
                    FontSize = 10,
                    FontWeight = FontWeights.SemiBold,
                    HorizontalAlignment = HorizontalAlignment.Center,
                    VerticalAlignment = VerticalAlignment.Center
                };
                bx += bw + 6;
            }

            TextAt(c, "年度总用量 · " + export.ScopeLabel, 28, 218, 260, 11.5, ColorOf("4F668A"));
            TextAt(c, export.ShortTokensText + " Token", 28, 236, 290, 36, Blue, true);
            if (export.CostText != null)
            {
                TextAt(c, "API 等价估值", 322, 224, 130, 10.5, ColorOf("4F668A"), false, TextAlignment.Right);
                TextAt(c, export.CostText, 322, 242, 130, 19, ColorOf("142952"), true, TextAlignment.Right);
            }

            void PosterStat(double x, string label, string value)
            {
                var tile = Box(c, x, 296, 98, 54, ColorOf("B8FFFFFF"), 10);
                var tc = new Canvas { Width = 98, Height = 54 };
                tile.Child = tc;
                TextAt(tc, label, 9, 7, 80, 9.5, ColorOf("576B8F"));
                TextAt(tc, value, 9, 25, 80, 14.5, ColorOf("142952"), true);
            }
            PosterStat(28, "活跃天数", export.ActiveDays + " 天");
            PosterStat(136, "最长连击", export.LongestStreak + " 天");
            PosterStat(244, "缓存命中", export.CacheHitText);
            PosterStat(352, "协作智能体", export.ActiveAgentCount + " 款");

            TextAt(c, export.Year + " 月度能量曲线", 28, 368, 220, 10.5, ColorOf("4F668A"), true);
            long[] months = export.MonthlyTokens ?? new long[12];
            long maxM = Math.Max(1, months.Length > 0 ? months.Max() : 1);
            double mSlot = 424.0 / 12.0;
            for (int i = 0; i < 12; i++)
            {
                long v = i < months.Length ? months[i] : 0;
                bool isPeak = export.PeakMonth == i + 1;
                double h = v == 0 ? 4 : Math.Max(7, (double)v / maxM * 50);
                Box(c, 28 + i * mSlot + 3, 442 - h, mSlot - 6, h, v == 0 ? ColorOf("1A1157D1") : isPeak ? Blue : ColorOf("731157D1"), 3);
            }

            var sumCard = Box(c, 28, 456, 424, 104, ColorOf("B0FFFFFF"), 14);
            var sc = new Canvas { Width = 424, Height = 104 };
            sumCard.Child = sc;
            double ry = 10;
            void PosterRow(string k, string v)
            {
                if (ry > 82) return;
                TextAt(sc, k, 14, ry, 100, 11, ColorOf("576B8F"));
                TextAt(sc, v, 120, ry, 290, 11.5, ColorOf("142952"), true, TextAlignment.Right);
                ry += 22;
            }
            if (export.TopAgents.Count > 0) PosterRow("主力智能体", String.Join(" · ", export.TopAgents.Take(2).Select(a => a.Label)));
            if (export.Projects.Count > 0) PosterRow("核心项目", String.Join(" · ", export.Projects.Take(2).Select(pr => pr.Label)));
            if (export.ShowSourcesSection && export.Sources.Count > 0) PosterRow("主力来源", export.Sources[0].Label);
            if (!String.IsNullOrEmpty(export.PeakDayLine)) PosterRow("峰值日期", export.PeakDayLine);

            TextAt(c, export.CoverageText, 28, 570, 260, 10, ColorOf("596E8F"));
            TextAt(c, "本地生成 · 隐私安全", 290, 570, 162, 10, ColorOf("596E8F"), false, TextAlignment.Right);
            return card;
        }

        internal static BitmapSource RenderAnnualPosterBitmap(AnnualExportModel export, Func<string, double, FrameworkElement> logoFactory = null)
        {
            if (export == null) return null;
            var element = BuildAnnualPosterElement(export, logoFactory);
            element.Measure(new Size(480, 600));
            element.Arrange(new Rect(0, 0, 480, 600));
            element.UpdateLayout();
            var bmp = new RenderTargetBitmap(960, 1200, 192, 192, PixelFormats.Pbgra32);
            bmp.Render(element);
            bmp.Freeze();
            return bmp;
        }

        internal static void AtomicWritePng(string targetPath, BitmapSource bmp)
        {
            string fullPath = Path.GetFullPath(targetPath);
            string dir = Path.GetDirectoryName(fullPath);
            if (!String.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
            string tempPath = Path.Combine(dir ?? ".", ".tokenbar-" + Guid.NewGuid().ToString("N") + ".tmp");
            try
            {
                var enc = new PngBitmapEncoder();
                enc.Frames.Add(BitmapFrame.Create(bmp));
                using (var fs = new FileStream(tempPath, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                {
                    enc.Save(fs);
                    fs.Flush(true);
                }
                if (File.Exists(fullPath)) File.Replace(tempPath, fullPath, null);
                else File.Move(tempPath, fullPath);
            }
            catch
            {
                try { if (File.Exists(tempPath)) File.Delete(tempPath); }
                catch (IOException) { }
                catch (UnauthorizedAccessException) { }
                throw;
            }
        }
    }
}
