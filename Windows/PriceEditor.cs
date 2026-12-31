using System.Windows.Input;
using System;
using System.Linq;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Globalization;

namespace TokenBar
{
    sealed partial class Dashboard
    {
        string priceKey = "*", query = "";
        bool missing;
        string FxText() => prefs.fx > 0 ? $"$1 = ¥{prefs.fx:F4} · {prefs.fxDate}" : "汇率不可用 · 暂显美元";
        double[] Rate(string key)
        {
            PriceSource src;
            var r = Snapshot.ResolveRate(data, custom, key, out src);
            return r ?? new[] { 0.3, 1.2, 0.006, 0 };
        }
        static string Badge(PriceSource src) =>
            src == PriceSource.Custom ? "自定义" :
            src == PriceSource.InheritedCustom ? "继承" :
            src == PriceSource.Reference ? "参考价" :
            src == PriceSource.Fallback ? "统一价" : "待定价";
        void Prices(Report r)
        {
            var p = canvas;
            Box(p, 17, 53, 528, 230, Soft, 14);
            TextAt(p, "美元 / 百万 Token", 32, 67, 183, 12, Muted);
            TextAt(p, prefs.yuan ? FxText() : "保存后重算全部历史", 223, 67, 303, 12, Muted, false, TextAlignment.Right);
            TextAt(p, priceKey == "*" ? "未匹配模型的统一单价" : priceKey, 32, 94, 495, 16, Ink, true);
            var fields = new TextBox[4];
            PriceSource currentSource;
            var current = Snapshot.ResolveRate(data, custom, priceKey, out currentSource) ?? new[] { 0.3, 1.2, 0.006, 0 };
            for (int i = 0; i < 4; i++)
            {
                int x = 32 + 126 * i;
                TextAt(p, new[] { "普通输入", "输出", "缓存读取", "缓存写入" }[i], x, 129, 118, 12, Muted);
                var edit = fields[i] = Put(p, new TextBox
                {
                    Text = current[i].ToString("0.########", CultureInfo.InvariantCulture),
                    VerticalContentAlignment = VerticalAlignment.Center,
                    Padding = new Thickness(5, 0, 0, 0)
                }, x, 149, 115, 28);
                if (prefs.yuan && prefs.fx > 0)
                {
                    var label = TextAt(p, Money(current[i], true), x, 180, 116, 11, Blue);
                    edit.TextChanged += (s, e) => label.Text = Parse(edit.Text, out var n) ? Money(n, true) : "—";
                }
            }
            string statusText = currentSource == PriceSource.Custom ? "已自定义" :
                currentSource == PriceSource.InheritedCustom ? "继承自定义" :
                currentSource == PriceSource.Reference ? "参考价" :
                currentSource == PriceSource.Fallback ? "统一价" : "未单独定价";
            var status = TextAt(p, statusText, 32, 209, 240, 12, Muted);
            Chip(p, "恢复默认", 314, 204, 100, () => { custom.Remove(priceKey); Save(true); Render(); });
            Chip(p, "保存单价", 425, 204, 100, () =>
            {
                var values = new double[4];
                for (int i = 0; i < 4; i++) if (!Parse(fields[i].Text, out values[i])) { status.Text = "请输入有效的非负单价"; return; }
                custom[priceKey] = values; Save(true); Render();
            }, true);
            string alias = null, canonical = null;
            if (data.aliases != null) data.aliases.TryGetValue(priceKey, out alias);
            if (data.canonicalModels != null) data.canonicalModels.TryGetValue(priceKey, out canonical);
            string note = priceKey == "*" ? "统一单价仅用于没有参考价或自定义价格的模型。" :
                !String.IsNullOrEmpty(alias) ? "参考 " + alias + " 估算，可单独覆盖。" :
                !String.IsNullOrEmpty(canonical) && canonical != priceKey ? "归属基础模型 " + canonical + "，修改基础模型自定义价会联动生效。" :
                "Free 版本按模型参考价计算，统一价仅用于无单独价格的模型。";
            TextAt(p, note, 32, 246, 493, 12, Muted);
            TextAt(p, "模型列表", 19, 299, 144, 14, Ink, true);
            TextAt(p, "按累计 Token 排序", 338, 299, 202, 12, Muted, false, TextAlignment.Right);
            var search = Put(p, new TextBox { Text = query, ToolTip = "搜索模型", VerticalContentAlignment = VerticalAlignment.Center, Padding = new Thickness(6, 0, 0, 0) }, 18, 327, 293, 28);
            var toggle = Put(p, new CheckBox { Content = "无单独价格", IsChecked = missing }, 326, 333, 110, 23);
            Chip(p, "统一单价", 445, 328, 100, () => { priceKey = "*"; Render(); });
            var list = Scroll(18, 367, 527, 264);
            Action reload = () =>
            {
                list.Children.Clear();
                foreach (var pair in r.Models.OrderByDescending(k => k.Value))
                {
                    string k = pair.Key;
                    PriceSource src;
                    Snapshot.ResolveRate(data, custom, k, out src);
                    bool unpriced = src == PriceSource.Fallback || src == PriceSource.Missing;
                    if (k.IndexOf(query, StringComparison.OrdinalIgnoreCase) < 0 || (missing && !unpriced)) continue;
                    var row = new Canvas { Height = 32, Cursor = Cursors.Hand, Background = k == priceKey ? Hover : Brushes.Transparent };
                    RoundRow(row);
                    TextAt(row, k, 6, 6, 320, 12).ToolTip = k;
                    TextAt(row, Count(pair.Value), 335, 6, 92, 12, Ink, false, TextAlignment.Right);
                    TextAt(row, Badge(src), 449, 6, 62, 12, src == PriceSource.Missing ? Brushes.DarkOrange : Blue);
                    row.MouseLeftButtonUp += (s, e) => { priceKey = k; Render(); };
                    list.Children.Add(row);
                }
                if (list.Children.Count == 0) list.Children.Add(new TextBlock { Text = "没有匹配的模型", Foreground = Muted });
            };
            search.TextChanged += (s, e) => { query = search.Text; reload(); };
            toggle.Click += (s, e) => { missing = toggle.IsChecked == true; reload(); };
            reload();
        }
        static bool Parse(string raw, out double value) => double.TryParse(raw, NumberStyles.AllowDecimalPoint,
            CultureInfo.InvariantCulture, out value) && value >= 0 && value < 1e9;
    }
}
