using System;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Security;
using System.Windows.Forms;

namespace ScreenText
{
    internal sealed class SelectionHotkey
    {
        internal const int MessageId = 0x0312;
        internal const Keys DefaultKey = Keys.F8;
        private const uint ControlModifier = 0x0002;
        private const uint NoRepeat = 0x4000;
        private const int AccessDenied = 5;
        private const int AlreadyRegistered = 1409;
        private readonly string path;
        private readonly string fallbackPath;
        private IntPtr window;
        private int registrationId;
        private Keys key;

        internal SelectionHotkey(string settingsPath = null, string fallbackSettingsPath = null)
        {
            if (settingsPath != null)
            {
                path = settingsPath;
                fallbackPath = fallbackSettingsPath;
                return;
            }
            path = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "settings", "selection-hotkey.txt");
            string profile = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            if (!String.IsNullOrEmpty(profile))
                fallbackPath = Path.Combine(profile, "屏幕译成中文", "selection-hotkey.txt");
        }

        internal string Display { get { return registrationId == 0 ? "" : Format(key); } }

        internal void Attach(IntPtr handle)
        {
            if (window == handle)
                return;
            Detach();
            window = handle;
            var requested = Load();
            if (RegisterHotKey(window, 1, ControlModifier | NoRepeat, (uint)requested))
            {
                registrationId = 1;
                key = requested;
            }
        }

        internal void Detach()
        {
            if (registrationId != 0)
                UnregisterHotKey(window, registrationId);
            registrationId = 0;
            window = IntPtr.Zero;
            key = Keys.None;
        }

        internal bool Matches(Message message)
        {
            if (message.Msg != MessageId || registrationId == 0 || message.WParam.ToInt32() != registrationId)
                return false;
            uint details = unchecked((uint)message.LParam.ToInt64());
            return (details & 0x000F) == ControlModifier && (details >> 16) == (uint)key;
        }

        internal string Change(Keys requested)
        {
            if (!IsSupported(requested))
                return requested == Keys.F12 ? "F12 为系统保留，请换一个键" : "请换一个可用的键";
            if (window == IntPtr.Zero)
                return "暂时无法设置，请重试";
            if (registrationId != 0 && requested == key)
                return null;

            // Keep the existing global shortcut until Windows and the settings file both accept the new one.
            int nextId = registrationId == 1 ? 2 : 1;
            if (!RegisterHotKey(window, nextId, ControlModifier | NoRepeat, (uint)requested))
            {
                int error = Marshal.GetLastWin32Error();
                if (error == AccessDenied)
                    return "当前环境无法注册全局快捷键";
                if (error == AlreadyRegistered)
                    return Format(requested) + " 已被占用";
                return Format(requested) + " 注册失败，请换一个键";
            }
            if (!Save(requested))
            {
                UnregisterHotKey(window, nextId);
                return "无法写入快捷键设置";
            }
            if (registrationId != 0)
                UnregisterHotKey(window, registrationId);
            registrationId = nextId;
            key = requested;
            return null;
        }

        private Keys Load()
        {
            Keys primary, fallback;
            DateTime primaryTime, fallbackTime;
            bool hasPrimary = TryLoad(path, out primary, out primaryTime);
            // A fallback saved while the portable folder was read-only may be newer.
            if (TryLoad(fallbackPath, out fallback, out fallbackTime) && (!hasPrimary || fallbackTime > primaryTime))
                return fallback;
            return hasPrimary ? primary : DefaultKey;
        }

        private static bool TryLoad(string path, out Keys key, out DateTime writtenAt)
        {
            key = Keys.None;
            writtenAt = DateTime.MinValue;
            if (String.IsNullOrEmpty(path))
                return false;
            try
            {
                int value;
                if (int.TryParse(File.ReadAllText(path), NumberStyles.None, CultureInfo.InvariantCulture, out value) &&
                    IsSupported((Keys)value))
                {
                    writtenAt = File.GetLastWriteTimeUtc(path);
                    key = (Keys)value;
                    return true;
                }
            }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
            catch (SecurityException) { }
            return false;
        }

        private bool Save(Keys value)
        {
            return TrySave(path, value) || TrySave(fallbackPath, value);
        }

        private static bool TrySave(string path, Keys value)
        {
            if (String.IsNullOrEmpty(path))
                return false;
            string directory = Path.GetDirectoryName(path);
            string temporary = Path.Combine(directory, ".shortcut-" + Guid.NewGuid().ToString("N") + ".tmp");
            try
            {
                Directory.CreateDirectory(directory);
                File.WriteAllText(temporary, ((int)value).ToString(CultureInfo.InvariantCulture));
                if (File.Exists(path))
                    File.Replace(temporary, path, null);
                else
                    File.Move(temporary, path);
                return true;
            }
            catch (IOException) { return false; }
            catch (UnauthorizedAccessException) { return false; }
            catch (SecurityException) { return false; }
            finally
            {
                try { File.Delete(temporary); }
                catch (IOException) { }
                catch (UnauthorizedAccessException) { }
                catch (SecurityException) { }
            }
        }

        private static bool IsSupported(Keys value)
        {
            return (value >= Keys.A && value <= Keys.Z) ||
                   (value >= Keys.D0 && value <= Keys.D9) ||
                   (value >= Keys.F1 && value <= Keys.F24 && value != Keys.F12) ||
                   (value >= Keys.NumPad0 && value <= Keys.Divide) ||
                   (value >= Keys.PageUp && value <= Keys.Down) ||
                   (value >= Keys.Oem1 && value <= Keys.Oem3) ||
                   (value >= Keys.Oem4 && value <= Keys.Oem8) || value == Keys.OemBackslash ||
                   value == Keys.Back || value == Keys.Tab || value == Keys.Enter ||
                   value == Keys.Space || value == Keys.Insert || value == Keys.Delete;
        }

        private static string Format(Keys value)
        {
            string name;
            if (value >= Keys.D0 && value <= Keys.D9)
                name = ((int)value - (int)Keys.D0).ToString(CultureInfo.InvariantCulture);
            else if ((value >= Keys.Oem1 && value <= Keys.Oem3) ||
                     (value >= Keys.Oem4 && value <= Keys.Oem8) || value == Keys.OemBackslash)
            {
                uint glyph = MapVirtualKey((uint)value, 2);
                name = glyph >= 32 && glyph <= char.MaxValue ? ((char)glyph).ToString() : value.ToString();
            }
            else
                name = value.ToString();
            return "Ctrl+" + name;
        }

        [DllImport("user32.dll", SetLastError = true)]
        private static extern bool RegisterHotKey(IntPtr window, int id, uint modifiers, uint key);

        [DllImport("user32.dll")]
        private static extern bool UnregisterHotKey(IntPtr window, int id);

        [DllImport("user32.dll", EntryPoint = "MapVirtualKeyW")]
        private static extern uint MapVirtualKey(uint key, uint mapType);
    }
}
