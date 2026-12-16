using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Win32.SafeHandles;
using CancellationTokenSource = System.Threading.CancellationTokenSource;

namespace ScreenText
{
    internal delegate bool LiveTargetReader(out LiveTarget target);
    internal delegate bool LiveFrameReader(LiveTarget target, out Bitmap bitmap, out ulong signature);

    internal sealed class TranslationWindow : Form
    {
        private const int SessionChangeMessage = 0x02B1;
        private const int DuplicateFramesBeforeBackoff = 3;
        private const int LiveRetryDelaySeconds = 2;
        private const int InlinePollMilliseconds = 40;
        private const int InlineSettleMilliseconds = 100;
        private const int InlineMaximumWaitMilliseconds = 300;
        private const int InlineUnchangedTextRefreshMilliseconds = 1000;
        private const int RecentFailureLimit = 10;
        private const int DefaultWorkerIdleMilliseconds = 12000;
        private const int FastWorkerIdleMilliseconds = 45000;
        private readonly Timer idleTimer = new Timer { Interval = DefaultWorkerIdleMilliseconds };
        private readonly Timer statusTimer = new Timer { Interval = 2800 };
        private readonly Timer gameCaptionTimer = new Timer { Interval = 250 };
        private LiveWindowCapture.SelectionForeground? gameCaptionSource;
        private readonly Timer liveTimer = new Timer { Interval = 200 };
        private readonly TranslationWorker worker;
        private readonly string failureLogPath;
        private readonly SubtitleWindow subtitle = new SubtitleWindow();
        private readonly SelectionHotkey selectionHotkey = new SelectionHotkey();
        private readonly LiveTargetReader liveTargetReader;
        private readonly LiveFrameReader liveFrameReader;
        private readonly bool nativeLive;
        private readonly TranslationSurface view;
        private readonly ToolTip statusTip = new ToolTip();
        private string selectedMinecraftInstance;
        private readonly ContextMenuStrip trayMenu;
        private readonly DockSettingsMenu settingsMenu = new DockSettingsMenu();
        private readonly NotifyIcon trayIcon;
        private readonly OverlayMove dockMove;
        private readonly LiveInlinePresentation inline = new LiveInlinePresentation();

        private CaptureRequest pending;
        private Rectangle workingArea;
        private Rectangle lastSelection;
        private Point? dockLocation;
        private Size dockRegionSize;
        private int dockRegionDiameter;
        private string lastTranslation = "";
        private FeedbackSnapshot latestSnapshot, captionSnapshot;
        private FeedbackSnapshot lastInlineTranslation;
        private bool exportingSnapshot;
        private BetaTestRecorder betaTest;
        private bool exportingBetaTest;
        private bool captionDismissed;
        private string lastLiveSource;
        private Dictionary<Rectangle, RegionText> priorRegionText;
        private System.Threading.EventWaitHandle liveTranslationCancellation;
        private LiveTarget? liveTarget;
        private int liveTargetDpi;
        private List<Rectangle> lastInlineObstructions;
        private ulong lastLiveSignature;
        private long nextLiveCapture;
        private long nextLiveRetry;
        private long inlineFrameChangedAt;
        private long lastInlineRequestAt;
        private Bitmap currentInlineFrame;
        private ulong currentInlineFrameSignature;
        private CaptureRequest verifiedInlineRequest;
        private ulong verifiedInlineSignature;
        private bool queuedInlineFrame;
        private int duplicateLiveFrames;
        private int liveCaptureMisses;
        private bool hasLiveSignature;
        private bool retriedLiveFrame;
        private bool liveFrameAwaitingResult;
        private bool liveSubtitlesOnly;
        private bool liveEnabled;
        private bool liveEntireMonitor;
        private bool livePaused;
        private bool capturingLive;
        private bool processingLive;
        private bool sessionNotifications;
        private bool sessionUnavailable;
        private bool placingDock;
        private bool dockLayerFailed;
        private IntPtr excludedDock;
        private bool selecting;
        private bool captionWhileDockHidden;
        private bool processing;
        private bool warming;
        private bool warmed;
        private bool switchingTier;
        private bool changingQualityComponent, closeAfterComponentChange;
        private TranslationTier? startingTier;
        private bool closing;
        private bool released;
        private bool hotkeyStarted;
        private int generation;
        private RegionSelector activeSelector;
        private CancellationTokenSource selectionCancellation;

        public TranslationWindow()
            : this(LiveWindowCapture.TryGetTarget, LiveWindowCapture.TryCapture, true)
        {
        }

        internal TranslationWindow(LiveTargetReader targetReader, LiveFrameReader frameReader,
                                   CandidateModels models = null, string failureLogPath = null)
            : this(targetReader, frameReader, false, models, failureLogPath)
        {
        }

        private TranslationWindow(LiveTargetReader targetReader, LiveFrameReader frameReader, bool nativeLive,
                                  CandidateModels models = null, string failureLogPath = null)
        {
            liveTargetReader = targetReader;
            liveFrameReader = frameReader;
            this.nativeLive = nativeLive;
            liveSubtitlesOnly = nativeLive && ReadLiveSubtitlePreference();
            liveTimer.Interval = InlineLive ? InlinePollMilliseconds : 200;
            this.failureLogPath = nativeLive ? LocalFailureLogPath() : failureLogPath;
            worker = new TranslationWorker(nativeLive ? CandidateModels.FromEnvironment() : models);
            Text = Program.ProductName;
            AccessibleName = "翻译停靠栏";
            StartPosition = FormStartPosition.Manual;
            FormBorderStyle = FormBorderStyle.None;
            ShowInTaskbar = false;
            TopMost = true;
            AutoScaleMode = AutoScaleMode.None;
            view = new TranslationSurface { Dock = DockStyle.Fill };
            BackColor = view.BackColor;
            Controls.Add(view);
            view.Select.Click += (sender, args) => PickRegion();
            view.LiveMode.Click += (sender, args) => SetLiveEnabled(!liveEnabled);
            view.Copy.Click += (sender, args) => CopyTranslation();
            view.Settings.Click += (sender, args) => ToggleSettings();
            view.Copy.Enabled = false;
            view.FrameChanged += (sender, args) => RefreshDockFrame();
            dockMove = new OverlayMove(view.MoveHandle, () => Location, MoveDock, moving =>
            {
                view.SetMoveMode(moving);
                if (moving)
                {
                    settingsMenu.Dismiss();
                    ClearStatus();
                }
            });

            settingsMenu.ExpandRequested += (sender, args) => subtitle.Expand();
            settingsMenu.HideRequested += (sender, args) => HideDock();
            settingsMenu.ExitRequested += (sender, args) => Close();
            settingsMenu.ChangeLiveScope = () =>
            {
                liveEntireMonitor = !liveEntireMonitor;
                if (liveEnabled) PauseLive(false);
                return liveEntireMonitor ? "当前屏幕" : "当前窗口";
            };
            settingsMenu.Dismissed += (sender, args) => view.SetSettingsOpen(false);
            settingsMenu.ChangeShortcut = ChangeShortcut;
            settingsMenu.ReadShortcut = () => selectionHotkey.Display;
            settingsMenu.ChangeTranslationTier = requested => ChangeTranslationTierAsync(requested);
            RefreshQualityModelMenu();
            settingsMenu.QualityModelEnableRequested += async (sender, args) =>
            {
                if (worker.CanManageQuality && !worker.QualityModelInstalled)
                    await ChangeQualityComponentAsync(false);
                else if (worker.EnableQualityModel())
                    RefreshQualityModelMenu();
                else
                    settingsMenu.IndicateQualityEnableFailure();
            };
            subtitle.DismissRequested += (sender, args) => DismissCaption();

            trayMenu = new ContextMenuStrip();
            gameCaptionTimer.Tick += (sender, args) =>
            {
                if (gameCaptionSource.HasValue && subtitle.IsPresented &&
                    LiveWindowCapture.IsSelectionForeground(gameCaptionSource.Value)) return;
                gameCaptionTimer.Stop();
                if (gameCaptionSource.HasValue) subtitle.Hide();
            };
            trayMenu.Items.Add("显示停靠栏", null, (sender, args) => RestoreWindow());
            trayMenu.Items.Add("圈选翻译", null, (sender, args) => PickRegion());
            if (nativeLive)
            {
                trayMenu.Items.Add("为本次运行指定 Minecraft 实例…", null, (sender, args) => ChooseMinecraftInstance());
                var subtitlesOnly = new ToolStripMenuItem("实时译文仅显示字幕") { Checked = liveSubtitlesOnly };
                subtitlesOnly.Click += (sender, args) =>
                {
                    liveSubtitlesOnly = !liveSubtitlesOnly;
                    liveTimer.Interval = InlineLive ? InlinePollMilliseconds : 200;
                    subtitlesOnly.Checked = liveSubtitlesOnly;
                    SaveLiveSubtitlePreference(liveSubtitlesOnly);
                    if (liveEnabled)
                    {
                        ResetLiveFrames();
                        lastLiveSource = null;
                        ClearCaptionResult();
                    }
                };
                trayMenu.Items.Add(subtitlesOnly);
            }
            if (worker.CanManageQuality)
            {
                var componentItem = trayMenu.Items.Add("安装 9B 扩展…", null, async (sender, args) =>
                    await ChangeQualityComponentAsync(worker.QualityModelInstalled));
                trayMenu.Opening += (sender, args) =>
                {
                    componentItem.Enabled = !changingQualityComponent && !switchingTier;
                    componentItem.Text = changingQualityComponent ? "正在处理 9B 扩展…" :
                        worker.QualityModelInstalled ? "移除 9B 扩展…" : "安装 9B 扩展…";
                };
            }
            var snapshotItem = trayMenu.Items.Add("导出本次排障快照", null, (sender, args) =>
            {
                if (ExportSnapshot(this, latestSnapshot)) ShowStatus("已导出排障快照");
            });
            trayMenu.Opening += (sender, args) => snapshotItem.Enabled = latestSnapshot != null && !exportingSnapshot;
#if BETA_PACKAGED || RELEASE_PACKAGED
            if (nativeLive) AddBetaTestMenu();
#endif
            trayMenu.Items.Add(new ToolStripSeparator());
            trayMenu.Items.Add("退出屏幕翻译", null, (sender, args) => Close());
            trayIcon = new NotifyIcon
            {
                Text = Program.ProductName,
                Icon = SystemIcons.Application,
                ContextMenuStrip = trayMenu
            };
            trayIcon.DoubleClick += (sender, args) => RestoreWindow();

            PlaceDock(Screen.FromPoint(Cursor.Position));
            idleTimer.Tick += (sender, args) =>
            {
                idleTimer.Stop();
                if (selecting || processing || warming || switchingTier)
                    return;
                ReleaseWorker("idle_timeout", idleTimer.Interval);
            };
            statusTimer.Tick += (sender, args) => ClearStatus();
            liveTimer.Tick += async (sender, args) => await PollLiveAsync();
            Shown += (sender, args) =>
            {
                trayIcon.Visible = true;
                if (nativeLive)
                {
                    hotkeyStarted = true;
                    AttachDesktopListeners();
                }
                PrepareTranslationTier();
            };
        }

        protected override bool ShowWithoutActivation { get { return true; } }

        protected override void OnHandleCreated(EventArgs args)
        {
            base.OnHandleCreated(args);
            if (hotkeyStarted && !closing)
                AttachDesktopListeners();
        }

        protected override void OnHandleDestroyed(EventArgs args)
        {
            selectionHotkey.Detach();
            if (sessionNotifications)
            {
                WTSUnRegisterSessionNotification(Handle);
                sessionNotifications = false;
            }
            base.OnHandleDestroyed(args);
        }

        private void AttachDesktopListeners()
        {
            if (!sessionNotifications)
                sessionNotifications = WTSRegisterSessionNotification(Handle, 0);
            AttachShortcut();
        }

        private void AttachShortcut()
        {
            selectionHotkey.Attach(Handle);
            view.SetShortcut(selectionHotkey.Display);
        }

        private string ChangeShortcut(Keys key)
        {
            string error = selectionHotkey.Change(key);
            if (error == null)
                view.SetShortcut(selectionHotkey.Display);
            return error;
        }

        protected override CreateParams CreateParams
        {
            get
            {
                var style = base.CreateParams;
                style.ExStyle |= LayeredWindow.Style;
                return style;
            }
        }

        protected override void OnVisibleChanged(EventArgs args)
        {
            base.OnVisibleChanged(args);
            if (Visible) RefreshDockFrame();
        }

        internal static Rectangle CalculateDockBounds(Rectangle area, int dpi)
        {
            int width = Math.Min(area.Width, Scale(TranslationSurface.DockSize.Width, dpi));
            int height = Math.Min(area.Height, Scale(TranslationSurface.DockSize.Height, dpi));
            int bottomGap = Math.Min(Scale(16, dpi), Math.Max(0, area.Height - height));
            return new Rectangle(area.Left + (area.Width - width) / 2,
                area.Bottom - height - bottomGap, width, height);
        }

        private static int Scale(int logical, int dpi)
        {
            return (logical * dpi + 48) / 96;
        }

        private void MoveDock(Point location, Point cursor)
        {
            dockLocation = location;
            PlaceDock(Screen.FromPoint(cursor), true);
        }

        private Rectangle DockBounds(Rectangle area, int dpi)
        {
            var bounds = CalculateDockBounds(area, dpi);
            if (dockLocation.HasValue)
                bounds.Location = OverlayMove.Clamp(dockLocation.Value, bounds.Size, area);
            return bounds;
        }

        private void PlaceDock(Screen screen, bool dragging = false)
        {
            if (placingDock)
                return;
            placingDock = true;
            try
            {
                if (!dragging && dockLocation.HasValue)
                    screen = Screen.FromRectangle(Bounds);
                workingArea = screen.WorkingArea;
                if (!IsHandleCreated || Screen.FromHandle(Handle).DeviceName != screen.DeviceName)
                    Bounds = DockBounds(workingArea, IsHandleCreated ? WindowDpi(Handle) : 96);

                int dpi = WindowDpi(Handle);
                var target = DockBounds(workingArea, dpi);
                if (Bounds != target)
                    Bounds = target;
                if (!dragging && dockLocation.HasValue)
                    dockLocation = Bounds.Location;
                if (dockLayerFailed) SetFallbackDockRegion(dpi);
            }
            finally { placingDock = false; }
        }

        private void RefreshDockFrame()
        {
            if (!Visible || closing || view == null || !IsHandleCreated || dockLayerFailed)
                return;
            var frame = view.RenderFrame();
            if (frame == null || frame.Size != ClientSize)
                return;
            if (!LayeredWindow.Present(Handle, frame, Bounds))
            {
                dockLayerFailed = true;
                SetLayeredWindowAttributes(Handle, 0, 255, 2);
                SetFallbackDockRegion(WindowDpi(Handle));
                view.Invalidate();
            }
        }

        private void SetFallbackDockRegion(int dpi)
        {
            int diameter = Math.Min(Math.Min(Width, Height), Scale(2 * TranslationSurface.CornerRadius, dpi));
            if (diameter <= 0 || (Region != null && dockRegionSize == Size && dockRegionDiameter == diameter))
                return;
            using (var rim = new GraphicsPath())
            {
                rim.AddArc(0, 0, diameter, diameter, 180, 90);
                rim.AddArc(Width - diameter, 0, diameter, diameter, 270, 90);
                rim.AddArc(Width - diameter, Height - diameter, diameter, diameter, 0, 90);
                rim.AddArc(0, Height - diameter, diameter, diameter, 90, 90);
                rim.CloseFigure();
                var previous = Region;
                Region = new Region(rim);
                if (previous != null)
                    previous.Dispose();
                dockRegionSize = Size;
                dockRegionDiameter = diameter;
            }
        }

        internal static int WindowDpi(IntPtr window)
        {
            try
            {
                uint dpi = GetDpiForWindow(window);
                if (dpi != 0)
                    return (int)dpi;
            }
            catch (EntryPointNotFoundException) { }
            return 96;
        }

        internal void RequestRestore()
        {
            try { BeginInvoke((Action)RestoreWindow); }
            catch (InvalidOperationException) { }
        }

        private void RestoreWindow()
        {
            if (closing || IsDisposed)
                return;
            if (selecting)
            {
                CancelSelection();
                return;
            }
            PlaceDock(Visible ? Screen.FromRectangle(Bounds) : Screen.FromPoint(Cursor.Position));
            gameCaptionSource = null;
            gameCaptionTimer.Stop();
            Show();
            PresentSubtitle();
            Activate();
            view.Select.Focus();
        }

        private void HideDock()
        {
            captionWhileDockHidden = false;
            SetLiveEnabled(false);
            settingsMenu.Dismiss();
            dockMove.Cancel();
            ClearStatus();
            subtitle.Hide();
            Hide();
        }

        private void ToggleSettings()
        {
            if (settingsMenu.Visible)
            {
                settingsMenu.Dismiss();
                return;
            }
            ClearStatus();
            dockMove.Cancel();
            RefreshQualityModelMenu();
            settingsMenu.ShowNear(Bounds, workingArea, WindowDpi(Handle), selectionHotkey.Display,
                                  subtitle.CanExpand, view.Settings.RectangleToScreen(view.Settings.ClientRectangle),
                                  nativeLive && liveEnabled, liveEntireMonitor ? "当前屏幕" : "当前窗口",
#if BETA_PACKAGED || RELEASE_PACKAGED
                                  null, null);
#else
                                  worker.ActiveTier, startingTier);
#endif
            view.SetSettingsOpen(settingsMenu.Visible);
            if (nativeLive && liveEnabled && settingsMenu.Visible)
                LiveWindowCapture.SetCaptureExclusion(settingsMenu.Handle, true);
        }

        private async void PrepareTranslationTier()
        {
            var requested = worker.PreferredTier;
            if (!requested.HasValue) return;
            if (requested == TranslationTier.Fast && worker.UseFastTierOnDemand())
            {
                settingsMenu.SetInitialTier(null, TranslationTier.Fast);
                return;
            }
            startingTier = requested;
            switchingTier = true;
            try
            {
                bool ready = await worker.ActivateTierAsync(requested.Value, false);
                if (!ready && !closing && requested == TranslationTier.Quality)
                {
                    startingTier = TranslationTier.Fast;
                    settingsMenu.SetInitialTier(startingTier, null);
                    await worker.ActivateTierAsync(TranslationTier.Fast, true);
                }
            }
            finally
            {
                switchingTier = false;
                startingTier = null;
                if (!closing)
                {
                    var active = worker.ActiveTier;
                    settingsMenu.SetInitialTier(null, active);
                    if (!active.HasValue) ShowStatus("候选模型加载失败，已恢复原有离线引擎。");
                    else if (active != requested) ShowStatus("质量模型加载失败，已启用快速挡。");
                    StartIdleTimerIfReady();
                }
            }
        }

        private async Task<bool> ChangeTranslationTierAsync(TranslationTier requested, bool duringComponentChange = false)
        {
            if (switchingTier || (changingQualityComponent && !duringComponentChange) || closing || selecting ||
                (processing && !processingLive))
            {
                ShowStatus("请等待当前操作完成后再切换挡位。");
                return false;
            }
            switchingTier = true;
            idleTimer.Stop();
            if (liveEnabled)
            {
                ResetLiveFrames();
                lastLiveSource = null;
            }
            try
            {
                bool changed = await worker.ActivateTierAsync(requested, true);
                if (!closing && !changed)
                {
                    if (worker.ActiveTier.HasValue)
                        ShowStatus("切换失败，已恢复原挡位。");
                    else
                    {
                        settingsMenu.SetTierUnavailable();
                        ShowStatus("候选模型加载失败，已恢复原有离线引擎。");
                    }
                }
                return changed;
            }
            finally
            {
                switchingTier = warmed = false;
                StartIdleTimerIfReady();
            }
        }

        private void RefreshQualityModelMenu()
        {
            settingsMenu.QualityModelNeedsInstall = worker.CanManageQuality && !worker.QualityModelInstalled;
            settingsMenu.QualityModelEnabled = worker.QualityModelEnabled;
        }

        private async Task ChangeQualityComponentAsync(bool remove)
        {
            if (closing || changingQualityComponent || switchingTier || selecting || (processing && !processingLive))
            {
                ShowStatus("请等待当前操作完成后再管理 9B 扩展。");
                return;
            }

            changingQualityComponent = true;
            settingsMenu.Dismiss();
            try
            {
                if (remove)
                {
                    var confirm = MessageBox.Show(this, "移除本机的 9B 权重？之后可从离线介质重新安装。",
                        "移除 9B 扩展", MessageBoxButtons.YesNo, MessageBoxIcon.Question, MessageBoxDefaultButton.Button2);
                    if (confirm != DialogResult.Yes) return;
                    if (worker.ActiveTier == TranslationTier.Quality &&
                        !await ChangeTranslationTierAsync(TranslationTier.Fast, true)) return;
                    if (closing) return;
                    await Task.Run(new Func<Task>(worker.RemoveQualityModelAsync));
                    ShowStatus("已移除 9B 扩展。");
                }
                else
                {
                    string source = worker.QualityMediaSource;
                    if (!File.Exists(source))
                    {
                        using (var picker = new OpenFileDialog { Title = "选择离线介质中的 9B 安装文件",
                            Filter = "9B 模型|" + QualityModelComponent.FileName, CheckFileExists = true,
                            RestoreDirectory = true })
                        {
                            if (picker.ShowDialog(this) != DialogResult.OK) return;
                            source = picker.FileName;
                        }
                    }
                    ShowStatus("正在复制并校验 9B 权重…");
                    await Task.Run(() => worker.InstallQualityModel(source));
                    ShowStatus("9B 已安装，可在设置中选择质量挡。");
                }
            }
            catch (Exception error)
            {
                if (!(error is IOException || error is InvalidDataException || error is UnauthorizedAccessException ||
                      error is SecurityException || error is InvalidOperationException)) throw;
                if (!closing) MessageBox.Show(this, error.Message, "9B 扩展操作失败", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            }
            finally
            {
                changingQualityComponent = false;
                if (!closing)
                {
                    RefreshQualityModelMenu();
                    if (closeAfterComponentChange) Close();
                }
            }
        }

        private void CopyTranslation()
        {
            if (lastTranslation.Length == 0 || liveFrameAwaitingResult)
                return;
            try
            {
                Clipboard.SetText(lastTranslation);
                ShowStatus("已复制译文");
            }
            catch (ExternalException)
            {
                ShowStatus("暂时无法复制，请重试。");
            }
        }

        private bool CanPresentSubtitle
        {
            get { return (Visible || captionWhileDockHidden) && !selecting && !captionDismissed && !liveFrameAwaitingResult; }
        }

        private void PresentSubtitle()
        {
            view.Copy.Enabled = lastTranslation.Length != 0 && !liveFrameAwaitingResult;
            if (CanPresentSubtitle)
            {
                if (gameCaptionSource.HasValue && !LiveWindowCapture.IsSelectionForeground(gameCaptionSource.Value))
                {
                    gameCaptionTimer.Stop();
                    subtitle.Hide();
                    return;
                }
                Rectangle area, anchor;
                SubtitleAnchors(out area, out anchor);
                var result = captionSnapshot;
                Func<IWin32Window, bool> export = null;
                Action retry = null;
                if (result != null) export = owner => ExportSnapshot(owner, result);
                if (result != null && result.CanRetry) retry = () => RetryTranslation(result);
                subtitle.SetResult(result == null ? lastTranslation : result.InlineCaption ?? result.CaptionText,
                                   area, anchor, lastSelection, result == null ? null : result.Original,
                                   export, lastTranslation.Length != 0, retry,
                                   expandedText: result == null || result.InlineCaption == null ? null : result.PublishedTranslation,
                                   passiveGameCaption: gameCaptionSource.HasValue);
                if (gameCaptionSource.HasValue && subtitle.IsPresented) gameCaptionTimer.Start();
            }
        }

        private void ClearCaptionResult()
        {
            captionSnapshot = null;
            lastTranslation = "";
            PresentSubtitle();
        }

        private void PublishFeedback(FeedbackSnapshot result, string errorCode = null, string errorMessage = null,
                                     bool showCaption = true, Stopwatch requestClock = null)
        {
            result.ErrorCode = errorCode;
            result.ErrorMessage = errorMessage;
            if (requestClock != null) result.ProcessingMilliseconds = requestClock.ElapsedMilliseconds;
            if (result.Status == null)
                result.Status = errorCode == null ? "complete" : errorCode == "no_text" && result.IsLive
                    ? "no_text" : "failed";
            if (result.FailureStage == null && errorCode != null)
                result.FailureStage = errorCode == "no_text" ? "ocr_empty" : "capture";
            latestSnapshot = result;
            captionSnapshot = showCaption ? result : null;
            liveFrameAwaitingResult = false;
            string translation = result.PublishedTranslation ?? "";
            if (showCaption && (errorCode != null || result.Status == "partial" || !result.IsLive ||
                lastTranslation != translation))
                captionDismissed = false;
            lastTranslation = translation;
            PresentSubtitle();
            if (requestClock != null && translation.Length != 0)
            {
                result.FirstReadableMilliseconds = requestClock.ElapsedMilliseconds;
                if (result.Status == "complete") result.FullPresentedMilliseconds = result.FirstReadableMilliseconds;
            }
            RecordBetaResult(result, translation.Length != 0 && showCaption && CanPresentSubtitle);
            if (result.Status == "failed") RecordFailure(result);
        }

        private void AddBetaTestMenu()
        {
            var menu = new ToolStripMenuItem("测试记录");
            var start = menu.DropDownItems.Add("开始测试", null, (sender, args) =>
            {
                try { betaTest = new BetaTestRecorder(BetaTestRecorder.LocalDirectory()); }
                catch (Exception error)
                {
                    if (!BetaTestRecorder.IsFileError(error)) throw;
                    ShowBetaTestMessage("无法开启测试记录。请检查本机存储空间和写入权限。");
                }
            });
            var mark = menu.DropDownItems.Add("标记当前结果（含原文和译文）", null, (sender, args) =>
            {
                var result = latestSnapshot;
                if (!CanMarkBetaResult(result)) return;
                var original = result.DisplaySource ?? result.Original;
                bool includeSource, includeTranslation;
                if (!ReviewDiagnosticText(this, original, result.Translation, out includeSource, out includeTranslation)) return;
                result.TestMarked = betaTest.Mark(result.TestRequest, includeSource ? original : null,
                    includeTranslation ? result.Translation : null);
                if (!result.TestMarked) ShowBetaTestMessage("无法保存标记。已写入的记录仍可导出。");
            });
            var end = menu.DropDownItems.Add("结束并导出…", null, async (sender, args) => await ExportBetaTestAsync(false));
            var recover = menu.DropDownItems.Add("导出未导出的记录…", null, async (sender, args) => await ExportBetaTestAsync(true));
            EventHandler refresh = (sender, args) =>
            {
                bool active = betaTest != null && betaTest.IsActive;
                bool enabled = !closing && !selecting && !exportingBetaTest;
                menu.Text = active ? "测试记录（进行中）" : betaTest != null && betaTest.WriteFailed
                    ? "测试记录（写入失败）" : "测试记录";
                start.Enabled = enabled && !active;
                mark.Enabled = enabled && CanMarkBetaResult(latestSnapshot);
                end.Enabled = enabled && active;
                recover.Enabled = enabled && BetaTestRecorder.RecoverableJournals(BetaTestRecorder.LocalDirectory()).Length != 0;
            };
            trayMenu.Opening += (sender, args) => refresh(sender, args);
            menu.DropDownOpening += refresh;
            menu.DropDownItems.Add("打开本机记录目录", null, (sender, args) =>
            {
                try
                {
                    var directory = BetaTestRecorder.LocalDirectory();
                    if (string.IsNullOrEmpty(directory)) throw new IOException();
                    var parent = Directory.CreateDirectory(directory).Parent;
                    Process.Start(new ProcessStartInfo(parent.FullName) { UseShellExecute = true });
                }
                catch (Exception error)
                {
                    if (!BetaTestRecorder.IsFileError(error) && !(error is System.ComponentModel.Win32Exception)) throw;
                    ShowBetaTestMessage("无法打开本机记录目录。");
                }
            });
            trayMenu.Items.Add(menu);
        }

        private bool CanMarkBetaResult(FeedbackSnapshot result)
        {
            return result != null && betaTest != null && result.TestSession == betaTest && result.TestRequest != 0 &&
                betaTest.IsActive && result.TestResultRecorded && !result.TestMarked &&
                (!string.IsNullOrWhiteSpace(result.DisplaySource ?? result.Original) || !string.IsNullOrWhiteSpace(result.Translation));
        }

        private async Task ExportBetaTestAsync(bool recover)
        {
            if (closing || selecting || exportingBetaTest) return;
            var recording = betaTest;
            if (!recover && (recording == null || !recording.IsActive)) return;
            string[] journals = recover ? BetaTestRecorder.RecoverableJournals(BetaTestRecorder.LocalDirectory()) :
                new[] { recording.JournalPath };
            if (journals.Length == 0) return;
            exportingBetaTest = true;
            try
            {
                using (var picker = new SaveFileDialog
                {
                    Title = recover ? "导出未导出的测试记录" : "结束并导出测试记录",
                    Filter = "ZIP 文件 (*.zip)|*.zip",
                    DefaultExt = "zip",
                    FileName = "离线翻译-测试记录-" + DateTime.Now.ToString("yyyyMMdd-HHmmss") + ".zip",
                    RestoreDirectory = true
                })
                {
                    if (picker.ShowDialog(this) != DialogResult.OK || closing) return;
                    if (!recover) recording.Stop("export");
                    string destination = picker.FileName;
                    bool cleared = await Task.Run(() => BetaTestRecorder.Export(destination, journals));
                    if (closing) return;
                    if (cleared) ShowStatus("已导出测试记录");
                    else ShowBetaTestMessage("已导出 ZIP。本机记录未能清除。");
                }
            }
            catch (Exception error)
            {
                if (!BetaTestRecorder.IsFileError(error)) throw;
                if (!closing) ShowBetaTestMessage("无法导出 ZIP。已写入的记录仍可导出，请换个位置重试。");
            }
            finally { exportingBetaTest = false; }
        }

        private void ShowBetaTestMessage(string message)
        {
            MessageBox.Show(this, message, "测试记录", MessageBoxButtons.OK, MessageBoxIcon.Warning);
        }

        private void BeginBetaRequest(FeedbackSnapshot result, long startedAt, string trigger)
        {
            var recording = betaTest;
            if (recording == null) return;
            result.TestRequest = recording.BeginRequest(result.Mode, startedAt, trigger);
            if (result.TestRequest == 0) return;
            result.TestSession = recording;
            result.TestStartedAt = startedAt;
        }

        private static void RecordBetaResult(FeedbackSnapshot result, bool presented, string status = null)
        {
            var recording = result.TestSession;
            if (recording == null || !recording.IsActive || result.TestResultRecorded) return;
            long finished = Stopwatch.GetTimestamp();
            var performance = result.Performance;
            result.TestResultRecorded = recording.Append("request_finished", new
            {
                request = result.TestRequest,
                mode = result.Mode,
                status = status ?? result.Status,
                model_tier = result.ModelTier,
                backend = SafeBetaBackend(performance == null ? null : performance.backend),
                translation_path = result.TestTranslationPath ??
                    (performance != null && performance.backend == null && performance.decode_calls == 0 ? "rules" : null),
                ocr_fallback = result.TestOcrFallback,
                error_code = result.ErrorCode,
                failure_stage = SafeFailureStage(result.FailureStage ?? (performance == null ? null : performance.failure_stage), null),
                recovered_from_stage = SafeFailureStage(performance == null ? null : performance.recovered_from_stage, null),
                startup_failure_stage = SafeFailureStage(performance == null ? null : performance.startup_failure_stage, null),
                device_probe_status = SafeBetaProbeStatus(performance == null ? null : performance.device_probe_status),
                first_output_after_start_ms = presented ? (long?)recording.SinceStart(finished) : null,
                first_output_after_app_start_ms = presented ? (long?)recording.SinceAppStart(finished) : null,
                timing_ms = new
                {
                    queued = result.QueueMilliseconds,
                    ocr = result.OcrMilliseconds,
                    translation = result.TranslationMilliseconds,
                    start_to_result = BetaTestRecorder.MillisecondsBetween(result.TestStartedAt, finished),
                    first_readable = presented ? (long?)BetaTestRecorder.MillisecondsBetween(result.TestStartedAt, finished) : null,
                    model_load = performance == null ? null : performance.model_load_ms,
                    python_process_start = performance == null ? null : performance.host_python_process_start_ms,
                    worker_init = performance == null ? null : performance.worker_init_ms,
                    device_probe = performance == null ? null : performance.device_probe_ms,
                    server_ready = performance == null ? null : performance.server_ready_ms,
                    prewarm = performance == null ? null : performance.prewarm_ms,
                    decode = performance == null ? null : performance.decode_ms,
                    prompt = performance == null ? null : performance.prompt_ms,
                    cleanup = performance == null ? null : performance.cleanup_ms
                },
                start_attempts = performance == null ? null : performance.start_attempts
            });
        }

        private static string SafeBetaBackend(string backend)
        {
            switch (backend)
            {
                case "cpu": case "cuda": case "vulkan": return backend;
                default: return null;
            }
        }

        private static string SafeBetaProbeStatus(string status)
        {
            switch (status)
            {
                case "available": case "unavailable": case "failed": case "timeout": return status;
                default: return null;
            }
        }

        private void RetryTranslation(FeedbackSnapshot result)
        {
            if (closing || selecting || exportingSnapshot || exportingBetaTest || switchingTier || !ReferenceEquals(result, captionSnapshot) ||
                result == null || !result.CanRetry)
                return;
            if (result.IsLive)
            {
                if (!liveEnabled || liveFrameAwaitingResult) return;
                subtitle.Collapse();
                hasLiveSignature = false;
                nextLiveCapture = 0;
                return;
            }
            if (processing) return;
            ShowStatus("正在重试翻译。");
            var request = new CaptureRequest(result, ++generation);
            BeginBetaRequest(request.Feedback, Stopwatch.GetTimestamp(), "retry");
            QueueRequest(request);
        }

        private bool ExportSnapshot(IWin32Window owner, FeedbackSnapshot result)
        {
            if (result == null || exportingSnapshot || selecting || closing) return false;
            exportingSnapshot = true;
            try
            {
                bool includeSource, includeTranslation;
                if (!ReviewDiagnosticText(owner, result.Original, result.Translation, out includeSource, out includeTranslation)) return false;
                using (var dialog = new SaveFileDialog
                {
                    Title = "导出本次排障快照",
                    Filter = "JSON 文件 (*.json)|*.json",
                    FileName = "离线翻译-排障快照-" + DateTime.Now.ToString("yyyyMMdd-HHmmss-fff") + ".json",
                    DefaultExt = "json",
                    RestoreDirectory = true
                })
                {
                    if (dialog.ShowDialog(owner) != DialogResult.OK || closing) return false;
                    result.SaveSelected(dialog.FileName, includeSource, includeTranslation);
                    return true;
                }
            }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
            catch (SecurityException) { }
            finally { exportingSnapshot = false; }
            MessageBox.Show(owner, "无法保存排障快照，请换个位置重试。", Program.ProductName,
                            MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return false;
        }

        private static bool ReviewDiagnosticText(IWin32Window owner, string source, string translation,
                                                  out bool includeSource, out bool includeTranslation)
        {
            using (var dialog = new Form { Text = "确认保存内容", StartPosition = FormStartPosition.CenterParent,
                MinimizeBox = false, MaximizeBox = false, ShowInTaskbar = false, TopMost = true,
                ClientSize = new Size(510, 340), MinimumSize = new Size(360, 300), AutoScaleMode = AutoScaleMode.Dpi })
            using (var layout = new TableLayoutPanel { Dock = DockStyle.Fill, Padding = new Padding(12), RowCount = 5, ColumnCount = 1 })
            {
                dialog.Controls.Add(layout);
                layout.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
                var checks = new List<CheckBox>();
                foreach (var pair in new[] { new[] { "附上 OCR 原文", source }, new[] { "附上译文", translation } })
                {
                    var available = !string.IsNullOrEmpty(pair[1]);
                    var check = new CheckBox { Text = pair[0], AutoSize = true, Enabled = available, Checked = available };
                    var preview = new TextBox { Text = (pair[1] ?? "").Replace("\r\n", "\n").Replace("\n", "\r\n"),
                        Dock = DockStyle.Fill, ReadOnly = true, Multiline = true, ScrollBars = ScrollBars.Vertical };
                    check.CheckedChanged += (sender, args) => preview.Enabled = check.Checked;
                    layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
                    layout.RowStyles.Add(new RowStyle(SizeType.Percent, 50));
                    layout.Controls.Add(check, 0, checks.Count * 2);
                    layout.Controls.Add(preview, 0, checks.Count * 2 + 1);
                    checks.Add(check);
                }
                var buttons = new FlowLayoutPanel { FlowDirection = FlowDirection.RightToLeft, Dock = DockStyle.Fill, AutoSize = true };
                var save = new Button { Text = "继续保存", AutoSize = true, DialogResult = DialogResult.OK };
                var cancel = new Button { Text = "取消", AutoSize = true, DialogResult = DialogResult.Cancel };
                buttons.Controls.Add(save);
                buttons.Controls.Add(cancel);
                layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
                layout.Controls.Add(buttons, 0, 4);
                dialog.AcceptButton = save;
                dialog.CancelButton = cancel;
                bool accepted = dialog.ShowDialog(owner) == DialogResult.OK;
                includeSource = accepted && checks[0].Checked;
                includeTranslation = accepted && checks[1].Checked;
                return accepted;
            }
        }

        private void DismissCaption()
        {
            captionDismissed = true;
            subtitle.Hide();
            // Suppress any result already in flight and keep the source of the dismissed text
            // so an unchanged live view does not immediately bring it back.
            if (liveEnabled)
            {
                bool keepSignature = hasLiveSignature && !liveFrameAwaitingResult;
                ResetLiveFrames(preserveInline: keepSignature);
                hasLiveSignature = keepSignature;
            }
        }

        private void SubtitleAnchors(out Rectangle area, out Rectangle anchor)
        {
            Screen source = liveTarget.HasValue ? Screen.FromRectangle(liveTarget.Value.Bounds) :
                            lastSelection.IsEmpty ? Screen.FromRectangle(workingArea) :
                            Screen.FromRectangle(lastSelection);
            area = source.WorkingArea;
            anchor = CalculateDockBounds(area, liveTarget.HasValue ? WindowDpi(liveTarget.Value.Handle) : WindowDpi(Handle));
        }

        private void ShowStatus(string message)
        {
            if (!Visible || closing || selecting)
                return;
            ClearStatus();
            if (string.IsNullOrEmpty(message))
                return;
            int dpi = Math.Max(1, Width * 96 / TranslationSurface.DockSize.Width);
            statusTip.Show(message, view, new Point(Scale(12, dpi), -Scale(31, dpi)), statusTimer.Interval);
            statusTimer.Start();
        }

        private void ClearStatus()
        {
            statusTimer.Stop();
            statusTip.Hide(view);
        }

        protected override bool ProcessCmdKey(ref Message message, Keys keyData)
        {
            if (dockMove.HandleKey(keyData))
                return true;
            if (keyData == (Keys.Control | Keys.C) && view.Copy.Enabled)
            {
                CopyTranslation();
                return true;
            }
            if (keyData == (Keys.Control | Keys.Down) && subtitle.CanExpand)
            {
                subtitle.Expand();
                return true;
            }
            if (keyData == Keys.Escape && (dockMove.Cancel() || subtitle.CancelMove() || subtitle.Collapse()))
                return true;
            return base.ProcessCmdKey(ref message, keyData);
        }

        protected override void WndProc(ref Message message)
        {
            if (message.Msg == 0x0021 && view != null &&
                view.LiveMode.Bounds.Contains(view.PointToClient(Cursor.Position)))
            {
                message.Result = new IntPtr(3); // MA_NOACTIVATE still delivers the click.
                return;
            }
            base.WndProc(ref message);
            if (closing || view == null)
                return;
            if (selectionHotkey.Matches(message) && !settingsMenu.IsRecordingShortcut)
                PickRegion(fromHotkey: true);
            if (message.Msg == SessionChangeMessage)
            {
                int change = message.WParam.ToInt32();
                if (change == 0x02 || change == 0x04 || change == 0x07)
                {
                    sessionUnavailable = true;
                    CancelSelection();
                    if (liveEnabled)
                    {
                        PauseLive(false);
                        StopLiveExchange("session_unavailable");
                    }
                }
                else if (change == 0x01 || change == 0x03 || change == 0x08)
                    sessionUnavailable = false;
            }
            if ((message.Msg == 0x007E || message.Msg == 0x001A || message.Msg == 0x02E0) &&
                Visible && !selecting && !placingDock)
            {
                if (liveEnabled && (message.Msg == 0x007E || message.Msg == 0x02E0))
                {
                    ResetLiveFrames();
                    lastLiveSource = null;
                    ClearCaptionResult();
                }
                PlaceDock(Screen.FromRectangle(Bounds));
                if (lastTranslation.Length != 0)
                {
                    Rectangle area, anchor;
                    SubtitleAnchors(out area, out anchor);
                    subtitle.Reposition(area, anchor, lastSelection);
                }
            }
        }

        private async void PickRegion(bool fromHotkey = false)
        {
            if (selecting || exportingSnapshot || exportingBetaTest || closing)
                return;
            if (switchingTier)
            {
                ShowStatus("正在加载翻译模型，请稍候。");
                return;
            }

            var foreground = default(LiveWindowCapture.SelectionForeground);
            bool hasSource = !fromHotkey || LiveWindowCapture.TryReadSelectionForeground(out foreground);
            bool fullScreen = !foreground.FullscreenBounds.IsEmpty;
            bool dockWasVisible = Visible;
            selecting = true;
            SetLiveEnabled(false, keepIdleWorker: true);
            idleTimer.Stop();
            var captureClock = Stopwatch.StartNew();
            long captureStarted = Stopwatch.GetTimestamp();
            Rectangle selection = Rectangle.Empty;
            Bitmap frame = null;
            string error = null;
            string captureError = fullScreen ? "无法取得全屏画面，请在游戏的窗口或无边框模式下重试。" :
                "无法取得当前画面，请切到要翻译的窗口后重试。";
            try
            {
                settingsMenu.Dismiss();
                dockMove.Cancel();
                trayMenu.Close();
                ClearStatus();
                subtitle.Hide();
                if (!fullScreen) Hide();
                var bounds = fullScreen ? foreground.FullscreenBounds : SystemInformation.VirtualScreen;
                Bitmap screenshot = null;
                bool cancelled = false;
                var minecraftFailure = MinecraftSelectionFallback.FailureStage.None;
                if (hasSource && CanCaptureSelection(fromHotkey, foreground))
                {
                    if (fullScreen && LiveWindowCapture.CanCaptureWindow(foreground.Handle))
                    {
                        using (var cancel = new CancellationTokenSource())
                        {
                            selectionCancellation = cancel;
                            try
                            {
                                screenshot = await WindowSelectionCapture.TryCaptureAsync(foreground.Handle, bounds.Size,
                                    cancel.Token, foreground);
                                if (fromHotkey && screenshot == null && !cancel.IsCancellationRequested &&
                                    LiveWindowCapture.IsSelectionForeground(foreground) &&
                                    LiveWindowCapture.CanCaptureWindow(foreground.Handle))
                                    screenshot = await Task.Run(() => MinecraftSelectionFallback.TryCapture(foreground,
                                        bounds.Size, cancel.Token, out minecraftFailure, selectedMinecraftInstance,
                                        message => BeginInvoke((Action)(() =>
                                        {
                                            if (closing || !selecting || cancel.IsCancellationRequested ||
                                                !LiveWindowCapture.IsSelectionForeground(foreground)) return;
                                            System.Media.SystemSounds.Asterisk.Play();
                                            trayIcon.ShowBalloonTip(5000, "全屏圈选", message +
                                                "，保持游戏在前台即可。", ToolTipIcon.Info);
                                        }))));
                                cancelled = cancel.IsCancellationRequested;
                            }
                            finally { selectionCancellation = null; }
                        }
                    }
                    else if (!fullScreen)
                    {
                        DwmFlush();
                        if (CanCaptureSelection(fromHotkey, foreground)) screenshot = ScreenReader.Capture(bounds);
                    }
                }

                using (screenshot)
                {
                    if (!closing && !cancelled)
                    {
                        if (hasSource && !CanCaptureSelection(fromHotkey, foreground))
                            error = "前台窗口已切换，请回到要翻译的窗口后重试。";
                        else if (screenshot == null || (fullScreen && !LiveWindowCapture.CanCaptureWindow(foreground.Handle)))
                        {
                            switch (minecraftFailure)
                            {
                                case MinecraftSelectionFallback.FailureStage.Instance:
                                    error = "无法确认 Minecraft 实例。请在托盘菜单指定游戏目录，再回游戏圈选。";
                                    break;
                                case MinecraftSelectionFallback.FailureStage.ScreenshotKey:
                                    error = "无法读取可用的 Minecraft 截图键，请检查游戏的截图键设置。";
                                    break;
                                case MinecraftSelectionFallback.FailureStage.ModifiersHeld:
                                    error = "未取得新截图。请松开组合键，听到提示音后单按游戏截图键。";
                                    break;
                                case MinecraftSelectionFallback.FailureStage.KeyPostAccessDenied:
                                    error = "Windows 限制自动按键，本次未收到手动截图。请重新圈选，听到提示音后按游戏截图键。";
                                    break;
                                case MinecraftSelectionFallback.FailureStage.KeyMappingUnavailable:
                                case MinecraftSelectionFallback.FailureStage.KeyPostQueueFull:
                                case MinecraftSelectionFallback.FailureStage.KeyPostFailed:
                                    error = "自动按键未送达，本次未收到游戏截图。请重新圈选，听到提示音后按游戏截图键。";
                                    break;
                                case MinecraftSelectionFallback.FailureStage.NewImage:
                                    error = "未取得本次 Minecraft 截图，请改用无边框模式。";
                                    break;
                                case MinecraftSelectionFallback.FailureStage.ForegroundChanged:
                                case MinecraftSelectionFallback.FailureStage.KeyPostInvalidWindow:
                                    error = "前台窗口已切换，请回到要翻译的窗口后重试。";
                                    break;
                                default:
                                    error = captureError;
                                    break;
                            }
                        }
                        else
                        {
                            using (var selector = new RegionSelector(bounds, screenshot, fullscreenGame: fullScreen))
                            {
                                activeSelector = selector;
                                selector.Shown += (sender, args) => PrewarmForSelection();
                                var decision = fullScreen ? await selector.ShowForGameAsync(foreground) : selector.ShowDialog();
                                if (decision == DialogResult.OK && !closing &&
                                    (!fullScreen || LiveWindowCapture.IsSelectionForeground(foreground)))
                                {
                                    captureStarted = Stopwatch.GetTimestamp();
                                    selection = selector.Selection;
                                    var crop = selection;
                                    crop.Offset(-bounds.X, -bounds.Y);
                                    frame = ScreenReader.Crop(screenshot, crop, 2048);
                                }
                            }
                        }
                    }
                }
            }
            catch (Exception)
            {
                error = captureError;
            }
            finally
            {
                activeSelector = null;
                selecting = false;
            }

            if (closing)
            {
                if (frame != null)
                    frame.Dispose();
                return;
            }
            if (dockWasVisible && !fullScreen)
            {
                PlaceDock(frame != null ? Screen.FromRectangle(selection) : Screen.FromRectangle(Bounds));
                Show();
            }
            if (frame != null && fullScreen && !LiveWindowCapture.IsSelectionForeground(foreground))
            {
                frame.Dispose();
                frame = null;
            }
            if (frame != null)
            {
                gameCaptionSource = fullScreen ? (LiveWindowCapture.SelectionForeground?)foreground : null;
                captionWhileDockHidden = !dockWasVisible;
                lastSelection = selection;
                QueueSelection(frame, captureStarted);
            }
            else
            {
                if (error != null)
                {
                    gameCaptionSource = fullScreen ? (LiveWindowCapture.SelectionForeground?)foreground : null;
                    captionWhileDockHidden = !dockWasVisible;
                    lastSelection = selection.IsEmpty ? foreground.FullscreenBounds : selection;
                    var result = new FeedbackSnapshot(null, selection, Size.Empty);
                    BeginBetaRequest(result, captureStarted, "selection");
                    PublishFeedback(result, "capture_failed", error, requestClock: captureClock);
                }
                else
                    PresentSubtitle();
                StartIdleTimerIfReady();
            }
        }

        private bool CanCaptureSelection(bool fromHotkey, LiveWindowCapture.SelectionForeground foreground)
        {
            if (sessionUnavailable) return false;
            if (!fromHotkey) return true;
            if (!foreground.IsOwnWindow) return LiveWindowCapture.IsSelectionForeground(foreground);
            LiveWindowCapture.SelectionForeground current;
            return LiveWindowCapture.TryReadSelectionForeground(out current) && current.FullscreenBounds.IsEmpty;
        }

        private void CancelSelection()
        {
            if (selectionCancellation != null) selectionCancellation.Cancel();
            if (activeSelector != null) activeSelector.CancelSelection(!closing && !sessionUnavailable);
        }

        private void QueueCapture(Bitmap frame)
        {
            QueueSelection(frame, Stopwatch.GetTimestamp());
        }

        private void QueueSelection(Bitmap frame, long startedAt)
        {
            SetLiveEnabled(false, keepIdleWorker: true);
            latestSnapshot = null;
            ClearCaptionResult();
            var request = new CaptureRequest(frame, ++generation, null, selection: lastSelection);
            BeginBetaRequest(request.Feedback, startedAt, "selection");
            QueueRequest(request);
        }

        private void QueueRequest(CaptureRequest request)
        {
            idleTimer.Stop();
            DiscardPendingCapture();
            pending = request;
            view.SetBusy(!request.Target.HasValue);
            ProcessPendingCaptures();
        }

        internal void SetLiveEnabled(bool enabled, bool keepIdleWorker = false)
        {
            if (closing || liveEnabled == enabled)
                return;
            if (enabled)
            {
                gameCaptionSource = null;
                gameCaptionTimer.Stop();
            }
            if (enabled && nativeLive && Environment.OSVersion.Version.Build < 22000)
            {
                ShowStatus("此系统暂时无法启用实时翻译，仍可圈选翻译。");
                return;
            }

            liveEnabled = enabled;
            livePaused = enabled;
            liveTarget = null;
            lastLiveSource = null;
            ResetLiveFrames();
            lastSelection = Rectangle.Empty;
            view.SetBusy(false);
            view.SetLiveState(enabled, enabled, nativeLive ? "正在寻找可翻译的窗口" : null);
            ClearCaptionResult();

            if (nativeLive)
                subtitle.SetCaptureExclusion(enabled);
            if (enabled)
            {
                if (nativeLive)
                {
                    ClearStatus();
                    liveTimer.Start();
                    BeginInvoke((Action)(async () => await PollLiveAsync()));
                }
            }
            else
            {
                liveTimer.Stop();
                if (excludedDock != IntPtr.Zero)
                {
                    LiveWindowCapture.SetCaptureExclusion(excludedDock, false);
                    excludedDock = IntPtr.Zero;
                }
                // A selection takes over the ready engine. In-flight live work still needs prompt cancellation.
                if (!keepIdleWorker || processingLive)
                    StopLiveExchange(keepIdleWorker ? "selection_takeover" : "live_stopped");
            }
        }

        private void ResetLiveFrames(bool preserveInline = false)
        {
            if (!preserveInline)
            {
                inline.Reset();
                lastInlineTranslation = null;
            }
            lastInlineObstructions = null;
            generation++;
            if (liveTranslationCancellation != null)
                liveTranslationCancellation.Set();
            DiscardPendingCapture();
            hasLiveSignature = false;
            liveFrameAwaitingResult = false;
            priorRegionText = null;
            duplicateLiveFrames = 0;
            liveCaptureMisses = 0;
            nextLiveCapture = 0;
            nextLiveRetry = 0;
            inlineFrameChangedAt = 0;
            lastInlineRequestAt = 0;
            queuedInlineFrame = false;
            verifiedInlineRequest = null;
            ReleaseInlineFrame();
            retriedLiveFrame = false;
        }

        private void StopLiveExchange(string reason)
        {
            if (!switchingTier && (processingLive || (!processing && !warming)))
            {
                idleTimer.Stop();
                ReleaseWorker(reason);
            }
        }

        private void ReleaseWorker(string reason, int? idleTimeoutMilliseconds = null)
        {
            var tier = worker.ActiveTier;
            bool? exited = worker.ReleaseIdleProcess();
            warmed = false;
            if (betaTest != null && exited.HasValue)
                betaTest.Append("worker_released", new
                {
                    reason,
                    model_tier = tier.HasValue ? CandidateModels.TierName(tier.Value) : null,
                    idle_timeout_ms = idleTimeoutMilliseconds,
                    exit_confirmed = exited.Value
                });
        }

        private void PauseLive(bool keepSubtitle, string status = null)
        {
            if (!livePaused || (!keepSubtitle && liveTarget.HasValue))
            {
                bool awaitingResult = liveFrameAwaitingResult;
                ResetLiveFrames(preserveInline: keepSubtitle && InlineLive);
                liveFrameAwaitingResult = keepSubtitle && awaitingResult;
                inline.Clear();
            }
            livePaused = true;
            view.SetLiveState(true, true, nativeLive ? status : null);
            if (keepSubtitle)
                return;
            liveTarget = null;
            lastLiveSource = null;
            if (captionSnapshot != null || lastTranslation.Length != 0)
                ClearCaptionResult();
        }

        private bool InteractingWithOverlay()
        {
            return nativeLive && (settingsMenu.Visible || trayMenu.Visible || subtitle.IsExpanded || exportingSnapshot || exportingBetaTest ||
                dockMove.IsDragging || subtitle.IsMoving ||
                statusTimer.Enabled);
        }

        private bool InlineLive { get { return nativeLive && !liveSubtitlesOnly; } }

        private bool ReadLiveTarget(out LiveTarget target)
        {
            return nativeLive && liveEntireMonitor
                ? LiveWindowCapture.TryGetTarget(true, out target)
                : liveTargetReader(out target);
        }

        private List<Rectangle> CaptureMasks(LiveTarget target)
        {
            var masks = new List<Rectangle>(5);
            if (Visible && Bounds.IntersectsWith(target.Bounds) && excludedDock != Handle)
            {
                if (LiveWindowCapture.SetCaptureExclusion(Handle, true))
                    excludedDock = Handle;
                else
                    masks.Add(Bounds);
            }
            var label = view.UnexcludedLabelBounds(target.Bounds);
            if (!label.IsEmpty) masks.Add(label);
            subtitle.AddCaptureMasks(target.Bounds, masks);
            return masks;
        }

        private static bool SameMasks(List<Rectangle> before, List<Rectangle> after)
        {
            if (before.Count != after.Count) return false;
            for (int i = 0; i < before.Count; ++i)
                if (before[i] != after[i]) return false;
            return true;
        }

        internal async Task PollLiveAsync()
        {
            if (!liveEnabled || closing || switchingTier)
                return;
            if (InteractingWithOverlay())
            {
                LiveTarget foreground;
                bool retain = liveTarget.HasValue && !sessionUnavailable &&
                    (ReadLiveTarget(out foreground)
                        ? liveTarget.Value.Equals(foreground) && (!InlineLive || WindowDpi(foreground.Handle) == liveTargetDpi)
                        : LiveWindowCapture.OwnsForeground());
                PauseLive(retain);
                return;
            }
            LiveTarget target;
            if (sessionUnavailable || selecting || !ReadLiveTarget(out target))
            {
                PauseLive(false, "请切到要翻译的窗口");
                return;
            }
            int dpi = InlineLive ? WindowDpi(target.Handle) : 96;
            if (!liveTarget.HasValue || !liveTarget.Value.Equals(target) || liveTargetDpi != dpi)
            {
                ResetLiveFrames();
                liveTarget = target;
                liveTargetDpi = dpi;
                lastLiveSource = null;
                if (nativeLive && Visible)
                    PlaceDock(Screen.FromRectangle(target.Bounds));
                ClearCaptionResult();
            }
            long now = Stopwatch.GetTimestamp();
            if (subtitle.ChoosingMore || capturingLive || now < nextLiveCapture)
                return;
            nextLiveCapture = InlineLive ? now : now + Stopwatch.Frequency;
            var masks = nativeLive ? CaptureMasks(target) : null;
            int version = generation;
            capturingLive = true;
            Bitmap image = null;
            try
            {
                ulong signature = 0;
                bool captured = await Task.Run(() => nativeLive
                    ? LiveWindowCapture.TryCapture(target, masks, out image, out signature)
                    : liveFrameReader(target, out image, out signature));
                if (!IsCurrentLiveTarget(target, version) || (nativeLive && !SameMasks(masks, CaptureMasks(target))))
                    return;
                if (!captured || image == null)
                {
                    if (InlineLive) InvalidateInlineFrame();
                    NoteLiveCaptureMiss(target, now);
                    return;
                }
                liveCaptureMisses = 0;
                livePaused = false;
                bool sameFrame = hasLiveSignature && lastLiveSignature == signature;
                if (InlineLive)
                {
                    if (!ShouldQueueInlineFrame(target, image, signature, sameFrame, Stopwatch.GetTimestamp()))
                    {
                        if (!sameFrame && processingLive)
                        {
                            ReleaseInlineFrame();
                            currentInlineFrame = image;
                            currentInlineFrameSignature = signature;
                            image = null;
                        }
                        return;
                    }
                }
                else if (sameFrame && (nextLiveRetry == 0 || now < nextLiveRetry))
                {
                    if (duplicateLiveFrames < DuplicateFramesBeforeBackoff)
                        duplicateLiveFrames++;
                    if (duplicateLiveFrames == DuplicateFramesBeforeBackoff && nextLiveRetry == 0)
                        nextLiveCapture = now + 2 * Stopwatch.Frequency;
                    return;
                }
                nextLiveRetry = 0;
                if (!InlineLive) retriedLiveFrame = sameFrame;
                duplicateLiveFrames = 0;
                hasLiveSignature = true;
                lastLiveSignature = signature;
                view.SetLiveState(true, false, nativeLive && lastLiveSource == null ? "正在识别画面" : null);
                var regions = nativeLive && target.EntireMonitor
                    ? LiveWindowCapture.ReadMonitorRegions(target, image.Size) : null;
                var request = new CaptureRequest(image, version, target, signature, regions,
                    inlineLayout: InlineLive);
                long requestStarted = InlineLive && !retriedLiveFrame && inlineFrameChangedAt != 0
                    ? Math.Min(now, inlineFrameChangedAt) : now;
                BeginBetaRequest(request.Feedback, requestStarted, retriedLiveFrame ? "retry" : "live_capture");
                image = null;
                QueueRequest(request);
            }
            catch (Exception)
            {
                if (IsCurrentLiveTarget(target, version))
                {
                    if (InlineLive) InvalidateInlineFrame();
                    NoteLiveCaptureMiss(target, now);
                }
            }
            finally
            {
                if (image != null)
                    image.Dispose();
                capturingLive = false;
            }
        }

        private bool ShouldQueueInlineFrame(LiveTarget target, Bitmap image, ulong signature, bool sameFrame, long now)
        {
            if (lastInlineRequestAt == 0) lastInlineRequestAt = now;
            var obstructions = InlineObstructions(target);
            if (sameFrame && lastInlineObstructions != null && !SameMasks(lastInlineObstructions, obstructions))
            {
                inline.RemoveChanged(target.Bounds, image, obstructions);
                if (liveFrameAwaitingResult) PresentVerifiedFallback();
                else ReflowVerifiedInlineCaption(target);
                obstructions = InlineObstructions(target);
            }
            lastInlineObstructions = obstructions;
            if (!sameFrame)
            {
                hasLiveSignature = true;
                lastLiveSignature = signature;
                inlineFrameChangedAt = now;
                queuedInlineFrame = false;
                retriedLiveFrame = false;
                nextLiveRetry = 0;
                DiscardPendingCapture();

                bool keepCaption = inline.RemoveChanged(target.Bounds, image, obstructions);
                if (!keepCaption)
                {
                    liveFrameAwaitingResult = true;
                    view.Copy.Enabled = false;
                    PresentVerifiedFallback();
                }
                if (verifiedInlineRequest != null && inline.OriginalPositionsVerified)
                    verifiedInlineSignature = signature;
                else
                {
                    verifiedInlineRequest = null;
                    if (liveTranslationCancellation != null) liveTranslationCancellation.Set();
                }
            }

            if (processing) return false;
            if (inline.OriginalPositionsVerified && (!liveFrameAwaitingResult || lastInlineTranslation != null) && nextLiveRetry == 0 &&
                (now - lastInlineRequestAt) * 1000 < Stopwatch.Frequency * InlineUnchangedTextRefreshMilliseconds)
                return false;
            if (queuedInlineFrame)
            {
                if (nextLiveRetry == 0 || now < nextLiveRetry) return false;
                retriedLiveFrame = true;
            }
            else if ((now - inlineFrameChangedAt) * 1000 < Stopwatch.Frequency * InlineSettleMilliseconds &&
                     (now - lastInlineRequestAt) * 1000 < Stopwatch.Frequency * InlineMaximumWaitMilliseconds)
                return false;

            queuedInlineFrame = true;
            lastInlineRequestAt = now;
            ReleaseInlineFrame();
            return true;
        }

        private void ReleaseInlineFrame()
        {
            if (currentInlineFrame == null) return;
            currentInlineFrame.Dispose();
            currentInlineFrame = null;
        }

        private void PresentVerifiedFallback()
        {
            if (!Visible || captionDismissed || string.IsNullOrWhiteSpace(inline.VerifiedFallback))
            {
                subtitle.Hide();
                return;
            }
            Rectangle area, anchor;
            SubtitleAnchors(out area, out anchor);
            subtitle.SetResult(inline.VerifiedFallback, area, anchor, lastSelection, copyTranslation: false);
        }

        private void InvalidateInlineFrame()
        {
            inline.Clear();
            liveFrameAwaitingResult = true;
            view.Copy.Enabled = false;
            subtitle.Hide();
            hasLiveSignature = false;
            verifiedInlineRequest = null;
            ReleaseInlineFrame();
            DiscardPendingCapture();
            if (liveTranslationCancellation != null) liveTranslationCancellation.Set();
        }

        private bool IsCurrentLiveTarget(LiveTarget target, int version)
        {
            LiveTarget current;
            return !closing && liveEnabled && !sessionUnavailable && !selecting && !switchingTier &&
                version == generation && !InteractingWithOverlay() && !subtitle.ChoosingMore &&
                ReadLiveTarget(out current) && target.Equals(current) &&
                (!InlineLive || WindowDpi(current.Handle) == liveTargetDpi);
        }

        private void NoteLiveCaptureMiss(LiveTarget target, long captureStarted)
        {
            if (liveCaptureMisses == 0)
            {
                liveCaptureMisses = 1;
                return;
            }
            if (liveCaptureMisses == 1)
            {
                ResetLiveFrames();
                liveCaptureMisses = 2;
                livePaused = true;
                lastLiveSource = null;
                view.SetLiveState(true, true, nativeLive ? "截图未成功，正在重试" : null);
                var result = new FeedbackSnapshot(target, Rectangle.Empty, Size.Empty);
                result.ProcessingMilliseconds = (Stopwatch.GetTimestamp() - captureStarted) * 1000 / Stopwatch.Frequency;
                BeginBetaRequest(result, captureStarted, "live_capture");
                PublishFeedback(result, "capture_failed", "实时截图未成功，正在重试。", showCaption: false);
            }
            nextLiveCapture = Stopwatch.GetTimestamp() + 2 * Stopwatch.Frequency;
        }

        private bool IsRequestActive(CaptureRequest request)
        {
            if (closing || request.Version != generation)
                return false;
            if (!request.Target.HasValue)
                return true;
            if (subtitle.ChoosingMore)
            {
                // Retry once the user leaves the button, even if the screen has not changed.
                nextLiveRetry = Stopwatch.GetTimestamp();
                return false;
            }
            if (!livePaused && IsCurrentLiveTarget(request.Target.Value, request.Version))
                return true;

            // The source may change between timer ticks. Let the next valid frame be enqueued again.
            hasLiveSignature = false;
            return false;
        }

        private bool CanPublish(CaptureRequest request)
        {
            return IsRequestActive(request) && (!request.Target.HasValue ||
                (hasLiveSignature && (request.Signature == lastLiveSignature ||
                    (verifiedInlineRequest == request && verifiedInlineSignature == lastLiveSignature))));
        }

        private bool CanUseInlineLayout(CaptureRequest request)
        {
            return CanPublish(request) || (hasLiveSignature && IsRequestActive(request) &&
                currentInlineFrame != null && currentInlineFrameSignature == lastLiveSignature &&
                LiveInlinePresentation.LayoutMatches(request.Target.Value.Bounds, request.Layout,
                    request.Feedback.Original, request.Frame, currentInlineFrame, requireCompleteSource: false));
        }

        private async void PrewarmForSelection()
        {
            if (warming || warmed)
                return;
            warming = true;
            try
            {
                warmed = await worker.WarmEnglishAsync();
                if (!closing && worker.ActiveTier != TranslationTier.Fast && (selecting || processing))
                    await worker.WarmTranslationAsync("en");
            }
            catch (Exception)
            {
                warmed = false;
            }
            finally
            {
                warming = false;
                StartIdleTimerIfReady();
            }
        }

        private async void ProcessPendingCaptures()
        {
            if (processing || closing)
                return;
            processing = true;
            try
            {
                while (pending != null && !closing)
                {
                    var request = pending;
                    pending = null;
                    processingLive = request.Target.HasValue;
                    var result = request.Feedback;
                    result.QueueMilliseconds = request.QueuedFor.ElapsedMilliseconds;
                    var elapsed = Stopwatch.StartNew();
                    bool reading = request.Frame != null;
                    try
                    {
                        if (reading)
                        {
                            using (request.Frame)
                            {
                                result.Original = await ReadFrameAsync(request);
                                if (request.Layout != null && CanUseInlineLayout(request))
                                {
                                    var target = request.Target.Value;
                                    inline.Observe(target.Bounds, request.Layout, request.Frame);
                                    verifiedInlineRequest = request;
                                    verifiedInlineSignature = lastLiveSignature;
                                    inline.PresentCached(target.Bounds, WindowDpi(target.Handle), InlineObstructions(target));
                                }
                            }
                            result.OcrMilliseconds = elapsed.ElapsedMilliseconds;
                            reading = false;
                        }
                        if (!CanPublish(request))
                            continue;
                        var text = request.Layout == null ? result.Original : inline.CurrentSource(result.Original);
                        if (request.Layout != null) result.DisplaySource = text ?? "";
                        if (string.IsNullOrWhiteSpace(text))
                        {
                            if (!CanPublish(request)) continue;
                            if (request.Target.HasValue)
                            {
                                if (request.Layout != null) PresentInline(request, "");
                                lastLiveSource = null;
                                nextLiveRetry = 0;
                                DiscardRepeatedPendingCapture(request);
                                view.SetLiveState(true, false, nativeLive ? "画面中未识别到英文" : null);
                                PublishFeedback(result, "no_text", "画面中未识别到英文。",
                                                showCaption: false, requestClock: request.QueuedFor);
                            }
                            else
                                PublishFeedback(result, "no_text", "选区内没有识别到文字，请重新圈选。",
                                                requestClock: request.QueuedFor);
                            continue;
                        }
                        if (request.Target.HasValue && text == lastLiveSource && request.Layout == null)
                        {
                            view.SetLiveState(true, false);
                            DiscardRepeatedPendingCapture(request);
                            liveFrameAwaitingResult = false;
                            PresentSubtitle();
                            result.TestTranslationPath = "cache";
                            RecordBetaResult(result, Visible && lastTranslation.Length != 0 && !captionDismissed, "unchanged");
                            continue;
                        }
                        if (request.Target.HasValue && request.Layout == null && captionSnapshot != null &&
                            !string.Equals(text, captionSnapshot.DisplaySource ?? captionSnapshot.Original, StringComparison.Ordinal))
                        {
                            liveFrameAwaitingResult = true;
                            view.Copy.Enabled = false;
                            subtitle.Hide();
                        }
                        if (request.Layout != null && lastInlineTranslation != null && text == lastInlineTranslation.DisplaySource)
                        {
                            result.ModelTier = lastInlineTranslation.ModelTier;
                            result.Translation = lastInlineTranslation.Translation;
                            result.Aligned = lastInlineTranslation.Aligned;
                            result.TestTranslationPath = "cache";
                            view.SetLiveState(true, false);
                            DiscardRepeatedPendingCapture(request);
                            PublishTranslation(request, text);
                            continue;
                        }
                        var tier = worker.ActiveTier;
                        result.ModelTier = tier.HasValue ? CandidateModels.TierName(tier.Value) : "legacy";
                        elapsed.Restart();
                        TranslationWorker.EngineReply reply;
                        string exactTranslation;
                        Dictionary<string, string> exactAlignment;
                        if (request.Layout != null && inline.TryTranslateExactLayout(text, out exactTranslation, out exactAlignment))
                        {
                            result.TestTranslationPath = "rules";
                            reply = new TranslationWorker.EngineReply
                            {
                                text = exactTranslation, aligned = exactAlignment, status = "complete"
                            };
                        }
                        else
                            reply = request.Target.HasValue && tier.HasValue
                                ? await TranslateLiveAsync(text)
                                : await worker.TranslateResultAsync("en", text, align: request.Target.HasValue);
                        result.TranslationMilliseconds = elapsed.ElapsedMilliseconds;
                        result.Performance = reply.performance;
                        bool current = CanPublish(request);
                        if (reply.status == "cancelled")
                        {
                            RecordBetaResult(result, false, "cancelled");
                            continue;
                        }
                        if (!current)
                            continue;

                        if (!string.IsNullOrWhiteSpace(reply.error) || string.IsNullOrWhiteSpace(reply.text) ||
                            reply.status == "failed" || reply.status == "timeout")
                        {
                            if (!current) continue;
                            var stage = reply.performance == null ? null : reply.performance.failure_stage;
                            result.FailureStage = SafeFailureStage(stage, "translation");
                            string message = reply.status == "timeout" ? "翻译超时，请重试。" : reply.error;
                            FinishRequestFailure(request, "translation_failed", string.IsNullOrWhiteSpace(message)
                                ? "离线模型没有返回译文。" : message);
                            continue;
                        }
                        result.Translation = reply.text;
                        result.Aligned = reply.aligned;
                        result.VerifiedText = reply.verified_text;
                        result.VerifiedBlocks = reply.verified_blocks;
                        result.PreservedBlocks = reply.preserved_blocks;
                        result.FailedBlocks = reply.failed_blocks;
                        if (!current) continue;
                        if (reply.status == "partial")
                        {
                            result.Status = "partial";
                            if (request.Target.HasValue) ScheduleLiveRetry(request);
                        }
                        else if (request.Target.HasValue)
                        {
                            view.SetLiveState(true, false);
                            lastLiveSource = text;
                            nextLiveRetry = 0;
                            DiscardRepeatedPendingCapture(request);
                        }
                        PublishTranslation(request, text);
                    }
                    catch (OperationCanceledException) { RecordBetaResult(result, false, "cancelled"); }
                    catch (Exception error)
                    {
                        if (!CanPublish(request))
                            continue;

                        if (reading) result.OcrMilliseconds = elapsed.ElapsedMilliseconds;
                        else result.TranslationMilliseconds = elapsed.ElapsedMilliseconds;
                        warmed = false;
                        var exchange = error as TranslationWorker.EngineExchangeException;
                        result.FailureStage = reading ? "ocr" : exchange == null ? "translation" : exchange.Stage;
                        string message = reading ? "暂时无法识别画面中的文字。" : exchange == null
                            ? "离线翻译失败，请重试。" : exchange.Message;
                        FinishRequestFailure(request, reading ? "ocr_failed" : "translation_failed", message);
                    }
                    finally { RecordBetaResult(result, false, "superseded"); }
                }
            }
            finally
            {
                processingLive = false;
                processing = false;
                verifiedInlineRequest = null;
                ReleaseInlineFrame();
                if (!closing)
                    view.SetBusy(false);
                StartIdleTimerIfReady();
            }
        }

        private async Task<TranslationWorker.EngineReply> TranslateLiveAsync(string text)
        {
            var name = @"Local\ChenTranslate-" + Guid.NewGuid().ToString("N");
            System.Threading.EventWaitHandle signal = null;
            try
            {
                signal = new System.Threading.EventWaitHandle(false, System.Threading.EventResetMode.ManualReset, name);
            }
            catch (UnauthorizedAccessException) { }
            catch (IOException) { }
            catch (SecurityException) { }
            try
            {
                liveTranslationCancellation = signal;
                return await worker.TranslateResultAsync("en", text, signal == null ? null : name, align: true);
            }
            finally
            {
                liveTranslationCancellation = null;
                if (signal != null) signal.Dispose();
            }
        }

        private void FinishRequestFailure(CaptureRequest request, string code, string message)
        {
            request.Feedback.Translation = null;
            request.Feedback.Status = "failed";
            if (request.Target.HasValue) ScheduleLiveRetry(request);
            PublishFeedback(request.Feedback, code, message, requestClock: request.QueuedFor);
        }

        private void ScheduleLiveRetry(CaptureRequest request)
        {
            lastLiveSource = null;
            DiscardRepeatedPendingCapture(request);
            if (!retriedLiveFrame)
                nextLiveRetry = Stopwatch.GetTimestamp() + LiveRetryDelaySeconds * Stopwatch.Frequency;
            view.SetLiveState(true, false, nativeLive ? "翻译未完成，实时翻译仍在运行" : null);
        }

        private void DiscardRepeatedPendingCapture(CaptureRequest resolved)
        {
            // A rapid content change can queue the same frame again while OCR is in flight.
            // Drop it only after valid text from the same foreground and generation is ready.
            if (pending != null && pending.Version == resolved.Version &&
                Nullable.Equals(pending.Target, resolved.Target) && pending.Signature == resolved.Signature)
                DiscardPendingCapture();
        }

        private void DiscardPendingCapture()
        {
            if (pending == null)
                return;
            RecordBetaResult(pending.Feedback, false, "superseded");
            if (pending.Frame != null) pending.Frame.Dispose();
            pending = null;
        }

        private void StartIdleTimerIfReady()
        {
            if (!closing && !processing && !selecting && !warming && !switchingTier)
            {
                idleTimer.Stop();
                idleTimer.Interval = worker.ActiveTier == TranslationTier.Fast ? FastWorkerIdleMilliseconds
                    : DefaultWorkerIdleMilliseconds;
                idleTimer.Start();
            }
        }

        private async Task<string> ReadFrameAsync(CaptureRequest request)
        {
            if (request.Regions == null || request.Regions.Length == 0)
            {
                var found = await ReadCapturedImageAsync(request, request.Frame);
                AddInlineLayout(request, new Rectangle(Point.Empty, request.Frame.Size), request.Frame.Size, found);
                return found.text;
            }

            var blocks = new List<string>(request.Regions.Length);
            var previous = priorRegionText;
            var current = new Dictionary<Rectangle, RegionText>(request.Regions.Length);
            foreach (var region in request.Regions)
            {
                if (!IsRequestActive(request)) return null;
                using (var crop = ScreenReader.Crop(request.Frame, region, 2048))
                {
                    ulong signature = await Task.Run(() => LiveWindowCapture.Fingerprint(crop));
                    RegionText cached;
                    var found = previous != null && previous.TryGetValue(region, out cached) && cached.Signature == signature
                        ? cached.Reply : await ReadCapturedImageAsync(request, crop);
                    string text = found.text;
                    if (text != null) current[region] = new RegionText(signature, found);
                    AddInlineLayout(request, region, crop.Size, found);
                    if (!string.IsNullOrWhiteSpace(text)) blocks.Add(text.Trim());
                }
            }
            if (CanPublish(request)) priorRegionText = current;
            return string.Join("\n\n", blocks);
        }

        private static void AddInlineLayout(CaptureRequest request, Rectangle region, Size cropSize,
                                            TranslationWorker.EngineReply reply)
        {
            if (request.Layout != null && reply.layout != null)
                LiveInlinePresentation.AddLayout(request.Layout, request.Target.Value.Bounds, request.Feedback.FrameSize,
                    region, cropSize, reply.layout);
        }

        private void PresentInline(CaptureRequest request, string source, bool verifiedOnly = false)
        {
            var target = request.Target.Value;
            request.Feedback.InlineCaption = PresentInlineResult(request.Feedback, target, source,
                InlineObstructions(target), verifiedOnly, includeUnlocated: !verifiedOnly);
        }

        private string PresentInlineResult(FeedbackSnapshot result, LiveTarget target, string source,
                                           IList<Rectangle> obstructions, bool verifiedOnly, bool includeUnlocated)
        {
            bool partial = result.Status == "partial";
            string fallback = inline.Present(target.Bounds, WindowDpi(target.Handle), source, result.Translation,
                result.Aligned, obstructions, verifiedOnly || partial, partial, result.VerifiedBlocks, includeUnlocated);
            if (partial && includeUnlocated && result.VerifiedBlocks == null && !inline.HasDisplayed &&
                string.IsNullOrWhiteSpace(fallback))
                return result.VerifiedText ?? "";
            return fallback;
        }

        private void ReflowVerifiedInlineCaption(LiveTarget target)
        {
            var result = captionSnapshot;
            if (result == null || result.InlineCaption == null || captionDismissed || liveFrameAwaitingResult ||
                (result.InlineFrameSignature != lastLiveSignature &&
                    !(result.Status == "partial" ? inline.OriginalPositionsVerified : inline.HasCompleteSourceEvidence(result.DisplaySource))))
                return;

            bool entireFrame = result.InlineFrameSignature == lastLiveSignature;
            result.InlineCaption = PresentInlineResult(result, target, result.DisplaySource,
                InlineObstructions(target, includeSubtitle: false), verifiedOnly: false, includeUnlocated: entireFrame);
            PresentSubtitle();
            var obstructions = InlineObstructions(target);
            if (!inline.Intersects(obstructions)) return;

            result.InlineCaption = PresentInlineResult(result, target, result.DisplaySource,
                obstructions, verifiedOnly: false, includeUnlocated: entireFrame);
            PresentSubtitle();
        }

        private void PublishTranslation(CaptureRequest request, string source)
        {
            var result = request.Feedback;
            if (request.Layout != null)
            {
                bool entireFrame = hasLiveSignature && request.Signature == lastLiveSignature;
                if (result.Status != "partial")
                    lastInlineTranslation = result;
                PresentInline(request, source, verifiedOnly: !entireFrame);
                if (!entireFrame)
                {
                    // Unchanged text boxes can still be shown. Copy and diagnostics wait for a confirmed whole frame.
                    liveFrameAwaitingResult = true;
                    view.Copy.Enabled = false;
                    PresentVerifiedFallback();
                    RecordBetaResult(result, inline.HasDisplayed || (Visible && !captionDismissed &&
                        !string.IsNullOrWhiteSpace(inline.VerifiedFallback)), "verified_only");
                    RecordInlinePresentation(request, currentFrame: false);
                    return;
                }
                result.InlineFrameSignature = request.Signature;
            }
            PublishFeedback(result, requestClock: request.QueuedFor);
            // The fixed-size fallback did not exist before the first drawing pass.
            // Reinsert any tile it now obstructs and leave the other tiles in place.
            if (request.Layout == null) return;
            if (!string.IsNullOrWhiteSpace(result.InlineCaption) && inline.HasDisplayed &&
                inline.Intersects(InlineObstructions(request.Target.Value)))
            {
                PresentInline(request, source);
                PresentSubtitle();
            }
            RecordInlinePresentation(request, currentFrame: true);
        }

        private void RecordInlinePresentation(CaptureRequest request, bool currentFrame)
        {
            var result = request.Feedback;
            var recording = result.TestSession;
            if (recording == null || !recording.IsActive) return;
            string fallback = currentFrame ? result.InlineCaption : inline.VerifiedFallback;
            bool subtitlePresented = subtitle.IsPresented && !string.IsNullOrWhiteSpace(fallback);
            recording.Append("inline_presentation", new
            {
                request = result.TestRequest,
                current_frame = currentFrame,
                ocr_blocks = request.Layout.Count,
                verified_blocks = result.VerifiedBlocks == null ? (int?)null : result.VerifiedBlocks.Length,
                preserved_blocks = result.PreservedBlocks,
                failed_blocks = result.FailedBlocks,
                inline_blocks = inline.DisplayedCount,
                subtitle_blocks = subtitlePresented
                    ? (result.VerifiedBlocks == null ? (int?)null : inline.CaptionBlockCount) : 0,
                subtitle_lines = subtitlePresented ? fallback.Split('\n').Count(line => !string.IsNullOrWhiteSpace(line)) : 0
            });
        }

        private List<Rectangle> InlineObstructions(LiveTarget target, bool includeSubtitle = true)
        {
            var obstructions = new List<Rectangle>(5);
            if (Visible && Bounds.IntersectsWith(target.Bounds)) obstructions.Add(Bounds);
            var label = view.VisibleLabelBounds;
            if (label.IntersectsWith(target.Bounds)) obstructions.Add(label);
            if (includeSubtitle) subtitle.AddPlacementObstructions(target.Bounds, obstructions);
            return obstructions;
        }

        private async Task<TranslationWorker.EngineReply> ReadCapturedImageAsync(CaptureRequest request, Bitmap frame)
        {
            TranslationWorker.EngineReply reply = null;
            if (frame.Width * frame.Height >= 256 * 256)
            {
                using (var capture = await Task.Run(() => ScreenReader.TryMapImage(frame)))
                {
                    if (!IsRequestActive(request))
                        return new TranslationWorker.EngineReply();
                    if (capture != null)
                    {
                        reply = await worker.ReadMappedEnglishResultAsync(capture, request.Layout != null);
                        if (reply.text == null || !string.IsNullOrWhiteSpace(reply.error)) request.Feedback.TestOcrFallback = "png";
                    }
                }
            }
            if (reply == null || reply.text == null || !string.IsNullOrWhiteSpace(reply.error))
            {
                if (!IsRequestActive(request))
                    return new TranslationWorker.EngineReply();
                var png = await Task.Run(() => ScreenReader.EncodeImage(frame));
                if (!IsRequestActive(request))
                    return new TranslationWorker.EngineReply();
                reply = await worker.ReadEnglishResultAsync(png, request.Layout != null);
            }
            if (string.IsNullOrWhiteSpace(reply.error))
            {
                reply.text = reply.text ?? "";
                return reply;
            }
            var fallback = new TranslationWorker.EngineReply();
            if (IsRequestActive(request))
            {
                request.Feedback.TestOcrFallback = "windows_ocr";
                fallback.text = await Task.Run(() => ScreenReader.ReadWindowsEnglishAsync(frame));
            }
            return fallback;
        }

        protected override void OnFormClosing(FormClosingEventArgs e)
        {
            base.OnFormClosing(e);
            if (e.Cancel)
                return;
            if (changingQualityComponent && e.CloseReason == CloseReason.UserClosing)
            {
                e.Cancel = closeAfterComponentChange = true;
                ShowStatus("9B 扩展操作完成后会退出。");
                return;
            }
            closing = true;
            inline.Clear();
            CancelSelection();
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing && !released)
            {
                released = true;
                closing = true;
                CancelSelection();
                generation++;
                selectionHotkey.Detach();
                idleTimer.Dispose();
                statusTimer.Dispose();
                gameCaptionTimer.Dispose();
                liveTimer.Dispose();
                DiscardPendingCapture();
                ReleaseInlineFrame();
                trayIcon.Visible = false;
                trayIcon.Dispose();
                trayMenu.Dispose();
                settingsMenu.Dispose();
                statusTip.Dispose();
                subtitle.Dispose();
                inline.Dispose();
                if (betaTest != null) betaTest.Dispose();
                worker.Dispose();
            }
            base.Dispose(disposing);
        }

        private struct RegionText
        {
            internal readonly ulong Signature;
            internal readonly TranslationWorker.EngineReply Reply;

            internal RegionText(ulong signature, TranslationWorker.EngineReply reply)
            {
                Signature = signature;
                Reply = reply;
            }
        }

        private sealed class CaptureRequest
        {
            internal readonly Bitmap Frame;
            internal readonly int Version;
            internal readonly LiveTarget? Target;
            internal readonly ulong Signature;
            internal readonly Rectangle[] Regions;
            internal readonly FeedbackSnapshot Feedback;
            internal readonly List<LiveInlinePresentation.Observation> Layout;
            internal readonly Stopwatch QueuedFor = Stopwatch.StartNew();

            internal CaptureRequest(Bitmap frame, int version, LiveTarget? target, ulong signature = 0,
                                    Rectangle[] regions = null, Rectangle selection = default(Rectangle), bool inlineLayout = false)
            {
                Frame = frame;
                Version = version;
                Target = target;
                Signature = signature;
                Regions = regions;
                Feedback = new FeedbackSnapshot(target, selection, frame.Size, regions);
                if (inlineLayout) Layout = new List<LiveInlinePresentation.Observation>();
            }

            internal CaptureRequest(FeedbackSnapshot captured, int version)
            {
                Version = version;
                Feedback = new FeedbackSnapshot(captured);
            }
        }

        private sealed class FeedbackSnapshot
        {
            private readonly DateTime capturedAt = DateTime.UtcNow;
            private readonly string scope;
            private readonly Rectangle bounds;
            private readonly Size frameSize;
            private readonly Rectangle[] regions;
            private readonly bool reusedOcr;
            internal string Original, Translation, ModelTier, ErrorCode, ErrorMessage, FailureStage, Status;
            internal string VerifiedText;
            internal TranslationWorker.EngineVerifiedBlock[] VerifiedBlocks;
            internal int? PreservedBlocks, FailedBlocks;
            internal string InlineCaption, DisplaySource;
            internal ulong? InlineFrameSignature;
            internal Dictionary<string, string> Aligned;
            internal Size FrameSize { get { return frameSize; } }
            internal long? QueueMilliseconds, OcrMilliseconds, TranslationMilliseconds, ProcessingMilliseconds;
            internal long? FirstReadableMilliseconds, FullPresentedMilliseconds;
            internal TranslationWorker.EnginePerformance Performance;
            internal BetaTestRecorder TestSession;
            internal long TestRequest, TestStartedAt;
            internal bool TestResultRecorded, TestMarked;
            internal string TestTranslationPath, TestOcrFallback;
            internal bool IsLive { get { return scope != "selection"; } }
            internal string Mode { get { return scope; } }
            internal string PublishedTranslation { get { return IsLive && Status == "partial" ? VerifiedText : Translation; } }
            internal bool CanRetry
            {
                get
                {
                    return !string.IsNullOrWhiteSpace(Original) && (Status == "partial" ||
                        ErrorCode == "translation_failed");
                }
            }

            internal string CaptionText
            {
                get
                {
                    if (Status == "partial") return "部分文字未译，已保留原文。\n" +
                        PublishedTranslation;
                    string source = DisplaySource ?? Original;
                    if (Translation != null || string.IsNullOrWhiteSpace(source))
                        return Translation ?? ErrorMessage;
                    return ErrorMessage + "\n" + source;
                }
            }

            internal FeedbackSnapshot(LiveTarget? target, Rectangle selection, Size frameSize, Rectangle[] regions = null)
            {
                scope = target.HasValue ? (target.Value.EntireMonitor ? "screen" : "window") : "selection";
                bounds = target.HasValue ? target.Value.Bounds : selection;
                this.frameSize = frameSize;
                this.regions = regions;
            }

            internal FeedbackSnapshot(FeedbackSnapshot captured)
            {
                capturedAt = captured.capturedAt;
                scope = captured.scope;
                bounds = captured.bounds;
                frameSize = captured.frameSize;
                regions = captured.regions;
                Original = captured.Original;
                reusedOcr = true;
            }

            internal void Save(string path)
            {
                SaveSelected(path, true, true);
            }

            internal void SaveSelected(string path, bool includeSource, bool includeTranslation)
            {
                SaveJson(path, new
                {
                    app_version = typeof(TranslationWindow).Assembly.GetName().Version.ToString(),
                    captured_at_utc = capturedAt.ToString("o"),
                    test_session_id = TestSession == null ? null : TestSession.SessionId,
                    test_request = TestRequest == 0 ? (long?)null : TestRequest,
                    mode = scope,
                    status = Status,
                    model_tier = ModelTier,
                    crop_screen_pixels = RectangleData(bounds),
                    captured_bitmap_pixels = frameSize.IsEmpty ? null : new { width = frameSize.Width, height = frameSize.Height },
                    ocr_regions_bitmap_pixels = regions == null ? null : Array.ConvertAll(regions, RectangleData),
                    ocr_original = includeSource ? Original : null,
                    reused_ocr = reusedOcr,
                    translation = includeTranslation ? Translation : null,
                    timing_ms = new { queued = QueueMilliseconds, ocr = OcrMilliseconds,
                                      translation = TranslationMilliseconds, queued_to_result = ProcessingMilliseconds,
                                      first_readable = FirstReadableMilliseconds, full_presented = FullPresentedMilliseconds },
                    performance = Performance,
                    error = ErrorCode == null ? null : new { code = ErrorCode, stage = FailureStage,
                        message = includeSource && includeTranslation ? ErrorMessage : null }
                });
            }

            private static object RectangleData(Rectangle rect)
            {
                return rect.IsEmpty ? null : new { x = rect.X, y = rect.Y, width = rect.Width, height = rect.Height };
            }
        }

        private void ChooseMinecraftInstance()
        {
            using (var dialog = new OpenFileDialog())
            {
                dialog.Title = "选择当前 Minecraft 实例里的 options.txt";
                dialog.Filter = "Minecraft 配置文件 (options.txt)|options.txt";
                dialog.CheckFileExists = true;
                dialog.RestoreDirectory = true;
                var profiles = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),
                                            ".minecraft", "versions");
                if (Directory.Exists(profiles)) dialog.InitialDirectory = profiles;
                if (dialog.ShowDialog() != DialogResult.OK) return;
                if (!TrySelectMinecraftOptions(dialog.FileName))
                {
                    MessageBox.Show("请选择本机游戏目录内的 options.txt。", "Minecraft 实例");
                    return;
                }
                MessageBox.Show("本次运行已关联该实例。回到全屏游戏后即可按圈选快捷键。", "Minecraft 实例");
            }
        }

        internal bool TrySelectMinecraftOptions(string path)
        {
            try
            {
                if (string.IsNullOrWhiteSpace(path) || !Path.IsPathRooted(path) ||
                    !string.Equals(Path.GetFileName(path), "options.txt", StringComparison.OrdinalIgnoreCase)) return false;
                var directory = Path.GetDirectoryName(Path.GetFullPath(path));
                if (!MinecraftSelectionFallback.ValidExplicitDirectory(directory)) return false;
                selectedMinecraftInstance = directory;
                return true;
            }
            catch (ArgumentException) { return false; }
            catch (NotSupportedException) { return false; }
            catch (IOException) { return false; }
            catch (SecurityException) { return false; }
        }

        private static string LocalFailureLogPath()
        {
            var profile = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData,
                                                    Environment.SpecialFolderOption.DoNotVerify);
            return string.IsNullOrEmpty(profile) ? null : Path.Combine(profile, "ChenTranslate", "recent-failures.json");
        }

        private static string LiveSubtitlePreferencePath()
        {
            string folder = Path.GetDirectoryName(LocalFailureLogPath());
            return string.IsNullOrEmpty(folder) ? null : Path.Combine(folder, "live-subtitles");
        }

        private static bool ReadLiveSubtitlePreference()
        {
            return File.Exists(LiveSubtitlePreferencePath());
        }

        private static void SaveLiveSubtitlePreference(bool enabled)
        {
            string path = LiveSubtitlePreferencePath();
            if (path == null) return;
            try
            {
                if (enabled)
                {
                    Directory.CreateDirectory(Path.GetDirectoryName(path));
                    using (File.Create(path)) { }
                }
                else File.Delete(path);
            }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
            catch (SecurityException) { }
        }

        private void RecordFailure(FeedbackSnapshot result)
        {
            if (string.IsNullOrEmpty(failureLogPath)) return;
            try
            {
                var path = Path.GetFullPath(failureLogPath);
                Directory.CreateDirectory(Path.GetDirectoryName(path));
                List<FailureRecord> records = null;
                if (File.Exists(path))
                {
                    var serialized = File.ReadAllText(path, Encoding.UTF8);
                    try { records = new JavaScriptSerializer().Deserialize<List<FailureRecord>>(serialized); }
                    catch (ArgumentException) { }
                    catch (InvalidOperationException) { }
                }
                if (records == null) records = new List<FailureRecord>();
                records.RemoveAll(record => record == null || record.timing_ms == null ||
                    (record.mode != "selection" && record.mode != "window" && record.mode != "screen") ||
                    SafeFailureStage(record.stage, null) == null);
                records.Add(new FailureRecord
                {
                    mode = result.Mode,
                    stage = SafeFailureStage(result.FailureStage, "translation"),
                    timing_ms = new FailureTiming
                    {
                        queued = result.QueueMilliseconds,
                        ocr = result.OcrMilliseconds,
                        translation = result.TranslationMilliseconds,
                        queued_to_result = result.ProcessingMilliseconds
                    }
                });
                if (records.Count > RecentFailureLimit)
                    records.RemoveRange(0, records.Count - RecentFailureLimit);
                SaveJson(path, records);
            }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
            catch (SecurityException) { }
        }

        private static string SafeFailureStage(string stage, string fallback)
        {
            switch (stage)
            {
                case "capture":
                case "ocr":
                case "ocr_empty":
                case "translation":
                case "worker_timeout":
                case "worker_connection":
                case "worker_start":
                case "startup_cleanup":
                case "asset_check":
                case "device_probe":
                case "server_start":
                case "server_ready":
                case "prewarm":
                case "load":
                case "model_load":
                case "decode":
                case "budget":
                case "request_budget":
                case "layout_batch":
                case "layout_single":
                case "layout_validation":
                case "fidelity":
                case "cleanup":
                    return stage;
                default:
                    return fallback;
            }
        }

        private sealed class FailureRecord
        {
            public string mode { get; set; }
            public string stage { get; set; }
            public FailureTiming timing_ms { get; set; }
        }

        private sealed class FailureTiming
        {
            public long? queued { get; set; }
            public long? ocr { get; set; }
            public long? translation { get; set; }
            public long? queued_to_result { get; set; }
        }

        private static void SaveJson(string path, object value)
        {
            var serializer = new JavaScriptSerializer { MaxJsonLength = int.MaxValue };
            string temporary = Path.Combine(Path.GetDirectoryName(path), ".snapshot-" + Guid.NewGuid().ToString("N") + ".tmp");
            try
            {
                File.WriteAllText(temporary, serializer.Serialize(value), new UTF8Encoding(false));
                if (File.Exists(path)) File.Replace(temporary, path, null);
                else File.Move(temporary, path);
            }
            finally
            {
                try { File.Delete(temporary); }
                catch (IOException) { }
                catch (UnauthorizedAccessException) { }
                catch (SecurityException) { }
            }
        }

        [DllImport("user32.dll")]
        private static extern bool SetLayeredWindowAttributes(IntPtr window, uint colorKey, byte alpha, uint flags);

        [DllImport("user32.dll")]
        private static extern uint GetDpiForWindow(IntPtr window);

        [DllImport("dwmapi.dll")]
        private static extern int DwmFlush();

        [DllImport("wtsapi32.dll")]
        private static extern bool WTSRegisterSessionNotification(IntPtr window, int flags);

        [DllImport("wtsapi32.dll")]
        private static extern bool WTSUnRegisterSessionNotification(IntPtr window);
    }

    internal sealed class CandidateModels
    {
        internal const string EnableVariable = "SCREEN_TRANSLATION_ENABLE_CANDIDATE_TIERS";
        internal const string TierVariable = "SCREEN_TRANSLATION_MODEL_TIER";
        internal const string ModelVariable = "SCREEN_TRANSLATION_MODEL_PATH";
        internal const string ServerVariable = "SCREEN_TRANSLATION_LLAMA_SERVER";
        private readonly string fast;
        private readonly string quality;
        private readonly QualityModelComponent qualityComponent;
        private readonly string settingsPath;
        private readonly string portableSettingsPath;
        internal readonly string Server;

        private CandidateModels(string fast, string quality, string server, string preferencePath,
                                QualityModelComponent qualityComponent = null)
        {
            this.fast = fast;
            this.quality = quality;
            this.qualityComponent = qualityComponent;
            Server = server;
            string profile = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData,
                                                       Environment.SpecialFolderOption.DoNotVerify);
            settingsPath = preferencePath ?? (string.IsNullOrEmpty(profile) ? null :
                Path.Combine(profile, "ChenTranslate", "model-tier.txt"));
            if (preferencePath == null) portableSettingsPath = GetPortableSettingsPath();
        }

        internal bool CanManageQuality { get { return qualityComponent != null; } }
        internal bool QualityModelInstalled
        {
            get { return qualityComponent == null ? File.Exists(quality) : qualityComponent.IsInstalled; }
        }
        private bool QualityModelUsable
        {
            get { return qualityComponent == null ? File.Exists(quality) : qualityComponent.IsUsable; }
        }
        internal string QualityMediaSource { get { return qualityComponent == null ? null : qualityComponent.MediaPath; } }

        internal bool QualityModelEnabled
        {
            get { TranslationTier saved; return QualityModelUsable && SavedTierPath(out saved) != null; }
        }

        internal TranslationTier PreferredTier
        {
            get
            {
                TranslationTier saved;
                return QualityModelUsable && SavedTierPath(out saved) != null ? saved : TranslationTier.Fast;
            }
        }

        internal bool EnableQuality()
        {
            TranslationTier saved;
            return QualityModelUsable &&
                   (SavedTierPath(out saved) != null || TrySaveTier(settingsPath, "fast") ||
                    TrySaveTier(portableSettingsPath, "fast"));
        }

        internal void InstallQualityModel(string source)
        {
            if (!CanManageQuality) throw new InvalidOperationException("请启动离线介质中的主程序来管理 9B 扩展。");
            qualityComponent.Install(source, () =>
            {
                TranslationTier saved;
                string path = SavedTierPath(out saved) ?? settingsPath;
                return TrySaveTier(path, "fast") || (path != portableSettingsPath && TrySaveTier(portableSettingsPath, "fast"));
            });
        }

        internal void RemoveQualityModel()
        {
            if (!CanManageQuality) throw new InvalidOperationException("请启动离线介质中的主程序来管理 9B 扩展。");
            qualityComponent.Remove();
        }

        internal string ModelPath(TranslationTier tier)
        {
            if (tier == TranslationTier.Fast) return fast;
            if (qualityComponent != null && !qualityComponent.IsUsable)
                throw new InvalidOperationException("本地 9B 扩展缺失或不完整，请检查安装位置。");
            return quality;
        }
        internal static string TierName(TranslationTier tier) { return tier == TranslationTier.Fast ? "fast" : "quality"; }

        internal static CandidateModels FromEnvironment(string preferencePath = null)
        {
#if BETA_PACKAGED || RELEASE_PACKAGED
            string app = AppDomain.CurrentDomain.BaseDirectory;
            return new CandidateModels(Path.Combine(app, "models", "offline-tiers", "Index-Translate-2B.Q6_K.gguf"),
                null, Path.Combine(app, "runtime", "llama", "llama-server.exe"), preferencePath);
#else
            if (Environment.GetEnvironmentVariable(EnableVariable) != "1")
            {
                string root = AppDomain.CurrentDomain.BaseDirectory;
                string bundledFast = Path.Combine(root, "models", "offline-tiers", "Index-Translate-2B.Q8_0.gguf");
                string bundledServer = Path.Combine(root, "runtime", "llama", "llama-server.exe");
                if (!File.Exists(bundledFast) || !File.Exists(bundledServer)) return null;
                var component = new QualityModelComponent(root);
                return new CandidateModels(bundledFast, component.InstalledPath, bundledServer, preferencePath, component);
            }
            var fast = FindLocalFile("SCREEN_TRANSLATION_FAST_MODEL", ".gguf");
            var quality = FindLocalFile("SCREEN_TRANSLATION_QUALITY_MODEL", ".gguf");
            var server = FindLocalFile(ServerVariable, ".exe");
            if (fast == null || quality == null || server == null || string.Equals(fast, quality, StringComparison.OrdinalIgnoreCase))
                return null;
            return new CandidateModels(fast, quality, server, preferencePath);
#endif
        }

        private static string FindLocalFile(string variable, string extension)
        {
            string value = Environment.GetEnvironmentVariable(variable);
            if (string.IsNullOrEmpty(value) || value.Length < 4 || value[1] != ':' ||
                (value[2] != '\\' && value[2] != '/'))
                return null;
            try
            {
                string full = Path.GetFullPath(value);
                var drive = new DriveInfo(Path.GetPathRoot(full));
                return drive.DriveType != DriveType.Network &&
                    string.Equals(Path.GetExtension(full), extension, StringComparison.OrdinalIgnoreCase) &&
                    File.Exists(full) ? full : null;
            }
            catch (ArgumentException) { return null; }
            catch (IOException) { return null; }
            catch (SecurityException) { return null; }
            catch (NotSupportedException) { return null; }
        }

        private static bool TryReadTier(string path, out TranslationTier tier)
        {
            tier = TranslationTier.Fast;
            if (string.IsNullOrEmpty(path)) return false;
            try
            {
                string value = File.ReadAllText(path).Trim();
                if (value == "quality") tier = TranslationTier.Quality;
                else if (value != "fast") return false;
                return true;
            }
            catch (IOException) { return false; }
            catch (UnauthorizedAccessException) { return false; }
            catch (SecurityException) { return false; }
        }

        private static string GetPortableSettingsPath()
        {
            try
            {
                using (var identity = WindowsIdentity.GetCurrent())
                using (var hash = SHA256.Create())
                {
                    if (identity.User == null) return null;
                    var owner = Encoding.UTF8.GetBytes(Environment.MachineName + "\n" + identity.User.Value);
                    var suffix = BitConverter.ToString(hash.ComputeHash(owner)).Replace("-", "").Substring(0, 24);
                    return Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "settings", "model-tier-" + suffix + ".txt");
                }
            }
            catch (SecurityException) { return null; }
            catch (UnauthorizedAccessException) { return null; }
        }

        private string SavedTierPath(out TranslationTier tier)
        {
            // Once a portable setting exists for this user and machine, keep writing to it.
            if (TryReadTier(portableSettingsPath, out tier)) return portableSettingsPath;
            return TryReadTier(settingsPath, out tier) ? settingsPath : null;
        }

        internal bool SaveTier(TranslationTier tier)
        {
            if (tier == TranslationTier.Quality && !QualityModelUsable) return false;
            TranslationTier saved;
            var path = QualityModelInstalled ? SavedTierPath(out saved) : null;
            if (path == null) return tier == TranslationTier.Fast;
            string value = TierName(tier);
            return TrySaveTier(path, value) || (path == settingsPath && TrySaveTier(portableSettingsPath, value));
        }

        private static bool TrySaveTier(string path, string value)
        {
            if (string.IsNullOrEmpty(path)) return false;
            string folder = Path.GetDirectoryName(path);
            try
            {
                Directory.CreateDirectory(folder);
                if (!File.Exists(path))
                    WriteTier(path, value, FileMode.CreateNew);
                else
                    ReplaceTier(path, value, folder);
                return true;
            }
            catch (IOException) { return false; }
            catch (UnauthorizedAccessException) { return false; }
            catch (SecurityException) { return false; }
        }

        private static void ReplaceTier(string path, string value, string folder)
        {
            const int UnableToRemoveReplaced = unchecked((int)0x80070497);
            string temporary = Path.Combine(folder, ".candidate-tier-" + Guid.NewGuid().ToString("N") + ".tmp");
            try
            {
                File.WriteAllText(temporary, value);
                File.Replace(temporary, path, null);
            }
            catch (UnauthorizedAccessException)
            {
                WriteTier(path, value, FileMode.Open);
            }
            catch (IOException error)
            {
                if (error.HResult != UnableToRemoveReplaced) throw;
                // A redirected profile may permit writing the file but deny replacing it.
                WriteTier(path, value, FileMode.Open);
            }
            finally
            {
                try { File.Delete(temporary); }
                catch (IOException) { }
                catch (UnauthorizedAccessException) { }
                catch (SecurityException) { }
            }
        }

        private static void WriteTier(string path, string value, FileMode mode)
        {
            byte[] bytes = Encoding.ASCII.GetBytes(value);
            using (var output = new FileStream(path, mode, FileAccess.Write, FileShare.None))
            {
                output.Write(bytes, 0, bytes.Length);
                output.SetLength(bytes.Length);
                output.Flush(true);
            }
        }
    }

    internal sealed class TranslationWorker : IDisposable
    {
        private const int CandidateWarmupSeconds = 90;
        private const int WorkerExitWaitMilliseconds = 1500;
        private readonly JavaScriptSerializer json = new JavaScriptSerializer();
        private readonly System.Threading.SemaphoreSlim channel = new System.Threading.SemaphoreSlim(1, 1);
        private readonly object workerState = new object();
        private readonly CandidateModels candidates;
        private Process process;
        private WorkerJob job;
        private StreamWriter input;
        private StreamReader output;
        private bool disposed;
        private TranslationTier? activeTier;
        private int processGeneration;
        private double pythonProcessStartMilliseconds;

        internal TranslationWorker(CandidateModels candidates = null) { this.candidates = candidates; }
        internal TranslationTier? PreferredTier { get { return candidates == null ? (TranslationTier?)null : candidates.PreferredTier; } }
        internal TranslationTier? ActiveTier { get { lock (workerState) return activeTier; } }

        internal bool UseFastTierOnDemand()
        {
            lock (workerState)
            {
                if (candidates == null || disposed || activeTier.HasValue || process != null)
                    return false;
                activeTier = TranslationTier.Fast;
                return true;
            }
        }
        internal bool CanManageQuality { get { return candidates != null && candidates.CanManageQuality; } }
        internal bool QualityModelInstalled { get { return candidates != null && candidates.QualityModelInstalled; } }
        internal string QualityMediaSource { get { return candidates == null ? null : candidates.QualityMediaSource; } }
        internal bool QualityModelEnabled { get { return candidates != null && candidates.QualityModelEnabled; } }
        internal bool EnableQualityModel() { return candidates != null && candidates.EnableQuality(); }
        internal void InstallQualityModel(string source) { candidates.InstallQualityModel(source); }

        internal async Task RemoveQualityModelAsync()
        {
            await channel.WaitAsync().ConfigureAwait(false);
            try
            {
                if (ActiveTier == TranslationTier.Quality)
                    throw new InvalidOperationException("请先切换到快速挡，再移除 9B 扩展。");
                candidates.RemoveQualityModel();
            }
            finally { channel.Release(); }
        }

        internal Task<bool> ActivateTierAsync(TranslationTier requested, bool remember)
        {
            if (candidates == null || (requested == TranslationTier.Quality && !QualityModelEnabled))
                return Task.FromResult(false);
            return Task.Run(() => ActivateTierInBackgroundAsync(requested, remember));
        }

        private async Task<bool> ActivateTierInBackgroundAsync(TranslationTier requested, bool remember)
        {
            await channel.WaitAsync().ConfigureAwait(false);
            try
            {
                if (requested == TranslationTier.Quality && !QualityModelEnabled) return false;
                TranslationTier? previous;
                int version;
                lock (workerState)
                {
                    if (disposed) return false;
                    previous = activeTier;
                    if (previous == requested) return true;
                    version = ++processGeneration;
                }

                if (await RetireForSwitchAsync().ConfigureAwait(false))
                {
                    if (await TryLoadTierAsync(requested, remember, version).ConfigureAwait(false))
                        return true;
                    if (await RetireForSwitchAsync().ConfigureAwait(false) && previous.HasValue)
                    {
                        if (await TryLoadTierAsync(previous.Value, false, version).ConfigureAwait(false))
                            return false;
                        await RetireForSwitchAsync().ConfigureAwait(false);
                    }
                }
                lock (workerState) activeTier = null;
                return false;
            }
            finally { channel.Release(); }
        }

        private async Task<bool> TryLoadTierAsync(TranslationTier tier, bool remember, int version)
        {
            try
            {
                var reply = await ExchangeInChannelAsync(new { command = "warmup", language = "en" },
                    CandidateWarmupSeconds, null, version, tier).ConfigureAwait(false);
                if (!reply.ready || !string.IsNullOrWhiteSpace(reply.error))
                    return false;
                lock (workerState)
                {
                    if (disposed || version != processGeneration || (remember && !candidates.SaveTier(tier)))
                        return false;
                    activeTier = tier;
                    return true;
                }
            }
            catch (InvalidOperationException) { return false; }
            catch (OperationCanceledException) { return false; }
            catch (ArgumentException) { return false; }
        }

        private async Task<bool> RetireForSwitchAsync()
        {
            StreamWriter writer = null;
            StreamReader reader = null;
            lock (workerState)
            {
                if (job != null && process != null && !process.HasExited)
                {
                    writer = input;
                    reader = output;
                }
            }
            if (writer != null)
            {
                try
                {
                    await ReceiveAsync(SendAsync(writer, reader, new { command = "shutdown" }, null), 3)
                        .ConfigureAwait(false);
                }
                catch (IOException) { }
                catch (InvalidOperationException) { }
                catch (TimeoutException) { }
            }
            lock (workerState) return !disposed && TryStop();
        }

        public async Task<string> TranslateAsync(string language, string text)
        {
            var result = await TranslateResultAsync(language, text);
            if (!string.IsNullOrWhiteSpace(result.error))
                throw new InvalidOperationException(result.error);
            if (string.IsNullOrWhiteSpace(result.text))
                throw new InvalidOperationException("离线模型没有返回译文。");
            return result.text;
        }

        internal Task<EngineReply> TranslateResultAsync(string language, string text, string cancelEvent = null,
                                                       bool align = false)
        {
            return ExchangeAsync(new { language, text, cancel_event = cancelEvent, align }, ActiveTier.HasValue ? 90 : 25);
        }

        public async Task<string> ReadEnglishAsync(string image)
        {
            var result = await ReadEnglishResultAsync(image, false);
            return string.IsNullOrWhiteSpace(result.error) ? result.text ?? "" : null;
        }

        internal Task<EngineReply> ReadEnglishResultAsync(string image, bool layout)
        {
            return ExchangeAsync(layout ? new { layout = true } : null, 12, image);
        }

        internal Task<EngineReply> ReadMappedEnglishResultAsync(ScreenReader.MappedCapture capture, bool layout)
        {
            return ExchangeAsync(new
            {
                command = "ocr_map",
                layout = layout,
                name = capture.Name,
                width = capture.Width,
                height = capture.Height
            }, 12);
        }

        public async Task WarmTranslationAsync(string language)
        {
            var result = await ExchangeAsync(new { command = "warmup", language },
                                             ActiveTier.HasValue ? CandidateWarmupSeconds : 25);
            if (!string.IsNullOrWhiteSpace(result.error))
                throw new InvalidOperationException(result.error);
            if (!result.ready)
                throw new InvalidOperationException("离线模型未就绪。");
        }

        public async Task<bool> WarmEnglishAsync()
        {
            var result = await ExchangeAsync(new { command = "warm_ocr" }, 20);
            return string.IsNullOrWhiteSpace(result.error);
        }

        private Task<EngineReply> ExchangeAsync(object request, int timeoutSeconds, string image = null)
        {
            int version;
            lock (workerState)
                version = processGeneration;
            return Task.Run(() => ExchangeInBackgroundAsync(request, timeoutSeconds, image, version));
        }

        private async Task<EngineReply> ExchangeInBackgroundAsync(object request, int timeoutSeconds, string image, int version)
        {
            await channel.WaitAsync().ConfigureAwait(false);
            try
            {
                return await ExchangeInChannelAsync(request, timeoutSeconds, image, version, ActiveTier)
                    .ConfigureAwait(false);
            }
            finally { channel.Release(); }
        }

        private async Task<EngineReply> ExchangeInChannelAsync(object request, int timeoutSeconds, string image,
                                                              int version, TranslationTier? tier)
        {
            try
            {
                StreamWriter writer;
                StreamReader reader;
                double pythonStart;
                bool startNeeded;
                lock (workerState)
                {
                    if (disposed)
                        throw new ObjectDisposedException("TranslationWorker");
                    if (version != processGeneration)
                        throw new OperationCanceledException();
                    startNeeded = process == null || process.HasExited;
                    if (startNeeded && !TryStop())
                        throw new EngineExchangeException("worker_start", "当前模型还在退出，请稍候再试。");
                }

                if (startNeeded) Start(tier, version);
                lock (workerState)
                {
                    if (disposed || version != processGeneration) throw new OperationCanceledException();
                    writer = input;
                    reader = output;
                    pythonStart = pythonProcessStartMilliseconds;
                }

                string response = await ReceiveAsync(SendAsync(writer, reader, request, image), timeoutSeconds)
                    .ConfigureAwait(false);
                if (response == null)
                    throw new IOException("Offline engine exited.");
                var result = json.Deserialize<EngineReply>(response);
                if (result == null)
                    throw new IOException("Offline engine returned no result.");
                if (result.performance != null)
                    result.performance.host_python_process_start_ms = pythonStart;
                return result;
            }
            catch (TimeoutException)
            {
                lock (workerState)
                {
                    if (disposed || version != processGeneration) throw new OperationCanceledException();
                    TryStop();
                }
                throw new EngineExchangeException("worker_timeout", "离线引擎响应超时，请重试。");
            }
            catch (IOException)
            {
                int? exitCode = null;
                lock (workerState)
                {
                    if (disposed || version != processGeneration) throw new OperationCanceledException();
                    if (process != null && process.WaitForExit(200))
                        exitCode = process.ExitCode;
                    TryStop();
                }
                var reason = exitCode.HasValue
                    ? "离线引擎退出（0x" + exitCode.Value.ToString("X8") + "）。"
                    : "离线引擎连接中断。";
                throw new EngineExchangeException("worker_connection", reason);
            }
        }

        private static async Task<string> ReceiveAsync(Task<string> response, int timeoutSeconds)
        {
            using (var timeout = new System.Threading.CancellationTokenSource())
            {
                var limit = Task.Delay(TimeSpan.FromSeconds(timeoutSeconds), timeout.Token);
                if (await Task.WhenAny(response, limit).ConfigureAwait(false) != response)
                {
                    ObserveFailure(response);
                    throw new TimeoutException();
                }
                timeout.Cancel();
                return await response.ConfigureAwait(false);
            }
        }

        private static void ObserveFailure(Task response)
        {
            response.ContinueWith(failed => failed.Exception,
                TaskContinuationOptions.OnlyOnFaulted | TaskContinuationOptions.ExecuteSynchronously);
        }

        private async Task<string> SendAsync(StreamWriter writer, StreamReader reader, object request, string image)
        {
            if (image == null)
            {
                await writer.WriteLineAsync(json.Serialize(request)).ConfigureAwait(false);
            }
            else
            {
                await writer.WriteAsync(request == null ? "{\"command\":\"ocr\",\"image\":\"" :
                    "{\"command\":\"ocr\",\"layout\":true,\"image\":\"").ConfigureAwait(false);
                await writer.WriteAsync(image).ConfigureAwait(false);
                await writer.WriteLineAsync("\"}").ConfigureAwait(false);
            }
            await writer.FlushAsync().ConfigureAwait(false);
            return await reader.ReadLineAsync().ConfigureAwait(false);
        }

        private void Start(TranslationTier? tier, int version)
        {
            var folder = AppDomain.CurrentDomain.BaseDirectory;
#if RELEASE_PACKAGED
            try { ReleaseIntegrity.Verify(folder); }
            catch (Exception error)
            {
                if (!(error is IOException || error is UnauthorizedAccessException || error is SecurityException ||
                      error is System.Security.Cryptography.CryptographicException || error is InvalidDataException)) throw;
                throw new EngineExchangeException("package_integrity",
                    "离线文件校验失败。请重新完整解压原始 1.0 压缩包再试。", error);
            }
#endif
            var python = Path.Combine(folder, "runtime", "python.exe");
            if (!File.Exists(python))
                throw new EngineExchangeException("worker_start", "找不到离线运行时，请保留同目录的 runtime 文件夹。");

            var options = new ProcessStartInfo(python, "-u -B \"" + Path.Combine(folder, "translate.py") + "\"")
            {
                UseShellExecute = false,
                WorkingDirectory = folder,
                CreateNoWindow = true,
                RedirectStandardInput = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                StandardOutputEncoding = Encoding.UTF8
            };
            options.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
            options.EnvironmentVariables.Remove(CandidateModels.EnableVariable);
            options.EnvironmentVariables.Remove(CandidateModels.TierVariable);
            options.EnvironmentVariables.Remove(CandidateModels.ModelVariable);
            options.EnvironmentVariables.Remove(CandidateModels.ServerVariable);
            if (tier.HasValue)
            {
                options.EnvironmentVariables[CandidateModels.EnableVariable] = "1";
                options.EnvironmentVariables[CandidateModels.TierVariable] = CandidateModels.TierName(tier.Value);
                options.EnvironmentVariables[CandidateModels.ModelVariable] = candidates.ModelPath(tier.Value);
                options.EnvironmentVariables[CandidateModels.ServerVariable] = candidates.Server;
            }
            Process startedProcess = null;
            WorkerJob startedJob = null;
            Stream startedInputPipe = null;
            StreamReader startedOutput = null;
            bool published = false;
            try
            {
                var creation = Stopwatch.StartNew();
                startedProcess = Process.Start(options);
                double creationMilliseconds = creation.Elapsed.TotalMilliseconds;
                startedInputPipe = startedProcess.StandardInput.BaseStream;
                startedOutput = startedProcess.StandardOutput;
                if (tier.HasValue) startedJob = new WorkerJob(startedProcess);
                var startedInput = new StreamWriter(startedInputPipe, new UTF8Encoding(false), 1024, true);
                startedProcess.BeginErrorReadLine();

                // The channel serializes starts. Retire or dispose can invalidate a start while Windows creates it.
                lock (workerState)
                {
                    if (disposed || version != processGeneration) throw new OperationCanceledException();
                    process = startedProcess;
                    job = startedJob;
                    input = startedInput;
                    output = startedOutput;
                    pythonProcessStartMilliseconds = creationMilliseconds;
                    published = true;
                }
            }
            catch (System.ComponentModel.Win32Exception error)
            {
                throw new EngineExchangeException("worker_start", "本地翻译引擎启动失败。请检查 Python 环境。", error);
            }
            finally
            {
                if (!published && startedProcess != null)
                {
                    try
                    {
                        using (startedProcess)
                        using (startedJob)
                        using (startedInputPipe)
                        using (startedOutput)
                        {
                            if (startedJob != null)
                            {
                                startedJob.Terminate();
                                startedJob.WaitForExit();
                            }
                            else
                                StopWorkerProcess(startedProcess);
                        }
                    }
                    catch (IOException) { } // Closing a broken pipe must not replace the startup error.
                }
            }
        }

        private static bool StopWorkerProcess(Process worker)
        {
            if (worker == null) return true;
            try
            {
                if (!worker.HasExited) worker.Kill();
                return worker.WaitForExit(WorkerExitWaitMilliseconds);
            }
            catch (InvalidOperationException) { return false; }
            catch (System.ComponentModel.Win32Exception) { return false; }
        }

        private bool TryStop()
        {
            try
            {
                if (job == null) return StopWorkerProcess(process);
                job.Terminate();
                return job.WaitForExit();
            }
            finally
            {
                // Closing the job requests tree termination even if the bounded wait could not confirm it.
                if (job != null) job.Dispose();
                job = null;
                // Process.Dispose does not close the redirected streams exposed to this client.
                try { if (input != null) input.BaseStream.Dispose(); }
                catch (IOException) { }
                try { if (output != null) output.Dispose(); }
                catch (IOException) { }
                if (process != null) process.Dispose();
                process = null;
                input = null;
                output = null;
            }
        }

        public void Dispose()
        {
            lock (workerState)
            {
                if (disposed) return;
                disposed = true;
                TryStop();
            }
        }

        public bool? ReleaseIdleProcess()
        {
            lock (workerState)
            {
                if (disposed) return null;
                processGeneration++;
                return process == null && job == null ? (bool?)null : TryStop();
            }
        }

        internal sealed class EngineReply
        {
            public bool ready { get; set; }
            public string text { get; set; }
            public string error { get; set; }
            public string status { get; set; }
            public EnginePerformance performance { get; set; }
            public EngineLayoutBlock[] layout { get; set; }
            public Dictionary<string, string> aligned { get; set; }
            public string verified_text { get; set; }
            public EngineVerifiedBlock[] verified_blocks { get; set; }
            public int? preserved_blocks { get; set; }
            public int? failed_blocks { get; set; }
        }

        internal sealed class EngineVerifiedBlock
        {
            public string source { get; set; }
            public string text { get; set; }
        }

        internal sealed class EngineLayoutBlock
        {
            public string source { get; set; }
            public string exact { get; set; }
            public EngineLayoutSpan[] spans { get; set; }
        }

        internal sealed class EngineLayoutSpan
        {
            public string source { get; set; }
            public int left { get; set; }
            public int top { get; set; }
            public int right { get; set; }
            public int bottom { get; set; }
        }

        internal sealed class EnginePerformance
        {
            public string backend { get; set; }
            public double? model_load_ms { get; set; }
            public double? decode_ms { get; set; }
            public int? decode_calls { get; set; }
            public int? prompt_n { get; set; }
            public double? prompt_ms { get; set; }
            public int? predicted_n { get; set; }
            public double? predicted_ms { get; set; }
            public double? cleanup_ms { get; set; }
            public string failure_stage { get; set; }
            public double? host_python_process_start_ms { get; set; }
            public double? worker_init_ms { get; set; }
            public double? model_resolve_ms { get; set; }
            public double? asset_check_ms { get; set; }
            public double? device_probe_ms { get; set; }
            public string device_probe_status { get; set; }
            public double? server_start_ms { get; set; }
            public double? server_ready_ms { get; set; }
            public double? prewarm_ms { get; set; }
            public double? startup_cleanup_ms { get; set; }
            public int? start_attempts { get; set; }
            public bool? shared_embedding { get; set; }
            public string recovered_from_stage { get; set; }
            public string startup_failure_stage { get; set; }
        }

        internal sealed class EngineExchangeException : InvalidOperationException
        {
            internal readonly string Stage;

            internal EngineExchangeException(string stage, string message, Exception cause = null) : base(message, cause)
            {
                Stage = stage;
            }
        }

        internal sealed class WorkerJob : IDisposable
        {
            private const int BasicAccounting = 1, ExtendedLimits = 9;
            private const uint KillOnClose = 0x2000;
            private static readonly int LimitsSize = Marshal.SizeOf(typeof(JobLimits));
            private static readonly int AccountingSize = Marshal.SizeOf(typeof(JobAccounting));
            private readonly SafeFileHandle job;

            internal WorkerJob(Process worker)
            {
                job = CreateJobObject(IntPtr.Zero, null);
                var limits = new JobLimits();
                limits.Basic.Flags = KillOnClose;
                // The service reads stdin before launching its model child. Bind its process tree
                // before sending a request, so it is also cleaned up if the app or worker exits abnormally.
                if (job.IsInvalid || !SetInformationJobObject(job, ExtendedLimits, ref limits, LimitsSize) ||
                    !AssignProcessToJobObject(job, worker.Handle))
                {
                    int error = Marshal.GetLastWin32Error();
                    job.Dispose();
                    throw new System.ComponentModel.Win32Exception(error);
                }
            }

            internal void Terminate() { TerminateJobObject(job, 1); }

            internal bool WaitForExit()
            {
                var timer = Stopwatch.StartNew();
                do
                {
                    JobAccounting counts;
                    if (!QueryInformationJobObject(job, BasicAccounting, out counts, AccountingSize, IntPtr.Zero))
                        return false;
                    if (counts.ActiveProcesses == 0) return true;
                    System.Threading.Thread.Sleep(10);
                } while (timer.ElapsedMilliseconds < WorkerExitWaitMilliseconds);
                return false;
            }

            public void Dispose() { job.Dispose(); }

            [StructLayout(LayoutKind.Sequential)]
            private struct BasicLimits
            {
                internal long ProcessTime, JobTime;
                internal uint Flags;
                internal UIntPtr MinWorkingSet, MaxWorkingSet;
                internal uint ActiveProcessLimit;
                internal UIntPtr Affinity;
                internal uint PriorityClass, SchedulingClass;
            }

            [StructLayout(LayoutKind.Sequential)]
            private struct IoCounters
            {
                internal ulong Reads, Writes, OtherOperations, ReadBytes, WrittenBytes, OtherBytes;
            }

            [StructLayout(LayoutKind.Sequential)]
            private struct JobLimits
            {
                internal BasicLimits Basic;
                internal IoCounters Io;
                internal UIntPtr ProcessMemory, JobMemory, PeakProcessMemory, PeakJobMemory;
            }

            [StructLayout(LayoutKind.Sequential)]
            private struct JobAccounting
            {
                internal long UserTime, KernelTime, PeriodUserTime, PeriodKernelTime;
                internal uint PageFaults, TotalProcesses, ActiveProcesses, TerminatedProcesses;
            }

            [DllImport("kernel32.dll", EntryPoint = "CreateJobObjectW", CharSet = CharSet.Unicode, SetLastError = true)]
            private static extern SafeFileHandle CreateJobObject(IntPtr attributes, string name);

            [DllImport("kernel32.dll", SetLastError = true)]
            private static extern bool SetInformationJobObject(SafeFileHandle job, int infoClass,
                                                              ref JobLimits info, int length);

            [DllImport("kernel32.dll", SetLastError = true)]
            private static extern bool AssignProcessToJobObject(SafeFileHandle job, IntPtr process);

            [DllImport("kernel32.dll", SetLastError = true)]
            private static extern bool TerminateJobObject(SafeFileHandle job, uint exitCode);

            [DllImport("kernel32.dll", SetLastError = true)]
            private static extern bool QueryInformationJobObject(SafeFileHandle job, int infoClass, out JobAccounting info,
                                                                int length, IntPtr returnLength);
        }
    }
}
