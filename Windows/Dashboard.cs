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
        public bool chinese, yuan, cost, manual, badge;
        public double badgeX = -1, badgeY = -1;
        public string zone = "Asia/Shanghai", fxDate = "";
        public double transparency = .56, fx;
        public DateTime checkedUtc;
        public List<string> order = new List<string>(Dashboard.Names.Keys);
        public List<string> selected = new List<string>();
    }

    sealed partial class Dashboard : Window
    {
        internal static readonly Dictionary<string, string> Names = new Dictionary<string, string> {
            {"claude","Claude Code"},{"codex","Codex"},{"grokbuild","Grok Build"},{"opencode","OpenCode"},
            {"agy","Antigravity"},{"copilot","GitHub Copilot"},{"codebuddy","CodeBuddy"},{"workbuddy","WorkBuddy"},
            {"gemini","Gemini CLI"},{"claude-desktop","Claude Desktop"},{"zcode","ZCode"}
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
            sources = new RemoteSource[0],
            warnings = new string[0],
            today = DateTime.Today.ToString("yyyy-MM-dd")
        };
        string source = "", agent = null, page = "main", error = "", sync = "", lastZone = "";
        int days = 7, group;
        bool expanded, byCost, busy, dragging, dialogOpen, syncingRemotes;
        DateTime? selected;
        DateTime Today => DateTime.ParseExact(data.today, "yyyy-MM-dd", CultureInfo.InvariantCulture);
        HashSet<string> Included => prefs.manual ? new HashSet<string>(prefs.selected) : null;
        RemoteSource[] AllSources() => data.sources ?? new RemoteSource[0];
        RemoteSource[] ActiveSources() => AllSources().Where(s => s.enabled).ToArray();
        Dictionary<string, string> SourceNamesMap() => AllSources().ToDictionary(s => s.id, s => s.name);
        string SourceName(string id)
        {
            if (String.IsNullOrEmpty(id)) return "全部来源";
            if (id == "local") return "仅本机";
            var found = AllSources().FirstOrDefault(s => s.id == id);
            return found != null ? found.name : id;
        }
        Report Current() => new Report(data, Today, days, selected, agent, group, custom, source, Included, SourceNamesMap(), NameOf);
        string[] Available() => data.rows.Select(r => (string)r[1]).Concat(data.detected).Distinct().ToArray();
        string[] VisibleAgents()
        {
            var keys = source == "" ? (prefs.manual ? prefs.selected.ToArray() : Available()) : data.rows.Where(r => (r.Length > 9 ? (string)r[9] : "local") == source)
                .Select(r => (string)r[1]).Concat(source == "local" ? data.detected : new string[0]).Distinct().ToArray();
            return prefs.order.Where(k => keys.Contains(k) && (!prefs.manual || prefs.selected.Contains(k))).ToArray();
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
            prefs.order = (prefs.order ?? new List<string>()).Where(k => !String.IsNullOrEmpty(k))
                .Concat(Names.Keys).Distinct().ToList();
            prefs.selected = (prefs.selected ?? new List<string>()).Where(k => !String.IsNullOrEmpty(k)).Distinct().ToList();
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
            PreviewKeyDown += (s, e) => { if (e.Key == Key.Escape) Dismiss(); };
            PreviewMouseDown += (s, e) => { if (!IsActive) Activate(); };
            Deactivated += (s, e) => { if (!smoke && !menuOpen && !dialogOpen) Dismiss(); };
            Closed += (s, e) => { badge?.Close(); tray.Dispose(); poll.Stop(); hover.Stop(); };
            if (!testing) InitTray();
        }
        async Task SyncRemotesAsync(string id = null, bool dueOnly = false)
        {
            if (syncingRemotes || smoke) return;
            syncingRemotes = true;
            try
            {
                var args = new List<string> { "sync" };
                if (!String.IsNullOrEmpty(id)) args.Add(id);
                else if (dueOnly) args.Add("--due-only");
                var res = await RemoteClient.RunAsync(args.ToArray(), null, 60000);
                bool updated = res.ContainsKey("updated") && Convert.ToBoolean(res["updated"]);
                if (updated || !String.IsNullOrEmpty(id))
                {
                    var reloaded = await Snapshot.Read(prefs.zone);
                    if (reloaded.sources == null) reloaded.sources = new RemoteSource[0];
                    data = reloaded;
                    if (source != "" && source != "local" && !ActiveSources().Any(s => s.id == source)) source = "";
                    if (agent != null && !VisibleAgents().Contains(agent)) agent = null;
                    UpdateTray();
                }
            }
            catch (Exception)
            {
                if (!String.IsNullOrEmpty(id)) error = "远程同步失败";
            }
            finally
            {
                syncingRemotes = false;
                if (IsVisible && (page == "main" || page == "remotes") && !dragging && Mouse.Captured == null) Render();
            }
        }
        async Task RefreshUsage(bool force = false)
        {
            if (busy) return;
            busy = true;
            string zone = prefs.zone;
            try
            {
                var loaded = await Snapshot.Read(zone);
                if (zone != prefs.zone) return;
                if (loaded.sources == null) loaded.sources = new RemoteSource[0];
                data = loaded; lastZone = zone;
                sync = loaded.clock;
                if (TimeSpan.TryParse(sync, out var time))
                {
                    poll.Interval = TimeSpan.FromSeconds(Math.Min(120, Math.Max(1, 86401 - time.TotalSeconds)));
                }
                prefs.order = prefs.order.Concat(Available().OrderBy(k => k)).Distinct().ToList();
                if (source != "" && source != "local" && !ActiveSources().Any(s => s.id == source)) source = "";
                if (agent != null && !VisibleAgents().Contains(agent)) agent = null;
                error = data.warnings.Length > 0 ? "部分日志异常 · " + String.Join(", ", data.warnings) : "";
                UpdateTray();
                if (IsVisible && page == "main" && !dragging) Render();
                if (!smoke)
                {
                    if (force && ActiveSources().Any(s => s.kind != "snapshot"))
                        _ = SyncRemotesAsync(null, false);
                    else if (!force && ActiveSources().Any(s => s.auto_sync && s.kind != "snapshot"))
                        _ = SyncRemotesAsync(null, true);
                }
                if (force || (DateTime.UtcNow - prefs.checkedUtc).TotalHours >= 6)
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
                if (zone != prefs.zone) _ = RefreshUsage();
                else if (IsVisible && (page == "main" || page == "settings") && !dragging && Mouse.Captured == null) Render();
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
                var window = new Dashboard(testing);
                if (testing) return window.Smoke();
                app.Startup += (s, e) =>
                {
                    if (!args.Contains("--background")) window.Popup(false);
                    _ = window.RefreshUsage();
                };
                app.Run();
                return 0;
            }
        }
    }
}
