using System;
using System.Drawing;
using System.Windows.Forms;

namespace ScreenText
{
    internal sealed class OverlayMove
    {
        private readonly Button handle;
        private readonly Func<Point> readLocation;
        private readonly Action<Point, Point> move;
        private readonly Action<bool> setActive;
        private Point press, origin;
        private bool pressed, dragging, armed;

        internal OverlayMove(Button handle, Func<Point> readLocation,
                             Action<Point, Point> move, Action<bool> setActive)
        {
            this.handle = handle;
            this.readLocation = readLocation;
            this.move = move;
            this.setActive = setActive;
            handle.MouseDown += Start;
            handle.MouseMove += Track;
            handle.MouseUp += Finish;
            handle.MouseCaptureChanged += (sender, args) =>
            {
                // MouseUp and Click can follow the native capture-release notification.
                if (pressed && !handle.Capture && handle.IsHandleCreated)
                    handle.BeginInvoke((Action)(() => { if (pressed && !handle.Capture) Cancel(); }));
            };
            handle.VisibleChanged += (sender, args) => { if (!handle.Visible) Cancel(); };
        }

        internal bool IsActive { get { return pressed || armed; } }
        internal bool IsDragging { get { return pressed; } }

        internal bool HandleKey(Keys keys)
        {
            if (!handle.Focused)
                return false;
            if (keys == Keys.Space || keys == Keys.Enter)
            {
                SetArmed(!armed);
                return true;
            }
            if (!armed || (keys & (Keys.Control | Keys.Alt)) != Keys.None)
                return false;
            int nudge = (keys & Keys.Shift) == Keys.Shift ? 36 : 10;
            var offset = Point.Empty;
            switch (keys & Keys.KeyCode)
            {
                case Keys.Left: offset.X = -nudge; break;
                case Keys.Right: offset.X = nudge; break;
                case Keys.Up: offset.Y = -nudge; break;
                case Keys.Down: offset.Y = nudge; break;
                default: return false;
            }
            var location = readLocation();
            location.Offset(offset);
            move(location, handle.PointToScreen(new Point(handle.Width / 2, handle.Height / 2)));
            return true;
        }

        internal bool Cancel()
        {
            if (!IsActive)
                return false;
            pressed = dragging = false;
            if (handle.Capture) handle.Capture = false;
            SetArmed(false);
            return true;
        }

        private void Start(object sender, MouseEventArgs args)
        {
            if (args.Button != MouseButtons.Left)
                return;
            press = Cursor.Position;
            origin = readLocation();
            pressed = true;
            dragging = false;
            handle.Capture = true;
            setActive(true);
        }

        private void Track(object sender, MouseEventArgs args)
        {
            if (!pressed || (args.Button & MouseButtons.Left) == 0)
                return;
            var cursor = Cursor.Position;
            var threshold = SystemInformation.DragSize;
            var deadZone = new Rectangle(press.X - threshold.Width / 2, press.Y - threshold.Height / 2,
                                         threshold.Width, threshold.Height);
            if (!dragging && deadZone.Contains(cursor))
                return;
            dragging = true;
            move(new Point(origin.X + cursor.X - press.X, origin.Y + cursor.Y - press.Y), cursor);
        }

        private void Finish(object sender, MouseEventArgs args)
        {
            if (!pressed || args.Button != MouseButtons.Left)
                return;
            bool clicked = !dragging && handle.ClientRectangle.Contains(args.Location);
            pressed = dragging = false;
            SetArmed(clicked && !armed);
        }

        private void SetArmed(bool value)
        {
            armed = value;
            setActive(IsActive);
        }

        internal static Point Clamp(Point location, Size size, Rectangle workArea)
        {
            return new Point(
                Math.Max(workArea.Left, Math.Min(location.X, workArea.Right - size.Width)),
                Math.Max(workArea.Top, Math.Min(location.Y, workArea.Bottom - size.Height)));
        }
    }
}
