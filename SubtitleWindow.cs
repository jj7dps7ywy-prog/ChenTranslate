using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Drawing.Text;
using System.Runtime.InteropServices;
using System.Windows.Forms;

namespace ScreenText
{
    internal sealed class SubtitleWindow : IDisposable
    {
        private static readonly Color Ink = Color.FromArgb(246, 248, 252);
        private static readonly Color Panel = Color.FromArgb(33, 46, 61);
        private static readonly Color ActionFill = Color.FromArgb(48, 55, 65);
        private const int ToolWindowStyle = 0x00000080;
        private const int TransparentStyle = 0x00000020;
        private const int NoActivateStyle = 0x08000000;

        private CompactWindow compact;
        private MoreWindow more;
        private CaptionActions actions;
        private ExpandedWindow expanded;
        private OverlayMove move;
        private SubtitleLayout layout;
        private Rectangle area, dock, selection;
        private Point? manualLocation;
        private string text = "";
        private string expandedText = "";
        private string original;
        private Func<IWin32Window, bool> exportSnapshot;
        private Action retryTranslation;
        private bool canCopyTranslation;
        private bool hidden = true;
        private bool passiveGameCaption;
        private bool captureExclusion;
        private IntPtr excludedCompact, excludedMore, excludedActions, excludedExpanded;

        internal event EventHandler DismissRequested;

        private bool HasDetails
        {
            get { return exportSnapshot != null || retryTranslation != null || !string.IsNullOrWhiteSpace(original); }
        }
        internal bool CanExpand { get { return !hidden && (layout.Overflow || HasDetails); } }
        internal bool ChoosingMore { get { return more != null && more.ChoosingDetails; } }
        internal bool IsExpanded { get { return expanded != null && expanded.Visible; } }
        internal bool IsPresented { get { return (compact != null && compact.Visible) || IsExpanded; } }
        internal bool IsMoving { get { return move != null && move.IsDragging; } }
        internal bool CancelMove() { return move != null && move.Cancel(); }

        internal void SetCaptureExclusion(bool enabled)
        {
            captureExclusion = enabled;
            if (actions != null) actions.AvoidActivation = enabled;
            if (more != null) more.AvoidActivation = enabled;
            ApplyCaptureExclusion(compact, ref excludedCompact);
            ApplyCaptureExclusion(more, ref excludedMore);
            ApplyCaptureExclusion(actions, ref excludedActions);
            ApplyCaptureExclusion(expanded, ref excludedExpanded);
        }

        internal void AddCaptureMasks(Rectangle source, List<Rectangle> masks)
        {
            AddCaptureMask(source, compact, ref excludedCompact, masks);
            AddCaptureMask(source, more, ref excludedMore, masks);
            AddCaptureMask(source, actions, ref excludedActions, masks);
            AddCaptureMask(source, expanded, ref excludedExpanded, masks);
        }

        internal void AddPlacementObstructions(Rectangle source, List<Rectangle> masks)
        {
            if (compact != null && compact.Visible && compact.Bounds.IntersectsWith(source)) masks.Add(compact.Bounds);
            if (more != null && more.Visible && more.Bounds.IntersectsWith(source)) masks.Add(more.Bounds);
            if (actions != null && actions.Visible && actions.Bounds.IntersectsWith(source)) masks.Add(actions.Bounds);
            if (expanded != null && expanded.Visible && expanded.Bounds.IntersectsWith(source)) masks.Add(expanded.Bounds);
        }

        private void AddCaptureMask(Rectangle source, Form overlay, ref IntPtr excluded, List<Rectangle> masks)
        {
            if (overlay != null && overlay.Visible && overlay.Bounds.IntersectsWith(source) &&
                !ApplyCaptureExclusion(overlay, ref excluded))
                masks.Add(overlay.Bounds);
        }

        private bool ApplyCaptureExclusion(Form overlay, ref IntPtr excluded, bool createHandle = false)
        {
            if (overlay == null || (!createHandle && !overlay.IsHandleCreated))
            {
                excluded = IntPtr.Zero;
                return false;
            }
            var window = overlay.Handle;
            if (!captureExclusion)
            {
                if (excluded == window)
                    LiveWindowCapture.SetCaptureExclusion(window, false);
                excluded = IntPtr.Zero;
                return false;
            }
            if (excluded != window)
                excluded = LiveWindowCapture.SetCaptureExclusion(window, true) ? window : IntPtr.Zero;
            return excluded == window;
        }

        internal void SetResult(string value, Rectangle workingArea, Rectangle dockBounds, Rectangle source,
                                string ocrOriginal = null, Func<IWin32Window, bool> export = null,
                                bool copyTranslation = true, Action retry = null, string expandedText = null,
                                bool passiveGameCaption = false)
        {
            value = value ?? "";
            bool changed = !string.Equals(text, value, StringComparison.Ordinal) ||
                           this.passiveGameCaption != passiveGameCaption;
            this.passiveGameCaption = passiveGameCaption;
            text = value;
            this.expandedText = expandedText ?? value;
            original = ocrOriginal;
            exportSnapshot = export;
            retryTranslation = retry;
            canCopyTranslation = copyTranslation;
            area = workingArea;
            dock = dockBounds;
            selection = source;
            if (string.IsNullOrWhiteSpace(text))
            {
                Hide();
                return;
            }
            hidden = false;
            UpdateWindows(changed);
        }

        internal void Reposition(Rectangle workingArea, Rectangle dockBounds, Rectangle source)
        {
            area = workingArea;
            dock = dockBounds;
            selection = source;
            if (!hidden)
                UpdateWindows();
        }

        internal void Hide()
        {
            hidden = true;
            CancelMove();
            if (more != null) more.Hide();
            if (actions != null) actions.Hide();
            if (compact != null) compact.Hide();
            if (expanded != null) expanded.Hide();
        }

        internal void Restore()
        {
            if (string.IsNullOrWhiteSpace(text))
                return;
            if (expanded != null) expanded.Hide();
            hidden = false;
            UpdateWindows();
        }

        private void Dismiss()
        {
            if (hidden)
                return;
            text = "";
            Hide();
            var handler = DismissRequested;
            if (handler != null) handler(this, EventArgs.Empty);
        }

        internal bool Collapse()
        {
            if (expanded == null || !expanded.Visible)
                return false;
            Restore();
            return true;
        }

        internal void Expand()
        {
            if (!CanExpand)
                return;
            if (expanded == null)
                expanded = new ExpandedWindow(() => { Collapse(); }, Dismiss);
            expanded.SetContent(expandedText, layout, original, exportSnapshot, canCopyTranslation, retryTranslation);
            if (captureExclusion)
                ApplyCaptureExclusion(expanded, ref excludedExpanded, true);
            CancelMove();
            compact.Hide();
            if (more != null) more.Hide();
            if (actions != null) actions.Hide();
            expanded.Show();
            expanded.Activate();
            expanded.FocusReadingArea();
        }

        public void Dispose()
        {
            if (more != null) more.Dispose();
            if (actions != null) actions.Dispose();
            if (expanded != null) expanded.Dispose();
            if (compact != null) compact.Dispose();
        }

        private void MoveCaption(Point location, Point cursor)
        {
            var work = Screen.FromPoint(cursor).WorkingArea;
            manualLocation = OverlayMove.Clamp(location, layout.Bounds.Size, work);
            UpdateWindows();
        }

        private void UpdateWindows(bool textChanged = false)
        {
            var location = manualLocation;
            if (passiveGameCaption && location.HasValue && !area.Contains(location.Value)) location = null;
            Rectangle work = location.HasValue ? Screen.FromPoint(location.Value).WorkingArea : area;
            if (work.Width < 1 || work.Height < 1)
            {
                Hide();
                return;
            }
            if (compact == null)
                compact = new CompactWindow();

            // Query a real HWND on the target monitor so DPI includes the user's scaling.
            var midpoint = new Point(work.Left + work.Width / 2, work.Top + work.Height / 2);
            var compactCenter = new Point(compact.Left + compact.Width / 2, compact.Top + compact.Height / 2);
            if (!work.Contains(compactCenter))
            {
                // Keep the mouse capture on the move button while crossing monitors.
                compact.Location = midpoint;
            }
            var next = Measure(text, work, dock, selection, TranslationWindow.WindowDpi(compact.Handle),
                               location, HasDetails, retryTranslation != null, passiveGameCaption);
            if (next.Bounds.IsEmpty)
            {
                Hide();
                return;
            }
            bool redraw = textChanged || layout.Bounds.Size != next.Bounds.Size || layout.TextBounds != next.TextBounds ||
                          layout.Dpi != next.Dpi || layout.Overflow != next.Overflow;
            layout = next;
            if (location.HasValue)
                manualLocation = next.Bounds.Location;

            if (expanded != null && expanded.Visible)
            {
                if (!passiveGameCaption && CanExpand)
                {
                    expanded.SetContent(expandedText, layout, original, exportSnapshot, canCopyTranslation, retryTranslation);
                    return;
                }
                expanded.Hide();
            }
            if (redraw || !compact.HasFrame)
            {
                using (var image = RenderCompact(text, layout))
                    compact.Present(image, layout.Bounds, layout.Dpi);
            }
            else
                compact.Location = layout.Bounds.Location;

            compact.AccessibleDescription = text;
            if (captureExclusion)
                ApplyCaptureExclusion(compact, ref excludedCompact);
            if (!compact.Visible) compact.Show();
            if (!layout.MoveBounds.IsEmpty && !layout.DismissBounds.IsEmpty)
            {
                if (actions == null)
                {
                    actions = new CaptionActions(Dismiss) { AvoidActivation = captureExclusion };
                    move = new OverlayMove(actions.MoveButton, () => layout.Bounds.Location, MoveCaption,
                                           actions.SetMoveMode);
                    actions.MoveBehavior = move;
                }
                actions.ApplyLayout(layout);
                if (captureExclusion)
                    ApplyCaptureExclusion(actions, ref excludedActions);
                if (!actions.Visible) actions.Show();
            }
            else if (actions != null)
                actions.Hide();
            if (!layout.MoreBounds.IsEmpty)
            {
                if (more == null)
                {
                    more = new MoreWindow(Expand, () =>
                    {
                        var retry = retryTranslation;
                        if (retry != null) retry();
                    }) { AvoidActivation = captureExclusion };
                }
                more.ApplyLayout(layout, retryTranslation != null);
                if (captureExclusion)
                    ApplyCaptureExclusion(more, ref excludedMore);
                if (!more.Visible) more.Show();
            }
            else if (more != null)
                more.Hide();
        }

        internal struct SubtitleLayout
        {
            internal Rectangle Bounds, TextBounds, MoreBounds, MoveBounds, DismissBounds, ExpandedBounds;
            internal int Dpi;
            internal bool Overflow;
        }

        internal static SubtitleLayout Measure(string value, Rectangle workingArea, Rectangle dockBounds,
                                               Rectangle selection, int dpi, Point? manualLocation = null,
                                               bool showDetails = false, bool showRetry = false, bool passive = false)
        {
            if (string.IsNullOrWhiteSpace(value) || workingArea.Width < 1 || workingArea.Height < 1)
                return new SubtitleLayout();
            value = value.Trim();
            int margin = Math.Min(Pixels(dpi, 16), Math.Min(workingArea.Width, workingArea.Height) / 8);
            var usable = Rectangle.Inflate(workingArea, -margin, -margin);
            int bottom = usable.Bottom;
            if (!manualLocation.HasValue && !dockBounds.IsEmpty && workingArea.IntersectsWith(dockBounds))
                bottom = Math.Max(usable.Top + 1, Math.Min(bottom, dockBounds.Top - Pixels(dpi, 10)));
            var size = new Size(Math.Min(Pixels(dpi, 650), usable.Width),
                                Math.Min(Pixels(dpi, 104), bottom - usable.Top));
            var bounds = manualLocation.HasValue
                ? new Rectangle(OverlayMove.Clamp(manualLocation.Value, size, workingArea), size)
                : Place(size, usable, bottom, selection, Pixels(dpi, 9));
            var larger = new Size(Math.Min(Pixels(dpi, 780), usable.Width),
                                  Math.Min(Pixels(dpi, 398), bottom - usable.Top));

            int x = Math.Min(Pixels(dpi, 18), size.Width / 6);
            int y = Math.Min(Pixels(dpi, 13), size.Height / 6);
            var body = new Rectangle(x, y, size.Width - x * 2, size.Height - y * 2);
            int iconGap = Math.Min(Pixels(dpi, 4), body.Width / 10);
            int iconSize = Math.Min(Pixels(dpi, 28), Math.Min(body.Height, Math.Max(1, body.Width / 5)));
            int controlsGap = Pixels(dpi, 10);
            var moveBounds = Rectangle.Empty;
            var dismissBounds = Rectangle.Empty;
            if (!passive && body.Width > 2 * iconSize + iconGap)
            {
                dismissBounds = new Rectangle(bounds.Right - x - iconSize, bounds.Top + y, iconSize, iconSize);
                moveBounds = new Rectangle(dismissBounds.Left - iconGap - iconSize, dismissBounds.Top, iconSize, iconSize);
                body.Width = Math.Max(1, body.Width - 2 * iconSize - iconGap - controlsGap);
            }
            bool overflow;
            var moreBounds = Rectangle.Empty;
            using (var point = new Bitmap(1, 1))
            using (var graphics = Graphics.FromImage(point))
            using (var font = TextFont(dpi, 17))
            using (var format = TextFormat(false))
            {
                int rowsHeight = (int)Math.Ceiling(font.GetHeight(graphics) * 3) + 1;
                body.Height = Math.Min(body.Height, rowsHeight);
                body.Y = (size.Height - body.Height) / 2;
                bool hasCommands = showDetails || showRetry;
                int fitted = 0, lines;
                if (!hasCommands)
                    graphics.MeasureString(value, font, body.Size, format, out fitted, out lines);
                if (!passive && (hasCommands || fitted < value.Length) && body.Width > controlsGap + 1)
                {
                    int width = Math.Min(Pixels(dpi, showRetry ? 164 : 83), Math.Max(1, body.Width / (showRetry ? 2 : 3)));
                    int height = Math.Min(Pixels(dpi, 30), body.Height);
                    moreBounds = new Rectangle(bounds.X + body.Right - width, bounds.Y + body.Bottom - height, width, height);
                    body.Width = Math.Max(1, body.Width - width - controlsGap);
                }
                if (hasCommands)
                    graphics.MeasureString(value, font, body.Size, format, out fitted, out lines);
                overflow = fitted < value.Length;
            }
            return new SubtitleLayout
            {
                Bounds = bounds,
                ExpandedBounds = manualLocation.HasValue
                    ? new Rectangle(OverlayMove.Clamp(bounds.Location, larger, workingArea), larger)
                    : Place(larger, usable, bottom, selection, Pixels(dpi, 9)),
                TextBounds = body,
                MoreBounds = moreBounds,
                MoveBounds = moveBounds,
                DismissBounds = dismissBounds,
                Dpi = dpi,
                Overflow = overflow
            };
        }

        private static Rectangle Place(Size size, Rectangle usable, int bottom, Rectangle selection, int gap)
        {
            int middle = usable.Left + (usable.Width - size.Width) / 2;
            int y = bottom - size.Height;
            var centered = new Rectangle(middle, y, size.Width, size.Height);
            if (selection.IsEmpty || !centered.IntersectsWith(selection))
                return centered;

            var left = new Rectangle(usable.Left, y, size.Width, size.Height);
            if (!left.IntersectsWith(selection))
                return left;
            var right = new Rectangle(usable.Right - size.Width, y, size.Width, size.Height);
            if (!right.IntersectsWith(selection))
                return right;
            if (selection.Top - gap - size.Height >= usable.Top)
                return new Rectangle(middle, selection.Top - gap - size.Height, size.Width, size.Height);
            if (selection.Bottom + gap + size.Height <= bottom)
                return new Rectangle(middle, selection.Bottom + gap, size.Width, size.Height);
            return Overlap(left, selection) <= Overlap(right, selection) ? left : right;
        }

        private static long Overlap(Rectangle a, Rectangle b)
        {
            var common = Rectangle.Intersect(a, b);
            return (long)common.Width * common.Height;
        }

        internal static Bitmap RenderCompact(string value, SubtitleLayout layout)
        {
            if (layout.Bounds.IsEmpty)
                return null;
            var image = new Bitmap(layout.Bounds.Width, layout.Bounds.Height, PixelFormat.Format32bppPArgb);
            using (var graphics = Graphics.FromImage(image))
            using (var font = TextFont(layout.Dpi, 17))
            using (var ink = new SolidBrush(SystemInformation.HighContrast ? SystemColors.WindowText : Ink))
            using (var format = TextFormat(true))
            {
                graphics.Clear(Color.Transparent);
                PaintGlass(graphics, new Rectangle(Point.Empty, image.Size), layout.Dpi, true);
                graphics.TextRenderingHint = TextRenderingHint.AntiAliasGridFit;
                graphics.SetClip(layout.TextBounds);
                graphics.DrawString(value.Trim(), font, ink, layout.TextBounds, format);
            }
            return image;
        }

        private static StringFormat TextFormat(bool drawing)
        {
            var format = (StringFormat)StringFormat.GenericDefault.Clone();
            format.FormatFlags |= StringFormatFlags.LineLimit;
            if (drawing)
            {
                format.LineAlignment = StringAlignment.Center;
                format.Trimming = StringTrimming.EllipsisCharacter;
            }
            else
                format.Trimming = StringTrimming.None;
            return format;
        }

        private static void PaintGlass(Graphics graphics, Rectangle frame, int dpi, bool translucent)
        {
            if (frame.Width < 1 || frame.Height < 1)
                return;
            float pixel = dpi / 96F;
            int radius = Pixels(dpi, 16);
            graphics.SmoothingMode = SmoothingMode.AntiAlias;
            using (var shape = Round(frame, radius))
            {
                if (SystemInformation.HighContrast)
                {
                    using (var rim = new Pen(SystemColors.WindowText, Math.Max(1F, pixel)))
                    {
                        graphics.FillPath(SystemBrushes.Window, shape);
                        graphics.DrawPath(rim, shape);
                    }
                    return;
                }

                if (translucent)
                {
                    using (var fill = new LinearGradientBrush(frame, Color.FromArgb(207, 47, 57, 68),
                               Color.FromArgb(234, Panel), LinearGradientMode.Vertical))
                        graphics.FillPath(fill, shape);
                }
                else
                {
                    using (var fill = new SolidBrush(Panel))
                        graphics.FillPath(fill, shape);
                }
            }
        }

        private static GraphicsPath Round(Rectangle frame, int radius)
        {
            if (radius < 1 || frame.Width < 3 || frame.Height < 3)
                return GlassOptics.RoundedRectangle(frame, 0F);
            return GlassOptics.RoundedRectangle(RectangleF.Inflate(frame, -.5F, -.5F), radius);
        }

        private static void RoundWindow(Form surface, int radius)
        {
            using (var shape = Round(surface.ClientRectangle, radius))
            {
                var prior = surface.Region;
                surface.Region = new Region(shape);
                if (prior != null) prior.Dispose();
            }
        }

        private static Font TextFont(int dpi, int size)
        {
            return new Font("Microsoft YaHei UI", size * dpi / 96F, FontStyle.Regular, GraphicsUnit.Pixel);
        }

        private static int Pixels(int dpi, int value)
        {
            return Math.Max(1, (value * dpi + 48) / 96);
        }

        private sealed class PopupCommandButton : Button
        {
            // This popup has no default/accept action. Keep the separate keyboard focus cue.
            public override void NotifyDefault(bool value) { base.NotifyDefault(false); }
        }

        private static Button CaptionButton(string label, bool popup = false)
        {
            bool highContrast = SystemInformation.HighContrast;
            var button = popup ? new PopupCommandButton() : new Button();
            button.Text = button.AccessibleName = label;
            button.FlatStyle = FlatStyle.Flat;
            button.UseVisualStyleBackColor = false;
            button.BackColor = highContrast ? SystemColors.ButtonFace : ActionFill;
            button.ForeColor = highContrast ? SystemColors.ControlText : Ink;
            button.Margin = Padding.Empty;
            button.TabStop = true;
            button.FlatAppearance.BorderSize = highContrast ? 1 : 0;
            button.FlatAppearance.MouseOverBackColor = highContrast ? SystemColors.Highlight : Color.FromArgb(61, 69, 81);
            button.FlatAppearance.MouseDownBackColor = highContrast ? SystemColors.ControlDark : Color.FromArgb(70, 78, 91);
            return button;
        }

        internal abstract class CaptionPopup : Form
        {
            protected CaptionPopup() { Configure(this); }

            protected override bool ShowWithoutActivation { get { return true; } }

            protected override CreateParams CreateParams
            {
                get
                {
                    var style = base.CreateParams;
                    // Managed TopMost activates the first child when Form.Show lays out a popup.
                    const int topmostStyle = 0x00000008;
                    style.ExStyle |= topmostStyle | ToolWindowStyle;
                    return style;
                }
            }
        }

        internal sealed class CompactWindow : CaptionPopup
        {
            private Bitmap fallback;
            internal bool HasFrame { get; private set; }

            internal CompactWindow()
            {
                AccessibleName = "翻译字幕";
            }

            protected override CreateParams CreateParams
            {
                get
                {
                    var style = base.CreateParams;
                    style.ExStyle |= TransparentStyle | LayeredWindow.Style | NoActivateStyle;
                    return style;
                }
            }

            internal void Present(Bitmap image, Rectangle bounds, int dpi)
            {
                Bounds = bounds;
                if (fallback == null && LayeredWindow.Present(Handle, image, bounds))
                {
                    HasFrame = true;
                    return;
                }
                if (fallback != null)
                    fallback.Dispose();
                fallback = (Bitmap)image.Clone();
                RoundWindow(this, Pixels(dpi, 16));
                SetLayeredWindowAttributes(Handle, 0, 245, 2);
                HasFrame = true;
                Invalidate();
            }

            protected override void OnPaint(PaintEventArgs args)
            {
                if (fallback != null)
                    args.Graphics.DrawImageUnscaled(fallback, Point.Empty);
                base.OnPaint(args);
            }

            protected override void OnHandleDestroyed(EventArgs args)
            {
                HasFrame = false;
                base.OnHandleDestroyed(args);
            }

            protected override void Dispose(bool disposing)
            {
                if (disposing && fallback != null)
                    fallback.Dispose();
                base.Dispose(disposing);
            }
        }

        internal sealed class CaptionActions : CaptionPopup
        {
            private readonly CaptionIconButton move = new CaptionIconButton(true);
            private readonly CaptionIconButton dismiss = new CaptionIconButton(false);
            private readonly Action onDismiss;
            private bool hasFrame, opaqueFallback;

            internal Button MoveButton { get { return move; } }
            internal Button DismissButton { get { return dismiss; } }
            internal OverlayMove MoveBehavior { get; set; }
            internal bool AvoidActivation { get; set; }

            internal CaptionActions(Action onDismiss)
            {
                AccessibleName = "字幕操作";
                BackColor = SystemInformation.HighContrast ? SystemColors.Window : Panel;
                this.onDismiss = onDismiss;
                move.BackColor = dismiss.BackColor = BackColor;
                move.TabIndex = 0;
                dismiss.TabIndex = 1;
                dismiss.Click += (sender, args) => onDismiss();
                move.FrameChanged += RefreshGlyphs;
                dismiss.FrameChanged += RefreshGlyphs;
                Controls.Add(move);
                Controls.Add(dismiss);
            }

            protected override CreateParams CreateParams
            {
                get
                {
                    var style = base.CreateParams;
                    style.ExStyle |= LayeredWindow.Style;
                    return style;
                }
            }

            internal void ApplyLayout(SubtitleLayout layout)
            {
                Rectangle bounds = Rectangle.Union(layout.MoveBounds, layout.DismissBounds);
                var moveBounds = layout.MoveBounds;
                var dismissBounds = layout.DismissBounds;
                moveBounds.Offset(-bounds.X, -bounds.Y);
                dismissBounds.Offset(-bounds.X, -bounds.Y);
                bool repaint = !hasFrame || Bounds.Size != bounds.Size ||
                               move.Bounds != moveBounds || dismiss.Bounds != dismissBounds;
                if (!IsHandleCreated)
                {
                    Location = bounds.Location;
                    CreateHandle();
                }
                Bounds = bounds;
                move.Bounds = moveBounds;
                dismiss.Bounds = dismissBounds;
                if (repaint)
                    PaintLayer();
            }

            internal void SetMoveMode(bool active)
            {
                move.SetArmed(active);
            }

            internal Bitmap RenderFrame()
            {
                var bitmap = new Bitmap(ClientSize.Width, ClientSize.Height, PixelFormat.Format32bppPArgb);
                using (var graphics = Graphics.FromImage(bitmap))
                using (var hitFill = new SolidBrush(Color.FromArgb(1, 0, 0, 0)))
                {
                    // A zero-alpha pixel passes clicks through. Keep both hit boxes while revealing the glass.
                    graphics.Clear(Color.Transparent);
                    graphics.FillRectangle(hitFill, move.Bounds);
                    graphics.FillRectangle(hitFill, dismiss.Bounds);
                    move.PaintGlyph(graphics, move.Bounds);
                    dismiss.PaintGlyph(graphics, dismiss.Bounds);
                }
                return bitmap;
            }

            private void RefreshGlyphs(object sender, EventArgs args)
            {
                if (Visible && IsHandleCreated && !Disposing)
                    PaintLayer();
            }

            private void PaintLayer()
            {
                if (opaqueFallback || ClientSize.Width < 1 || ClientSize.Height < 1)
                    return;
                using (var bitmap = RenderFrame())
                    hasFrame = LayeredWindow.Present(Handle, bitmap, Bounds);
                if (!hasFrame)
                {
                    opaqueFallback = true;
                    SetLayeredWindowAttributes(Handle, 0, 255, 2);
                    Invalidate(true);
                }
            }

            protected override bool ProcessCmdKey(ref Message message, Keys keys)
            {
                if (MoveBehavior != null &&
                    (MoveBehavior.HandleKey(keys) || (keys == Keys.Escape && MoveBehavior.Cancel())))
                    return true;
                return base.ProcessCmdKey(ref message, keys);
            }

            protected override void WndProc(ref Message message)
            {
                if (AvoidActivation && message.Msg == 0x0021)
                {
                    message.Result = new IntPtr(3); // MA_NOACTIVATE still delivers the click.
                    return;
                }
                base.WndProc(ref message);
            }

            protected override void OnHandleDestroyed(EventArgs args)
            {
                hasFrame = opaqueFallback = false;
                base.OnHandleDestroyed(args);
            }

            protected override void OnVisibleChanged(EventArgs args)
            {
                base.OnVisibleChanged(args);
                if (!Visible)
                    hasFrame = false;
            }

            protected override void OnFormClosing(FormClosingEventArgs args)
            {
                if (args.CloseReason == CloseReason.UserClosing)
                {
                    args.Cancel = true;
                    onDismiss();
                }
                base.OnFormClosing(args);
            }
        }

        private sealed class CaptionIconButton : Button
        {
            private const float HoverScale = 1.24F;
            private readonly bool move;
            private readonly Timer animation = new Timer { Interval = 15 };
            private readonly Stopwatch elapsed = new Stopwatch();
            private float scale = 1F, start = 1F, target = 1F;
            private bool hovered, armed;

            internal event EventHandler FrameChanged;

            protected override void WndProc(ref Message message)
            {
                // Closing by mouse should not transfer activation among the three subtitle windows.
                // Keyboard and accessibility activation retain the normal button focus behaviour.
                if (!move && message.Msg == 0x0021) // WM_MOUSEACTIVATE
                {
                    message.Result = new IntPtr(3); // MA_NOACTIVATE, keep the actual click.
                    return;
                }
                if (!move && message.Msg == 0x0201) // WM_LBUTTONDOWN
                {
                    SetStyle(ControlStyles.Selectable, false);
                    try { base.WndProc(ref message); }
                    finally { SetStyle(ControlStyles.Selectable, true); }
                    return;
                }
                base.WndProc(ref message);
            }

            internal CaptionIconButton(bool move)
            {
                this.move = move;
                AccessibleName = move ? "移动字幕" : "关闭当前字幕";
                if (move) AccessibleDescription = "按住拖动，或按回车后用方向键移动";
                Cursor = move ? Cursors.SizeAll : Cursors.Hand;
                Margin = Padding.Empty;
                FlatStyle = FlatStyle.Flat;
                FlatAppearance.BorderSize = 0;
                SetStyle(ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw, true);
                animation.Tick += (sender, args) => Animate();
            }

            internal void SetArmed(bool value)
            {
                if (armed == value)
                    return;
                armed = value;
                Repaint();
            }

            protected override void OnMouseEnter(EventArgs args)
            {
                base.OnMouseEnter(args);
                hovered = true;
                ChangeScale(HoverScale);
            }

            protected override void OnMouseLeave(EventArgs args)
            {
                base.OnMouseLeave(args);
                hovered = false;
                ChangeScale(1F);
            }

            protected override void OnGotFocus(EventArgs args)
            {
                base.OnGotFocus(args);
                Repaint();
            }

            protected override void OnLostFocus(EventArgs args)
            {
                base.OnLostFocus(args);
                Repaint();
            }

            protected override void OnVisibleChanged(EventArgs args)
            {
                base.OnVisibleChanged(args);
                if (!Visible && animation != null && !Disposing && !IsDisposed)
                {
                    hovered = false;
                    animation.Stop();
                    scale = start = target = 1F;
                }
            }

            private void ChangeScale(float next)
            {
                if (target == next)
                    return;
                target = next;
                if (!Visible || !TranslationSurface.EffectsEnabled)
                {
                    animation.Stop();
                    scale = next;
                    Repaint();
                    return;
                }
                start = scale;
                elapsed.Restart();
                animation.Start();
                Repaint();
            }

            private void Animate()
            {
                double remaining = 1.0 - Math.Min(1.0, elapsed.Elapsed.TotalMilliseconds / 135.0);
                scale = target + (start - target) * (float)(remaining * remaining * remaining);
                if (remaining == 0.0) animation.Stop();
                Repaint();
            }

            private void Repaint()
            {
                Invalidate();
                var handler = FrameChanged;
                if (handler != null) handler(this, EventArgs.Empty);
            }

            protected override void OnPaint(PaintEventArgs args)
            {
                args.Graphics.Clear(BackColor);
                PaintGlyph(args.Graphics, ClientRectangle);
            }

            internal void PaintGlyph(Graphics graphics, Rectangle bounds)
            {
                if (bounds.Width < 1 || bounds.Height < 1)
                    return;
                float cx = bounds.Left + bounds.Width / 2F;
                float cy = bounds.Top + bounds.Height / 2F;
                float unit = Math.Min(bounds.Width, bounds.Height) / 28F;
                float size = unit * scale;
                Color color = SystemInformation.HighContrast ? SystemColors.WindowText
                    : armed ? Color.FromArgb(187, 222, 252) : hovered ? Ink : Color.FromArgb(225, Ink);
                graphics.SmoothingMode = SmoothingMode.AntiAlias;
                using (var pen = new Pen(color, 1.45F * unit))
                {
                    pen.StartCap = pen.EndCap = LineCap.Round;
                    pen.LineJoin = LineJoin.Round;
                    if (move)
                    {
                        float reach = 7F * size;
                        float tip = 2.5F * size;
                        graphics.DrawLine(pen, cx - reach, cy, cx + reach, cy);
                        graphics.DrawLine(pen, cx, cy - reach, cx, cy + reach);
                        DrawTip(graphics, pen, cx - reach, cy, tip, 0F);
                        DrawTip(graphics, pen, cx + reach, cy, -tip, 0F);
                        DrawTip(graphics, pen, cx, cy - reach, 0F, tip);
                        DrawTip(graphics, pen, cx, cy + reach, 0F, -tip);
                    }
                    else
                    {
                        float reach = 5.5F * size;
                        graphics.DrawLine(pen, cx - reach, cy - reach, cx + reach, cy + reach);
                        graphics.DrawLine(pen, cx + reach, cy - reach, cx - reach, cy + reach);
                    }
                    if (Focused && ShowFocusCues)
                        graphics.DrawLine(pen, cx - 3F * unit, cy + 11F * unit, cx + 3F * unit, cy + 11F * unit);
                }
            }

            private static void DrawTip(Graphics graphics, Pen pen, float x, float y, float dx, float dy)
            {
                graphics.DrawLines(pen, new[]
                {
                    new PointF(x + dx - dy, y + dy + dx), new PointF(x, y),
                    new PointF(x + dx + dy, y + dy - dx)
                });
            }

            protected override void Dispose(bool disposing)
            {
                if (disposing) animation.Dispose();
                base.Dispose(disposing);
            }
        }

        internal sealed class MoreWindow : CaptionPopup
        {
            private Font labelFont;
            private int fontDpi;
            private readonly Button details, retry;
            private bool detailsHovered;
            internal bool AvoidActivation { get; set; }
            internal bool ChoosingDetails { get { return details.Visible && (detailsHovered || details.Capture); } }

            internal MoreWindow(Action expand, Action retryTranslation = null)
            {
                AccessibleName = "字幕操作";
                details = CaptionButton("显示更多", true);
                details.Click += (sender, args) => expand();
                details.MouseEnter += (sender, args) => detailsHovered = true;
                details.MouseLeave += (sender, args) => detailsHovered = false;
                details.VisibleChanged += (sender, args) => { if (!details.Visible) detailsHovered = false; };
                Controls.Add(details);
                if (retryTranslation != null)
                {
                    retry = CaptionButton("重试翻译", true);
                    retry.Click += (sender, args) => retryTranslation();
                    Controls.Add(retry);
                }
            }

            protected override void OnHandleCreated(EventArgs args)
            {
                base.OnHandleCreated(args);
                // The controls belong to the caption. Do not let DWM animate a separate frame on hide.
                const int transitionsForcedDisabled = 3, borderColor = 34;
                int disabled = 1, noBorder = -2;
                DwmSetWindowAttribute(Handle, transitionsForcedDisabled, ref disabled, sizeof(int));
                if (!SystemInformation.HighContrast)
                    DwmSetWindowAttribute(Handle, borderColor, ref noBorder, sizeof(int));
            }

            internal void ApplyLayout(SubtitleLayout layout, bool canRetry = false)
            {
                if (fontDpi != layout.Dpi)
                {
                    var prior = labelFont;
                    Font = labelFont = TextFont(layout.Dpi, 13);
                    fontDpi = layout.Dpi;
                    if (prior != null) prior.Dispose();
                }
                // WinForms may apply the system's tracking minimum when it creates a top-level HWND.
                var bounds = layout.MoreBounds;
                if (!IsHandleCreated)
                {
                    Location = bounds.Location;
                    CreateHandle();
                }
                bool resize = Region == null || Size != bounds.Size;
                Bounds = bounds;
                int split = 0;
                if (retry != null)
                {
                    retry.Visible = canRetry;
                    if (canRetry)
                    {
                        int gap = Math.Min(Pixels(layout.Dpi, 4), ClientSize.Width / 12);
                        int width = (ClientSize.Width - gap) / 2;
                        retry.Bounds = new Rectangle(0, 0, width, ClientSize.Height);
                        split = width + gap;
                    }
                }
                details.Bounds = new Rectangle(split, 0, ClientSize.Width - split, ClientSize.Height);
                if (resize) RoundWindow(this, Pixels(layout.Dpi, 9));
            }

            protected override void WndProc(ref Message message)
            {
                if (AvoidActivation && message.Msg == 0x0021)
                {
                    message.Result = new IntPtr(3);
                    return;
                }
                base.WndProc(ref message);
            }

            protected override void OnFormClosing(FormClosingEventArgs args)
            {
                if (args.CloseReason == CloseReason.UserClosing)
                    args.Cancel = true;
                base.OnFormClosing(args);
            }

            protected override void Dispose(bool disposing)
            {
                base.Dispose(disposing);
                if (disposing && labelFont != null)
                    labelFont.Dispose();
            }
        }

        internal sealed class ExpandedWindow : Form
        {
            private readonly RichTextBox content;
            private readonly Button collapse;
            private readonly Button copy;
            private readonly Button viewOriginal;
            private readonly Button export;
            private readonly Button retry;
            private readonly CaptionIconButton dismiss;
            private readonly Action onCollapse;
            private Font bodyFont, buttonFont;
            private string translation = "", original, renderedText;
            private Func<IWin32Window, bool> exportSnapshot;
            private Action retryTranslation;
            private bool showingOriginal, canCopyTranslation;
            private int dpi = 96;

            internal ExpandedWindow(Action onCollapse, Action onDismiss = null)
            {
                Configure(this);
                TopMost = true;
                Text = Program.ProductName;
                AccessibleName = "完整译文";
                BackColor = SystemInformation.HighContrast ? SystemColors.Window : Panel;
                Opacity = SystemInformation.HighContrast ? 1 : .92;
                SetStyle(ControlStyles.ResizeRedraw | ControlStyles.OptimizedDoubleBuffer, true);
                this.onCollapse = onCollapse;
                content = new RichTextBox
                {
                    AccessibleName = "完整译文",
                    BorderStyle = BorderStyle.None,
                    // RichEdit paints an opaque client area. Match it to the glass
                    // reading surface while keeping native selection and scrolling.
                    BackColor = BackColor,
                    ForeColor = SystemInformation.HighContrast ? SystemColors.WindowText : Ink,
                    ReadOnly = true,
                    DetectUrls = false,
                    HideSelection = false,
                    ScrollBars = RichTextBoxScrollBars.Vertical,
                    TabIndex = 0
                };
                collapse = CaptionButton("收起");
                collapse.TabIndex = 1;
                collapse.Click += (sender, args) => onCollapse();
                viewOriginal = CaptionButton("查看 OCR 原文");
                viewOriginal.TabIndex = 2;
                viewOriginal.Click += (sender, args) =>
                {
                    showingOriginal = !showingOriginal;
                    UpdateReadingArea();
                    content.Focus();
                };
                copy = CaptionButton("复制全文");
                copy.TabIndex = 3;
                copy.Click += (sender, args) =>
                {
                    string value = showingOriginal ? original : canCopyTranslation ? translation : null;
                    if (string.IsNullOrEmpty(value)) return;
                    try
                    {
                        Clipboard.SetText(value);
                        copy.Text = "已复制";
                    }
                    catch (ExternalException)
                    {
                        copy.Text = "复制失败";
                    }
                };
                export = CaptionButton("导出排障快照");
                export.TabIndex = 4;
                export.Click += (sender, args) =>
                {
                    var save = exportSnapshot;
                    if (save != null && save(this)) export.Text = "已导出";
                };
                retry = CaptionButton("重试翻译");
                retry.TabIndex = 5;
                retry.Click += (sender, args) =>
                {
                    var action = retryTranslation;
                    if (action != null) action();
                };
                Controls.Add(content);
                Controls.Add(collapse);
                Controls.Add(viewOriginal);
                Controls.Add(copy);
                Controls.Add(export);
                Controls.Add(retry);
                if (onDismiss != null)
                {
                    dismiss = new CaptionIconButton(false) { BackColor = BackColor, TabIndex = 6 };
                    dismiss.Click += (sender, args) => onDismiss();
                    Controls.Add(dismiss);
                }
            }

            internal void SetContent(string value, SubtitleLayout layout, string ocrOriginal = null,
                                     Func<IWin32Window, bool> saveSnapshot = null, bool copyTranslation = true,
                                     Action retryAction = null)
            {
                translation = value;
                original = ocrOriginal;
                exportSnapshot = saveSnapshot;
                retryTranslation = retryAction;
                canCopyTranslation = copyTranslation;
                bool hasOriginal = !string.IsNullOrWhiteSpace(original);
                bool hasExport = exportSnapshot != null;
                bool canRetry = retryTranslation != null;
                if (!Visible || !hasOriginal) showingOriginal = false;
                viewOriginal.Visible = hasOriginal;
                export.Visible = hasExport;
                retry.Visible = canRetry;
                export.Text = "导出排障快照";
                if (bodyFont == null || dpi != layout.Dpi)
                {
                    dpi = layout.Dpi;
                    var priorBody = bodyFont;
                    var priorButton = buttonFont;
                    content.Font = bodyFont = TextFont(dpi, 17);
                    copy.Font = collapse.Font = viewOriginal.Font = export.Font = retry.Font = buttonFont = TextFont(dpi, 13);
                    if (priorBody != null) priorBody.Dispose();
                    if (priorButton != null) priorButton.Dispose();
                }
                Bounds = layout.ExpandedBounds;
                int x = Math.Min(Pixels(dpi, 18), Width / 8);
                int y = Math.Min(Pixels(dpi, 16), Height / 8);
                int buttonHeight = Math.Min(Pixels(dpi, 32), Height / 4);
                int gap = Math.Min(Pixels(dpi, 8), Math.Min(Width, Height) / 12);
                int collapseWidth = Math.Min(Pixels(dpi, 64), Width / 3);
                int copyWidth = Math.Min(Pixels(dpi, 90), Width / 3);
                int retryWidth = canRetry ? Math.Min(Pixels(dpi, 90),
                    Math.Max(0, Width - 2 * x - collapseWidth - copyWidth - 2 * gap)) : 0;
                int originalWidth = hasOriginal ? Pixels(dpi, 116) : 0;
                int exportWidth = hasExport ? Pixels(dpi, 112) : 0;
                int feedbackButtons = (hasOriginal ? 1 : 0) + (hasExport ? 1 : 0);
                int footerTop = Height - y - buttonHeight;
                bool wrap = feedbackButtons > 0 && collapseWidth + copyWidth + originalWidth + exportWidth + retryWidth +
                    gap * (feedbackButtons + (canRetry ? 2 : 1)) > Width - x * 2;
                collapse.Bounds = new Rectangle(x, footerTop, collapseWidth, buttonHeight);
                retry.Bounds = canRetry ? new Rectangle(collapse.Right + gap, footerTop, retryWidth, buttonHeight)
                                        : Rectangle.Empty;
                int right = Width - x;
                if (wrap)
                {
                    copy.Bounds = new Rectangle(right - copyWidth, footerTop, copyWidth, buttonHeight);
                    footerTop -= buttonHeight + gap;
                    int limit = (Width - x * 2 - gap * (feedbackButtons - 1)) / feedbackButtons;
                    originalWidth = Math.Min(originalWidth, limit);
                    exportWidth = Math.Min(exportWidth, limit);
                }
                export.Bounds = hasExport ? new Rectangle(right - exportWidth, footerTop, exportWidth, buttonHeight)
                                         : Rectangle.Empty;
                if (hasExport) right -= exportWidth + gap;
                if (!wrap)
                {
                    copy.Bounds = new Rectangle(right - copyWidth, footerTop, copyWidth, buttonHeight);
                    right -= copyWidth + gap;
                }
                viewOriginal.Bounds = hasOriginal ? new Rectangle(right - originalWidth, footerTop, originalWidth, buttonHeight)
                                                  : Rectangle.Empty;
                int textWidth = Width - x * 2;
                if (dismiss != null)
                {
                    int icon = Math.Min(Pixels(dpi, 28), Math.Min(textWidth / 4, Height / 5));
                    dismiss.Bounds = new Rectangle(Width - x - icon, y, icon, icon);
                    textWidth -= icon + Pixels(dpi, 8);
                }
                content.Bounds = new Rectangle(x, y, Math.Max(1, textWidth),
                                               Math.Max(1, footerTop - y - Pixels(dpi, 10)));
                UpdateReadingArea();
                RoundWindow(this, Pixels(dpi, 16));
                Invalidate();
            }

            private void UpdateReadingArea()
            {
                string value = showingOriginal ? original : translation;
                string label = showingOriginal ? "OCR 原文" : !canCopyTranslation ? "处理结果" :
                    retryTranslation == null ? "完整译文" : "部分译文";
                AccessibleName = content.AccessibleName = label;
                viewOriginal.Text = viewOriginal.AccessibleName = showingOriginal
                    ? canCopyTranslation ? "查看译文" : "查看状态"
                    : "查看 OCR 原文";
                copy.Text = copy.AccessibleName = showingOriginal ? "复制原文" : "复制全文";
                copy.Enabled = showingOriginal || canCopyTranslation;
                if (renderedText != value)
                {
                    renderedText = value;
                    content.Text = value;
                    content.Select(0, 0);
                    content.ScrollToCaret();
                }
            }

            internal void FocusReadingArea()
            {
                content.Focus();
            }

            protected override void OnPaintBackground(PaintEventArgs args)
            {
                PaintGlass(args.Graphics, ClientRectangle, dpi, false);
            }

            protected override bool ProcessCmdKey(ref Message message, Keys keys)
            {
                if (keys == Keys.Escape)
                {
                    onCollapse();
                    return true;
                }
                return base.ProcessCmdKey(ref message, keys);
            }

            protected override void OnFormClosing(FormClosingEventArgs args)
            {
                if (args.CloseReason == CloseReason.UserClosing)
                {
                    args.Cancel = true;
                    onCollapse();
                }
                base.OnFormClosing(args);
            }

            protected override void Dispose(bool disposing)
            {
                base.Dispose(disposing);
                if (!disposing) return;
                if (bodyFont != null) bodyFont.Dispose();
                if (buttonFont != null) buttonFont.Dispose();
            }
        }

        private static void Configure(Form surface)
        {
            surface.StartPosition = FormStartPosition.Manual;
            surface.FormBorderStyle = FormBorderStyle.None;
            surface.ShowInTaskbar = false;
            surface.AutoScaleMode = AutoScaleMode.None;
            surface.BackColor = Panel;
        }

        [DllImport("user32.dll")]
        private static extern bool SetLayeredWindowAttributes(IntPtr window, uint colorKey, byte alpha, uint flags);

        [DllImport("dwmapi.dll")]
        private static extern int DwmSetWindowAttribute(IntPtr window, int attribute, ref int value, int size);

    }
}
