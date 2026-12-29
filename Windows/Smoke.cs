using System;
using System.IO;
using System.Linq;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace TokenBar
{
    sealed partial class Dashboard
    {
        int Smoke()
        {
            if (prefs.zone != "UTC" || !prefs.chinese || !prefs.cost || prefs.fx != 7.25) return 8;
            if (custom.ContainsKey("bad") || !custom.ContainsKey("valid") || Count(99999950) != "1亿") return 9;
            prefs.zone = "Asia/Shanghai";
            data = Snapshot.Read("Asia/Shanghai").GetAwaiter().GetResult();
            if (Current().Sum.Tokens != 1500 || Math.Abs(Current().Sum.Cost - .0009) > 1e-8) return 1;
            var order = prefs.order.ToList();
            Move(order, new[] { "claude", "agy" }, 1, 0);
            if (order[0] != "agy" || order[1] != "codex") return 2;
            prefs.manual = true;
            if (Current().Sum.Tokens != 0) return 3;
            prefs.manual = false;
            source = "gcp";
            if (Current().Sum.Tokens != 0) return 4;
            source = "";
            custom["*"] = new[] { 2d, 4d, 0d, 0d };
            if (Math.Abs(Current().Sum.Cost - .004) > 1e-8) return 11;
            custom["demo-model"] = new[] { 1d, 2d, 0d, 0d };
            if (Math.Abs(Current().Sum.Cost - .002) > 1e-8) return 5;
            custom.Clear();
            group = 2;
            data.rows[0][3] = "abc";
            if (!Current().Groups.ContainsKey("claude · abc")) return 10;
            group = 0;
            var rows = new System.Collections.Generic.List<object[]>();
            int index = 0;
            foreach (string key in prefs.order)
            {
                for (int d = 0; d < 180; d++)
                {
                    if ((d + index) % 5 == 0) continue;
                    rows.Add(new object[]{Today.AddDays(-d).ToString("yyyy-MM-dd"),key,"demo-model",
                        "synthetic-0001",10,(12-index)*(d%9+1)*30000,2500,48000,0,"local"});
                }
                index++;
            }
            rows.Add(new object[] { data.today, "claude", "demo-model", "synthetic-0002", 2, 5000, 700, 8000, 0, "gcp" });
            data.rows = rows.ToArray();
            data.detected = prefs.order.Take(8).ToArray();
            if (Current().GcpTokens != 13700) return 6;
            source = "local";
            if (Current().GcpTokens != 0) return 7;
            source = "";
            foreach (var name in new[] { "compact", "expanded", "settings", "zone", "prices" })
            {
                expanded = name == "expanded"; page = name == "compact" || expanded ? "main" : name;
                Render();
                if (name == "compact") Show();
                UpdateLayout();
                var bmp = new RenderTargetBitmap((int)Math.Ceiling(Width), (int)Math.Ceiling(Height), 96, 96, PixelFormats.Pbgra32);
                bmp.Render(frame);
                var enc = new PngBitmapEncoder();
                enc.Frames.Add(BitmapFrame.Create(bmp));
                using (var f = File.Create(Path.Combine(Root, "..", name + "-windows.png"))) enc.Save(f);
            }
            Close(); return 0;
        }
    }
}
