using System;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Drawing.Text;
using System.Runtime.InteropServices;
using System.Windows.Forms;

namespace ScreenText
{
    internal sealed class TranslationSurface : UserControl
    {
        internal static readonly Size DockSize = new Size(250, 56);
        internal const int CornerRadius = 22;

        private const int Pick = 0;
        private const int Live = 1;
        private const int Clipboard = 2;
        private const int Options = 3;
        private const int MoveDock = 4;
        private const int CellWidth = 46;
        private const int Start = 10;
        private const uint GetClientAreaAnimation = 0x1042;
        private static readonly Color Slate = Color.FromArgb(40, 51, 61);
        private static readonly Color Ink = Color.FromArgb(235, 243, 249);
        private static readonly Color ActiveInk = Color.FromArgb(192, 233, 255);
        private static readonly string[] Names = { "圈选翻译", "启动实时翻译", "复制译文", "设置", "移动停靠栏" };
        private static readonly string[] ControlNames = { "PickRegion", "LiveMode", "CopyTranslation", "DockSettings", "MoveDock" };
        private static readonly RectangleF Face = new RectangleF(4F, 2F, DockSize.Width - 8F, DockSize.Height - 4F);
        private static readonly PointF DockCenter = new PointF(DockSize.Width / 2F, DockSize.Height / 2F);
        private readonly DockButton[] buttons = new DockButton[Names.Length];
        private readonly float[] scales = new float[Names.Length];
        private readonly Timer motion = new Timer { Interval = 16 };
        private readonly Timer tooltipDelay = new Timer { Interval = 160 };
        private readonly Stopwatch clock = Stopwatch.StartNew();
        private Bitmap frame;
        private DockLabel tooltip;
        private bool dirty = true;
        private bool busy;
        private bool liveEnabled;
        private bool livePaused;
        private bool settingsOpen;
        private bool moving;
        private bool pointerInside;
        private string shortcut;
        private int hovered = -1;
        private int focus = -1;
        private int pressed = -1;
        private int tooltipItem = -1;
        private PointF pointer;
        private float light;
        private float pitch;
        private float yaw;
        private double lastTick;

        internal new Button Select { get { return buttons[Pick]; } }
        internal Button LiveMode { get { return buttons[Live]; } }
        internal Button Copy { get { return buttons[Clipboard]; } }
        internal Button Settings { get { return buttons[Options]; } }
        internal Button MoveHandle { get { return buttons[MoveDock]; } }
        internal event EventHandler FrameChanged;

        internal TranslationSurface()
        {
            SetStyle(ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer |
                     ControlStyles.UserPaint | ControlStyles.ResizeRedraw, true);
            AutoScaleMode = AutoScaleMode.None;
            Size = DockSize;
            Dock = DockStyle.Fill;
            BackColor = Slate;
            TabStop = false;
            AccessibleName = Program.ProductName + "停靠栏";

            for (int index = 0; index < buttons.Length; index++)
            {
                int item = index;
                var button = new DockButton(this)
                {
                    Name = ControlNames[index],
                    AccessibleName = Names[index],
                    AccessibleDescription = index == MoveDock
                        ? "按住并拖动。也可按 Enter 后用方向键移动，按 Esc 退出。"
                        : null,
                    TabIndex = index,
                    Margin = Padding.Empty,
                    Cursor = index == MoveDock ? Cursors.SizeAll : Cursors.Hand
                };
                buttons[index] = button;
                scales[index] = 1F;
                button.MouseEnter += (sender, args) => TrackPointer(PointToClient(Cursor.Position));
                button.MouseMove += (sender, args) => TrackPointer(new Point(button.Left + args.X, button.Top + args.Y));
                button.MouseLeave += (sender, args) => CheckPointer();
                button.MouseDown += (sender, args) => SetPressed(args.Button == MouseButtons.Left ? item : -1);
                button.MouseUp += (sender, args) => SetPressed(-1);
                button.MouseCaptureChanged += (sender, args) => { if (!button.Capture && pressed == item) SetPressed(-1); };
                button.GotFocus += (sender, args) => { focus = item; ChangeTooltip(); Redraw(); };
                button.LostFocus += (sender, args) => { if (focus == item) focus = -1; ChangeTooltip(); Redraw(); };
                button.EnabledChanged += (sender, args) => Redraw();
                Controls.Add(button);
            }

            motion.Tick += (sender, args) => StepMotion();
            tooltipDelay.Tick += (sender, args) => ShowTooltip();
            LayoutButtons();
        }

        internal void SetBusy(bool value)
        {
            if (busy == value)
                return;
            busy = value;
            UpdateSelectDescription();
            ChangeTooltip(true);
            Redraw();
        }

        internal void SetLiveState(bool enabled, bool paused, string status = null)
        {
            paused = enabled && paused;
            string description = enabled ? status ?? (paused ? "实时翻译已暂停" : "实时翻译运行中") : null;
            if (liveEnabled == enabled && livePaused == paused && LiveMode.AccessibleDescription == description)
                return;

            liveEnabled = enabled;
            livePaused = paused;
            if (tooltip != null)
                tooltip.SetCaptureExclusion(enabled);
            LiveMode.AccessibleName = enabled ? "停止实时翻译" : Names[Live];
            LiveMode.AccessibleDescription = description;
            if (tooltipItem == Live)
                ChangeTooltip(true);
            Redraw();
        }

        internal void SetSettingsOpen(bool value)
        {
            if (settingsOpen == value)
                return;
            settingsOpen = value;
            ChangeTooltip();
            Redraw();
        }

        internal void SetMoveMode(bool value)
        {
            if (moving == value)
                return;
            moving = value;
            if (value)
            {
                hovered = -1;
                pointerInside = false;
            }
            ChangeTooltip();
            Animate();
        }

        internal Rectangle UnexcludedLabelBounds(Rectangle target)
        {
            return tooltip != null && tooltip.Visible && tooltip.Bounds.IntersectsWith(target) &&
                   !tooltip.SetCaptureExclusion(true) ? tooltip.Bounds : Rectangle.Empty;
        }

        internal Rectangle VisibleLabelBounds
        {
            get { return tooltip != null && tooltip.Visible ? tooltip.Bounds : Rectangle.Empty; }
        }

        internal void SetShortcut(string value)
        {
            shortcut = value;
            UpdateSelectDescription();
            ChangeTooltip(true);
        }

        private void UpdateSelectDescription()
        {
            Select.AccessibleDescription = busy ? "正在处理，可重新圈选" : shortcut;
        }

        protected override bool ProcessDialogKey(Keys keyData)
        {
            if (keyData == Keys.Left || keyData == Keys.Right)
            {
                int direction = keyData == Keys.Right ? 1 : -1;
                int index = focus >= 0 ? focus : Pick;
                for (int i = 0; i < buttons.Length; i++)
                {
                    index = (index + direction + buttons.Length) % buttons.Length;
                    if (buttons[index].CanSelect)
                        return buttons[index].Focus();
                }
            }
            return base.ProcessDialogKey(keyData);
        }

        protected override void OnSizeChanged(EventArgs e)
        {
            base.OnSizeChanged(e);
            LayoutButtons();
            Redraw();
        }

        private void LayoutButtons()
        {
            for (int index = 0; index < buttons.Length; index++)
            {
                var button = buttons[index];
                if (button == null)
                    continue;
                int left = ScaleX(Start + index * CellWidth);
                int right = ScaleX(Start + (index + 1) * CellWidth);
                button.SetBounds(left, ScaleY(5), right - left, ScaleY(51) - ScaleY(5));
            }
        }

        private int ScaleX(float x) { return (int)Math.Round(x * ClientSize.Width / DockSize.Width); }
        private int ScaleY(float y) { return (int)Math.Round(y * ClientSize.Height / DockSize.Height); }
        private static float Center(int index) { return Start + CellWidth * (index + 0.5F); }
        private static float Clamp(float value, float limit) { return Math.Max(-limit, Math.Min(limit, value)); }

        protected override void OnMouseMove(MouseEventArgs e)
        {
            base.OnMouseMove(e);
            TrackPointer(e.Location);
        }

        protected override void OnMouseLeave(EventArgs e)
        {
            base.OnMouseLeave(e);
            CheckPointer();
        }

        protected override void OnVisibleChanged(EventArgs e)
        {
            base.OnVisibleChanged(e);
            if (!Visible && !Disposing && !IsDisposed && motion != null)
            {
                hovered = -1;
                pressed = -1;
                pointerInside = false;
                pointer = DockCenter;
                ChangeTooltip();
                Snap();
                motion.Stop();
                Redraw();
            }
        }

        protected override void OnSystemColorsChanged(EventArgs e)
        {
            base.OnSystemColorsChanged(e);
            if (!Disposing && motion != null)
                Animate();
        }

        private void CheckPointer()
        {
            if (IsHandleCreated && !Disposing)
                TrackPointer(PointToClient(Cursor.Position));
        }

        private void TrackPointer(Point location)
        {
            var nextPointer = !moving && ClientRectangle.Contains(location)
                ? new PointF(location.X * DockSize.Width / (float)ClientSize.Width,
                             location.Y * DockSize.Height / (float)ClientSize.Height)
                : new PointF(-1F, -1F);
            bool inside = IsOnFace(nextPointer);
            int item = -1;
            if (inside)
                for (int index = 0; index < buttons.Length; index++)
                {
                    if (buttons[index] != null && buttons[index].Bounds.Contains(location))
                    {
                        item = index;
                        break;
                    }
                }

            if (!inside)
                nextPointer = DockCenter;
            bool moved = nextPointer != pointer || item != hovered || inside != pointerInside;
            pointer = nextPointer;
            pointerInside = inside;
            if (item != hovered)
            {
                hovered = item;
                ChangeTooltip();
            }
            if (moved)
                Animate();
        }

        private static bool IsOnFace(PointF point)
        {
            // A few extra pixels follow the projected outline when it tilts.
            var bounds = RectangleF.Inflate(Face, 2F, 1F);
            if (!bounds.Contains(point))
                return false;
            float x = Math.Max(0F, Math.Abs(point.X - DockCenter.X) - (bounds.Width / 2F - CornerRadius));
            float y = Math.Max(0F, Math.Abs(point.Y - DockCenter.Y) - (bounds.Height / 2F - CornerRadius));
            return x * x + y * y <= CornerRadius * CornerRadius;
        }

        private void SetPressed(int index)
        {
            if (pressed != index)
            {
                pressed = index;
                Animate();
            }
        }

        private void ChangeTooltip(bool refresh = false)
        {
            if (Disposing || IsDisposed)
                return;
            int item = hovered >= 0 ? hovered : ShowFocusCues ? focus : -1;
            if (!Visible || settingsOpen || moving)
                item = -1;
            if (tooltipItem == item && !refresh)
                return;
            tooltipItem = item;
            tooltipDelay.Stop();
            if (tooltip != null)
                tooltip.Hide();
            if (item >= 0)
                tooltipDelay.Start();
        }

        private void ShowTooltip()
        {
            tooltipDelay.Stop();
            if (tooltipItem < 0 || !Visible || !IsHandleCreated)
                return;
            string label = Names[tooltipItem];
            if (tooltipItem == Pick)
            {
                if (busy)
                    label += "\n正在处理";
                else if (!string.IsNullOrEmpty(shortcut))
                    label += "\n" + shortcut;
            }
            else if (tooltipItem == Live && liveEnabled)
            {
                label = LiveMode.AccessibleName + "\n" + LiveMode.AccessibleDescription;
            }
            if (tooltip == null)
                tooltip = new DockLabel();
            tooltip.Present(label, PointToScreen(new Point(ScaleX(Center(tooltipItem)), 0)),
                            Height, Screen.FromControl(this).WorkingArea,
                            (float)Height / DockSize.Height, liveEnabled);
        }

        internal static bool EffectsEnabled
        {
            get
            {
                uint animate;
                return !SystemInformation.HighContrast &&
                    (SystemParametersInfoW(GetClientAreaAnimation, 0, out animate, 0)
                        ? animate != 0 : SystemInformation.IsMenuAnimationEnabled);
            }
        }

        [DllImport("user32.dll")]
        private static extern bool SystemParametersInfoW(uint action, uint param, out uint value, uint flags);

        private float TargetScale(int item)
        {
            if (pressed == item)
                return 0.95F;
            if (hovered < 0)
                return 1F;
            if (hovered == item)
                return 1.35F;
            return Math.Abs(hovered - item) == 1 ? 1.09F : 1F;
        }

        private void Animate()
        {
            if (!EffectsEnabled || !Visible)
            {
                Snap();
                motion.Stop();
            }
            else if (!motion.Enabled)
            {
                lastTick = clock.Elapsed.TotalSeconds;
                motion.Start();
            }
            Redraw();
        }

        private void Snap()
        {
            pitch = yaw = 0F;
            light = pointerInside && !SystemInformation.HighContrast ? 1F : 0F;
            for (int index = 0; index < scales.Length; index++)
            {
                if (buttons[index] != null)
                    scales[index] = TargetScale(index);
            }
        }

        private void StepMotion()
        {
            if (!EffectsEnabled)
            {
                Snap();
                motion.Stop();
                Redraw();
                return;
            }

            double now = clock.Elapsed.TotalSeconds;
            float time = Clamp((float)(now - lastTick), 0.05F);
            lastTick = now;
            float follow = 1F - (float)Math.Exp(-time * 16F);
            float targetPitch = pointerInside ? (DockCenter.Y - pointer.Y) / DockCenter.Y * 3.1F : 0F;
            float targetYaw = pointerInside ? (pointer.X - DockCenter.X) / DockCenter.X * 3.1F : 0F;
            float angle = (float)Math.Sqrt(targetPitch * targetPitch + targetYaw * targetYaw);
            if (angle > 4F)
            {
                targetPitch *= 4F / angle;
                targetYaw *= 4F / angle;
            }

            float targetLight = pointerInside ? 1F : 0F;
            pitch += (targetPitch - pitch) * follow;
            yaw += (targetYaw - yaw) * follow;
            light += (targetLight - light) * follow;

            bool settled = Math.Abs(pitch - targetPitch) < 0.012F &&
                           Math.Abs(yaw - targetYaw) < 0.012F && Math.Abs(light - targetLight) < 0.004F;
            for (int index = 0; index < scales.Length; index++)
            {
                float scale = TargetScale(index);
                scales[index] += (scale - scales[index]) * follow;
                if (Math.Abs(scales[index] - scale) >= 0.003F)
                    settled = false;
            }

            if (settled)
            {
                pitch = targetPitch;
                yaw = targetYaw;
                light = targetLight;
                for (int index = 0; index < scales.Length; index++)
                    scales[index] = TargetScale(index);
                motion.Stop();
            }
            Redraw();
        }

        private void Redraw()
        {
            dirty = true;
            Invalidate(true);
            var changed = FrameChanged;
            if (changed != null)
                changed(this, EventArgs.Empty);
        }

        protected override void OnPaintBackground(PaintEventArgs e) { }

        protected override void OnPaint(PaintEventArgs e)
        {
            DrawFrame(e.Graphics, 0, 0);
            base.OnPaint(e);
        }

        private void DrawFrame(Graphics target, int left, int top)
        {
            var image = RenderFrame();
            if (image != null)
            {
                target.Clear(SystemInformation.HighContrast ? SystemColors.Window : Slate);
                target.DrawImage(image, new Rectangle(left, top, image.Width, image.Height),
                                 new Rectangle(0, 0, image.Width, image.Height), GraphicsUnit.Pixel);
            }
        }

        internal Bitmap RenderFrame()
        {
            if (ClientSize.Width == 0 || ClientSize.Height == 0 || Disposing || IsDisposed)
                return null;
            if (frame == null || frame.Size != ClientSize)
            {
                if (frame != null)
                    frame.Dispose();
                frame = new Bitmap(ClientSize.Width, ClientSize.Height, PixelFormat.Format32bppPArgb);
                dirty = true;
            }
            if (dirty)
            {
                using (var graphics = Graphics.FromImage(frame))
                {
                    graphics.Clear(Color.Transparent);
                    graphics.SmoothingMode = SmoothingMode.AntiAlias;
                    graphics.ScaleTransform(ClientSize.Width / (float)DockSize.Width, ClientSize.Height / (float)DockSize.Height);
                    PaintGlass(graphics);
                }
                dirty = false;
            }
            return frame;
        }

        private void PaintGlass(Graphics graphics)
        {
            bool contrast = SystemInformation.HighContrast;
            var projection = new GlassProjection(pitch, yaw);
            using (var face = projection.Outline(Face, CornerRadius))
            {
                if (contrast)
                {
                    graphics.FillPath(SystemBrushes.Window, face);
                    using (var systemEdge = new Pen(SystemColors.WindowText, 1F))
                        graphics.DrawPath(systemEdge, face);
                }
                else
                {
                    using (var fill = new LinearGradientBrush(Face, Color.FromArgb(172, 56, 76, 96),
                               Color.FromArgb(212, 29, 43, 58), LinearGradientMode.Vertical))
                        graphics.FillPath(fill, face);
                    if (light > 0.004F)
                        PaintLight(graphics, face, projection.At(pointer));
                }
            }

            for (int index = 0; index < buttons.Length; index++)
            {
                if (buttons[index] == null)
                    continue;
                float lift = Math.Max(0F, scales[index] - 1F) * 10F;
                PointF center = projection.At(new PointF(Center(index), DockCenter.Y - lift));
                bool selected = index == ActiveItem || (index == MoveDock && moving);
                PaintGlyph(graphics, index, center, scales[index], contrast, selected);
                if (focus == index && ShowFocusCues)
                {
                    using (var pen = new Pen(contrast ? SystemColors.WindowText : Ink, 1.4F)
                        { StartCap = LineCap.Round, EndCap = LineCap.Round })
                    {
                        float x = Center(index);
                        float y = DockCenter.Y + 16F;
                        graphics.DrawLine(pen, projection.At(new PointF(x - 4F, y)),
                                          projection.At(new PointF(x + 4F, y)));
                    }
                }
            }
        }

        private int ActiveItem
        {
            get { return settingsOpen ? Options : liveEnabled ? Live : Pick; }
        }

        private void PaintLight(Graphics graphics, GraphicsPath face, PointF center)
        {
            using (var spot = new GraphicsPath())
            {
                spot.AddEllipse(center.X - 96F, center.Y - 62F, 192F, 124F);
                using (var glow = new PathGradientBrush(spot))
                {
                    glow.CenterPoint = center;
                    glow.CenterColor = Color.FromArgb((int)(34F * light), 193, 224, 248);
                    glow.SurroundColors = new[] { Color.FromArgb(0, 193, 224, 248) };
                    graphics.FillPath(glow, face);
                }
            }
        }

        private void PaintGlyph(Graphics graphics, int item, PointF center, float scale, bool contrast, bool selected)
        {
            Color color = contrast ? SystemColors.WindowText : selected ? ActiveInk : Ink;
            if (!contrast && item == Live && livePaused)
                color = Color.FromArgb(241, 204, 137);
            if (!buttons[item].Enabled)
                color = contrast ? SystemColors.GrayText : Color.FromArgb(139, 157, 174);
            var state = graphics.Save();
            graphics.TranslateTransform(center.X, center.Y);
            graphics.ScaleTransform(scale, scale);
            using (var pen = new Pen(color, 1.65F) { StartCap = LineCap.Round, EndCap = LineCap.Round, LineJoin = LineJoin.Round })
            {
                switch (item)
                {
                    case Pick:
                        for (int y = -1; y <= 1; y += 2)
                            for (int x = -1; x <= 1; x += 2)
                                graphics.DrawLines(pen, new[] { new PointF(x * 8F, y * 4F),
                                                               new PointF(x * 8F, y * 8F),
                                                               new PointF(x * 4F, y * 8F) });
                        if (busy)
                        {
                            using (var dot = new SolidBrush(color))
                                for (int x = -3; x <= 3; x += 3)
                                    graphics.FillEllipse(dot, x - 0.8F, -0.8F, 1.6F, 1.6F);
                        }
                        else
                        {
                            graphics.DrawLine(pen, -3.5F, -2F, 3.5F, -2F);
                            graphics.DrawLine(pen, -3.5F, 2F, 1.7F, 2F);
                        }
                        break;
                    case Live:
                        graphics.DrawLine(pen, -5.25F, -5.6F, 5.25F, -5.6F);
                        graphics.DrawLine(pen, -8.5F, 0F, 8.5F, 0F);
                        graphics.DrawLine(pen, -5.25F, 5.6F, 5.25F, 5.6F);
                        break;
                    case Clipboard:
                        graphics.DrawLines(pen, new[] { new PointF(-7F, 3.2F), new PointF(-8.5F, 3.2F),
                                                       new PointF(-8.5F, -8F), new PointF(2.7F, -8F),
                                                       new PointF(2.7F, -6.8F) });
                        using (var front = GlassOptics.RoundedRectangle(new RectangleF(-4.5F, -4.5F, 12.5F, 12.5F), 2F))
                            graphics.DrawPath(pen, front);
                        break;
                    case Options:
                        for (int row = -1; row <= 1; row++)
                        {
                            float y = row * 5.7F;
                            float x = row == 0 ? 3.2F : -3.2F;
                            graphics.DrawLine(pen, -8F, y, x - 2.0F, y);
                            graphics.DrawLine(pen, x + 2.0F, y, 8F, y);
                            graphics.DrawEllipse(pen, x - 1.65F, y - 1.65F, 3.3F, 3.3F);
                        }
                        break;
                    case MoveDock:
                        graphics.DrawLine(pen, -8.5F, 0F, 8.5F, 0F);
                        graphics.DrawLine(pen, 0F, -8.5F, 0F, 8.5F);
                        for (int sign = -1; sign <= 1; sign += 2)
                        {
                            graphics.DrawLines(pen, new[] { new PointF(-3.3F, sign * 5.1F),
                                                           new PointF(0F, sign * 8.5F),
                                                           new PointF(3.3F, sign * 5.1F) });
                            graphics.DrawLines(pen, new[] { new PointF(sign * 5.1F, -3.3F),
                                                           new PointF(sign * 8.5F, 0F),
                                                           new PointF(sign * 5.1F, 3.3F) });
                        }
                        break;
                }
            }
            graphics.Restore(state);
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing)
            {
                motion.Dispose();
                tooltipDelay.Dispose();
                if (tooltip != null)
                    tooltip.Dispose();
                if (frame != null)
                {
                    frame.Dispose();
                    frame = null;
                }
            }
            base.Dispose(disposing);
        }

        private struct GlassProjection
        {
            private readonly float sinX;
            private readonly float cosX;
            private readonly float sinY;
            private readonly float cosY;

            internal GlassProjection(float pitch, float yaw)
            {
                double x = pitch * Math.PI / 180.0;
                double y = yaw * Math.PI / 180.0;
                sinX = (float)Math.Sin(x);
                cosX = (float)Math.Cos(x);
                sinY = (float)Math.Sin(y);
                cosY = (float)Math.Cos(y);
            }

            internal PointF At(PointF point)
            {
                float x = point.X - DockSize.Width / 2F;
                float y = point.Y - DockSize.Height / 2F;
                float depth = -x * sinY + y * sinX * cosY;
                float perspective = 480F / (480F - depth);
                return new PointF(DockSize.Width / 2F + (x * cosY + y * sinX * sinY) * perspective,
                                  DockSize.Height / 2F + y * cosX * perspective);
            }

            internal GraphicsPath Outline(RectangleF bounds, float radius)
            {
                var path = GlassOptics.RoundedRectangle(bounds, radius);
                if (sinX == 0F && sinY == 0F)
                    return path;
                using (path)
                {
                    // Project the Bézier control points to keep the round contour smooth at high DPI.
                    PointF[] points = path.PathPoints;
                    for (int index = 0; index < points.Length; index++)
                        points[index] = At(points[index]);
                    return new GraphicsPath(points, path.PathTypes, path.FillMode);
                }
            }
        }

        internal sealed class DockLabel : Form
        {
            private const int TopmostStyle = 0x00000008;
            private const int ToolWindowStyle = 0x00000080;
            private const int TransparentStyle = 0x00000020;
            private const int NoActivateStyle = 0x08000000;
            private bool captureExcluded;

            internal DockLabel()
            {
                AutoScaleMode = AutoScaleMode.None;
                FormBorderStyle = FormBorderStyle.None;
                StartPosition = FormStartPosition.Manual;
                ShowInTaskbar = false;
                AccessibleRole = AccessibleRole.ToolTip;
            }

            protected override bool ShowWithoutActivation { get { return true; } }

            protected override CreateParams CreateParams
            {
                get
                {
                    var style = base.CreateParams;
                    // The managed TopMost property makes Form.Show try to focus the window.
                    style.ExStyle |= LayeredWindow.Style | TopmostStyle | ToolWindowStyle |
                                     TransparentStyle | NoActivateStyle;
                    return style;
                }
            }

            internal bool SetCaptureExclusion(bool value)
            {
                if (IsHandleCreated && value != captureExcluded &&
                    LiveWindowCapture.SetCaptureExclusion(Handle, value))
                    captureExcluded = value;
                return value == captureExcluded;
            }

            protected override void OnHandleDestroyed(EventArgs e)
            {
                captureExcluded = false;
                base.OnHandleDestroyed(e);
            }

            internal void Present(string text, Point anchor, int dockHeight, Rectangle work, float scale, bool exclude)
            {
                Rectangle bounds;
                using (var bitmap = Render(text, anchor, dockHeight, work, scale, out bounds))
                    ShowLabel(text, bitmap, bounds, exclude);
            }

            internal void PresentBeside(string text, Rectangle rowAnchor, Rectangle menuBounds,
                                        Rectangle work, float scale, bool exclude)
            {
                Rectangle bounds;
                using (var bitmap = RenderBeside(text, rowAnchor, menuBounds, work, scale, out bounds))
                    ShowLabel(text, bitmap, bounds, exclude);
            }

            private void ShowLabel(string text, Bitmap bitmap, Rectangle bounds, bool exclude)
            {
                if (bitmap == null)
                    return;
                AccessibleName = text;
                if (!IsHandleCreated)
                {
                    Location = bounds.Location;
                    CreateHandle();
                }
                // WinForms can change Bounds to the native minimum when creating the HWND.
                if (!LayeredWindow.Present(Handle, bitmap, bounds))
                {
                    Hide();
                    return;
                }
                SetCaptureExclusion(exclude);
                Show();
            }

            private static Bitmap Render(string text, Point anchor, int dockHeight, Rectangle work,
                                         float scale, out Rectangle bounds)
            {
                bounds = Rectangle.Empty;
                var bitmap = DrawLabel(text, work.Size, scale);
                if (bitmap == null)
                    return null;
                int gap = (int)Math.Ceiling(6F * scale);
                int x = anchor.X - bitmap.Width / 2;
                int y = anchor.Y - bitmap.Height - gap;
                if (y < work.Top)
                    y = anchor.Y + dockHeight + gap;
                bounds = PlaceLabel(x, y, bitmap.Size, work);
                return bitmap;
            }

            private static Bitmap RenderBeside(string text, Rectangle rowAnchor, Rectangle menuBounds,
                                              Rectangle work, float scale, out Rectangle bounds)
            {
                bounds = Rectangle.Empty;
                var bitmap = DrawLabel(text, work.Size, scale);
                if (bitmap == null)
                    return null;
                int gap = (int)Math.Ceiling(6F * scale);
                int x = menuBounds.Right + gap;
                int y = rowAnchor.Top + (rowAnchor.Height - bitmap.Height) / 2;
                if (x + bitmap.Width > work.Right)
                {
                    x = menuBounds.Left - gap - bitmap.Width;
                    if (x < work.Left)
                    {
                        x = rowAnchor.Left + (rowAnchor.Width - bitmap.Width) / 2;
                        y = menuBounds.Bottom + gap;
                        if (y + bitmap.Height > work.Bottom)
                            y = menuBounds.Top - gap - bitmap.Height;
                    }
                }
                bounds = PlaceLabel(x, y, bitmap.Size, work);
                return bitmap;
            }

            private static Rectangle PlaceLabel(int x, int y, Size size, Rectangle work)
            {
                return new Rectangle(Math.Max(work.Left, Math.Min(x, work.Right - size.Width)),
                                     Math.Max(work.Top, Math.Min(y, work.Bottom - size.Height)),
                                     size.Width, size.Height);
            }

            private static Bitmap DrawLabel(string text, Size work, float scale)
            {
                if (work.Width < 2 || work.Height < 2 || scale <= 0F)
                    return null;
                using (var font = new Font(SystemFonts.MessageBoxFont.FontFamily, 13F * scale,
                                           FontStyle.Regular, GraphicsUnit.Pixel))
                {
                    Size measured = TextRenderer.MeasureText(text, font);
                    var size = new Size(Math.Min(work.Width, measured.Width + (int)Math.Ceiling(20F * scale)),
                                        Math.Min(work.Height, measured.Height + (int)Math.Ceiling(12F * scale)));
                    float inset = Math.Max(2F, 2.25F * scale);
                    if (size.Width <= inset * 2F || size.Height <= inset * 2F)
                        return null;

                    var face = new RectangleF(inset, inset, size.Width - 2F * inset, size.Height - 2F * inset);
                    var textBounds = RectangleF.Inflate(face, -Math.Min(3F * scale, face.Width / 4F), 0F);
                    bool contrast = SystemInformation.HighContrast;
                    var bitmap = new Bitmap(size.Width, size.Height, PixelFormat.Format32bppPArgb);
                    try
                    {
                        using (var graphics = Graphics.FromImage(bitmap))
                        using (var shape = GlassOptics.RoundedRectangle(face, face.Height / 2F))
                        using (var fill = new LinearGradientBrush(face,
                            contrast ? SystemColors.Info : Color.FromArgb(197, 43, 58, 74),
                            contrast ? SystemColors.Info : Color.FromArgb(229, 26, 37, 49),
                            LinearGradientMode.Vertical))
                        using (var ink = new SolidBrush(contrast ? SystemColors.InfoText : Ink))
                        using (var format = new StringFormat
                        {
                            Alignment = StringAlignment.Center,
                            LineAlignment = StringAlignment.Center,
                            Trimming = StringTrimming.EllipsisCharacter
                        })
                        {
                            graphics.SmoothingMode = SmoothingMode.AntiAlias;
                            graphics.TextRenderingHint = TextRenderingHint.AntiAliasGridFit;
                            graphics.FillPath(fill, shape);
                            if (contrast)
                                using (var edge = new Pen(SystemColors.InfoText, Math.Max(1F, scale)))
                                    graphics.DrawPath(edge, shape);
                            graphics.SetClip(shape);
                            graphics.DrawString(text, font, ink, textBounds, format);
                        }
                        return bitmap;
                    }
                    catch
                    {
                        bitmap.Dispose();
                        throw;
                    }
                }
            }
        }

        private sealed class DockButton : Button
        {
            private readonly TranslationSurface surface;

            internal DockButton(TranslationSurface surface)
            {
                this.surface = surface;
                FlatStyle = FlatStyle.Flat;
                FlatAppearance.BorderSize = 0;
                UseVisualStyleBackColor = false;
                SetStyle(ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer |
                         ControlStyles.UserPaint, true);
            }

            protected override void OnPaintBackground(PaintEventArgs e) { }

            protected override void OnPaint(PaintEventArgs e)
            {
                surface.DrawFrame(e.Graphics, -Left, -Top);
            }
        }
    }
}

