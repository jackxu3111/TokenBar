using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using Forms = System.Windows.Forms;

namespace TokenBar
{
    // Windows notification icons do not support inline text. This frosted-glass
    // floating capsule docks cleanly to screen edges with auto-tuck support.
    sealed class Badge : Window
    {
        internal const double TabThickness = 10, TabLength = 52, CapsuleHeight = 34, SnapThreshold = 28;
        internal struct BadgeSnapResult
        {
            public string Edge;
            public double Ratio;
            public double X;
            public double Y;
        }

        const int GWL_EXSTYLE = -20;
        const long WS_EX_TOOLWINDOW = 0x00000080L;
        const long WS_EX_NOACTIVATE = 0x08000000L;

        [DllImport("user32.dll", EntryPoint = "GetWindowLongPtrW")]
        static extern IntPtr GetWindowLongPtr64(IntPtr hWnd, int nIndex);
        [DllImport("user32.dll", EntryPoint = "SetWindowLongPtrW")]
        static extern IntPtr SetWindowLongPtr64(IntPtr hWnd, int nIndex, IntPtr dwNewLong);

        static double Clamp(double v, double min, double max) => max < min ? min : Math.Max(min, Math.Min(max, v));
        static bool IsFinite(double v) => !double.IsNaN(v) && !double.IsInfinity(v);

        internal static Rect ComputeTuckedRect(Rect wa, string edge, double ratio)
        {
            double r = IsFinite(ratio) ? Clamp(ratio, 0.06, 0.88) : 0.24;
            if (edge == "right")
            {
                double w = TabThickness, h = TabLength;
                return new Rect(wa.Right - w, Clamp(wa.Top + wa.Height * r - h / 2, wa.Top + 44, wa.Bottom - h - 12), w, h);
            }
            if (edge == "left")
            {
                double w = TabThickness, h = TabLength;
                return new Rect(wa.Left, Clamp(wa.Top + wa.Height * r - h / 2, wa.Top + 44, wa.Bottom - h - 12), w, h);
            }
            if (edge == "top")
            {
                double w = TabLength, h = TabThickness;
                return new Rect(Clamp(wa.Left + wa.Width * r - w / 2, wa.Left + 16, wa.Right - w - 160), wa.Top, w, h);
            }
            return ComputeExpandedRect(wa, "free", r, -1, -1, 132, CapsuleHeight);
        }

        internal static Rect ComputeExpandedRect(Rect wa, string edge, double ratio, double freeX, double freeY, double capsuleW, double capsuleH)
        {
            double r = IsFinite(ratio) ? Clamp(ratio, 0.06, 0.88) : 0.24;
            if (edge == "right")
                return new Rect(wa.Right - capsuleW, Clamp(wa.Top + wa.Height * r - capsuleH / 2, wa.Top + 44, wa.Bottom - capsuleH - 12), capsuleW, capsuleH);
            if (edge == "left")
                return new Rect(wa.Left, Clamp(wa.Top + wa.Height * r - capsuleH / 2, wa.Top + 44, wa.Bottom - capsuleH - 12), capsuleW, capsuleH);
            if (edge == "top")
                return new Rect(Clamp(wa.Left + wa.Width * r - capsuleW / 2, wa.Left + 8, wa.Right - capsuleW - 150), wa.Top, capsuleW, capsuleH);
            bool validFree = IsFinite(freeX) && IsFinite(freeY) && freeX >= 0 && freeY >= 0 &&
                freeX + capsuleW > wa.Left - 8 && freeX < wa.Right + 8 &&
                freeY + capsuleH > wa.Top - 8 && freeY < wa.Bottom + 8;
            double x = validFree ? Clamp(freeX, wa.Left + 4, wa.Right - capsuleW - 4) : Math.Max(wa.Left + 4, wa.Right - capsuleW - 16);
            double y = validFree ? Clamp(freeY, wa.Top + 4, wa.Bottom - capsuleH - 4) : Clamp(wa.Top + Math.Max(48, wa.Height * 0.24), wa.Top + 4, wa.Bottom - capsuleH - 4);
            return new Rect(x, y, capsuleW, capsuleH);
        }

        internal static BadgeSnapResult SnapAfterDrag(Rect wa, Rect dragged)
        {
            double distRight = Math.Abs(wa.Right - dragged.Right);
            double distLeft = Math.Abs(dragged.Left - wa.Left);
            double distTop = Math.Abs(dragged.Top - wa.Top);
            double min = Math.Min(distRight, Math.Min(distLeft, distTop));
            if (min <= SnapThreshold)
            {
                if (distRight == min)
                    return new BadgeSnapResult { Edge = "right", Ratio = Clamp((dragged.Top + dragged.Height / 2 - wa.Top) / Math.Max(1, wa.Height), 0.06, 0.88), X = -1, Y = -1 };
                if (distLeft == min)
                    return new BadgeSnapResult { Edge = "left", Ratio = Clamp((dragged.Top + dragged.Height / 2 - wa.Top) / Math.Max(1, wa.Height), 0.06, 0.88), X = -1, Y = -1 };
                return new BadgeSnapResult { Edge = "top", Ratio = Clamp((dragged.Left + dragged.Width / 2 - wa.Left) / Math.Max(1, wa.Width), 0.06, 0.82), X = -1, Y = -1 };
            }
            return new BadgeSnapResult
            {
                Edge = "free",
                Ratio = 0.24,
                X = Clamp(dragged.Left, wa.Left + 4, wa.Right - dragged.Width - 4),
                Y = Clamp(dragged.Top, wa.Top + 4, wa.Bottom - dragged.Height - 4)
            };
        }

        static Brush FreezeBrush(byte a, byte r, byte g, byte b)
        {
            var brush = new SolidColorBrush(Color.FromArgb(a, r, g, b));
            brush.Freeze();
            return brush;
        }

        readonly Border rootBorder = new Border { ClipToBounds = true };
        readonly Border tabIndicator = new Border { CornerRadius = new CornerRadius(2) };
        readonly StackPanel capsulePanel = new StackPanel
        {
            Orientation = Orientation.Horizontal,
            VerticalAlignment = VerticalAlignment.Center,
            HorizontalAlignment = HorizontalAlignment.Center,
            Margin = new Thickness(10, 0, 11, 0)
        };
        readonly TextBlock label = new TextBlock
        {
            FontSize = 13,
            FontWeight = FontWeights.SemiBold,
            VerticalAlignment = VerticalAlignment.Center,
            TextTrimming = TextTrimming.None
        };
        readonly TranslateTransform slideTransform = new TranslateTransform();
        readonly DispatcherTimer expandTimer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(75) };
        readonly DispatcherTimer collapseTimer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(80) };

        readonly Action onClick;
        readonly Action<string, double, double, double> onMoved;
        readonly Action<bool> onToggleCost;
        readonly Action<bool> onToggleAutoHide;
        readonly Action<bool> onToggleLocked;
        readonly Action onReset;
        readonly Action onOpenSettings;
        readonly Action onHide;
        readonly Action onExit;

        string edge = "right";
        double ratio = 0.24, freeX = -1, freeY = -1;
        bool autoHide = true, locked, costMode;
        bool dashboardOpen, menuOpen, dragging, expanded, collapsingAnim, pointerDown, hoverArmed;
        int animToken;
        DateTime? outsideSince;
        System.Drawing.Point dragStartCursor;
        double dragStartLeft, dragStartTop;
        double capsuleWidthCache = 128;

        public bool IsDragging => dragging;
        public bool IsMenuOpen => menuOpen;
        public bool IsExpanded => expanded;
        bool ShouldAutoTuck => autoHide && (edge == "right" || edge == "left" || edge == "top");

        public event Action HoverReady;
        public event Action DragStarted;

        public Badge(
            Action click,
            Action<string, double, double, double> moved,
            Action<bool> toggleCost,
            Action<bool> toggleAutoHide,
            Action<bool> toggleLocked,
            Action reset,
            Action openSettings,
            Action hide,
            Action exit)
        {
            onClick = click;
            onMoved = moved;
            onToggleCost = toggleCost;
            onToggleAutoHide = toggleAutoHide;
            onToggleLocked = toggleLocked;
            onReset = reset;
            onOpenSettings = openSettings;
            onHide = hide;
            onExit = exit;

            WindowStyle = WindowStyle.None;
            AllowsTransparency = true;
            Background = null;
            ResizeMode = ResizeMode.NoResize;
            Topmost = true;
            ShowInTaskbar = false;
            ShowActivated = false;
            WindowStartupLocation = WindowStartupLocation.Manual;
            FontFamily = new FontFamily("Segoe UI, Microsoft YaHei UI");

            capsulePanel.Children.Add(BuildLogo());
            capsulePanel.Children.Add(label);

            rootBorder.RenderTransform = slideTransform;
            Content = rootBorder;

            SourceInitialized += (s, e) =>
            {
                var hwnd = new WindowInteropHelper(this).Handle;
                if (hwnd == IntPtr.Zero) return;
                long ex = GetWindowLongPtr64(hwnd, GWL_EXSTYLE).ToInt64();
                SetWindowLongPtr64(hwnd, GWL_EXSTYLE, new IntPtr(ex | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE));
            };

            BuildContextMenu();

            expandTimer.Tick += (s, e) =>
            {
                expandTimer.Stop();
                if (!dragging && !expanded && IsCursorInCurrentRect()) ExpandNow(true);
            };
            collapseTimer.Tick += (s, e) => CheckCollapse();

            MouseEnter += (s, e) =>
            {
                outsideSince = null;
                if (dragging) return;
                if (!expanded)
                {
                    if (Forms.Control.MouseButtons == Forms.MouseButtons.None) expandTimer.Start();
                }
                else
                {
                    if (collapsingAnim) ExpandNow(true);
                    if (!hoverArmed) { hoverArmed = true; HoverReady?.Invoke(); }
                }
            };
            MouseLeave += (s, e) =>
            {
                expandTimer.Stop();
                hoverArmed = false;
                if (expanded && ShouldAutoTuck && !dashboardOpen && !menuOpen && !dragging && !outsideSince.HasValue)
                    outsideSince = DateTime.UtcNow;
            };

            PreviewMouseLeftButtonDown += (s, e) =>
            {
                expandTimer.Stop();
                hoverArmed = false;
                dragStartCursor = Forms.Cursor.Position;
                dragStartLeft = Left;
                dragStartTop = Top;
                dragging = false;
                pointerDown = true;
                CaptureMouse();
                e.Handled = true;
            };
            MouseMove += (s, e) =>
            {
                if (!pointerDown || !IsMouseCaptured || e.LeftButton != MouseButtonState.Pressed) return;
                var cur = Forms.Cursor.Position;
                double dxPhys = cur.X - dragStartCursor.X;
                double dyPhys = cur.Y - dragStartCursor.Y;
                if (!dragging && Math.Sqrt(dxPhys * dxPhys + dyPhys * dyPhys) < 6) return;
                if (locked) return;
                var dpi = GetCurrentDpi();
                if (!dragging)
                {
                    dragging = true;
                    collapsingAnim = false;
                    animToken++;
                    slideTransform.BeginAnimation(TranslateTransform.XProperty, null);
                    slideTransform.BeginAnimation(TranslateTransform.YProperty, null);
                    slideTransform.X = 0;
                    slideTransform.Y = 0;
                    DragStarted?.Invoke();
                    if (!expanded)
                    {
                        expanded = true;
                        ApplyVisual(true, true);
                        double w = MeasureCapsuleWidth();
                        Width = w;
                        Height = CapsuleHeight;
                        dragStartLeft = cur.X / dpi.DpiScaleX - w / 2;
                        dragStartTop = cur.Y / dpi.DpiScaleY - CapsuleHeight / 2;
                    }
                    else
                    {
                        ApplyVisual(true, true);
                    }
                }
                double nextX = dragStartLeft + dxPhys / dpi.DpiScaleX;
                double nextY = dragStartTop + dyPhys / dpi.DpiScaleY;
                Rect union = GetVirtualWorkAreaDip(dpi);
                Left = Clamp(nextX, union.Left, union.Right - Width);
                Top = Clamp(nextY, union.Top, union.Bottom - Height);
            };
            MouseLeftButtonUp += (s, e) =>
            {
                if (!pointerDown) return;
                pointerDown = false;
                bool wasDragging = dragging;
                dragging = false;
                if (IsMouseCaptured) ReleaseMouseCapture();
                if (wasDragging)
                {
                    var center = new System.Drawing.Point(
                        (int)Math.Round((Left + Width / 2) * GetCurrentDpi().DpiScaleX),
                        (int)Math.Round((Top + Height / 2) * GetCurrentDpi().DpiScaleY));
                    Rect wa = ScreenWorkAreaDip(Forms.Screen.FromPoint(center));
                    var snap = SnapAfterDrag(wa, new Rect(Left, Top, Width, Height));
                    edge = snap.Edge;
                    ratio = snap.Ratio;
                    freeX = snap.X;
                    freeY = snap.Y;
                    if (ShouldAutoTuck && !dashboardOpen && !menuOpen)
                    {
                        outsideSince = DateTime.UtcNow;
                        collapseTimer.Start();
                    }
                    ApplyGeometry(true);
                    onMoved?.Invoke(edge, ratio, freeX, freeY);
                }
                else
                {
                    if (!expanded) ExpandNow(true);
                    onClick?.Invoke();
                }
                e.Handled = true;
            };
            LostMouseCapture += (s, e) =>
            {
                if (!pointerDown && !dragging) return;
                pointerDown = false;
                dragging = false;
                ApplyGeometry(expanded || !ShouldAutoTuck || dashboardOpen);
            };
        }

        static FrameworkElement BuildLogo()
        {
            string iconPath = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "Icons", "TokenBar.png");
            if (File.Exists(iconPath))
            {
                try
                {
                    var bmp = new BitmapImage();
                    bmp.BeginInit();
                    bmp.UriSource = new Uri(iconPath);
                    bmp.CacheOption = BitmapCacheOption.OnLoad;
                    bmp.EndInit();
                    bmp.Freeze();
                    return new Image
                    {
                        Source = bmp,
                        Width = 18,
                        Height = 18,
                        Margin = new Thickness(0, 0, 6, 0),
                        Stretch = Stretch.Uniform,
                        VerticalAlignment = VerticalAlignment.Center
                    };
                }
                catch (Exception) { }
            }
            return new TextBlock
            {
                Text = "◈",
                FontSize = 14,
                Foreground = FreezeBrush(255, 17, 87, 209),
                Margin = new Thickness(0, 0, 6, 0),
                VerticalAlignment = VerticalAlignment.Center
            };
        }

        void BuildContextMenu()
        {
            var menu = new ContextMenu();
            var togglePanelItem = new MenuItem();
            togglePanelItem.Click += (s, e) => { if (!expanded) ExpandNow(true); onClick?.Invoke(); };
            var toggleMetricItem = new MenuItem();
            toggleMetricItem.Click += (s, e) => onToggleCost?.Invoke(!costMode);
            var autoHideItem = new MenuItem { Header = "贴边自动半隐藏", IsCheckable = true };
            autoHideItem.Click += (s, e) => onToggleAutoHide?.Invoke(autoHideItem.IsChecked);
            var lockedItem = new MenuItem { Header = "锁定位置", IsCheckable = true };
            lockedItem.Click += (s, e) => onToggleLocked?.Invoke(lockedItem.IsChecked);
            var resetItem = new MenuItem { Header = "恢复默认位置（右侧中上）" };
            resetItem.Click += (s, e) => onReset?.Invoke();
            var settingsItem = new MenuItem { Header = "悬浮窗设置…" };
            settingsItem.Click += (s, e) => onOpenSettings?.Invoke();
            var hideItem = new MenuItem { Header = "隐藏悬浮窗" };
            hideItem.Click += (s, e) => onHide?.Invoke();
            var exitItem = new MenuItem { Header = "退出 TokenBar" };
            exitItem.Click += (s, e) => onExit?.Invoke();

            menu.Items.Add(togglePanelItem);
            menu.Items.Add(toggleMetricItem);
            menu.Items.Add(new Separator());
            menu.Items.Add(autoHideItem);
            menu.Items.Add(lockedItem);
            menu.Items.Add(resetItem);
            menu.Items.Add(new Separator());
            menu.Items.Add(settingsItem);
            menu.Items.Add(hideItem);
            menu.Items.Add(exitItem);

            menu.Opened += (s, e) =>
            {
                menuOpen = true;
                outsideSince = null;
                if (!expanded) ExpandNow(false);
            };
            menu.Closed += (s, e) =>
            {
                menuOpen = false;
                if (ShouldAutoTuck && !dashboardOpen && !dragging)
                {
                    outsideSince = DateTime.UtcNow;
                    collapseTimer.Start();
                }
            };
            ContextMenuOpening += (s, e) =>
            {
                togglePanelItem.Header = dashboardOpen ? "收起看板" : "展开看板";
                toggleMetricItem.Header = costMode ? "切换为今日 Token" : "切换为今日费用";
                autoHideItem.IsChecked = autoHide;
                autoHideItem.IsEnabled = edge != "free";
                lockedItem.IsChecked = locked;
            };
            ContextMenu = menu;
        }

        DpiScale GetCurrentDpi()
        {
            var src = PresentationSource.FromVisual(this);
            if (src != null) return VisualTreeHelper.GetDpi(this);
            return new DpiScale(1, 1);
        }

        Rect ScreenWorkAreaDip(Forms.Screen screen)
        {
            var dpi = GetCurrentDpi();
            var wa = screen.WorkingArea;
            return new Rect(wa.Left / dpi.DpiScaleX, wa.Top / dpi.DpiScaleY, wa.Width / dpi.DpiScaleX, wa.Height / dpi.DpiScaleY);
        }

        Rect GetVirtualWorkAreaDip(DpiScale dpi)
        {
            double l = double.MaxValue, t = double.MaxValue, r = double.MinValue, b = double.MinValue;
            foreach (var scr in Forms.Screen.AllScreens)
            {
                var wa = scr.WorkingArea;
                l = Math.Min(l, wa.Left / dpi.DpiScaleX);
                t = Math.Min(t, wa.Top / dpi.DpiScaleY);
                r = Math.Max(r, wa.Right / dpi.DpiScaleX);
                b = Math.Max(b, wa.Bottom / dpi.DpiScaleY);
            }
            if (l >= r || t >= b)
                return SystemParameters.WorkArea;
            return new Rect(l, t, r - l, b - t);
        }

        Forms.Screen ResolveTargetScreen()
        {
            var screens = Forms.Screen.AllScreens;
            if (screens.Length == 0) return Forms.Screen.PrimaryScreen;
            if (edge == "free" && IsFinite(freeX) && IsFinite(freeY) && freeX >= 0 && freeY >= 0)
            {
                var dpi = GetCurrentDpi();
                var pt = new System.Drawing.Point((int)Math.Round((freeX + 30) * dpi.DpiScaleX), (int)Math.Round((freeY + 15) * dpi.DpiScaleY));
                foreach (var scr in screens)
                {
                    if (scr.WorkingArea.Contains(pt)) return scr;
                }
            }
            return Forms.Screen.PrimaryScreen;
        }

        public Rect MonitorWorkAreaDip() => ScreenWorkAreaDip(ResolveTargetScreen());

        public Rect ExpandedScreenRect()
        {
            Rect wa = MonitorWorkAreaDip();
            double w = MeasureCapsuleWidth();
            return ComputeExpandedRect(wa, edge, ratio, freeX, freeY, w, CapsuleHeight);
        }

        double MeasureCapsuleWidth()
        {
            capsulePanel.Measure(new Size(double.PositiveInfinity, CapsuleHeight));
            double measured = Math.Ceiling(capsulePanel.DesiredSize.Width) + 4;
            capsuleWidthCache = Clamp(measured, 78, 220);
            return capsuleWidthCache;
        }

        public void SetValueText(string text, string tooltip)
        {
            label.Text = text ?? "";
            ToolTip = string.IsNullOrEmpty(tooltip) ? null : tooltip;
            double w = MeasureCapsuleWidth();
            if (expanded && !dragging)
            {
                Rect r = ComputeExpandedRect(MonitorWorkAreaDip(), edge, ratio, freeX, freeY, w, CapsuleHeight);
                Width = r.Width;
                Height = r.Height;
                Left = r.Left;
                Top = r.Top;
            }
        }

        public void ApplyConfig(string newEdge, double newRatio, double newFreeX, double newFreeY, bool newAutoHide, bool newLocked, bool newCostMode)
        {
            edge = (newEdge == "right" || newEdge == "left" || newEdge == "top" || newEdge == "free") ? newEdge : "right";
            ratio = IsFinite(newRatio) ? Clamp(newRatio, 0.06, 0.88) : 0.24;
            freeX = newFreeX;
            freeY = newFreeY;
            autoHide = newAutoHide;
            locked = newLocked;
            costMode = newCostMode;
            if (!dragging)
            {
                bool showExpanded = !ShouldAutoTuck || dashboardOpen || menuOpen;
                expanded = showExpanded;
                ApplyGeometry(showExpanded);
                if (ShouldAutoTuck && showExpanded && !dashboardOpen && !menuOpen)
                {
                    outsideSince = DateTime.UtcNow;
                    collapseTimer.Start();
                }
                else if (showExpanded && ShouldAutoTuck)
                {
                    collapseTimer.Start();
                }
                else if (!showExpanded)
                {
                    collapseTimer.Stop();
                }
            }
        }

        public void SetDashboardOpen(bool open)
        {
            dashboardOpen = open;
            if (open)
            {
                outsideSince = null;
                expandTimer.Stop();
                if (!expanded || collapsingAnim) ExpandNow(false);
                else ApplyGeometry(true);
            }
            else if (ShouldAutoTuck && !menuOpen && !dragging)
            {
                outsideSince = IsCursorInCurrentRect() ? (DateTime?)null : DateTime.UtcNow;
                collapseTimer.Start();
            }
        }

        public void RepositionToCurrentScreen()
        {
            if (dragging) return;
            ApplyGeometry(expanded || !ShouldAutoTuck || dashboardOpen || menuOpen);
        }

        public bool ContainsCursor()
        {
            if (!IsVisible) return false;
            return IsCursorInCurrentRect();
        }

        bool IsCursorInCurrentRect()
        {
            var cur = Forms.Cursor.Position;
            var dpi = GetCurrentDpi();
            double x = cur.X / dpi.DpiScaleX;
            double y = cur.Y / dpi.DpiScaleY;
            return x >= Left - 2 && x <= Left + Width + 2 && y >= Top - 2 && y <= Top + Height + 2;
        }

        void ApplyVisual(bool showExpanded, bool isDraggingVisual)
        {
            bool hc = SystemParameters.HighContrast;
            if (!showExpanded)
            {
                rootBorder.Child = tabIndicator;
                rootBorder.Opacity = 0.90;
                rootBorder.Background = hc ? SystemColors.WindowBrush : FreezeBrush(240, 255, 255, 255);
                rootBorder.BorderBrush = hc ? SystemColors.WindowTextBrush : FreezeBrush(255, 187, 209, 242);
                tabIndicator.Background = hc ? SystemColors.HighlightBrush : FreezeBrush(255, 17, 87, 209);
                if (edge == "right")
                {
                    rootBorder.CornerRadius = new CornerRadius(6, 0, 0, 6);
                    rootBorder.BorderThickness = new Thickness(1, 1, 0, 1);
                    tabIndicator.Width = 3.5;
                    tabIndicator.Height = 24;
                }
                else if (edge == "left")
                {
                    rootBorder.CornerRadius = new CornerRadius(0, 6, 6, 0);
                    rootBorder.BorderThickness = new Thickness(0, 1, 1, 1);
                    tabIndicator.Width = 3.5;
                    tabIndicator.Height = 24;
                }
                else
                {
                    rootBorder.CornerRadius = new CornerRadius(0, 0, 6, 6);
                    rootBorder.BorderThickness = new Thickness(1, 0, 1, 1);
                    tabIndicator.Width = 24;
                    tabIndicator.Height = 3.5;
                }
                tabIndicator.HorizontalAlignment = HorizontalAlignment.Center;
                tabIndicator.VerticalAlignment = VerticalAlignment.Center;
                Cursor = Cursors.Hand;
                return;
            }

            rootBorder.Child = capsulePanel;
            rootBorder.Opacity = 1.0;
            if (hc)
            {
                rootBorder.Background = SystemColors.WindowBrush;
                rootBorder.BorderBrush = SystemColors.HighlightBrush;
                label.Foreground = SystemColors.WindowTextBrush;
            }
            else
            {
                var bg = new LinearGradientBrush(Color.FromArgb(250, 255, 255, 255), Color.FromArgb(242, 238, 244, 253), 65);
                bg.Freeze();
                rootBorder.Background = bg;
                rootBorder.BorderBrush = dashboardOpen || isDraggingVisual ? FreezeBrush(255, 17, 87, 209) : FreezeBrush(255, 191, 211, 240);
                label.Foreground = FreezeBrush(255, 23, 32, 51);
            }
            if (isDraggingVisual || edge == "free")
            {
                rootBorder.CornerRadius = new CornerRadius(17);
                rootBorder.BorderThickness = new Thickness(1);
            }
            else if (edge == "right")
            {
                rootBorder.CornerRadius = new CornerRadius(17, 0, 0, 17);
                rootBorder.BorderThickness = new Thickness(1, 1, 0, 1);
            }
            else if (edge == "left")
            {
                rootBorder.CornerRadius = new CornerRadius(0, 17, 17, 0);
                rootBorder.BorderThickness = new Thickness(0, 1, 1, 1);
            }
            else
            {
                rootBorder.CornerRadius = new CornerRadius(0, 0, 14, 14);
                rootBorder.BorderThickness = new Thickness(1, 0, 1, 1);
            }
            Cursor = locked ? Cursors.Hand : Cursors.SizeAll;
        }

        void ApplyGeometry(bool showExpanded)
        {
            animToken++;
            collapsingAnim = false;
            slideTransform.BeginAnimation(TranslateTransform.XProperty, null);
            slideTransform.BeginAnimation(TranslateTransform.YProperty, null);
            slideTransform.X = 0;
            slideTransform.Y = 0;
            expanded = showExpanded;
            ApplyVisual(showExpanded, false);
            Rect wa = MonitorWorkAreaDip();
            Rect r = showExpanded ? ComputeExpandedRect(wa, edge, ratio, freeX, freeY, MeasureCapsuleWidth(), CapsuleHeight) : ComputeTuckedRect(wa, edge, ratio);
            Width = r.Width;
            Height = r.Height;
            Left = r.Left;
            Top = r.Top;
        }

        void ExpandNow(bool animate)
        {
            animToken++;
            collapsingAnim = false;
            outsideSince = null;
            expanded = true;
            ApplyVisual(true, false);
            Rect wa = MonitorWorkAreaDip();
            Rect r = ComputeExpandedRect(wa, edge, ratio, freeX, freeY, MeasureCapsuleWidth(), CapsuleHeight);
            Width = r.Width;
            Height = r.Height;
            Left = r.Left;
            Top = r.Top;
            slideTransform.BeginAnimation(TranslateTransform.XProperty, null);
            slideTransform.BeginAnimation(TranslateTransform.YProperty, null);
            slideTransform.X = 0;
            slideTransform.Y = 0;
            if (animate && SystemParameters.ClientAreaAnimation)
            {
                double fromX = edge == "right" ? Math.Min(36, r.Width * 0.45) : edge == "left" ? -Math.Min(36, r.Width * 0.45) : 0;
                double fromY = edge == "top" ? -18 : 0;
                var ease = new CubicEase { EasingMode = EasingMode.EaseOut };
                if (fromX != 0) slideTransform.BeginAnimation(TranslateTransform.XProperty, new DoubleAnimation(fromX, 0, TimeSpan.FromMilliseconds(180)) { EasingFunction = ease });
                if (fromY != 0) slideTransform.BeginAnimation(TranslateTransform.YProperty, new DoubleAnimation(fromY, 0, TimeSpan.FromMilliseconds(180)) { EasingFunction = ease });
            }
            if (ShouldAutoTuck) collapseTimer.Start();
            hoverArmed = true;
            HoverReady?.Invoke();
        }

        void CollapseNow()
        {
            if (!expanded || collapsingAnim || !ShouldAutoTuck || dashboardOpen || menuOpen || dragging) return;
            hoverArmed = false;
            int token = ++animToken;
            collapsingAnim = true;
            if (!SystemParameters.ClientAreaAnimation)
            {
                collapseTimer.Stop();
                ApplyGeometry(false);
                return;
            }
            double toX = edge == "right" ? Math.Min(36, Width * 0.45) : edge == "left" ? -Math.Min(36, Width * 0.45) : 0;
            double toY = edge == "top" ? -18 : 0;
            var anim = new DoubleAnimation(0, toX != 0 ? toX : toY, TimeSpan.FromMilliseconds(150))
            {
                EasingFunction = new CubicEase { EasingMode = EasingMode.EaseIn }
            };
            anim.Completed += (s, e) =>
            {
                if (token != animToken) return;
                collapsingAnim = false;
                if (dashboardOpen || menuOpen || dragging || !ShouldAutoTuck || IsCursorInCurrentRect())
                {
                    ExpandNow(true);
                    return;
                }
                collapseTimer.Stop();
                ApplyGeometry(false);
            };
            if (toX != 0) slideTransform.BeginAnimation(TranslateTransform.XProperty, anim);
            else slideTransform.BeginAnimation(TranslateTransform.YProperty, anim);
        }

        void CheckCollapse()
        {
            if (!ShouldAutoTuck || !expanded)
            {
                collapseTimer.Stop();
                outsideSince = null;
                return;
            }
            if (dashboardOpen || menuOpen || dragging || IsCursorInCurrentRect())
            {
                outsideSince = null;
                if (collapsingAnim) ExpandNow(true);
                return;
            }
            if (!outsideSince.HasValue) outsideSince = DateTime.UtcNow;
            if ((DateTime.UtcNow - outsideSince.Value).TotalMilliseconds >= 380) CollapseNow();
        }
    }
}
