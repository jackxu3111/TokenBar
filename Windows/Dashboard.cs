using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Net.Http;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using Forms = System.Windows.Forms;

namespace TokenBar
{
    public sealed class Preferences
    {
        public bool chinese, yuan, cost, manual, badge = true;
        public int badgeVersion;
        public double badgeX = -1, badgeY = -1;
        public string badgeEdge = "right";
        public double badgeEdgeRatio = 0.24;
        public bool badgeAutoHide = true, badgeLocked, badgeHoverOpen, hotkeyEnabled = true;
        public string zone = "Asia/Shanghai", fxDate = "";
        public double transparency = .56, fx;
        public DateTime checkedUtc;
        public List<string> order = new List<string>(Dashboard.Names.Keys);
        public List<string> selected = new List<string>();
        public bool projectLabels = true;
        public Dictionary<string, string> projectAliases = new Dictionary<string, string>();
        public List<string> pinnedProjects = new List<string>();
    }

    sealed partial class Dashboard : Window
    {
        internal static readonly Dictionary<string, string> Names = new Dictionary<string, string> {
            {"claude","Claude Code"},{"codex","Codex"},{"grokbuild","Grok Build"},{"opencode","OpenCode"},
            {"agy","Antigravity"},{"copilot","GitHub Copilot"},{"codebuddy","CodeBuddy"},{"workbuddy","WorkBuddy"},
            {"qoder","Qoder CLI"},{"gemini","Gemini CLI"},{"claude-desktop","Claude Desktop"},{"zcode","ZCode"},
            {"minimax-code","MiniMax Code"},{"muse","Muse"},{"mistral-vibe","Mistral Vibe"},{"kimi","Kimi"},
            {"pi","Pi"},{"omp","OMP"},{"openclaw","OpenClaw"}
        };
        static string NameOf(string key) => Names.TryGetValue(key, out var value) ? value : key;
        static string Root => AppDomain.CurrentDomain.BaseDirectory;
        static readonly string Folder = Path.Combine(Environment.GetEnvironmentVariable("LOCALAPPDATA") ??
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "TokenBar");
        static readonly JavaScriptSerializer Json = new JavaScriptSerializer();
        static readonly HttpClient Client = new HttpClient { Timeout = TimeSpan.FromSeconds(9) };
        readonly Forms.NotifyIcon tray = new Forms.NotifyIcon();
        readonly DispatcherTimer poll = new DispatcherTimer { Interval = TimeSpan.FromSeconds(120) };
        readonly Preferences prefs;
        readonly Dictionary<string, double[]> custom;
        readonly bool smoke;
        Snapshot data = new Snapshot
        {
            rows = new object[0][],
            detected = new string[0],
            prices = new Dictionary<string, double[]>(),
            aliases = new Dictionary<string, string>(),
            canonicalModels = new Dictionary<string, string>(),
            sources = new RemoteSource[0],
            warnings = new string[0],
            projects = new Dictionary<string, ProjectInfo>(),
            today = DateTime.Today.ToString("yyyy-MM-dd")
        };
        string source = "", agent = null, page = "main", error = "", sync = "", lastZone = "";
        string projectScope = null, priorAgentBeforeProject = "", editingProjectId = null;
        int days = 7, group = 3;
        bool expanded, byCost, busy, dragging, sortByCost, labelClearPending, dialogOpen, syncingRemotes;
        bool refreshQueued, refreshQueueForce;
        int refreshGen = 0;
        readonly Dictionary<string, ProjectInfo> memoryLabels = new Dictionary<string, ProjectInfo>();
        DateTime? selected;
        DateTime? lastCollectionUtc;
        DateTime Today => DateTime.ParseExact(data.today, "yyyy-MM-dd", CultureInfo.InvariantCulture);
        HashSet<string> Included => prefs.manual ? new HashSet<string>(prefs.selected) : null;
        RemoteSource[] AllSources() => data.sources ?? new RemoteSource[0];
        RemoteSource[] ActiveSources() => AllSources().Where(s => s.enabled).ToArray();
        string SourceName(string id)
        {
            if (String.IsNullOrEmpty(id)) return "全部来源";
            if (id == "local") return "仅本机";
            var found = AllSources().FirstOrDefault(s => s.id == id);
            return found != null ? found.name : id;
        }
        internal Func<DateTime> nowUtcProvider = () => DateTime.UtcNow;
        AnnualWindow annualWindow;
        AnnualBannerTeaser annualTeaser;
        AnnualSummaryWindow annualWindowHost;
        bool ShowCompactAnnualBanner() => !expanded && page == "main" && annualWindow != null && annualTeaser != null;
        bool ShowExpandedAnnualPill() => expanded && page == "main" && annualWindow != null;
        internal void RecomputeAnnualBanner(DateTime? nowUtc = null)
        {
            DateTime now = nowUtc ?? nowUtcProvider();
            annualWindow = AnnualWindow.Active(now, data != null ? data.today : null, String.IsNullOrEmpty(lastZone) ? prefs.zone : lastZone);
            if (annualWindow != null)
            {
                string label = source == "local" ? "仅本机" : String.IsNullOrEmpty(source) ? "全部来源" : SourceName(source);
                annualTeaser = AnnualBannerTeaser.Build(annualWindow, data != null ? data.rows : null, source, label, Included);
            }
            else
            {
                annualTeaser = null;
            }
        }
        internal void OpenAnnualSummaryWindow(DateTime? nowUtc = null)
        {
            DateTime now = nowUtc ?? nowUtcProvider();
            RecomputeAnnualBanner(now);
            if (annualWindow == null)
            {
                CloseAnnualWindowHost();
                return;
            }
            if (annualWindowHost != null)
            {
                annualWindowHost.PositionOnScreen(anchor);
                annualWindowHost.Activate();
                return;
            }
            var session = new AnnualSession(
                data,
                annualWindow,
                String.IsNullOrEmpty(lastZone) ? prefs.zone : lastZone,
                source,
                Included,
                custom,
                prefs.projectAliases,
                prefs.chinese,
                prefs.yuan,
                prefs.fx
            );
            var win = new AnnualSummaryWindow(
                session,
                Logo,
                () => AnnualWindow.Active(nowUtcProvider(), data != null ? data.today : null, String.IsNullOrEmpty(lastZone) ? prefs.zone : lastZone) != null,
                nowUtcProvider
            );
            win.Closed += (s, e) => { annualWindowHost = null; };
            annualWindowHost = win;
            if (!smoke && IsVisible && preview) Dismiss();
            win.PositionOnScreen(anchor);
            win.Show();
            win.Activate();
        }
        void CloseAnnualWindowHost()
        {
            var win = annualWindowHost;
            annualWindowHost = null;
            if (win != null) win.Close();
        }
        internal void RecheckAnnualWindow(DateTime? nowUtc = null)
        {
            DateTime now = nowUtc ?? nowUtcProvider();
            bool hadCompact = ShowCompactAnnualBanner();
            RecomputeAnnualBanner(now);
            if (annualWindow == null) CloseAnnualWindowHost();
            if (IsVisible && page == "main" && (ShowCompactAnnualBanner() != hadCompact || annualWindow == null)) Render();
            ScheduleAnnualBoundaryTimer();
        }
        Report Current()
        {
            var merged = data.projects != null
                ? new Dictionary<string, ProjectInfo>(data.projects)
                : new Dictionary<string, ProjectInfo>();
            if (!prefs.projectLabels)
            {
                foreach (var kv in memoryLabels)
                {
                    ProjectInfo current;
                    if (!merged.TryGetValue(kv.Key, out current) || current == null || String.IsNullOrEmpty(current.name))
                    {
                        string kind = current != null && !String.IsNullOrEmpty(current.kind) ? current.kind : kv.Value.kind;
                        string code = current != null && !String.IsNullOrEmpty(current.code) ? current.code : kv.Value.code;
                        merged[kv.Key] = new ProjectInfo { name = kv.Value.name, kind = kind, code = code };
                    }
                }
            }
            data.projects = merged;
            return new Report(data, Today, days, selected, agent, group, custom, source, Included, projectScope, sortByCost);
        }
        string[] Available() => data.rows.Select(r => (string)r[1]).Concat(data.detected).Distinct().ToArray();
        string[] VisibleAgents()
        {
            var keys = source == "" ? (prefs.manual ? prefs.selected.ToArray() : Available()) : data.rows.Where(r => (r.Length > 9 ? (string)r[9] : "local") == source)
                .Select(r => (string)r[1]).Concat(source == "local" ? data.detected : new string[0]).Distinct().ToArray();
            var filtered = keys.Where(k => !prefs.manual || prefs.selected.Contains(k)).ToArray();
            var ordered = prefs.order.Where(k => filtered.Contains(k)).ToList();
            foreach (var k in filtered)
            {
                if (!ordered.Contains(k)) ordered.Add(k);
            }
            return ordered.ToArray();
        }
        string Money(double n, bool unit = false)
        {
            bool cny = prefs.yuan && prefs.fx > 0;
            return (cny ? "¥" : "$") + (n * (cny ? prefs.fx : 1)).ToString(unit ? "0.00######" : "N2", CultureInfo.InvariantCulture);
        }
        string Count(long n)
        {
            var units = prefs.chinese ? new[] { "亿", "万" } : new[] { "B", "M", "K" };
            var sizes = prefs.chinese ? new[] { 1e8, 1e4 } : new[] { 1e9, 1e6, 1e3 };
            if (prefs.chinese && n >= 99999950 && n < 100000000) return "1亿";
            for (int i = 0; i < sizes.Length; i++) if (n >= sizes[i])
                return (n / sizes[i]).ToString("0.##", CultureInfo.InvariantCulture) + units[i];
            return n.ToString("N0");
        }
        T Load<T>(string file) where T : new()
        {
            try
            {
                string path = Path.Combine(Folder, file + ".json");
                if (File.Exists(path)) return Json.Deserialize<T>(File.ReadAllText(path)) ?? new T();
            }
            catch (Exception) { error = "偏好文件无法读取"; }
            return new T();
        }
        void Save(bool prices = false)
        {
            if (prices) PublishStatus();
            if (smoke) return;
            try
            {
                string path = Path.Combine(Folder, prices ? "prices.json" : "preferences.json");
                File.WriteAllText(path + ".tmp", Json.Serialize(prices ? (object)custom : prefs));
                if (File.Exists(path)) File.Replace(path + ".tmp", path, null); else File.Move(path + ".tmp", path);
            }
            catch (IOException) { error = "无法保存设置"; }
            catch (UnauthorizedAccessException) { error = "无权保存设置"; }
        }

        void PublishStatus()
        {
            if (!lastCollectionUtc.HasValue || lastZone != prefs.zone) return;
            WriteStatus(Path.Combine(Folder, "status.json"),
                        data.StatusSummary(lastZone, lastCollectionUtc.Value, source, Included, custom));
        }

        void WriteStatus(string path, object summary)
        {
            string temp = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
            try
            {
                File.WriteAllText(temp, Json.Serialize(summary));
                if (File.Exists(path)) File.Replace(temp, path, null);
                else File.Move(temp, path);
            }
            catch (Exception ex) when (ex is IOException || ex is UnauthorizedAccessException || ex is InvalidOperationException)
            {
                if (String.IsNullOrEmpty(error)) error = "无法保存本地用量摘要";
            }
            finally
            {
                try { File.Delete(temp); }
                catch (IOException) { }
                catch (UnauthorizedAccessException) { }
            }
        }

        internal static bool NormalizeFloatingPrefs(Preferences p)
        {
            if (p.badgeVersion < 2)
            {
                p.badgeVersion = 2;
                p.badge = true;
                p.badgeEdge = "right";
                p.badgeEdgeRatio = 0.24;
                p.badgeX = -1;
                p.badgeY = -1;
                p.badgeAutoHide = true;
                p.badgeLocked = false;
                p.badgeHoverOpen = false;
                p.hotkeyEnabled = true;
                return true;
            }
            if (p.badgeEdge != "right" && p.badgeEdge != "left" && p.badgeEdge != "top" && p.badgeEdge != "free")
                p.badgeEdge = "right";
            if (double.IsNaN(p.badgeEdgeRatio) || double.IsInfinity(p.badgeEdgeRatio))
                p.badgeEdgeRatio = 0.24;
            else
                p.badgeEdgeRatio = Math.Max(0.06, Math.Min(0.88, p.badgeEdgeRatio));
            return false;
        }

        public Dashboard(bool testing)
        {
            smoke = testing;
            Directory.CreateDirectory(Folder);
            prefs = Load<Preferences>("preferences");
            custom = Load<Dictionary<string, double[]>>("prices");
            if (!File.Exists(Path.Combine(Folder, "preferences.json")))
            {
                var old = Load<Dictionary<string, string>>("options");
                if (old.ContainsKey("zone") && Zones.Contains(old["zone"])) prefs.zone = old["zone"];
                prefs.chinese = old.ContainsKey("chinese") && old["chinese"] == "1";
                prefs.yuan = old.ContainsKey("yuan") && old["yuan"] == "1";
                prefs.cost = old.ContainsKey("cost") && old["cost"] == "1";
                if (old.ContainsKey("fx")) double.TryParse(old["fx"], NumberStyles.Float, CultureInfo.InvariantCulture, out prefs.fx);
            }
            bool migratedFloating = NormalizeFloatingPrefs(prefs);
            if (migratedFloating && !testing) Save();
            prefs.order = (prefs.order ?? new List<string>()).Where(k => !String.IsNullOrEmpty(k))
                .Concat(Names.Keys).Distinct().ToList();
            prefs.selected = (prefs.selected ?? new List<string>()).Where(k => !String.IsNullOrEmpty(k)).Distinct().ToList();
            if (prefs.projectAliases == null) prefs.projectAliases = new Dictionary<string, string>();
            var cleanedAliases = new Dictionary<string, string>();
            foreach (var kv in prefs.projectAliases)
            {
                string pid = Snapshot.NormalizeProjectId(kv.Key);
                if (pid == "") continue;
                string name = Snapshot.CleanProjectAlias(kv.Value);
                if (String.IsNullOrEmpty(name)) continue;
                cleanedAliases[pid] = name;
            }
            prefs.projectAliases = cleanedAliases;
            prefs.pinnedProjects = (prefs.pinnedProjects ?? new List<string>())
                .Where(p => Snapshot.NormalizeProjectId(p) != "").Distinct().ToList();
            foreach (var key in custom.Where(k => k.Value == null || k.Value.Length != 4 ||
                k.Value.Any(v => !(v >= 0 && v < 1e9))).Select(k => k.Key).ToList())
            {
                custom.Remove(key);
                error = "已忽略无效的模型单价";
            }
            if (!Zones.Contains(prefs.zone)) prefs.zone = "Asia/Shanghai";
            if (prefs.transparency < .2 || prefs.transparency > .8) prefs.transparency = .56;
            Title = "TokenBar"; WindowStyle = WindowStyle.None; AllowsTransparency = true;
            Background = Brushes.Transparent; ResizeMode = ResizeMode.NoResize; ShowInTaskbar = false; Topmost = true;
            FontFamily = new FontFamily("Segoe UI, Microsoft YaHei UI"); FontSize = 13;
            ShowActivated = false; WindowStartupLocation = WindowStartupLocation.Manual;
            Content = frame;
            PreviewKeyDown += (s, e) =>
            {
                if (e.Key == Key.Escape && page == "projects" && !String.IsNullOrEmpty(editingProjectId))
                {
                    editingProjectId = null; Render(); e.Handled = true; return;
                }
                if (e.Key == Key.Escape) Dismiss();
            };
            PreviewMouseDown += (s, e) => { if (!IsActive) Activate(); };
            Deactivated += (s, e) => { if (!smoke && !menuOpen && !dialogOpen) Dismiss(); };
            Closed += (s, e) => { CloseAnnualWindowHost(); UnregisterHotKeySafe(); UnsubscribeSystemEvents(); badge?.Close(); tray.Dispose(); poll.Stop(); hover.Stop(); };
            RecomputeAnnualBanner();
            if (!testing) InitTray();
        }
        void FocusProject(string pid)
        {
            if (projectScope == null) priorAgentBeforeProject = agent ?? "";
            projectScope = Snapshot.NormalizeProjectId(pid);
            group = 0;
        }
        void ExitProject()
        {
            if (projectScope == null) return;
            projectScope = null;
            group = 3;
            agent = priorAgentBeforeProject != "" && VisibleAgents().Contains(priorAgentBeforeProject) ? priorAgentBeforeProject : null;
            priorAgentBeforeProject = "";
        }
        void SelectGroup(int target)
        {
            if (projectScope != null)
            {
                if (target == 3) { ExitProject(); return; }
                if (target == 0) { agent = null; group = 0; return; }
            }
            group = target;
        }
        void ValidateFilters()
        {
            if (agent != null && !VisibleAgents().Contains(agent)) agent = null;
            if (String.IsNullOrEmpty(projectScope)) return;
            string pid = projectScope;
            bool found = data.rows.Any(r =>
            {
                string app = (string)r[1];
                if (Included != null && !Included.Contains(app)) return false;
                string origin = r.Length > 9 && r[9] != null ? r[9].ToString() : "local";
                if (source != "" && origin != source) return false;
                return Snapshot.NormalizeProjectId(r.Length > 11 ? r[11] : null) == pid;
            });
            if (!found) ExitProject();
        }
        void RestoreMemoryLabels(Snapshot loaded)
        {
            if (loaded.projects == null) loaded.projects = new Dictionary<string, ProjectInfo>();
            foreach (var key in loaded.projects.Keys.ToList())
            {
                var info = loaded.projects[key];
                if (info == null) continue;
                if (!String.IsNullOrEmpty(info.name))
                    memoryLabels[key] = new ProjectInfo { name = info.name, kind = info.kind, code = info.code };
                else
                {
                    ProjectInfo prev;
                    if (memoryLabels.TryGetValue(key, out prev) && !String.IsNullOrEmpty(prev.name))
                        loaded.projects[key] = new ProjectInfo { name = prev.name, kind = info.kind, code = info.code };
                }
            }
            foreach (var row in loaded.rows)
            {
                string pid = Snapshot.NormalizeProjectId(row.Length > 11 ? row[11] : null);
                if (pid == "" || loaded.projects.ContainsKey(pid)) continue;
                ProjectInfo prev;
                if (memoryLabels.TryGetValue(pid, out prev))
                    loaded.projects[pid] = new ProjectInfo { name = prev.name, kind = prev.kind, code = prev.code };
            }
        }
        void SetProjectLabels(bool enabled)
        {
            if (prefs.projectLabels == enabled) return;
            prefs.projectLabels = enabled;
            if (!enabled) { memoryLabels.Clear(); labelClearPending = true; }
            Save(); Render();
            _ = RefreshUsage();
        }
        string ProjectAutoName(string pid)
        {
            if (String.IsNullOrEmpty(pid)) return "未归类";
            ProjectInfo info = null;
            if (data.projects != null) data.projects.TryGetValue(pid, out info);
            if (info != null && !String.IsNullOrEmpty(info.name)) return info.name;
            string code = info != null && !String.IsNullOrEmpty(info.code) ? info.code : pid.Substring(0, Math.Min(4, pid.Length));
            return "项目 · " + code;
        }
        void SetProjectAlias(string pid, string raw)
        {
            pid = Snapshot.NormalizeProjectId(pid);
            if (pid == "") return;
            string name = Snapshot.CleanProjectAlias(raw);
            if (String.IsNullOrEmpty(name)) prefs.projectAliases.Remove(pid);
            else prefs.projectAliases[pid] = name;
            Save();
        }
        void ClearProjectAliases()
        {
            prefs.projectAliases.Clear();
            Save();
        }
        bool IsProjectPinned(string pid)
        {
            return pid != null && prefs.pinnedProjects.Contains(pid);
        }
        void TogglePinProject(string pid)
        {
            pid = Snapshot.NormalizeProjectId(pid);
            if (pid == "") return;
            if (prefs.pinnedProjects.Contains(pid)) prefs.pinnedProjects.Remove(pid);
            else prefs.pinnedProjects.Insert(0, pid);
            Save();
        }
        void MovePinnedProject(string pid, int delta)
        {
            if (delta != -1 && delta != 1) return;
            int i = prefs.pinnedProjects.IndexOf(pid);
            if (i < 0) return;
            int j = i + delta;
            if (j < 0 || j >= prefs.pinnedProjects.Count) return;
            prefs.pinnedProjects.RemoveAt(i);
            prefs.pinnedProjects.Insert(j, pid);
            Save();
        }
        void ClearPinnedProjects()
        {
            prefs.pinnedProjects.Clear();
            Save();
        }
        void OpenProjectManager(string editPid = null)
        {
            page = "projects";
            string normalized = editPid != null ? Snapshot.NormalizeProjectId(editPid) : "";
            editingProjectId = normalized != "" ? normalized : null;
            Render();
        }
        Task ReloadAfterRemoteAsync()
        {
            return RefreshUsage(false, false);
        }
        async Task<SyncFeedback> SyncRemotesAsync(string id = null, bool dueOnly = false)
        {
            if (syncingRemotes || smoke)
                return new SyncFeedback { Ok = false, IsError = false, Message = smoke ? "预览模式不支持同步" : "正在同步远程来源，请稍候" };
            syncingRemotes = true;
            try
            {
                var args = new List<string> { "sync" };
                if (!String.IsNullOrEmpty(id)) args.Add(id);
                else if (dueOnly) args.Add("--due-only");
                int onlineCount = ActiveSources().Count(s => s.kind != "snapshot");
                int timeoutMs = !String.IsNullOrEmpty(id) ? 45000 : Math.Min(300000, Math.Max(60000, onlineCount * 30000 + 15000));
                var res = await RemoteClient.RunAsync(args.ToArray(), null, timeoutMs);
                bool updated = res.ContainsKey("updated") && Convert.ToBoolean(res["updated"]);
                if (updated || !String.IsNullOrEmpty(id))
                    await RefreshUsage(false, false);
                bool ok = res.ContainsKey("ok") && Convert.ToBoolean(res["ok"]);
                if (!ok)
                {
                    string err = res.ContainsKey("error") ? Convert.ToString(res["error"]) : "远程同步失败";
                    if (!String.IsNullOrEmpty(id)) error = err;
                    return new SyncFeedback { Ok = false, IsError = true, Message = err };
                }
                var syncedList = res.ContainsKey("synced") ? res["synced"] as System.Collections.ArrayList : null;
                int syncedCount = syncedList != null ? syncedList.Count : 0;
                var errDict = res.ContainsKey("errors") ? res["errors"] as Dictionary<string, object> : null;
                int errCount = errDict != null ? errDict.Count : 0;
                int attempted = res.ContainsKey("attempted") ? Convert.ToInt32(res["attempted"]) : (syncedCount + errCount);
                if (attempted == 0)
                    return new SyncFeedback { Ok = true, IsError = false, Message = "没有可同步的已启用在线来源" };
                if (errCount == 0)
                    return new SyncFeedback { Ok = true, IsError = false, Message = $"已完成同步（{syncedCount} 个来源）" };
                if (syncedCount == 0)
                {
                    string firstErr = errDict.OrderBy(kv => kv.Key, StringComparer.Ordinal).Select(kv => Convert.ToString(kv.Value)).FirstOrDefault() ?? "远程同步失败";
                    string msg = !String.IsNullOrEmpty(id) ? firstErr : $"同步失败（{errCount} 个来源）：{firstErr}";
                    if (!String.IsNullOrEmpty(id)) error = msg;
                    return new SyncFeedback { Ok = false, IsError = true, Message = msg };
                }
                return new SyncFeedback { Ok = false, IsError = true, Message = $"同步完成：成功 {syncedCount} 个，失败 {errCount} 个" };
            }
            catch (Exception)
            {
                string msg = "远程同步失败";
                if (!String.IsNullOrEmpty(id)) error = msg;
                return new SyncFeedback { Ok = false, IsError = true, Message = msg };
            }
            finally
            {
                syncingRemotes = false;
                if (IsVisible && (page == "main" || page == "remotes") && !dragging && Mouse.Captured == null) Render();
            }
        }
        async Task RefreshUsage(bool force = false, bool allowAutoRemoteSync = true)
        {
            if (busy)
            {
                refreshQueued = true;
                if (force) refreshQueueForce = true;
                if (!prefs.projectLabels) labelClearPending = true;
                return;
            }
            bool persist = prefs.projectLabels && !labelClearPending;
            labelClearPending = false;
            refreshQueued = false;
            bool queuedForce = refreshQueueForce;
            refreshQueueForce = false;
            bool effectiveForce = force || queuedForce;
            busy = true;
            int gen = ++refreshGen;
            string zone = prefs.zone;
            try
            {
                var loaded = await Snapshot.Read(zone, persist);
                if (gen != refreshGen || zone != prefs.zone || persist != prefs.projectLabels || labelClearPending) return;
                if (loaded.sources == null) loaded.sources = new RemoteSource[0];
                if (!persist) RestoreMemoryLabels(loaded);
                data = loaded; lastZone = zone;
                if (data.rows == null) data.rows = new object[0][];
                if (data.warnings == null) data.warnings = new string[0];
                sync = loaded.clock ?? "";
                if (TimeSpan.TryParse(sync, out var time))
                {
                    poll.Interval = TimeSpan.FromSeconds(Math.Min(120, Math.Max(1, 86401 - time.TotalSeconds)));
                }
                prefs.order = prefs.order.Concat(Available().OrderBy(k => k)).Distinct().ToList();
                if (source != "" && source != "local" && !ActiveSources().Any(s => s.id == source)) source = "";
                ValidateFilters();
                error = data.warnings.Length > 0 ? "部分日志异常 · " + String.Join(", ", data.warnings) : "";
                lastCollectionUtc = DateTime.UtcNow;
                RecomputeAnnualBanner();
                PublishStatus();
                UpdateTray();
                if (IsVisible && page == "main" && !dragging) Render();
                if (!smoke)
                {
                    if (effectiveForce && ActiveSources().Any(s => s.kind != "snapshot"))
                        _ = SyncRemotesAsync(null, false);
                    else if (allowAutoRemoteSync && !effectiveForce && ActiveSources().Any(s => s.auto_sync && s.kind != "snapshot"))
                        _ = SyncRemotesAsync(null, true);
                }
                if (effectiveForce || (DateTime.UtcNow - prefs.checkedUtc).TotalHours >= 6)
                {
                    try
                    {
                        var quote = Json.Deserialize<Dictionary<string, object>>(await Client.GetStringAsync("https://api.frankfurter.dev/v2/rate/USD/CNY"));
                        double next = Convert.ToDouble(quote["rate"]);
                        if (next >= 1 && next <= 20 && (string)quote["base"] == "USD" && (string)quote["quote"] == "CNY"
                            && String.CompareOrdinal((string)quote["date"], prefs.fxDate) >= 0)
                        {
                            prefs.fx = next; prefs.fxDate = (string)quote["date"]; prefs.checkedUtc = DateTime.UtcNow;
                            Save(); UpdateTray();
                        }
                    }
                    catch (Exception) { if (prefs.yuan) error = prefs.fx > 0 ? "汇率更新失败，沿用缓存" : "汇率不可用，暂显美元"; }
                }
            }
            catch (Exception) { error = "读取失败，请检查本机日志和运行环境"; }
            finally
            {
                busy = false;
                if (refreshQueued || zone != prefs.zone || persist != prefs.projectLabels || labelClearPending)
                {
                    bool nextForce = refreshQueueForce;
                    refreshQueued = false;
                    refreshQueueForce = false;
                    _ = RefreshUsage(nextForce, nextForce);
                }
                else if (IsVisible && (page == "main" || page == "settings" || page == "projects" || page == "remotes") && !dragging && Mouse.Captured == null) Render();
            }
        }

        [STAThread]
        static int Main(string[] args)
        {
            bool testing = args.Contains("--smoke");
            using (var mutex = new System.Threading.Mutex(true, testing ? null : @"Local\TokenBar.Desktop", out bool first))
            {
                if (!testing && !first) return 0;
                var app = new Application();
                if (!SystemParameters.HighContrast)
                {
                    using (var stream = typeof(Dashboard).Assembly.GetManifestResourceStream("TokenBar.Controls.xaml"))
                        app.Resources.MergedDictionaries.Add((ResourceDictionary)System.Windows.Markup.XamlReader.Load(stream));
                }
                var window = new Dashboard(testing);
                if (testing) return window.Smoke();
                app.Startup += (s, e) =>
                {
                    window.UpdateTray();
                    if (!args.Contains("--background")) window.Popup(false, PanelTrigger.Launch);
                    _ = window.RefreshUsage();
                };
                app.Run();
                return 0;
            }
        }
    }
}
