using System;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Drawing.Text;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace ScreenText
{
    internal enum TranslationTier { Fast, Quality }

    internal sealed class DockSettingsMenu : Form, IMessageFilter
    {
        private const double MotionSeconds = .50;
        private const int ShortcutItem = 0, ExpandItem = 1, HideItem = 2, ExitItem = 3, ScopeItem = 4, TierItem = 5;
        private const string ShortcutPrompt = "请按键以实现调换";
        private const string ShortcutRecordingPrompt = "按一个按键即可";
        private const string QualityGameWarning = "不建议与大型游戏同开";
        private const string QualityEnablePrompt = "是否启用9B质量挡位翻译模型";
        private const string QualityInstallPrompt = "从离线介质安装 9B";
        private const string QualityConfirmPrompt = "再次确认";
        private const string QualityEnabledMessage = "9B 已启用（实验）";
        private const string QualityEnableFailed = "解封失败，请检查模型和设置目录";
        private static readonly string[] Labels = { "圈选快捷键", "展开译文", "隐藏停靠栏", "退出屏幕翻译", "实时范围", "挡位选择" };
        private static readonly int[] AllItems = { ShortcutItem, ExpandItem, HideItem, ExitItem };
        private static readonly int[] BasicItems = { ShortcutItem, HideItem, ExitItem };
        private static readonly int[] ScopedItems = { ShortcutItem, ScopeItem, ExpandItem, HideItem, ExitItem };
        private static readonly int[] BasicScopedItems = { ShortcutItem, ScopeItem, HideItem, ExitItem };
        private static readonly Color Ink = Color.FromArgb(243, 248, 252);
        private static readonly StringFormat LabelFormat = new StringFormat(StringFormat.GenericTypographic)
        {
            LineAlignment = StringAlignment.Center,
            Trimming = StringTrimming.EllipsisCharacter,
            FormatFlags = StringFormatFlags.NoWrap
        };
        private static readonly StringFormat RightLabelFormat = new StringFormat(LabelFormat)
        {
            Alignment = StringAlignment.Far,
            FormatFlags = StringFormatFlags.LineLimit
        };
        private static readonly StringFormat TierLabelFormat = new StringFormat(LabelFormat)
        {
            Alignment = StringAlignment.Center
        };
        private static readonly StringFormat QualityDetailsFormat = new StringFormat(LabelFormat)
        {
            FormatFlags = StringFormatFlags.LineLimit
        };

        private readonly Timer motion = new Timer { Interval = 16 };
        private readonly Timer qualityHoverTimer = new Timer { Interval = 40 };
        private readonly Stopwatch spring = new Stopwatch();
        private Rectangle toggleBounds, workingArea;
        private string shortcut, liveScope;
        private string recordingHint;
        private bool hoveringShortcut, excludeHintFromCapture;
        private bool tierChoicesOpen, tierChangeFailed;
        private bool qualityModelEnabled, qualityHovered, confirmQualityEnable;
        private bool hoveringQualityAction, pressedQualityAction, qualityEnableFailed;
        private long lastQualityPresence;
        private Point lastQualityPointer;
        private TranslationTier? activeTier, initialTier, pendingTier, focusedTier, hoveredTier, pressedTier;
        private TranslationSurface.DockLabel shortcutHint;
        private QualityDetailsFlyout qualityFlyout;
        private int dpi = 96;
        private int[] items = BasicItems;
        private int selectedItem, pressedItem = -1;
        private float centerY, fromY, velocity, fromVelocity, travelStretch;
        private bool highContrast, useLayer = true, allowMotion, dismissing, opening, filtering;
        private Bitmap frame;
        private Font labelFont, detailFont;

        internal event EventHandler ExpandRequested;
        internal event EventHandler HideRequested;
        internal event EventHandler ExitRequested;
        internal event EventHandler Dismissed;
        internal event EventHandler QualityModelEnableRequested;
        internal Func<Keys, string> ChangeShortcut { get; set; }
        internal Func<string> ReadShortcut { get; set; }
        internal Func<string> ChangeLiveScope { get; set; }
        internal Func<TranslationTier, Task<bool>> ChangeTranslationTier { get; set; }
        internal TranslationTier? ActiveTier { get { return activeTier; } }
        internal bool QualityModelNeedsInstall { get; set; }
        internal bool QualityModelEnabled
        {
            get { return qualityModelEnabled; }
            set
            {
                if (qualityModelEnabled == value) return;
                qualityModelEnabled = value;
                confirmQualityEnable = pressedQualityAction = hoveringQualityAction = qualityEnableFailed = false;
                if (Visible)
                {
                    DrawFrame();
                    UpdateQualityDetails();
                    AccessibilityNotifyClients(AccessibleEvents.Reorder, Array.IndexOf(items, TierItem));
                    NotifySelection();
                }
            }
        }

        internal void IndicateQualityEnableFailure()
        {
            qualityEnableFailed = true;
            UpdateQualityDetails();
        }
        private TranslationTier? LoadingTier { get { return pendingTier ?? initialTier; } }
        private TranslationTier? FocusedTier { get { return focusedTier; } }
        internal bool IsRecordingShortcut { get { return recordingHint != null; } }

        internal DockSettingsMenu()
        {
            AccessibleName = "设置";
            AccessibleRole = AccessibleRole.MenuPopup;
            Text = "设置";
            FormBorderStyle = FormBorderStyle.None;
            StartPosition = FormStartPosition.Manual;
            AutoScaleMode = AutoScaleMode.None;
            ShowInTaskbar = false;
            TopMost = true;
            ImeMode = ImeMode.Disable;
            SetStyle(ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer |
                     ControlStyles.UserPaint, true);
            motion.Tick += (sender, args) =>
            {
                UpdateSpring();
                DrawFrame();
            };
            qualityHoverTimer.Tick += (sender, args) => TrackQualityPointer(Cursor.Position, Stopwatch.GetTimestamp());
        }

        protected override CreateParams CreateParams
        {
            get
            {
                var style = base.CreateParams;
                style.ExStyle |= 0x00000080; // WS_EX_TOOLWINDOW
                if (useLayer) style.ExStyle |= 0x00080000; // WS_EX_LAYERED
                return style;
            }
        }

        internal void ShowNear(Rectangle dock, Rectangle workArea, int screenDpi, string shortcutText,
                               bool canExpand, Rectangle settingsButton = default(Rectangle),
                               bool excludeFromCapture = false, string scope = null, TranslationTier? tier = null,
                               TranslationTier? loading = null)
        {
            if (Visible || workArea.Width < 1 || workArea.Height < 1)
                return;

            opening = true;
            try
            {
                highContrast = SystemInformation.HighContrast;
                allowMotion = !highContrast && TranslationSurface.EffectsEnabled && SystemInformation.IsMenuAnimationEnabled;
                SetLayered(!highContrast);
                SetFonts(Math.Max(96, screenDpi));
                SetShortcutLabel(shortcutText);
                recordingHint = null;
                toggleBounds = settingsButton;
                workingArea = workArea;
                excludeHintFromCapture = excludeFromCapture;
                initialTier = loading;
                ConfigureItems(canExpand, scope, tier);
                selectedItem = ShortcutItem;
                pressedItem = -1;
                Rectangle bounds = CalculateBounds(dock, workArea, dpi, canExpand, scope != null,
                                                   tier.HasValue || loading.HasValue);
                Bounds = bounds;
                if (!IsHandleCreated) CreateHandle();
                // Top-level WinForms may apply its tracking size during handle creation.
                Bounds = bounds;
                centerY = RowCenter(selectedItem);
                velocity = travelStretch = 0F;
                if (!DrawFrame())
                {
                    SetLayered(false);
                    Bounds = bounds;
                    DrawFrame();
                }

                Application.AddMessageFilter(this);
                filtering = true;
                Show();
                Activate();
                NotifySelection();
            }
            finally { opening = false; }
        }

        internal void Dismiss()
        {
            if (!Visible || dismissing)
                return;
            dismissing = true;
            try
            {
                StopTracking();
                Hide();
                recordingHint = null;
            }
            finally { dismissing = false; }
            var handler = Dismissed;
            if (handler != null) handler(this, EventArgs.Empty);
        }

        internal void SetInitialTier(TranslationTier? loading, TranslationTier? ready)
        {
            if (!initialTier.HasValue) return;
            initialTier = loading;
            if (!loading.HasValue && !ready.HasValue)
            {
                SetTierUnavailable();
                return;
            }
            activeTier = ready;
            if (Visible)
            {
                DrawFrame();
                AccessibilityNotifyClients(AccessibleEvents.ValueChange, Array.IndexOf(items, TierItem));
            }
        }

        internal void SetTierUnavailable()
        {
            Dismiss();
            activeTier = null;
        }

        internal static Rectangle CalculateBounds(Rectangle dock, Rectangle workArea, int dpi, bool canExpand,
                                                  bool showLiveScope = false, bool showTierChoice = false)
        {
            int width = Math.Min(Pixels(dpi, 224), workArea.Width);
            int extra = (showLiveScope ? 36 : 0) + (showTierChoice ? 36 : 0);
            int height = Math.Min(Pixels(dpi, (canExpand ? 158 : 122) + extra), workArea.Height);
            int gap = Pixels(dpi, 8);
            int left = dock.Right - width, top = dock.Top - height - gap;
            if (top < workArea.Top)
            {
                if (dock.Bottom + gap + height <= workArea.Bottom)
                    top = dock.Bottom + gap;
                else if (dock.Right + gap + width <= workArea.Right)
                {
                    left = dock.Right + gap;
                    top = dock.Top;
                }
                else if (dock.Left - gap - width >= workArea.Left)
                {
                    left = dock.Left - gap - width;
                    top = dock.Top;
                }
                else if (dock.Top - workArea.Top < workArea.Bottom - dock.Bottom)
                    top = dock.Bottom + gap;
            }
            return new Rectangle(Math.Max(workArea.Left, Math.Min(left, workArea.Right - width)),
                                 Math.Max(workArea.Top, Math.Min(top, workArea.Bottom - height)), width, height);
        }

        private void ConfigureItems(bool canExpand, string scope, TranslationTier? tier)
        {
            liveScope = scope;
            activeTier = tier;
            tierChoicesOpen = tierChangeFailed = false;
            hoveredTier = focusedTier = pressedTier = null;
            qualityHovered = false;
            UpdateQualityDetails();
            var entries = scope == null ? (canExpand ? AllItems : BasicItems) :
                                          (canExpand ? ScopedItems : BasicScopedItems);
            if (!tier.HasValue && !initialTier.HasValue)
            {
                items = entries;
                return;
            }
            int index = scope == null ? 1 : 2;
            items = new int[entries.Length + 1];
            Array.Copy(entries, 0, items, 0, index);
            items[index] = TierItem;
            Array.Copy(entries, index, items, index + 1, entries.Length - index);
        }

        private Rectangle RowBounds(int item)
        {
            int index = Array.IndexOf(items, item);
            if (index < 0) return Rectangle.Empty;
            int padding = Math.Min(Pixels(dpi, 8), ClientSize.Width / 8);
            int vertical = Math.Min(Pixels(dpi, 8), ClientSize.Height / 10);
            int gap = Math.Min(Pixels(dpi, 5), ClientSize.Height / 20);
            int rowHeight = Math.Max(1, (ClientSize.Height - vertical * 2 - gap) / items.Length);
            int separator = item == ExitItem ? gap : 0;
            return new Rectangle(padding, vertical + index * rowHeight + separator,
                                 Math.Max(1, ClientSize.Width - padding * 2), rowHeight);
        }

        internal static Rectangle CalculateQualityDetailsBounds(Rectangle menu, Rectangle pill, Rectangle work, int dpi)
        {
            int gap = Pixels(dpi, 8);
            int targetWidth = Pixels(dpi, 208);
            int right = work.Right - menu.Right - gap, left = menu.Left - work.Left - gap;
            bool useRight = right >= targetWidth || (left < targetWidth && right >= left);
            int width = Math.Min(targetWidth, useRight ? right : left);
            int height = Math.Min(work.Height, Pixels(dpi, width < Pixels(dpi, 190) ? 86 : 62));
            if (width <= 0 || height <= 0) return Rectangle.Empty;
            int x = useRight ? menu.Right + gap : menu.Left - gap - width;
            int y = Math.Max(work.Top, Math.Min(pill.Top + (pill.Height - height) / 2, work.Bottom - height));
            return new Rectangle(x, y, width, height);
        }

        private Rectangle QualityDetailsBounds()
        {
            if (!tierChoicesOpen || (!qualityHovered && !confirmQualityEnable && !pressedQualityAction &&
                                     focusedTier != TranslationTier.Quality)) return Rectangle.Empty;
            return CalculateQualityDetailsBounds(Bounds, RectangleToScreen(TierBounds(TranslationTier.Quality)),
                                                 workingArea, dpi);
        }

        private Rectangle QualityActionBounds()
        {
            if (qualityModelEnabled) return Rectangle.Empty;
            var area = QualityDetailsBounds();
            int warningHeight = area.Height / 2;
            return new Rectangle(area.Left, area.Top + warningHeight, area.Width, area.Height - warningHeight);
        }

        private string QualityActionLabel
        {
            get
            {
                if (confirmQualityEnable) return QualityConfirmPrompt;
                return QualityModelNeedsInstall ? QualityInstallPrompt : QualityEnablePrompt;
            }
        }

        private void UpdateQualityDetails()
        {
            var bounds = QualityDetailsBounds();
            bool wasVisible = qualityFlyout != null && qualityFlyout.Visible;
            if (bounds.IsEmpty)
            {
                pressedQualityAction = hoveringQualityAction = false;
                if (!tierChoicesOpen) confirmQualityEnable = qualityEnableFailed = false;
                if (wasVisible) qualityFlyout.Hide();
            }
            else if (Visible)
            {
                if (qualityFlyout == null) qualityFlyout = new QualityDetailsFlyout(this);
                qualityFlyout.Present(bounds);
            }
            if (Visible && wasVisible != (qualityFlyout != null && qualityFlyout.Visible))
                AccessibilityNotifyClients(AccessibleEvents.Reorder, Array.IndexOf(items, TierItem));
        }

        private void TrackQualityPointer(Point pointer, long timestamp)
        {
            var pill = RectangleToScreen(TierBounds(TranslationTier.Quality));
            var flyout = QualityDetailsBounds();
            bool onPill = tierChoicesOpen && !IsRecordingShortcut && pill.Contains(pointer);
            bool onFlyout = flyout.Contains(pointer);
            bool inBridge = qualityHovered && IsInQualityHoverBridge(pointer, pill, flyout);
            if (onPill || onFlyout || (inBridge && pointer != lastQualityPointer)) lastQualityPresence = timestamp;
            lastQualityPointer = pointer;
            long grace = Stopwatch.Frequency * (inBridge ? 350 : 160) / 1000;
            bool hovering = onPill || onFlyout || (qualityHovered && timestamp - lastQualityPresence < grace);
            bool onAction = QualityActionBounds().Contains(pointer);
            if (qualityHovered != hovering || hoveringQualityAction != onAction)
            {
                qualityHovered = hovering;
                hoveringQualityAction = onAction;
                if (hovering && Visible) qualityHoverTimer.Start();
                else qualityHoverTimer.Stop();
                UpdateQualityDetails();
            }
            if (!hovering && !confirmQualityEnable && !pressedQualityAction && !focusedTier.HasValue &&
                !RectangleToScreen(RowBounds(TierItem)).Contains(pointer))
                SetTierChoices(false);
        }

        private bool IsInQualityHoverBridge(Point pointer, Rectangle pill, Rectangle flyout)
        {
            if (flyout.IsEmpty) return false;
            bool right = flyout.Left >= pill.Right;
            var bridge = Rectangle.FromLTRB(right ? pill.Right : flyout.Right, Math.Min(pill.Top, flyout.Top),
                                            right ? flyout.Left : pill.Left, Math.Max(pill.Bottom, flyout.Bottom));
            // Inside the menu, keep the route within the tier row so moving to a different setting closes the flyout.
            return bridge.Contains(pointer) && (!Bounds.Contains(pointer) || RectangleToScreen(RowBounds(TierItem)).Contains(pointer));
        }

        private float RowCenter(int item)
        {
            Rectangle bounds = RowBounds(item);
            return bounds.Top + bounds.Height / 2F;
        }

        private int ItemAt(Point point)
        {
            foreach (int item in items)
                if (RowBounds(item).Contains(point)) return item;
            return -1;
        }

        private Rectangle TierBounds(TranslationTier tier)
        {
            var row = RowBounds(TierItem);
            if (row.Width < 6 || row.Height < 3) return Rectangle.Empty;
            int trailing = Math.Min(Pixels(dpi, 9), row.Width / 12);
            int gap = Math.Min(Pixels(dpi, 5), row.Width / 10);
            int width = Math.Max(1, Math.Min(Pixels(dpi, 52), (row.Width - trailing - gap) / 3));
            int height = Math.Max(1, Math.Min(Pixels(dpi, 26), row.Height - 2));
            int x = row.Right - trailing - width - (tier == TranslationTier.Fast ? width + gap : 0);
            return new Rectangle(x, row.Top + (row.Height - height) / 2, width, height);
        }

        private TranslationTier? TierAt(Point point)
        {
            if (!tierChoicesOpen) return null;
            if (TierBounds(TranslationTier.Fast).Contains(point)) return TranslationTier.Fast;
            if (TierBounds(TranslationTier.Quality).Contains(point)) return TranslationTier.Quality;
            return null;
        }

        private static string TierLabel(TranslationTier tier)
        {
            return tier == TranslationTier.Fast ? "快速" : "质量";
        }

        private string TierDescription
        {
            get
            {
                var loading = LoadingTier;
                if (loading.HasValue) return "正在加载" + TierLabel(loading.Value) + "模型";
                return tierChangeFailed ? "切换失败，仍使用当前挡位" : "选择快速或质量挡位";
            }
        }

        private void SetTierChoices(bool open)
        {
            if (Array.IndexOf(items, TierItem) < 0 || tierChoicesOpen == open) return;
            tierChoicesOpen = open;
            if (!open)
            {
                hoveredTier = focusedTier = null;
                qualityHovered = false;
                qualityHoverTimer.Stop();
            }
            UpdateQualityDetails();
            DrawFrame();
            if (Visible) AccessibilityNotifyClients(AccessibleEvents.StateChange, Array.IndexOf(items, TierItem));
        }

        private async void RequestTier(TranslationTier tier)
        {
            var change = ChangeTranslationTier;
            if (tier == TranslationTier.Quality && !qualityModelEnabled) return;
            if (!activeTier.HasValue || activeTier == tier || pendingTier.HasValue || change == null) return;
            pendingTier = tier;
            tierChangeFailed = false;
            DrawFrame();
            if (Visible) AccessibilityNotifyClients(AccessibleEvents.StateChange, Array.IndexOf(items, TierItem));
            bool changed;
            try { changed = await change(tier); }
            catch (Exception) { changed = false; }
            finally { pendingTier = null; }
            if (IsDisposed || !activeTier.HasValue) return;
            if (changed) activeTier = tier;
            tierChangeFailed = !changed;
            if (Visible)
            {
                DrawFrame();
                AccessibilityNotifyClients(AccessibleEvents.ValueChange, Array.IndexOf(items, TierItem));
            }
        }

        private void SetItem(int item)
        {
            if (Array.IndexOf(items, item) < 0 || selectedItem == item)
                return;
            UpdateSpring();
            selectedItem = item;
            if (item != ShortcutItem) SetShortcutHover(false);
            SetTierChoices(item == TierItem);
            if (allowMotion)
            {
                fromY = centerY;
                fromVelocity = velocity;
                spring.Restart();
                motion.Start();
            }
            else
            {
                centerY = RowCenter(item);
                DrawFrame();
            }
            NotifySelection();
        }

        private void UpdateSpring()
        {
            if (!spring.IsRunning) return;
            double time = spring.Elapsed.TotalSeconds;
            SampleSpring(fromY, fromVelocity, RowCenter(selectedItem), time, out centerY, out velocity);
            travelStretch = Math.Min(Dip(9F), Math.Abs(velocity) * .023F);
            if (time >= MotionSeconds)
            {
                spring.Reset();
                motion.Stop();
            }
        }

        internal static void SampleSpring(float initialCenter, float initialVelocity, float targetCenter,
                                          double seconds, out float center, out float speed)
        {
            if (seconds >= MotionSeconds)
            {
                center = targetCenter;
                speed = 0F;
                return;
            }
            // Gradual acceleration and a small, late overshoot make the capsule trail the pointer.
            // Beginning with the current velocity keeps rapid reversals continuous.
            const double damping = 13D, frequency = 14D;
            double displacement = initialCenter - targetCenter;
            double variation = (initialVelocity + damping * displacement) / frequency;
            double sin = Math.Sin(frequency * seconds), cos = Math.Cos(frequency * seconds);
            double decay = Math.Exp(-damping * seconds);
            double wave = displacement * cos + variation * sin;
            center = targetCenter + (float)(decay * wave);
            speed = (float)(decay * (frequency * (-displacement * sin + variation * cos) - damping * wave));
        }

        private void InvokeItem(int item)
        {
            if (!Visible || Array.IndexOf(items, item) < 0) return;
            if (item == ShortcutItem)
            {
                BeginShortcutRecording();
                return;
            }
            if (item == ScopeItem)
            {
                if (ChangeLiveScope == null) return;
                liveScope = ChangeLiveScope();
                DrawFrame();
                AccessibilityNotifyClients(AccessibleEvents.ValueChange, Array.IndexOf(items, item));
                return;
            }
            if (item == TierItem)
            {
                InvokeTierChoice();
                return;
            }
            EventHandler action = item == ExpandItem ? ExpandRequested :
                                  item == HideItem ? HideRequested : ExitRequested;
            Dismiss();
            if (action != null) action(this, EventArgs.Empty);
        }

        private void InvokeTierChoice()
        {
            SetItem(TierItem);
            SetTierChoices(true);
            if (!focusedTier.HasValue) focusedTier = activeTier;
            else if (focusedTier == TranslationTier.Quality && !qualityModelEnabled)
            {
                InvokeQualityAction();
                return;
            }
            else RequestTier(focusedTier.Value);
            UpdateQualityDetails();
            DrawFrame();
            NotifySelection();
        }

        private void InvokeQualityAction()
        {
            var handler = QualityModelEnableRequested;
            if (QualityActionBounds().IsEmpty || handler == null) return;
            if (confirmQualityEnable) handler(this, EventArgs.Empty);
            else
            {
                confirmQualityEnable = true;
                if (Visible) AccessibilityNotifyClients(AccessibleEvents.NameChange, Array.IndexOf(items, TierItem));
            }
            UpdateQualityDetails();
            NotifySelection();
        }

        private void PressQualityAction(Point pointer)
        {
            pressedQualityAction = QualityActionBounds().Contains(pointer);
            if (!pressedQualityAction) return;
            qualityHovered = true;
            lastQualityPresence = Stopwatch.GetTimestamp();
            lastQualityPointer = pointer;
            if (Visible) qualityHoverTimer.Start();
            UpdateQualityDetails();
        }

        private void ReleaseQualityAction(Point pointer)
        {
            if (!pressedQualityAction) return;
            pressedQualityAction = false;
            if (QualityActionBounds().Contains(pointer)) InvokeQualityAction();
            else UpdateQualityDetails();
        }

        private void BeginShortcutRecording()
        {
            if (ChangeShortcut == null || ReadShortcut == null)
                return;
            SetItem(ShortcutItem);
            SetRecordingHint(ShortcutRecordingPrompt);
        }

        private string ShortcutDetail { get { return shortcut; } }
        private string ShortcutHelp { get { return recordingHint ?? ShortcutPrompt; } }

        private void SetShortcutLabel(string value)
        {
            shortcut = string.IsNullOrWhiteSpace(value) ? "未设置" : value;
            AccessibleDescription = Labels[ShortcutItem] + " " + shortcut;
            if (Visible)
                AccessibilityNotifyClients(AccessibleEvents.ValueChange, ShortcutItem);
        }

        private void SetRecordingHint(string value)
        {
            if (string.Equals(recordingHint, value, StringComparison.Ordinal)) return;
            recordingHint = value;
            DrawFrame();
            UpdateShortcutHint();
            AccessibilityNotifyClients(AccessibleEvents.DescriptionChange, ShortcutItem);
        }

        private void SetShortcutHover(bool value)
        {
            if (hoveringShortcut == value) return;
            hoveringShortcut = value;
            UpdateShortcutHint();
        }

        private void UpdateShortcutHint()
        {
            if (!hoveringShortcut || !Visible)
            {
                if (shortcutHint != null) shortcutHint.Hide();
                return;
            }
            if (shortcutHint == null) shortcutHint = new TranslationSurface.DockLabel();
            var anchor = RectangleToScreen(RowBounds(ShortcutItem));
            shortcutHint.PresentBeside(ShortcutHelp, anchor, Bounds, workingArea, dpi / 96F,
                                       excludeHintFromCapture);
        }

        private static bool IsModifier(Keys key)
        {
            switch (key)
            {
                case Keys.None:
                case Keys.ControlKey:
                case Keys.LControlKey:
                case Keys.RControlKey:
                case Keys.ShiftKey:
                case Keys.LShiftKey:
                case Keys.RShiftKey:
                case Keys.Menu:
                case Keys.LMenu:
                case Keys.RMenu:
                case Keys.LWin:
                case Keys.RWin:
                    return true;
                default:
                    return false;
            }
        }

        private void RecordKey(Keys keys)
        {
            if (keys == Keys.Escape)
            {
                SetRecordingHint(null);
                return;
            }
            Keys key = keys & Keys.KeyCode;
            if (IsModifier(key))
                return;
            if (keys != key && keys != (key | Keys.Control))
            {
                SetRecordingHint(ShortcutRecordingPrompt);
                return;
            }

            string error = ChangeShortcut(key);
            if (error != null)
                SetRecordingHint(error);
            else
            {
                SetShortcutLabel(ReadShortcut());
                SetRecordingHint(null);
            }
        }

        protected override void OnMouseMove(MouseEventArgs args)
        {
            base.OnMouseMove(args);
            int item = ItemAt(args.Location);
            if (item >= 0 && !IsRecordingShortcut) SetItem(item);
            SetShortcutHover(item == ShortcutItem);
            if (!IsRecordingShortcut && item == TierItem) SetTierChoices(true);
            var nextTier = !IsRecordingShortcut ? TierAt(args.Location) : null;
            if (hoveredTier != nextTier)
            {
                hoveredTier = nextTier;
                DrawFrame();
            }
            TrackQualityPointer(PointToScreen(args.Location), Stopwatch.GetTimestamp());
            bool clickable = item >= 0 && (nextTier != TranslationTier.Quality || qualityModelEnabled);
            Cursor = clickable ? Cursors.Hand : Cursors.Default;
        }

        protected override void OnMouseLeave(EventArgs args)
        {
            base.OnMouseLeave(args);
            SetShortcutHover(false);
            if (!focusedTier.HasValue && !qualityHovered && !confirmQualityEnable && !pressedQualityAction)
                SetTierChoices(false);
            if (hoveredTier.HasValue)
            {
                hoveredTier = null;
                DrawFrame();
            }
        }

        protected override void OnMouseDown(MouseEventArgs args)
        {
            base.OnMouseDown(args);
            if (args.Button == MouseButtons.Left)
            {
                pressedItem = ItemAt(args.Location);
                pressedTier = pressedItem == TierItem ? TierAt(args.Location) : null;
            }
        }

        protected override void OnMouseUp(MouseEventArgs args)
        {
            base.OnMouseUp(args);
            int item = ItemAt(args.Location), pressed = pressedItem;
            var choice = pressedTier;
            pressedItem = -1;
            pressedTier = null;
            if (args.Button == MouseButtons.Left && item == pressed)
            {
                if (item == TierItem)
                {
                    if (IsRecordingShortcut) return;
                    if (choice.HasValue && choice == TierAt(args.Location))
                        RequestTier(choice.Value);
                    else if (!choice.HasValue)
                    {
                        SetItem(TierItem);
                        SetTierChoices(true);
                    }
                    return;
                }
                InvokeItem(item);
                if (item == ShortcutItem)
                    SetShortcutHover(true);
            }
        }

        protected override bool ProcessCmdKey(ref Message message, Keys keys)
        {
            bool repeated = (message.LParam.ToInt64() & (1L << 30)) != 0;
            if (IsRecordingShortcut)
            {
                if (!repeated) RecordKey(keys);
                return true;
            }
            if (repeated && (keys == Keys.Escape || keys == Keys.Enter || keys == Keys.Space))
                return true;

            if (selectedItem == TierItem)
            {
                if (keys == Keys.Left || keys == Keys.Right)
                {
                    SetTierChoices(true);
                    focusedTier = keys == Keys.Left ? TranslationTier.Fast : TranslationTier.Quality;
                    UpdateQualityDetails();
                    DrawFrame();
                    NotifySelection();
                    return true;
                }
                if (keys == Keys.Enter || keys == Keys.Space)
                {
                    InvokeTierChoice();
                    return true;
                }
                if (keys == Keys.Escape && tierChoicesOpen)
                {
                    if (confirmQualityEnable)
                    {
                        confirmQualityEnable = qualityEnableFailed = false;
                        UpdateQualityDetails();
                    }
                    else SetTierChoices(false);
                    NotifySelection();
                    return true;
                }
            }

            int row = Array.IndexOf(items, selectedItem);
            switch (keys)
            {
                case Keys.Escape:
                    Dismiss();
                    return true;
                case Keys.Enter:
                case Keys.Space:
                    InvokeItem(selectedItem);
                    return true;
                case Keys.Down:
                case Keys.Tab:
                    SetItem(items[(row + 1) % items.Length]);
                    return true;
                case Keys.Up:
                case (Keys.Shift | Keys.Tab):
                    SetItem(items[(row + items.Length - 1) % items.Length]);
                    return true;
                case Keys.Home:
                    SetItem(items[0]);
                    return true;
                case Keys.End:
                    SetItem(items[items.Length - 1]);
                    return true;
                default:
                    return base.ProcessCmdKey(ref message, keys);
            }
        }

        protected override void OnDeactivate(EventArgs args)
        {
            base.OnDeactivate(args);
            bool clickingMenuControl = (MouseButtons & MouseButtons.Left) != 0 &&
                (toggleBounds.Contains(Cursor.Position) ||
                 (qualityFlyout != null && qualityFlyout.Visible && qualityFlyout.Bounds.Contains(Cursor.Position)));
            if (!opening && !clickingMenuControl)
                Dismiss();
        }

        bool IMessageFilter.PreFilterMessage(ref Message message)
        {
            if (!Visible || opening || message.HWnd == Handle ||
                (qualityFlyout != null && qualityFlyout.IsHandleCreated && message.HWnd == qualityFlyout.Handle))
                return false;
            switch (message.Msg)
            {
                case 0x0201: // WM_LBUTTONDOWN
                case 0x00A1: // WM_NCLBUTTONDOWN
                    if (toggleBounds.Contains(Cursor.Position)) break;
                    Dismiss();
                    break;
                case 0x0202: // WM_LBUTTONUP
                    if (!ContainsFocus && !toggleBounds.Contains(Cursor.Position)) Dismiss();
                    break;
                case 0x0204: // WM_RBUTTONDOWN
                case 0x0207: // WM_MBUTTONDOWN
                case 0x020B: // WM_XBUTTONDOWN
                case 0x00A4: // WM_NCRBUTTONDOWN
                case 0x00A7: // WM_NCMBUTTONDOWN
                case 0x00AB: // WM_NCXBUTTONDOWN
                    Dismiss();
                    break;
            }
            return false;
        }

        protected override void OnFormClosing(FormClosingEventArgs args)
        {
            base.OnFormClosing(args);
            if (args.CloseReason == CloseReason.UserClosing)
            {
                args.Cancel = true;
                Dismiss();
            }
        }

        private void StopTracking()
        {
            motion.Stop();
            spring.Reset();
            SetShortcutHover(false);
            tierChoicesOpen = false;
            focusedTier = hoveredTier = pressedTier = null;
            qualityHovered = false;
            qualityHoverTimer.Stop();
            UpdateQualityDetails();
            if (filtering)
            {
                Application.RemoveMessageFilter(this);
                filtering = false;
            }
        }

        private bool DrawFrame()
        {
            if (!useLayer)
            {
                Invalidate();
                return true;
            }
            if (frame == null || frame.Size != ClientSize)
            {
                if (frame != null) frame.Dispose();
                frame = new Bitmap(Math.Max(1, ClientSize.Width), Math.Max(1, ClientSize.Height),
                                   PixelFormat.Format32bppPArgb);
            }
            using (var graphics = Graphics.FromImage(frame)) PaintMenu(graphics);
            return LayeredWindow.Present(Handle, frame, Bounds);
        }

        protected override void OnPaint(PaintEventArgs args)
        {
            if (!useLayer && labelFont != null) PaintMenu(args.Graphics);
            base.OnPaint(args);
        }

        private bool PaintBackground(Graphics graphics, Size size, bool layered)
        {
            graphics.Clear(layered ? Color.Transparent : highContrast ? SystemColors.Window : Color.FromArgb(24, 35, 47));
            graphics.SmoothingMode = SmoothingMode.AntiAlias;
            graphics.TextRenderingHint = TextRenderingHint.AntiAliasGridFit;
            float inset = Dip(.65F);
            var area = new RectangleF(inset, inset, size.Width - inset * 2, size.Height - inset * 2);
            if (area.Width < 1 || area.Height < 1) return false;

            if (layered)
            {
                using (var shape = GlassOptics.RoundedRectangle(area, Dip(16F)))
                using (var fill = new LinearGradientBrush(area, Color.FromArgb(202, 52, 69, 87),
                           Color.FromArgb(217, 19, 29, 40), LinearGradientMode.Vertical))
                    graphics.FillPath(fill, shape);
            }
            else
            {
                using (var border = new Pen(highContrast ? SystemColors.WindowText : Color.FromArgb(89, 111, 131)))
                    graphics.DrawRectangle(border, area.X, area.Y, area.Width, area.Height);
            }
            return true;
        }

        private void PaintMenu(Graphics graphics)
        {
            if (!PaintBackground(graphics, ClientSize, useLayer)) return;
            Rectangle first = RowBounds(ShortcutItem), exit = RowBounds(ExitItem);
            float textInset = Math.Min(Dip(10F), first.Width / 6F);
            float textX = first.X + textInset;
            float textWidth = Math.Max(1F, first.Width - textInset * 2);
            using (var divider = new Pen(highContrast ? SystemColors.WindowText : Color.FromArgb(33, 227, 240, 250), Math.Max(1F, Dip(.68F))))
                graphics.DrawLine(divider, textX, exit.Top - Dip(2.5F), textX + textWidth, exit.Top - Dip(2.5F));

            DrawCapsule(graphics);
            using (var secondary = new SolidBrush(highContrast ? SystemColors.WindowText : Color.FromArgb(196, 211, 224)))
            using (var main = new SolidBrush(highContrast ? SystemColors.WindowText : Ink))
            using (var selected = new SolidBrush(highContrast ? SystemColors.HighlightText : Ink))
            {
                foreach (int item in items)
                {
                    Rectangle row = RowBounds(item);
                    var label = new RectangleF(textX, row.Y, textWidth, row.Height);
                    bool expandedTier = item == TierItem && tierChoicesOpen;
                    if (expandedTier)
                    {
                        label.Width = Math.Max(1F, TierBounds(TranslationTier.Fast).Left - label.Left - Dip(5F));
                        PaintTier(graphics, TranslationTier.Fast, selected, main);
                        PaintTier(graphics, TranslationTier.Quality, selected, main);
                    }
                    else if (item == ShortcutItem || item == ScopeItem || item == TierItem)
                    {
                        label.Width = Math.Min(label.Width / 2F, Dip(74F));
                        var detail = new RectangleF(label.Right, row.Y, textWidth - label.Width, row.Height);
                        Brush detailInk = highContrast && item == selectedItem ? selected : secondary;
                        string value = item == ShortcutItem ? ShortcutDetail : item == ScopeItem ? liveScope :
                                       LoadingTier.HasValue ? "加载中" : activeTier.HasValue ? TierLabel(activeTier.Value) : "";
                        graphics.DrawString(value, detailFont, detailInk, detail, RightLabelFormat);
                    }
                    graphics.DrawString(Labels[item], labelFont, item == selectedItem && !expandedTier ? selected : main,
                                        label, LabelFormat);
                }
            }
        }

        private void PaintQualityDetails(Graphics graphics, Size size, bool layered)
        {
            if (!PaintBackground(graphics, size, layered)) return;
            int inset = Math.Min(Pixels(dpi, 14), size.Width / 6);
            int half = size.Height / 2;
            var warning = new Rectangle(inset, 0, size.Width - inset * 2, half);
            var action = new Rectangle(inset, half, warning.Width, size.Height - half);
            using (var secondary = new SolidBrush(highContrast ? SystemColors.WindowText : Color.FromArgb(196, 211, 224)))
                graphics.DrawString(qualityEnableFailed ? QualityEnableFailed : QualityGameWarning, detailFont, secondary,
                                    warning, QualityDetailsFormat);
            Color color = highContrast ? SystemColors.WindowText : qualityModelEnabled ? Color.FromArgb(165, 217, 255) :
                          pressedQualityAction ? Color.FromArgb(242, 151, 158) :
                          hoveringQualityAction ? Color.FromArgb(255, 197, 202) : Color.FromArgb(255, 173, 180);
            using (var ink = new SolidBrush(color))
            {
                if (qualityModelEnabled) graphics.DrawString(QualityEnabledMessage, detailFont, ink, action, QualityDetailsFormat);
                else
                {
                    using (var link = new Font(detailFont, FontStyle.Underline))
                        graphics.DrawString(QualityActionLabel, link, ink, action, QualityDetailsFormat);
                    if (focusedTier == TranslationTier.Quality)
                    {
                        var focus = Rectangle.Inflate(action, Pixels(dpi, 3), -Pixels(dpi, 2));
                        ControlPaint.DrawFocusRectangle(graphics, focus, color,
                                                        highContrast ? SystemColors.Window : Color.FromArgb(32, 46, 60));
                    }
                }
            }
        }

        private void PaintTier(Graphics graphics, TranslationTier tier, Brush selected, Brush main)
        {
            var bounds = TierBounds(tier);
            if (bounds.IsEmpty) return;
            bool sealedQuality = tier == TranslationTier.Quality && !qualityModelEnabled;
            bool active = activeTier == tier && !sealedQuality;
            bool focus = focusedTier == tier;
            bool hover = hoveredTier == tier;
            var area = (RectangleF)bounds;
            area.Inflate(-.5F, -.5F);
            if (area.Width < 1F || area.Height < 1F) return;

            using (var shape = GlassOptics.RoundedRectangle(area, area.Height / 2F))
            {
                if (highContrast)
                {
                    if (active)
                    {
                        using (var fill = new SolidBrush(SystemColors.Highlight)) graphics.FillPath(fill, shape);
                        using (var rim = new Pen(SystemColors.WindowText)) graphics.DrawPath(rim, shape);
                    }
                }
                else
                {
                    using (var fill = new LinearGradientBrush(area, Color.FromArgb(active ? 56 : hover ? 40 : 24, 215, 238, 255),
                               Color.FromArgb(active ? 22 : 10, 188, 221, 244), LinearGradientMode.Vertical))
                        graphics.FillPath(fill, shape);
                    if (active)
                    {
                        using (var light = new LinearGradientBrush(area, Color.FromArgb(174, 235, 249, 255),
                                   Color.FromArgb(73, 217, 236, 252), LinearGradientMode.Vertical))
                        using (var rim = new Pen(light, Math.Max(1F, Dip(.77F))))
                            graphics.DrawPath(rim, shape);
                    }
                }
            }

            bool pending = LoadingTier == tier;
            var caption = area;
            caption.Inflate(-Dip(3F), 0F);
            if (sealedQuality && caption.Width >= Dip(35F))
            {
                caption.Width -= Dip(11F);
                PaintTierLock(graphics, area.Right - Dip(10.5F), area.Y + area.Height / 2F);
            }
            if (caption.Width > 1F)
                graphics.DrawString(pending ? "加载中" : TierLabel(tier), detailFont,
                                    active ? selected : main, caption, TierLabelFormat);
            if (focus || (highContrast && hover))
            {
                Color marker = highContrast ? (active ? SystemColors.HighlightText : SystemColors.WindowText) :
                               Color.FromArgb(208, 203, 231, 251);
                float middle = area.X + area.Width / 2F;
                using (var pen = new Pen(marker, Math.Max(1F, Dip(.8F))))
                    graphics.DrawLine(pen, middle - Dip(5F), area.Bottom - Dip(3F),
                                           middle + Dip(5F), area.Bottom - Dip(3F));
            }
        }

        private void PaintTierLock(Graphics graphics, float x, float y)
        {
            var body = new RectangleF(x - Dip(3.8F), y - Dip(.5F), Dip(7.6F), Dip(5.6F));
            var shackle = new RectangleF(x - Dip(2.5F), y - Dip(4.7F), Dip(5F), Dip(8.4F));
            var outline = highContrast ? SystemColors.WindowText : Color.FromArgb(185, 217, 234, 249);
            using (var pen = new Pen(outline, Dip(.95F)))
            using (var fill = new SolidBrush(highContrast ? SystemColors.Window : Color.FromArgb(42, 190, 221, 244)))
            using (var shape = GlassOptics.RoundedRectangle(body, Dip(1.5F)))
            {
                graphics.DrawArc(pen, shackle, 180F, 180F);
                graphics.FillPath(fill, shape);
                graphics.DrawPath(pen, shape);
            }
        }

        private void DrawCapsule(Graphics graphics)
        {
            Rectangle row = RowBounds(selectedItem);
            float height = Math.Max(1F, row.Height - Dip(5F));
            float topLimit = Dip(2F);
            float bottomLimit = ClientSize.Height - Dip(2F);
            if (bottomLimit - topLimit < 1F) return;
            float travelOffset = -Math.Sign(velocity) * travelStretch * .14F;
            height = Math.Min(height + travelStretch, bottomLimit - topLimit);
            float y = Math.Max(topLimit, Math.Min(centerY - height / 2F + travelOffset, bottomLimit - height));
            var area = new RectangleF(row.X + Dip(.65F), y, Math.Max(1F, row.Width - Dip(1.3F)), height);
            bool expandedTier = selectedItem == TierItem && tierChoicesOpen;
            if (highContrast)
            {
                if (!expandedTier)
                    using (var fill = new SolidBrush(SystemColors.Highlight)) graphics.FillRectangle(fill, area);
                return;
            }

            using (var shape = GlassOptics.RoundedRectangle(area, height / 2F))
            using (var fill = new LinearGradientBrush(area, Color.FromArgb(expandedTier ? 29 : 63, 219, 238, 251),
                      Color.FromArgb(expandedTier ? 10 : 25, 190, 223, 250), LinearGradientMode.Vertical))
            {
                graphics.FillPath(fill, shape);
                if (!expandedTier)
                {
                    using (var light = new LinearGradientBrush(area, Color.FromArgb(185, 238, 250, 255),
                              Color.FromArgb(58, 210, 232, 252), LinearGradientMode.Vertical))
                    using (var rim = new Pen(light, Math.Max(1F, Dip(.82F))))
                        graphics.DrawPath(rim, shape);
                }
            }
        }

        private void SetLayered(bool enabled)
        {
            if (useLayer == enabled) return;
            useLayer = enabled;
            if (IsHandleCreated) RecreateHandle();
        }

        private void SetFonts(int screenDpi)
        {
            if (labelFont != null && dpi == screenDpi) return;
            if (labelFont != null) labelFont.Dispose();
            if (detailFont != null) detailFont.Dispose();
            dpi = screenDpi;
            labelFont = new Font("Microsoft YaHei UI", Dip(14F), FontStyle.Regular, GraphicsUnit.Pixel);
            detailFont = new Font("Microsoft YaHei UI", Dip(12F), FontStyle.Regular, GraphicsUnit.Pixel);
        }

        private static int Pixels(int dpi, int value) { return Math.Max(1, (dpi * value + 48) / 96); }
        private float Dip(float value) { return dpi * value / 96F; }

        private void NotifySelection()
        {
            if (Visible)
                AccessibilityNotifyClients(AccessibleEvents.Focus, Array.IndexOf(items, selectedItem));
        }

        protected override AccessibleObject CreateAccessibilityInstance()
        {
            return new MenuAccessibility(this);
        }

        private sealed class QualityDetailsFlyout : Form
        {
            private const int NoActivateStyle = 0x08000000;
            private const int ToolWindowStyle = 0x00000080;
            private readonly DockSettingsMenu menu;
            private bool highContrast, layered, captureExcluded;

            internal QualityDetailsFlyout(DockSettingsMenu menu)
            {
                this.menu = menu;
                highContrast = menu.highContrast;
                layered = !highContrast;
                AutoScaleMode = AutoScaleMode.None;
                FormBorderStyle = FormBorderStyle.None;
                StartPosition = FormStartPosition.Manual;
                ShowInTaskbar = false;
                AccessibleRole = AccessibleRole.ToolTip;
                SetStyle(ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer |
                         ControlStyles.UserPaint, true);
            }

            protected override bool ShowWithoutActivation { get { return true; } }

            protected override CreateParams CreateParams
            {
                get
                {
                    var style = base.CreateParams;
                    style.ExStyle |= NoActivateStyle | ToolWindowStyle;
                    if (layered) style.ExStyle |= LayeredWindow.Style;
                    return style;
                }
            }

            internal void Present(Rectangle bounds)
            {
                if (highContrast != menu.highContrast)
                {
                    highContrast = menu.highContrast;
                    SetLayered(!highContrast);
                }
                if (!IsHandleCreated)
                {
                    Location = bounds.Location;
                    CreateHandle();
                }
                if (Bounds != bounds) Bounds = bounds;
                if (layered)
                {
                    bool painted;
                    using (var frame = new Bitmap(bounds.Width, bounds.Height, PixelFormat.Format32bppPArgb))
                    {
                        using (var graphics = Graphics.FromImage(frame)) menu.PaintQualityDetails(graphics, frame.Size, true);
                        painted = LayeredWindow.Present(Handle, frame, bounds);
                    }
                    if (!painted)
                    {
                        SetLayered(false);
                        Bounds = bounds;
                    }
                }
                if (!layered) Invalidate();
                AccessibleName = (menu.qualityEnableFailed ? QualityEnableFailed : QualityGameWarning) + "。" +
                                 (menu.qualityModelEnabled ? QualityEnabledMessage : menu.QualityActionLabel);
                Cursor = menu.hoveringQualityAction ? Cursors.Hand : Cursors.Default;
                if (captureExcluded != menu.excludeHintFromCapture &&
                    LiveWindowCapture.SetCaptureExclusion(Handle, menu.excludeHintFromCapture))
                    captureExcluded = menu.excludeHintFromCapture;
                if (!Visible) Show(menu);
            }

            private void SetLayered(bool value)
            {
                layered = value;
                if (IsHandleCreated) RecreateHandle();
            }

            protected override void OnPaint(PaintEventArgs args)
            {
                if (!layered && menu.detailFont != null) menu.PaintQualityDetails(args.Graphics, ClientSize, false);
                base.OnPaint(args);
            }

            protected override void OnHandleDestroyed(EventArgs args)
            {
                captureExcluded = false;
                base.OnHandleDestroyed(args);
            }

            protected override void WndProc(ref Message message)
            {
                if (message.Msg == 0x0021) // WM_MOUSEACTIVATE
                {
                    message.Result = new IntPtr(3); // MA_NOACTIVATE
                    return;
                }
                if (message.Msg == 0x0201 || message.Msg == 0x0203) // WM_LBUTTONDOWN / WM_LBUTTONDBLCLK
                {
                    Point pointer = MouseMessagePoint(message);
                    if (menu.QualityActionBounds().Contains(pointer))
                    {
                        Capture = true;
                        menu.PressQualityAction(pointer);
                        return;
                    }
                }
                if (message.Msg == 0x0202 && menu.pressedQualityAction) // WM_LBUTTONUP
                {
                    menu.ReleaseQualityAction(MouseMessagePoint(message));
                    Capture = false;
                    return;
                }
                if (message.Msg == 0x0215 && menu.pressedQualityAction) // WM_CAPTURECHANGED
                {
                    menu.pressedQualityAction = false;
                    menu.UpdateQualityDetails();
                }
                base.WndProc(ref message);
            }

            private Point MouseMessagePoint(Message message)
            {
                long location = message.LParam.ToInt64();
                return PointToScreen(new Point(unchecked((short)location), unchecked((short)(location >> 16))));
            }

            protected override void OnMouseMove(MouseEventArgs args)
            {
                base.OnMouseMove(args);
                menu.TrackQualityPointer(PointToScreen(args.Location), Stopwatch.GetTimestamp());
            }

        }

        private sealed class MenuAccessibility : ControlAccessibleObject
        {
            private readonly DockSettingsMenu menu;
            private readonly MenuItemAccessibility[] items;

            internal MenuAccessibility(DockSettingsMenu menu) : base(menu)
            {
                this.menu = menu;
                items = new MenuItemAccessibility[Labels.Length];
                for (int item = 0; item < items.Length; item++)
                    items[item] = new MenuItemAccessibility(menu, this, item);
            }

            public override int GetChildCount() { return menu.Visible ? menu.items.Length : 0; }
            public override AccessibleObject GetChild(int index)
            {
                return index >= 0 && index < GetChildCount() ? items[menu.items[index]] : null;
            }
            public override AccessibleObject GetFocused()
            {
                if (!menu.ContainsFocus) return null;
                var item = items[menu.selectedItem];
                return item.GetFocused() ?? item;
            }
            public override AccessibleObject GetSelected() { return menu.Visible ? items[menu.selectedItem] : null; }
            public override AccessibleObject HitTest(int x, int y)
            {
                if (!menu.Visible) return null;
                if (menu.QualityDetailsBounds().Contains(x, y)) return items[TierItem].HitTest(x, y) ?? items[TierItem];
                if (!menu.Bounds.Contains(x, y)) return null;
                int item = menu.ItemAt(menu.PointToClient(new Point(x, y)));
                return item < 0 ? this : items[item].HitTest(x, y) ?? items[item];
            }
        }

        private sealed class MenuItemAccessibility : AccessibleObject
        {
            private readonly DockSettingsMenu menu;
            private readonly MenuAccessibility parent;
            private readonly int item;
            private readonly TierChoiceAccessibility[] choices;
            private readonly QualityActionAccessibility qualityAction;

            internal MenuItemAccessibility(DockSettingsMenu menu, MenuAccessibility parent, int item)
            {
                this.menu = menu;
                this.parent = parent;
                this.item = item;
                if (item == TierItem)
                {
                    choices = new[] { new TierChoiceAccessibility(menu, this, TranslationTier.Fast),
                                      new TierChoiceAccessibility(menu, this, TranslationTier.Quality) };
                    qualityAction = new QualityActionAccessibility(menu, this);
                }
            }

            public override string Name { get { return Labels[item]; } }
            public override AccessibleRole Role { get { return AccessibleRole.MenuItem; } }
            public override AccessibleObject Parent { get { return parent; } }
            public override Rectangle Bounds { get { return menu.RectangleToScreen(menu.RowBounds(item)); } }
            public override string DefaultAction
            {
                get { return item == TierItem ? "展开" : item == ShortcutItem || item == ScopeItem ? "更改" : "执行"; }
            }
            public override string Value
            {
                get
                {
                    var tier = menu.ActiveTier;
                    if (item == TierItem && tier.HasValue) return TierLabel(tier.Value);
                    return item == ShortcutItem ? menu.ShortcutDetail : item == ScopeItem ? menu.liveScope : null;
                }
            }
            public override string Description
            {
                get
                {
                    if (item == ScopeItem) return "在当前窗口与其所在的屏幕之间切换";
                    if (item == TierItem) return menu.TierDescription;
                    return item == ShortcutItem ? menu.ShortcutHelp : null;
                }
            }
            public override AccessibleStates State
            {
                get
                {
                    if (!menu.Visible || Array.IndexOf(menu.items, item) < 0) return AccessibleStates.Invisible;
                    var state = AccessibleStates.Focusable | AccessibleStates.Selectable;
                    if (item == menu.selectedItem)
                        state |= AccessibleStates.Selected | (menu.ContainsFocus && GetFocused() == null ? AccessibleStates.Focused : 0);
                    if (item == TierItem)
                    {
                        state |= menu.tierChoicesOpen ? AccessibleStates.Expanded : AccessibleStates.Collapsed;
                        if (menu.LoadingTier.HasValue) state |= AccessibleStates.Busy;
                    }
                    return state;
                }
            }
            public override void DoDefaultAction() { menu.InvokeItem(item); }
            public override int GetChildCount()
            {
                if (!menu.Visible || choices == null || !menu.tierChoicesOpen) return 0;
                return menu.QualityActionBounds().IsEmpty ? 2 : 3;
            }
            public override AccessibleObject GetChild(int index)
            {
                if (index < 0 || index >= GetChildCount()) return null;
                return index == 2 ? qualityAction : (AccessibleObject)choices[index];
            }
            public override AccessibleObject GetFocused()
            {
                var tier = menu.FocusedTier;
                int count = GetChildCount();
                if (count == 0 || !menu.ContainsFocus || !tier.HasValue) return null;
                if (count == 3 && menu.confirmQualityEnable && tier == TranslationTier.Quality) return qualityAction;
                return choices[(int)tier.Value];
            }
            public override AccessibleObject GetSelected()
            {
                var tier = menu.ActiveTier;
                return GetChildCount() > 0 && tier.HasValue ? choices[(int)tier.Value] : null;
            }
            public override AccessibleObject HitTest(int x, int y)
            {
                int count = GetChildCount();
                if (count > 0)
                {
                    if (count == 3 && menu.QualityActionBounds().Contains(x, y)) return qualityAction;
                    var point = menu.PointToClient(new Point(x, y));
                    var tier = menu.TierAt(point);
                    if (tier.HasValue) return choices[(int)tier.Value];
                }
                return Bounds.Contains(x, y) ? this : null;
            }
        }

        private sealed class TierChoiceAccessibility : AccessibleObject
        {
            private readonly DockSettingsMenu menu;
            private readonly MenuItemAccessibility parent;
            private readonly TranslationTier tier;

            internal TierChoiceAccessibility(DockSettingsMenu menu, MenuItemAccessibility parent, TranslationTier tier)
            {
                this.menu = menu;
                this.parent = parent;
                this.tier = tier;
            }

            public override string Name { get { return TierLabel(tier); } }
            public override AccessibleRole Role { get { return AccessibleRole.RadioButton; } }
            public override AccessibleObject Parent { get { return parent; } }
            public override Rectangle Bounds { get { return menu.RectangleToScreen(menu.TierBounds(tier)); } }
            private bool Sealed { get { return tier == TranslationTier.Quality && !menu.qualityModelEnabled; } }
            public override string DefaultAction { get { return Sealed ? null : "切换"; } }
            public override string Description
            {
                get
                {
                    if (tier != TranslationTier.Quality) return null;
                    if (!Sealed) return QualityGameWarning + "。" + QualityEnabledMessage;
                    return QualityGameWarning + "。" + (menu.QualityModelNeedsInstall ? "按回车键可确认安装。" :
                        "按回车键可打开启用确认。");
                }
            }
            public override AccessibleStates State
            {
                get
                {
                    if (parent.GetChildCount() == 0) return AccessibleStates.Invisible;
                    var state = AccessibleStates.Focusable | AccessibleStates.Selectable;
                    if (menu.activeTier == tier) state |= AccessibleStates.Checked | AccessibleStates.Selected;
                    if (parent.GetFocused() == this) state |= AccessibleStates.Focused;
                    if (menu.LoadingTier == tier) state |= AccessibleStates.Busy;
                    if (Sealed || menu.ChangeTranslationTier == null) state |= AccessibleStates.Unavailable;
                    return state;
                }
            }
            public override void DoDefaultAction()
            {
                if (parent.GetChildCount() != 0) menu.RequestTier(tier);
            }
        }

        private sealed class QualityActionAccessibility : AccessibleObject
        {
            private readonly DockSettingsMenu menu;
            private readonly MenuItemAccessibility parent;

            internal QualityActionAccessibility(DockSettingsMenu menu, MenuItemAccessibility parent)
            {
                this.menu = menu;
                this.parent = parent;
            }

            public override string Name { get { return menu.QualityActionLabel; } }
            public override string Description { get { return QualityGameWarning; } }
            public override AccessibleRole Role { get { return AccessibleRole.PushButton; } }
            public override AccessibleObject Parent { get { return parent; } }
            public override Rectangle Bounds { get { return menu.QualityActionBounds(); } }
            public override string DefaultAction { get { return "执行"; } }
            public override AccessibleStates State
            {
                get
                {
                    if (parent.GetChildCount() != 3) return AccessibleStates.Invisible;
                    if (!menu.HasQualityModelEnableHandler) return AccessibleStates.Unavailable;
                    return AccessibleStates.Focusable | (parent.GetFocused() == this ? AccessibleStates.Focused : 0);
                }
            }
            public override void DoDefaultAction()
            {
                if (parent.GetChildCount() == 3) menu.InvokeQualityAction();
            }
        }

        private bool HasQualityModelEnableHandler { get { return QualityModelEnableRequested != null; } }

        protected override void Dispose(bool disposing)
        {
            if (disposing)
            {
                StopTracking();
                motion.Dispose();
                qualityHoverTimer.Dispose();
                if (shortcutHint != null) shortcutHint.Dispose();
                if (qualityFlyout != null) qualityFlyout.Dispose();
                if (frame != null) frame.Dispose();
                if (labelFont != null) labelFont.Dispose();
                if (detailFont != null) detailFont.Dispose();
            }
            base.Dispose(disposing);
        }
    }
}
