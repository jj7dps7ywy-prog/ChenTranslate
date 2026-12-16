using System;
using System.Collections.Generic;
using System.IO;
using System.Security;
using System.Security.Cryptography;

namespace ScreenText
{
    internal sealed class QualityModelComponent
    {
        internal const string FileName = "Index-Translate-9B.Q3_K_M.gguf";
        private const long ByteLength = 4737609152;
        private const string ExpectedHash = "7144b4aeb76febd2d6295bbade0f8fa5eb047bb20c11f94bc03ad5fa9a5071c0";
        private const int BufferSize = 1024 * 1024;
        private readonly string root, installedDirectory;
        internal readonly string InstalledPath, MediaPath;

        internal QualityModelComponent(string applicationRoot)
        {
            var application = new DirectoryInfo(applicationRoot);
            root = application.FullName;
            installedDirectory = Path.Combine(root, "models", "offline-tiers", "sealed");
            InstalledPath = Path.Combine(installedDirectory, FileName);
            if (application.Parent != null)
                MediaPath = Path.Combine(application.Parent.FullName, "OfflineComponents", FileName);
        }

        internal bool IsInstalled { get { return CheckInstalled(false); } }
        internal bool IsUsable { get { return CheckInstalled(true); } }

        private bool CheckInstalled(bool requireFullLength)
        {
            try
            {
                ValidateLocalDirectory();
                var attributes = CheckPath(InstalledPath);
                return attributes.HasValue && (attributes.Value & FileAttributes.Directory) == 0 &&
                       (!requireFullLength || new FileInfo(InstalledPath).Length == ByteLength);
            }
            catch (IOException) { return false; }
            catch (UnauthorizedAccessException) { return false; }
            catch (SecurityException) { return false; }
        }

        internal void Install(string source, Func<bool> rememberFast)
        {
            if (!string.Equals(Path.GetFileName(source), FileName, StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("请选择离线介质中的 " + FileName + "。");

            using (LockDirectory())
            {
                if (File.Exists(InstalledPath)) throw new IOException("9B 扩展已安装。");
                string temporary = InstalledPath + ".installing";
                try
                {
                    File.Delete(temporary);
                    CopyAndVerify(source, temporary);
                    if (!rememberFast()) throw new IOException("无法保存挡位设置，请检查设置目录的写入权限。");
                    File.Move(temporary, InstalledPath);
                }
                finally
                {
                    try { File.Delete(temporary); }
                    catch (IOException) { }
                    catch (UnauthorizedAccessException) { }
                    catch (SecurityException) { }
                }
            }
        }

        internal void Remove()
        {
            ValidateLocalDirectory();
            if (!Directory.Exists(installedDirectory)) return;
            using (LockDirectory()) File.Delete(InstalledPath);
        }

        private void ValidateLocalDirectory()
        {
            string volume = Path.GetPathRoot(root);
            if (volume.Length != 3 || volume[1] != ':' || new DriveInfo(volume).DriveType == DriveType.Network)
                throw new IOException("9B 扩展只支持本机磁盘或可移动介质上的应用目录。");

            var directories = new Stack<string>();
            for (var directory = new DirectoryInfo(installedDirectory); directory.Parent != null;
                 directory = directory.Parent)
                directories.Push(directory.FullName);
            foreach (var directory in directories) CheckPath(directory);
        }

        private static FileAttributes? CheckPath(string path)
        {
            try
            {
                var attributes = File.GetAttributes(path);
                if ((attributes & FileAttributes.ReparsePoint) != 0)
                    throw new IOException("9B 扩展的安装位置含有链接，请使用实际的应用目录。");
                return attributes;
            }
            catch (FileNotFoundException) { return null; }
            catch (DirectoryNotFoundException) { return null; }
        }

        private FileStream LockDirectory()
        {
            ValidateLocalDirectory();
            string lockPath = InstalledPath + ".lock";
            CheckPath(InstalledPath);
            CheckPath(InstalledPath + ".installing");
            CheckPath(lockPath);
            Directory.CreateDirectory(installedDirectory);
            return new FileStream(lockPath, FileMode.OpenOrCreate, FileAccess.Write, FileShare.None, 1,
                                  FileOptions.DeleteOnClose);
        }

        private static void CopyAndVerify(string source, string target)
        {
            using (var input = new FileStream(source, FileMode.Open, FileAccess.Read, FileShare.Read, BufferSize,
                                              FileOptions.SequentialScan))
            using (var hash = SHA256.Create())
            {
                if (input.Length != ByteLength)
                    throw new InvalidDataException("9B 安装文件大小不符，请检查离线介质。");
                using (var output = new FileStream(target, FileMode.CreateNew, FileAccess.Write, FileShare.None, BufferSize))
                using (var checkedOutput = new CryptoStream(output, hash, CryptoStreamMode.Write))
                {
                    input.CopyTo(checkedOutput, BufferSize);
                    checkedOutput.FlushFinalBlock();
                    output.Flush(true);
                }
                string actualHash = BitConverter.ToString(hash.Hash).Replace("-", "");
                if (!string.Equals(actualHash, ExpectedHash, StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException("9B 安装文件校验失败，请检查离线介质。");
            }
        }
    }
}
