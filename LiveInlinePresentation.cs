using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Imaging;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text.RegularExpressions;

namespace ScreenText
{
    // Connect only translations whose source and layout have a provable association.
    internal sealed class LiveInlinePresentation : IDisposable
    {
        internal sealed class Observation
        {
            internal readonly LiveInlineBlock Block;
            internal readonly string Exact;

            internal Observation(LiveInlineBlock block, string exact)
            {
                Block = block;
                Exact = exact;
            }
        }

        private readonly LiveInlineTracking tracking = new LiveInlineTracking();
        private readonly LiveInlineSurface surface = new LiveInlineSurface();
        private IList<LiveInlinePlacement> visible = new LiveInlinePlacement[0];
        private Dictionary<string, string> exact = new Dictionary<string, string>(StringComparer.Ordinal);
        private Dictionary<long, string> accepted = new Dictionary<long, string>();
        private readonly Dictionary<Rectangle, ulong> observedPixels = new Dictionary<Rectangle, ulong>();
        private readonly Dictionary<Rectangle, PixelProbe[]> observedProbes = new Dictionary<Rectangle, PixelProbe[]>();
        private readonly Dictionary<Rectangle, FlatInk> observedInk = new Dictionary<Rectangle, FlatInk>();
        private readonly HashSet<Rectangle> stableBounds = new HashSet<Rectangle>();
        private readonly List<LiveInlineSurface.Tile> displayed = new List<LiveInlineSurface.Tile>();
        private IList<LiveInlineSurface.Tile> lastTiles;
        private bool[] lastShown;
        private List<Rectangle> displayedObstructions;
        private int displayedDpi;
        private bool completeCaptionEvidence;
        private bool verifiedCaptionOnly;
        private bool captionNeedsCurrentFrame;
        internal bool HasDisplayed { get { return displayed.Count != 0; } }
        internal int DisplayedCount { get { return displayed.Count; } }
        internal int CaptionBlockCount { get; private set; }
        internal string VerifiedFallback { get; private set; }
        internal bool OriginalPositionsVerified { get { return visible.Count != 0 && stableBounds.Count == visible.Count; } }

        internal bool ObstructionsChanged(IList<Rectangle> obstructions)
        {
            return lastTiles != null && !displayedObstructions.SequenceEqual(obstructions);
        }

        internal bool Intersects(IList<Rectangle> obstructions)
        {
            return displayed.Any(tile => obstructions.Any(bounds => bounds.IntersectsWith(tile.Bounds)));
        }

        internal static void AddLayout(List<Observation> output, Rectangle target, Size frameSize,
                                       Rectangle crop, Size encodedSize, TranslationWorker.EngineLayoutBlock[] blocks)
        {
            var viewport = ToScreen(crop.Left, crop.Top, crop.Right, crop.Bottom, target, frameSize);
            var scope = crop.ToString();
            foreach (var block in blocks)
            {
                if (block == null || string.IsNullOrWhiteSpace(block.source) || block.spans == null ||
                    block.spans.Length == 0 || block.spans.Length > 100)
                    continue;

                var spans = new List<LiveInlineSpan>(block.spans.Length);
                var box = Rectangle.Empty;
                foreach (var span in block.spans)
                {
                    if (span == null || string.IsNullOrWhiteSpace(span.source) ||
                        span.left < 0 || span.top < 0 || span.right > encodedSize.Width ||
                        span.bottom > encodedSize.Height || span.left >= span.right || span.top >= span.bottom)
                        break;
                    var region = ToScreen(
                        crop.X + (double)span.left * crop.Width / encodedSize.Width,
                        crop.Y + (double)span.top * crop.Height / encodedSize.Height,
                        crop.X + (double)span.right * crop.Width / encodedSize.Width,
                        crop.Y + (double)span.bottom * crop.Height / encodedSize.Height, target, frameSize);
                    spans.Add(new LiveInlineSpan(span.source, region));
                    box = box.IsEmpty ? region : Rectangle.Union(box, region);
                }
                if (spans.Count != block.spans.Length)
                    continue;
                bool complete = box.Top > viewport.Top + 1 && box.Bottom < viewport.Bottom - 1 &&
                                box.Left > viewport.Left + 1 && box.Right < viewport.Right - 1;
                output.Add(new Observation(new LiveInlineBlock(block.source, box, spans, viewport, complete, scope),
                    block.exact));
            }
        }

        private static Rectangle ToScreen(double left, double top, double right, double bottom,
                                           Rectangle target, Size frame)
        {
            double x = (double)target.Width / frame.Width, y = (double)target.Height / frame.Height;
            return Rectangle.FromLTRB(target.Left + (int)Math.Floor(left * x), target.Top + (int)Math.Floor(top * y),
                target.Left + (int)Math.Ceiling(right * x), target.Top + (int)Math.Ceiling(bottom * y));
        }

        internal void Observe(Rectangle viewport, IList<Observation> observations, Bitmap frame)
        {
            visible = tracking.Observe(viewport, observations.Select(item => item.Block).ToArray());
            exact = observations.GroupBy(item => item.Block.Source, StringComparer.Ordinal)
                .Where(group => group.Count() == 1 && group.First().Exact != null)
                .ToDictionary(group => group.Key, group => group.First().Exact, StringComparer.Ordinal);
            observedPixels.Clear();
            observedProbes.Clear();
            observedInk.Clear();
            stableBounds.Clear();
            completeCaptionEvidence = false;
            VerifiedFallback = null;
            foreach (var item in visible)
            {
                var box = TileFrameBounds(frame, viewport, item.Bounds);
                observedPixels[item.Bounds] = LiveWindowCapture.Fingerprint(frame, box);
                stableBounds.Add(item.Bounds);
                if (item.FullyVisible)
                {
                    observedProbes[item.Bounds] = ReadProbes(frame, box);
                    var ink = ReadFlatInk(frame, box);
                    if (ink.HasValue) observedInk[item.Bounds] = ink.Value;
                }
            }
        }

        internal static bool LayoutMatches(Rectangle viewport, IList<Observation> layout, string source,
                                           Bitmap recognized, Bitmap current, bool requireCompleteSource = true)
        {
            return layout.Count != 0 && recognized.Size == current.Size &&
                (!requireCompleteSource ||
                 SourceWords(source).SequenceEqual(SourceWords(string.Join(" ", layout.Select(item => item.Block.Source))))) &&
                layout.All(item => viewport.Contains(item.Block.Bounds) &&
                    TilePixels(recognized, viewport, item.Block.Bounds) == TilePixels(current, viewport, item.Block.Bounds));
        }

        internal bool HasCompleteSourceEvidence(string source)
        {
            return OriginalPositionsVerified && visible.All(item => item.FullyVisible) &&
                SourceWords(source).SequenceEqual(SourceWords(string.Join(" ", visible.Select(item => item.Source))));
        }

        internal bool TryTranslateExactLayout(string source, out string translation, out Dictionary<string, string> aligned)
        {
            translation = null;
            aligned = null;
            if (exact.Count != visible.Count || !HasCompleteSourceEvidence(source)) return false;

            // These are whole, individually located OCR cells with translations verified by the OCR glossary.
            var pieces = Regex.Split(source, "([\t\r\n]+)");
            var cells = new Dictionary<string, string>(StringComparer.Ordinal);
            for (int i = 0; i < pieces.Length; i += 2)
            {
                var original = pieces[i].Trim();
                if (original.Length == 0) continue;
                string value;
                if (!exact.TryGetValue(original, out value) || cells.ContainsKey(original)) return false;
                cells.Add(original, value);
                pieces[i] = value;
            }
            if (cells.Count != visible.Count) return false;
            translation = string.Concat(pieces);
            aligned = cells;
            return true;
        }

        private struct PixelProbe
        {
            internal readonly int X, Y, Color;

            internal PixelProbe(int x, int y, int color)
            {
                X = x;
                Y = y;
                Color = color;
            }
        }

        private static PixelProbe[] ReadProbes(Bitmap frame, Rectangle bounds)
        {
            var samples = new List<PixelProbe>();
            for (int row = 0; row < 9; row++)
                for (int col = 0; col < 16; col++)
                {
                    int dx = col * (bounds.Width - 1) / 15, dy = row * (bounds.Height - 1) / 8;
                    samples.Add(new PixelProbe(dx, dy, frame.GetPixel(bounds.Left + dx, bounds.Top + dy).ToArgb() & 0xffffff));
                }
            var colors = samples.GroupBy(probe => probe.Color).OrderByDescending(group => group.Count()).ToArray();
            if (colors.Length < 2) return new PixelProbe[0];
            var foreground = samples.Where(probe => probe.Color != colors[0].Key).ToArray();
            return foreground.Where((probe, index) => index % Math.Max(1, foreground.Length / 8) == 0)
                .Take(8).Concat(colors[0].Take(3)).ToArray();
        }

        private static ulong TilePixels(Bitmap frame, Rectangle viewport, Rectangle bounds)
        {
            return LiveWindowCapture.Fingerprint(frame, TileFrameBounds(frame, viewport, bounds));
        }

        private static Rectangle TileFrameBounds(Bitmap frame, Rectangle viewport, Rectangle bounds)
        {
            double x = (double)frame.Width / viewport.Width, y = (double)frame.Height / viewport.Height;
            var box = Rectangle.FromLTRB((int)Math.Floor((bounds.Left - viewport.Left) * x),
                (int)Math.Floor((bounds.Top - viewport.Top) * y), (int)Math.Ceiling((bounds.Right - viewport.Left) * x),
                (int)Math.Ceiling((bounds.Bottom - viewport.Top) * y));
            box.Intersect(new Rectangle(Point.Empty, frame.Size));
            return box;
        }

        private struct FlatInk
        {
            internal readonly int Color;
            internal readonly ulong Pattern;

            internal FlatInk(int color, ulong pattern)
            {
                Color = color;
                Pattern = pattern;
            }
        }

        private static FlatInk? ReadFlatInk(Bitmap frame, Rectangle box)
        {
            int pixels = box.Width * box.Height;
            if (box.Width < 6 || box.Height < 6 || pixels > 24000) return null;
            var row = new int[box.Width];
            var data = frame.LockBits(box, ImageLockMode.ReadOnly, PixelFormat.Format32bppRgb);
            try
            {
                int paper = Marshal.ReadInt32(data.Scan0) & 0xffffff;
                int color = -1, marked = 0;
                ulong pattern = 14695981039346656037UL;
                for (int y = 0; y < box.Height; y++)
                {
                    Marshal.Copy(IntPtr.Add(data.Scan0, y * data.Stride), row, 0, row.Length);
                    foreach (int raw in row)
                    {
                        int pixel = raw & 0xffffff;
                        bool ink = pixel != paper;
                        if (ink)
                        {
                            if (color >= 0 && color != pixel) return null;
                            color = pixel;
                            marked++;
                        }
                        pattern = unchecked((pattern ^ (ink ? 1UL : 0UL)) * 1099511628211UL);
                    }
                }
                if (marked < pixels / 50 || marked == 0 || marked > pixels * 2 / 5 ||
                    Math.Abs(Luminance(paper) - Luminance(color)) < 72000)
                    return null;
                return new FlatInk(color, pattern);
            }
            finally { frame.UnlockBits(data); }
        }

        private static int Luminance(int color)
        {
            return ((color >> 16) & 255) * 299 + ((color >> 8) & 255) * 587 + (color & 255) * 114;
        }

        private bool SameTile(Bitmap frame, Rectangle viewport, Rectangle bounds, ulong fingerprint)
        {
            var box = TileFrameBounds(frame, viewport, bounds);
            if (LiveWindowCapture.Fingerprint(frame, box) == fingerprint) return true;
            FlatInk previous;
            if (!observedInk.TryGetValue(bounds, out previous)) return false;
            // Keep glyphs only when their color and exact binary silhouette survived a flat background tint.
            var current = ReadFlatInk(frame, box);
            return current.HasValue && current.Value.Color == previous.Color && current.Value.Pattern == previous.Pattern;
        }

        internal bool RemoveChanged(Rectangle viewport, Bitmap frame, IList<Rectangle> obstructions)
        {
            string priorFallback = VerifiedFallback;
            stableBounds.Clear();
            foreach (var observed in observedPixels)
                if (viewport.Contains(observed.Key) && SameTile(frame, viewport, observed.Key, observed.Value))
                    stableBounds.Add(observed.Key);

            var moved = FindScrollMatches(viewport, frame);
            var tiles = new List<LiveInlineSurface.Tile>();
            var fullyVisible = new List<bool>();
            foreach (var item in visible)
            {
                string value;
                if (!accepted.TryGetValue(item.Key, out value)) continue;
                Rectangle box;
                if (stableBounds.Contains(item.Bounds)) box = item.Bounds;
                else if (!moved.TryGetValue(item.Bounds, out box)) continue;
                tiles.Add(new LiveInlineSurface.Tile(box, value));
                fullyVisible.Add(item.FullyVisible);
            }

            bool allSourcesMatch = completeCaptionEvidence && stableBounds.Count + moved.Count == visible.Count;
            var previouslyShown = allSourcesMatch ? ShownTranslations().ToArray() : null;
            if (tiles.Count != 0 || displayed.Count != 0)
            {
                var shown = Display(viewport, displayedDpi, tiles, obstructions);
                VerifiedFallback = string.Join("\n", tiles.Where((tile, index) => !shown[index] && fullyVisible[index])
                    .Select(tile => tile.Text));
            }
            else VerifiedFallback = null;
            if (verifiedCaptionOnly)
                return !captionNeedsCurrentFrame && tiles.Count != 0 && tiles.Count == accepted.Count &&
                    string.Equals(priorFallback, VerifiedFallback, StringComparison.Ordinal);
            // Keep the compact fallback only when every source block and its presentation still agree.
            return allSourcesMatch && previouslyShown.SequenceEqual(ShownTranslations());
        }

        private IEnumerable<string> ShownTranslations()
        {
            return displayed.Select(tile => tile.Text).OrderBy(value => value, StringComparer.Ordinal);
        }

        private Dictionary<Rectangle, Rectangle> FindScrollMatches(Rectangle viewport, Bitmap frame)
        {
            var moved = new Dictionary<Rectangle, Rectangle>();
            if (accepted.Count < 2 || stableBounds.Count == visible.Count)
                return moved;

            double physicalPixelsPerRow = (double)viewport.Height / frame.Height;
            int maxDisplacement = Math.Max(1, (int)Math.Floor(224 / physicalPixelsPerRow));
            var candidates = new Dictionary<LiveInlinePlacement, List<Rectangle>>();
            var bits = frame.LockBits(new Rectangle(Point.Empty, frame.Size), ImageLockMode.ReadOnly, PixelFormat.Format32bppRgb);
            try
            {
                foreach (var item in visible)
                {
                    PixelProbe[] probes;
                    if (!item.FullyVisible || stableBounds.Contains(item.Bounds) || !accepted.ContainsKey(item.Key) ||
                        !observedProbes.TryGetValue(item.Bounds, out probes) || probes.Length == 0) continue;

                    var box = TileFrameBounds(frame, viewport, item.Bounds);
                    var scope = TileFrameBounds(frame, viewport, item.Viewport);
                    if (box.Left < scope.Left || box.Right > scope.Right) continue;
                    int start = Math.Max(-maxDisplacement, scope.Top + 2 - box.Top);
                    int end = Math.Min(maxDisplacement, scope.Bottom - 2 - box.Bottom);
                    var matches = new List<Rectangle>();
                    for (int shift = start; shift <= end; ++shift)
                    {
                        if (shift == 0) continue;
                        int x = box.Left, y = box.Top + shift;
                        bool equal = true;
                        foreach (var probe in probes)
                        {
                            int pixel = Marshal.ReadInt32(bits.Scan0, (y + probe.Y) * bits.Stride + (x + probe.X) * sizeof(int));
                            if ((pixel & 0xffffff) == probe.Color) continue;
                            equal = false;
                            break;
                        }
                        if (equal) matches.Add(new Rectangle(box.X, box.Y + shift, box.Width, box.Height));
                        if (matches.Count > 16) break;
                    }
                    if (matches.Count > 0 && matches.Count <= 16) candidates.Add(item, matches);
                }
            }
            finally { frame.UnlockBits(bits); }

            var unique = new Dictionary<LiveInlinePlacement, Rectangle>();
            foreach (var candidate in candidates)
            {
                var original = candidate.Key.Bounds;
                var originalFrameBox = TileFrameBounds(frame, viewport, original);
                var matches = candidate.Value.Where(box => LiveWindowCapture.Fingerprint(frame, box) == observedPixels[original])
                    .Take(2).ToArray();
                if (matches.Length != 1) continue;
                int delta = (int)Math.Round((matches[0].Y - originalFrameBox.Y) * physicalPixelsPerRow,
                    MidpointRounding.AwayFromZero);
                var shifted = new Rectangle(original.X, original.Y + delta, original.Width, original.Height);
                if (candidate.Key.Viewport.Contains(shifted)) unique.Add(candidate.Key, shifted);
            }
            foreach (var group in unique.GroupBy(match => Tuple.Create(match.Key.Viewport, match.Value.Y - match.Key.Bounds.Y)))
                if (group.Count() >= 2)
                    foreach (var match in group)
                        moved.Add(match.Key.Bounds, match.Value);
            return moved;
        }

        internal void PresentCached(Rectangle viewport, int dpi, IList<Rectangle> obstructions)
        {
            var tiles = new List<LiveInlineSurface.Tile>();
            foreach (var item in visible)
            {
                string value;
                if (stableBounds.Contains(item.Bounds) && (accepted.TryGetValue(item.Key, out value) ||
                    (item.FullyVisible && exact.TryGetValue(item.Source, out value))) && HasChinese(value))
                {
                    accepted[item.Key] = value;
                    tiles.Add(new LiveInlineSurface.Tile(item.Bounds, value));
                }
            }
            Display(viewport, dpi, tiles, obstructions);
        }

        private static bool HasChinese(string value)
        {
            return !string.IsNullOrEmpty(value) && value.Any(ch => ch >= '\u3400' && ch <= '\u9fff');
        }

        private bool[] Display(Rectangle viewport, int dpi, IList<LiveInlineSurface.Tile> tiles, IList<Rectangle> obstructions)
        {
            if (lastTiles != null && tiles.Count == lastTiles.Count && displayedDpi == dpi &&
                !ObstructionsChanged(obstructions) &&
                tiles.Zip(lastTiles, (next, old) => next.Bounds == old.Bounds && next.Text == old.Text).All(match => match))
                return lastShown;

            var shown = surface.Present(viewport, dpi, tiles, obstructions);
            lastTiles = tiles;
            lastShown = shown;
            displayed.Clear();
            displayedDpi = dpi;
            displayedObstructions = obstructions.ToList();
            for (int i = 0; i < shown.Length; i++)
                if (shown[i]) displayed.Add(tiles[i]);
            return shown;
        }

        internal string CurrentSource(string source)
        {
            if (string.IsNullOrWhiteSpace(source) || tracking.UnsafeSources.Count == 0)
                return source;
            var excluded = new HashSet<string>(tracking.UnsafeSources, StringComparer.Ordinal);
            foreach (var fragment in tracking.UnsafeSources)
            {
                if (fragment.IndexOfAny(new[] { '\n', '\t' }) < 0) continue;
                source = Regex.Replace(source, @"(?<!\S)" + Regex.Escape(fragment) + @"(?!\S)", "");
            }
            return string.Join("\n", source.Split('\n').Select(line => string.Join("\t",
                line.Split('\t').Where(cell => !excluded.Contains(cell.Trim()))))).Trim();
        }

        internal string Present(Rectangle viewport, int dpi, string source, string translation,
                                IDictionary<string, string> aligned,
                                IList<Rectangle> obstructions, bool verifiedOnly = false, bool partial = false,
                                TranslationWorker.EngineVerifiedBlock[] verifiedBlocks = null, bool includeUnlocated = false)
        {
            verifiedCaptionOnly = verifiedOnly;
            captionNeedsCurrentFrame = false;
            CaptionBlockCount = 0;
            string target = translation ?? "";
            var lines = target.Split('\n').Select(line => line.Split('\t')
                .Select(cell => new CaptionCell(cell)).ToArray()).ToArray();
            var uniqueTargets = lines.SelectMany(line => line).GroupBy(cell => cell.Text.Trim(), StringComparer.Ordinal)
                .Where(group => group.Count() == 1).ToDictionary(group => group.Key, group => group.First(), StringComparer.Ordinal);
            var sourceCells = new HashSet<string>(source.Split('\n', '\t').Select(cell => cell.Trim())
                .GroupBy(cell => cell, StringComparer.Ordinal).Where(group => group.Count() == 1)
                .Select(group => group.Key), StringComparer.Ordinal);
            var uniqueObserved = verifiedOnly ? new HashSet<string>(visible.GroupBy(item => item.Source, StringComparer.Ordinal)
                .Where(group => group.Count() == 1).Select(group => group.Key), StringComparer.Ordinal) : null;
            var checkedIndices = !verifiedOnly || !partial || verifiedBlocks == null ? null : verifiedBlocks
                .Select((block, index) => new { block, index }).GroupBy(item => item.block.source, StringComparer.Ordinal)
                .Where(group => group.Count() == 1)
                .ToDictionary(group => group.Key, group => group.First().index, StringComparer.Ordinal);
            var tiles = new List<LiveInlineSurface.Tile>();
            var captionCells = new List<CaptionCell>();
            var checkedTiles = new List<int>();
            var coversAll = new List<bool>();
            var fullyVisible = new List<bool>();
            var verified = new Dictionary<long, string>();
            foreach (var item in visible)
            {
                if (!stableBounds.Contains(item.Bounds)) continue;
                string value;
                CaptionCell cell = null;
                bool entire = false;
                int checkedIndex = -1;
                if (!item.FullyVisible)
                {
                    if (!accepted.TryGetValue(item.Key, out value)) continue;
                }
                else if (checkedIndices != null)
                {
                    if (!uniqueObserved.Contains(item.Source) || !checkedIndices.TryGetValue(item.Source, out checkedIndex))
                        continue;
                    value = verifiedBlocks[checkedIndex].text;
                }
                else if (!partial && item.Source == source.Trim())
                {
                    value = target;
                    entire = true;
                }
                else if ((verifiedOnly ? !uniqueObserved.Contains(item.Source) : !sourceCells.Contains(item.Source)) ||
                         ((aligned == null || !aligned.TryGetValue(item.Source, out value)) &&
                          !exact.TryGetValue(item.Source, out value)) ||
                         (!verifiedOnly && (string.IsNullOrWhiteSpace(value) || !uniqueTargets.TryGetValue(value.Trim(), out cell))))
                {
                    if (!partial || !accepted.TryGetValue(item.Key, out value)) continue;
                }

                if (!HasChinese(value))
                    continue;
                verified[item.Key] = value;
                tiles.Add(new LiveInlineSurface.Tile(item.Bounds, value));
                captionCells.Add(cell);
                checkedTiles.Add(checkedIndex);
                coversAll.Add(entire);
                fullyVisible.Add(item.FullyVisible);
            }
            accepted = verified;
            completeCaptionEvidence = verified.Count == visible.Count && HasCompleteSourceEvidence(source);

            var shown = Display(viewport, dpi, tiles, obstructions);
            if (verifiedOnly)
            {
                var locatedFallback = tiles.Where((tile, index) => !shown[index] && fullyVisible[index])
                    .Select(tile => tile.Text).ToArray();
                VerifiedFallback = string.Join("\n", locatedFallback);
                CaptionBlockCount = locatedFallback.Length;
                if (checkedIndices == null || !includeUnlocated) return VerifiedFallback;

                var painted = new HashSet<int>(checkedTiles.Where((index, tile) => index >= 0 && shown[tile]));
                var fallback = verifiedBlocks.Where((block, index) => !painted.Contains(index)).Select(block => block.text);
                // A later frame can only keep subtitle blocks with source geometry to compare against its pixels.
                captionNeedsCurrentFrame = checkedTiles.Count(index => index >= 0) != verifiedBlocks.Length;
                CaptionBlockCount = verifiedBlocks.Length - painted.Count;
                return string.Join("\n", fallback);
            }
            VerifiedFallback = null;
            var covered = new HashSet<CaptionCell>();
            for (int i = 0; i < shown.Length; i++)
            {
                if (!shown[i]) continue;
                if (coversAll[i]) return "";
                if (captionCells[i] != null) covered.Add(captionCells[i]);
            }
            if (covered.Count == 0) return target;
            return string.Join("\n", lines.Select(line => string.Join("\t",
                line.Where(cell => !covered.Contains(cell)).Select(cell => cell.Text)))).Trim();
        }

        private static IEnumerable<string> SourceWords(string source)
        {
            return Regex.Matches(source ?? "", @"\S+").Cast<Match>().Select(word => word.Value)
                .OrderBy(word => word, StringComparer.Ordinal);
        }

        private sealed class CaptionCell
        {
            internal readonly string Text;

            internal CaptionCell(string text)
            {
                Text = text;
            }
        }

        internal void Clear()
        {
            displayed.Clear();
            lastTiles = null;
            lastShown = null;
            displayedObstructions = null;
            VerifiedFallback = null;
            verifiedCaptionOnly = false;
            captionNeedsCurrentFrame = false;
            CaptionBlockCount = 0;
            surface.Clear();
        }

        internal void Reset()
        {
            tracking.Reset();
            visible = new LiveInlinePlacement[0];
            exact.Clear();
            accepted.Clear();
            observedPixels.Clear();
            observedProbes.Clear();
            observedInk.Clear();
            stableBounds.Clear();
            completeCaptionEvidence = false;
            Clear();
        }

        public void Dispose()
        {
            surface.Dispose();
        }
    }
}
