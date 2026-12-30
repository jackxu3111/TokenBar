using System;
using System.Linq;
using System.Windows;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Threading;
using System.Windows.Interop;
using System.Runtime.InteropServices;
using Forms = System.Windows.Forms;

namespace TokenBar
{
    sealed partial class Dashboard
    {
        readonly DispatcherTimer hover = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(50) };
        readonly DispatcherTimer annualBoundaryTimer = new DispatcherTimer();
        bool annualEventsSubscribed;
        DateTime? entered, outside;
        System.Drawing.Point anchor;
        bool preview, closing, menuOpen, above;
        readonly TranslateTransform motion = new TranslateTransform();
        void InitTray()
        {
            tray.Icon = System.Drawing.Icon.ExtractAssociatedIcon(Forms.Application.ExecutablePath);
            tray.Text = "TokenBar";
            var menu = new Forms.ContextMenuStrip();
            var annualItem = new Forms.ToolStripMenuItem("✦ 2026 年度总结", null, (s, e) => OpenAnnualSummaryWindow());
            menu.Opening += (s, e) => { menuOpen = true; RecomputeAnnualBanner(); annualItem.Visible = annualWindow != null; };
            menu.Closed += (s, e) => menuOpen = false;
            menu.Items.Add("显示看板", null, (s, e) => Popup(false));
            menu.Items.Add(annualItem);
            menu.Items.Add("设置", null, (s, e) => { Popup(false); page = "settings"; Render(); });
            menu.Items.Add("刷新", null, (s, e) => { _ = RefreshUsage(true); });
            menu.Items.Add("退出", null, (s, e) => Close());
            tray.ContextMenuStrip = menu;
            tray.MouseMove += (s, e) =>
            {
                anchor = Forms.Cursor.Position;
                if (!menuOpen && !IsVisible && !entered.HasValue) { entered = DateTime.UtcNow; hover.Start(); }
            };
            tray.MouseClick += (s, e) =>
            {
                if (e.Button != Forms.MouseButtons.Left) return;
                anchor = Forms.Cursor.Position;
                if (IsVisible && !closing) Dismiss(); else Popup(false);
            };
            tray.Visible = true;
            hover.Tick += (s, e) => CheckPointer();
            poll.Tick += (s, e) => { _ = RefreshUsage(); };
            poll.Start();
            annualBoundaryTimer.Tick += (s, e) =>
            {
                annualBoundaryTimer.Stop();
                RecheckAnnualWindow();
            };
            if (!annualEventsSubscribed)
            {
                Microsoft.Win32.SystemEvents.PowerModeChanged += OnAnnualPowerModeChanged;
                Microsoft.Win32.SystemEvents.TimeChanged += OnAnnualTimeChanged;
                annualEventsSubscribed = true;
            }
            ScheduleAnnualBoundaryTimer();
            SourceInitialized += (s, e) => ApplyGlass();
        }
        void OnAnnualPowerModeChanged(object sender, Microsoft.Win32.PowerModeChangedEventArgs e)
        {
            if (e.Mode == Microsoft.Win32.PowerModes.Resume)
                Dispatcher.BeginInvoke(new Action(() => RecheckAnnualWindow()));
        }
        void OnAnnualTimeChanged(object sender, EventArgs e)
        {
            Dispatcher.BeginInvoke(new Action(() => RecheckAnnualWindow()));
        }
        void UnsubscribeAnnualEvents()
        {
            annualBoundaryTimer.Stop();
            if (!annualEventsSubscribed) return;
            Microsoft.Win32.SystemEvents.PowerModeChanged -= OnAnnualPowerModeChanged;
            Microsoft.Win32.SystemEvents.TimeChanged -= OnAnnualTimeChanged;
            annualEventsSubscribed = false;
        }
        void ScheduleAnnualBoundaryTimer()
        {
            annualBoundaryTimer.Stop();
            if (smoke) return;
            DateTime now = nowUtcProvider();
            DateTime? next = AnnualWindow.NextBoundaryUtc(now);
            if (!next.HasValue) return;
            TimeSpan delay = next.Value - now;
            if (delay < TimeSpan.FromMilliseconds(50)) delay = TimeSpan.FromMilliseconds(50);
            annualBoundaryTimer.Interval = delay > TimeSpan.FromDays(20) ? TimeSpan.FromDays(20) : delay;
            annualBoundaryTimer.Start();
        }
        Badge badge;
        void UpdateTray()
        {
            if (smoke) return;
            var total = Current().Today;
            string value = prefs.cost ? Money(total.Cost) : Count(total.Tokens) + " Token";
            tray.Text = "TokenBar · 今日 " + value;
            if (!prefs.badge) { badge?.Hide(); return; }
            if (badge == null)
            {
                badge = new Badge(() => Popup(false), (x, y) => { prefs.badgeX = x; prefs.badgeY = y; Save(); });
                var area = SystemParameters.WorkArea;
                badge.Left = prefs.badgeX >= area.Left && prefs.badgeX < area.Right - 60 ? prefs.badgeX : area.Right - 148;
                badge.Top = prefs.badgeY >= area.Top && prefs.badgeY < area.Bottom - 20 ? prefs.badgeY : area.Bottom - 40;
            }
            badge.SetValueText(value);
            if (!badge.IsVisible) badge.Show();
        }
        void CheckPointer()
        {
            var p = Forms.Cursor.Position;
            bool near = Math.Abs(p.X - anchor.X) < 22 && Math.Abs(p.Y - anchor.Y) < 22;
            if (!IsVisible)
            {
                if (!near || menuOpen) { entered = null; hover.Stop(); }
                else if (entered.HasValue && (DateTime.UtcNow - entered.Value).TotalMilliseconds >= 180) Popup(true);
                return;
            }
            if (closing || menuOpen || dragging || Mouse.Captured != null || IsMouseOver || near)
            {
                outside = null; return;
            }
            if (!preview || page != "main")
            {
                if (Forms.Control.MouseButtons != Forms.MouseButtons.None) Dismiss();
                return;
            }
            if (!outside.HasValue) outside = DateTime.UtcNow;
            if ((DateTime.UtcNow - outside.Value).TotalMilliseconds >= 350) Dismiss();
        }
        void Place(double height)
        {
            var screen = Forms.Screen.FromPoint(anchor).WorkingArea;
            var dpi = VisualTreeHelper.GetDpi(this);
            double scale = Math.Min(1, Math.Min(screen.Width / dpi.DpiScaleX / 580, screen.Height / dpi.DpiScaleY / (height + 16)));
            Width = 580 * scale; Height = (height + 16) * scale;
            frame.LayoutTransform = new ScaleTransform(scale, scale);
            if (smoke) return;
            above = anchor.Y > screen.Top + screen.Height / 2;
            Left = Math.Max(screen.Left / dpi.DpiScaleX, Math.Min((anchor.X / dpi.DpiScaleX) - Width / 2, screen.Right / dpi.DpiScaleX - Width));
            Top = above ? screen.Bottom / dpi.DpiScaleY - Height : screen.Top / dpi.DpiScaleY;
        }
        void Popup(bool onHover)
        {
            if (!onHover && !IsVisible) anchor = Forms.Cursor.Position;
            entered = outside = null; preview = onHover; closing = false; page = "main"; expanded = false;
            RecomputeAnnualBanner();
            Render(); Show(); Place(ShowCompactAnnualBanner() ? 487 : 427);
            if (!onHover) Activate();
            hover.Start();
            motion.BeginAnimation(TranslateTransform.YProperty, null);
            if (SystemParameters.ClientAreaAnimation)
            {
                motion.BeginAnimation(TranslateTransform.YProperty, new DoubleAnimation(above ? 120 : -120, 0, TimeSpan.FromMilliseconds(360))
                {
                    EasingFunction = new BackEase { Amplitude = .48, EasingMode = EasingMode.EaseOut }
                });
            }
            BeginAnimation(OpacityProperty, new DoubleAnimation(0, 1, TimeSpan.FromMilliseconds(140)));
            _ = RefreshUsage();
        }
        void Dismiss()
        {
            if (!IsVisible || closing) return;
            closing = true; hover.Stop(); entered = outside = null;
            var fade = new DoubleAnimation(0, TimeSpan.FromMilliseconds(155));
            fade.Completed += (s, e) => { if (closing) { Hide(); closing = false; } };
            BeginAnimation(OpacityProperty, fade);
            if (SystemParameters.ClientAreaAnimation)
                motion.BeginAnimation(TranslateTransform.YProperty, new DoubleAnimation(above ? 65 : -65, TimeSpan.FromMilliseconds(155)));
        }

        [StructLayout(LayoutKind.Sequential)]
        struct Accent { public int State, Flags; public uint Color; public int Animation; }
        [StructLayout(LayoutKind.Sequential)]
        struct Composition { public int Attribute; public IntPtr Data; public int Size; }
        [DllImport("user32.dll")] static extern int SetWindowCompositionAttribute(IntPtr hwnd, ref Composition data);
        bool blur;
        void ApplyGlass()
        {
            if (SystemParameters.HighContrast || smoke) return;
            var policy = new Accent { State = 3 };
            var data = new Composition { Attribute = 19, Size = Marshal.SizeOf(policy) };
            data.Data = Marshal.AllocHGlobal(data.Size);
            try
            {
                Marshal.StructureToPtr(policy, data.Data, false);
                blur = SetWindowCompositionAttribute(new WindowInteropHelper(this).Handle, ref data) != 0;
            }
            catch (EntryPointNotFoundException) { blur = false; }
            finally { Marshal.FreeHGlobal(data.Data); }
            PaintGlass();
        }
    }
}
