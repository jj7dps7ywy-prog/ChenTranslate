using System;
using System.Collections.Generic;
using System.Drawing;
using System.Text;

namespace ScreenText
{
    internal sealed class LiveInlineSpan
    {
        internal readonly string Source;
        internal readonly Rectangle Bounds;
        internal readonly int Characters;

        internal LiveInlineSpan(string source, Rectangle bounds)
        {
            Source = (source ?? "").Trim();
            Bounds = bounds;
            Characters = LiveInlineTracking.CountCharacters(Source);
        }
    }

    internal sealed class LiveInlineBlock
    {
        internal readonly string Source, Scope;
        internal readonly Rectangle Bounds;
        internal readonly Rectangle? Viewport;
        internal readonly IList<LiveInlineSpan> Spans;
        internal readonly bool? Complete;

        internal LiveInlineBlock(string source, Rectangle bounds, IList<LiveInlineSpan> spans = null,
                                 Rectangle? viewport = null, bool? complete = null, string scope = null)
        {
            Source = (source ?? "").Trim();
            Bounds = bounds;
            Spans = spans;
            Viewport = viewport;
            Complete = complete;
            Scope = scope ?? "";
        }
    }

    internal sealed class LiveInlinePlacement
    {
        internal readonly long Key;
        internal readonly string Source, ObservedSource;
        internal readonly Rectangle Bounds;
        internal readonly Rectangle Viewport;
        internal readonly bool FullyVisible;

        internal LiveInlinePlacement(long key, string source, string observedSource, Rectangle bounds, bool fullyVisible,
                                     Rectangle viewport)
        {
            Key = key;
            Source = source;
            ObservedSource = observedSource;
            Bounds = bounds;
            FullyVisible = fullyVisible;
            Viewport = viewport;
        }
    }

    internal sealed class LiveInlineTracking
    {
        private const int DormantFrames = 8;
        private const int DormantLimit = 64;
        private List<Track> tracks = new List<Track>();
        private long nextKey;

        internal IList<string> UnsafeSources { get; private set; }

        internal LiveInlineTracking()
        {
            UnsafeSources = new string[0];
        }

        internal void Reset()
        {
            tracks.Clear();
            UnsafeSources = new string[0];
        }

        internal IList<LiveInlinePlacement> Observe(Rectangle viewport, IList<LiveInlineBlock> blocks)
        {
            var placements = new List<LiveInlinePlacement>();
            var unsafeSources = new HashSet<string>(StringComparer.Ordinal);
            var next = new List<Track>();
            var current = new List<Observation>();
            if (blocks != null && HasArea(viewport))
            {
                var locations = new Dictionary<Tuple<string, Rectangle, Rectangle>, Observation>();
                var duplicates = new HashSet<Observation>();
                foreach (var block in blocks)
                {
                    var observation = Read(block, viewport);
                    if (observation == null) continue;
                    var location = Tuple.Create(observation.Scope, observation.Viewport, observation.Bounds);
                    Observation existing;
                    if (locations.TryGetValue(location, out existing))
                    {
                        duplicates.Add(existing);
                        continue;
                    }
                    locations.Add(location, observation);
                    current.Add(observation);
                }
                if (duplicates.Count != 0) current.RemoveAll(duplicates.Contains);
            }

            // Claim exact positions first. A repeated label farther away cannot steal this key.
            var fullMatches = new Dictionary<Observation, Track>();
            var claimed = new HashSet<Track>();
            foreach (var observed in current)
            {
                if (!observed.Complete) continue;
                var exact = FindUniqueTrack(observed, current, claimed, true);
                if (exact == null) continue;
                fullMatches.Add(observed, exact);
                claimed.Add(exact);
            }
            MergeClippedRows(current, fullMatches, unsafeSources);
            var clips = new Dictionary<Observation, Clip>();
            var uses = new Dictionary<Track, int>();
            foreach (var observed in current)
            {
                if (fullMatches.ContainsKey(observed)) continue;
                Clip match = null;
                foreach (var track in tracks)
                {
                    if (claimed.Contains(track) || !SameViewport(track.Full, observed)) continue;
                    var clip = FindClip(track, observed);
                    if (clip == null) continue;
                    if (match != null || HasVisibleCopy(track, current))
                    {
                        match = Clip.Ambiguous;
                        break;
                    }
                    match = clip;
                }
                if (match == null) continue;
                clips.Add(observed, match);
                if (match.Track != null)
                {
                    int count;
                    uses.TryGetValue(match.Track, out count);
                    uses[match.Track] = count + 1;
                }
            }
            foreach (var use in uses)
                if (use.Value == 1) claimed.Add(use.Key);

            foreach (var observed in current)
            {
                Clip clip;
                if (clips.TryGetValue(observed, out clip))
                {
                    MarkUnsafe(observed, unsafeSources);
                    var previous = clip.Track;
                    if (previous == null || uses[previous] != 1) continue;
                    var mustRestore = previous.MustRestore ||
                        (!clip.Uncertain && clip.Outside * 100L >= previous.Full.Characters * 15L);
                    var key = mustRestore || clip.Uncertain ? 0 : previous.Key == 0 ? ++nextKey : previous.Key;
                    next.Add(new Track(previous.Full, observed.Bounds, key, mustRestore));
                    if (key != 0)
                        placements.Add(new LiveInlinePlacement(key, previous.Full.Source, observed.Source, clip.Bounds, false,
                            observed.Viewport));
                    continue;
                }
                if (!observed.Complete)
                {
                    MarkUnsafe(observed, unsafeSources);
                    continue;
                }
                Track match;
                if (!fullMatches.TryGetValue(observed, out match))
                {
                    match = FindUniqueTrack(observed, current, claimed, false);
                    if (match != null) claimed.Add(match);
                }
                var fullKey = match == null || match.Key == 0 ? ++nextKey : match.Key;
                next.Add(new Track(observed, observed.Bounds, fullKey, false));
                placements.Add(new LiveInlinePlacement(fullKey, observed.Source, observed.Source, observed.Bounds, true,
                    observed.Viewport));
            }

            // Keep a short history of full geometry so a reversed scroll cannot restore only
            // the surviving fragment. An absent placement loses its key immediately.
            var dormant = 0;
            foreach (var track in tracks)
            {
                if (claimed.Contains(track) || track.Missed >= DormantFrames) continue;
                next.Add(new Track(track.Full, track.LastBounds, 0, true, track.Missed + 1));
                if (++dormant == DormantLimit) break;
            }
            tracks = next;
            UnsafeSources = new List<string>(unsafeSources).AsReadOnly();
            return placements;
        }

        private void MergeClippedRows(List<Observation> current, Dictionary<Observation, Track> complete,
                                      HashSet<string> unsafeSources)
        {
            // Reading order can emit the last two lines of a previously grouped paragraph separately.
            var candidates = new List<List<Observation>>();
            var uses = new Dictionary<Observation, int>();
            foreach (var track in tracks)
            {
                var full = track.Full;
                if (full.Spans.Count < 3 || HasVisibleCopy(track, current)) continue;
                var offsets = new HashSet<Point>();
                foreach (var row in current)
                {
                    if (row.Spans.Count != 1 || complete.ContainsKey(row) || !SameViewport(full, row)) continue;
                    foreach (var span in full.Spans)
                    {
                        Point offset;
                        if (span.Source != row.Spans[0].Source || span.Bounds.Size != row.Spans[0].Bounds.Size ||
                            !TryOffset(span.Bounds, row.Spans[0].Bounds, out offset) || !offsets.Add(offset)) continue;
                        var parts = FindShiftedRows(full, offset, current, complete);
                        if (parts == null || parts.Count < 2) continue;
                        candidates.Add(parts);
                        foreach (var part in parts)
                        {
                            int count;
                            uses.TryGetValue(part, out count);
                            uses[part] = count + 1;
                        }
                    }
                }
            }
            foreach (var parts in candidates)
            {
                bool ambiguous = parts.Exists(part => uses[part] != 1);
                int insertAt = current.Count;
                var bounds = parts[0].Bounds;
                var sources = new List<string>(parts.Count);
                var spans = new List<LiveInlineSpan>(parts.Count);
                foreach (var part in parts)
                {
                    int index = current.IndexOf(part);
                    if (index >= 0)
                    {
                        insertAt = Math.Min(insertAt, index);
                        current.RemoveAt(index);
                    }
                    if (ambiguous) unsafeSources.Add(part.Source);
                    bounds = Rectangle.Union(bounds, part.Bounds);
                    sources.Add(part.Source);
                    spans.Add(part.Spans[0]);
                }
                if (!ambiguous)
                    current.Insert(insertAt, new Observation(string.Join("\n", sources), parts[0].Scope,
                        bounds, parts[0].Viewport, spans, 0, false, sources));
            }
        }

        private static List<Observation> FindShiftedRows(Observation full, Point offset, IList<Observation> current,
                                                         Dictionary<Observation, Track> complete)
        {
            Rectangle projected;
            if (!TryShift(full.Bounds, offset, out projected)) return null;
            bool inside = full.Viewport.Contains(projected);
            if (inside && (offset.X != 0 || offset.Y == 0)) return null;
            var parts = new List<Observation>();
            bool missedAfterMatch = false;
            foreach (var span in full.Spans)
            {
                Rectangle shifted;
                if (!TryShift(span.Bounds, offset, out shifted)) return null;
                if (!full.Viewport.Contains(shifted)) continue;
                Observation match = null;
                foreach (var row in current)
                {
                    if (row.Spans.Count != 1 || complete.ContainsKey(row) || !SameViewport(full, row) ||
                        row.Spans[0].Bounds != shifted || row.Spans[0].Source != span.Source) continue;
                    if (match != null) return null;
                    match = row;
                }
                if (match == null)
                {
                    if (!inside) return null;
                    if (parts.Count != 0) missedAfterMatch = true;
                    continue;
                }
                if (missedAfterMatch || parts.Contains(match)) return null;
                parts.Add(match);
            }
            return inside && parts.Count == full.Spans.Count ? null : parts;
        }

        private static void MarkUnsafe(Observation observed, HashSet<string> unsafeSources)
        {
            if (observed.Parts == null)
                unsafeSources.Add(observed.Source);
            else
                unsafeSources.UnionWith(observed.Parts);
        }

        private static bool HasVisibleCopy(Track track, IList<Observation> current)
        {
            foreach (var observed in current)
                if (observed.Complete && SameViewport(track.Full, observed) && track.Full.Source == observed.Source)
                    return true;
            return false;
        }

        private Track FindUniqueTrack(Observation observed, IList<Observation> current, HashSet<Track> claimed,
                                      bool exactPosition)
        {
            Track match = null;
            foreach (var track in tracks)
            {
                if (claimed.Contains(track) || !SameViewport(track.Full, observed) || track.Full.Source != observed.Source ||
                    exactPosition && track.LastBounds != observed.Bounds) continue;
                if (match != null) return null;
                match = track;
            }
            if (match == null) return null;
            foreach (var other in current)
            {
                if (other != observed && SameViewport(other, observed) && other.Source == observed.Source &&
                    (!exactPosition || other.Bounds == observed.Bounds)) return null;
            }
            return match;
        }

        private static Clip FindClip(Track track, Observation observed)
        {
            var full = track.Full;
            if (full.Spans.Count < 2 || full.Source == observed.Source || observed.Spans.Count > full.Spans.Count)
                return null;
            var offsets = new HashSet<Point>();
            Clip result = null;
            foreach (var visible in observed.Spans)
            {
                foreach (var initial in full.Spans)
                {
                    if (initial.Source != visible.Source || !NearlyEqualSize(initial.Bounds, visible.Bounds)) continue;
                    Point offset;
                    if (!TryOffset(initial.Bounds, visible.Bounds, out offset) || !offsets.Add(offset)) continue;
                    var clip = Project(track, observed, offset);
                    if (clip == null) continue;
                    if (result != null) return Clip.Ambiguous;
                    result = clip;
                }
            }
            return result;
        }

        private static Clip Project(Track track, Observation observed, Point offset)
        {
            Rectangle projected;
            if (!TryShift(track.Full.Bounds, offset, out projected)) return null;
            if (observed.Viewport.Contains(projected)) return FindUncertainInteriorClip(track, observed, offset);
            int outside = 0, matched = 0, current = 0;
            bool uncertain = false;
            foreach (var span in track.Full.Spans)
            {
                Rectangle shifted;
                if (!TryShift(span.Bounds, offset, out shifted)) return null;
                var visible = Rectangle.Intersect(observed.Viewport, shifted);
                if (!HasArea(visible))
                {
                    outside += span.Characters;
                    continue;
                }
                if (visible != shifted)
                {
                    uncertain = true;
                    if (current < observed.Spans.Count && visible.Contains(observed.Spans[current].Bounds))
                        current++;
                    continue;
                }
                if (current == observed.Spans.Count || observed.Spans[current].Source != span.Source ||
                    !NearlyEqualBounds(observed.Spans[current].Bounds, shifted)) return null;
                if (observed.Spans[current].Bounds != shifted) uncertain = true;
                matched++;
                current++;
            }
            if (matched == 0 || current != observed.Spans.Count) return null;
            var remaining = Rectangle.Intersect(observed.Viewport, projected);
            if (!remaining.Contains(observed.Bounds))
            {
                if (!NearlyEqualBounds(remaining, observed.Bounds)) return null;
                uncertain = true;
            }
            return new Clip(track, remaining, outside, uncertain);
        }

        private static Clip FindUncertainInteriorClip(Track track, Observation observed, Point offset)
        {
            // A scroll pane can hide lines while their projected positions remain inside the window.
            // Matching successive lines can establish continuity, but not the clipping boundary.
            var spans = track.Full.Spans;
            int count = observed.Spans.Count;
            if (offset.X != 0 || offset.Y == 0 || count == 0 || count >= spans.Count) return null;
            if (count == 1)
            {
                int edge = offset.Y < 0 ? spans.Count - 1 : 0;
                var before = spans[edge];
                var after = observed.Spans[0];
                Rectangle shifted;
                if (after.Characters < 12 || before.Source != after.Source ||
                    !TryShift(before.Bounds, offset, out shifted) || !NearlyEqualBounds(shifted, after.Bounds))
                    return null;
                return new Clip(track, observed.Bounds, 0, true);
            }
            for (int start = 0; start + count <= spans.Count; start++)
            {
                int matched = 0;
                for (; matched < count; matched++)
                {
                    var before = spans[start + matched];
                    var after = observed.Spans[matched];
                    Rectangle shifted;
                    if (before.Source != after.Source || !TryShift(before.Bounds, offset, out shifted) ||
                        !NearlyEqualBounds(shifted, after.Bounds)) break;
                }
                if (matched == count) return new Clip(track, observed.Bounds, 0, true);
            }
            return null;
        }

        private static Observation Read(LiveInlineBlock block, Rectangle viewport)
        {
            if (block == null || !HasArea(block.Bounds)) return null;
            var visible = block.Viewport ?? viewport;
            if (!HasArea(visible) || !viewport.Contains(visible) || !visible.Contains(block.Bounds)) return null;
            var effective = EffectiveText(block.Source);
            if (effective.Length == 0) return null;
            var spans = new List<LiveInlineSpan>();
            if (block.Spans != null)
            {
                var covered = new StringBuilder(effective.Length);
                foreach (var span in block.Spans)
                {
                    if (span == null || !HasArea(span.Bounds) || !block.Bounds.Contains(span.Bounds)) break;
                    spans.Add(span);
                    covered.Append(EffectiveText(span.Source));
                }
                if (spans.Count != block.Spans.Count || covered.ToString() != effective) spans.Clear();
            }
            if (spans.Count == 0) spans.Add(new LiveInlineSpan(block.Source, block.Bounds));
            // A detector rectangle touching the crop boundary cannot establish that its text ended there.
            bool complete = block.Complete ?? (block.Bounds.Left > visible.Left && block.Bounds.Top > visible.Top &&
                block.Bounds.Right < visible.Right && block.Bounds.Bottom < visible.Bottom);
            return new Observation(block.Source, block.Scope, block.Bounds, visible, spans, effective.Length, complete);
        }

        private static bool SameViewport(Observation a, Observation b)
        {
            return a.Viewport == b.Viewport && a.Scope == b.Scope;
        }

        private static bool HasArea(Rectangle bounds)
        {
            return bounds.Width > 0 && bounds.Height > 0 && (long)bounds.X + bounds.Width <= int.MaxValue &&
                (long)bounds.Y + bounds.Height <= int.MaxValue;
        }

        private static bool NearlyEqualSize(Rectangle a, Rectangle b)
        {
            return Math.Abs((long)a.Width - b.Width) <= 2 && Math.Abs((long)a.Height - b.Height) <= 2;
        }

        private static bool NearlyEqualBounds(Rectangle a, Rectangle b)
        {
            return Math.Abs((long)a.Left - b.Left) <= 2 && Math.Abs((long)a.Top - b.Top) <= 2 &&
                Math.Abs((long)a.Right - b.Right) <= 2 && Math.Abs((long)a.Bottom - b.Bottom) <= 2;
        }

        private static bool TryShift(Rectangle bounds, Point offset, out Rectangle shifted)
        {
            long x = (long)bounds.X + offset.X, y = (long)bounds.Y + offset.Y;
            shifted = Rectangle.Empty;
            if (x < int.MinValue || x + bounds.Width > int.MaxValue || y < int.MinValue || y + bounds.Height > int.MaxValue)
                return false;
            shifted = new Rectangle((int)x, (int)y, bounds.Width, bounds.Height);
            return true;
        }

        private static bool TryOffset(Rectangle original, Rectangle observed, out Point offset)
        {
            long dx = (long)observed.X - original.X, dy = (long)observed.Y - original.Y;
            offset = Point.Empty;
            if (dx < int.MinValue || dx > int.MaxValue || dy < int.MinValue || dy > int.MaxValue) return false;
            offset = new Point((int)dx, (int)dy);
            return !offset.IsEmpty;
        }

        private static string EffectiveText(string source)
        {
            var result = new StringBuilder(source.Length);
            foreach (char ch in source)
                if (IsEffective(ch)) result.Append(ch);
            return result.ToString();
        }

        internal static int CountCharacters(string source)
        {
            var count = 0;
            foreach (char ch in source)
                if (IsEffective(ch)) count++;
            return count;
        }

        private static bool IsEffective(char ch)
        {
            return (ch >= 'A' && ch <= 'Z') || (ch >= 'a' && ch <= 'z') || (ch >= '0' && ch <= '9');
        }

        private sealed class Observation
        {
            internal readonly string Source, Scope;
            internal readonly Rectangle Bounds, Viewport;
            internal readonly IList<LiveInlineSpan> Spans;
            internal readonly IList<string> Parts;
            internal readonly int Characters;
            internal readonly bool Complete;

            internal Observation(string source, string scope, Rectangle bounds, Rectangle viewport,
                                 IList<LiveInlineSpan> spans, int characters, bool complete, IList<string> parts = null)
            {
                Source = source;
                Scope = scope;
                Bounds = bounds;
                Viewport = viewport;
                Spans = spans;
                Characters = characters;
                Complete = complete;
                Parts = parts;
            }
        }

        private sealed class Track
        {
            internal readonly Observation Full;
            internal readonly Rectangle LastBounds;
            internal readonly long Key;
            internal readonly bool MustRestore;
            internal readonly int Missed;

            internal Track(Observation full, Rectangle lastBounds, long key, bool mustRestore, int missed = 0)
            {
                Full = full;
                LastBounds = lastBounds;
                Key = key;
                MustRestore = mustRestore;
                Missed = missed;
            }
        }

        private sealed class Clip
        {
            internal static readonly Clip Ambiguous = new Clip(null, Rectangle.Empty, 0, true);
            internal readonly Track Track;
            internal readonly Rectangle Bounds;
            internal readonly int Outside;
            internal readonly bool Uncertain;

            internal Clip(Track track, Rectangle bounds, int outside, bool uncertain)
            {
                Track = track;
                Bounds = bounds;
                Outside = outside;
                Uncertain = uncertain;
            }
        }
    }
}
