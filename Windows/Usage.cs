using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using System.Web.Script.Serialization;

namespace TokenBar
{
    public sealed class Snapshot
    {
        public string[] detected { get; set; }
        public string clock { get; set; }
        public string today { get; set; }
        public object[][] rows { get; set; }
        public Dictionary<string, double[]> prices { get; set; }
        public Dictionary<string, string> aliases { get; set; }
        public string[] warnings { get; set; }

        public static async Task<Snapshot> Read(string zone)
        {
            if (!System.Text.RegularExpressions.Regex.IsMatch(zone, @"^[A-Za-z0-9_+./-]+$") || zone.Contains(".."))
                throw new ArgumentException("Invalid zone");
            string root = AppDomain.CurrentDomain.BaseDirectory;
            var start = new ProcessStartInfo
            {
                FileName = Path.Combine(root, @"runtime\python.exe"),
                WorkingDirectory = root,
                Arguments = "-IB collect.py " + zone,
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardOutput = true,
                StandardOutputEncoding = Encoding.UTF8
            };
            using (var p = Process.Start(start))
            {
                var read = p.StandardOutput.ReadToEndAsync();
                if (await Task.WhenAny(read, Task.Delay(180000)).ConfigureAwait(false) != read)
                {
                    p.Kill();
                    throw new TimeoutException("读取用量超时");
                }
                p.WaitForExit();
                if (p.ExitCode != 0) throw new InvalidDataException("无法采集，请检查日志权限和运行环境");
                return new JavaScriptSerializer { MaxJsonLength = 128 * 1024 * 1024 }
                    .Deserialize<Snapshot>(await read.ConfigureAwait(false));
            }
        }
    }

    public sealed class Total
    {
        public long Tokens, Records, Cached, Input;
        public double Cost;
        public void Add(object[] row, double[] prices)
        {
            Records += Convert.ToInt64(row[4]);
            var multiplier = row.Length > 10 && Convert.ToBoolean(row[10]) ? 3 : 1;
            for (int i = 0; i < 4; i++)
            {
                long n = Convert.ToInt64(row[5 + i]);
                Tokens += n;
                if (i != 1) Input += n;
                if (i == 2) Cached += n;
                Cost += n * prices[i] * multiplier / 1000000.0;
            }
        }
    }

    public sealed class Report
    {
        public long GcpTokens;
        public DateTime? LastGcp;
        public Dictionary<string, long> Models = new Dictionary<string, long>();
        public Total Sum = new Total(), Today = new Total();
        public Dictionary<DateTime, Total> Daily = new Dictionary<DateTime, Total>();
        public Dictionary<string, Total> Groups = new Dictionary<string, Total>();
        public Report(Snapshot snap, DateTime today, int days, DateTime? selected, string agent,
                      int group, Dictionary<string, double[]> custom, string source, HashSet<string> included)
        {
            foreach (var row in snap.rows)
            {
                var day = DateTime.ParseExact((string)row[0], "yyyy-MM-dd", CultureInfo.InvariantCulture);
                string model = (string)row[2], app = (string)row[1], target;
                if (included != null && !included.Contains(app)) continue;
                long volume = 0;
                for (int i = 5; i <= 8; i++) volume += Convert.ToInt64(row[i]);
                if (!Models.ContainsKey(model)) Models[model] = 0;
                Models[model] += volume;
                string origin = row.Length > 9 ? (string)row[9] : "local";
                if (source != "" && origin != source) continue;
                double[] rates;
                if (!custom.TryGetValue(model, out rates) &&
                    !(snap.aliases.TryGetValue(model, out target) && custom.TryGetValue(target, out rates)) &&
                    !snap.prices.TryGetValue(model, out rates) && !custom.TryGetValue("*", out rates))
                    rates = custom.TryGetValue("deepseek-v4-flash", out var fallback) ? fallback : snap.prices["*"];
                if (day == today) Today.Add(row, rates);
                if (agent != null && app != agent) continue;
                if (origin == "gcp" && (!LastGcp.HasValue || day > LastGcp.Value)) LastGcp = day;
                if (!Daily.ContainsKey(day)) Daily[day] = new Total();
                Daily[day].Add(row, rates);
                if (selected.HasValue ? day != selected.Value :
                    day > today || (days > 0 && day <= today.AddDays(-days))) continue;
                Sum.Add(row, rates);
                if (origin == "gcp") GcpTokens += volume;
                string session = (string)row[3];
                string key = group == 0 ? app : group == 1 ? model :
                    app + " · " + (String.IsNullOrEmpty(session) ? "历史汇总" : session.Substring(0, Math.Min(10, session.Length)));
                if (!Groups.ContainsKey(key)) Groups[key] = new Total();
                Groups[key].Add(row, rates);
            }
        }
    }
}
