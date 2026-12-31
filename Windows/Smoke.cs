using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace TokenBar
{
    sealed partial class Dashboard
    {
        static bool Near(double a, double b) => Math.Abs(a - b) <= 1e-8 + 1e-12 * Math.Max(1, Math.Abs(b));

        bool CheckCacheMetrics(Action<string> capture)
        {
            const string pid = "aaaa110000000001";
            string day = data.today;
            var sample = new Snapshot
            {
                today = day, detected = new[] { "claude", "codex" },
                sources = new[] { new RemoteSource { id = "srv", name = "测试来源", kind = "snapshot", enabled = true } },
                prices = new Dictionary<string, double[]> { { "*", new[] { 2d, 1, 1, 1 } }, { "partial", new[] { 2d, 1, .5, 0 } } },
                aliases = new Dictionary<string, string> { { "variant", "base" } },
                rows = new[]
                {
                    new object[] { day, "claude", "variant", "a", 1, 100, 10, 1000000, 2000000, "local", false, pid, 1000000, 2000000 },
                    new object[] { day, "claude", "partial", "b", 1, 100, 10, 1000000, 1000000, "local", false, "", 1000000, 1000000 },
                    new object[] { day, "codex", "unknown", "c", 1, 100, 10, 1000000, 0, "local", false, "", 1000000, 0 },
                    new object[] { day, "claude", "variant", "d", 1, 100, 10, 1000000, 0, "srv", false, "", 1000000, 0 },
                    new object[] { day, "claude", "variant", "e", 1, 100, 10, 1000000, 0 }
                }
            };
            sample.rows = Json.Deserialize<object[][]>(Json.Serialize(sample.rows));
            var rates = new Dictionary<string, double[]> { { "base", new[] { 3d, 1, .3, 6 } } };
            var cache = new Report(sample, Today, 1, null, null, 0, rates, "", null).Cache;
            if (cache.Reads != 5000000 || cache.Writes != 3000000 || cache.PricedReads != 2000000 || cache.PricedWrites != 2000000) return false;
            if (cache.Unverified != 2000000 || cache.Fallback != 1000000 || cache.Missing != 1000000) return false;
            if (cache.Coverage != .5 || !Near(cache.ReadDelta, 4.2) || cache.WriteDelta != -6 || !Near(cache.Delta.Value, -1.8)) return false;
            var scoped = new Report(sample, Today, 0, Today, "claude", 0, rates, "local", null, pid).Cache;
            if (scoped.Coverage != 1 || !Near(scoped.Delta.Value, -3.3)) return false;
            var zeros = new Dictionary<string, double[]> { { "variant", new double[4] } };
            var free = new Report(sample, Today, 0, null, null, 0, zeros, "", null, pid).Cache;
            if (free.Coverage != 1 || free.Delta != 0) return false;
            var empty = new Report(sample, Today, 0, null, null, 0, null, "", new HashSet<string>()).Cache;
            if (empty.Coverage.HasValue || empty.Delta.HasValue) return false;
            var huge = new CacheMetrics();
            var hugeRow = new object[] { day, "claude", "m", "", 1, 0, 0, long.MaxValue, long.MaxValue, "local", false, "", long.MaxValue, 0 };
            for (int i = 0; i < 2; i++) huge.Add(hugeRow, new double[4], PriceSource.Custom);
            if (huge.Reads != long.MaxValue || huge.Unverified != long.MaxValue || huge.Coverage != .5) return false;
            var original = data;
            data = sample;
            custom["base"] = rates["base"];
            projectScope = null;
            cacheDetails = true;
            expanded = true;
            page = "main";
            if (Current().Cache.Coverage != .5) return false;
            capture("cache");
            data = original;
            custom.Remove("base");
            cacheDetails = false;
            sample.prices.Clear();
            var missing = new Report(sample, Today, 0, null, null, 0, null, "", null, pid).Cache;
            return missing.Coverage == 0 && missing.Missing == 3000000 && !missing.Delta.HasValue;
        }

        bool CheckStatus()
        {
            var sample = new Snapshot
            {
                today = "2026-03-08",
                prices = new Dictionary<string, double[]> { { "*", new[] { 1d, 1d, 1d, 1d } } },
                aliases = new Dictionary<string, string> { { "variant", "base" } },
                rows = new[]
                {
                    new object[] { "2026-03-01", "codex", "variant", "private", 1, 9000000, 0, 0, 0 },
                    new object[] { "2026-03-02", "codex", "variant", "private", 1, 1000000, 0, 0, 0, "local", false, "aaaa110000000001" },
                    new object[] { "2026-03-08", "codex", "variant", "private", 1, 1000000, 500000, 100000, 50000, "local", false, "aaaa110000000001" },
                    new object[] { "2026-03-08", "claude", "other", "private", 1, 7, 0, 0, 0 },
                    new object[] { "2026-03-08", "codex", "variant", "private", 1, 100000, 0, 0, 0, "private-remote" },
                    new object[] { "2026-03-09", "codex", "variant", "private", 1, 9000000, 0, 0, 0 }
                }
            };
            var prices = new Dictionary<string, double[]> { { "base", new[] { 2d, 4d, 1d, 6d } } };
            var updated = new DateTime(2026, 3, 8, 15, 30, 0, DateTimeKind.Utc);
            var agents = new HashSet<string> { "codex" };
            if (!CheckDigest(sample, agents, prices)) return false;
            string path = Path.Combine(Path.GetTempPath(), Guid.NewGuid().ToString("N") + ".json");
            try
            {
                Dictionary<string, object> Read(string origin, HashSet<string> included)
                {
                    WriteStatus(path, sample.StatusSummary("Asia/Shanghai", updated, origin, included, prices));
                    return Json.Deserialize<Dictionary<string, object>>(File.ReadAllText(path));
                }
                var local = Read("local", agents);
                if (local.Count != 8 || File.ReadAllText(path).Contains("private")) return false;
                if ((string)local["date"] != "2026-03-08" || (string)local["updated_at"] != "2026-03-08T15:30:00Z") return false;
                if (Convert.ToInt64(local["today_tokens"]) != 1650000 || Convert.ToInt64(local["week_tokens"]) != 2650000) return false;
                if (!Near(Convert.ToDouble(local["today_cost_usd"]), 4.4) || !Near(Convert.ToDouble(local["week_cost_usd"]), 6.4)) return false;
                if (Convert.ToInt64(Read("", agents)["today_tokens"]) != 1750000) return false;
                if (Convert.ToInt64(Read("", new HashSet<string>())["week_tokens"]) != 0) return false;
                sample.today = "2026-03-09";
                updated = updated.AddMinutes(30);
                var monday = Read("", null);
                return Convert.ToInt64(monday["week_tokens"]) == 9000000 && Convert.ToInt64(monday["today_tokens"]) == 9000000;
            }
            finally { File.Delete(path); }
        }

        static bool CheckDigest(Snapshot sample, HashSet<string> agents, Dictionary<string, double[]> prices)
        {
            const string pid = "aaaa110000000001";
            var aliases = new Dictionary<string, string> { { pid, "演示项目" } };
            sample.projects = new Dictionary<string, ProjectInfo> { { pid, new ProjectInfo { name = "private" } } };
            sample.sources = new[]
            {
                new RemoteSource { id = "private-remote", name = "开发机", kind = "ssh", enabled = true,
                                   last_error = "private", endpoint = "dev@private", identity = "/private" }
            };
            UsageDigest Digest(ReportPeriod period, string origin = "") =>
                new UsageDigest(period, sample, "Asia/Shanghai", origin, agents, prices, aliases);
            var digest = Digest(ReportPeriod.ThisWeek);
            string expected = String.Join("\n", new[]
            {
                "# AI 用量周报", "", "2026-03-02 至 2026-03-08（Asia/Shanghai）", "",
                "- 总用量 · 2,750,000 Token", "- 活跃天数 · 2 天", "- 涉及项目 · 1 个", "",
                "## 项目分布", "", "- 项目 A · 2,650,000 Token", "- 未归类 · 100,000 Token", "",
                "## 来源分布", "", "- 来源 A · 2,650,000 Token", "- 来源 B · 100,000 Token"
            });
            if (digest.Markdown() != expected) return false;
            if (!Digest(ReportPeriod.ThisWeek, "local").Markdown(includeCost: true).Contains("USD 6.4000")) return false;
            string named = digest.Markdown(false, false, true);
            if (!named.Contains("演示项目") || !named.Contains("开发机") || !named.Contains("USD 6.6000")) return false;
            if (named.Contains("private") || named.Contains("variant") || named.Contains(pid)) return false;
            if (digest.Markdown(false).Contains("开发机") || digest.Markdown(true, false).Contains("演示项目")) return false;
            foreach (string unsafeName in new[] { "/private/path", "https://private/?q=1", "abcdef0123456789", "[private](x)",
                                                  "0123-4567-89ab-cdef", "0123 4567 89ab cdef", "PRIVATE", "PRIVATE-REMOTE" })
            {
                aliases[pid] = unsafeName;
                sample.sources[0].name = unsafeName;
                if (Digest(ReportPeriod.ThisWeek).Markdown(false) != expected) return false;
                if (Digest(ReportPeriod.ThisWeek).Markdown(true, false).Contains(unsafeName)) return false;
            }
            sample.sources[0].name = "private";
            if (Digest(ReportPeriod.ThisWeek).Markdown(true, false).Contains("private")) return false;
            if (!Digest(ReportPeriod.LastWeek).Markdown().Contains("2026-02-23 至 2026-03-01")) return false;
            if (!Digest(ReportPeriod.ThisMonth).Markdown().Contains("11,750,000 Token")) return false;
            var lastMonth = Digest(ReportPeriod.LastMonth);
            sample.today = "2024-03-01";
            if (!Digest(ReportPeriod.LastMonth).Markdown().Contains("2024-02-01 至 2024-02-29")) return false;
            sample.today = "2026-01-01";
            if (!Digest(ReportPeriod.ThisWeek).Markdown().Contains("2025-12-29 至 2026-01-01")) return false;
            sample.today = "2026-03-08";
            return lastMonth.IsEmpty && lastMonth.Markdown().Contains("2026-02-01 至 2026-02-28") && digest.Markdown() == expected;
        }

        bool CheckRemoteHealth()
        {
            var sample = new Snapshot
            {
                today = "2026-06-02",
                rows = new[]
                {
                    new object[] { "2026-06-02", "claude", "m", "", 1, 10, 2, 3, 4, "a" },
                    new object[] { "2026-06-02", "ext", "m", "", 1, 5, 0, 0, 0, "a" },
                    new object[] { "2026-06-01", "claude", "m", "", 1, 90, 0, 0, 0, "a" },
                    new object[] { "2026-06-02", "claude", "m", "", 1, 99, 0, 0, 0, "local" },
                    new object[] { "2026-06-02", "codex", "m", "", 1, long.MaxValue, 1, 0, 0, "b" }
                }
            };
            var tokens = sample.RemoteTodayTokens();
            if (tokens.Count != 2 || tokens["a"] != 24 || tokens["b"] != long.MaxValue) return false;
            var partialSource = Json.Deserialize<RemoteSource>(
                "{\"kind\":\"http\",\"enabled\":true,\"auto_sync\":false,\"last_sync\":100,\"last_attempt\":160," +
                "\"sync_status\":\"partial\",\"last_attempt_time\":\"06-02 00:00\",\"last_error\":\"warning\"}");
            if (!partialSource.IsOnlineSource || partialSource.last_sync != 100 || partialSource.last_attempt != 160) return false;
            if (partialSource.SyncLabel(86499) != "局部异常" || partialSource.SyncLabel(86500) != "局部异常 · 过期") return false;
            if (FormatSyncTime(partialSource.last_attempt, partialSource.last_attempt_time) != "06-02 00:00") return false;
            var legacy = Json.Deserialize<RemoteSource>("{\"kind\":\"ssh\",\"enabled\":true,\"last_sync\":0}");
            if (!legacy.IsOnlineSource || legacy.last_attempt != 0 || legacy.HasUsageData || legacy.SyncLabel(100) != "尚未同步") return false;
            legacy.last_sync = 100;
            if (!legacy.HasUsageData || legacy.SyncLabel(101) != "成功") return false;
            legacy.last_error = "timeout";
            if (legacy.SyncLabel(101) != "同步失败") return false;
            legacy.enabled = false;
            if (legacy.IsOnlineSource) return false;
            legacy.enabled = true;
            legacy.kind = "snapshot";
            return !legacy.IsOnlineSource;
        }

        // Same rows and expected totals as Tests/Check.swift. No live account data enters the poster.
        static AnnualSession CheckAnnualData()
        {
            var start = new DateTime(2026, 12, 28, 16, 0, 0, DateTimeKind.Utc);
            var end = new DateTime(2027, 1, 7, 16, 0, 0, DateTimeKind.Utc);
            var now = end.AddSeconds(-1);
            const string zone = "Asia/Shanghai";
            var first = AnnualWindow.Active(start, "2027-01-01", zone);
            var final = AnnualWindow.Active(now, "2027-01-07", zone);
            if (AnnualWindow.NextBoundaryUtc(start.AddSeconds(-1)) != start ||
                AnnualWindow.NextBoundaryUtc(start) != end || AnnualWindow.NextBoundaryUtc(end) != null ||
                AnnualWindow.Active(start.AddSeconds(-1), "2026-12-30", zone) != null ||
                AnnualWindow.Active(end, "2027-01-07", zone) != null ||
                first.DaysLeft != 10 || first.EndDay != "2026-12-29" || first.IsFinal ||
                !final.IsFinal || final.EndDay != "2026-12-31" || final.DaysLeft != 1 || final.ClosesAtUtc != end ||
                AnnualWindow.Active(start, "invalid", "UTC").EndDay != "2026-12-28" ||
                AnnualWindow.Active(now, "2026-12-30", zone).EndDay != "2026-12-30" ||
                !AnnualWindow.Active(start.AddDays(3), null, zone).IsFinal ||
                AnnualWindow.WeekdayIndex(new DateTime(2026, 1, 1)) != 3)
                throw new InvalidDataException("Annual availability or reporting date");

            var sample = new Snapshot {
                today = "2027-01-07",
                prices = new Dictionary<string, double[]> { { "*", new[] { 1d,1,1,1 } }, { "gpt-5", new[] { 2d,1,.5,1 } } },
                projects = new Dictionary<string, ProjectInfo> {
                    { "aaaaaaaaaaaaaaaa", new ProjectInfo { name = "本地项目", kind = "git", code = "aaaa" } },
                    { "bbbbbbbbbbbbbbbb", new ProjectInfo { name = "secret-host", kind = "dir", code = "bbbb" } },
                    { "cccccccccccccccc", new ProjectInfo { name = "云端项目", kind = "dir", code = "cccc" } }
                },
                sources = new[] { new RemoteSource { id = "srv-id", name = "Cloud Lab", enabled = true,
                                                    kind = "ssh", endpoint = "login@secret-host:22" } },
                rows = new[] {
                    new object[] { "2025-12-31","codex","gpt-5","before",1,999,0,0,0 },
                    new object[] { "2026-01-01","codex","gpt-5","private-session",1,60,20,20,0,"local",false,"aaaaaaaaaaaaaaaa",20,0 },
                    new object[] { "2026-01-02","codex","gpt-5","private-session",1,100,0,0,0,"srv-id",false,"bbbbbbbbbbbbbbbb" },
                    new object[] { "2026-01-03","qoder","auto","credits",1,0,0,0,0 },
                    new object[] { "2026-02-29","codex","bad","bad",1,999,0,0,0 },
                    new object[] { "2026-04-02","claude","claude-sonnet-4-6","",2,10,10,0,0 },
                    new object[] { "2026-07-01","qoder","auto","q",1,5,5,0,0 },
                    new object[] { "2026-12-30","private-agent","private-model","private-session",1,700,150,50,0,"srv-id",false,"cccccccccccccccc" },
                    new object[] { "2027-01-01","codex","future","after",1,999,0,0,0 }
                }
            };
            var teaser = AnnualBannerTeaser.Build(final, sample.rows, "srv-id", "Cloud Lab", null);
            var session = new AnnualSession(sample, final, zone, "srv-id", null, null, null);
            if (teaser.Tokens != 1000 || teaser.ActiveDays != 2 || session.SelectedScope != "srv-id" ||
                session.Summary.Total.Tokens != 1000 || session.Summary.HeaviestSession.Tokens != 900 ||
                !session.ScopeOptions.Select(o => o.Id).SequenceEqual(new[] { "", "local", "srv-id" }))
                throw new InvalidDataException("Annual source selection");
            var hidden = session.BuildExportModel();
            if (hidden.ScopeLabel != "来源 A" || hidden.CostText != null || hidden.TopAgents[0].Label != "其他智能体" ||
                hidden.TopModels[0].Label != "其他模型" || hidden.Quarters.Last().AgentName != "其他智能体" ||
                hidden.Markdown().Contains("Cloud Lab") || hidden.Markdown().Contains("云端项目"))
                throw new InvalidDataException("Annual default anonymization");
            session.AnonSources = session.AnonProjects = false;
            session.IncludeCost = true;
            var shared = session.BuildExportModel();
            if (shared.ScopeLabel != "Cloud Lab" || shared.CostText == null || !shared.Markdown().Contains("云端项目"))
                throw new InvalidDataException("Annual public labels");
            foreach (string secret in new[] { "private-", "login", "secret-host", "srv-id", "cccccccccccccccc" })
                if (shared.Markdown().Contains(secret) || hidden.Markdown().Contains(secret))
                    throw new InvalidDataException("Private annual export data");
            var reserved = new HashSet<string>(StringComparer.OrdinalIgnoreCase) { "server" };
            foreach (string value in new[] { "x/y", @"C:\test", "https://host", "192.0.2.1", "example.com",
                                              "ab-cd-ef-01-23", "**A**", "a\nb", "a\u202Eb", "[link]", "SERVER" })
                if (AnnualSummary.SafeName(value, reserved) != null) throw new InvalidDataException("Unsafe label");

            var early = new AnnualSummary(first, sample, zone, "", new HashSet<string> { "codex" }, null, null);
            var empty = new AnnualSummary(first, sample, zone, "missing", null, null, null);
            if (early.Total.Tokens != 200 || early.PeakDay.Day != "2026-01-01" ||
                !empty.IsEmpty || empty.ActiveDays != 0 || empty.TopAgents.Count != 0 || empty.Cache.Delta != null)
                throw new InvalidDataException("Annual empty or partial year");
            sample.rows[1][5] = 0;
            sample.projects.Clear();
            sample.prices["gpt-5"][0] = 0;
            if (session.SelectScope("local", end) || !session.SelectScope("local", now) ||
                session.Summary.Total.Tokens != 130 || !session.SelectScope("", now))
                throw new InvalidDataException("Annual frozen data or expiry");
            var s = session.Summary;
            if (s.Total.Tokens != 1130 || s.Total.Records != 6 || s.ActiveDays != 5 || s.SessionCount != 4 ||
                s.HeaviestSession.Tokens != 900 || s.PeakMonth != 12 || s.PeakDay.Day != "2026-12-30" ||
                s.LongestStreak != 2 || s.LongestStreakEnd != "2026-01-02" ||
                s.MonthlyTokens.Sum() != 1130 || s.WeekdayTokens.Sum() != 1130 ||
                !s.Quarters.Select(q => q.Tokens).SequenceEqual(new long[] { 200,20,10,900 }) ||
                s.LocalTokens != 130 || s.RemoteTokens != 1000 || s.AssignedTokens != 1100 ||
                s.UnassignedTokens != 30 || s.GitProjectCount != 1 || s.Cache.PricedReads != 20 ||
                s.Cache.Unverified != 50 || !Near(s.Cache.Delta ?? 0, .00003) || !Near(s.Total.Cost, .00128) ||
                !session.BuildExportModel().TopModels.Any(m => m.Label == "gpt-5"))
                throw new InvalidDataException("Annual totals or pricing");
            session.AnonSources = session.AnonProjects = true;
            session.IncludeCost = false;

            // Verify duplicate unknown agents and private models merge into single public labels.
            var dupSnap = new Snapshot {
                today = "2027-01-07",
                prices = sample.prices,
                rows = new[] {
                    new object[] { "2026-05-01","unknown-a","priv-1","s1",1,500,0,0,0 },
                    new object[] { "2026-05-02","unknown-b","priv-2","s2",1,300,0,0,0 },
                    new object[] { "2026-05-03","codex","gpt-5","s3",1,200,0,0,0 }
                }
            };
            var dupExport = new AnnualSummary(final, dupSnap, zone, "", null, null, null)
                .BuildExportModel(true, true, false, n => n.ToString(), v => "$" + v.ToString("0.00"));
            if (dupExport.TopAgents.Count(a => a.Label == "其他智能体") != 1 ||
                dupExport.TopAgents.First(a => a.Label == "其他智能体").Tokens != 800 ||
                dupExport.TopModels.Count(m => m.Label == "其他模型") != 1 ||
                dupExport.TopModels.First(m => m.Label == "其他模型").Tokens != 800)
                throw new InvalidDataException("Annual duplicate anonymous label merge");
            return session;
        }

        void CheckAnnual()
        {
            var session = CheckAnnualData();
            var now = AnnualWindow.CloseAtUtc.AddSeconds(-1);
            var area = new System.Drawing.Rectangle(-1366, -120, 1366, 768);
            foreach (double dpi in new[] { 1.0, 1.25, 1.5, 2.0 })
            {
                var bounds = AnnualSummaryWindow.ComputeBounds(area, dpi, dpi);
                if (bounds.Left < area.Left / dpi || bounds.Right > area.Right / dpi ||
                    bounds.Top < area.Top / dpi || bounds.Bottom > area.Bottom / dpi ||
                    bounds.Width > 720 || bounds.Height > 760 ||
                    Math.Abs(bounds.Left + bounds.Width / 2 - (area.Left + area.Width / 2) / dpi) > 1)
                    throw new InvalidDataException("Annual window bounds");
            }
            var host = new AnnualSummaryWindow(session, Logo, nowUtcProvider: () => now);
            try
            {
                session.StepPage(-1);
                for (int i = 0; i < 5; i++)
                {
                    if (session.Page != i) throw new InvalidDataException("Annual navigation");
                    host.RenderPageToPng(i, Path.Combine(Root, "..", $"annual-{i+1}-windows.png"));
                    session.StepPage(1);
                }
                if (session.Page != 4) throw new InvalidDataException("Annual page limit");
                var image = RenderAnnualPosterBitmap(session.BuildExportModel(), Logo);
                if (image.PixelWidth != 960 || image.PixelHeight != 1200) throw new InvalidDataException("Poster size");
                string target = Path.Combine(Root, "..", "annual-poster-windows.png");
                AtomicWritePng(target, image);
                AtomicWritePng(target, image);
            }
            finally { host.Close(); }
            expanded = false;
            page = "main";
            RecomputeAnnualBanner(now);
            if (!ShowCompactAnnualBanner()) throw new InvalidDataException("Missing annual banner");
            expanded = true;
            if (!ShowExpandedAnnualPill() || ShowCompactAnnualBanner()) throw new InvalidDataException("Expanded annual pill");
            RecheckAnnualWindow(AnnualWindow.CloseAtUtc);
            if (annualWindow != null || annualTeaser != null || ShowExpandedAnnualPill())
                throw new InvalidDataException("Expired annual banner");
        }

        int Smoke()
        {
            nowUtcProvider = () => AnnualWindow.CloseAtUtc;
            RecomputeAnnualBanner();
            if (!CheckRemoteHealth()) return 75;
            if (!CheckStatus()) return 76;
            if (prefs.zone != "UTC" || !prefs.chinese || !prefs.cost || prefs.fx != 7.25) return 8;
            if (!prefs.projectLabels || group != 3 || projectScope != null) return 11;
            var legacyPrefs = Json.Deserialize<Preferences>("{\"zone\":\"UTC\",\"chinese\":true}");
            if (legacyPrefs == null || !legacyPrefs.projectLabels) return 12;
            if (legacyPrefs.projectAliases == null || legacyPrefs.pinnedProjects == null ||
                legacyPrefs.projectAliases.Count != 0 || legacyPrefs.pinnedProjects.Count != 0) return 40;
            var offPrefs = Json.Deserialize<Preferences>("{\"projectLabels\":false}");
            if (offPrefs.projectLabels) return 13;
            if (custom.ContainsKey("bad") || !custom.ContainsKey("valid") || Count(99999950) != "1亿") return 9;
            prefs.zone = "Asia/Shanghai";
            data = Snapshot.Read("Asia/Shanghai").GetAwaiter().GetResult();
            if (Current().Sum.Tokens != 1500 || Math.Abs(Current().Sum.Cost - .0009) > 1e-8) return 1;
            string realPid = Snapshot.NormalizeProjectId(data.rows[0].Length > 11 ? data.rows[0][11] : null);
            if (realPid == "" || data.projects == null || !data.projects.ContainsKey(realPid)) return 14;

            if (Snapshot.NormalizeProjectId("0123456789abcdef") != "0123456789abcdef" ||
                Snapshot.NormalizeProjectId("0123456789ABCDEf") != "" ||
                Snapshot.NormalizeProjectId("0123456789abcde") != "" ||
                Snapshot.NormalizeProjectId(123) != "" || Snapshot.NormalizeProjectId(null) != "") return 15;
            var labels = new Dictionary<string, ProjectInfo>
            {
                { "aaaaaaaaaaaaaaaa", new ProjectInfo { name = "App", kind = "git", code = "aaaa" } },
                { "bbbbbbbbbbbbbbbb", new ProjectInfo { name = "App", kind = "git", code = "bbbb" } },
                { "cccccccccccccccc", new ProjectInfo { name = "Solo", kind = "dir", code = "cccc" } },
                { "dddddddddddddddd", new ProjectInfo { name = "", kind = "dir", code = "dddd" } }
            };
            if (Snapshot.ProjectLabel("", labels) != "未归类" ||
                Snapshot.ProjectLabel("aaaaaaaaaaaaaaaa", labels) != "App · aaaa" ||
                Snapshot.ProjectLabel("bbbbbbbbbbbbbbbb", labels) != "App · bbbb" ||
                Snapshot.ProjectLabel("cccccccccccccccc", labels) != "Solo" ||
                Snapshot.ProjectLabel("dddddddddddddddd", labels) != "项目 · dddd" ||
                Snapshot.ProjectLabel("eeeeeeeeeeeeeeee", labels) != "项目 · eeee") return 16;
            if (Snapshot.CleanProjectAlias(null) != "" ||
                Snapshot.CleanProjectAlias("  \t甲\u0007乙\u202E\u2066丙\u200F\u061C丁  ") != "甲乙丙丁" ||
                Snapshot.CleanProjectAlias(new string('x', 80)).Length != 64 ||
                Snapshot.CleanProjectAlias("   ") != "") return 41;
            var aliasMap = new Dictionary<string, string> { { "aaaaaaaaaaaaaaaa", "Mine" } };
            if (Snapshot.ProjectLabel("aaaaaaaaaaaaaaaa", labels, aliasMap) != "Mine" ||
                Snapshot.ProjectLabel("bbbbbbbbbbbbbbbb", labels, aliasMap) != "App") return 42;
            var clashAliases = new Dictionary<string, string>
            {
                { "aaaaaaaaaaaaaaaa", "Same" }, { "bbbbbbbbbbbbbbbb", "Same" }
            };
            if (Snapshot.ProjectLabel("aaaaaaaaaaaaaaaa", labels, clashAliases) != "Same · aaaa" ||
                Snapshot.ProjectLabel("bbbbbbbbbbbbbbbb", labels, clashAliases) != "Same · bbbb") return 43;
            var extraAliases = new Dictionary<string, string> { { "eeeeeeeeeeeeeeee", "New" } };
            if (Snapshot.ProjectLabel("eeeeeeeeeeeeeeee", labels, extraAliases) != "New") return 44;

            const string pGit = "0123456789abcdef", pDir = "1111111111111111";
            Func<long, long[], object[]> pad = (count, values) =>
            {
                var row = new List<object> { Today.ToString("yyyy-MM-dd"), "claude", "m-compat", "sess", count };
                row.AddRange(values.Cast<object>());
                return row.ToArray();
            };
            var r9 = pad(1, new long[] { 100, 50, 10, 5 });
            var r10 = new object[] { Today.ToString("yyyy-MM-dd"), "claude", "m-compat", "s1", 1, 100, 40, 10, 5, "local" };
            var r11 = new object[] { Today.ToString("yyyy-MM-dd"), "codex", "m-compat", "s2", 1, 100, 50, 10, 5, "local", false };
            var r12 = new object[] { Today.ToString("yyyy-MM-dd"), "codex", "m-compat", "s3", 1, 100, 50, 10, 5, "local", false, pGit };
            var rBad = new object[] { Today.ToString("yyyy-MM-dd"), "claude", "m-compat", "s4", 1, 10, 5, 0, 0, "local", false, "BAD-PID" };
            var compat = new Snapshot
            {
                today = data.today, rows = new[] { r9, r10, r11, r12, rBad },
                prices = data.prices, aliases = data.aliases, projects = new Dictionary<string, ProjectInfo>
                { { pGit, new ProjectInfo { name = "GitRepo", kind = "git", code = "0123" } } }
            };
            var cr = new Report(compat, Today, 0, null, null, 3, custom, "", null);
            if (cr.Groups[""].Tokens != 500 || cr.UnassignedTokens != 500 ||
                cr.AssignedTokens != 165 || cr.Sum.Tokens != 665 ||
                cr.Groups.Count != 2 || cr.Groups[pGit].Tokens != 165) return 17;

            var order = prefs.order.ToList();
            Move(order, new[] { "claude", "agy" }, 1, 0);
            if (order[0] != "agy" || order[1] != "codex") return 2;
            prefs.manual = true;
            if (Current().Sum.Tokens != 0) return 3;
            prefs.manual = false;
            source = "remote-1";
            if (Current().Sum.Tokens != 0) return 4;
            source = "";
            custom["*"] = new[] { 2d, 4d, 0d, 0d };
            if (Math.Abs(Current().Sum.Cost - .004) > 1e-8) return 68;
            custom["demo-model"] = new[] { 1d, 2d, 0d, 0d };
            if (Math.Abs(Current().Sum.Cost - .002) > 1e-8) return 5;
            // smoke.py provides an isolated profile and reads this value with the bundled CLI.
            if (Environment.GetEnvironmentVariable("TOKENBAR_SMOKE_STATUS") == "1")
            {
                lastZone = prefs.zone;
                lastCollectionUtc = DateTime.UtcNow;
                Save(true);
                lastCollectionUtc = null;
            }
            custom.Clear();
            group = 2;
            data.rows[0][3] = "abc";
            if (!Current().Groups.ContainsKey("claude\tabc")) return 10;

            var rows = new List<object[]>();
            int index = 0;
            foreach (string key in prefs.order)
            {
                // Keep synthetic input positive as the number of supported agents grows.
                long inputScale = (prefs.order.Count - index) * 30000L;
                for (int d = 0; d < 180; d++)
                {
                    if ((d + index) % 5 == 0) continue;
                    string pid = (d + index) % 6 == 0 ? "" : index % 3 == 0 ? pDir : pGit;
                    rows.Add(new object[]{Today.AddDays(-d).ToString("yyyy-MM-dd"),key,"demo-model",
                        "synthetic-0001",10,inputScale * (d % 9 + 1),2500,48000,0,"local",false,pid});
                }
                index++;
            }
            rows.Add(new object[] { data.today, "claude", "demo-model", "synthetic-0002", 2, 5000, 700, 8000, 0, "remote-1", false, "" });
            rows.Add(new object[] { data.today, "claude", "demo-model", "badpid", 1, 40, 10, 5, 0, "local", false, "ABCDEF0123456789" });
            data.rows = rows.ToArray();
            data.sources = new[]
            {
                new RemoteSource
                {
                    id = "remote-1", name = "测试云主机", kind = "ssh", enabled = true, auto_sync = true,
                    last_sync = 1767000000, last_attempt = 1767000000, sync_status = "success",
                    last_sync_time = "12-29 17:20", last_attempt_time = "12-29 17:20",
                    last_error = "", records = 2, endpoint = "dev@cloud-box",
                    port = 22, python = "python3", identity = ""
                }
            };
            data.projects = new Dictionary<string, ProjectInfo>
            {
                { pGit, new ProjectInfo { name = "TokenBar", kind = "git", code = "0123" } },
                { pDir, new ProjectInfo { name = "Notes", kind = "dir", code = "1111" } }
            };
            data.detected = prefs.order.Take(8).ToArray();
            group = 3; projectScope = null; agent = null; days = 7; selected = null; source = "";
            if (Current().RemoteTokens != 13700) return 6;
            group = 2;
            if (!Current().Groups.ContainsKey("remote-1\tclaude\tsynthetic-")) return 69;
            group = 3;
            source = "local";
            if (Current().RemoteTokens != 0) return 7;
            source = "";
            long globalToday = Current().Today.Tokens;
            long globalModelTokens = Current().Models.Values.Sum();
            var board = Current();
            if (board.ProjectCount != 2 || board.GitProjectCount != 1 || board.DirProjectCount != 1) return 18;
            if (board.Groups.Values.Sum(t => t.Tokens) != board.Sum.Tokens) return 19;
            double groupCost = board.Groups.Values.Sum(t => t.Cost);
            if (!Near(groupCost, board.Sum.Cost)) return 20;
            if (board.AssignedTokens + board.UnassignedTokens != board.Sum.Tokens ||
                board.GitTokens + board.DirTokens != board.AssignedTokens) return 21;
            var byTokens = board.OrderedGroups(3, false);
            var byCost = board.OrderedGroups(3, true);
            if (byTokens.Last().Key != "" || byCost.Last().Key != "") return 22;
            for (int i = 1; i < byCost.Count - 1; i++) if (byCost[i - 1].Value.Cost + 1e-12 < byCost[i].Value.Cost) return 23;
            for (int i = 1; i < byTokens.Count - 1; i++) if (byTokens[i - 1].Value.Tokens < byTokens[i].Value.Tokens) return 24;

            if (byTokens[0].Key != pGit || byCost[0].Key != pGit) return 45;
            prefs.pinnedProjects.Clear();
            TogglePinProject(pDir);
            if (prefs.pinnedProjects.Count != 1 || prefs.pinnedProjects[0] != pDir) return 46;
            TogglePinProject(pGit);
            if (prefs.pinnedProjects.Count != 2 || prefs.pinnedProjects[0] != pGit || prefs.pinnedProjects[1] != pDir) return 47;
            MovePinnedProject(pGit, -1);
            if (prefs.pinnedProjects[0] != pGit) return 48;
            MovePinnedProject(pDir, 1);
            if (prefs.pinnedProjects[1] != pDir) return 49;
            MovePinnedProject(pDir, -1);
            if (prefs.pinnedProjects[0] != pDir || prefs.pinnedProjects[1] != pGit) return 50;
            MovePinnedProject(pDir, -1);
            if (prefs.pinnedProjects[0] != pDir) return 51;
            MovePinnedProject(pGit, 1);
            if (prefs.pinnedProjects[1] != pGit) return 52;
            MovePinnedProject(pGit, 0);
            if (prefs.pinnedProjects[0] != pDir || prefs.pinnedProjects[1] != pGit) return 53;
            var pinnedOnly = board.OrderedGroups(3, false, prefs.pinnedProjects);
            var pinnedOnlyCost = board.OrderedGroups(3, true, prefs.pinnedProjects);
            if (pinnedOnly[0].Key != pDir || pinnedOnly[1].Key != pGit ||
                pinnedOnlyCost[0].Key != pDir || pinnedOnlyCost[1].Key != pGit ||
                pinnedOnly.Last().Key != "" || pinnedOnlyCost.Last().Key != "") return 54;
            prefs.pinnedProjects.Clear();
            prefs.pinnedProjects.Add(pDir);
            var pinnedTokens = board.OrderedGroups(3, false, prefs.pinnedProjects);
            var pinnedCost = board.OrderedGroups(3, true, prefs.pinnedProjects);
            if (pinnedTokens[0].Key != pDir || pinnedCost[0].Key != pDir) return 55;
            prefs.pinnedProjects.Add("ffffffffffffffff");
            var ghosted = board.OrderedGroups(3, false, prefs.pinnedProjects);
            if (ghosted.Count != board.Groups.Count || ghosted.Sum(kv => kv.Value.Tokens) != board.Sum.Tokens) return 56;
            prefs.pinnedProjects.Clear();
            prefs.pinnedProjects.Add(pDir);
            ClearPinnedProjects();
            if (prefs.pinnedProjects.Count != 0) return 57;

            prefs.projectAliases.Clear();
            SetProjectAlias(pDir, "  我的笔记\u0007  ");
            if (!prefs.projectAliases.ContainsKey(pDir) || prefs.projectAliases[pDir] != "我的笔记") return 58;
            if (Snapshot.ProjectLabel(pDir, data.projects, prefs.projectAliases) != "我的笔记") return 59;
            if (Snapshot.ProjectLabel(pGit, data.projects, prefs.projectAliases) != "TokenBar") return 60;
            SetProjectAlias(pDir, "");
            if (prefs.projectAliases.ContainsKey(pDir)) return 61;
            SetProjectAlias(pGit, "主力");
            SetProjectAlias(pDir, "笔记");
            ClearProjectAliases();
            if (prefs.projectAliases.Count != 0) return 62;
            SetProjectAlias(pGit, "abc");
            SetProjectAlias(pGit, "   ");
            if (prefs.projectAliases.Count != 0) return 63;
            SetProjectAlias("bad", "x");
            if (prefs.projectAliases.Count != 0) return 64;
            prefs.pinnedProjects.Clear();
            prefs.pinnedProjects.Add(pDir);
            OpenProjectManager(pGit);
            if (page != "projects" || editingProjectId != pGit) return 65;
            OpenProjectManager("bad");
            if (page != "projects" || editingProjectId != null) return 66;
            OpenProjectManager("");
            if (page != "projects" || editingProjectId != null) return 67;
            prefs.pinnedProjects.Clear();
            page = "main"; group = 3; editingProjectId = null;

            agent = "codex";
            FocusProject(pGit);
            if (projectScope != pGit || group != 0 || priorAgentBeforeProject != "codex" || agent != "codex") return 25;
            SelectGroup(0);
            if (agent != null || group != 0 || projectScope != pGit) return 26;
            var focused = Current();
            if (focused.Today.Tokens != globalToday || focused.Models.Values.Sum() != globalModelTokens ||
                focused.Groups.Values.Sum(t => t.Tokens) != focused.Sum.Tokens || focused.ProjectAgents[pGit].Count == 0) return 27;
            SelectGroup(3);
            if (projectScope != null || group != 3 || agent != "codex" || priorAgentBeforeProject != "") return 28;

            FocusProject("");
            if (projectScope != "" || group != 0) return 29;
            ValidateFilters();
            if (projectScope != "") return 30;
            ExitProject();
            if (projectScope != null || group != 3) return 31;

            days = 14; agent = "claude"; FocusProject(pGit);
            ChangeSource("remote-1");
            if (source != "remote-1" || days != 14 || group != 3 || agent != "claude" || projectScope != null) return 32;
            ChangeSource("local");
            if (source != "local" || days != 14 || group != 3 || projectScope != null) return 33;
            source = "";
            FocusProject(pGit);
            ChangeSource("local");
            if (projectScope != pGit) return 34;
            ChangeSource("");
            if (projectScope != pGit) return 35;

            var savedRows = data.rows;
            data.rows = savedRows.Where(r => Snapshot.NormalizeProjectId(r.Length > 11 ? r[11] : null) != pGit).ToArray();
            ValidateFilters();
            if (projectScope != null || group != 3) return 36;
            data.rows = savedRows;
            SelectAgents(new[] { "claude" });
            if (!prefs.manual || !prefs.selected.Contains("claude")) return 37;
            SelectAgents(null);
            if (prefs.manual) return 38;

            var priceSnap = new Snapshot
            {
                today = data.today,
                rows = new[]
                {
                    new object[] { data.today, "codex", "var-high", "s", 1, 1000000, 0, 0, 0, "local", false, "" },
                    new object[] { data.today, "codex", "unpriced-high", "s", 1, 1000000, 0, 0, 0, "local", false, "" }
                },
                prices = new Dictionary<string, double[]> { { "var-high", new[] { 9d, 9d, 9d, 9d } }, { "*", new[] { 0.5, 0, 0, 0 } } },
                aliases = new Dictionary<string, string>(),
                canonicalModels = new Dictionary<string, string> { { "var-high", "var" }, { "unpriced-high", "unpriced" } }
            };
            var priceCustom = new Dictionary<string, double[]> { { "var", new[] { 2d, 0d, 0d, 0d } } };
            var pr = new Report(priceSnap, Today, 0, null, null, 0, priceCustom, "", null);
            if (!Near(pr.Sum.Cost, 2.5) || pr.Sum.FallbackTokens != 1000000 || !Near(pr.Sum.FallbackCost, 0.5)) return 71;
            PriceSource ps;
            priceCustom["var-high"] = new[] { 0d, 0d, 0d, 0d };
            var zeroRate = Snapshot.ResolveRate(priceSnap, priceCustom, "var-high", out ps);
            if (ps != PriceSource.Custom || zeroRate[0] != 0) return 72;
            prefs.projectLabels = false;
            memoryLabels.Clear();
            memoryLabels[pGit] = new ProjectInfo { name = "MemoryOnly", kind = "git", code = "0123" };
            string savedName = data.projects[pGit].name;
            data.projects[pGit].name = "";
            var merged = Current();
            if (Snapshot.ProjectLabel(pGit, data.projects) != "MemoryOnly") return 39;
            data.projects[pGit].name = savedName;
            prefs.projectLabels = true;
            memoryLabels.Clear();

            // CDX-06: 64-bit clamped addition protection.
            if (Total.ClampedAdd(long.MaxValue - 10, 100) != long.MaxValue) return 73;
            // CDX-11: unknown third-party agent appears immediately and 180 agents render safely.
            var origRowsForAgents = data.rows;
            var customAgentRows = new List<object[]>(origRowsForAgents)
            {
                new object[] { data.today, "custom-remote-agent", "m", "s", 1, 10, 5, 0, 0, "local", false, "" }
            };
            data.rows = customAgentRows.ToArray();
            if (!VisibleAgents().Contains("custom-remote-agent")) return 74;
            var manyRows = new List<object[]>(origRowsForAgents);
            for (int i = 0; i < 180; i++)
                manyRows.Add(new object[] { data.today, "ext-agent-" + i, "m", "s" + i, 1, 10, 5, 0, 0, "local", false, "" });
            data.rows = manyRows.ToArray();
            page = "main"; Render(); UpdateLayout();
            data.rows = origRowsForAgents;

            source = "remote-1"; selected = Today; projectScope = null; agent = "codex";
            if (!AgentUsageHint("claude").Contains(13700L.ToString("N0") + " Token") ||
                !AgentUsageHint("codex").Contains("0 Token")) return 79;
            agent = null; projectScope = null; group = 3; days = 7; sortByCost = false; selected = null; source = "";
            int floatingCheck = CheckFloatingWindow();
            if (floatingCheck != 0) return floatingCheck;
            var views = new[]
            {
                new { name = "compact", page = "main", expand = false, g = 3, scope = (string)null },
                new { name = "expanded", page = "main", expand = true, g = 0, scope = (string)null },
                new { name = "settings", page = "settings", expand = true, g = 3, scope = (string)null },
                new { name = "floating", page = "floating", expand = true, g = 3, scope = (string)null },
                new { name = "zone", page = "zone", expand = true, g = 3, scope = (string)null },
                new { name = "prices", page = "prices", expand = true, g = 3, scope = (string)null },
                new { name = "remotes", page = "remotes", expand = true, g = 3, scope = (string)null },
                new { name = "projects", page = "main", expand = true, g = 3, scope = (string)null },
                new { name = "project-focus", page = "main", expand = true, g = 0, scope = pGit }
            };
            Action<string> capture = name =>
            {
                Render();
                if (name == "compact") Show();
                UpdateLayout();
                if (name == "compact" && !SystemParameters.HighContrast)
                {
                    var selector = canvas.Children.OfType<System.Windows.Controls.ComboBox>().Single();
                    selector.IsDropDownOpen = true;
                    selector.UpdateLayout();
                    var popup = selector.Template.FindName("PART_Popup", selector) as System.Windows.Controls.Primitives.Popup;
                    var border = popup?.Child as System.Windows.Controls.Border;
                    if (border == null || !popup.IsOpen || border.CornerRadius.TopLeft < 8 || !menuOpen)
                        throw new InvalidDataException("Source menu");
                    selector.IsDropDownOpen = false;
                }
                var bmp = new RenderTargetBitmap((int)Math.Ceiling(Width), (int)Math.Ceiling(Height), 96, 96, PixelFormats.Pbgra32);
                bmp.Render(frame);
                var enc = new PngBitmapEncoder();
                enc.Frames.Add(BitmapFrame.Create(bmp));
                using (var f = File.Create(Path.Combine(Root, "..", name + "-windows.png"))) enc.Save(f);
            };
            foreach (var view in views)
            {
                expanded = view.expand; page = view.page; group = view.g;
                projectScope = view.scope; agent = null;
                capture(view.name);
            }

            OpenReport();
            if (!anonymousProjects || !anonymousSources || includeCost || shareReport.IsEmpty) return 77;
            capture("report");
            if (!CheckCacheMetrics(capture)) return 78;
            prefs.projectAliases[pGit] = "主力项目";
            prefs.projectAliases[pDir] = "随手笔记";
            prefs.pinnedProjects.Clear();
            prefs.pinnedProjects.Add(pDir);
            expanded = true; page = "main"; group = 3; projectScope = null; agent = null; sortByCost = false; selected = null; days = 7; source = "";
            capture("projects-pinned");
            page = "projects"; editingProjectId = null;
            capture("project-manager");
            editingProjectId = pGit; Render();
            editingProjectId = null; prefs.projectAliases.Clear(); prefs.pinnedProjects.Clear();
            CheckAnnual();
            Close(); return 0;
        }

        static int CheckFloatingWindow()
        {
            var legacy = new Preferences { badgeVersion = 0, badge = false, badgeEdge = "bottom", badgeX = 1800, badgeY = 1000 };
            if (!NormalizeFloatingPrefs(legacy)) return 80;
            if (legacy.badgeVersion != 2 || !legacy.badge || legacy.badgeEdge != "right" || !Near(legacy.badgeEdgeRatio, 0.24) ||
                !legacy.badgeAutoHide || legacy.badgeHoverOpen || !legacy.hotkeyEnabled) return 81;
            legacy.badge = false;
            if (NormalizeFloatingPrefs(legacy) || legacy.badge) return 82;

            var wa = new Rect(0, 0, 1920, 1040);
            var tuckedRight = TokenBar.Badge.ComputeTuckedRect(wa, "right", 0.24);
            if (tuckedRight.Width != TokenBar.Badge.TabThickness || tuckedRight.Height != TokenBar.Badge.TabLength ||
                tuckedRight.Right != 1920 || tuckedRight.Top < 44 || tuckedRight.Top >= 320) return 83;

            var snapRight = TokenBar.Badge.SnapAfterDrag(wa, new Rect(1795, 220, 120, 34));
            if (snapRight.Edge != "right") return 84;
            var snapLeft = TokenBar.Badge.SnapAfterDrag(wa, new Rect(8, 220, 120, 34));
            if (snapLeft.Edge != "left") return 85;
            var snapTop = TokenBar.Badge.SnapAfterDrag(wa, new Rect(800, 6, 120, 34));
            if (snapTop.Edge != "top") return 86;
            var snapCenter = TokenBar.Badge.SnapAfterDrag(wa, new Rect(900, 500, 120, 34));
            if (snapCenter.Edge != "free") return 87;
            var snapBottom = TokenBar.Badge.SnapAfterDrag(wa, new Rect(900, 1000, 120, 34));
            if (snapBottom.Edge != "free" || snapBottom.Y + 34 > wa.Bottom) return 88;

            var upperBadge = new Rect(1790, 232, 130, 34);
            var below = ComputePanelPlacement(wa, 580, 443, upperBadge, "right");
            if (below.OpenUpward || below.Top < upperBadge.Bottom || below.Top + 443 > wa.Bottom || below.Left + 580 > wa.Right) return 89;

            var lowerBadge = new Rect(1790, 960, 130, 34);
            var above = ComputePanelPlacement(wa, 580, 443, lowerBadge, "right");
            if (!above.OpenUpward || above.Top + 443 > lowerBadge.Top || above.Top < wa.Top) return 90;

            var noBadge = ComputePanelPlacement(wa, 580, 443, null, "right");
            if (noBadge.OpenUpward || noBadge.Top != wa.Top + 14 || noBadge.Left != wa.Right - 580 - 16) return 91;
            return 0;
        }
    }
}
