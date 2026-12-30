using System;
using System.Globalization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;

namespace TokenBar
{
    sealed partial class Dashboard
    {
        static string CoverageText(double? coverage)
        {
            if (!coverage.HasValue) return "—";
            double ratio = coverage.Value;
            if (ratio > 0 && ratio < 0.001) return "<0.1%";
            if (ratio > 0.999 && ratio < 1) return ">99.9%";
            return (ratio * 100).ToString("0.0", CultureInfo.InvariantCulture) + "%";
        }

        void CacheBreakdown(CacheMetrics metrics)
        {
            var table = new Canvas { Width = 528, Height = 212 };
            Box(canvas, 18, 422, 528, 212, Soft, 12).Child = table;
            void Amount(double? value, double x, double y, double width, bool header = false)
            {
                double delta = value.GetValueOrDefault();
                string sign = delta < 0 ? "−" : delta > 0 ? "+" : "";
                string text = value.HasValue ? sign + Money(Math.Abs(delta), true) : "—";
                Brush color = !value.HasValue ? Muted : delta < 0 ? Brushes.Firebrick : Blue;
                TextAt(table, text, x, y, width, header ? 14 : 13, color, header,
                       header ? TextAlignment.Left : TextAlignment.Right).ToolTip = text;
            }
            TextAt(table, "缓存价格差估算", 14, 12, 110, 14, Ink, true);
            Amount(metrics.Delta, 130, 12, 204, true);
            TextAt(table, "可验证覆盖率  " + CoverageText(metrics.Coverage), 335, 14, 179, 12, Ink, false,
                   TextAlignment.Right).ToolTip = "计入估算的缓存读写 Token 占全部缓存读写 Token 的比例";
            TextAt(table, "分项", 14, 48, 90, 11, Muted);
            TextAt(table, "全部 Token", 108, 48, 106, 11, Muted, false, TextAlignment.Right);
            TextAt(table, "计入 Token", 226, 48, 106, 11, Muted, false, TextAlignment.Right);
            TextAt(table, "估算差额", 344, 48, 170, 11, Muted, false, TextAlignment.Right);
            void Row(string label, double y, long tokens, long priced, double delta)
            {
                TextAt(table, label, 14, y, 90, 13, Ink);
                TextAt(table, Count(tokens), 108, y, 106, 13, Ink, false, TextAlignment.Right).ToolTip = tokens.ToString("N0");
                TextAt(table, Count(priced), 226, y, 106, 13, Ink, false, TextAlignment.Right).ToolTip = priced.ToString("N0");
                Amount(priced > 0 ? (double?)delta : null, 344, y, 170);
            }
            Row("缓存读取", 72, metrics.Reads, metrics.PricedReads, metrics.ReadDelta);
            Row("缓存写入", 100, metrics.Writes, metrics.PricedWrites, metrics.WriteDelta);
            Box(table, 14, 132, 500, 1, Track, 0);
            string excluded = "未计入 Token      口径未验证 " + Count(metrics.Unverified)
                            + "      统一价 " + Count(metrics.Fallback) + "      缺价 " + Count(metrics.Missing);
            TextAt(table, excluded, 14, 147, 500, 12, Muted).ToolTip =
                $"口径未验证 {metrics.Unverified:N0} · 统一价 {metrics.Fallback:N0} · 缺价 {metrics.Missing:N0}";
            TextAt(table, "按普通输入价与缓存价之差估算。负值表示缓存价更高，金额仅覆盖可验证部分。",
                   14, 177, 500, 11, Muted);
        }
    }
}
