using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;
using System.IO.MemoryMappedFiles;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Windows.Globalization;
using Windows.Graphics.Imaging;
using Windows.Media.Ocr;
using Windows.Storage.Streams;

[assembly: AssemblyTitle(ScreenText.Program.ProductName)]
[assembly: AssemblyProduct(ScreenText.Program.ProductName)]
[assembly: AssemblyDescription("离线桌面文字识别和翻译")]
#if RELEASE_PACKAGED
[assembly: AssemblyVersion("1.0.0.2")]
[assembly: AssemblyFileVersion("1.0.0.2")]
[assembly: AssemblyInformationalVersion("1.0.0.2")]
#elif BETA_PACKAGED
[assembly: AssemblyVersion("0.9.0.4")]
[assembly: AssemblyFileVersion("0.9.0.4")]
[assembly: AssemblyInformationalVersion("0.9beta")]
#else
[assembly: AssemblyVersion("0.9.0.1")]
[assembly: AssemblyFileVersion("0.9.0.1")]
#endif

namespace ScreenText
{
    internal static class Program
    {
#if RELEASE_PACKAGED
        internal const string ProductName = "离线翻译-1.0";
#elif BETA_PACKAGED
        internal const string ProductName = "离线翻译0.9beta";
#else
        internal const string ProductName = "离线翻译";
#endif

        [STAThread]
        private static void Main(string[] arguments)
        {
#if RELEASE_PACKAGED
            ReleaseIntegrity.RemoveCurrentDirectoryFromDllSearch();
#endif
            if (WindowSelectionCapture.IsWorkerCommand(arguments))
            {
                Environment.ExitCode = WindowSelectionCapture.RunWorker(arguments);
                return;
            }
            bool firstInstance;
            using (var restore = new EventWaitHandle(false, EventResetMode.AutoReset, "Local\\ScreenTextRestore"))
            using (var instance = new Mutex(true, "Local\\ScreenTextToChinese", out firstInstance))
            {
                if (!firstInstance)
                {
                    restore.Set();
                    return;
                }

                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                using (var window = new TranslationWindow())
                {
                    if (arguments.Length == 1) window.TrySelectMinecraftOptions(arguments[0]);
                    RegisteredWaitHandle restoreWait = null;
                    window.Shown += (sender, args) =>
                    {
                        restoreWait = ThreadPool.RegisterWaitForSingleObject(
                            restore, (state, timedOut) => window.RequestRestore(), null, Timeout.Infinite, false);
#if RELEASE_PACKAGED
                        ReleaseIntegrity.WarmAsync(AppDomain.CurrentDomain.BaseDirectory);
#endif
                    };
                    try { Application.Run(window); }
                    finally
                    {
                        if (restoreWait != null)
                            restoreWait.Unregister(null);
                    }
                }
            }
        }
    }

    internal static class ScreenReader
    {
        [DllImport("kernel32.dll", EntryPoint = "RtlMoveMemory")]
        private static extern void CopyMemory(IntPtr destination, IntPtr source, UIntPtr count);

        internal sealed class MappedCapture : IDisposable
        {
            private readonly MemoryMappedFile mapping;
            internal readonly string Name;
            internal readonly int Width, Height;

            internal MappedCapture(MemoryMappedFile mapping, string name, int width, int height)
            {
                this.mapping = mapping;
                Name = name;
                Width = width;
                Height = height;
            }

            public void Dispose() { mapping.Dispose(); }
        }

        internal static MappedCapture TryMapImage(Bitmap capture)
        {
            int width = capture.Width, height = capture.Height;
            if (width > 2048 || height > 2048 || width * height < 256 * 256)
                return null;

            int rowBytes = width * 3;
            int length = 4 + rowBytes * height;
            string name = @"Local\ChenTranslate.Frame." + Guid.NewGuid().ToString("N");
            MemoryMappedFile mapping = null;
            try
            {
                mapping = MemoryMappedFile.CreateNew(name, length);
                using (var view = mapping.CreateViewAccessor(0, length))
                {
                    var data = capture.LockBits(new Rectangle(0, 0, width, height),
                        ImageLockMode.ReadOnly, PixelFormat.Format24bppRgb);
                    try
                    {
                        var mapped = view.SafeMemoryMappedViewHandle.DangerousGetHandle();
                        var destination = IntPtr.Add(mapped, checked((int)view.PointerOffset) + 4);
                        for (int row = 0; row < height; row++)
                            CopyMemory(IntPtr.Add(destination, row * rowBytes),
                                IntPtr.Add(data.Scan0, row * data.Stride), new UIntPtr((uint)rowBytes));
                        view.Write(0, 0x31425443); // CTB1 marks a fully copied BGR frame.
                    }
                    finally { capture.UnlockBits(data); }
                }
                var result = new MappedCapture(mapping, name, width, height);
                mapping = null;
                return result;
            }
            catch (IOException) { return null; }
            catch (UnauthorizedAccessException) { return null; }
            catch (ArgumentException) { return null; }
            catch (ExternalException) { return null; }
            finally { if (mapping != null) mapping.Dispose(); }
        }

        public static Bitmap Capture(Rectangle region)
        {
            var image = new Bitmap(region.Width, region.Height, PixelFormat.Format32bppRgb);
            try
            {
                using (var drawing = Graphics.FromImage(image))
                    drawing.CopyFromScreen(region.Location, Point.Empty, region.Size);
                return image;
            }
            catch
            {
                image.Dispose();
                throw;
            }
        }

        public static Bitmap Crop(Bitmap screenshot, Rectangle region, int maximumEdge)
        {
            if (region.IsEmpty || !new Rectangle(Point.Empty, screenshot.Size).Contains(region))
                throw new ArgumentException("选区超出截图范围。");

            int edge = Math.Max(region.Width, region.Height);
            if (edge <= maximumEdge)
                return screenshot.Clone(region, PixelFormat.Format32bppRgb);

            double scale = (double)maximumEdge / edge;
            var image = new Bitmap(Math.Max(1, (int)(region.Width * scale)),
                Math.Max(1, (int)(region.Height * scale)), PixelFormat.Format32bppRgb);
            try
            {
                using (var drawing = Graphics.FromImage(image))
                {
                    drawing.InterpolationMode = InterpolationMode.HighQualityBilinear;
                    drawing.DrawImage(screenshot, new Rectangle(Point.Empty, image.Size), region, GraphicsUnit.Pixel);
                }
                return image;
            }
            catch
            {
                image.Dispose();
                throw;
            }
        }

        public static string EncodeImage(Bitmap capture)
        {
            using (var stream = new MemoryStream())
            {
                if (capture.Width * capture.Height < 512 * 512)
                {
                    capture.Save(stream, ImageFormat.Png);
                }
                else
                {
                    var bounds = new Rectangle(Point.Empty, capture.Size);
                    var data = capture.LockBits(bounds, ImageLockMode.ReadOnly, PixelFormat.Format24bppRgb);
                    try
                    {
                        // Save the same RGB pixels without encoding an unused fourth channel.
                        using (var rgb = new Bitmap(capture.Width, capture.Height, data.Stride,
                            PixelFormat.Format24bppRgb, data.Scan0))
                            rgb.Save(stream, ImageFormat.Png);
                    }
                    finally
                    {
                        capture.UnlockBits(data);
                    }
                }
                return Convert.ToBase64String(stream.GetBuffer(), 0, (int)stream.Length);
            }
        }

        public static async Task<string> ReadWindowsEnglishAsync(Bitmap capture)
        {
            var recognizer = OcrEngine.AvailableRecognizerLanguages.FirstOrDefault(item =>
                item.LanguageTag.Split('-')[0].Equals("en", StringComparison.OrdinalIgnoreCase));
            var engine = recognizer == null ? null : OcrEngine.TryCreateFromLanguage(recognizer);
            if (engine == null)
                throw new InvalidOperationException("本地识别暂时不可用，Windows 英语识别组件也未安装。");

            return await ReadBitmapAsync(capture, engine).ConfigureAwait(false);
        }

        internal static async Task<string> ReadBitmapAsync(Bitmap capture, OcrEngine engine)
        {
            int longestSide = Math.Max(capture.Width, capture.Height);
            double scale = Math.Min(capture.Height < 430 ? 2.0 : 1.0,
                (double)OcrEngine.MaxImageDimension / longestSide);
            int width = Math.Max(1, (int)(capture.Width * scale));
            int height = Math.Max(1, (int)(capture.Height * scale));
            var pixels = new byte[width * height * 4];

            using (var image = new Bitmap(width, height, PixelFormat.Format32bppRgb))
            {
                using (var drawing = Graphics.FromImage(image))
                {
                    drawing.InterpolationMode = InterpolationMode.HighQualityBicubic;
                    drawing.DrawImage(capture, 0, 0, width, height);
                }

                var data = image.LockBits(new Rectangle(0, 0, width, height),
                    ImageLockMode.ReadOnly, PixelFormat.Format32bppRgb);
                try
                {
                    for (int row = 0; row < height; row++)
                        Marshal.Copy(IntPtr.Add(data.Scan0, row * data.Stride), pixels, row * width * 4, width * 4);
                }
                finally
                {
                    image.UnlockBits(data);
                }
            }

            using (var buffer = new DataWriter())
            {
                buffer.WriteBytes(pixels);
                using (var image = SoftwareBitmap.CreateCopyFromBuffer(buffer.DetachBuffer(),
                    BitmapPixelFormat.Bgra8, width, height, BitmapAlphaMode.Ignore))
                {
                    var completion = new TaskCompletionSource<OcrResult>(TaskCreationOptions.RunContinuationsAsynchronously);
                    var pending = engine.RecognizeAsync(image);
                    pending.Completed = (operation, state) =>
                    {
                        try { completion.TrySetResult(operation.GetResults()); }
                        catch (Exception error) { completion.TrySetException(error); }
                        finally { operation.Close(); }
                    };
                    var result = await completion.Task.ConfigureAwait(false);
                    return string.Join("\n", result.Lines.Select(line => line.Text.Trim())
                        .Where(line => line.Length > 0));
                }
            }
        }
    }


    internal sealed class RegionSelector : Form
    {
        private const int CancelHotkeyId = 1;
        private const int NoActivateStyle = 0x08000000;
        private const int GameReturnWaitMilliseconds = 3000;
        private readonly Bitmap screenshot;
        private readonly Rectangle sourceBounds;
        private readonly bool fullscreenGame;
        private Point? anchor;
        private Rectangle localSelection;
        private TaskCompletionSource<DialogResult> gameCompletion;
        private LiveWindowCapture.SelectionForeground game;
        private bool gameActivationAllowed, cancelHotkeyRegistered;
        private DialogResult pendingGameResult;
        private bool restoreWasMinimized, returnPromptShown;
        private System.Diagnostics.Stopwatch returnClock;

        public Rectangle Selection { get; private set; }

        public RegionSelector(Rectangle desktopBounds, Bitmap screenshot, bool fullscreenGame = false)
        {
            this.screenshot = screenshot;
            this.fullscreenGame = fullscreenGame;
            sourceBounds = desktopBounds;
            Text = "圈选屏幕区域";
            StartPosition = FormStartPosition.Manual;
            FormBorderStyle = FormBorderStyle.None;
            AutoScaleMode = AutoScaleMode.None;
            Bounds = desktopBounds;
            ShowInTaskbar = false;
            if (!fullscreenGame) TopMost = true;
            KeyPreview = true;
            Cursor = Cursors.Cross;
            DoubleBuffered = true;
            BackColor = Color.FromArgb(23, 27, 34);
            AccessibleName = "圈选要翻译的屏幕区域";
        }

        protected override bool ShowWithoutActivation { get { return fullscreenGame; } }

        protected override CreateParams CreateParams
        {
            get
            {
                var style = base.CreateParams;
                if (fullscreenGame)
                {
                    style.ExStyle |= 0x00000088; // WS_EX_TOPMOST | WS_EX_TOOLWINDOW
                    if (!gameActivationAllowed) style.ExStyle |= NoActivateStyle;
                }
                return style;
            }
        }

        internal async Task<DialogResult> ShowForGameAsync(LiveWindowCapture.SelectionForeground target)
        {
            if (!LiveWindowCapture.IsSelectionForeground(target)) return DialogResult.Cancel;
            game = target;
            gameCompletion = new TaskCompletionSource<DialogResult>(TaskCreationOptions.RunContinuationsAsynchronously);
            bool gameRequiresForeground = LiveWindowCapture.GameOwnsSelectionPointer(game);
            IntPtr window = Handle;
            cancelHotkeyRegistered = RegisterHotKey(window, CancelHotkeyId, 0x4000, (uint)Keys.Escape);
            using (var watch = new System.Windows.Forms.Timer { Interval = 35 })
            {
                watch.Tick += (sender, args) => WatchGameForeground(LiveWindowCapture.SelectionForegroundHandle);
                try
                {
                    if (!LiveWindowCapture.IsSelectionForeground(game)) return DialogResult.Cancel;
                    Show();
                    Update();
                    if ((gameRequiresForeground || !cancelHotkeyRegistered) && LiveWindowCapture.IsSelectionForeground(game))
                    {
                        // Paint the frozen frame before a locked game can minimize on focus loss.
                        gameActivationAllowed = true;
                        var style = GetWindowLongPtr(window, -20).ToInt64() & ~((long)NoActivateStyle);
                        SetWindowLongPtr(window, -20, new IntPtr(style));
                        SetWindowPos(window, new IntPtr(-1), 0, 0, 0, 0, 0x0033); // TOPMOST, frame changed, no activate/move/size
                        DwmFlush();
                        LiveWindowCapture.ActivateFrozenSelection(game, window);
                    }
                    watch.Start();
                    WatchGameForeground(LiveWindowCapture.SelectionForegroundHandle);
                    return await gameCompletion.Task;
                }
                finally
                {
                    ReleaseCancelHotkey();
                    if (!IsDisposed) Hide();
                }
            }
        }

        private void WatchGameForeground(IntPtr foreground)
        {
            if (gameCompletion.Task.IsCompleted) return;
            bool awaitingReturn = pendingGameResult != DialogResult.None;
            if (awaitingReturn && !returnPromptShown && returnClock.ElapsedMilliseconds >= GameReturnWaitMilliseconds)
            {
                // End automatic attempts. The frozen image stays available for an explicit choice.
                restoreWasMinimized = false;
                returnPromptShown = true;
                Invalidate();
            }
            if (foreground == game.Handle)
            {
                if (LiveWindowCapture.IsSelectionForeground(game))
                {
                    if (awaitingReturn) CompleteGameSelection(pendingGameResult);
                }
                else if (!awaitingReturn) CompleteGameSelection(DialogResult.Cancel);
                else if (returnPromptShown && !LiveWindowCapture.IsSelectionWindowMinimized(game))
                    CompleteGameSelection(DialogResult.Cancel);
                // Display mode restoration can lag the foreground notification. Cancel after a different mode settles.
                return;
            }
            if (foreground != Handle)
            {
                // A user-driven switch takes priority over a pending return.
                if (foreground != IntPtr.Zero)
                    CompleteGameSelection(DialogResult.Cancel);
                return;
            }
            if (!LiveWindowCapture.IsSelectionWindowAlive(game))
            {
                CompleteGameSelection(DialogResult.Cancel);
                return;
            }

            var bounds = LiveWindowCapture.SelectionDisplayBounds(game);
            if (Bounds != bounds)
            {
                ClearDrag();
                Bounds = bounds;
            }

            if (!gameActivationAllowed && !awaitingReturn)
                FinishSelection(DialogResult.Cancel);
            if (pendingGameResult == DialogResult.None) return;

            if (restoreWasMinimized && !LiveWindowCapture.IsSelectionWindowMinimized(game))
            {
                // SW_RESTORE is asynchronous. Ask for foreground from the still-active preview after it completes.
                restoreWasMinimized = false;
                LiveWindowCapture.ReturnSelectionFocus(game, Handle);
            }
        }

        internal void CancelSelection(bool restoreGame)
        {
            if (!fullscreenGame)
            {
                DialogResult = DialogResult.Cancel;
                return;
            }
            if (gameCompletion == null) return;
            if (restoreGame) FinishSelection(DialogResult.Cancel);
            else CompleteGameSelection(DialogResult.Cancel);
        }

        private void CompleteGameSelection(DialogResult result)
        {
            ReleaseCancelHotkey();
            gameCompletion.TrySetResult(result);
        }

        private void ReleaseCancelHotkey()
        {
            if (cancelHotkeyRegistered && IsHandleCreated) UnregisterHotKey(Handle, CancelHotkeyId);
            cancelHotkeyRegistered = false;
        }

        private void FinishSelection(DialogResult result)
        {
            if (!fullscreenGame)
            {
                DialogResult = result;
                return;
            }
            if (gameCompletion == null || gameCompletion.Task.IsCompleted) return;

            ClearDrag();
            if (result == DialogResult.Cancel && returnPromptShown)
            {
                CompleteGameSelection(DialogResult.Cancel);
                return;
            }
            if (LiveWindowCapture.IsSelectionForeground(game))
            {
                CompleteGameSelection(result);
                return;
            }
            if (LiveWindowCapture.SelectionForegroundHandle != Handle || !LiveWindowCapture.IsSelectionWindowAlive(game))
            {
                CompleteGameSelection(DialogResult.Cancel);
                return;
            }

            // Keep the preview visible through the asynchronous game restore.
            pendingGameResult = result;
            RetryGameReturn();
        }

        private void RetryGameReturn()
        {
            returnClock = System.Diagnostics.Stopwatch.StartNew();
            restoreWasMinimized = LiveWindowCapture.ReturnSelectionFocus(game, Handle);
            returnPromptShown = false;
            Invalidate();
        }

        protected override void WndProc(ref Message message)
        {
            if (fullscreenGame && !gameActivationAllowed && message.Msg == 0x0021)
            {
                message.Result = new IntPtr(3); // MA_NOACTIVATE, with mouse input delivered.
                return;
            }
            if (fullscreenGame && message.Msg == SelectionHotkey.MessageId && message.WParam.ToInt32() == CancelHotkeyId)
            {
                FinishSelection(DialogResult.Cancel);
                return;
            }
            base.WndProc(ref message);
        }

        protected override void OnFormClosing(FormClosingEventArgs e)
        {
            base.OnFormClosing(e);
            if (e.Cancel || !fullscreenGame || gameCompletion == null || gameCompletion.Task.IsCompleted) return;
            if (e.CloseReason == CloseReason.UserClosing)
            {
                e.Cancel = true;
                FinishSelection(DialogResult.Cancel);
            }
            else CompleteGameSelection(DialogResult.Cancel);
        }

        protected override void OnHandleDestroyed(EventArgs e)
        {
            ReleaseCancelHotkey();
            base.OnHandleDestroyed(e);
        }

        protected override void OnMouseDown(MouseEventArgs e)
        {
            base.OnMouseDown(e);
            if (e.Button == MouseButtons.Right)
            {
                FinishSelection(DialogResult.Cancel);
                return;
            }
            if (e.Button != MouseButtons.Left) return;
            if (pendingGameResult != DialogResult.None)
            {
                if (returnPromptShown && LiveWindowCapture.SelectionForegroundHandle == Handle) RetryGameReturn();
                return;
            }

            anchor = e.Location;
            if (!fullscreenGame || LiveWindowCapture.SelectionForegroundHandle == Handle) Capture = true;
            localSelection = Rectangle.Empty;
            Invalidate();
        }

        protected override void OnMouseLeave(EventArgs e)
        {
            base.OnMouseLeave(e);
            if (fullscreenGame && !Capture && anchor.HasValue) ClearDrag();
        }

        protected override void OnMouseMove(MouseEventArgs e)
        {
            base.OnMouseMove(e);
            if (!anchor.HasValue) return;
            if (fullscreenGame && (e.Button & MouseButtons.Left) == 0)
            {
                ClearDrag();
                return;
            }
            UpdateDrag(e.Location);
        }

        private void UpdateDrag(Point end)
        {
            var start = anchor.Value;
            localSelection = Rectangle.Intersect(ClientRectangle, Rectangle.FromLTRB(
                Math.Min(start.X, end.X), Math.Min(start.Y, end.Y),
                Math.Max(start.X, end.X), Math.Max(start.Y, end.Y)));
            Invalidate();
        }

        private void ClearDrag()
        {
            anchor = null;
            if (Capture) Capture = false;
            localSelection = Rectangle.Empty;
            Invalidate();
        }

        protected override void OnMouseUp(MouseEventArgs e)
        {
            base.OnMouseUp(e);
            if (e.Button != MouseButtons.Left || !anchor.HasValue) return;
            UpdateDrag(e.Location);
            var selection = ScreenshotSelection();
            ClearDrag();
            if (selection.Width < 30 || selection.Height < 18) return;

            selection.Offset(sourceBounds.Location);
            Selection = selection;
            FinishSelection(DialogResult.OK);
        }

        private Rectangle ScreenshotSelection()
        {
            if (ClientSize == screenshot.Size || localSelection.IsEmpty) return localSelection;
            return Rectangle.FromLTRB(
                localSelection.Left * screenshot.Width / ClientSize.Width,
                localSelection.Top * screenshot.Height / ClientSize.Height,
                (int)Math.Ceiling(localSelection.Right * (double)screenshot.Width / ClientSize.Width),
                (int)Math.Ceiling(localSelection.Bottom * (double)screenshot.Height / ClientSize.Height));
        }

        protected override bool ProcessDialogKey(Keys keyData)
        {
            if (keyData != Keys.Escape) return base.ProcessDialogKey(keyData);
            FinishSelection(DialogResult.Cancel);
            return true;
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            if (ClientSize == screenshot.Size) e.Graphics.DrawImageUnscaled(screenshot, Point.Empty);
            else e.Graphics.DrawImage(screenshot, ClientRectangle);
            using (var dim = new SolidBrush(Color.FromArgb(135, 17, 21, 29)))
                e.Graphics.FillRectangle(dim, ClientRectangle);

            if (!localSelection.IsEmpty)
            {
                e.Graphics.DrawImage(screenshot, localSelection, ScreenshotSelection(), GraphicsUnit.Pixel);
                using (var outline = new Pen(Color.FromArgb(107, 174, 252), 2))
                    e.Graphics.DrawRectangle(outline, localSelection);
                return;
            }

            var monitor = (fullscreenGame ? Screen.FromRectangle(Bounds) : Screen.FromPoint(Cursor.Position)).WorkingArea;
            int width = Math.Min(monitor.Width, returnPromptShown ? 510 : 390);
            var tip = new Rectangle(monitor.Left - Left + (monitor.Width - width) / 2,
                monitor.Top - Top + 28, width, 44);
            string hint = "拖动框选文字区域　 ·　 Esc 取消";
            if (pendingGameResult != DialogResult.None)
                hint = returnPromptShown ? "单击重试　·　Alt+Tab 返回游戏　·　Esc 关闭" : "正在返回游戏…";
            using (var background = new SolidBrush(Color.FromArgb(245, 246, 248)))
                e.Graphics.FillRectangle(background, tip);
            using (var font = new Font("Microsoft YaHei UI", 10))
                TextRenderer.DrawText(e.Graphics, hint, font, tip,
                    Color.FromArgb(23, 27, 34), TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter);
        }

        [DllImport("user32.dll", SetLastError = true)]
        private static extern bool RegisterHotKey(IntPtr window, int id, uint modifiers, uint key);

        [DllImport("user32.dll", SetLastError = true)]
        private static extern bool UnregisterHotKey(IntPtr window, int id);

        [DllImport("user32.dll", EntryPoint = "GetWindowLongPtrW")]
        private static extern IntPtr GetWindowLongPtr(IntPtr window, int index);

        [DllImport("user32.dll", EntryPoint = "SetWindowLongPtrW")]
        private static extern IntPtr SetWindowLongPtr(IntPtr window, int index, IntPtr value);

        [DllImport("user32.dll")]
        private static extern bool SetWindowPos(IntPtr window, IntPtr after, int x, int y, int width, int height, uint flags);

        [DllImport("dwmapi.dll")]
        private static extern int DwmFlush();
    }
}
