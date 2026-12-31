using System;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Input;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Threading;
using Forms = System.Windows.Forms;

namespace TokenBar
{
    enum PanelTrigger { Badge, Tray, Hotkey, Launch }

    sealed partial class Dashboard
    {
        internal struct PanelPlacement
        {
            public double Left;
            public double Top;
            public bool OpenUpward;
        }

        const int HOTKEY_ID = 0x5442;
        const int WM_HOTKEY = 0x0312;
        const uint MOD_ALT = 0x0001;
        const uint MOD_SHIFT = 0x0004;
        const uint MOD_NOREPEAT = 0x4000;
        const uint VK_T = 0x54;
        const int GWL_EXSTYLE = -20;
        const long WS_EX_TOOLWINDOW = 0x00000080L;

        [DllImport("user32.dll")]
        static extern bool RegisterHotKey(IntPtr hWnd, int id, uint fsModifiers, uint vk);
        [DllImport("user32.dll")]
        static extern bool UnregisterHotKey(IntPtr hWnd, int id);
        [DllImport("user32.dll", EntryPoint = "GetWindowLongPtrW")]
        static extern IntPtr GetWindowLongPtr64(IntPtr hWnd, int nIndex);
        [DllImport("user32.dll", EntryPoint = "SetWindowLongPtrW")]
        static extern IntPtr SetWindowLongPtr64(IntPtr hWnd, int nIndex, IntPtr dwNewLong);

        readonly DispatcherTimer hover = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(50) };
        readonly DispatcherTimer annualBoundaryTimer = new DispatcherTimer();
        bool systemEventsSubscribed;
        DateTime? entered, outside;
        DateTime lastDismissUtc = DateTime.MinValue;
        System.Drawing.Point anchor, hoverStartPos;
        bool preview, closing, menuOpen, openUpward, anchoredToBadge;
        bool hotkeyRegistered, hotkeyConflict;
        HwndSource hwndSource;
        readonly TranslateTransform motion = new TranslateTransform();

        internal static PanelPlacement ComputePanelPlacement(Rect wa, double panelW, double panelH, Rect? badgeRect, string badgeEdge)
        {
            if (badgeRect.HasValue)
            {
                Rect br = badgeRect.Value;
                double left;
                if (badgeEdge == "right")
                    left = Math.Max(wa.Left + 8, wa.Right - panelW - 8);
                else if (badgeEdge == "left")
                    left = Math.Min(wa.Right - panelW - 8, wa.Left + 8);
                else
                    left = Math.Max(wa.Left + 8, Math.Min(wa.Right - panelW - 8, br.Left + br.Width / 2 - panelW / 2));

                double belowY = br.Bottom + 4;
                double aboveY = br.Top - 4 - panelH;
                if (belowY + panelH <= wa.Bottom - 8)
                    return new PanelPlacement { Left = left, Top = belowY, OpenUpward = false };
                if (aboveY >= wa.Top + 8)
                    return new PanelPlacement { Left = left, Top = aboveY, OpenUpward = true };
                double maxTop = Math.Max(wa.Top + 8, wa.Bottom - panelH - 8);
                return new PanelPlacement { Left = left, Top = Math.Max(wa.Top + 8, Math.Min(maxTop, belowY)), OpenUpward = false };
            }
            return new PanelPlacement
            {
                Left = Math.Max(wa.Left + 8, wa.Right - panelW - 16),
                Top = wa.Top + 14,
                OpenUpward = false
            };
        }

        void ArmBadgeHover()
        {
            if (!prefs.badgeHoverOpen || menuOpen || dragging || badge == null || !badge.IsExpanded ||
                badge.IsDragging || badge.IsMenuOpen || Forms.Control.MouseButtons != Forms.MouseButtons.None)
                return;
            if (IsVisible) return;
            hoverStartPos = Forms.Cursor.Position;
            entered = DateTime.UtcNow;
            hover.Start();
        }

        void CancelBadgeHover()
        {
            entered = null;
            if (!IsVisible) hover.Stop();
        }

        void TogglePanel(PanelTrigger trigger)
        {
            if (IsVisible && !closing)
            {
                if (preview) { preview = false; Activate(); Render(); }
                else Dismiss();
                return;
            }
            if (trigger == PanelTrigger.Tray && (closing || (DateTime.UtcNow - lastDismissUtc).TotalMilliseconds < 280))
                return;
            Popup(false, trigger);
        }

        void InitTray()
        {
            tray.Icon = System.Drawing.Icon.ExtractAssociatedIcon(Forms.Application.ExecutablePath);
            tray.Text = "TokenBar";
            var menu = new ContextMenu { Placement = PlacementMode.MousePoint };
            MenuItem AddItem(string label, Action action)
            {
                var item = new MenuItem { Header = label };
                item.Click += (s, e) => action();
                menu.Items.Add(item);
                return item;
            }
            menu.Closed += (s, e) => menuOpen = false;
            var toggleItem = AddItem("显示看板", () => TogglePanel(PanelTrigger.Tray));
            var annualItem = AddItem("✦ 2026 年度总结", () => OpenAnnualSummaryWindow());
            menu.Items.Add(new Separator());
            var floatingToggleItem = new MenuItem { Header = "显示桌面悬浮窗", IsCheckable = true };
            floatingToggleItem.Click += (s, e) =>
            {
                prefs.badge = floatingToggleItem.IsChecked;
                Save();
                UpdateTray();
                if (IsVisible && (page == "settings" || page == "floating")) Render();
            };
            menu.Items.Add(floatingToggleItem);
            AddItem("重置悬浮窗位置", () => ResetBadgePosition());
            menu.Items.Add(new Separator());
            AddItem("设置", () => { Popup(false, PanelTrigger.Tray); page = "settings"; Render(); });
            AddItem("刷新", () => { _ = RefreshUsage(true); });
            AddItem("退出", Close);
            // Tray hover is intentionally disabled to avoid accidental popups from the bottom taskbar.
            tray.MouseClick += (s, e) =>
            {
                if (e.Button == Forms.MouseButtons.Left) { TogglePanel(PanelTrigger.Tray); return; }
                if (e.Button != Forms.MouseButtons.Right) return;
                anchor = Forms.Cursor.Position;
                menuOpen = true; RecomputeAnnualBanner();
                toggleItem.Header = IsVisible && !closing ? "收起看板" : "显示看板";
                annualItem.Visibility = annualWindow != null ? Visibility.Visible : Visibility.Collapsed;
                floatingToggleItem.IsChecked = prefs.badge;
                menu.IsOpen = true;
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
            if (!systemEventsSubscribed)
            {
                Microsoft.Win32.SystemEvents.PowerModeChanged += OnAnnualPowerModeChanged;
                Microsoft.Win32.SystemEvents.TimeChanged += OnAnnualTimeChanged;
                Microsoft.Win32.SystemEvents.DisplaySettingsChanged += OnDisplaySettingsChanged;
                systemEventsSubscribed = true;
            }
            ScheduleAnnualBoundaryTimer();
            SourceInitialized += (s, e) => ApplyGlass();
            var hwnd = new WindowInteropHelper(this).EnsureHandle();
            hwndSource = HwndSource.FromHwnd(hwnd);
            hwndSource?.AddHook(HotKeyWndProc);
            SyncHotKey();
        }

        void SyncHotKey()
        {
            UnregisterHotKeySafe();
            hotkeyConflict = false;
            if (smoke || !prefs.hotkeyEnabled) return;
            var hwnd = new WindowInteropHelper(this).Handle;
            if (hwnd == IntPtr.Zero) return;
            hotkeyRegistered = RegisterHotKey(hwnd, HOTKEY_ID, MOD_ALT | MOD_SHIFT | MOD_NOREPEAT, VK_T);
            hotkeyConflict = !hotkeyRegistered;
        }

        void UnregisterHotKeySafe()
        {
            if (!hotkeyRegistered) return;
            var hwnd = new WindowInteropHelper(this).Handle;
            if (hwnd != IntPtr.Zero) UnregisterHotKey(hwnd, HOTKEY_ID);
            hotkeyRegistered = false;
        }

        IntPtr HotKeyWndProc(IntPtr hwnd, int msg, IntPtr wParam, IntPtr lParam, ref bool handled)
        {
            if (msg == WM_HOTKEY && wParam.ToInt32() == HOTKEY_ID)
            {
                handled = true;
                Dispatcher.BeginInvoke(new Action(() => TogglePanel(PanelTrigger.Hotkey)));
            }
            return IntPtr.Zero;
        }

        void OnDisplaySettingsChanged(object sender, EventArgs e)
        {
            Dispatcher.BeginInvoke(new Action(() =>
            {
                badge?.RepositionToCurrentScreen();
                if (IsVisible) Place(CurrentPanelHeight());
            }));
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

        void UnsubscribeSystemEvents()
        {
            annualBoundaryTimer.Stop();
            if (hwndSource != null)
            {
                hwndSource.RemoveHook(HotKeyWndProc);
                hwndSource = null;
            }
            if (!systemEventsSubscribed) return;
            Microsoft.Win32.SystemEvents.PowerModeChanged -= OnAnnualPowerModeChanged;
            Microsoft.Win32.SystemEvents.TimeChanged -= OnAnnualTimeChanged;
            Microsoft.Win32.SystemEvents.DisplaySettingsChanged -= OnDisplaySettingsChanged;
            systemEventsSubscribed = false;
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
            string tip = $"TokenBar · 今日 {total.Tokens:N0} Token · {Money(total.Cost)}";
            tray.Text = tip.Length <= 63 ? tip : $"TokenBar · 今日 {total.Tokens:N0} Token";
            if (!prefs.badge) { badge?.Hide(); return; }
            if (badge == null)
            {
                badge = new Badge(
                    click: () => TogglePanel(PanelTrigger.Badge),
                    moved: (edge, ratio, x, y) =>
                    {
                        prefs.badgeEdge = edge;
                        prefs.badgeEdgeRatio = ratio;
                        prefs.badgeX = x;
                        prefs.badgeY = y;
                        Save();
                        if (IsVisible && (page == "floating" || page == "settings")) Render();
                    },
                    toggleCost: nextCost =>
                    {
                        prefs.cost = nextCost;
                        Save();
                        UpdateTray();
                        if (IsVisible) Render();
                    },
                    toggleAutoHide: nextAutoHide =>
                    {
                        prefs.badgeAutoHide = nextAutoHide;
                        Save();
                        UpdateTray();
                        if (IsVisible && (page == "floating" || page == "settings")) Render();
                    },
                    toggleLocked: nextLocked =>
                    {
                        prefs.badgeLocked = nextLocked;
                        Save();
                        UpdateTray();
                        if (IsVisible && (page == "floating" || page == "settings")) Render();
                    },
                    reset: () => ResetBadgePosition(),
                    openSettings: () =>
                    {
                        Popup(false, PanelTrigger.Badge);
                        page = "floating";
                        Render();
                    },
                    hide: () =>
                    {
                        prefs.badge = false;
                        Save();
                        UpdateTray();
                        if (IsVisible && (page == "floating" || page == "settings")) Render();
                    },
                    exit: Close);
                badge.HoverReady += ArmBadgeHover;
                badge.DragStarted += CancelBadgeHover;
                badge.PreviewMouseLeftButtonDown += (s, e) => CancelBadgeHover();
            }
            badge.SetValueText(value, $"{tip}\n左键展开看板 · 右键菜单" + (prefs.badgeLocked ? " · 位置已锁定" : " · 拖动可贴边停靠"));
            badge.ApplyConfig(prefs.badgeEdge, prefs.badgeEdgeRatio, prefs.badgeX, prefs.badgeY, prefs.badgeAutoHide, prefs.badgeLocked, prefs.cost);
            if (!badge.IsVisible) badge.Show();
        }

        void CheckPointer()
        {
            var p = Forms.Cursor.Position;
            bool onBadge = badge != null && badge.ContainsCursor();
            if (!IsVisible)
            {
                if (!prefs.badgeHoverOpen || !onBadge || badge == null || !badge.IsExpanded ||
                    badge.IsDragging || badge.IsMenuOpen || menuOpen || !entered.HasValue || Mouse.Captured != null)
                {
                    entered = null;
                    hover.Stop();
                    return;
                }
                if (Math.Abs(p.X - hoverStartPos.X) > 8 || Math.Abs(p.Y - hoverStartPos.Y) > 8)
                {
                    hoverStartPos = p;
                    entered = DateTime.UtcNow;
                    return;
                }
                if ((DateTime.UtcNow - entered.Value).TotalMilliseconds >= 450)
                    Popup(true, PanelTrigger.Badge);
                return;
            }
            if (closing || menuOpen || dragging || (badge != null && (badge.IsDragging || badge.IsMenuOpen)) ||
                Mouse.Captured != null || IsMouseOver || onBadge)
            {
                outside = null;
                return;
            }
            if (!preview || page != "main")
            {
                if (Forms.Control.MouseButtons != Forms.MouseButtons.None) Dismiss();
                return;
            }
            if (!outside.HasValue) outside = DateTime.UtcNow;
            if ((DateTime.UtcNow - outside.Value).TotalMilliseconds >= 380) Dismiss();
        }

        double CurrentPanelHeight()
        {
            double bannerH = ShowCompactAnnualBanner() ? 60 : 0;
            return (expanded || page != "main") ? 686 : 427 + bannerH;
        }

        void Place(double height)
        {
            var dpi = VisualTreeHelper.GetDpi(this);
            Rect wa;
            if (anchoredToBadge && badge != null && badge.IsVisible)
            {
                wa = badge.MonitorWorkAreaDip();
            }
            else
            {
                var screen = Forms.Screen.FromPoint(anchor).WorkingArea;
                wa = new Rect(screen.Left / dpi.DpiScaleX, screen.Top / dpi.DpiScaleY,
                    screen.Width / dpi.DpiScaleX, screen.Height / dpi.DpiScaleY);
            }
            double scale = Math.Min(1, Math.Min((wa.Width - 16) / 580, (wa.Height - 16) / (height + 16)));
            Width = 580 * scale;
            Height = (height + 16) * scale;
            frame.LayoutTransform = new ScaleTransform(scale, scale);
            if (smoke) return;
            Rect? badgeRect = anchoredToBadge && badge != null && badge.IsVisible ? (Rect?)badge.ExpandedScreenRect() : null;
            var placement = ComputePanelPlacement(wa, Width, Height, badgeRect, prefs.badgeEdge);
            Left = placement.Left;
            Top = placement.Top;
            openUpward = placement.OpenUpward;
        }

        void Popup(bool onHover, PanelTrigger trigger = PanelTrigger.Tray)
        {
            anchor = Forms.Cursor.Position;
            anchoredToBadge = prefs.badge && badge != null && badge.IsVisible;
            if (anchoredToBadge) badge.SetDashboardOpen(true);
            entered = outside = null;
            preview = onHover;
            closing = false;
            page = "main";
            expanded = false;
            RecomputeAnnualBanner();
            Render();
            Place(CurrentPanelHeight());
            Show();
            if (!onHover) Activate();
            hover.Start();
            motion.BeginAnimation(TranslateTransform.YProperty, null);
            if (SystemParameters.ClientAreaAnimation)
            {
                motion.BeginAnimation(TranslateTransform.YProperty, new DoubleAnimation(openUpward ? 24 : -24, 0, TimeSpan.FromMilliseconds(210))
                {
                    EasingFunction = new CubicEase { EasingMode = EasingMode.EaseOut }
                });
            }
            BeginAnimation(OpacityProperty, new DoubleAnimation(0, 1, TimeSpan.FromMilliseconds(140)));
            _ = RefreshUsage();
        }

        void Dismiss()
        {
            if (!IsVisible || closing) return;
            lastDismissUtc = DateTime.UtcNow;
            closing = true;
            hover.Stop();
            entered = outside = null;
            badge?.SetDashboardOpen(false);
            var fade = new DoubleAnimation(0, TimeSpan.FromMilliseconds(150));
            fade.Completed += (s, e) => { if (closing) { Hide(); closing = false; } };
            BeginAnimation(OpacityProperty, fade);
            if (SystemParameters.ClientAreaAnimation)
                motion.BeginAnimation(TranslateTransform.YProperty, new DoubleAnimation(openUpward ? 18 : -18, TimeSpan.FromMilliseconds(150)));
        }

        [StructLayout(LayoutKind.Sequential)]
        struct Accent { public int State, Flags; public uint Color; public int Animation; }
        [StructLayout(LayoutKind.Sequential)]
        struct Composition { public int Attribute; public IntPtr Data; public int Size; }
        [DllImport("user32.dll")] static extern int SetWindowCompositionAttribute(IntPtr hwnd, ref Composition data);
        bool blur;
        void ApplyGlass()
        {
            var hwnd = new WindowInteropHelper(this).Handle;
            if (hwnd != IntPtr.Zero && !smoke)
            {
                long ex = GetWindowLongPtr64(hwnd, GWL_EXSTYLE).ToInt64();
                SetWindowLongPtr64(hwnd, GWL_EXSTYLE, new IntPtr(ex | WS_EX_TOOLWINDOW));
            }
            if (SystemParameters.HighContrast || smoke) return;
            var policy = new Accent { State = 3 };
            var data = new Composition { Attribute = 19, Size = Marshal.SizeOf(policy) };
            data.Data = Marshal.AllocHGlobal(data.Size);
            try
            {
                Marshal.StructureToPtr(policy, data.Data, false);
                blur = SetWindowCompositionAttribute(hwnd, ref data) != 0;
            }
            catch (EntryPointNotFoundException) { blur = false; }
            finally { Marshal.FreeHGlobal(data.Data); }
            PaintGlass();
        }
    }
}
