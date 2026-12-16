using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Drawing.Text;
using System.Runtime.InteropServices;
using System.Windows.Forms;

namespace ScreenText
{
    internal sealed class LiveInlineSurface : Form
    {
        private const int TopmostStyle = 0x00000008;
        private const int TransparentStyle = 0x00000020;
        private const int ToolWindowStyle = 0x00000080;
        private const int NoActivateStyle = 0x08000000;
        private const int MaxSurfacePixels = 16 * 1024 * 1024;
        private IntPtr excludedWindow;

        internal sealed class Tile
        {
            internal readonly Rectangle Bounds;
            internal readonly string Text;

            internal Tile(Rectangle bounds, string text)
            {
                Bounds = bounds;
                Text = text;
            }
        }

        internal LiveInlineSurface()
        {
            StartPosition = FormStartPosition.Manual;
            AutoScaleMode = AutoScaleMode.None;
            FormBorderStyle = FormBorderStyle.None;
            ShowInTaskbar = false;
        }

        protected override bool ShowWithoutActivation { get { return true; } }

        protected override CreateParams CreateParams
        {
            get
            {
                var style = base.CreateParams;
                style.ExStyle |= LayeredWindow.Style | TopmostStyle | TransparentStyle | ToolWindowStyle | NoActivateStyle;
                return style;
            }
        }

        // Geometry arrives in physical pixels. Never rescale it using this popup's own DPI.
        protected override void WndProc(ref Message message)
        {
            const int mouseHitTest = 0x0084, mouseActivate = 0x0021, dpiChanged = 0x02E0;
            switch (message.Msg)
            {
                case mouseHitTest: message.Result = new IntPtr(-1); return; // HTTRANSPARENT
                case mouseActivate: message.Result = new IntPtr(3); return; // MA_NOACTIVATE
                case dpiChanged: message.Result = IntPtr.Zero; return;
            }
            base.WndProc(ref message);
        }

        protected override void OnHandleDestroyed(EventArgs args)
        {
            excludedWindow = IntPtr.Zero;
            base.OnHandleDestroyed(args);
        }

        internal void Clear()
        {
            if (Visible)
                Hide();
        }

        // A false entry asks the caller to use the subtitle for that tile.
        internal bool[] Present(Rectangle viewport, int dpi, IList<Tile> tiles, IList<Rectangle> obstructions = null)
        {
            var drawn = new bool[tiles.Count];
            if (IsDisposed || Disposing)
                return drawn;
            try
            {
                Rectangle canvas;
                using (var image = Render(viewport, dpi, tiles, obstructions, drawn, out canvas))
                {
                    if (image != null)
                    {
                        var window = Handle;
                        if (window != excludedWindow && LiveWindowCapture.SetCaptureExclusion(window, true))
                            excludedWindow = window;
                        if (window == excludedWindow && LayeredWindow.Present(window, image, canvas))
                        {
                            if (!Visible) Show();
                            return drawn;
                        }
                    }
                }
            }
            catch (ArgumentException) { }
            catch (ExternalException) { }
            catch (OutOfMemoryException) { }
            Clear();
            Array.Clear(drawn, 0, drawn.Length);
            return drawn;
        }

        internal static Bitmap Render(Rectangle viewport, int dpi, IList<Tile> tiles, IList<Rectangle> obstructions,
                                      bool[] drawn, out Rectangle canvas)
        {
            canvas = Rectangle.Empty;
            if (tiles.Count == 0 || viewport.Width <= 0 || viewport.Height <= 0 || dpi <= 0)
                return null;

            int padX = Pixels(dpi, 2), padY = Pixels(dpi, 1);
            var labels = new List<Label>();
            using (var measurement = new Bitmap(1, 1))
            using (var measure = Graphics.FromImage(measurement))
            using (var format = (StringFormat)StringFormat.GenericDefault.Clone())
            {
                measure.TextRenderingHint = TextRenderingHint.AntiAliasGridFit;
                format.FormatFlags |= StringFormatFlags.LineLimit;
                format.Trimming = StringTrimming.None;
                for (int index = 0; index < tiles.Count; index++)
                {
                    var tile = tiles[index];
                    var bounds = tile.Bounds;
                    if (bounds.Width <= 2 * padX || bounds.Height <= 2 * padY ||
                        !viewport.Contains(bounds) || IsObstructed(tiles, index, obstructions) ||
                        string.IsNullOrWhiteSpace(tile.Text))
                        continue;
                    var body = Rectangle.Inflate(bounds, -padX, -padY);
                    var value = tile.Text.Trim();
                    int size = Fit(measure, format, value, body.Size, dpi);
                    if (size == 0) continue;
                    labels.Add(new Label { Index = index, Text = value, Bounds = bounds, Body = body, FontSize = size });
                    canvas = labels.Count == 1 ? bounds : Rectangle.Union(canvas, bounds);
                }
                // A single alpha bitmap also covers the transparent space between accepted tiles.
                if (labels.Count == 0 || (long)canvas.Width * canvas.Height > MaxSurfacePixels)
                    return null;

                var image = new Bitmap(canvas.Width, canvas.Height, PixelFormat.Format32bppPArgb);
                try
                {
                    bool highContrast = SystemInformation.HighContrast;
                    using (var graphics = Graphics.FromImage(image))
                    using (var ink = new SolidBrush(highContrast ? SystemColors.WindowText : Color.FromArgb(249, 252, 255)))
                    {
                        graphics.Clear(Color.Transparent);
                        graphics.SmoothingMode = SmoothingMode.AntiAlias;
                        graphics.TextRenderingHint = TextRenderingHint.AntiAliasGridFit;
                        graphics.TranslateTransform(-canvas.Left, -canvas.Top);
                        format.LineAlignment = StringAlignment.Center;
                        var top = highContrast ? SystemColors.Window : Color.FromArgb(242, 39, 49, 64);
                        var bottom = highContrast ? SystemColors.Window : Color.FromArgb(251, 20, 25, 32);
                        foreach (var label in labels)
                        {
                            var saved = graphics.Save();
                            graphics.SetClip(label.Bounds);
                            using (var shape = GlassOptics.RoundedRectangle(RectangleF.Inflate(label.Bounds, -.5F, -.5F),
                                Pixels(dpi, 3)))
                            using (var backdrop = new LinearGradientBrush(label.Bounds, top, bottom, LinearGradientMode.Vertical))
                            using (var font = TextFont(label.FontSize))
                            {
                                graphics.FillPath(backdrop, shape);
                                graphics.DrawString(label.Text, font, ink, label.Body, format);
                            }
                            graphics.Restore(saved);
                            drawn[label.Index] = true;
                        }
                    }
                    return image;
                }
                catch
                {
                    image.Dispose();
                    throw;
                }
            }
        }

        private static bool IsObstructed(IList<Tile> tiles, int index, IList<Rectangle> obstructions)
        {
            var bounds = tiles[index].Bounds;
            for (int other = 0; other < tiles.Count; other++)
                if (other != index && bounds.IntersectsWith(tiles[other].Bounds))
                    return true;
            if (obstructions != null)
                foreach (var obstruction in obstructions)
                    if (bounds.IntersectsWith(obstruction))
                        return true;
            return false;
        }

        private static int Fit(Graphics graphics, StringFormat format, string value, Size room, int dpi)
        {
            int minimum = Pixels(dpi, 11);
            int maximum = Math.Min(Pixels(dpi, 18), room.Height);
            for (int size = maximum; size >= minimum; size--)
                using (var font = TextFont(size))
                {
                    int fitted, lines;
                    var measured = graphics.MeasureString(value, font, room, format, out fitted, out lines);
                    if (fitted == value.Length && lines > 0 && measured.Width <= room.Width && measured.Height <= room.Height)
                        return size;
                }
            return 0;
        }

        private static Font TextFont(int pixels)
        {
            return new Font("Microsoft YaHei UI", pixels, FontStyle.Regular, GraphicsUnit.Pixel);
        }

        private static int Pixels(int dpi, int value)
        {
            return Math.Max(1, (int)Math.Round(value * (dpi / 96F)));
        }

        private struct Label
        {
            internal Rectangle Bounds, Body;
            internal string Text;
            internal int Index, FontSize;
        }
    }
}
