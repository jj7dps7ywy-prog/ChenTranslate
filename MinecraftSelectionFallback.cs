using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Security;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using Microsoft.Win32.SafeHandles;

namespace ScreenText
{
    internal static class MinecraftSelectionFallback
    {
        internal enum FailureStage
        {
            None, Instance, ScreenshotKey, ModifiersHeld, KeyMappingUnavailable, KeyPostAccessDenied,
            KeyPostInvalidWindow, KeyPostQueueFull, KeyPostFailed, NewImage, ForegroundChanged, CaptureProtected
        }

        private const string ScreenshotOption = "key_key.screenshot";
        private const string DefaultBinding = "key.keyboard.f2";
        private const int OptionsLimit = 128 * 1024;
        private const int PngLimit = 64 * 1024 * 1024;
        private const int MaxDirectoryEntries = 2048;
        private const int InstanceSearchMilliseconds = 2400;
        private const int ScreenshotWaitMilliseconds = 2800;
        internal const int ManualWaitMilliseconds = 12000;
        private static readonly Regex ScreenshotName = new Regex(
            @"^[0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{2}\.[0-9]{2}\.[0-9]{2}(?:_[0-9]{1,5})?\.png\z",
            RegexOptions.CultureInvariant | RegexOptions.IgnoreCase);
        private static readonly byte[] PngSignature = { 137, 80, 78, 71, 13, 10, 26, 10 };
        private static readonly byte[] PngEnd = { 0, 0, 0, 0, 73, 69, 78, 68, 174, 66, 96, 130 };

        internal static Bitmap TryCapture(LiveWindowCapture.SelectionForeground target, Size expectedSize,
                                          CancellationToken cancellation, out FailureStage failure, string selectedInstance = null,
                                          Action<string> onManualScreenshotNeeded = null)
        {
            failure = FailureStage.None;
            if (target.FullscreenBounds.Size != expectedSize || expectedSize.Width < 1 || expectedSize.Height < 1 ||
                expectedSize.Width > 8192 || expectedSize.Height > 8192 ||
                (long)expectedSize.Width * expectedSize.Height > 33554432 ||
                !StillCurrent(target, cancellation) || !IsGameWindow(target.Handle)) return null;

            failure = TargetFailure(target, cancellation);
            if (failure != FailureStage.None) return null;
            failure = FailureStage.Instance;
            try
            {
                long started;
                string image = ReadJavaImage(target.Handle, target.Process, target.Thread, out started);
                if (image == null) return null;
                string instance = FindInstance(target, image, started, cancellation);
                if (instance == null && StillCurrent(target, cancellation) && ValidExplicitDirectory(selectedInstance))
                {
                    string chosen = Path.GetFullPath(selectedInstance);
                    if (File.GetLastWriteTimeUtc(Path.Combine(chosen, "logs", "latest.log")) >= DateTime.FromFileTimeUtc(started))
                        instance = chosen;
                }
                if (instance == null) return null;
                failure = FailureStage.ScreenshotKey;
                string options = Path.Combine(instance, "options.txt");
                string screenshots = Path.Combine(instance, "screenshots");
                int key = ReadScreenshotKey(options);
                if (key == 0) return null;
                var existing = ScreenshotPaths(screenshots, cancellation);
                if (existing == null)
                {
                    failure = FailureStage.NewImage;
                    return null;
                }
                return CaptureNewScreenshot(target, options, screenshots, existing, key, expectedSize,
                    cancellation, onManualScreenshotNeeded, out failure);
            }
            catch (IOException) { return null; }
            catch (UnauthorizedAccessException) { return null; }
            catch (SecurityException) { return null; }
            catch (ArgumentException) { return null; }
            finally
            {
                if (failure != FailureStage.None)
                {
                    var targetFailure = TargetFailure(target, cancellation);
                    if (targetFailure != FailureStage.None) failure = targetFailure;
                }
            }
        }

        private static Bitmap CaptureNewScreenshot(LiveWindowCapture.SelectionForeground target, string options, string screenshots,
                                                   HashSet<string> existing, int key, Size expected, CancellationToken cancellation,
                                                   Action<string> onManualScreenshotNeeded, out FailureStage failure)
        {
            failure = FailureStage.ScreenshotKey;
            Func<bool> canCapture = () => TargetFailure(target, cancellation) == FailureStage.None;
            bool released = WaitForModifiers(canCapture, key, cancellation);
            if (!canCapture() || key != ReadScreenshotKey(options)) return null;
            var newPaths = NewScreenshotPaths(screenshots, existing, cancellation);
            if (newPaths == null || newPaths.Count != 0)
            {
                failure = FailureStage.NewImage;
                return null;
            }

            bool queued = false, noNewImage;
            var pressedAt = DateTime.UtcNow;
            var delivery = released ? PostScreenshotKey(target, key, cancellation, out queued) : FailureStage.ModifiersHeld;
            failure = delivery == FailureStage.None ? FailureStage.NewImage : delivery;
            if (queued)
            {
                failure = FailureStage.NewImage;
                var frame = WaitForScreenshot(screenshots, existing, pressedAt, expected, ScreenshotWaitMilliseconds,
                    canCapture, cancellation, out noNewImage);
                if (frame != null) failure = FailureStage.None;
                if (frame != null || !noNewImage) return frame;
                if (delivery != FailureStage.None) failure = delivery;
            }

            if (onManualScreenshotNeeded == null || delivery == FailureStage.ForegroundChanged ||
                delivery == FailureStage.CaptureProtected || !canCapture()) return null;
            if (key != ReadScreenshotKey(options))
            {
                failure = FailureStage.ScreenshotKey;
                return null;
            }
            // The baseline belongs to the entire request. A late automatic image cannot cause a second prompt.
            newPaths = NewScreenshotPaths(screenshots, existing, cancellation);
            if (newPaths == null || !canCapture()) return null;
            var manualTimeout = failure;
            failure = FailureStage.NewImage;
            if (newPaths.Count != 0)
            {
                if (!queued || newPaths.Count != 1) return null;
                var lateFrame = WaitForScreenshot(screenshots, existing, pressedAt, expected, ScreenshotWaitMilliseconds,
                    canCapture, cancellation, out noNewImage);
                if (lateFrame != null) failure = FailureStage.None;
                return lateFrame;
            }

            var promptedAt = DateTime.UtcNow;
            onManualScreenshotNeeded(ManualScreenshotPrompt(key));
            var manualFrame = WaitForScreenshot(screenshots, existing, promptedAt, expected, ManualWaitMilliseconds,
                canCapture, cancellation, out noNewImage);
            if (manualFrame != null) failure = FailureStage.None;
            else if (noNewImage) failure = manualTimeout;
            return manualFrame;
        }

        private static bool StillCurrent(LiveWindowCapture.SelectionForeground target, CancellationToken cancellation)
        {
            return !cancellation.IsCancellationRequested && LiveWindowCapture.IsSelectionForeground(target);
        }

        private static FailureStage TargetFailure(LiveWindowCapture.SelectionForeground target, CancellationToken cancellation)
        {
            if (!StillCurrent(target, cancellation)) return FailureStage.ForegroundChanged;
            return LiveWindowCapture.CanCaptureWindow(target.Handle) ? FailureStage.None : FailureStage.CaptureProtected;
        }

        private static bool IsGameWindow(IntPtr window)
        {
            var name = new StringBuilder(32);
            if (GetClassName(window, name, name.Capacity) == 0 || name.ToString() != "GLFW30") return false;
            var title = new StringBuilder(128);
            if (GetWindowText(window, title, title.Capacity) == 0) return false;
            string caption = title.ToString();
            return caption == "Minecraft" || caption.StartsWith("Minecraft ", StringComparison.Ordinal) ||
                caption.StartsWith("Minecraft* ", StringComparison.Ordinal);
        }

        private static string FindInstance(LiveWindowCapture.SelectionForeground target, string image, long started,
                                           CancellationToken cancellation)
        {
            var clock = Stopwatch.StartNew();

            var roots = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            string appData = Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData);
            if (!string.IsNullOrEmpty(appData)) roots.Add(Path.Combine(appData, ".minecraft"));
            string parent = Path.GetDirectoryName(image);
            for (int level = 0; level < 6 && !string.IsNullOrEmpty(parent); level++, parent = Path.GetDirectoryName(parent))
                if (string.Equals(Path.GetFileName(parent), ".minecraft", StringComparison.OrdinalIgnoreCase))
                    roots.Add(parent);

            string match = null;
            var processStarted = DateTime.FromFileTimeUtc(started);
            foreach (var root in roots)
                foreach (var directory in InstanceCandidates(root))
                {
                    if (clock.ElapsedMilliseconds > InstanceSearchMilliseconds || !StillCurrent(target, cancellation))
                        return null;
                    if (!IsOrdinaryFile(Path.Combine(directory, "options.txt"))) continue;
                    string logs = Path.Combine(directory, "logs");
                    string log = Path.Combine(logs, "latest.log");
                    if (!IsLocalDirectory(logs) || !IsOrdinaryFile(log) || File.GetLastWriteTimeUtc(log) < processStarted)
                        continue;
                    int queryError;
                    if (!RestartManagerOwnsLog(log, target.Process, started, out queryError))
                    {
                        if (queryError != 0) return null;
                        continue;
                    }
                    if (match != null && !string.Equals(match, directory, StringComparison.OrdinalIgnoreCase)) return null;
                    match = directory;
                }
            return clock.ElapsedMilliseconds < InstanceSearchMilliseconds && StillCurrent(target, cancellation) ? match : null;
        }

        internal static string ReadJavaImage(IntPtr window, uint process, uint thread, out long started)
        {
            started = 0;
            uint owner;
            if (thread == 0 || GetWindowThreadProcessId(window, out owner) != thread || owner != process) return null;
            const uint queryLimitedInformation = 0x1000;
            using (var handle = OpenProcess(queryLimitedInformation, false, process))
            {
                if (handle.IsInvalid) return null;
                var path = new StringBuilder(1024);
                int length = path.Capacity;
                NativeFileTime creation, exit, kernel, user;
                if (!GetProcessTimes(handle, out creation, out exit, out kernel, out user) || creation.Value == 0 ||
                    !QueryFullProcessImageName(handle, 0, path, ref length) ||
                    GetWindowThreadProcessId(window, out owner) != thread || owner != process) return null;
                string image = path.ToString();
                string name = Path.GetFileName(image);
                if (!string.Equals(name, "java.exe", StringComparison.OrdinalIgnoreCase) &&
                    !string.Equals(name, "javaw.exe", StringComparison.OrdinalIgnoreCase)) return null;
                started = creation.Value;
                return image;
            }
        }

        private static IEnumerable<string> InstanceCandidates(string root)
        {
            if (!IsLocalDirectory(root)) yield break;
            yield return root;
            string versions = Path.Combine(root, "versions");
            if (!IsLocalDirectory(versions)) yield break;
            int count = 0;
            foreach (var directory in Directory.EnumerateDirectories(versions))
            {
                if (++count > 48) throw new IOException();
                if (IsLocalDirectory(directory)) yield return directory;
            }
        }

        internal static bool RestartManagerOwnsLog(string path, uint process, long started, out int error)
        {
            // The registered log is only used to query which process currently holds it.
            uint session;
            error = RmStartSession(out session, 0, new StringBuilder(33));
            if (error != 0) return false;
            try
            {
                error = RmRegisterResources(session, 1, new[] { path }, 0, IntPtr.Zero, 0, IntPtr.Zero);
                if (error != 0) return false;
                var owners = new RestartProcess[16];
                uint required, count = (uint)owners.Length, reasons;
                error = RmGetList(session, out required, ref count, owners, out reasons);
                if (error != 0 || count > owners.Length) return false;
                for (int i = 0; i < count; i++)
                    if (owners[i].Process == process && owners[i].Started.Value == started) return true;
                return false;
            }
            finally { RmEndSession(session); }
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct NativeFileTime
        {
            internal uint Low, High;
            internal long Value { get { return ((long)High << 32) | Low; } }
        }

        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        private struct RestartProcess
        {
            internal uint Process;
            internal NativeFileTime Started;
            [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 256)]
            internal string ApplicationName;
            [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 64)]
            internal string ServiceName;
            internal uint ApplicationType, ApplicationStatus, Session;
            [MarshalAs(UnmanagedType.Bool)]
            internal bool Restartable;
        }

        private static bool IsLocalDirectory(string path)
        {
            if (string.IsNullOrEmpty(path) || !Path.IsPathRooted(path)) return false;
            string root = Path.GetPathRoot(path);
            if (root == null || root.Length != 3 || new DriveInfo(root).DriveType != DriveType.Fixed) return false;
            for (string current = Path.GetFullPath(path); !string.Equals(current, root, StringComparison.OrdinalIgnoreCase);
                 current = Path.GetDirectoryName(current))
            {
                if (string.IsNullOrEmpty(current) || !Directory.Exists(current)) return false;
                var attributes = File.GetAttributes(current);
                if ((attributes & FileAttributes.ReparsePoint) != 0) return false;
            }
            return true;
        }

        private static bool IsOrdinaryFile(string path)
        {
            return File.Exists(path) && (File.GetAttributes(path) & (FileAttributes.ReparsePoint | FileAttributes.Directory)) == 0;
        }

        internal static bool ValidExplicitDirectory(string path)
        {
            try
            {
                if (!IsLocalDirectory(path)) return false;
                string instance = Path.GetFullPath(path);
                if (string.Equals(instance, Path.GetPathRoot(instance), StringComparison.OrdinalIgnoreCase)) return false;
                var logs = Path.Combine(instance, "logs");
                return IsLocalDirectory(logs) && IsOrdinaryFile(Path.Combine(logs, "latest.log")) &&
                    ReadScreenshotKey(Path.Combine(instance, "options.txt")) != 0 &&
                    SafeScreenshotDirectory(Path.Combine(instance, "screenshots"));
            }
            catch (IOException) { return false; }
            catch (UnauthorizedAccessException) { return false; }
            catch (SecurityException) { return false; }
            catch (ArgumentException) { return false; }
            catch (NotSupportedException) { return false; }
        }

        private static int ReadScreenshotKey(string path)
        {
            if (!IsOrdinaryFile(path)) return 0;
            using (var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read))
            {
                if (stream.Length > OptionsLimit) return 0;
                using (var reader = new StreamReader(stream, new UTF8Encoding(false, true), false))
                    return ParseScreenshotKey(reader);
            }
        }

        internal static int ParseScreenshotKey(TextReader reader)
        {
            string value = null, line;
            bool validVersion = false;
            var otherKeys = new HashSet<string>(StringComparer.Ordinal);
            while ((line = reader.ReadLine()) != null)
            {
                line = line.TrimStart('\uFEFF');
                if (line.StartsWith("version:", StringComparison.Ordinal))
                {
                    int version;
                    validVersion = int.TryParse(line.Substring(8), NumberStyles.None, CultureInfo.InvariantCulture,
                                                out version) && version > 0;
                    continue;
                }
                int split = line.IndexOf(':');
                if (split <= 0 || !line.StartsWith("key_", StringComparison.Ordinal)) continue;
                string binding = line.Substring(split + 1);
                if (line.Substring(0, split) == ScreenshotOption)
                {
                    if (value != null) return 0;
                    value = binding;
                }
                else otherKeys.Add(binding);
            }
            value = value ?? DefaultBinding;
            if (!validVersion || !value.StartsWith("key.keyboard.f", StringComparison.Ordinal)) return 0;
            foreach (var other in otherKeys)
                if (other == value || other.StartsWith(value + ":", StringComparison.Ordinal)) return 0;

            int number;
            if (!int.TryParse(value.Substring("key.keyboard.f".Length), NumberStyles.None,
                             CultureInfo.InvariantCulture, out number) || number < 1 || number > 12 ||
                value != "key.keyboard.f" + number.ToString(CultureInfo.InvariantCulture)) return 0;
            return 0x70 + number - 1;
        }

        private static bool IsPressed(int virtualKey) { return (GetAsyncKeyState(virtualKey) & 0x8000) != 0; }

        private static bool ReleasedKeys(int key)
        {
            return !IsPressed(0x10) && !IsPressed(0x11) && !IsPressed(0x12) &&
                !IsPressed(0x5B) && !IsPressed(0x5C) && !IsPressed(key);
        }

        private static bool WaitForModifiers(Func<bool> canCapture, int key, CancellationToken cancellation)
        {
            var clock = Stopwatch.StartNew();
            while (clock.ElapsedMilliseconds < 500 && canCapture())
            {
                if (ReleasedKeys(key)) return true;
                cancellation.WaitHandle.WaitOne(20);
            }
            return false;
        }

        private static FailureStage PostScreenshotKey(LiveWindowCapture.SelectionForeground target, int key,
                                                      CancellationToken cancellation, out bool queued)
        {
            queued = false;
            uint scan = MapVirtualKey((uint)key, 0);
            if (scan == 0 || scan > 0xFF) return FailureStage.KeyMappingUnavailable;
            if (!ReleasedKeys(key)) return FailureStage.ModifiersHeld;
            var state = TargetFailure(target, cancellation);
            if (state != FailureStage.None) return state;
            long data = 1L | (long)scan << 16;
            // The address is the verified GLFW window. The messages do not enter the global input queue.
            if (!PostMessage(target.Handle, 0x0100, new UIntPtr((uint)key), new IntPtr(data)))
                return ClassifyPostError(Marshal.GetLastWin32Error());
            queued = true;
            uint process;
            if (GetWindowThreadProcessId(target.Handle, out process) != target.Thread || process != target.Process)
                return FailureStage.KeyPostInvalidWindow;
            return PostMessage(target.Handle, 0x0101, new UIntPtr((uint)key), new IntPtr(data | 0xC0000000L))
                ? FailureStage.None : ClassifyPostError(Marshal.GetLastWin32Error());
        }

        internal static FailureStage ClassifyPostError(int error)
        {
            switch (error)
            {
                case 5: return FailureStage.KeyPostAccessDenied;
                case 1400: return FailureStage.KeyPostInvalidWindow;
                case 1816: return FailureStage.KeyPostQueueFull;
                default: return FailureStage.KeyPostFailed;
            }
        }

        internal static string ManualScreenshotPrompt(int key)
        {
            return "请按游戏截图键 F" + (key - 0x70 + 1).ToString(CultureInfo.InvariantCulture);
        }

        private static bool SafeScreenshotDirectory(string directory)
        {
            try
            {
                var attributes = File.GetAttributes(directory);
                return (attributes & FileAttributes.ReparsePoint) == 0 &&
                    (attributes & FileAttributes.Directory) != 0 && IsLocalDirectory(directory);
            }
            catch (FileNotFoundException) { return IsLocalDirectory(Path.GetDirectoryName(directory)); }
            catch (DirectoryNotFoundException) { return IsLocalDirectory(Path.GetDirectoryName(directory)); }
        }

        private static HashSet<string> ScreenshotPaths(string directory, CancellationToken cancellation)
        {
            if (!SafeScreenshotDirectory(directory)) return null;
            var result = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            if (!Directory.Exists(directory)) return result;
            int count = 0;
            foreach (var path in Directory.EnumerateFileSystemEntries(directory))
            {
                if (++count > MaxDirectoryEntries || cancellation.IsCancellationRequested) return null;
                if (string.Equals(Path.GetExtension(path), ".png", StringComparison.OrdinalIgnoreCase)) result.Add(path);
            }
            return result;
        }

        private static HashSet<string> NewScreenshotPaths(string directory, HashSet<string> existing, CancellationToken cancellation)
        {
            var current = ScreenshotPaths(directory, cancellation);
            if (current != null) current.ExceptWith(existing);
            return current;
        }

        internal static Bitmap WaitForScreenshot(string directory, HashSet<string> existing, DateTime pressedAt, Size expected,
                                                int timeoutMilliseconds, Func<bool> canCapture, CancellationToken cancellation,
                                                out bool noNewImage)
        {
            noNewImage = false;
            var clock = Stopwatch.StartNew();
            string observedPath = null;
            long observedAt = 0;
            while (clock.ElapsedMilliseconds < timeoutMilliseconds)
            {
                if (cancellation.IsCancellationRequested || !canCapture()) return null;
                var current = NewScreenshotPaths(directory, existing, cancellation);
                if (current == null || current.Count > 1 || (observedPath != null && !current.Contains(observedPath))) return null;
                foreach (var path in current)
                {
                    if (!ScreenshotName.IsMatch(Path.GetFileName(path))) return null;
                    if (observedPath == null)
                    {
                        observedPath = path;
                        observedAt = clock.ElapsedMilliseconds;
                        continue;
                    }
                    if (clock.ElapsedMilliseconds - observedAt < 180) continue;
                    var frame = ReadNewPng(path, pressedAt, expected);
                    if (frame == null) continue;
                    bool accepted = false;
                    try
                    {
                        var finalPaths = NewScreenshotPaths(directory, existing, cancellation);
                        accepted = clock.ElapsedMilliseconds < timeoutMilliseconds && finalPaths != null && finalPaths.Count == 1 &&
                            finalPaths.Contains(path) && !cancellation.IsCancellationRequested && canCapture();
                        return accepted ? frame : null;
                    }
                    finally { if (!accepted) frame.Dispose(); }
                }
                cancellation.WaitHandle.WaitOne(40);
            }
            noNewImage = observedPath == null && !cancellation.IsCancellationRequested && canCapture();
            return null;
        }

        internal static Bitmap ReadNewPng(string path, DateTime pressedAt, Size expected)
        {
            try
            {
                if (!IsOrdinaryFile(path)) return null;
                using (var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read))
                {
                    var now = DateTime.UtcNow.AddMilliseconds(100);
                    var creation = File.GetCreationTimeUtc(path);
                    var written = File.GetLastWriteTimeUtc(path);
                    if (creation < pressedAt || creation > now || written < pressedAt || written > now ||
                        stream.Length < 45 || stream.Length > PngLimit) return null;
                    using (var binary = new BinaryReader(stream))
                    {
                        var header = binary.ReadBytes(24);
                        if (header.Length != 24) return null;
                        for (int i = 0; i < PngSignature.Length; i++)
                            if (header[i] != PngSignature[i]) return null;
                        if (ReadBigEndian(header, 8) != 13 || header[12] != 'I' || header[13] != 'H' ||
                            header[14] != 'D' || header[15] != 'R' || ReadBigEndian(header, 16) != expected.Width ||
                            ReadBigEndian(header, 20) != expected.Height) return null;
                        stream.Position = stream.Length - PngEnd.Length;
                        foreach (byte value in PngEnd)
                            if (binary.ReadByte() != value) return null;
                        stream.Position = 0;
                        using (var decoded = Image.FromStream(stream, false, true))
                            return decoded.Size == expected ? new Bitmap(decoded) : null;
                    }
                }
            }
            catch (IOException) { return null; }
            catch (ArgumentException) { return null; }
            catch (ExternalException) { return null; }
            catch (OutOfMemoryException) { return null; }
        }

        private static int ReadBigEndian(byte[] input, int index)
        {
            return input[index] << 24 | input[index + 1] << 16 | input[index + 2] << 8 | input[index + 3];
        }

        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        private static extern int GetClassName(IntPtr window, StringBuilder name, int size);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        private static extern int GetWindowText(IntPtr window, StringBuilder text, int size);
        [DllImport("user32.dll")]
        private static extern short GetAsyncKeyState(int virtualKey);
        [DllImport("user32.dll")]
        private static extern uint GetWindowThreadProcessId(IntPtr window, out uint process);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        private static extern uint MapVirtualKey(uint code, uint mapType);
        [DllImport("user32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool PostMessage(IntPtr window, uint message, UIntPtr wParam, IntPtr lParam);
        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern SafeFileHandle OpenProcess(uint access, bool inheritHandle, uint process);
        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool QueryFullProcessImageName(SafeFileHandle process, uint flags, StringBuilder path, ref int size);
        [DllImport("kernel32.dll", SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool GetProcessTimes(SafeFileHandle process, out NativeFileTime creation, out NativeFileTime exit,
                                                   out NativeFileTime kernel, out NativeFileTime user);
        [DllImport("rstrtmgr.dll", CharSet = CharSet.Unicode, ExactSpelling = true)]
        private static extern int RmStartSession(out uint session, uint flags, StringBuilder key);
        [DllImport("rstrtmgr.dll", CharSet = CharSet.Unicode, ExactSpelling = true)]
        private static extern int RmRegisterResources(uint session, uint fileCount,
            [MarshalAs(UnmanagedType.LPArray, ArraySubType = UnmanagedType.LPWStr)] string[] files,
            uint processCount, IntPtr processes, uint serviceCount, IntPtr services);
        [DllImport("rstrtmgr.dll", ExactSpelling = true)]
        private static extern int RmGetList(uint session, out uint required, ref uint count,
                                            [In, Out] RestartProcess[] processes, out uint reasons);
        [DllImport("rstrtmgr.dll", ExactSpelling = true)]
        private static extern int RmEndSession(uint session);
    }
}
