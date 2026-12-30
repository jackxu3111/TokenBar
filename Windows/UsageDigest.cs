using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Text.RegularExpressions;

namespace TokenBar
{
    enum ReportPeriod { ThisWeek, LastWeek, ThisMonth, LastMonth }

    sealed class UsageDigest
    {
        static readonly CultureInfo Invariant = CultureInfo.InvariantCulture;
        sealed class Line
        {
            public string Label, Name;
            public long Tokens;

            public string Markdown(bool anonymous)
            {
                string title = anonymous ? Label : Name ?? Label;
                return "- " + title + " · " + Tokens.ToString("N0", Invariant) + " Token";
            }
        }

        public readonly ReportPeriod Period;
        readonly string title, interval;
        readonly Total total;
        readonly int activeDays, projectCount;
        readonly List<Line> projects, sources;
        public bool IsEmpty => total.Tokens == 0;

        public static DateTime Monday(DateTime day) => day.AddDays(-(((int)day.DayOfWeek + 6) % 7));

        public UsageDigest(ReportPeriod period, Snapshot data, string zone, string source, HashSet<string> included,
                           Dictionary<string, double[]> custom, Dictionary<string, string> aliases)
        {
            Period = period;
            bool weekly = period == ReportPeriod.ThisWeek || period == ReportPeriod.LastWeek;
            title = weekly ? "# AI 用量周报" : "# AI 用量月报";
            var end = DateTime.ParseExact(data.today, "yyyy-MM-dd", Invariant);
            var start = weekly ? Monday(end) : new DateTime(end.Year, end.Month, 1);
            if (period == ReportPeriod.LastWeek || period == ReportPeriod.LastMonth)
            {
                end = start.AddDays(-1);
                start = weekly ? start.AddDays(-7) : start.AddMonths(-1);
            }
            interval = start.ToString("yyyy-MM-dd", Invariant) + " 至 " + end.ToString("yyyy-MM-dd", Invariant)
                       + "（" + (zone == "local" ? TimeZoneInfo.Local.Id : zone) + "）";
            var report = data.PeriodReport(start, end, source, included, custom);
            total = report.Sum;
            activeDays = report.Daily.Values.Count(day => day.Tokens > 0);
            var reserved = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach (var item in data.sources ?? Array.Empty<RemoteSource>())
            {
                reserved.Add(item.id);
                Uri url;
                if (item.kind == "http" && Uri.TryCreate(item.endpoint, UriKind.Absolute, out url))
                    reserved.Add(url.Host);
                else if (item.kind == "ssh")
                    reserved.Add((item.endpoint ?? "").Split('@').Last());
            }
            var assigned = report.Groups.Where(pair => pair.Key != "" && pair.Value.Tokens > 0)
                                        .ToDictionary(pair => pair.Key, pair => pair.Value.Tokens);
            projectCount = assigned.Count;
            projects = Breakdown("项目", assigned, reserved, id =>
            {
                string alias;
                if (aliases != null && aliases.TryGetValue(id, out alias)) return alias;
                ProjectInfo info;
                return data.projects != null && data.projects.TryGetValue(id, out info) ? info.name : null;
            });
            if (report.UnassignedTokens > 0)
                projects.Add(new Line { Label = "未归类", Tokens = report.UnassignedTokens });
            sources = Breakdown("来源", report.SourceTokens, reserved, id =>
            {
                if (id == "local") return "本机";
                return data.sources?.FirstOrDefault(s => s.id == id)?.name;
            });
        }

        static string SafeName(string raw, HashSet<string> reserved)
        {
            if (String.IsNullOrEmpty(raw) || raw.Length > 64 || raw.EndsWith(" ", StringComparison.Ordinal) ||
                reserved.Contains(raw) || !Regex.IsMatch(raw, @"^[\p{L}\p{N}][\p{L}\p{N} -]*\z") ||
                Regex.IsMatch(raw, "[0-9a-fA-F](?:[ -]*[0-9a-fA-F]){9}"))
                return null;
            return raw;
        }

        static List<Line> Breakdown(string kind, Dictionary<string, long> counts, HashSet<string> reserved, Func<string, string> name)
        {
            var ranked = counts.Where(pair => pair.Value > 0).OrderByDescending(pair => pair.Value)
                               .ThenBy(pair => pair.Key, StringComparer.Ordinal);
            var lines = new List<Line>();
            long rest = 0;
            foreach (var pair in ranked)
            {
                if (lines.Count < 3)
                    lines.Add(new Line { Label = kind + " " + "ABC"[lines.Count], Name = SafeName(name(pair.Key), reserved), Tokens = pair.Value });
                else rest = Total.ClampedAdd(rest, pair.Value);
            }
            if (rest > 0) lines.Add(new Line { Label = "其他" + kind, Tokens = rest });
            return lines;
        }

        public string Markdown(bool anonymousProjects = true, bool anonymousSources = true, bool includeCost = false)
        {
            var lines = new List<string>
            {
                title, "", interval, "",
                "- 总用量 · " + total.Tokens.ToString("N0", Invariant) + " Token",
                "- 活跃天数 · " + activeDays + " 天", "- 涉及项目 · " + projectCount + " 个"
            };
            if (includeCost)
                lines.Add("- API 等价估值 · USD " + total.Cost.ToString("N4", Invariant)
                          + (total.Unknown > 0 ? "（仅含已定价用量）" : ""));
            if (projects.Count > 0)
            {
                lines.AddRange(new[] { "", "## 项目分布", "" });
                lines.AddRange(projects.Select(item => item.Markdown(anonymousProjects)));
            }
            if (sources.Count > 0)
            {
                lines.AddRange(new[] { "", "## 来源分布", "" });
                lines.AddRange(sources.Select(item => item.Markdown(anonymousSources)));
            }
            return String.Join("\n", lines);
        }
    }
}
