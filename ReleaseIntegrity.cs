using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading.Tasks;

namespace ScreenText
{
    internal static class ReleaseIntegrity
    {
        private static readonly object Gate = new object();
        // Keep verified streams read-shared until this process exits. An in-place edit
        // or replacement must not invalidate a previously verified worker or model.
        private static List<FileStream> verifiedFiles;

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern bool SetDllDirectory(string directory);

        internal static void RemoveCurrentDirectoryFromDllSearch()
        {
            SetDllDirectory(string.Empty);
        }

        // Run after the dock has opened. Worker startup also calls Verify under the same lock.
        internal static void WarmAsync(string folder)
        {
            Task.Run(() => Verify(folder)).ContinueWith(t => { var failure = t.Exception; },
                TaskContinuationOptions.OnlyOnFaulted);
        }

        internal static void Verify(string folder)
        {
            lock (Gate)
            {
                if (verifiedFiles != null) return;
                var streams = new List<FileStream>();
                try
                {
                    using (var manifest = Assembly.GetExecutingAssembly().GetManifestResourceStream("ChenTranslate.critical.sha256"))
                    {
                        if (manifest == null) throw new InvalidDataException("Missing embedded integrity list.");
                        using (var lines = new StreamReader(manifest, Encoding.UTF8))
                        using (var sha = new SHA256Cng())
                        {
                            byte[] block = new byte[256 * 1024];
                            string line;
                            while ((line = lines.ReadLine()) != null)
                            {
                                if (line.Length < 67 || line.Substring(64, 2) != "  ")
                                    throw new InvalidDataException("Invalid embedded integrity list.");
                                string name = line.Substring(66);
                                string path = Path.Combine(folder, name.Replace('/', Path.DirectorySeparatorChar));
                                var file = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read,
                                    64 * 1024, FileOptions.SequentialScan);
                                streams.Add(file);
                                int count;
                                sha.Initialize();
                                while ((count = file.Read(block, 0, block.Length)) > 0)
                                    sha.TransformBlock(block, 0, count, null, 0);
                                sha.TransformFinalBlock(block, 0, 0);
                                if (!string.Equals(BitConverter.ToString(sha.Hash).Replace("-", ""),
                                        line.Substring(0, 64), StringComparison.OrdinalIgnoreCase))
                                    throw new InvalidDataException("Checksum mismatch: " + name);
                            }
                        }
                    }
                    if (streams.Count == 0) throw new InvalidDataException("Empty embedded integrity list.");
                    verifiedFiles = streams;
                }
                finally
                {
                    if (verifiedFiles == null) foreach (var file in streams) file.Dispose();
                }
            }
        }
    }
}
