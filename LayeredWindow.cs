using System;
using System.Drawing;
using System.Runtime.InteropServices;

namespace ScreenText
{
    internal static class LayeredWindow
    {
        internal const int Style = 0x00080000;

        internal static bool Present(IntPtr window, Bitmap image, Rectangle bounds, byte opacity = 255)
        {
            IntPtr dc = CreateCompatibleDC(IntPtr.Zero);
            if (dc == IntPtr.Zero)
                return false;
            IntPtr bitmap = IntPtr.Zero, previous = IntPtr.Zero;
            try
            {
                bitmap = image.GetHbitmap(Color.FromArgb(0));
                previous = SelectObject(dc, bitmap);
                if (previous == IntPtr.Zero || previous == new IntPtr(-1))
                    return false;
                var location = bounds.Location;
                var size = bounds.Size;
                var origin = Point.Empty;
                var blend = new Blend { Alpha = opacity, Format = 1 };
                return UpdateLayeredWindow(window, IntPtr.Zero, ref location, ref size,
                                           dc, ref origin, 0, ref blend, 2);
            }
            finally
            {
                if (previous != IntPtr.Zero && previous != new IntPtr(-1))
                    SelectObject(dc, previous);
                if (bitmap != IntPtr.Zero) DeleteObject(bitmap);
                DeleteDC(dc);
            }
        }

        [StructLayout(LayoutKind.Sequential, Pack = 1)]
        private struct Blend
        {
            internal byte Op, Flags, Alpha, Format;
        }

        [DllImport("user32.dll", SetLastError = true)]
        private static extern bool UpdateLayeredWindow(IntPtr window, IntPtr destination,
            ref Point location, ref Size size, IntPtr source, ref Point origin, uint colorKey,
            ref Blend blend, uint flags);

        [DllImport("gdi32.dll")]
        private static extern IntPtr CreateCompatibleDC(IntPtr dc);

        [DllImport("gdi32.dll")]
        private static extern IntPtr SelectObject(IntPtr dc, IntPtr value);

        [DllImport("gdi32.dll")]
        private static extern bool DeleteObject(IntPtr handle);

        [DllImport("gdi32.dll")]
        private static extern bool DeleteDC(IntPtr dc);
    }
}
