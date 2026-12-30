using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Web.Script.Serialization;
using System.Text.RegularExpressions;

namespace TokenBar
{
    public sealed class AnnualWindow
    {
        public const int TargetYear = 2026;
        public static readonly DateTime OpenAtUtc = new DateTime(2026, 12, 28, 16, 0, 0, DateTimeKind.Utc);
        public static readonly DateTime CloseAtUtc = OpenAtUtc.AddDays(10);
        public DateTime ClosesAtUtc => CloseAtUtc;
        public const string YearStart = "2026-01-01";
        public const string YearEnd = "2026-12-31";

        static readonly CultureInfo Invariant = CultureInfo.InvariantCulture;

        public readonly string Today;
        public readonly int Year;
        public readonly string StartDay;
        public readonly string EndDay;
        public readonly bool IsFinal;
        public readonly int DaysLeft;

        AnnualWindow(string today, int year, string startDay, string endDay, bool isFinal, int daysLeft)
        {
            Today = today;
            Year = year;
            StartDay = startDay;
            EndDay = endDay;
            IsFinal = isFinal;
            DaysLeft = daysLeft;
        }

        public string CoverageBadge => IsFinal ? Year + " 完整年度" : "截至 " + EndDay.Substring(5) + " · 统计中";
        public string TeaserExpiry => DaysLeft <= 1 ? "今日最后一天开放" : "限时开放至 1 月 7 日（剩 " + DaysLeft + " 天）";

        public static bool TryParseDay(string raw, out DateTime date)
        {
            date = DateTime.MinValue;
            if (String.IsNullOrEmpty(raw) || raw.Length != 10) return false;
            if (raw[4] != '-' || raw[7] != '-') return false;
            for (int i = 0; i < 10; i++)
            {
                if (i == 4 || i == 7) continue;
                if (raw[i] < '0' || raw[i] > '9') return false;
            }
            return DateTime.TryParseExact(raw, "yyyy-MM-dd", Invariant, DateTimeStyles.None, out date);
        }

        // The portable app uses IANA IDs. Framework 4.8 needs the Windows ID for TimeZoneInfo.
        [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
        [DllImport("icu.dll", CharSet = CharSet.Unicode, ExactSpelling = true, CallingConvention = CallingConvention.Cdecl)]
        static extern int ucal_getWindowsTimeZoneID(string id, int length, StringBuilder output, int capacity, ref int error);

        static DateTime ReportDate(DateTime utc, string zone, DateTime snapshot)
        {
            if (zone == "local") return utc.ToLocalTime().Date;
            if (zone == "UTC" || zone == "GMT") return utc.Date;
            if (String.IsNullOrEmpty(zone) || zone == "Asia/Shanghai") return utc.AddHours(8).Date;
            try
            {
                var name = new StringBuilder(128);
                int error = 0;
                int n = ucal_getWindowsTimeZoneID(zone, zone.Length, name, name.Capacity, ref error);
                if (error <= 0 && n > 0 && n < name.Capacity)
                    return TimeZoneInfo.ConvertTimeFromUtc(utc, TimeZoneInfo.FindSystemTimeZoneById(name.ToString())).Date;
            }
            catch (Exception ex) when (ex is DllNotFoundException || ex is EntryPointNotFoundException ||
                                       ex is TimeZoneNotFoundException || ex is InvalidTimeZoneException) { }
            // Older Windows builds may not expose ICU. The collector already resolves IANA days.
            return snapshot == DateTime.MinValue ? utc.Date : snapshot;
        }

        public static AnnualWindow Active(DateTime? nowUtc, string snapshotToday, string reportingZoneId)
        {
            DateTime now = nowUtc ?? DateTime.UtcNow;
            if (now < OpenAtUtc || now >= CloseAtUtc) return null;
            DateTime snapshot;
            bool hasSnapshot = TryParseDay(snapshotToday, out snapshot);
            DateTime through = ReportDate(DateTime.SpecifyKind(now, DateTimeKind.Utc), reportingZoneId, snapshot);
            if (hasSnapshot && snapshot < through) through = snapshot;
            string day = through.ToString("yyyy-MM-dd", Invariant);
            bool final = through.Year > TargetYear;
            return new AnnualWindow(day, TargetYear, YearStart, final ? YearEnd : day, final,
                                    (int)Math.Ceiling((CloseAtUtc - now).TotalDays));
        }

        public static DateTime? NextBoundaryUtc(DateTime? nowUtc = null)
        {
            DateTime now = nowUtc ?? DateTime.UtcNow;
            if (now < OpenAtUtc) return OpenAtUtc;
            return now < CloseAtUtc ? CloseAtUtc : (DateTime?)null;
        }

        public static int WeekdayIndex(DateTime date)
        {
            // Sunday=0 .. Saturday=6 -> Monday=0 .. Sunday=6
            return ((int)date.DayOfWeek + 6) % 7;
        }
    }

    public sealed class AnnualBannerTeaser
    {
        public readonly AnnualWindow Window;
        public readonly long Tokens;
        public readonly int ActiveDays;

        public readonly string ScopeLabel;

        AnnualBannerTeaser(AnnualWindow window, long tokens, int activeDays, string scopeLabel)
        {
            Window = window;
            Tokens = tokens;
            ActiveDays = activeDays;
            ScopeLabel = scopeLabel;
        }

        public static AnnualBannerTeaser Build(AnnualWindow window, object[][] rows, string source, string sourceLabel, HashSet<string> included)
        {
            string scope = source ?? "";
            long tokens = 0;
            var active = new HashSet<string>(StringComparer.Ordinal);
            if (rows != null)
            {
                foreach (var row in rows)
                {
                    string day = (string)row[0];
                    if (String.CompareOrdinal(day, window.StartDay) < 0 || String.CompareOrdinal(day, window.EndDay) > 0) continue;
                    string app = (string)row[1];
                    if (included != null && !included.Contains(app)) continue;
                    string origin = row.Length > 9 && row[9] != null ? row[9].ToString() : "local";
                    if (scope != "" && origin != scope) continue;
                    long amount = 0;
                    for (int i = 5; i <= 8; i++) amount = Total.ClampedAdd(amount, Convert.ToInt64(row[i]));
                    DateTime parsed;
                    if (amount <= 0 || (!active.Contains(day) && !AnnualWindow.TryParseDay(day, out parsed))) continue;
                    tokens = Total.ClampedAdd(tokens, amount);
                    active.Add(day);
                }
            }
            return new AnnualBannerTeaser(window, tokens, active.Count, sourceLabel);
        }
    }

    public sealed class AnnualScopeOption
    {
        public string Id { get; }
        public string Label { get; }

        public AnnualScopeOption(string id, string label)
        {
            Id = id;
            Label = label;
        }
    }

    public sealed class AnnualSummary
    {
        static readonly CultureInfo Invariant = CultureInfo.InvariantCulture;

        public sealed class PeakDayInfo
        {
            public string Day, TopAgentKey, TopAgentName, TopModel;
            public long Tokens, Requests;
            public double Cost, ShareOfYear;
        }

        public sealed class HeavySessionInfo
        {
            public string App, AgentName, Model, Day;
            public long Tokens, Requests;
        }

        public sealed class RankedAgentInfo
        {
            public string Key, Name;
            public long Tokens, Requests;
            public double Cost, Share;
        }

        public sealed class RankedModelInfo
        {
            public string Key, Name;
            public long Tokens;
            public double Cost, Share;
        }

        public sealed class QuarterInfo
        {
            public int Quarter, ActiveDays;
            public long Tokens;
            public string TopAgentKey, TopAgentName, TopModel;
        }

        public sealed class SafeItem
        {
            public string Id, DisplayName, Kind, AnonymousLabel, SafePublicName;
            public long Tokens;
            public double Share;

            public string Label(bool anonymous) => anonymous ? AnonymousLabel : (SafePublicName ?? AnonymousLabel);
        }

        public sealed class PersonaInfo
        {
            public string Title, Subtitle;
            public List<string> Badges = new List<string>();
        }

        sealed class DayAccum
        {
            public long Tokens, Requests;
            public double Cost;
            public Dictionary<string, long> Agents = new Dictionary<string, long>(StringComparer.Ordinal);
            public Dictionary<string, long> Models = new Dictionary<string, long>(StringComparer.Ordinal);
        }

        sealed class SessionAccum
        {
            public long Tokens, Requests;
            public string Day = "";
            public Dictionary<string, long> Models = new Dictionary<string, long>(StringComparer.Ordinal);
        }

        sealed class AgentAccum
        {
            public long Tokens, Requests;
            public double Cost;
        }

        sealed class ModelAccum
        {
            public long Tokens;
            public double Cost;
        }

        sealed class QuarterAccum
        {
            public long Tokens;
            public HashSet<string> Days = new HashSet<string>(StringComparer.Ordinal);
            public Dictionary<string, long> Agents = new Dictionary<string, long>(StringComparer.Ordinal);
            public Dictionary<string, long> Models = new Dictionary<string, long>(StringComparer.Ordinal);
        }

        public readonly AnnualWindow Window;
        public readonly string ZoneId;
        public readonly string SourceScope;
        public readonly string ScopeLabel;

        public static List<AnnualScopeOption> ScopeOptions(RemoteSource[] sources, string currentSource)
        {
            var options = new List<AnnualScopeOption> {
                new AnnualScopeOption("", "全部来源"), new AnnualScopeOption("local", "仅本机")
            };
            var seen = new HashSet<string>(StringComparer.Ordinal) { "", "local" };
            foreach (var source in sources ?? Array.Empty<RemoteSource>())
                if (source.enabled && !String.IsNullOrEmpty(source.id) && seen.Add(source.id))
                    options.Add(new AnnualScopeOption(source.id, String.IsNullOrEmpty(source.name) ? "远程来源" : source.name));
            if (!String.IsNullOrEmpty(currentSource) && !seen.Contains(currentSource))
                options.Add(new AnnualScopeOption(currentSource, "远程来源"));
            return options;
        }
        public readonly bool HasRemoteSources;

        // Page 1
        public readonly Total Total = new Total();
        public readonly int ActiveDays;
        public readonly string FirstActiveDay;
        public readonly string LastActiveDay;
        public readonly int LongestStreak;
        public readonly string LongestStreakStart;
        public readonly string LongestStreakEnd;
        public readonly int SessionCount;
        public readonly long[] MonthlyTokens = new long[12];
        public readonly int PeakMonth; // 1..12, 0 if none
        public readonly Dictionary<string, long> DailyTokens = new Dictionary<string, long>(StringComparer.Ordinal);

        // Page 2
        public readonly PeakDayInfo PeakDay;
        public readonly HeavySessionInfo HeaviestSession;
        public readonly long[] WeekdayTokens = new long[7];
        public readonly int BusiestWeekday = -1;
        public readonly double WeekendShare;
        public readonly long AvgActiveDayTokens;

        // Page 3
        public readonly int ActiveAgentCount;
        public readonly List<RankedAgentInfo> TopAgents = new List<RankedAgentInfo>();
        public readonly int ActiveModelCount;
        public readonly List<RankedModelInfo> TopModels = new List<RankedModelInfo>();
        public readonly QuarterInfo[] Quarters = new QuarterInfo[4];

        // Page 4
        public readonly CacheMetrics Cache = new CacheMetrics();
        public readonly double? CacheHitRate;
        public readonly int ProjectCount;
        public readonly int GitProjectCount;
        public readonly int DirProjectCount;
        public readonly long AssignedTokens;
        public readonly long UnassignedTokens;
        public readonly double AssignedShare;
        public readonly List<SafeItem> TopProjects = new List<SafeItem>();
        public readonly long LocalTokens;
        public readonly long RemoteTokens;
        public readonly bool HasRemoteData;
        public readonly List<SafeItem> TopSources = new List<SafeItem>();

        // Page 5
        public readonly PersonaInfo Persona;

        public bool IsEmpty => Total.Tokens == 0;

        public string CoverageSpanText
        {
            get
            {
                if (String.IsNullOrEmpty(FirstActiveDay) || String.IsNullOrEmpty(LastActiveDay))
                    return Window.StartDay + " 至 " + Window.EndDay;
                return FirstActiveDay == LastActiveDay
                    ? "记录于 " + FirstActiveDay
                    : "记录覆盖 " + FirstActiveDay + " 至 " + LastActiveDay;
            }
        }

        static string NameOfAgent(string key) => Dashboard.Names.TryGetValue(key, out var val) ? val : "其他智能体";

        public static string SafeName(string raw, HashSet<string> reserved)
        {
            if (String.IsNullOrEmpty(raw) || raw.Length > 64 || raw.EndsWith(" ", StringComparison.Ordinal) || raw.Contains("  ") ||
                reserved.Contains(raw) || !Regex.IsMatch(raw, @"^[\p{L}\p{N}][\p{L}\p{N} -]*\z") ||
                Regex.IsMatch(raw, "[0-9a-fA-F](?:[ -]*[0-9a-fA-F]){9}"))
                return null;
            return raw;
        }

        static HashSet<string> ReservedNames(RemoteSource[] sources)
        {
            var reserved = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach (var item in sources ?? Array.Empty<RemoteSource>())
            {
                if (!String.IsNullOrEmpty(item.id)) reserved.Add(item.id);
                Uri url;
                string host = "";
                if (item.kind == "ssh") host = (item.endpoint ?? "").Split('@').Last().Split(':')[0];
                else if (Uri.TryCreate(item.endpoint, UriKind.Absolute, out url)) host = url.Host;
                if (!String.IsNullOrEmpty(host))
                {
                    reserved.Add(host);
                    reserved.Add(host.Split('.')[0]);
                }
            }
            return reserved;
        }

        static void AddCount(Dictionary<string, long> map, string key, long delta)
        {
            long prev;
            map.TryGetValue(key, out prev);
            map[key] = Total.ClampedAdd(prev, delta);
        }

        static string TopKey(Dictionary<string, long> map)
        {
            string bestKey = "";
            long bestVal = 0;
            foreach (var kv in map)
            {
                if (kv.Value <= 0) continue;
                if (kv.Value > bestVal || (kv.Value == bestVal && String.CompareOrdinal(kv.Key, bestKey) < 0))
                {
                    bestVal = kv.Value;
                    bestKey = kv.Key;
                }
            }
            return bestKey;
        }

        public AnnualSummary(
            AnnualWindow window,
            Snapshot data,
            string zoneId,
            string sourceScope,
            HashSet<string> included,
            Dictionary<string, double[]> custom,
            Dictionary<string, string> projectAliases)
        {
            Window = window;
            ZoneId = zoneId ?? "Asia/Shanghai";
            SourceScope = sourceScope ?? "";
            ScopeLabel = ScopeOptions(data.sources, SourceScope).First(o => o.Id == SourceScope).Label;
            var sources = data.sources ?? Array.Empty<RemoteSource>();
            HasRemoteSources = sources.Any(s => s.enabled);

            var daily = new Dictionary<string, DayAccum>(StringComparer.Ordinal);
            var sessions = new Dictionary<string, SessionAccum>(StringComparer.Ordinal);
            var sessionApp = new Dictionary<string, string>(StringComparer.Ordinal);
            var agents = new Dictionary<string, AgentAccum>(StringComparer.Ordinal);
            var models = new Dictionary<string, ModelAccum>(StringComparer.Ordinal);
            var qAccums = new QuarterAccum[4];
            for (int i = 0; i < 4; i++) qAccums[i] = new QuarterAccum();
            var projectTotals = new Dictionary<string, long>(StringComparer.Ordinal);
            var sourceTotals = new Dictionary<string, long>(StringComparer.Ordinal);

            long unassigned = 0, local = 0, remote = 0;
            foreach (var row in data.rows ?? Array.Empty<object[]>())
            {
                string day = (string)row[0];
                if (String.CompareOrdinal(day, window.StartDay) < 0 || String.CompareOrdinal(day, window.EndDay) > 0) continue;
                DateTime parsedDate;
                if (!AnnualWindow.TryParseDay(day, out parsedDate)) continue;
                string app = (string)row[1];
                if (included != null && !included.Contains(app)) continue;
                string origin = row.Length > 9 && row[9] != null ? row[9].ToString() : "local";
                if (SourceScope != "" && origin != SourceScope) continue;

                string model = (string)row[2];
                string session = row[3] != null ? row[3].ToString() : "";
                long count = Convert.ToInt64(row[4]);
                long amount = 0;
                for (int i = 5; i <= 8; i++) amount = Total.ClampedAdd(amount, Convert.ToInt64(row[i]));
                if (amount <= 0) continue;
                PriceSource priceSource;
                double[] rates = Snapshot.ResolveRate(data, custom, model, out priceSource);
                double deltaCost = 0;
                if (rates != null)
                {
                    for (int i = 0; i < 4; i++)
                        deltaCost += Convert.ToInt64(row[5 + i]) * rates[i] / 1000000.0;
                }
                Total.Add(row, rates, priceSource);
                Cache.Add(row, rates, priceSource);

                string groupedModel = model;
                if (data.canonicalModels != null && data.canonicalModels.TryGetValue(model, out var canon) && !String.IsNullOrEmpty(canon))
                    groupedModel = canon;

                DayAccum d;
                if (!daily.TryGetValue(day, out d)) daily[day] = d = new DayAccum();
                d.Tokens = Total.ClampedAdd(d.Tokens, amount);
                d.Cost += deltaCost;
                d.Requests = Total.ClampedAdd(d.Requests, count);
                AddCount(d.Agents, app, amount);
                AddCount(d.Models, groupedModel, amount);

                int mIdx = parsedDate.Month - 1;
                MonthlyTokens[mIdx] = Total.ClampedAdd(MonthlyTokens[mIdx], amount);
                int wdIdx = AnnualWindow.WeekdayIndex(parsedDate);
                WeekdayTokens[wdIdx] = Total.ClampedAdd(WeekdayTokens[wdIdx], amount);

                int qIdx = mIdx / 3;
                qAccums[qIdx].Tokens = Total.ClampedAdd(qAccums[qIdx].Tokens, amount);
                qAccums[qIdx].Days.Add(day);
                AddCount(qAccums[qIdx].Agents, app, amount);
                AddCount(qAccums[qIdx].Models, groupedModel, amount);

                AgentAccum a;
                if (!agents.TryGetValue(app, out a)) agents[app] = a = new AgentAccum();
                a.Tokens = Total.ClampedAdd(a.Tokens, amount);
                a.Cost += deltaCost;
                a.Requests = Total.ClampedAdd(a.Requests, count);

                ModelAccum m;
                if (!models.TryGetValue(groupedModel, out m)) models[groupedModel] = m = new ModelAccum();
                m.Tokens = Total.ClampedAdd(m.Tokens, amount);
                m.Cost += deltaCost;

                if (!String.IsNullOrEmpty(session))
                {
                    string sKey = origin + "\0" + app + "\0" + session;
                    SessionAccum s;
                    if (!sessions.TryGetValue(sKey, out s))
                    {
                        sessions[sKey] = s = new SessionAccum();
                        sessionApp[sKey] = app;
                    }
                    s.Tokens = Total.ClampedAdd(s.Tokens, amount);
                    s.Requests = Total.ClampedAdd(s.Requests, count);
                    if (s.Day == "" || String.CompareOrdinal(day, s.Day) > 0) s.Day = day;
                    AddCount(s.Models, groupedModel, amount);
                }

                string pid = Snapshot.NormalizeProjectId(row.Length > 11 ? row[11] : null);
                if (pid == "") unassigned = Total.ClampedAdd(unassigned, amount);
                else AddCount(projectTotals, pid, amount);

                AddCount(sourceTotals, origin, amount);
                if (origin == "local") local = Total.ClampedAdd(local, amount);
                else remote = Total.ClampedAdd(remote, amount);
            }

            if (Total.Input > 0) CacheHitRate = (double)Total.Cached / Total.Input;

            foreach (var kv in daily)
                if (kv.Value.Tokens > 0) DailyTokens[kv.Key] = kv.Value.Tokens;

            var activeDates = DailyTokens.Keys.OrderBy(k => k, StringComparer.Ordinal).ToList();
            ActiveDays = activeDates.Count;
            FirstActiveDay = activeDates.FirstOrDefault();
            LastActiveDay = activeDates.LastOrDefault();
            AvgActiveDayTokens = ActiveDays > 0 ? Total.Tokens / ActiveDays : 0;

            int bestLen = 0, curLen = 0;
            string bestStart = null, bestEnd = null, curStart = null;
            DateTime? prevDate = null;
            foreach (var dStr in activeDates)
            {
                DateTime curDate;
                AnnualWindow.TryParseDay(dStr, out curDate);
                if (prevDate.HasValue && (curDate - prevDate.Value).Days == 1) curLen++;
                else { curLen = 1; curStart = dStr; }
                if (curLen > bestLen) { bestLen = curLen; bestStart = curStart; bestEnd = dStr; }
                prevDate = curDate;
            }
            LongestStreak = bestLen;
            LongestStreakStart = bestStart;
            LongestStreakEnd = bestEnd;

            long bestMonthVal = 0;
            for (int i = 0; i < 12; i++)
            {
                if (MonthlyTokens[i] > bestMonthVal)
                {
                    bestMonthVal = MonthlyTokens[i];
                    PeakMonth = i + 1;
                }
            }

            KeyValuePair<string, DayAccum>? bestDay = null;
            foreach (var kv in daily)
            {
                if (kv.Value.Tokens <= 0) continue;
                if (!bestDay.HasValue || kv.Value.Tokens > bestDay.Value.Value.Tokens ||
                    (kv.Value.Tokens == bestDay.Value.Value.Tokens && String.CompareOrdinal(kv.Key, bestDay.Value.Key) < 0))
                    bestDay = kv;
            }
            if (bestDay.HasValue)
            {
                var acc = bestDay.Value.Value;
                string topA = TopKey(acc.Agents);
                PeakDay = new PeakDayInfo
                {
                    Day = bestDay.Value.Key,
                    Tokens = acc.Tokens,
                    Cost = acc.Cost,
                    Requests = acc.Requests,
                    ShareOfYear = Total.Tokens > 0 ? (double)acc.Tokens / Total.Tokens : 0,
                    TopAgentKey = topA,
                    TopAgentName = topA == "" ? "" : NameOfAgent(topA),
                    TopModel = TopKey(acc.Models)
                };
            }

            var validSessions = sessions.Where(kv => kv.Value.Tokens > 0).ToList();
            SessionCount = validSessions.Count;
            if (validSessions.Count > 0)
            {
                var bestS = validSessions.OrderByDescending(kv => kv.Value.Tokens)
                    .ThenBy(kv => kv.Value.Day, StringComparer.Ordinal)
                    .ThenBy(kv => kv.Key, StringComparer.Ordinal).First();
                string app = sessionApp[bestS.Key];
                HeaviestSession = new HeavySessionInfo
                {
                    App = app,
                    AgentName = NameOfAgent(app),
                    Model = TopKey(bestS.Value.Models),
                    Tokens = bestS.Value.Tokens,
                    Requests = bestS.Value.Requests,
                    Day = bestS.Value.Day
                };
            }

            long bestWDVal = 0;
            for (int i = 0; i < 7; i++)
            {
                if (WeekdayTokens[i] > bestWDVal)
                {
                    bestWDVal = WeekdayTokens[i];
                    BusiestWeekday = i;
                }
            }
            long weekendTokens = Total.ClampedAdd(WeekdayTokens[5], WeekdayTokens[6]);
            WeekendShare = Total.Tokens > 0 ? (double)weekendTokens / Total.Tokens : 0;

            var posAgents = agents.Where(kv => kv.Value.Tokens > 0)
                .OrderByDescending(kv => kv.Value.Tokens)
                .ThenBy(kv => kv.Key, StringComparer.Ordinal).ToList();
            ActiveAgentCount = posAgents.Count;
            foreach (var kv in posAgents.Take(4))
            {
                TopAgents.Add(new RankedAgentInfo
                {
                    Key = kv.Key,
                    Name = NameOfAgent(kv.Key),
                    Tokens = kv.Value.Tokens,
                    Cost = kv.Value.Cost,
                    Requests = kv.Value.Requests,
                    Share = Total.Tokens > 0 ? (double)kv.Value.Tokens / Total.Tokens : 0
                });
            }

            var posModels = models.Where(kv => kv.Value.Tokens > 0)
                .OrderByDescending(kv => kv.Value.Tokens)
                .ThenBy(kv => kv.Key, StringComparer.Ordinal).ToList();
            ActiveModelCount = posModels.Count;
            foreach (var kv in posModels.Take(4))
            {
                TopModels.Add(new RankedModelInfo
                {
                    Key = kv.Key,
                    Name = kv.Key,
                    Tokens = kv.Value.Tokens,
                    Cost = kv.Value.Cost,
                    Share = Total.Tokens > 0 ? (double)kv.Value.Tokens / Total.Tokens : 0
                });
            }

            for (int i = 0; i < 4; i++)
            {
                var q = qAccums[i];
                string topA = TopKey(q.Agents);
                Quarters[i] = new QuarterInfo
                {
                    Quarter = i + 1,
                    Tokens = q.Tokens,
                    ActiveDays = q.Days.Count,
                    TopAgentKey = topA,
                    TopAgentName = topA == "" ? "" : NameOfAgent(topA),
                    TopModel = TopKey(q.Models)
                };
            }

            var reserved = ReservedNames(sources);
            reserved.UnionWith(sourceTotals.Keys);
            var activeProjects = projectTotals.Where(kv => kv.Value > 0)
                .OrderByDescending(kv => kv.Value)
                .ThenBy(kv => kv.Key, StringComparer.Ordinal).ToList();
            int gitCount = 0, dirCount = 0;
            long assigned = 0;
            foreach (var kv in activeProjects)
            {
                assigned = Total.ClampedAdd(assigned, kv.Value);
                ProjectInfo info = null;
                if (data.projects != null) data.projects.TryGetValue(kv.Key, out info);
                if (info != null && info.kind == "git") gitCount++;
                else dirCount++;
            }
            ProjectCount = activeProjects.Count;
            GitProjectCount = gitCount;
            DirProjectCount = dirCount;
            AssignedTokens = assigned;
            UnassignedTokens = unassigned;
            AssignedShare = Total.Tokens > 0 ? (double)assigned / Total.Tokens : 0;

            string[] letters = { "A", "B", "C" };
            for (int i = 0; i < activeProjects.Count && i < 3; i++)
            {
                var kv = activeProjects[i];
                ProjectInfo info = null;
                if (data.projects != null) data.projects.TryGetValue(kv.Key, out info);
                string alias = null;
                if (projectAliases != null) projectAliases.TryGetValue(kv.Key, out alias);
                string rawName = !String.IsNullOrEmpty(alias) ? alias : (info != null ? info.name : null);
                TopProjects.Add(new SafeItem
                {
                    Id = kv.Key,
                    DisplayName = Snapshot.ProjectLabel(kv.Key, data.projects, projectAliases),
                    Kind = info != null ? info.kind : "dir",
                    Tokens = kv.Value,
                    Share = Total.Tokens > 0 ? (double)kv.Value / Total.Tokens : 0,
                    AnonymousLabel = "项目 " + letters[i],
                    SafePublicName = SafeName(rawName, reserved)
                });
            }

            LocalTokens = local;
            RemoteTokens = remote;
            HasRemoteData = remote > 0;
            var activeSources = sourceTotals.Where(kv => kv.Value > 0)
                .OrderByDescending(kv => kv.Value)
                .ThenBy(kv => kv.Key, StringComparer.Ordinal).ToList();
            for (int i = 0; i < activeSources.Count && i < 3; i++)
            {
                var kv = activeSources[i];
                string rawName = kv.Key == "local" ? "本机" : sources.FirstOrDefault(s => s.id == kv.Key)?.name;
                TopSources.Add(new SafeItem
                {
                    Id = kv.Key,
                    DisplayName = rawName ?? kv.Key,
                    Kind = kv.Key == "local" ? "local" : "remote",
                    Tokens = kv.Value,
                    Share = Total.Tokens > 0 ? (double)kv.Value / Total.Tokens : 0,
                    AnonymousLabel = "来源 " + letters[i],
                    SafePublicName = SafeName(rawName, reserved)
                });
            }

            Persona = DerivePersona();
        }

        static string FormatShortTokens(long n)
        {
            if (n >= 1000000000L) return (n / 1e9).ToString("0.##", Invariant) + "B";
            if (n >= 1000000L) return (n / 1e6).ToString("0.##", Invariant) + "M";
            if (n >= 1000L) return (n / 1e3).ToString("0.##", Invariant) + "K";
            return n.ToString("N0", Invariant);
        }

        PersonaInfo DerivePersona()
        {
            var top = TopAgents.FirstOrDefault();
            string title, subtitle;
            if (Total.Tokens == 0)
            {
                title = "暂无用量";
                subtitle = "2026 年暂未记录到本机或远程 AI 用量";
            }
            else if (ActiveAgentCount >= 4 && top != null && top.Share < 0.55)
            {
                title = "多刃协奏者";
                subtitle = "熟练调度多款 AI 编程助手协同作战";
            }
            else if (LongestStreak >= 30)
            {
                title = "永动编码者";
                subtitle = "连续 " + LongestStreak + " 天保持与 AI 并肩输出";
            }
            else if (CacheHitRate.HasValue && CacheHitRate.Value >= 0.85 && Total.Cached > 0)
            {
                title = "上下文精算师";
                subtitle = "超高缓存命中率，把每一轮上下文用到极致";
            }
            else if (Total.Tokens >= 1000000000L)
            {
                title = "十亿级炼金师";
                subtitle = "十亿 Token 级吞吐，重度 AI 原生开发";
            }
            else if (Total.Tokens >= 100000000L)
            {
                title = "亿级 Token 炼金师";
                subtitle = "步入亿级 Token 俱乐部，生产力全速引擎";
            }
            else if (top != null && top.Share >= 0.80)
            {
                title = "专注搭档";
                subtitle = top.Name + " 深度拍档，专精致胜";
            }
            else if (WeekendShare >= 0.32)
            {
                title = "周末创造者";
                subtitle = "周末同样笔耕不辍，把灵感落成代码";
            }
            else
            {
                title = "AI 协作先驱";
                subtitle = "在 2026 年与 AI 一起稳步推进每一次构建";
            }

            var badges = new List<string>();
            if (LongestStreak >= 3) badges.Add("最长连击 " + LongestStreak + " 天");
            if (CacheHitRate.HasValue && Total.Cached > 0)
                badges.Add("缓存命中 " + (CacheHitRate.Value * 100).ToString("0.0", Invariant) + "%");
            if (ActiveAgentCount >= 2) badges.Add("驾驭 " + ActiveAgentCount + " 款智能体");
            if (ProjectCount >= 2) badges.Add("深耕 " + ProjectCount + " 个项目");
            if (TopSources.Count > 1) badges.Add("多机协同");
            if (PeakDay != null && badges.Count < 3) badges.Add("单日峰值 " + FormatShortTokens(PeakDay.Tokens));
            return new PersonaInfo { Title = title, Subtitle = subtitle, Badges = badges.Take(3).ToList() };
        }

        static readonly HashSet<string> PublicModels = LoadPublicModels();

        static HashSet<string> LoadPublicModels()
        {
            var names = new HashSet<string>(StringComparer.Ordinal);
            try
            {
                string file = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "builtin_prices.json");
                var catalog = new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(File.ReadAllText(file));
                object raw;
                if (catalog != null && catalog.TryGetValue("models", out raw) && raw is Dictionary<string, object> models)
                    foreach (var key in models.Keys)
                        if (Regex.IsMatch(key, @"^[a-z0-9][a-z0-9.-]{0,79}\z")) names.Add(key);
            }
            catch (Exception ex) when (ex is IOException || ex is UnauthorizedAccessException ||
                                       ex is ArgumentException || ex is InvalidOperationException) { }
            return names;
        }

        static string PublicZone(string zone)
        {
            if (zone == "local") return "本地时区";
            if (zone == "UTC" || zone == "GMT" || zone == "Asia/Shanghai") return zone;
            try
            {
                string file = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "zones.txt");
                if (File.ReadLines(file).Contains(zone, StringComparer.Ordinal)) return zone;
            }
            catch (Exception ex) when (ex is IOException || ex is UnauthorizedAccessException) { }
            return "本地时区";
        }

        public AnnualExportModel BuildExportModel(bool anonymousProjects, bool anonymousSources, bool includeCost,
                                                   Func<long, string> countFmt, Func<double, string> moneyFmt)
        {
            string Percent(double share) => (100 * share).ToString("0.0", Invariant) + "%";
            AnnualExportLine Line(string label, long tokens, double share)
            {
                return new AnnualExportLine {
                    Label = label, Tokens = tokens, TokensText = countFmt(tokens), Share = share, ShareText = Percent(share)
                };
            }
            var sources = TopSources.Select(item => Line(item.Label(anonymousSources), item.Tokens, item.Share)).ToList();
            string scope = SourceScope == "" ? "全部来源" : SourceScope == "local" ? "仅本机"
                : sources.FirstOrDefault()?.Label ?? "远程来源";
            string cost = null;
            if (includeCost && !IsEmpty)
                cost = Total.Unknown == Total.Tokens ? "待定价"
                    : moneyFmt(Total.Cost) + (Total.Unknown > 0 ? "（仅已定价部分）" : "");
            List<AnnualExportLine> MergeLines(IEnumerable<KeyValuePair<string, long>> pairs)
            {
                var grouped = new Dictionary<string, long>(StringComparer.Ordinal);
                foreach (var pair in pairs)
                {
                    if (pair.Value <= 0) continue;
                    long prev;
                    grouped.TryGetValue(pair.Key, out prev);
                    grouped[pair.Key] = Total.ClampedAdd(prev, pair.Value);
                }
                return grouped
                    .OrderByDescending(kv => kv.Value)
                    .ThenBy(kv => kv.Key, StringComparer.Ordinal)
                    .Select(kv => Line(kv.Key, kv.Value, Total.Tokens > 0 ? (double)kv.Value / Total.Tokens : 0))
                    .ToList();
            }
            var mergedAgents = MergeLines(TopAgents.Select(a => new KeyValuePair<string, long>(NameOfAgent(a.Key), a.Tokens)));
            var mergedModels = MergeLines(TopModels.Select(m => new KeyValuePair<string, long>(PublicModels.Contains(m.Key) ? m.Key : "其他模型", m.Tokens)));
            return new AnnualExportModel {
                Year = Window.Year, StatusBadge = Window.CoverageBadge, CoverageText = CoverageSpanText,
                ZoneLabel = PublicZone(ZoneId), ScopeLabel = scope,
                PersonaTitle = Persona.Title, PersonaSubtitle = Persona.Subtitle, Badges = Persona.Badges.ToList(),
                IsEmpty = IsEmpty, ExactTokensText = Total.Tokens.ToString("N0", Invariant),
                ShortTokensText = countFmt(Total.Tokens), CostText = cost, ActiveDays = ActiveDays,
                LongestStreak = LongestStreak, RequestsText = countFmt(Total.Records), SessionCount = SessionCount,
                CacheHitText = CacheHitRate.HasValue ? Percent(CacheHitRate.Value) : "—",
                ActiveAgentCount = ActiveAgentCount, MonthlyTokens = MonthlyTokens.ToArray(), PeakMonth = PeakMonth,
                PeakDayLine = PeakDay == null ? null : PeakDay.Day + " · " + countFmt(PeakDay.Tokens) + " Token",
                TopAgents = mergedAgents,
                TopModels = mergedModels,
                Quarters = Quarters.Select(q => new AnnualExportQuarter {
                    Quarter = q.Quarter, AgentName = q.Tokens == 0 ? "—" : NameOfAgent(q.TopAgentKey),
                    TokensText = countFmt(q.Tokens), ActiveDays = q.ActiveDays
                }).ToList(),
                Projects = TopProjects.Select(item => Line(item.Label(anonymousProjects), item.Tokens, item.Share)).ToList(),
                Sources = sources, ShowSourcesSection = HasRemoteData
            };
        }
    }

    public sealed class AnnualExportLine
    {
        public string Label, TokensText, ShareText;
        public long Tokens;
        public double Share;
    }

    public sealed class AnnualExportQuarter
    {
        public int Quarter, ActiveDays;
        public string AgentName, TokensText;
    }

    public sealed class AnnualExportModel
    {
        public int Year, ActiveDays, LongestStreak, SessionCount, ActiveAgentCount, PeakMonth;
        public string StatusBadge, CoverageText, ZoneLabel, ScopeLabel, PersonaTitle, PersonaSubtitle;
        public string ExactTokensText, ShortTokensText, CostText, RequestsText, CacheHitText, PeakDayLine;
        public List<string> Badges;
        public bool IsEmpty, ShowSourcesSection;
        public long[] MonthlyTokens;
        public List<AnnualExportLine> TopAgents, TopModels, Projects, Sources;
        public List<AnnualExportQuarter> Quarters;

        public string Markdown()
        {
            var lines = new List<string> {
                $"# TokenBar {Year} 年度 AI 用量总结", "",
                $"{StatusBadge} · {CoverageText} · {ZoneLabel} · {ScopeLabel}", "",
                $"> **{PersonaTitle}** · {PersonaSubtitle}", "",
                "## 年度总账", "",
                $"- 年度总用量 · {ExactTokensText} Token（{ShortTokensText}）",
                $"- 活跃天数 · {ActiveDays} 天",
                $"- 最长连续活跃 · {LongestStreak} 天",
                $"- 用量记录 · {RequestsText} 条"
            };
            if (SessionCount > 0) lines.Add($"- 匿名会话 · {SessionCount} 个");
            if (CacheHitText != "—") lines.Add("- 缓存命中率 · " + CacheHitText);
            if (CostText != null) lines.Add("- API 等价估值 · " + CostText);
            if (PeakDayLine != null) lines.Add("- 单日峰值 · " + PeakDayLine);
            void AppendSection(string title, List<AnnualExportLine> items)
            {
                if (items.Count == 0) return;
                lines.AddRange(new[] { "", "## " + title, "" });
                foreach (var item in items)
                    lines.Add($"- {item.Label} · {item.TokensText} Token（{item.ShareText}）");
            }
            AppendSection("主力智能体", TopAgents);
            AppendSection("主力模型", TopModels);
            if (!IsEmpty)
            {
                lines.AddRange(new[] { "", "## 季度回顾", "" });
                foreach (var q in Quarters.Where(q => q.ActiveDays > 0))
                    lines.Add($"- Q{q.Quarter} · {q.AgentName} · {q.TokensText} Token（{q.ActiveDays} 天）");
            }
            AppendSection("项目分布", Projects);
            if (ShowSourcesSection) AppendSection("来源分布", Sources);
            if (Badges.Count > 0) lines.AddRange(new[] { "", "---", "", String.Join(" · ", Badges) });
            return String.Join("\n", lines);
        }
    }
}
