using System;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;

namespace TokenBar
{
    sealed partial class Dashboard
    {
        UsageDigest shareReport;
        bool anonymousProjects, anonymousSources, includeCost;

        void OpenReport(ReportPeriod period = ReportPeriod.ThisWeek)
        {
            if (page != "report")
            {
                anonymousProjects = anonymousSources = true;
                includeCost = false;
            }
            shareReport = new UsageDigest(period, data, String.IsNullOrEmpty(lastZone) ? prefs.zone : lastZone,
                                          source, Included, custom, prefs.projectAliases);
            page = "report";
            Render();
        }

        void ReportPreview()
        {
            var p = canvas;
            TextAt(p, "生成报告", 20, 16, 160, 17, Ink, true);
            Chip(p, "返回看板", 462, 14, 82, () => { page = "main"; Render(); });
            TextAt(p, "统计周期", 20, 61, 82, 13, Ink, true);
            Segments(p, 110, 57, 436, new[] { "本周", "上周", "本月", "上月" }, (int)shareReport.Period,
                     index => OpenReport((ReportPeriod)index));
            TextAt(p, "按当前来源和设置中启用的智能体统计，周一开始。", 20, 92, 524, 12, Muted);
            void Option(string label, double x, bool value, Action<bool> set)
            {
                var check = Put(p, new CheckBox { Content = label, IsChecked = value, Foreground = Ink, FontSize = 13 },
                                x, 127, 156, 24);
                check.Click += (s, e) => { set(check.IsChecked == true); Render(); };
            }
            Option("匿名化项目", 20, anonymousProjects, value => anonymousProjects = value);
            Option("匿名化来源", 210, anonymousSources, value => anonymousSources = value);
            Option("包含美元估值", 395, includeCost, value => includeCost = value);
            TextAt(p, "Markdown 预览", 20, 164, 156, 14, Ink, true);
            if (!anonymousProjects || !anonymousSources)
                TextAt(p, "请核对名称，敏感格式仍会匿名显示", 190, 166, 354, 12, Muted, false, TextAlignment.Right);

            string markdown = shareReport.Markdown(anonymousProjects, anonymousSources, includeCost);
            var box = Box(p, 18, 194, 528, 414, Soft, 12);
            box.Child = new ScrollViewer
            {
                Padding = new Thickness(14), VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
                HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled,
                Content = new TextBlock
                {
                    Text = markdown, FontFamily = new FontFamily("Consolas, Microsoft YaHei UI"),
                    FontSize = 13, LineHeight = 20, TextWrapping = TextWrapping.Wrap, Foreground = Ink
                }
            };
            var feedback = TextAt(p, shareReport.IsEmpty ? "该时段暂无用量" : "", 20, 636, 345, 12, Muted);
            var copy = Chip(p, "复制 Markdown", 404, 628, 140, () =>
            {
                try
                {
                    Clipboard.SetText(markdown);
                    feedback.Text = "已复制";
                }
                catch (ExternalException) { feedback.Text = "复制失败，请重试"; }
            }, true, 32);
            copy.IsEnabled = !shareReport.IsEmpty;
            if (!copy.IsEnabled) copy.Opacity = 0.45;
        }
    }
}
