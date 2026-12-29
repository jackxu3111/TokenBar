using System;
using System.Collections.Generic;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Net.Http;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Win32;

namespace TokenBar {
    sealed class Heatmap : Control {
        public Dictionary<DateTime,Total> Data = new Dictionary<DateTime,Total>();
        public DateTime Today;
        public DateTime? Selected;
        public Action<DateTime> Pick;
        public Func<double,string> Money;
        public bool ByCost;
        readonly ToolTip tip = new ToolTip();
        readonly int[] colors = {0xDBEBFF,0xBFDCFF,0x9BC8FF,0x74B2FF,0x5099FA,
                                 0x327FEF,0x1B66E0,0x114FC3,0x103CA0,0x0C2974};
        DateTime Start => Today.AddDays(-364 - (((int)Today.DayOfWeek + 6) % 7));
        double Amount(Total value) => ByCost ? value.Cost : value.Tokens;
        public Heatmap() { DoubleBuffered = true; }
        protected override void Dispose(bool disposing) {
            if (disposing) tip.Dispose();
            base.Dispose(disposing);
        }
        DateTime? Hit(Point p) {
            if (Today == default(DateTime)) return null;
            int x = p.X * 53 / Width, y = p.Y * 9 / Height - 2;
            if (y < 0 || y >= 7 || x < 0 || x >= 53) return null;
            var date = Start.AddDays(x*7+y);
            return date <= Today ? (DateTime?)date : null;
        }
        protected override void OnMouseMove(MouseEventArgs e) {
            var d = Hit(e.Location);
            Total total;
            if (!d.HasValue) { tip.SetToolTip(this,null); return; }
            if (!Data.TryGetValue(d.Value, out total)) total = new Total();
            string text = $"{d.Value:yyyy-MM-dd}   {total.Tokens:N0} Token   {Money(total.Cost)}";
            if (tip.GetToolTip(this) != text) tip.SetToolTip(this,text);
        }
        protected override void OnMouseClick(MouseEventArgs e) {
            var date = Hit(e.Location);
            if (date.HasValue) Pick(date.Value);
        }
        protected override void OnPaint(PaintEventArgs e) {
            if (Today == default(DateTime)) return;
            var a = Data.Where(k => k.Key >= Start && k.Key <= Today)
                        .Select(k => Amount(k.Value)).Where(x => x > 0).OrderBy(x => x).ToArray();
            float dx = Width/53f, dy = Height/9f;
            for (int n=0;n<371;n++) {
                var d = Start.AddDays(n);
                if (d > Today) break;
                float x = n/7*dx, y = (n%7+2)*dy;
                if (n%7 == 0 && d.Day <= 7 && n/7 < 51)
                    e.Graphics.DrawString(d.Month+"月",Font,Brushes.SlateGray,x,0);
                Total t;
                double v = Data.TryGetValue(d,out t) ? Amount(t) : 0;
                int level = 0;
                while (v>0 && level<9 && v>a[(a.Length*(level+1)-1)/10]) level++;
                int rgb = v>0 ? colors[level] : 0xEAF0F8;
                using (var b = new SolidBrush(Color.FromArgb(unchecked((int)0xff000000) | rgb)))
                    e.Graphics.FillRectangle(b,x,y,dx-2,dy-2);
                if (d == Selected) e.Graphics.DrawRectangle(Pens.Black,x,y,dx-1,dy-1);
            }
        }
    }

    sealed class Dashboard : Form {
        static readonly Dictionary<string,string> Names = new Dictionary<string,string> {
            {"codex","Codex"},{"claude","Claude Code"},{"opencode","OpenCode"},{"agy","Antigravity"},
            {"gemini","Gemini CLI"},{"grokbuild","Grok Build"},{"codebuddy","CodeBuddy"},
            {"copilot","GitHub Copilot"},{"workbuddy","WorkBuddy"},{"claude-desktop","Claude Desktop"},{"zcode","ZCode"}
        };
        static string NameOf(string id) => Names.ContainsKey(id) ? Names[id] : id;
        readonly NotifyIcon tray = new NotifyIcon();
        readonly Timer timer = new Timer { Interval = 120000 };
        readonly Heatmap map = new Heatmap();
        readonly ComboBox period = new ComboBox(), agent = new ComboBox(), group = new ComboBox();
        readonly Label footer = new Label(), date = new Label();
        readonly Label[] metrics = new Label[4];
        readonly ListView ranking = new ListView();
        readonly Button currency = new Button();
        readonly JavaScriptSerializer json = new JavaScriptSerializer();
        readonly Dictionary<string,double[]> custom = new Dictionary<string,double[]>();
        readonly string folder = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"TokenBar");
        readonly string[] zones = {"Asia/Shanghai","local","America/Los_Angeles","Asia/Tokyo","Europe/London","UTC"};
        string[] agents = new string[0];
        string zone = "Asia/Shanghai";
        bool busy, closing, yuan, chinese, costTitle;
        DateTime? selected;
        Snapshot snapshot;
        double rate;
        DateTime lastFx;
        static readonly HttpClient Client = new HttpClient { Timeout = TimeSpan.FromSeconds(8) };

        public Dashboard(bool smoke = false) {
            Text = "TokenBar";
            Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            ShowInTaskbar = false;
            FormBorderStyle = FormBorderStyle.FixedSingle;
            StartPosition = FormStartPosition.Manual;
            MaximizeBox = MinimizeBox = false;
            Font = new Font("Microsoft YaHei UI",9);
            BackColor = Color.White;
            ForeColor = Color.FromArgb(24,44,78);
            AutoScaleMode = AutoScaleMode.None;
            ClientSize = new Size(632, 597);
            if (!smoke) LoadPreferences();
            Add(new Label { Text="TokenBar", Font=new Font(Font.FontFamily,15,FontStyle.Bold) },20,15,156,36);
            Add(currency,326,14,86,29).Click += (s,e) => { yuan=!yuan; Save(); Render(); if (yuan) _ = UpdateFx(); };
            Add(new Button {Text="模型定价"},420,14,94,29).Click += (s,e) => EditPrices();
            Add(new Button {Text="刷新"},522,14,90,29).Click += async (s,e) => await RefreshUsage();
            Add(agent,20,57,191,28);
            Add(period,220,57,185,28).Items.AddRange(new[]{"今天","近 7 天","近 30 天","全部历史"});
            Add(group,414,57,198,28).Items.AddRange(new[]{"智能体","模型","会话"});
            foreach(var box in new[]{agent,period,group}) box.DropDownStyle=ComboBoxStyle.DropDownList;
            group.SelectedIndex=0; period.SelectedIndex=1;
            period.SelectionChangeCommitted += (s,e)=>{ selected=null; Render(); };
            group.SelectionChangeCommitted += (s,e)=>Render();
            agent.SelectionChangeCommitted += (s,e)=>Render();
            for(int i=0;i<4;i++) {
                Add(new Label {Text=new[]{"Token 总量","API 估值","用量记录","缓存命中率"}[i],ForeColor=Color.SlateGray},20+150*i,104,140,20);
                metrics[i]=Add(new Label {Font=new Font("Segoe UI",15,FontStyle.Bold),ForeColor=i==0?Color.RoyalBlue:ForeColor,AutoEllipsis=true},20+150*i,124,146,38);
            }
            Add(date,20,172,405,23);
            Add(new CheckBox {Text="按费用着色"},497,169,116,24).CheckedChanged += (s,e)=>{
                map.ByCost=((CheckBox)s).Checked; map.Invalidate();
            };
            Add(map,20,198,592,110);
            map.Money=Money;
            map.Pick=d=>{selected=selected==d?null:(DateTime?)d;Render();};
            Add(ranking,20,327,592,214);
            ranking.View=View.Details; ranking.FullRowSelect=true; ranking.BorderStyle=BorderStyle.None;
            ranking.HeaderStyle=ColumnHeaderStyle.Nonclickable;
            ranking.Columns.Add("用量排行",240);
            ranking.Columns.Add("Token",112,HorizontalAlignment.Right);
            ranking.Columns.Add("占比",82,HorizontalAlignment.Right);
            ranking.Columns.Add("API 估值",125,HorizontalAlignment.Right);
            Add(footer,20,551,590,40).ForeColor=Color.SlateGray;
            currency.Text = yuan ? "人民币" : "美元";
            if(smoke) return;
            using (Graphics graphics=CreateGraphics()) {
                int[] widths = ranking.Columns.Cast<ColumnHeader>().Select(c=>c.Width).ToArray();
                float scale=graphics.DpiX/96f;
                Scale(new SizeF(scale,scale));
                for(int i=0;i<widths.Length;i++) ranking.Columns[i].Width=(int)(widths[i]*scale);
            }
            tray.Icon = Icon; tray.Text = "TokenBar";
            var menu=new ContextMenuStrip();
            menu.Items.Add("显示看板", null, (s,e)=>Popup());
            var zoneMenu=new ToolStripMenuItem("统计时区");
            foreach(var choice in zones) {
                var option=new ToolStripMenuItem(choice=="local"?"跟随系统":choice) { Checked=zone==choice };
                option.Click+=async (s,e)=>{
                    if(busy)return;
                    zone=choice; selected=null;
                    foreach(ToolStripMenuItem v in zoneMenu.DropDownItems) v.Checked=v==option;
                    Save(); await RefreshUsage();
                };
                zoneMenu.DropDownItems.Add(option);
            }
            menu.Items.Add(zoneMenu);
            CheckMenu(menu,"中文计数（万 / 亿）",chinese,v=>chinese=v);
            CheckMenu(menu,"托盘提示显示今日费用",costTitle,v=>costTitle=v);
            using (var run=Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Run")) {
                CheckMenu(menu,"登录时启动",run?.GetValue("TokenBar")!=null,v=>{
                    using (var key=Registry.CurrentUser.CreateSubKey(@"Software\Microsoft\Windows\CurrentVersion\Run")) {
                        if(v) key.SetValue("TokenBar","\""+Application.ExecutablePath+"\" --background");
                        else key.DeleteValue("TokenBar",false);
                    }
                });
            }
            menu.Items.Add("退出",null,(s,e)=>{closing=true;tray.Visible=false;Application.Exit();});
            tray.ContextMenuStrip=menu;
            tray.MouseClick+=(s,e)=>{if(e.Button==MouseButtons.Left){if(Visible) Hide();else Popup();}};
            tray.Visible=true;
            timer.Tick+=async (s,e)=>await RefreshUsage();
            timer.Start();
            FormClosing+=(s,e)=>{if(!closing && e.CloseReason==CloseReason.UserClosing){e.Cancel=true;Hide();}};
        }

        T Add<T>(T control,int x,int y,int w,int h) where T:Control {
            control.SetBounds(x,y,w,h);
            Controls.Add(control);
            return control;
        }
        void CheckMenu(ContextMenuStrip menu,string name,bool value,Action<bool> set) {
            var option=new ToolStripMenuItem(name){Checked=value,CheckOnClick=true};
            option.Click+=(s,e)=>{try {set(option.Checked);Save();Render();}
                catch(Exception ex){option.Checked=!option.Checked;MessageBox.Show(ex.Message,"TokenBar");}};
            menu.Items.Add(option);
        }
        string Get(string key) => Path.Combine(folder,key+".json");
        void LoadPreferences() {
            Directory.CreateDirectory(folder);
            try {
                if(File.Exists(Get("prices"))) foreach(var kv in json.Deserialize<Dictionary<string,double[]>>(File.ReadAllText(Get("prices"))))
                    if(kv.Value.Length==4 && kv.Value.All(v=>v>=0 && v<1e9)) custom[kv.Key]=kv.Value;
                if(!File.Exists(Get("options"))) return;
                var opts=json.Deserialize<Dictionary<string,string>>(File.ReadAllText(Get("options")));
                if(zones.Contains(opts["zone"])) zone=opts["zone"];
                chinese=opts["chinese"]=="1";costTitle=opts["cost"]=="1";yuan=opts["yuan"]=="1";
                double.TryParse(opts["fx"],NumberStyles.Float,CultureInfo.InvariantCulture,out rate);
            } catch(Exception) {footer.Text="无法读取偏好设置，已使用默认值";}
        }
        void Save() {
            File.WriteAllText(Get("options"),json.Serialize(new Dictionary<string,string>{
                {"zone",zone},{"chinese",chinese?"1":"0"},{"cost",costTitle?"1":"0"},
                {"yuan",yuan?"1":"0"},{"fx",rate.ToString(CultureInfo.InvariantCulture)}}));
        }
        string Money(double n) => yuan && rate>0 ? "¥"+(n*rate).ToString("N2") : "$"+n.ToString("N2");
        string Count(long n) {
            var units=chinese?new[]{"亿","万"}:new[]{"B","M","K"};
            var sizes=chinese?new[]{1e8,1e4}:new[]{1e9,1e6,1e3};
            for(int i=0;i<sizes.Length;i++) if(n>=sizes[i]) return (n/sizes[i]).ToString("0.##")+units[i];
            return n.ToString("N0");
        }
        async Task UpdateFx() {
            if(!yuan || (DateTime.UtcNow-lastFx).TotalHours<6) return;
            try {
                string text=await Client.GetStringAsync("https://api.frankfurter.dev/v2/rate/USD/CNY");
                var quote=json.Deserialize<Dictionary<string,object>>(text);
                double next=Convert.ToDouble(quote["rate"]);
                if(next>=1 && next<=20 && (string)quote["base"]=="USD" && (string)quote["quote"]=="CNY"){
                    rate=next;lastFx=DateTime.UtcNow; Save();Render();
                }
            } catch(Exception) {footer.Text=rate>0?"汇率更新失败，沿用缓存":"汇率暂不可用，显示美元";}
        }
        public async Task RefreshUsage() {
            if(busy)return;
            busy=true;
            try {
                footer.Text="正在读取本机用量…";
                snapshot=await Snapshot.Read(zone);
                string previous=agent.SelectedIndex>0?agents[agent.SelectedIndex-1]:null;
                agents=snapshot.rows.Select(r=>(string)r[1]).Distinct().OrderBy(NameOf).ToArray();
                agent.Items.Clear();agent.Items.Add("全部智能体");
                foreach(var a in agents) agent.Items.Add(NameOf(a));
                agent.SelectedIndex=Array.IndexOf(agents,previous)+1;
                Render(); await UpdateFx();
            } catch(Exception ex) { footer.Text="读取失败 · "+ex.Message; }
            finally {busy=false;}
        }
        public void Render() {
            if(snapshot==null) return;
            var today=DateTime.ParseExact(snapshot.today,"yyyy-MM-dd",CultureInfo.InvariantCulture);
            string app=agent.SelectedIndex>0?agents[agent.SelectedIndex-1]:null;
            var report=new Report(snapshot,today,new[]{1,7,30,0}[period.SelectedIndex],selected,app,group.SelectedIndex,custom);
            var total=report.Sum;
            metrics[0].Text=Count(total.Tokens); metrics[1].Text=Money(total.Cost);
            metrics[2].Text=total.Records.ToString("N0");
            metrics[3].Text=total.Input==0?"—":((double)total.Cached/total.Input).ToString("P1");
            currency.Text=yuan?"人民币":"美元";
            date.Text=selected.HasValue?selected.Value.ToString("yyyy-MM-dd")+" · 再次点击取消筛选":"近 53 周  ·  悬停查看用量，点击筛选日期";
            map.Today=today; map.Data=report.Daily; map.Selected=selected; map.Invalidate();
            ranking.BeginUpdate();ranking.Items.Clear();
            foreach(var pair in report.Groups.OrderByDescending(x=>x.Value.Tokens)) {
                var t=pair.Value;
                ranking.Items.Add(new ListViewItem(new[]{group.SelectedIndex==0?NameOf(pair.Key):pair.Key,
                    Count(t.Tokens),((double)t.Tokens/Math.Max(1,total.Tokens)).ToString("P1"),Money(t.Cost)}));
            }
            ranking.EndUpdate();
            tray.Text="TokenBar · 今日 "+(costTitle?Money(report.Today.Cost):Count(report.Today.Tokens)+" Token");
            footer.Text=(snapshot.warnings.Length>0?"部分记录异常 · "+string.Join(", ",snapshot.warnings):
                $"本机同步 {DateTime.Now:HH:mm}  ·  {zone}  ·  右键托盘设置")+
                (yuan?(rate>0?"  ·  $1 = ¥"+rate.ToString("0.0000"):"  ·  暂显美元"):"");
        }
        public void Popup() {
            var area=Screen.FromPoint(Cursor.Position).WorkingArea;
            Location=new Point(Math.Max(area.Left,area.Right-Width-12),Math.Max(area.Top,area.Bottom-Height-12));
            Show();Activate();
        }
        void EditPrices() {
            if(snapshot==null)return;
            using(var dialog=new PriceEditor(snapshot,custom)) {
                if(dialog.ShowDialog(this)!=DialogResult.OK)return;
                if(dialog.Values==null)custom.Remove(dialog.Model);
                else custom[dialog.Model]=dialog.Values;
                File.WriteAllText(Get("prices"),json.Serialize(custom)); Render();
            }
        }
        protected override void Dispose(bool disposing){
            if(disposing){tray.Visible=false;tray.Dispose();timer.Dispose();}
            base.Dispose(disposing);
        }
        [STAThread] static int Main(string[] args) {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            if(args.Contains("--smoke")) {
                using(var form=new Dashboard(true)) {
                    form.snapshot=Snapshot.Read("Asia/Shanghai").ConfigureAwait(false).GetAwaiter().GetResult();
                    form.Render();
                    return form.snapshot.rows.Length>0 && form.metrics[0].Text==form.Count(1500) && form.metrics[1].Text==form.Money(0.0009) ? 0 : 1;
                }
            }
            using(var mutex=new System.Threading.Mutex(true,@"Local\TokenBar.Desktop",out bool first)) {
                if(!first)return 0;
                using(var form=new Dashboard()) {
                    var handle = form.Handle;
                    if(!args.Contains("--background"))form.Popup();
                    _ = form.RefreshUsage();
                    Application.Run();
                }
            }
            return 0;
        }
    }
}
