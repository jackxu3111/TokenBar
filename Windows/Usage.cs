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
    public sealed class ProjectInfo
    {
        public string name { get; set; }
        public string kind { get; set; }
        public string code { get; set; }
    }

    public sealed class Snapshot
    {
        public string[] detected { get; set; }
        public string clock { get; set; }
        public string today { get; set; }
        public object[][] rows { get; set; }
        public Dictionary<string, double[]> prices { get; set; }
        public Dictionary<string, string> aliases { get; set; }
        public string[] warnings { get; set; }
        public Dictionary<string, ProjectInfo> projects { get; set; }

        public static string NormalizeProjectId(object raw)
        {
            string s = raw as string;
            if (s == null || s.Length != 16) return "";
            for (int i = 0; i < 16; i++)
            {
                char c = s[i];
                if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return "";
            }
            return s;
        }

        static string ShortCode(string pid, ProjectInfo info)
        {
            if (info != null && !String.IsNullOrEmpty(info.code)) return info.code;
            return pid.Substring(0, Math.Min(4, pid.Length));
        }

        public static string CleanProjectAlias(string raw)
        {
            if (raw == null) return "";
            var sb = new StringBuilder();
            foreach (char c in raw)
            {
                if (Char.IsControl(c)) continue;
                if (c == '\u200E' || c == '\u200F' || c == '\u061C') continue;
                if (c >= '\u202A' && c <= '\u202E') continue;
                if (c >= '\u2066' && c <= '\u2069') continue;
                sb.Append(c);
            }
            string result = sb.ToString().Trim();
            return result.Length > 64 ? result.Substring(0, 64) : result;
        }

        public static string ProjectLabel(string pid, Dictionary<string, ProjectInfo> projects, Dictionary<string, string> aliases = null)
        {
            if (String.IsNullOrEmpty(pid)) return "未归类";
            string Base(string p)
            {
                if (aliases != null)
                {
                    string a;
                    if (aliases.TryGetValue(p, out a) && !String.IsNullOrEmpty(a)) return a;
                }
                ProjectInfo info = null;
                if (projects != null && projects.TryGetValue(p, out info) && info != null && !String.IsNullOrEmpty(info.name)) return info.name;
                return "";
            }
            string baseName = Base(pid);
            ProjectInfo current = null;
            if (projects != null) projects.TryGetValue(pid, out current);
            if (String.IsNullOrEmpty(baseName)) return "项目 · " + ShortCode(pid, current);
            var keys = new HashSet<string>();
            if (projects != null) foreach (var k in projects.Keys) keys.Add(k);
            if (aliases != null) foreach (var k in aliases.Keys) keys.Add(k);
            int sameName = 0;
            foreach (var k in keys) if (Base(k) == baseName) sameName++;
            return sameName > 1 ? baseName + " · " + ShortCode(pid, current) : baseName;
        }

        public static async Task<Snapshot> Read(string zone, bool persistProjectLabels = true)
        {
            if (!System.Text.RegularExpressions.Regex.IsMatch(zone, @"^[A-Za-z0-9_+./-]+$") || zone.Contains(".."))
                throw new ArgumentException("Invalid zone");
            string root = AppDomain.CurrentDomain.BaseDirectory;
            var start = new ProcessStartInfo
            {
                FileName = Path.Combine(root, @"runtime\python.exe"),
                WorkingDirectory = root,
                Arguments = persistProjectLabels ? "-IB collect.py " + zone : "-IB collect.py " + zone + " --no-project-labels",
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
        public long GcpTokens, AssignedTokens, GitTokens, DirTokens, UnassignedTokens;
        public int ProjectCount, GitProjectCount, DirProjectCount;
        public DateTime? LastGcp;
        public Dictionary<string, long> Models = new Dictionary<string, long>();
        public Total Sum = new Total(), Today = new Total();
        public Dictionary<DateTime, Total> Daily = new Dictionary<DateTime, Total>();
        public Dictionary<string, Total> Groups = new Dictionary<string, Total>();
        public Dictionary<string, Dictionary<string, long>> ProjectAgents = new Dictionary<string, Dictionary<string, long>>();

        public Report(Snapshot snap, DateTime today, int days, DateTime? selected, string agent,
                      int group, Dictionary<string, double[]> custom, string source, HashSet<string> included,
                      string projectScope = null, bool sortByCost = false)
        {
            var projects = new HashSet<string>();
            var gitProjects = new HashSet<string>();
            var dirProjects = new HashSet<string>();
            foreach (var row in snap.rows)
            {
                var day = DateTime.ParseExact((string)row[0], "yyyy-MM-dd", CultureInfo.InvariantCulture);
                string model = (string)row[2], app = (string)row[1], target;
                if (included != null && !included.Contains(app)) continue;
                long volume = 0;
                for (int i = 5; i <= 8; i++) volume += Convert.ToInt64(row[i]);
                if (!Models.ContainsKey(model)) Models[model] = 0;
                Models[model] += volume;
                string origin = row.Length > 9 && row[9] != null ? row[9].ToString() : "local";
                if (!String.IsNullOrEmpty(source) && origin != source) continue;
                double[] rates;
                if (custom == null) rates = snap.prices.TryGetValue(model, out var pr) ? pr : snap.prices["*"];
                else if (!custom.TryGetValue(model, out rates) &&
                    !(snap.aliases != null && snap.aliases.TryGetValue(model, out target) && custom.TryGetValue(target, out rates)) &&
                    !snap.prices.TryGetValue(model, out rates) && !custom.TryGetValue("*", out rates))
                    rates = custom.TryGetValue("deepseek-v4-flash", out var fallback) ? fallback : snap.prices["*"];
                if (day == today) Today.Add(row, rates);

                string pid = Snapshot.NormalizeProjectId(row.Length > 11 ? row[11] : null);
                if (projectScope != null && pid != projectScope) continue;
                if (agent != null && app != agent) continue;
                if (origin == "gcp" && (!LastGcp.HasValue || day > LastGcp.Value)) LastGcp = day;
                if (!Daily.ContainsKey(day)) Daily[day] = new Total();
                Daily[day].Add(row, rates);

                if (selected.HasValue ? day != selected.Value :
                    day > today || (days > 0 && day <= today.AddDays(-days))) continue;
                Sum.Add(row, rates);
                if (origin == "gcp") GcpTokens += volume;

                if (pid == "") UnassignedTokens += volume;
                else
                {
                    ProjectInfo info = null;
                    if (snap.projects != null) snap.projects.TryGetValue(pid, out info);
                    if (info != null && info.kind == "git") { GitTokens += volume; gitProjects.Add(pid); }
                    else { DirTokens += volume; dirProjects.Add(pid); }
                    projects.Add(pid);
                }
                if (!ProjectAgents.ContainsKey(pid)) ProjectAgents[pid] = new Dictionary<string, long>();
                if (!ProjectAgents[pid].ContainsKey(app)) ProjectAgents[pid][app] = 0;
                ProjectAgents[pid][app] += volume;

                string session = row[3] as string ?? "";
                string key = group == 0 ? app : group == 1 ? model :
                    group == 2 ? app + "\t" + (session.Length == 0 ? "" : session.Substring(0, Math.Min(10, session.Length))) :
                    pid;
                if (!Groups.ContainsKey(key)) Groups[key] = new Total();
                Groups[key].Add(row, rates);
            }
            AssignedTokens = Sum.Tokens - UnassignedTokens;
            ProjectCount = projects.Count;
            GitProjectCount = gitProjects.Count;
            DirProjectCount = dirProjects.Count;
        }

        public List<KeyValuePair<string, Total>> OrderedGroups(int group, bool sortByCost, IList<string> pinnedProjects = null)
        {
            var list = Groups.ToList();
            var pinnedIndex = new Dictionary<string, int>();
            if (group == 3 && pinnedProjects != null)
                for (int i = 0; i < pinnedProjects.Count; i++)
                    if (!pinnedIndex.ContainsKey(pinnedProjects[i])) pinnedIndex[pinnedProjects[i]] = i;
            list.Sort((a, b) =>
            {
                if (group == 3)
                {
                    if (a.Key == "" || b.Key == "")
                    {
                        if (a.Key == "" && b.Key == "") return 0;
                        return a.Key == "" ? 1 : -1;
                    }
                    int pa = pinnedIndex.ContainsKey(a.Key) ? pinnedIndex[a.Key] : int.MaxValue;
                    int pb = pinnedIndex.ContainsKey(b.Key) ? pinnedIndex[b.Key] : int.MaxValue;
                    if (pa != pb) return pa.CompareTo(pb);
                }
                if (sortByCost && Math.Abs(a.Value.Cost - b.Value.Cost) > 1e-12)
                    return b.Value.Cost.CompareTo(a.Value.Cost);
                int cmp = b.Value.Tokens.CompareTo(a.Value.Tokens);
                if (cmp != 0) return cmp;
                if (!sortByCost && a.Value.Cost != b.Value.Cost) return b.Value.Cost.CompareTo(a.Value.Cost);
                return StringComparer.Ordinal.Compare(a.Key, b.Key);
            });
            return list;
        }
    }
}
