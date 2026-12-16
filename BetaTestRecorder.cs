using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Management;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security;
using System.Text;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using Microsoft.Win32;
using Microsoft.Win32.SafeHandles;

namespace ScreenText
{
    internal sealed class BetaTestRecorder : IDisposable
    {
        private const int SampleIntervalMilliseconds = 500;
        private readonly object gate = new object();
        private readonly JavaScriptSerializer json = new JavaScriptSerializer();
        private readonly long startedAt = Stopwatch.GetTimestamp();
        private readonly long appAgeAtStart;
        private FileStream journal;
        private long nextRequest;
        private bool writeFailed;

        internal readonly string JournalPath;
        internal readonly string SessionId = Guid.NewGuid().ToString("N");
        internal bool IsActive { get { lock (gate) return journal != null; } }
        internal bool WriteFailed { get { lock (gate) return writeFailed; } }

        internal static string LocalDirectory()
        {
            string local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData,
                Environment.SpecialFolderOption.DoNotVerify);
            return string.IsNullOrEmpty(local) ? null : Path.Combine(local, "ChenTranslate", "beta-test-records");
        }

        internal BetaTestRecorder(string directory)
        {
            if (string.IsNullOrEmpty(directory)) throw new IOException("无法打开本机测试记录目录。");
            Directory.CreateDirectory(directory);
            var utc = DateTime.UtcNow;
            JournalPath = Path.Combine(directory, "test-" + utc.ToString("yyyyMMdd-HHmmss-fff", CultureInfo.InvariantCulture) +
                "-" + SessionId + ".jsonl");
            journal = new FileStream(JournalPath, FileMode.CreateNew, FileAccess.Write, FileShare.Read);
            var assembly = typeof(BetaTestRecorder).Assembly;
            var version = (AssemblyInformationalVersionAttribute)Attribute.GetCustomAttribute(assembly,
                typeof(AssemblyInformationalVersionAttribute));
            DateTime appStarted;
            using (var app = Process.GetCurrentProcess()) appStarted = app.StartTime.ToUniversalTime();
            appAgeAtStart = Math.Max(0, (long)(utc - appStarted).TotalMilliseconds);
            if (!Append("session_started", new
            {
                schema = 1,
                session_id = SessionId,
                started_at_utc = utc.ToString("o"),
                app_started_at_utc = appStarted.ToString("o"),
                app_version = assembly.GetName().Version.ToString(),
                build = version == null ? null : version.InformationalVersion,
                windows_version = Environment.OSVersion.Version.ToString(),
                x64 = Environment.Is64BitOperatingSystem,
                cpu = ReadCpuName(),
                logical_processors = Environment.ProcessorCount,
                ram_bytes = PhysicalMemory(),
                sample_interval_ms = SampleIntervalMilliseconds
            }))
                throw new IOException("无法写入测试记录，请检查可用空间和目录权限。");
            Task.Run(() => Append("graphics_adapters", ReadGraphicsAdapters()));
            Task.Run((Func<Task>)SampleResourcesAsync);
        }

        internal long BeginRequest(string mode, long requestStarted, string trigger)
        {
            if (requestStarted < startedAt || !IsActive) return 0;
            long request = System.Threading.Interlocked.Increment(ref nextRequest);
            return Append("request_started", new { request, mode, trigger, started_after_ms = SinceStart(requestStarted) })
                ? request : 0;
        }

        internal bool Mark(long request, string original, string translation)
        {
            return Append("result_marked", new { request, ocr_original = original, translation });
        }

        internal long SinceStart(long timestamp)
        {
            return MillisecondsBetween(startedAt, timestamp);
        }

        internal long SinceAppStart(long timestamp) { return appAgeAtStart + SinceStart(timestamp); }

        internal static long MillisecondsBetween(long start, long end)
        {
            return Math.Max(0, (end - start) * 1000 / Stopwatch.Frequency);
        }

        internal bool Append(string type, object data)
        {
            lock (gate)
            {
                if (journal == null) return false;
                try
                {
                    var row = new { type, elapsed_ms = SinceStart(Stopwatch.GetTimestamp()), data };
                    var bytes = Encoding.UTF8.GetBytes(json.Serialize(row) + "\n");
                    journal.Write(bytes, 0, bytes.Length);
                    journal.Flush();
                    return true;
                }
                catch (Exception error)
                {
                    if (!IsFileError(error) && !(error is InvalidOperationException)) throw;
                    writeFailed = true;
                    CloseJournal();
                    return false;
                }
            }
        }

        internal void Stop(string reason)
        {
            lock (gate)
            {
                Append("session_ended", new { reason, ended_at_utc = DateTime.UtcNow.ToString("o") });
                CloseJournal();
            }
        }

        private void CloseJournal()
        {
            if (journal == null) return;
            var stream = journal;
            journal = null;
            try { stream.Dispose(); }
            catch (IOException) { writeFailed = true; }
        }

        public void Dispose() { Stop("application_closed"); }

        internal static bool IsFileError(Exception error)
        {
            return error is IOException || error is UnauthorizedAccessException || error is SecurityException;
        }

        private async Task SampleResourcesAsync()
        {
            using (var resources = new BetaResourceSampler())
            {
                long? peakWorkingSet = null, peakDedicated = null, peakShared = null;
                bool written = false;
                while (IsActive)
                {
                    long? workingSet, dedicated, shared;
                    resources.Sample(out workingSet, out dedicated, out shared);
                    if (!written || (workingSet.HasValue && (!peakWorkingSet.HasValue || workingSet > peakWorkingSet)) ||
                        (dedicated.HasValue && (!peakDedicated.HasValue || dedicated > peakDedicated)) ||
                        (shared.HasValue && (!peakShared.HasValue || shared > peakShared)))
                    {
                        if (workingSet.HasValue) peakWorkingSet = Math.Max(peakWorkingSet ?? 0, workingSet.Value);
                        if (dedicated.HasValue) peakDedicated = Math.Max(peakDedicated ?? 0, dedicated.Value);
                        if (shared.HasValue) peakShared = Math.Max(peakShared ?? 0, shared.Value);
                        Append("resource_peaks", new { working_set_peak_bytes = peakWorkingSet,
                            dedicated_gpu_peak_bytes = peakDedicated, shared_gpu_peak_bytes = peakShared });
                        written = true;
                    }
                    await Task.Delay(SampleIntervalMilliseconds).ConfigureAwait(false);
                }
            }
        }

        internal static string[] RecoverableJournals(string directory)
        {
            if (!Directory.Exists(directory)) return new string[0];
            var paths = new List<string>();
            try
            {
                foreach (var path in Directory.GetFiles(directory, "test-*.jsonl"))
                {
                    try
                    {
                        using (var stream = File.Open(path, FileMode.Open, FileAccess.Read, FileShare.Read))
                            if (stream.Length != 0) paths.Add(path);
                    }
                    catch (Exception error) { if (!IsFileError(error)) throw; }
                }
            }
            catch (Exception error) { if (!IsFileError(error)) throw; }
            paths.Sort(StringComparer.Ordinal);
            return paths.ToArray();
        }

        internal static bool Export(string outputPath, string[] paths)
        {
            string output = Path.GetFullPath(outputPath);
            string temporary = Path.Combine(Path.GetDirectoryName(output), ".chen-test-" + Guid.NewGuid().ToString("N") + ".tmp");
            try
            {
                using (var stream = new FileStream(temporary, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                using (var zip = new ZipArchive(stream, ZipArchiveMode.Create))
                {
                    foreach (var path in paths)
                    {
                        if (string.Equals(output, Path.GetFullPath(path), StringComparison.OrdinalIgnoreCase))
                            throw new IOException("Output is the test journal.");
                        using (var input = File.Open(path, FileMode.Open, FileAccess.Read, FileShare.Read))
                        using (var entry = zip.CreateEntry(Path.GetFileName(path)).Open())
                            CopyCompleteLines(input, entry);
                    }
                }
                if (File.Exists(output)) File.Replace(temporary, output, null);
                else File.Move(temporary, output);
            }
            finally { TryDelete(temporary); }
            bool cleared = true;
            foreach (var path in paths) cleared &= TryDelete(path);
            return cleared;
        }

        private static void CopyCompleteLines(FileStream input, Stream output)
        {
            // A process killed between writes can leave an incomplete final line.
            var buffer = new byte[8192];
            long remaining = input.Length;
            while (remaining > 0)
            {
                int count = (int)Math.Min(remaining, buffer.Length);
                input.Position = remaining - count;
                count = input.Read(buffer, 0, count);
                int end = Array.LastIndexOf(buffer, (byte)'\n', count - 1, count);
                remaining = input.Position - count + end + 1;
                if (end >= 0) break;
            }
            input.Position = 0;
            while (remaining > 0)
            {
                int count = input.Read(buffer, 0, (int)Math.Min(remaining, buffer.Length));
                if (count == 0) break;
                output.Write(buffer, 0, count);
                remaining -= count;
            }
        }

        private static bool TryDelete(string path)
        {
            try { File.Delete(path); return true; }
            catch (Exception error) { if (!IsFileError(error)) throw; return false; }
        }

        private static string ReadCpuName()
        {
            try
            {
                using (var key = Registry.LocalMachine.OpenSubKey(@"HARDWARE\DESCRIPTION\System\CentralProcessor\0"))
                    return key == null ? null : Convert.ToString(key.GetValue("ProcessorNameString")).Trim();
            }
            catch (Exception error) { if (!IsFileError(error)) throw; return null; }
        }

        private static object ReadGraphicsAdapters()
        {
            try
            {
                var adapters = new List<object>();
                using (var query = new ManagementObjectSearcher("root\\CIMV2", "SELECT Name, DriverVersion FROM Win32_VideoController",
                    new EnumerationOptions { ReturnImmediately = true, Rewindable = false, Timeout = TimeSpan.FromSeconds(2) }))
                using (var results = query.Get())
                {
                    foreach (ManagementObject device in results)
                    using (device)
                        adapters.Add(new { name = device["Name"] as string, driver_version = device["DriverVersion"] as string });
                }
                return new { adapters, available = true };
            }
            catch (Exception error)
            {
                if (!(error is ManagementException || error is COMException) && !IsFileError(error)) throw;
                return new { available = false };
            }
        }

        private static ulong? PhysicalMemory()
        {
            var status = new MemoryStatus { Size = (uint)Marshal.SizeOf(typeof(MemoryStatus)) };
            return GlobalMemoryStatusEx(ref status) ? (ulong?)status.TotalPhysical : null;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct MemoryStatus
        {
            internal uint Size, Load;
            internal ulong TotalPhysical, AvailablePhysical, TotalPageFile, AvailablePageFile;
            internal ulong TotalVirtual, AvailableVirtual, AvailableExtendedVirtual;
        }

        [DllImport("kernel32.dll")]
        private static extern bool GlobalMemoryStatusEx(ref MemoryStatus status);
    }

    // Use the same process-tree and per-process WDDM measurements as the background performance harness.
    internal sealed class BetaResourceSampler : IDisposable
    {
        private readonly int root;
        private readonly IntPtr query, dedicatedCounter, sharedCounter;
        private const uint MoreData = 0x800007D2;

        internal BetaResourceSampler()
        {
            using (var process = Process.GetCurrentProcess()) root = process.Id;
            if (PdhOpenQueryW(null, UIntPtr.Zero, out query) == 0)
            {
                PdhAddEnglishCounterW(query, @"\GPU Process Memory(*)\Dedicated Usage", UIntPtr.Zero, out dedicatedCounter);
                PdhAddEnglishCounterW(query, @"\GPU Process Memory(*)\Shared Usage", UIntPtr.Zero, out sharedCounter);
            }
        }

        public void Dispose() { if (query != IntPtr.Zero) PdhCloseQuery(query); }

        internal void Sample(out long? workingSet, out long? dedicated, out long? shared)
        {
            var ids = ProcessTree();
            workingSet = dedicated = shared = null;
            if (ids == null) return;
            var size = (uint)Marshal.SizeOf(typeof(ProcessMemory));
            long sum = 0;
            foreach (int pid in ids)
            {
                using (var process = OpenProcess(0x1000, false, pid))
                {
                    ProcessMemory memory;
                    if (process.IsInvalid || !K32GetProcessMemoryInfo(process, out memory, size)) return;
                    sum += (long)memory.WorkingSet.ToUInt64();
                }
            }
            workingSet = sum;
            if (query != IntPtr.Zero && PdhCollectQueryData(query) == 0)
            {
                dedicated = GpuUsage(ids, dedicatedCounter);
                shared = GpuUsage(ids, sharedCounter);
            }
        }

        private HashSet<int> ProcessTree()
        {
            var children = new Dictionary<int, List<int>>();
            using (var snapshot = CreateToolhelp32Snapshot(2, 0))
            {
                if (snapshot.IsInvalid) return null;
                var entry = new ProcessEntry { Size = (uint)Marshal.SizeOf(typeof(ProcessEntry)) };
                if (!Process32FirstW(snapshot, ref entry)) return null;
                do
                {
                    List<int> siblings;
                    if (!children.TryGetValue(entry.ParentId, out siblings))
                        children.Add(entry.ParentId, siblings = new List<int>());
                    siblings.Add(entry.Id);
                } while (Process32NextW(snapshot, ref entry));
            }
            var ids = new HashSet<int> { root };
            var pending = new Queue<int>();
            pending.Enqueue(root);
            while (pending.Count != 0)
            {
                List<int> descendants;
                if (!children.TryGetValue(pending.Dequeue(), out descendants)) continue;
                foreach (int child in descendants)
                    if (ids.Add(child)) pending.Enqueue(child);
            }
            return ids;
        }

        private static long? GpuUsage(HashSet<int> ids, IntPtr counter)
        {
            if (counter == IntPtr.Zero) return null;
            uint size = 0, count;
            if (PdhGetFormattedCounterArrayW(counter, 0x400, ref size, out count, IntPtr.Zero) != MoreData || size == 0)
                return null;
            var buffer = Marshal.AllocHGlobal(checked((int)size));
            try
            {
                if (PdhGetFormattedCounterArrayW(counter, 0x400, ref size, out count, buffer) != 0)
                    return null;
                long total = 0;
                int stride = Marshal.SizeOf(typeof(CounterItem));
                for (int index = 0; index < count; index++)
                {
                    var item = (CounterItem)Marshal.PtrToStructure(IntPtr.Add(buffer, index * stride), typeof(CounterItem));
                    string name = Marshal.PtrToStringUni(item.Name);
                    if (name == null || !name.StartsWith("pid_", StringComparison.Ordinal)) continue;
                    int end = name.IndexOf('_', 4), pid;
                    if (end < 0 || !int.TryParse(name.Substring(4, end - 4), out pid) || !ids.Contains(pid)) continue;
                    if (item.Status > 1 || item.Value < 0) return null;
                    total += item.Value;
                }
                return total;
            }
            finally { Marshal.FreeHGlobal(buffer); }
        }

        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        private struct ProcessEntry
        {
            internal uint Size, Usage;
            internal int Id;
            internal UIntPtr DefaultHeap;
            internal uint Module, Threads;
            internal int ParentId, Priority;
            internal uint Flags;
            [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 260)]
            internal string Executable;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct ProcessMemory
        {
            internal uint Size, PageFaults;
            internal UIntPtr PeakWorkingSet, WorkingSet, QuotaPeakPagedPool, QuotaPagedPool;
            internal UIntPtr QuotaPeakNonPagedPool, QuotaNonPagedPool, Pagefile, PeakPagefile;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct CounterItem
        {
            internal IntPtr Name;
            internal uint Status;
            internal long Value;
        }

        [DllImport("kernel32.dll")]
        private static extern SafeFileHandle CreateToolhelp32Snapshot(uint flags, uint id);
        [DllImport("kernel32.dll", ExactSpelling = true)]
        private static extern bool Process32FirstW(SafeFileHandle snapshot, ref ProcessEntry entry);
        [DllImport("kernel32.dll", ExactSpelling = true)]
        private static extern bool Process32NextW(SafeFileHandle snapshot, ref ProcessEntry entry);
        [DllImport("kernel32.dll")]
        private static extern SafeFileHandle OpenProcess(uint access, bool inheritHandle, int id);
        [DllImport("kernel32.dll")]
        private static extern bool K32GetProcessMemoryInfo(SafeFileHandle process, out ProcessMemory counters, uint size);
        [DllImport("pdh.dll", ExactSpelling = true, CharSet = CharSet.Unicode)]
        private static extern uint PdhOpenQueryW(string source, UIntPtr userData, out IntPtr query);
        [DllImport("pdh.dll", ExactSpelling = true, CharSet = CharSet.Unicode)]
        private static extern uint PdhAddEnglishCounterW(IntPtr query, string path, UIntPtr userData, out IntPtr counter);
        [DllImport("pdh.dll")]
        private static extern uint PdhCollectQueryData(IntPtr query);
        [DllImport("pdh.dll", ExactSpelling = true)]
        private static extern uint PdhGetFormattedCounterArrayW(IntPtr counter, uint format, ref uint size, out uint count, IntPtr buffer);
        [DllImport("pdh.dll")]
        private static extern uint PdhCloseQuery(IntPtr query);
    }
}
