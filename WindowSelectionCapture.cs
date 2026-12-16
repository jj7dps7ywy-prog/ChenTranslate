using System;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Imaging;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;
using System.Threading.Tasks;

namespace ScreenText
{
    internal static class WindowSelectionCapture
    {
        private const int TimeoutMilliseconds = 1500;
        private const int MaximumFrameDimension = 8192;
        private const int MaximumFramePixels = 8192 * 4096; // Allow 8K without accepting an 8K-square allocation.
        private const string WorkerArgument = "--selection-frame";

        internal static async Task<Bitmap> TryCaptureAsync(IntPtr window, Size expectedSize,
            CancellationToken cancellation, LiveWindowCapture.SelectionForeground? fullscreen = null)
        {
            if (!IsAllowedSize(expectedSize.Width, expectedSize.Height)) return null;
            uint processId;
            uint thread = GetWindowThreadProcessId(window, out processId);
            if (thread == 0 || (fullscreen.HasValue &&
                (processId != fullscreen.Value.Process || thread != fullscreen.Value.Thread))) return null;
            var frame = await CaptureInWorker(window, expectedSize, processId, thread, "wgc", cancellation).ConfigureAwait(false);
            if (frame != null || cancellation.IsCancellationRequested) return frame;
            if (fullscreen.HasValue && !LiveWindowCapture.IsSelectionForeground(fullscreen.Value)) return null;
            return await CaptureInWorker(window, expectedSize, processId, thread, "print", cancellation).ConfigureAwait(false);
        }

        internal static Task<Bitmap> CaptureInWorker(IntPtr window, Size size, uint processId, uint thread,
                                                     string method, CancellationToken cancellation)
        {
            return Task.Run(() =>
            {
                if (cancellation.IsCancellationRequested) return null;
                string executable = typeof(WindowSelectionCapture).Assembly.Location;
                string arguments = string.Format(CultureInfo.InvariantCulture, "{0} {1} {2} {3} {4} {5}",
                    WorkerArgument, window.ToInt64(), processId, thread, size.Width, size.Height);
                Process child = null;
                try
                {
                    if (method == "wgc")
                    {
                        string root = AppDomain.CurrentDomain.BaseDirectory;
                        string script = Path.Combine(root, "capture", "window_selection_capture.py");
                        executable = Path.Combine(root, "runtime", "python.exe");
                        if (!File.Exists(executable) || !File.Exists(script)) return null;
#if RELEASE_PACKAGED
                        ReleaseIntegrity.Verify(root);
#endif
                        if (cancellation.IsCancellationRequested) return null;
                        arguments = string.Format(CultureInfo.InvariantCulture, "-I -B -u \"{0}\" {1} {2} {3} {4} {5}",
                            script, window.ToInt64(), processId, thread, size.Width, size.Height);
                    }
                    var options = new ProcessStartInfo(executable, arguments)
                    {
                        UseShellExecute = false, CreateNoWindow = true, RedirectStandardInput = true,
                        RedirectStandardOutput = true, WindowStyle = ProcessWindowStyle.Hidden
                    };
                    child = Process.Start(options);
                    using (var job = new TranslationWorker.WorkerJob(child))
                    using (var stop = CancellationTokenSource.CreateLinkedTokenSource(cancellation))
                    using (stop.Token.Register(job.Terminate))
                    {
                        stop.CancelAfter(method == "print" ? 850 : TimeoutMilliseconds);
                        child.StandardInput.WriteLine("capture");
                        child.StandardInput.Close();
                        Bitmap frame = ReadWorkerFrame(child.StandardOutput.BaseStream, size);
                        try
                        {
                            child.WaitForExit();
                            if (child.ExitCode != 0 || stop.IsCancellationRequested) return null;
                            var result = frame;
                            frame = null;
                            return result;
                        }
                        finally { if (frame != null) frame.Dispose(); }
                    }
                }
                catch (InvalidDataException) { return null; }
                catch (IOException) { return null; }
                catch (UnauthorizedAccessException) { return null; }
                catch (InvalidOperationException) { return null; }
                catch (System.ComponentModel.Win32Exception) { return null; }
                finally
                {
                    if (child != null)
                    {
                        try { if (!child.HasExited) child.Kill(); }
                        catch (InvalidOperationException) { }
                        catch (System.ComponentModel.Win32Exception) { }
                        child.Dispose();
                    }
                }
            });
        }

        internal static bool IsWorkerCommand(string[] arguments)
        {
            return arguments.Length > 0 && arguments[0] == WorkerArgument;
        }

        internal static int RunWorker(string[] arguments)
        {
            // Keep a faulty graphics driver or a stalled WM_PRINT on the child side of the pipe.
            SetErrorMode(0x8003); // SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX | SEM_NOOPENFILEERRORBOX
            // This worker has no UI. Apply the same legacy extension-point policy as the translation worker.
            uint disableLegacyExtensions = 1;
            SetProcessMitigationPolicy(6, ref disableLegacyExtensions, new UIntPtr(sizeof(uint)));
            long handle;
            uint process, thread;
            int width, height;
            if (arguments.Length != 6 || !long.TryParse(arguments[1], out handle) ||
                !uint.TryParse(arguments[2], out process) || !uint.TryParse(arguments[3], out thread) ||
                !int.TryParse(arguments[4], out width) || !int.TryParse(arguments[5], out height) ||
                !IsAllowedSize(width, height) ||
                Console.ReadLine() != "capture") return 1;

            var window = new IntPtr(handle);
            if (!MatchesWindow(window, process, thread)) return 1;
            using (var frame = PrintWindowFrame(window, new Size(width, height)))
            {
                if (frame == null || !MatchesWindow(window, process, thread)) return 1;
                using (var output = new BinaryWriter(Console.OpenStandardOutput()))
                    WriteWorkerFrame(output, frame);
                return 0;
            }
        }

        private static bool IsAllowedSize(int width, int height)
        {
            return width > 0 && height > 0 && width <= MaximumFrameDimension && height <= MaximumFrameDimension &&
                (long)width * height <= MaximumFramePixels;
        }

        private static bool MatchesWindow(IntPtr window, uint process, uint thread)
        {
            uint currentProcess, affinity;
            return IsWindowVisible(window) && !IsIconic(window) &&
                GetWindowThreadProcessId(window, out currentProcess) == thread && currentProcess == process &&
                (!GetWindowDisplayAffinity(window, out affinity) || affinity == 0);
        }

        private static void WriteWorkerFrame(BinaryWriter writer, Bitmap frame)
        {
            writer.Write(frame.Width);
            writer.Write(frame.Height);
            byte[] row = new byte[checked(frame.Width * 4)];
            var data = frame.LockBits(new Rectangle(Point.Empty, frame.Size), ImageLockMode.ReadOnly, PixelFormat.Format32bppRgb);
            try
            {
                for (int y = 0; y < frame.Height; y++)
                {
                    Marshal.Copy(IntPtr.Add(data.Scan0, y * data.Stride), row, 0, row.Length);
                    writer.Write(row);
                }
            }
            finally { frame.UnlockBits(data); }
        }

        private static Bitmap ReadWorkerFrame(Stream stream, Size size)
        {
            var reader = new BinaryReader(stream);
            if (reader.ReadInt32() != size.Width || reader.ReadInt32() != size.Height) return null;
            var image = new Bitmap(size.Width, size.Height, PixelFormat.Format32bppRgb);
            try
            {
                var row = new byte[checked(size.Width * 4)];
                var data = image.LockBits(new Rectangle(Point.Empty, size), ImageLockMode.WriteOnly, PixelFormat.Format32bppRgb);
                try
                {
                    for (int y = 0; y < size.Height; y++)
                    {
                        int offset = 0;
                        while (offset < row.Length)
                        {
                            int count = reader.Read(row, offset, row.Length - offset);
                            if (count == 0) throw new EndOfStreamException();
                            offset += count;
                        }
                        Marshal.Copy(row, 0, IntPtr.Add(data.Scan0, y * data.Stride), row.Length);
                    }
                }
                finally { image.UnlockBits(data); }
                return image;
            }
            catch { image.Dispose(); throw; }
        }

        private static Bitmap PrintWindowFrame(IntPtr window, Size expected)
        {
            NativeRect bounds;
            if (!GetWindowRect(window, out bounds) || bounds.Right - bounds.Left != expected.Width ||
                bounds.Bottom - bounds.Top != expected.Height) return null;
            var frame = new Bitmap(expected.Width, expected.Height, PixelFormat.Format32bppRgb);
            Bitmap result = null;
            try
            {
                using (var graphics = Graphics.FromImage(frame))
                {
                    var dc = graphics.GetHdc();
                    try { if (!PrintWindow(window, dc, 2)) return null; } // PW_RENDERFULLCONTENT
                    finally { graphics.ReleaseHdc(dc); }
                }
                var data = frame.LockBits(new Rectangle(Point.Empty, expected), ImageLockMode.ReadOnly, PixelFormat.Format32bppRgb);
                bool hasDetail;
                try { hasDetail = HasFrameDetail(data.Scan0, data.Stride, expected); }
                finally { frame.UnlockBits(data); }
                if (hasDetail) result = frame;
                return result;
            }
            finally { if (result == null) frame.Dispose(); }
        }

        private static bool HasFrameDetail(IntPtr pixels, int stride, Size size)
        {
            int rowLength = checked(size.Width * 4);
            if (pixels == IntPtr.Zero || Math.Abs((long)stride) < rowLength) return false;
            int firstColor = Marshal.ReadInt32(pixels) & 0x00ffffff;
            var scanline = new byte[rowLength];
            for (int row = 0; row < size.Height; row++)
            {
                Marshal.Copy(IntPtr.Add(pixels, checked(row * stride)), scanline, 0, rowLength);
                for (int pixel = 0; pixel < rowLength; pixel += 4)
                {
                    int color = scanline[pixel] | (scanline[pixel + 1] << 8) | (scanline[pixel + 2] << 16);
                    if (color != firstColor) return true;
                }
            }
            return false;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct NativeRect
        {
            internal int Left, Top, Right, Bottom;
            internal Rectangle ToRectangle() { return Rectangle.FromLTRB(Left, Top, Right, Bottom); }
        }

        [DllImport("kernel32.dll")]
        private static extern uint SetErrorMode(uint mode);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool SetProcessMitigationPolicy(int policy, ref uint flags, UIntPtr size);

        [DllImport("user32.dll")]
        private static extern bool GetWindowRect(IntPtr window, out NativeRect bounds);

        [DllImport("user32.dll")]
        private static extern bool PrintWindow(IntPtr window, IntPtr dc, uint flags);

        [DllImport("user32.dll")]
        private static extern bool IsWindowVisible(IntPtr window);

        [DllImport("user32.dll")]
        private static extern bool IsIconic(IntPtr window);

        [DllImport("user32.dll")]
        private static extern bool GetWindowDisplayAffinity(IntPtr window, out uint affinity);

        [DllImport("user32.dll")]
        private static extern uint GetWindowThreadProcessId(IntPtr window, out uint process);
    }
}
