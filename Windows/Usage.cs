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
    public sealed class RemoteSource
    {
        public string id { get; set; }
        public string name { get; set; }
        public string kind { get; set; }
        public bool enabled { get; set; }
        public bool auto_sync { get; set; }
        public long last_sync { get; set; }
        public string last_error { get; set; }
        public long records { get; set; }
        public string endpoint { get; set; }
        public bool has_token { get; set; }
        public int port { get; set; }
        public string python { get; set; }
        public string identity { get; set; }

        public string KindLabel()
        {
            if (kind == "http") return "HTTP 接口";
            if (kind == "ssh") return "SSH 拉取";
            if (kind == "snapshot") return "离线快照";
            return kind ?? "";
        }
    }

    public static class RemoteClient
    {
        static string QuoteArg(string arg)
        {
            if (arg == null) return "\"\"";
            if (arg.Length > 0 && arg.IndexOfAny(new[] { ' ', '\t', '\n', '\v', '"' }) < 0) return arg;
            var sb = new StringBuilder();
            sb.Append('"');
            int backslashes = 0;
            foreach (char ch in arg)
            {
                if (ch == '\\') { backslashes++; }
                else if (ch == '"') { sb.Append('\\', backslashes * 2 + 1); sb.Append('"'); backslashes = 0; }
                else { sb.Append('\\', backslashes); sb.Append(ch); backslashes = 0; }
            }
            sb.Append('\\', backslashes * 2);
            sb.Append('"');
            return sb.ToString();
        }

        public static async Task<Dictionary<string, object>> RunAsync(string[] args, string stdinJson = null, int timeoutMs = 35000)
        {
            string root = AppDomain.CurrentDomain.BaseDirectory;
            string joined = String.Join(" ", args.Select(QuoteArg));
            var start = new ProcessStartInfo
            {
                FileName = Path.Combine(root, @"runtime\python.exe"),
                WorkingDirectory = root,
                Arguments = "-IB remote.py " + joined,
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardInput = true,
                RedirectStandardOutput = true,
                StandardOutputEncoding = Encoding.UTF8
            };
            using (var p = Process.Start(start))
            {
                if (stdinJson != null)
                {
                    byte[] bytes = Encoding.UTF8.GetBytes(stdinJson);
                    await p.StandardInput.BaseStream.WriteAsync(bytes, 0, bytes.Length).ConfigureAwait(false);
                    await p.StandardInput.BaseStream.FlushAsync().ConfigureAwait(false);
                }
                p.StandardInput.Close();
                var read = p.StandardOutput.ReadToEndAsync();
                if (await Task.WhenAny(read, Task.Delay(timeoutMs)).ConfigureAwait(false) != read)
                {
                    try { p.Kill(); } catch (Exception) { }
                    return new Dictionary<string, object> { { "ok", false }, { "error", "远程操作超时" } };
                }
                p.WaitForExit();
                string raw = (await read.ConfigureAwait(false) ?? "").Trim();
                if (raw == "")
                    return new Dictionary<string, object> { { "ok", p.ExitCode == 0 }, { "error", p.ExitCode == 0 ? "" : "远程来源操作失败，请检查运行环境" } };
                var parsed = new JavaScriptSerializer { MaxJsonLength = 64 * 1024 * 1024 }
                    .Deserialize<Dictionary<string, object>>(raw);
                return parsed ?? new Dictionary<string, object> { { "ok", false }, { "error", "返回数据格式无效" } };
            }
        }
    }

    public sealed class Snapshot
    {
        public string[] detected { get; set; }
        public string clock { get; set; }
        public string today { get; set; }
        public object[][] rows { get; set; }
        public Dictionary<string, double[]> prices { get; set; }
        public Dictionary<string, string> aliases { get; set; }
        public RemoteSource[] sources { get; set; }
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
            for (int i = 0; i < 4; i++)
            {
                long n = Convert.ToInt64(row[5 + i]);
                Tokens += n;
                if (i != 1) Input += n;
                if (i == 2) Cached += n;
                Cost += n * prices[i] / 1000000.0;
            }
        }
    }

    public sealed class Report
    {
        public Dictionary<string, long> SourceTokens = new Dictionary<string, long>();
        public long RemoteTokens;
        public Dictionary<string, DateTime> LastSourceDay = new Dictionary<string, DateTime>();
        public DateTime? LastRemoteDay;
        public Dictionary<string, long> Models = new Dictionary<string, long>();
        public Total Sum = new Total(), Today = new Total();
        public Dictionary<DateTime, Total> Daily = new Dictionary<DateTime, Total>();
        public Dictionary<string, Total> Groups = new Dictionary<string, Total>();
        public Report(Snapshot snap, DateTime today, int days, DateTime? selected, string agent,
                      int group, Dictionary<string, double[]> custom, string source, HashSet<string> included,
                      Dictionary<string, string> sourceNames = null, Func<string, string> appName = null)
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
                    rates = snap.prices["*"];
                if (day == today) Today.Add(row, rates);
                if (agent != null && app != agent) continue;
                if (origin != "local")
                {
                    if (!LastSourceDay.ContainsKey(origin) || day > LastSourceDay[origin]) LastSourceDay[origin] = day;
                    if (!LastRemoteDay.HasValue || day > LastRemoteDay.Value) LastRemoteDay = day;
                }
                if (!Daily.ContainsKey(day)) Daily[day] = new Total();
                Daily[day].Add(row, rates);
                if (selected.HasValue ? day != selected.Value :
                    day > today || (days > 0 && day <= today.AddDays(-days))) continue;
                Sum.Add(row, rates);
                if (!SourceTokens.ContainsKey(origin)) SourceTokens[origin] = 0;
                SourceTokens[origin] += volume;
                if (origin != "local") RemoteTokens += volume;
                string session = (string)row[3];
                string displayApp = appName != null ? appName(app) : app;
                string sidLabel = String.IsNullOrEmpty(session) ? "历史汇总" : session.Substring(0, Math.Min(10, session.Length));
                string originLabel = sourceNames != null && sourceNames.TryGetValue(origin, out var customName) ? customName : origin;
                string key = group == 0 ? app : group == 1 ? model :
                    (source == "" && origin != "local" ? originLabel + " · " : "") + displayApp + " · " + sidLabel;
                if (!Groups.ContainsKey(key)) Groups[key] = new Total();
                Groups[key].Add(row, rates);
            }
        }
    }
}
