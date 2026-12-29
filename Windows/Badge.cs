using System;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;

namespace TokenBar
{
    // Windows notification icons do not support text. An optional borderless label
    // provides a persistent daily figure without modifying Explorer's taskbar.
    sealed class Badge : Window
    {
        readonly TextBlock label = new TextBlock
        {
            Foreground = Brushes.White,
            FontSize = 13,
            FontWeight = FontWeights.SemiBold,
            VerticalAlignment = VerticalAlignment.Center,
            Margin = new Thickness(11, 0, 11, 0)
        };
        public Badge(Action click, Action<double, double> moved)
        {
            WindowStyle = WindowStyle.None; AllowsTransparency = true; Background = Brushes.Transparent;
            ResizeMode = ResizeMode.NoResize; Topmost = true; ShowInTaskbar = false; ShowActivated = false;
            Height = 30; SizeToContent = SizeToContent.Width;
            Content = new Border
            {
                Background = new SolidColorBrush(Color.FromArgb(235, 18, 76, 179)),
                CornerRadius = new CornerRadius(14),
                Child = label
            };
            Point start = new Point();
            bool dragging = false;
            MouseLeftButtonDown += (s, e) => { start = e.GetPosition(this); dragging = false; CaptureMouse(); };
            MouseMove += (s, e) =>
            {
                if (!IsMouseCaptured || e.LeftButton != MouseButtonState.Pressed) return;
                var delta = e.GetPosition(this) - start;
                if (!dragging && delta.Length < 4) return;
                dragging = true; Left += delta.X; Top += delta.Y;
            };
            MouseLeftButtonUp += (s, e) =>
            {
                ReleaseMouseCapture();
                if (dragging) moved(Left, Top); else click();
            };
        }
        public void SetValueText(string text) { label.Text = text; }
    }
}
