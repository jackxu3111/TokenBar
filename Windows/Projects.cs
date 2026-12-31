using System;
using System.Collections.Generic;
using System.Linq;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Shapes;

namespace TokenBar
{
    sealed partial class Dashboard
    {
        static Canvas PinGlyph(Brush color, bool filled)
        {
            var glyph = new Canvas { Width = 14, Height = 14 };
            var path = new Path
            {
                Width = 14,
                Height = 14,
                Data = Geometry.Parse("F0 M7,1.1 C4.8,1.1 3,2.9 3,5.1 C3,7.9 7,12.9 7,12.9 C7,12.9 11,7.9 11,5.1 C11,2.9 9.2,1.1 7,1.1 Z M7,3.3 C5.9,3.3 5,4.2 5,5.2 C5,6.2 5.9,7.1 7,7.1 C8.1,7.1 9,6.2 9,5.2 C9,4.2 8.1,3.3 7,3.3 Z"),
                Fill = filled ? color : Brushes.Transparent,
                Stroke = color,
                StrokeThickness = filled ? 0 : 1.2,
                StrokeLineJoin = PenLineJoin.Round
            };
            glyph.Children.Add(path);
            return glyph;
        }

        static Canvas FolderGlyph(Brush color)
        {
            var glyph = new Canvas { Width = 14, Height = 14 };
            var path = new Path
            {
                Width = 14,
                Height = 14,
                Data = Geometry.Parse("M1.4,4 C1.4,3.3 1.9,2.8 2.6,2.8 L5,2.8 L6.4,4.2 L11.4,4.2 C12.1,4.2 12.6,4.7 12.6,5.4 L12.6,10.1 C12.6,10.8 12.1,11.3 11.4,11.3 L2.6,11.3 C1.9,11.3 1.4,10.8 1.4,10.1 Z"),
                Fill = Brushes.Transparent,
                Stroke = color,
                StrokeThickness = 1.25,
                StrokeLineJoin = PenLineJoin.Round
            };
            glyph.Children.Add(path);
            return glyph;
        }

        static Border GlyphButton(Canvas parent, Canvas glyph, double x, double y, string tip, Action click)
        {
            var button = Box(parent, x, y, 26, 32, Brushes.Transparent, 6);
            glyph.HorizontalAlignment = HorizontalAlignment.Center;
            glyph.VerticalAlignment = VerticalAlignment.Center;
            button.Child = glyph;
            button.Cursor = Cursors.Hand;
            button.ToolTip = tip;
            System.Windows.Automation.AutomationProperties.SetName(button, tip);
            button.MouseEnter += (s, e) => button.Background = Hover;
            button.MouseLeave += (s, e) => button.Background = Brushes.Transparent;
            button.MouseLeftButtonUp += (s, e) => { e.Handled = true; click(); };
            return button;
        }

        static Border PageChip(Canvas p, string text, double x, double y, double w, Action click, bool enabled = true, double h = 24)
        {
            var b = Chip(p, text, x, y, w, () => { if (enabled) click(); }, false, h);
            if (!enabled) { b.IsEnabled = false; b.Opacity = .38; b.Cursor = Cursors.Arrow; }
            return b;
        }

        FrameworkElement ProjectSectionCaption(string text)
        {
            var block = new Canvas { Width = 505, Height = 24 };
            TextAt(block, text, 4, 4, 400, 11, Muted);
            return block;
        }

        FrameworkElement ProjectRow(string pid, bool pinned)
        {
            var tint = pinned ? ColorOf("0F1157D1") : Brushes.Transparent;
            var row = new Canvas { Width = 505, Height = 46, Background = tint };
            RoundRow(row);
            GlyphButton(row, pinned ? PinGlyph(Blue, true) : PinGlyph(Muted, false), 2, 7,
                pinned ? "取消置顶" : "置顶到顶部", () => { TogglePinProject(pid); Render(); });
            ProjectInfo info = null;
            if (data.projects != null) data.projects.TryGetValue(pid, out info);
            string title = Snapshot.ProjectLabel(pid, data.projects, prefs.projectAliases);
            TextAt(row, title, 32, 4, 338, 13, Ink, true).ToolTip = title;
            string alias;
            if (prefs.projectAliases.TryGetValue(pid, out alias) && !String.IsNullOrEmpty(alias) &&
                info != null && !String.IsNullOrEmpty(info.name) && info.name != alias)
                TextAt(row, "原名：" + info.name, 32, 25, 338, 11, Muted).ToolTip = info.name;
            else
            {
                string code = info != null && !String.IsNullOrEmpty(info.code) ? info.code : pid.Substring(0, Math.Min(4, pid.Length));
                TextAt(row, "短码 · " + code, 32, 25, 338, 11, Muted);
            }
            if (pinned)
            {
                int index = prefs.pinnedProjects.IndexOf(pid);
                PageChip(row, "↑", 374, 11, 26, () => { MovePinnedProject(pid, -1); Render(); }, index > 0);
                PageChip(row, "↓", 402, 11, 26, () => { MovePinnedProject(pid, 1); Render(); }, index >= 0 && index < prefs.pinnedProjects.Count - 1);
            }
            PageChip(row, "改名", 440, 11, 56, () => { editingProjectId = pid; Render(); });
            row.MouseEnter += (s, e) => row.Background = Hover;
            row.MouseLeave += (s, e) => row.Background = tint;
            return row;
        }

        void ProjectsPage()
        {
            var p = canvas;
            var search = Put(p, new TextBox { Padding = new Thickness(7), VerticalContentAlignment = VerticalAlignment.Center }, 19, 55, 523, 30);
            var hint = TextAt(p, "搜索项目名、原名或短码", 29, 61, 300, 12, Muted);
            hint.IsHitTestVisible = false;

            int pinnedCount = prefs.pinnedProjects.Count, aliasCount = prefs.projectAliases.Count;
            TextAt(p, "已置顶 " + pinnedCount + " 个", 22, 97, 120, 12, Ink, true);
            PageChip(p, "清空置顶", 350, 92, 78, () => { ClearPinnedProjects(); Render(); }, pinnedCount > 0);
            PageChip(p, "全部恢复原名", 434, 92, 108, () => { ClearProjectAliases(); editingProjectId = null; Render(); }, aliasCount > 0);

            if (!String.IsNullOrEmpty(editingProjectId))
            {
                string pid = editingProjectId;
                Box(p, 19, 124, 523, 44, Soft, 10);
                var original = TextAt(p, "原名：" + ProjectAutoName(pid), 29, 129, 120, 11, Muted);
                original.ToolTip = original.Text;
                var input = Put(p, new TextBox
                {
                    Padding = new Thickness(5),
                    FontSize = 12,
                    VerticalContentAlignment = VerticalAlignment.Center
                }, 154, 131, 190, 28);
                string existing;
                input.Text = prefs.projectAliases.TryGetValue(pid, out existing) && !String.IsNullOrEmpty(existing)
                    ? existing : ProjectAutoName(pid);
                input.ToolTip = "自定义名称，最多 64 个字符";
                input.KeyDown += (s, e) =>
                {
                    if (e.Key == Key.Enter)
                    {
                        e.Handled = true;
                        SetProjectAlias(pid, input.Text);
                        editingProjectId = null;
                        Render();
                    }
                };
                input.Loaded += (s, e) => { input.Focus(); input.SelectAll(); };
                PageChip(p, "保存", 350, 131, 48, () => { SetProjectAlias(pid, input.Text); editingProjectId = null; Render(); });
                PageChip(p, "恢复原名", 402, 131, 72, () => { SetProjectAlias(pid, ""); editingProjectId = null; Render(); }, prefs.projectAliases.ContainsKey(pid));
                PageChip(p, "取消", 478, 131, 54, () => { editingProjectId = null; Render(); });
            }

            double listTop = String.IsNullOrEmpty(editingProjectId) ? 124 : 172;
            double listHeight = String.IsNullOrEmpty(editingProjectId) ? 446 : 398;
            var body = Scroll(18, listTop, 526, listHeight);
            Action rebuild = () =>
            {
                body.Children.Clear();
                hint.Visibility = search.Text.Length == 0 ? Visibility.Visible : Visibility.Collapsed;
                var pidSet = new HashSet<string>();
                foreach (var row in data.rows)
                {
                    string id = Snapshot.NormalizeProjectId(row.Length > 11 ? row[11] : null);
                    if (id != "") pidSet.Add(id);
                }
                if (data.projects != null)
                    foreach (var key in data.projects.Keys) { string id = Snapshot.NormalizeProjectId(key); if (id != "") pidSet.Add(id); }
                foreach (var key in prefs.projectAliases.Keys) { string id = Snapshot.NormalizeProjectId(key); if (id != "") pidSet.Add(id); }
                foreach (var key in prefs.pinnedProjects) { string id = Snapshot.NormalizeProjectId(key); if (id != "") pidSet.Add(id); }
                var totals = new Dictionary<string, long>();
                foreach (var row in data.rows)
                {
                    string id = Snapshot.NormalizeProjectId(row.Length > 11 ? row[11] : null);
                    if (id == "") continue;
                    long sum = 0;
                    for (int i = 5; i < Math.Min(9, row.Length); i++) sum += Convert.ToInt64(row[i]);
                    long old;
                    totals.TryGetValue(id, out old);
                    totals[id] = old + sum;
                }
                string query = (search.Text ?? "").Trim();
                Func<string, bool> match = id =>
                {
                    if (query.Length == 0) return true;
                    string label = Snapshot.ProjectLabel(id, data.projects, prefs.projectAliases);
                    ProjectInfo info = null;
                    if (data.projects != null) data.projects.TryGetValue(id, out info);
                    string originalName = info != null ? (info.name ?? "") : "";
                    string code = info != null && !String.IsNullOrEmpty(info.code) ? info.code : id.Substring(0, Math.Min(4, id.Length));
                    return (label + "\n" + originalName + "\n" + code + "\n" + id).IndexOf(query, StringComparison.OrdinalIgnoreCase) >= 0;
                };
                Func<string, long> totalOf = id => { long v; totals.TryGetValue(id, out v); return v; };
                var pinned = prefs.pinnedProjects.Distinct().Where(id => pidSet.Contains(id) && match(id)).ToList();
                var other = pidSet.Where(id => !prefs.pinnedProjects.Contains(id) && match(id))
                    .OrderByDescending(totalOf)
                    .ThenBy(id => Snapshot.ProjectLabel(id, data.projects, prefs.projectAliases), StringComparer.Ordinal)
                    .ThenBy(id => id, StringComparer.Ordinal).ToList();
                if (pinned.Count == 0 && other.Count == 0)
                {
                    var empty = new Canvas { Width = 505, Height = 70 };
                    TextAt(empty, query.Length == 0 ? "暂无已识别的项目" : "没有匹配的项目", 0, 20, 505, 13, Muted, false, TextAlignment.Center);
                    body.Children.Add(empty);
                    return;
                }
                if (pinned.Count > 0)
                {
                    body.Children.Add(ProjectSectionCaption("已置顶 · 自定义顺序"));
                    foreach (var id in pinned) body.Children.Add(ProjectRow(id, true));
                }
                if (other.Count > 0)
                {
                    body.Children.Add(ProjectSectionCaption(pinned.Count > 0 ? "其他项目 · 按累计 Token 排序" : "全部项目 · 按累计 Token 排序"));
                    foreach (var id in other) body.Children.Add(ProjectRow(id, false));
                }
            };
            search.TextChanged += (s, e) => rebuild();
            rebuild();

            Box(p, 18, 576, 528, 54, Soft, 12);
            TextAt(p, "记住自动识别的目录名", 30, 583, 290, 13, Ink, true);
            TextAt(p, "仅存文件夹名，不含路径；不保留时立即清除本地缓存", 30, 603, 300, 11, Muted);
            Segments(p, 337, 588, 194, new[] { "记住", "不保留并清除" }, prefs.projectLabels ? 0 : 1, i => SetProjectLabels(i == 0));
        }
    }
}
