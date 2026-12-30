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

    public enum PriceSource { Custom, InheritedCustom, Reference, Fallback, Missing }

    public sealed class RemoteSource
    {
        public string id { get; set; }
        public string name { get; set; }
        public string kind { get; set; }
        public bool enabled { get; set; }
        public bool auto_sync { get; set; }
        public long last_sync { get; set; }
        public long last_attempt { get; set; }
        public string last_sync_time { get; set; }
        public string last_attempt_time { get; set; }
        public string sync_status { get; set; }
        public string last_error { get; set; }
        public long records { get; set; }
        public string endpoint { get; set; }
        public bool has_token { get; set; }
        public bool allow_insecure_http { get; set; }
        public int port { get; set; }
        public string python { get; set; }
        public string identity { get; set; }

        public bool IsOnlineSource => enabled && (kind == "ssh" || kind == "http");
        public bool HasUsageData => last_sync > 0 || records > 0;

        bool Stale(long now) => last_sync > 0 && now - last_sync >= 86400;

        public bool SyncWarning(long now) =>
            Stale(now) || sync_status == "partial" || sync_status == "failed" || !String.IsNullOrEmpty(last_error);

        public string SyncLabel(long now)
        {
            string result;
            switch (sync_status)
            {
                case "partial": result = "局部异常"; break;
                case "failed": result = "同步失败"; break;
                case "success": result = "成功"; break;
                case "never": result = "尚未同步"; break;
                default: // Older snapshots only have last_error and last_sync.
                    if (!String.IsNullOrEmpty(last_error)) result = "同步失败";
                    else result = last_sync > 0 ? "成功" : "尚未同步";
                    break;
            }
            return Stale(now) ? result + " · 过期" : result;
        }

        public string KindLabel()
        {
            if (kind == "http") return "HTTP 接口";
            if (kind == "ssh") return "SSH 拉取";
            if (kind == "snapshot") return "离线快照";
            return kind ?? "";
        }
    }

    public sealed class SyncFeedback
    {
        public bool Ok;
        public bool IsError;
        public string Message;
    }

    public static class RemoteClient
    {
        const int MaxOutputBytes = 64 * 1024 * 1024;
        const int MaxStderrBytes = 64 * 1024;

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

        static async Task<byte[]> ReadBoundedAsync(Stream stream, int maxBytes, Action onOverflow)
        {
            var buf = new byte[65536];
            using (var ms = new MemoryStream())
            {
                int total = 0;
                while (true)
                {
                    int read = await stream.ReadAsync(buf, 0, buf.Length).ConfigureAwait(false);
                    if (read <= 0) break;
                    total += read;
                    if (total > maxBytes)
                    {
                        if (onOverflow != null) onOverflow();
                        return null;
                    }
                    ms.Write(buf, 0, read);
                }
                return ms.ToArray();
            }
        }

        static async Task DrainStderrAsync(Stream stream, int maxBytes)
        {
            var buf = new byte[16384];
            int seen = 0;
            try
            {
                while (true)
                {
                    int read = await stream.ReadAsync(buf, 0, buf.Length).ConfigureAwait(false);
                    if (read <= 0) break;
                    if (seen < maxBytes) seen += read;
                }
            }
            catch (Exception) { }
        }

        public static async Task<Dictionary<string, object>> RunAsync(string[] args, string stdinJson = null, int timeoutMs = 45000)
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
                RedirectStandardError = true,
                StandardOutputEncoding = Encoding.UTF8
            };
            try
            {
                using (var p = Process.Start(start))
                {
                    if (p == null)
                        return new Dictionary<string, object> { { "ok", false }, { "error", "无法启动 Python 运行时" } };
                    bool overflow = false;
                    Action killSafe = () => { try { if (!p.HasExited) p.Kill(); } catch (Exception) { } };
                    var writeTask = Task.Run(async () =>
                    {
                        try
                        {
                            if (stdinJson != null)
                            {
                                byte[] bytes = Encoding.UTF8.GetBytes(stdinJson);
                                await p.StandardInput.BaseStream.WriteAsync(bytes, 0, bytes.Length).ConfigureAwait(false);
                                await p.StandardInput.BaseStream.FlushAsync().ConfigureAwait(false);
                            }
                        }
                        catch (Exception) { }
                        finally
                        {
                            try { p.StandardInput.Close(); } catch (Exception) { }
                        }
                    });
                    var outTask = ReadBoundedAsync(p.StandardOutput.BaseStream, MaxOutputBytes, () => { overflow = true; killSafe(); });
                    var errTask = DrainStderrAsync(p.StandardError.BaseStream, MaxStderrBytes);
                    var allIo = Task.WhenAll(writeTask, outTask, errTask);
                    if (await Task.WhenAny(allIo, Task.Delay(timeoutMs)).ConfigureAwait(false) != allIo)
                    {
                        killSafe();
                        return new Dictionary<string, object> { { "ok", false }, { "error", "远程操作超时" } };
                    }
                    if (overflow)
                        return new Dictionary<string, object> { { "ok", false }, { "error", "远程返回超过 64 MB 上限" } };
                    try { p.WaitForExit(3000); } catch (Exception) { }
                    byte[] rawBytes = await outTask.ConfigureAwait(false) ?? new byte[0];
                    string raw = Encoding.UTF8.GetString(rawBytes).Trim();
                    if (raw == "")
                        return new Dictionary<string, object> { { "ok", p.ExitCode == 0 }, { "error", p.ExitCode == 0 ? "" : "远程来源操作失败，请检查运行环境" } };
                    var parsed = new JavaScriptSerializer { MaxJsonLength = 64 * 1024 * 1024 }
                        .Deserialize<Dictionary<string, object>>(raw);
                    return parsed ?? new Dictionary<string, object> { { "ok", false }, { "error", "返回数据格式无效" } };
                }
            }
            catch (Exception)
            {
                return new Dictionary<string, object> { { "ok", false }, { "error", "远程来源操作失败，请检查运行环境" } };
            }
        }
    }

    public sealed class AgentTool
    {
        public string name, command, status;
        public bool found;
    }

    public sealed class QuotaReading
    {
        public string name, window, sampled;
        public int used;
        public bool stale;
    }

    public sealed class QuotaGap
    {
        public string name, status;
    }

    public sealed class Snapshot
    {
        public AgentTool[] tools { get; set; } = new AgentTool[0];
        public QuotaReading[] quotas { get; set; } = new QuotaReading[0];
        public QuotaGap[] quotaGaps { get; set; } = new QuotaGap[0];
        public string[] detected { get; set; }
        public string clock { get; set; }
        public string today { get; set; }
        public object[][] rows { get; set; }
        public Dictionary<string, double[]> prices { get; set; }
        public Dictionary<string, string> aliases { get; set; }
        public Dictionary<string, string> canonicalModels { get; set; }
        public RemoteSource[] sources { get; set; }
        public string[] warnings { get; set; }
        public Dictionary<string, ProjectInfo> projects { get; set; }

        public Dictionary<string, long> RemoteTodayTokens()
        {
            var day = DateTime.ParseExact(today, "yyyy-MM-dd", CultureInfo.InvariantCulture);
            var remote = new Snapshot
            {
                rows = rows.Where(r => (string)r[0] == today && r.Length > 9 && r[9] != null && (string)r[9] != "local").ToArray()
            };
            return new Report(remote, day, 1, day, null, 0, null, "", null).SourceTokens;
        }

        public Report PeriodReport(DateTime start, DateTime end, string source, HashSet<string> included,
                                   Dictionary<string, double[]> custom)
        {
            string first = start.ToString("yyyy-MM-dd", CultureInfo.InvariantCulture);
            string last = end.ToString("yyyy-MM-dd", CultureInfo.InvariantCulture);
            var period = (Snapshot)MemberwiseClone();
            period.rows = rows.Where(row => String.CompareOrdinal((string)row[0], first) >= 0 &&
                                            String.CompareOrdinal((string)row[0], last) <= 0).ToArray();
            return new Report(period, end, 0, null, null, 3, custom, source, included);
        }

        public object StatusSummary(string zone, DateTime updatedUtc, string source, HashSet<string> included,
                                    Dictionary<string, double[]> custom)
        {
            var day = DateTime.ParseExact(today, "yyyy-MM-dd", CultureInfo.InvariantCulture);
            string start = UsageDigest.Monday(day).ToString("yyyy-MM-dd", CultureInfo.InvariantCulture);
            var currentDay = new Total();
            var week = new Total();
            foreach (var row in rows)
            {
                string date = (string)row[0];
                if (String.CompareOrdinal(date, start) < 0 || String.CompareOrdinal(date, today) > 0) continue;
                if (included != null && !included.Contains((string)row[1])) continue;
                string origin = row.Length > 9 && row[9] != null ? row[9].ToString() : "local";
                if (!String.IsNullOrEmpty(source) && source != origin) continue;
                PriceSource kind;
                var rate = ResolveRate(this, custom, (string)row[2], out kind);
                week.Add(row, rate, kind);
                if (date == today) currentDay.Add(row, rate, kind);
            }
            return new
            {
                version = 1, date = today, timezone = zone,
                today_tokens = currentDay.Tokens, week_tokens = week.Tokens,
                today_cost_usd = currentDay.Cost, week_cost_usd = week.Cost,
                updated_at = updatedUtc.ToString("yyyy-MM-dd'T'HH:mm:ss'Z'", CultureInfo.InvariantCulture)
            };
        }

        public static double[] ResolveRate(Snapshot snap, Dictionary<string, double[]> custom, string model, out PriceSource source)
        {
            double[] rate;
            if (custom != null && custom.TryGetValue(model, out rate))
            {
                source = PriceSource.Custom;
                return rate;
            }
            string canonical = null;
            if (snap != null && snap.canonicalModels != null) snap.canonicalModels.TryGetValue(model, out canonical);
            string alias = null;
            if (snap != null && snap.aliases != null) snap.aliases.TryGetValue(model, out alias);
            string target = canonical ?? alias;
            if (custom != null && !String.IsNullOrEmpty(target) && target != model && target != "*" && custom.TryGetValue(target, out rate))
            {
                source = PriceSource.InheritedCustom;
                return rate;
            }
            if (custom != null && !String.IsNullOrEmpty(alias) && alias != model && alias != "*" && alias != target && custom.TryGetValue(alias, out rate))
            {
                source = PriceSource.InheritedCustom;
                return rate;
            }
            if (snap != null && snap.prices != null && snap.prices.TryGetValue(model, out rate))
            {
                source = PriceSource.Reference;
                return rate;
            }
            if (custom != null && custom.TryGetValue("*", out rate))
            {
                source = PriceSource.Fallback;
                return rate;
            }
            if (snap != null && snap.prices != null && snap.prices.TryGetValue("*", out rate))
            {
                source = PriceSource.Fallback;
                return rate;
            }
            source = PriceSource.Missing;
            return null;
        }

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
                RedirectStandardError = true,
                StandardOutputEncoding = Encoding.UTF8
            };
            using (var p = Process.Start(start))
            {
                if (p == null) throw new InvalidDataException("无法启动 Python 运行时");
                bool overflow = false;
                Action killSafe = () => { try { if (!p.HasExited) p.Kill(); } catch (Exception) { } };
                const int maxBytes = 128 * 1024 * 1024;
                var buf = new byte[65536];
                var outTask = Task.Run(async () =>
                {
                    using (var ms = new MemoryStream())
                    {
                        int total = 0;
                        while (true)
                        {
                            int n = await p.StandardOutput.BaseStream.ReadAsync(buf, 0, buf.Length).ConfigureAwait(false);
                            if (n <= 0) break;
                            total += n;
                            if (total > maxBytes) { overflow = true; killSafe(); return (byte[])null; }
                            ms.Write(buf, 0, n);
                        }
                        return ms.ToArray();
                    }
                });
                var errTask = Task.Run(async () =>
                {
                    var eb = new byte[16384];
                    try { while (await p.StandardError.BaseStream.ReadAsync(eb, 0, eb.Length).ConfigureAwait(false) > 0) { } }
                    catch (Exception) { }
                });
                var all = Task.WhenAll(outTask, errTask);
                if (await Task.WhenAny(all, Task.Delay(180000)).ConfigureAwait(false) != all)
                {
                    killSafe();
                    throw new TimeoutException("读取用量超时");
                }
                if (overflow) throw new InvalidDataException("快照输出超过 128 MB 上限");
                p.WaitForExit();
                if (p.ExitCode != 0) throw new InvalidDataException("无法采集，请检查日志权限和运行环境");
                string text = Encoding.UTF8.GetString(await outTask.ConfigureAwait(false) ?? new byte[0]);
                return new JavaScriptSerializer { MaxJsonLength = 128 * 1024 * 1024 }.Deserialize<Snapshot>(text);
            }
        }
    }

    public sealed class Total
    {
        public static long ClampedAdd(long a, long b)
        {
            if (b > 0 && a > long.MaxValue - b) return long.MaxValue;
            if (b < 0 && a < 0 - b) return 0;
            return a + b;
        }
        public long Tokens, Records, Cached, Input, FallbackTokens, Unknown;
        public double Cost, FallbackCost;
        public void Add(object[] row, double[] prices, PriceSource source = PriceSource.Reference)
        {
            Records = ClampedAdd(Records, Convert.ToInt64(row[4]));
            for (int i = 0; i < 4; i++)
            {
                long n = Convert.ToInt64(row[5 + i]);
                Tokens = ClampedAdd(Tokens, n);
                if (prices == null) Unknown = ClampedAdd(Unknown, n);
                if (i != 1) Input = ClampedAdd(Input, n);
                if (i == 2) Cached = ClampedAdd(Cached, n);
                if (prices != null)
                {
                    double delta = n * prices[i] / 1000000.0;
                    Cost += delta;
                    if (source == PriceSource.Fallback)
                    {
                        FallbackTokens = ClampedAdd(FallbackTokens, n);
                        FallbackCost += delta;
                    }
                }
            }
        }
    }

    public sealed class Report
    {
        public long AssignedTokens, GitTokens, DirTokens, UnassignedTokens;
        public int ProjectCount, GitProjectCount, DirProjectCount;
        public Dictionary<string, long> SourceTokens = new Dictionary<string, long>();
        public long RemoteTokens;
        public Dictionary<string, DateTime> LastSourceDay = new Dictionary<string, DateTime>();
        public DateTime? LastRemoteDay;
        public Dictionary<string, long> Models = new Dictionary<string, long>();
        public Total Sum = new Total(), Today = new Total();
        public readonly CacheMetrics Cache = new CacheMetrics();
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
                string model = (string)row[2], app = (string)row[1];
                if (included != null && !included.Contains(app)) continue;
                long volume = 0;
                for (int i = 5; i <= 8; i++) volume = Total.ClampedAdd(volume, Convert.ToInt64(row[i]));
                if (!Models.ContainsKey(model)) Models[model] = 0;
                Models[model] = Total.ClampedAdd(Models[model], volume);
                string origin = row.Length > 9 && row[9] != null ? row[9].ToString() : "local";
                if (!String.IsNullOrEmpty(source) && origin != source) continue;
                PriceSource priceSource;
                double[] rates = Snapshot.ResolveRate(snap, custom, model, out priceSource);
                if (day == today) Today.Add(row, rates, priceSource);

                string pid = Snapshot.NormalizeProjectId(row.Length > 11 ? row[11] : null);
                if (projectScope != null && pid != projectScope) continue;
                if (agent != null && app != agent) continue;
                if (origin != "local")
                {
                    if (!LastSourceDay.ContainsKey(origin) || day > LastSourceDay[origin]) LastSourceDay[origin] = day;
                    if (!LastRemoteDay.HasValue || day > LastRemoteDay.Value) LastRemoteDay = day;
                }
                if (!Daily.ContainsKey(day)) Daily[day] = new Total();
                Daily[day].Add(row, rates, priceSource);

                if (selected.HasValue ? day != selected.Value :
                    day > today || (days > 0 && day <= today.AddDays(-days))) continue;
                Sum.Add(row, rates, priceSource);
                Cache.Add(row, rates, priceSource);
                if (!SourceTokens.ContainsKey(origin)) SourceTokens[origin] = 0;
                SourceTokens[origin] = Total.ClampedAdd(SourceTokens[origin], volume);
                if (origin != "local") RemoteTokens = Total.ClampedAdd(RemoteTokens, volume);

                if (pid == "") UnassignedTokens = Total.ClampedAdd(UnassignedTokens, volume);
                else
                {
                    ProjectInfo info = null;
                    if (snap.projects != null) snap.projects.TryGetValue(pid, out info);
                    if (info != null && info.kind == "git") { GitTokens = Total.ClampedAdd(GitTokens, volume); gitProjects.Add(pid); }
                    else { DirTokens = Total.ClampedAdd(DirTokens, volume); dirProjects.Add(pid); }
                    projects.Add(pid);
                }
                if (!ProjectAgents.ContainsKey(pid)) ProjectAgents[pid] = new Dictionary<string, long>();
                if (!ProjectAgents[pid].ContainsKey(app)) ProjectAgents[pid][app] = 0;
                ProjectAgents[pid][app] = Total.ClampedAdd(ProjectAgents[pid][app], volume);

                string session = row[3] as string ?? "";
                string sidShort = session.Length == 0 ? "" : session.Substring(0, Math.Min(10, session.Length));
                string key = group == 0 ? app : group == 1 ? model :
                    group == 2 ? (String.IsNullOrEmpty(source) && origin != "local" ? origin + "\t" + app + "\t" + sidShort : app + "\t" + sidShort) :
                    pid;
                if (!Groups.ContainsKey(key)) Groups[key] = new Total();
                Groups[key].Add(row, rates, priceSource);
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
