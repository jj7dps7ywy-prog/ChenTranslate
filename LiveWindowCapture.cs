using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Drawing;
using System.Drawing.Imaging;
using System.Runtime.InteropServices;
using System.Text;

namespace ScreenText
{
    internal struct LiveTarget : IEquatable<LiveTarget>
    {
        internal readonly IntPtr Handle;
        internal readonly Rectangle Bounds;
        internal readonly bool EntireMonitor;

        internal LiveTarget(IntPtr handle, Rectangle bounds, bool entireMonitor = false)
        {
            Handle = handle;
            Bounds = bounds;
            EntireMonitor = entireMonitor;
        }

        public bool Equals(LiveTarget other)
        {
            return Handle == other.Handle && Bounds == other.Bounds && EntireMonitor == other.EntireMonitor;
        }

        public override bool Equals(object value)
        {
            return value is LiveTarget && Equals((LiveTarget)value);
        }

        public override int GetHashCode()
        {
            return unchecked((Handle.GetHashCode() * 397 ^ Bounds.GetHashCode()) * 397 ^ EntireMonitor.GetHashCode());
        }
    }

    internal static class LiveWindowCapture
    {
        private const int MaxEdge = 2048;
        private const int CloakedAttribute = 14;
        private const int Halftone = 4;
        private const int ExclusionBuild = 19041;
        private const uint ExcludeFromCapture = 0x11;
        private const uint DesktopReadObjects = 1;
        private const int DesktopName = 2;
        private static readonly uint OwnProcessId = GetCurrentProcessId();
        private static readonly uint WindowInfoSize = (uint)Marshal.SizeOf(typeof(WindowInfo));
        private static readonly uint MonitorInfoSize = (uint)Marshal.SizeOf(typeof(MonitorInfo));

        internal struct SelectionForeground
        {
            internal IntPtr Handle;
            internal IntPtr Monitor;
            internal uint Process, Thread;
            internal Rectangle FullscreenBounds;
            internal bool IsOwnWindow { get { return Process == OwnProcessId; } }
        }

        internal static bool TryReadSelectionForeground(out SelectionForeground target)
        {
            target = default(SelectionForeground);
            if (!IsDefaultInputDesktop()) return false;
            var window = GetForegroundWindow();
            if (window == IntPtr.Zero || !IsWindowVisible(window) || IsIconic(window)) return false;
            uint process;
            uint thread = GetWindowThreadProcessId(window, out process);
            if (thread == 0 || process == 0) return false;
            var display = MonitorFromWindow(window, 0);
            var bounds = process == OwnProcessId || IsShellSurface(window, false)
                ? Rectangle.Empty : ReadFullscreenBounds(window, display);
            if (GetForegroundWindow() != window) return false;
            target = new SelectionForeground
            {
                Handle = window, Process = process, Thread = thread, Monitor = display, FullscreenBounds = bounds
            };
            return true;
        }

        internal static bool IsSelectionForeground(SelectionForeground expected)
        {
            SelectionForeground current;
            return TryReadSelectionForeground(out current) && current.Handle == expected.Handle &&
                current.Process == expected.Process && current.Thread == expected.Thread &&
                current.FullscreenBounds == expected.FullscreenBounds &&
                (expected.FullscreenBounds.IsEmpty || current.Monitor == expected.Monitor);
        }

        private static Rectangle ReadFullscreenBounds(IntPtr window, IntPtr display)
        {
            const uint caption = 0x00C00000, maximized = 0x01000000;
            var win = new WindowInfo { Size = WindowInfoSize };
            var monitor = new MonitorInfo { Size = MonitorInfoSize };
            if (display == IntPtr.Zero || !GetWindowInfo(window, ref win) || !GetMonitorInfo(display, ref monitor) ||
                ((win.Style & caption) == caption && (win.Style & maximized) != 0))
                return Rectangle.Empty;
            var screen = monitor.Bounds.ToRectangle();
            return win.Client.ToRectangle() == screen ? screen : Rectangle.Empty;
        }

        internal static bool CanCaptureWindow(IntPtr window)
        {
            int cloaked;
            uint affinity;
            return (DwmGetWindowAttribute(window, CloakedAttribute, out cloaked, sizeof(int)) != 0 || cloaked == 0) &&
                (!GetWindowDisplayAffinity(window, out affinity) || affinity == 0);
        }

        internal static IntPtr SelectionForegroundHandle { get { return GetForegroundWindow(); } }

        internal static bool IsSelectionWindowAlive(SelectionForeground target)
        {
            uint process;
            return IsWindowVisible(target.Handle) && GetWindowThreadProcessId(target.Handle, out process) == target.Thread &&
                process == target.Process;
        }

        internal static Rectangle SelectionDisplayBounds(SelectionForeground target)
        {
            var monitor = new MonitorInfo { Size = MonitorInfoSize };
            return GetMonitorInfo(target.Monitor, ref monitor) ? monitor.Bounds.ToRectangle() : target.FullscreenBounds;
        }

        internal static bool GameOwnsSelectionPointer(SelectionForeground target)
        {
            var cursor = new CursorInformation { Size = (uint)Marshal.SizeOf(typeof(CursorInformation)) };
            if (GetCursorInfo(ref cursor) && ((cursor.Flags & 1) == 0 || cursor.Cursor == IntPtr.Zero)) return true;
            var thread = new GuiThreadInformation { Size = (uint)Marshal.SizeOf(typeof(GuiThreadInformation)) };
            return GetGUIThreadInfo(target.Thread, ref thread) && thread.Capture != IntPtr.Zero;
        }

        internal static void ActivateFrozenSelection(SelectionForeground target, IntPtr selector)
        {
            if (IsSelectionForeground(target)) SetForegroundWindow(selector);
        }

        internal static bool ReturnSelectionFocus(SelectionForeground target, IntPtr selector)
        {
            if (GetForegroundWindow() != selector || !IsDefaultInputDesktop() || !IsSelectionWindowAlive(target) ||
                GetForegroundWindow() != selector) return false;
            if (IsIconic(target.Handle))
            {
                // Wait for the restore before trying foreground activation. The user can switch away in the meantime.
                return ShowWindowAsync(target.Handle, 4); // SW_SHOWNOACTIVATE
            }
            SetForegroundWindow(target.Handle);
            return false;
        }

        internal static bool IsSelectionWindowMinimized(SelectionForeground target) { return IsIconic(target.Handle); }

        internal static bool TryGetTarget(out LiveTarget target)
        {
            return TryGetTarget(false, out target);
        }

        internal static bool TryGetTarget(bool entireMonitor, out LiveTarget target)
        {
            target = default(LiveTarget);
            if (!IsDefaultInputDesktop())
                return false;
            IntPtr window = GetForegroundWindow();
            if (window == IntPtr.Zero || window == GetShellWindow() || !IsWindowVisible(window) || IsIconic(window))
                return false;

            uint process;
            if (GetWindowThreadProcessId(window, out process) == 0 || process == 0 || process == OwnProcessId)
                return false;
            if (!CanCaptureWindow(window)) return false;

            if (IsShellSurface(window, true)) return false;

            var info = new WindowInfo { Size = WindowInfoSize };
            var monitor = new MonitorInfo { Size = MonitorInfoSize };
            IntPtr display = MonitorFromWindow(window, 0);
            if (display == IntPtr.Zero || !GetWindowInfo(window, ref info) || !GetMonitorInfo(display, ref monitor))
                return false;

            var displayBounds = monitor.Bounds.ToRectangle();
            var visibleClient = Rectangle.Intersect(info.Client.ToRectangle(), displayBounds);
            if (visibleClient.Width < 1 || visibleClient.Height < 1 || GetForegroundWindow() != window)
                return false;
            target = new LiveTarget(window, entireMonitor ? displayBounds : visibleClient, entireMonitor);
            return true;
        }

        private static bool IsShellSurface(IntPtr window, bool skipMenus)
        {
            var name = new StringBuilder(96);
            if (GetClassName(window, name, name.Capacity) == 0) return true;
            switch (name.ToString())
            {
                case "Progman":
                case "WorkerW":
                case "Shell_TrayWnd":
                case "Shell_SecondaryTrayWnd":
                case "MultitaskingViewFrame":
                case "TaskSwitcherWnd":
                case "#32769":
                    return true;
                case "#32768":
                    return skipMenus;
                default:
                    return false;
            }
        }

        private static bool IsDefaultInputDesktop()
        {
            IntPtr desktop = OpenInputDesktop(0, false, DesktopReadObjects);
            if (desktop == IntPtr.Zero)
                return false;
            try
            {
                var name = new StringBuilder(32);
                uint needed;
                return GetUserObjectInformation(desktop, DesktopName, name, (uint)(name.Capacity * sizeof(char)), out needed) &&
                    string.Equals(name.ToString(), "Default", StringComparison.OrdinalIgnoreCase);
            }
            finally { CloseDesktop(desktop); }
        }

        internal static bool OwnsForeground()
        {
            IntPtr window = GetForegroundWindow();
            uint process;
            return window != IntPtr.Zero && GetWindowThreadProcessId(window, out process) != 0 &&
                process == OwnProcessId && IsDefaultInputDesktop();
        }

        internal static bool SetCaptureExclusion(IntPtr window, bool exclude)
        {
            uint process;
            // Earlier Windows builds interpret this flag as WDA_MONITOR and leave a dark rectangle.
            bool changed = window != IntPtr.Zero && (!exclude || Environment.OSVersion.Version.Build >= ExclusionBuild) &&
                GetWindowThreadProcessId(window, out process) != 0 && process == OwnProcessId &&
                SetWindowDisplayAffinity(window, exclude ? ExcludeFromCapture : 0);
            if (changed && exclude)
                DwmFlush();
            return changed;
        }

        internal static bool TryCapture(LiveTarget target, out Bitmap image, out ulong signature)
        {
            return TryCapture(target, null, out image, out signature);
        }

        internal static bool TryCapture(LiveTarget target, IList<Rectangle> masks, out Bitmap image, out ulong signature)
        {
            image = null;
            signature = 0;
            LiveTarget observed;
            if (!TryGetTarget(target.EntireMonitor, out observed) || !target.Equals(observed))
                return false;

            Bitmap frame = null;
            try
            {
                frame = CaptureFrame(target.Bounds);
                if (frame == null || !TryGetTarget(target.EntireMonitor, out observed) || !target.Equals(observed))
                    return false;
                if (masks != null && masks.Count != 0)
                    MaskOverlayPixels(frame, target.Bounds, masks);
                ulong fingerprint = Fingerprint(frame);
                if (GetForegroundWindow() != target.Handle || !IsDefaultInputDesktop())
                    return false;
                image = frame;
                signature = fingerprint;
                frame = null;
                return true;
            }
            catch (Win32Exception) { return false; }
            catch (ExternalException) { return false; }
            catch (ArgumentException) { return false; }
            catch (OutOfMemoryException) { return false; }
            finally
            {
                if (frame != null)
                    frame.Dispose();
            }
        }

        internal static void MaskOverlayPixels(Bitmap frame, Rectangle captured, IList<Rectangle> masks)
        {
            var frameBounds = new Rectangle(Point.Empty, frame.Size);
            double scaleX = (double)frame.Width / captured.Width;
            double scaleY = (double)frame.Height / captured.Height;
            using (var graphics = Graphics.FromImage(frame))
            {
                foreach (var mask in masks)
                {
                    var overlap = Rectangle.Intersect(captured, mask);
                    if (overlap.Width <= 0 || overlap.Height <= 0)
                        continue;
                    var cover = Rectangle.FromLTRB(
                        (int)Math.Floor((overlap.Left - captured.Left) * scaleX),
                        (int)Math.Floor((overlap.Top - captured.Top) * scaleY),
                        (int)Math.Ceiling((overlap.Right - captured.Left) * scaleX),
                        (int)Math.Ceiling((overlap.Bottom - captured.Top) * scaleY));
                    // Halftone resampling can blend in the edge pixels of an overlay.
                    if (captured.Size != frame.Size) cover.Inflate(1, 1);
                    graphics.FillRectangle(Brushes.Black, Rectangle.Intersect(frameBounds, cover));
                }
            }
        }

        internal static Rectangle[] ReadMonitorRegions(LiveTarget target, Size imageSize)
        {
            var covered = new List<Rectangle>();
            var regions = new List<Rectangle>();
            var foreground = Rectangle.Empty;
            EnumWindows((window, unused) =>
            {
                if (regions.Count >= 5 && !foreground.IsEmpty) return false;
                if (!IsWindowVisible(window) || IsIconic(window) || IsShellSurface(window, false)) return true;
                uint process;
                GetWindowThreadProcessId(window, out process);
                if (process == 0 || process == OwnProcessId) return true;
                int cloaked;
                if (DwmGetWindowAttribute(window, CloakedAttribute, out cloaked, sizeof(int)) == 0 && cloaked != 0)
                    return true;

                var info = new WindowInfo { Size = WindowInfoSize };
                if (!GetWindowInfo(window, ref info)) return true;
                var frame = Rectangle.Intersect(target.Bounds, info.Bounds.ToRectangle());
                if (frame.Width <= 0 || frame.Height <= 0) return true;
                var client = Rectangle.Intersect(target.Bounds, info.Client.ToRectangle());
                var visible = new List<Rectangle>();
                if (client.Width >= 120 && client.Height >= 48)
                    visible.Add(client);
                foreach (var upper in covered)
                    SubtractCovered(visible, upper);
                // Small strips at the edge of an overlapped window usually contain clipped glyphs.
                Rectangle largest = Rectangle.Empty;
                foreach (var candidate in visible)
                    if ((long)candidate.Width * candidate.Height > (long)largest.Width * largest.Height)
                        largest = candidate;
                if (!largest.IsEmpty && (long)largest.Width * largest.Height >= 11000)
                {
                    var region = ToImageBounds(target.Bounds, imageSize, largest);
                    if (window == target.Handle) foreground = region;
                    else if (regions.Count < 5) regions.Add(region);
                }
                covered.Add(frame);
                return true;
            }, IntPtr.Zero);
            if (!foreground.IsEmpty) regions.Insert(0, foreground);
            return regions.ToArray();
        }

        internal static void SubtractCovered(List<Rectangle> rectangles, Rectangle cover)
        {
            for (int i = rectangles.Count - 1; i >= 0; i--)
            {
                Rectangle source = rectangles[i];
                var common = Rectangle.Intersect(source, cover);
                if (common.Width <= 0 || common.Height <= 0) continue;
                rectangles.RemoveAt(i);
                AddTextRegion(rectangles, Rectangle.FromLTRB(source.Left, source.Top, source.Right, common.Top));
                AddTextRegion(rectangles, Rectangle.FromLTRB(source.Left, common.Bottom, source.Right, source.Bottom));
                AddTextRegion(rectangles, Rectangle.FromLTRB(source.Left, common.Top, common.Left, common.Bottom));
                AddTextRegion(rectangles, Rectangle.FromLTRB(common.Right, common.Top, source.Right, common.Bottom));
            }
        }

        private static void AddTextRegion(List<Rectangle> rectangles, Rectangle candidate)
        {
            if (candidate.Width >= 120 && candidate.Height >= 48)
                rectangles.Add(candidate);
        }

        private static Rectangle ToImageBounds(Rectangle captured, Size image, Rectangle region)
        {
            double sx = (double)image.Width / captured.Width;
            double sy = (double)image.Height / captured.Height;
            return Rectangle.FromLTRB((int)Math.Ceiling((region.Left - captured.Left) * sx),
                                      (int)Math.Ceiling((region.Top - captured.Top) * sy),
                                      (int)Math.Floor((region.Right - captured.Left) * sx),
                                      (int)Math.Floor((region.Bottom - captured.Top) * sy));
        }

        internal static ulong Fingerprint(Bitmap bitmap)
        {
            return Fingerprint(bitmap, new Rectangle(Point.Empty, bitmap.Size));
        }

        internal static ulong Fingerprint(Bitmap bitmap, Rectangle region)
        {
            int width = region.Width;
            int height = region.Height;
            var row = new int[width];
            var bits = bitmap.LockBits(region, ImageLockMode.ReadOnly, PixelFormat.Format32bppRgb);
            try
            {
                unchecked
                {
                    const ulong prime = 1099511628211UL;
                    ulong hash = 14695981039346656037UL;
                    hash = (hash ^ (uint)width) * prime;
                    hash = (hash ^ (uint)height) * prime;
                    for (int y = 0; y < height; ++y)
                    {
                        Marshal.Copy(IntPtr.Add(bits.Scan0, y * bits.Stride), row, 0, width);
                        for (int x = 0; x < width; ++x)
                            hash = (hash ^ ((uint)row[x] & 0xffffffU)) * prime;
                    }
                    return hash;
                }
            }
            finally
            {
                bitmap.UnlockBits(bits);
            }
        }

        private static Bitmap CaptureFrame(Rectangle bounds)
        {
            if (Math.Max(bounds.Width, bounds.Height) <= MaxEdge)
                return ScreenReader.Capture(bounds);

            // Scale directly into the OCR size so a 4K or 8K display never needs a full-size buffer.
            IntPtr screen = GetDC(IntPtr.Zero);
            if (screen == IntPtr.Zero)
                return null;
            try { return CopyScaled(screen, bounds); }
            finally { ReleaseDC(IntPtr.Zero, screen); }
        }

        private static Bitmap CopyScaled(IntPtr source, Rectangle bounds)
        {
            int longest = Math.Max(bounds.Width, bounds.Height);
            int width = Math.Max(1, (int)((long)bounds.Width * MaxEdge / longest));
            int height = Math.Max(1, (int)((long)bounds.Height * MaxEdge / longest));
            var frame = new Bitmap(width, height, PixelFormat.Format32bppRgb);
            try
            {
                using (var graphics = Graphics.FromImage(frame))
                {
                    IntPtr destination = graphics.GetHdc();
                    try
                    {
                        if (SetStretchBltMode(destination, Halftone) == 0 ||
                            !SetBrushOrgEx(destination, 0, 0, IntPtr.Zero) ||
                            !StretchBlt(destination, 0, 0, width, height, source,
                                bounds.Left, bounds.Top, bounds.Width, bounds.Height,
                                (uint)CopyPixelOperation.SourceCopy))
                            return null;
                    }
                    finally { graphics.ReleaseHdc(destination); }
                }
                var result = frame;
                frame = null;
                return result;
            }
            finally
            {
                if (frame != null)
                    frame.Dispose();
            }
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct NativeRect
        {
            internal int Left, Top, Right, Bottom;

            internal Rectangle ToRectangle()
            {
                return Rectangle.FromLTRB(Left, Top, Right, Bottom);
            }
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct WindowInfo
        {
            internal uint Size;
            internal NativeRect Bounds, Client;
            internal uint Style, ExtendedStyle, Status, HorizontalBorder, VerticalBorder;
            internal ushort Type, Version;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct MonitorInfo
        {
            internal uint Size;
            internal NativeRect Bounds, WorkingArea;
            internal uint Flags;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct CursorInformation
        {
            internal uint Size, Flags;
            internal IntPtr Cursor;
            internal Point Position;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct GuiThreadInformation
        {
            internal uint Size, Flags;
            internal IntPtr Active, Focus, Capture, MenuOwner, MoveSize, Caret;
            internal NativeRect CaretBounds;
        }

        [DllImport("kernel32.dll")]
        private static extern uint GetCurrentProcessId();

        [DllImport("user32.dll")]
        private static extern IntPtr GetForegroundWindow();

        [DllImport("user32.dll")]
        private static extern bool SetForegroundWindow(IntPtr window);

        [DllImport("user32.dll")]
        private static extern bool ShowWindowAsync(IntPtr window, int command);

        [DllImport("user32.dll")]
        private static extern bool GetCursorInfo(ref CursorInformation information);

        [DllImport("user32.dll")]
        private static extern bool GetGUIThreadInfo(uint thread, ref GuiThreadInformation information);

        private delegate bool WindowVisitor(IntPtr window, IntPtr parameter);

        [DllImport("user32.dll")]
        private static extern bool EnumWindows(WindowVisitor callback, IntPtr parameter);

        [DllImport("user32.dll")]
        private static extern IntPtr OpenInputDesktop(uint flags, bool inherit, uint access);

        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        private static extern bool GetUserObjectInformation(IntPtr handle, int index, StringBuilder information,
            uint capacityBytes, out uint needed);

        [DllImport("user32.dll")]
        private static extern bool CloseDesktop(IntPtr desktop);

        [DllImport("user32.dll")]
        private static extern IntPtr GetShellWindow();

        [DllImport("user32.dll")]
        private static extern bool IsWindowVisible(IntPtr window);

        [DllImport("user32.dll")]
        private static extern bool IsIconic(IntPtr window);

        [DllImport("user32.dll")]
        private static extern uint GetWindowThreadProcessId(IntPtr window, out uint process);

        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        private static extern int GetClassName(IntPtr window, StringBuilder name, int capacity);

        [DllImport("user32.dll")]
        private static extern bool GetWindowInfo(IntPtr window, ref WindowInfo info);

        [DllImport("user32.dll")]
        private static extern IntPtr MonitorFromWindow(IntPtr window, uint flags);

        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        private static extern bool GetMonitorInfo(IntPtr monitor, ref MonitorInfo info);

        [DllImport("dwmapi.dll")]
        private static extern int DwmGetWindowAttribute(IntPtr window, int attribute, out int value, int size);

        [DllImport("dwmapi.dll")]
        private static extern int DwmFlush();

        [DllImport("user32.dll")]
        private static extern bool GetWindowDisplayAffinity(IntPtr window, out uint affinity);

        [DllImport("user32.dll")]
        private static extern bool SetWindowDisplayAffinity(IntPtr window, uint affinity);

        [DllImport("user32.dll")]
        private static extern IntPtr GetDC(IntPtr window);

        [DllImport("user32.dll")]
        private static extern int ReleaseDC(IntPtr window, IntPtr dc);

        [DllImport("gdi32.dll")]
        private static extern int SetStretchBltMode(IntPtr dc, int mode);

        [DllImport("gdi32.dll")]
        private static extern bool SetBrushOrgEx(IntPtr dc, int x, int y, IntPtr previous);

        [DllImport("gdi32.dll")]
        private static extern bool StretchBlt(IntPtr destination, int x, int y, int width, int height,
            IntPtr source, int sourceX, int sourceY, int sourceWidth, int sourceHeight, uint operation);
    }
}
