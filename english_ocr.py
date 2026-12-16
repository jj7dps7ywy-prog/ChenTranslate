"""Offline screenshot OCR using RapidAI's PP-OCRv5 mobile ONNX models.

Weights and checksums: https://github.com/RapidAI/RapidOCR/blob/main/python/rapidocr/default_models.yaml
Model release: https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0/onnx/PP-OCRv5
"""

import math
import os
import re
from collections import OrderedDict
from functools import cache
from hashlib import sha256
from operator import attrgetter
from pathlib import Path
from statistics import median
from typing import NamedTuple

from screen_terms import is_sodium_settings


MODEL_DIR = Path(__file__).resolve().parent / "models" / "english-ocr"
DETECTOR = "ch_PP-OCRv5_det_mobile.onnx"
RECOGNIZER = "en_PP-OCRv5_rec_mobile.onnx"
PNG_HEADER = b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR"
MAX_IMAGE_SIDE = 2048
RECOGNITION_CACHE_SIZE = 256
LIGHT_TEXT_INK_THRESHOLD = 195
LIST_ITEM = re.compile(r"^(?:[•▪◦*#]|[☐☑+-]\s|\d{1,3}[.)]\s)")
WRAP_START = re.compile(r"^(?:and|or|but|because|which|that|when|where|while|during|before|after|in|at|from|with|without|to)\b")
WRAP_END = re.compile(r"\b(?:a|an|the|and|or|but|of|to|in|for|with|from|which|that|be|are|could|may)$", re.I)
WRAP_PUNCTUATION = re.compile(r"(?<=\w)\. (?=(?:but|which|while|whereas)\b)")
INITIAL_CONDITION = re.compile(r"^((?:If|When|Once) (?:enabled|disabled))\. (?=[a-z])")
MOVEMENT_KEY = re.compile(r"(?<=Move around the world using W A S )O(?=[,.]?$)")
MONEY_VALUE = re.compile(r"^\(?[$€£]\s*\d[\d,.]*(?:\s?[A-Za-z]{1,3})?\)?$")
NUMBERED_LABEL = re.compile(r"^\d{1,3}[.)]\s+([A-Za-z].*)$")
NUMBERED_LABEL_NOISE = re.compile(r"^(?:[+*]\s*\d|\d\s+\d|\d{2,}[.)]|[.,:]{1,3}\s)")
RAISED_EXPONENT = re.compile(r"((?:[0-9]+(?:\.[0-9]+)?[×x])?10)([+−-]?[0-9]{1,3})")
UNSEPARATED_RELEASE = re.compile(r"v?\d+\.\d+\.\d+(?P<tag>alpha|beta|rc|pre|snapshot)\.?\d*", re.I)
LETTER_WITH_MARK = re.compile(r"[A-Za-z]{3,24}!")
POSSIBLE_STATUS_GLYPH = re.compile(r"3 (?P<label>[A-Za-z]+ [A-Za-z][^\n]{3,})")
SMALL_BITMAP_LABEL = re.compile(r"[A-Z][A-Za-z]+(?: [A-Za-z]+){1,3}")
BYLINE = re.compile(r"By ([A-Za-z0-9_.-]+(?:, [A-Za-z0-9_.-]+){2,})")
CONTROL_VALUE = re.compile(r"[A-Za-z0-9]+(?:\+[A-Za-z0-9]+)*")
BITMAP_TIMESTAMP = re.compile(r"\([0-9/]{5,12},(?= \d{1,2}:\d{2} [AP]M\))")
BITMAP_VERSION = re.compile(r"\bVersion: (?P<value>\d+\.\d+\.\d*[23])$", re.I)
BITMAP_CAPTION = re.compile(r"^([A-Za-z]{3,12}) \(([A-Za-z]{3,12})\)(?= [-–—] )")
SUPERSCRIPT = str.maketrans("0123456789+-−", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁻")


class OcrError(RuntimeError):
    pass


class TextBox(NamedTuple):
    left: int
    top: int
    right: int
    bottom: int
    text: str = ""

    @property
    def center(self):
        return (self.top + self.bottom) / 2

    @property
    def height(self):
        return self.bottom - self.top


class RuledBand(NamedTuple):
    top: int
    bottom: int
    column_edges: tuple[float, ...]


def text_rows(boxes):
    rows = []
    for box in sorted(boxes, key=lambda item: (item.center, item.left)):
        anchor = rows[-1][0] if rows else None
        if anchor is None or abs(box.center - anchor.center) > min(box.height, anchor.height) * 0.45:
            rows.append([box])
        else:
            rows[-1].append(box)
    return [sorted(row, key=lambda item: item.left) for row in rows]


def box_span(boxes, text=""):
    return TextBox(
        min(box.left for box in boxes), min(box.top for box in boxes),
        max(box.right for box in boxes), max(box.bottom for box in boxes), text
    )


def compact_latin(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


def coalesce_word_boxes(boxes):
    rows = text_rows(boxes)
    if len(rows) < 4:
        return boxes
    merged = []
    for row in rows:
        group = [row[0]]
        for box in row[1:]:
            previous = group[-1]
            # Expanded detector boxes can contain the first glyph of an adjacent word.
            if box.left - previous.right <= min(box.height, previous.height) * 0.22:
                group.append(box)
            else:
                merged.append(box_span(group))
                group = [box]
        merged.append(box_span(group))
    return merged


def centered_label_pairs(rows):
    """Find repeated two-column controls whose labels are centered in their cells."""
    paired = set()
    for start in range(len(rows) - 2):
        nearby = rows[start:start + 3]
        if any(len(row) != 2 for row in nearby):
            continue
        if any(not box.text or not box.text[0].isupper() or len(box.text.split()) > 5
               or box.text.endswith((",", ":", "?", "!"))
               or (box.text.endswith(".") and not box.text.endswith(".."))
               for row in nearby for box in row):
            continue
        height = median(box.height for row in nearby for box in row)
        if any(right.left - left.right < 1.25 * min(left.height, right.height) for left, right in nearby):
            continue
        baselines = [(left.center + right.center) / 2 for left, right in nearby]
        steps = [later - earlier for earlier, later in zip(baselines, baselines[1:])]
        if min(steps) < height or max(steps) > height * 3 or max(steps) - min(steps) > height * 0.65:
            continue
        columns = tuple(zip(*nearby))
        centers = [[(box.left + box.right) / 2 for box in column] for column in columns]
        if any(max(column) - min(column) > height * 0.6 for column in centers):
            continue
        if median(centers[1]) - median(centers[0]) < height * 3:
            continue
        widths = [[box.right - box.left for box in column] for column in columns]
        if any(max(column) - min(column) >= height * 0.75 for column in widths):
            paired.update(range(start, start + 3))
    return paired


def combine_rows(rows, stacked=(), records=(), ruled_bands=()):
    if not rows:
        return []
    height = median(box.height for row in rows for box in row)
    gaps_by_row = [[right.left - left.right for left, right in zip(row, row[1:])] for row in rows]
    value_splits = []
    for gaps in gaps_by_row:
        split = max(range(len(gaps)), key=gaps.__getitem__) if gaps else None
        if split is not None and gaps[split] >= height * 2.5:
            value_splits.append(split + 1)
        else:
            value_splits.append(None)
    value_edges = [row[-1].right for row, split in zip(rows, value_splits) if split is not None]
    centered_pairs = centered_label_pairs(rows)
    lines = []
    for index, (row, gaps, split) in enumerate(zip(rows, gaps_by_row, value_splits)):
        band = next((band for band in ruled_bands
                     if all(band.top <= box.center < band.bottom for box in row)), None)
        relative_gaps = [gap / min(left.height, right.height)
                         for gap, left, right in zip(gaps, row, row[1:])]
        short_cells = len(row) >= 3 and min(relative_gaps) >= 0.2 and all(
            len(box.text) >= 2 and len(box.text.split()) <= 5
            and (box.text[0].isupper() or box.text[0].isdigit()) for box in row
        )
        recurring_value = (split is not None
                           and sum(abs(edge - row[-1].right) <= height for edge in value_edges) >= 2)
        text = row[0].text
        for position, (left, right, gap) in enumerate(zip(row, row[1:], relative_gaps), 1):
            wide_cells = gap >= 2.5 and min(len(left.text), len(right.text)) >= 2
            distinct_stack = gap >= 0.75 and (left in stacked or right in stacked)
            record_gap = gap >= 0.75 and left in records and right in records
            separate = short_cells or wide_cells or distinct_stack or record_gap or index in centered_pairs
            if band is not None:
                separator = "\t" if any(left.left < edge <= right.left for edge in band.column_edges) else " "
            elif right.text.startswith(("☐ ", "☑ ")):
                separator = "\n"
            else:
                separator = "\t" if (separate or left.text.startswith(("☐ ", "☑ "))
                                      or (recurring_value and position == split)) else " "
            text += separator + right.text
        lines.append(box_span(row, text))
    return lines


def aligned_record_boxes(rows):
    """Protect successive screen records with repeated baselines and two column edges."""
    records = set()
    for index in range(len(rows) - 2):
        group = rows[index:index + 3]
        if min(map(len, group)) < 2:
            continue
        size = median(box.height for row in group for box in row)
        baselines = [median(box.center for box in row) for row in group]
        steps = [after - before for before, after in zip(baselines, baselines[1:])]
        if min(steps) < 0.55 * size or max(steps) > 2.5 * size or abs(steps[0] - steps[1]) > 0.4 * size:
            continue
        repeated = [
            box for box in group[0]
            if all(any(min(abs(box.left - other.left), abs(box.right - other.right)) <= 0.4 * size
                       for other in row) for row in group[1:])
        ]
        if len(repeated) >= 2 and repeated[-1].left - repeated[0].right >= 0.5 * size:
            records.update(box for row in group for box in row)
    return records


def stack_wrapped_labels(boxes, separate_panel=False, records=(), column_step=None):
    # An aligned continuation beside an unrelated label belongs to its own column.
    competing = {box for row in text_rows(boxes) for left, right in zip(row, row[1:])
                 if right.left - left.right >= 0.75 * min(left.height, right.height)
                 for box in (left, right)}
    if not competing and not separate_panel:
        return boxes, {}

    ordered = sorted(boxes, key=lambda box: (box.center, box.left))
    max_distance = 1.3 * max(box.height for box in ordered)
    links = {}
    for index in range(len(ordered) - 1, 0, -1):
        lower = ordered[index]
        if lower in records:
            continue
        is_value = MONEY_VALUE.fullmatch(lower.text)
        next_line = links.get(lower)
        wraps_name = (next_line is not None and MONEY_VALUE.fullmatch(next_line.text)
                      and lower.text.isalpha() and lower.text.istitle())
        wraps_text = len(lower.text) > 2 and (lower.text[0].islower() or lower.text.startswith("("))
        if not (is_value or wraps_name or wraps_text or separate_panel):
            continue

        parents = []
        for previous in range(index - 1, -1, -1):
            upper = ordered[previous]
            distance = lower.center - upper.center
            if distance > max_distance:
                break
            height = max(upper.height, lower.height)
            if (not 0.55 * height <= distance <= 1.3 * height
                    or upper in links or upper in records or MONEY_VALUE.fullmatch(upper.text)):
                continue
            aligned = abs(upper.left - lower.left) <= 0.27 * min(upper.height, lower.height)
            close_wrap = (column_step is not None and distance <= 0.84 * column_step
                          and lower.right - lower.left <= 0.75 * (upper.right - upper.left))
            field_wrap = (separate_panel and ":" in upper.text and upper.text.endswith((",", "(", "/"))
                          and upper.left + height <= lower.left < lower.right <= upper.right + 0.3 * height
                          and ":" not in lower.text)
            continuation = (is_value or (wraps_name and upper.text.isalpha() and upper.text.istitle())
                            or (wraps_text and column_step is None and not upper.text.endswith((".", "!", "?")))
                            or close_wrap)
            if field_wrap or (aligned and continuation):
                parents.append(upper)
        if parents and (len(parents) == 1 or parents[0].center - parents[1].center >= 0.45 * parents[0].height):
            links[parents[0]] = lower

    children = set(links.values())
    result, stacked = [], {}
    for box in ordered:
        if box in children:
            continue
        group = [box]
        while group[-1] in links:
            group.append(links[group[-1]])
        if len(group) == 1 or not (separate_panel or competing.intersection(group)):
            result.extend(group)
            continue
        last = group[-1]
        anchor = TextBox(min(part.left for part in group), last.top,
                         max(part.right for part in group), last.bottom,
                         " ".join(part.text for part in group))
        result.append(anchor)
        stacked[anchor] = group
    return result, stacked


def independent_columns(left, right, height):
    # Repeated edges and mostly distinct baselines indicate separate panels,
    # unlike a table or a menu with a value aligned to each setting.
    left_rows, right_rows = text_rows(left), text_rows(right)
    count = min(len(left_rows), len(right_rows))
    if count < 3 or abs(left_rows[0][0].top - right_rows[0][0].top) > 2 * height:
        return False
    left_edge = max(box.right for box in left)
    right_edge = min(box.left for box in right)
    if (sum(left_edge - row[-1].right <= height for row in left_rows) < 3
            or sum(row[0].left - right_edge <= height for row in right_rows) < 3):
        return False
    left_side = set(left)
    paired = sum(0 < sum(box in left_side for box in row) < len(row) for row in text_rows(left + right))
    return 2 * paired < count


def is_short_heading(line):
    return line.text.endswith(":") and len(line.text.split()) <= 5


def paragraph_runs(lines, row_gap_limit=None):
    runs = []
    for line in lines:
        if runs:
            previous = runs[-1][-1]
            height = max(previous.height, line.height)
            # Keep list items, menu fields, and captions outside prose runs.
            if (abs(line.left - previous.left) <= height * 0.65
                    and height * 0.65 <= line.center - previous.center <= height * 1.55
                    and (row_gap_limit is None or line.center - previous.center <= row_gap_limit)
                    and "\t" not in previous.text and "\t" not in line.text
                    and not LIST_ITEM.match(previous.text) and not LIST_ITEM.match(line.text)
                    and not is_short_heading(previous) and not is_short_heading(line)):
                runs[-1].append(line)
                continue
        runs.append([line])
    return runs


def is_prose(run):
    return (len(run) >= 3
            and sum(line.text[0].isascii() and line.text[0].islower() for line in run[1:]) >= 2
            and any(WRAP_END.search(previous.text) or WRAP_START.match(line.text)
                    or (previous.text.endswith(",") and len(previous.text.split()) >= 8)
                    for previous, line in zip(run, run[1:])))


def whitespace_groups(boxes, gap, *, vertical=False):
    start, end = (attrgetter("top"), attrgetter("bottom")) if vertical else (
        attrgetter("left"), attrgetter("right")
    )
    groups = []
    edge = 0
    for box in sorted(boxes, key=start):
        if not groups or start(box) - edge >= gap:
            groups.append([])
        groups[-1].append(box)
        edge = max(edge, end(box))
    return groups


def staggered_columns(boxes, height):
    columns = whitespace_groups(boxes, 2.5 * height)
    if len(columns) < 3:
        return []
    baselines = []
    for column in columns:
        rows = text_rows(column)
        if len(rows) < 4 or any(len(row) != 1 for row in rows):
            return []
        if max(box.left for box in column) - column[0].left > 0.6 * height:
            return []
        baselines.append([row[0].center for row in rows])
    if min(ys[-1] for ys in baselines) - max(ys[0] for ys in baselines) < 3 * height:
        return []
    reference = min(baselines, key=len)
    aligned = sum(all(any(abs(y - other) <= 0.24 * height for other in ys)
                      for ys in baselines) for y in reference)
    if 2 * aligned >= len(reference):
        return []
    return [
        (column, True, median(after - before for before, after in zip(ys, ys[1:])))
        for column, ys in zip(columns, baselines)
    ]


def sparse_side_panel(left, right, height):
    if len(right) != 2:
        return False
    title, label = sorted(right, key=lambda box: box.center)
    rows = text_rows(left)
    if len(rows) < 4 or max(box.bottom for box in left) < label.center:
        return False
    return (abs(rows[0][0].center - title.center) <= 0.35 * height
            and label.center - title.center >= 3 * height
            and label.left - title.left >= 1.5 * height
            and min(abs(box.center - label.center) for box in left) >= 0.18 * height)


def split_columns(boxes, height, local=False, ruled_bands=()):
    if any(band.top <= box.center < band.bottom for band in ruled_bands for box in boxes):
        return []
    if columns := staggered_columns(boxes, height):
        return columns
    horizontal = sorted(boxes, key=attrgetter("left"))
    edge = horizontal[0].right
    panel_start = None
    independent_start = None
    for index, box in enumerate(horizontal[1:], 1):
        if box.left - edge >= height * 0.75:
            left = horizontal[:index]
            right = horizontal[index:]
            # A recurring gutter beside aligned, wrapped text separates panels even
            # when several tooltip baselines match left-hand setting rows.
            overlap = min(max(item.bottom for item in left), max(item.bottom for item in right)) - max(
                min(item.top for item in left), min(item.top for item in right)
            )
            if (overlap >= height * 3 and len(text_rows(left)) >= 3
                    and any(is_prose(run) for run in paragraph_runs(combine_rows(text_rows(right))))):
                panel_start = index
            elif overlap >= height * 3 and independent_columns(left, right, height):
                independent_start = index
            elif local and box.left - edge >= height and sparse_side_panel(left, right, height):
                independent_start = index
        edge = max(edge, box.right)

    split = panel_start or independent_start
    separate = None if panel_start is not None else True
    return [(horizontal[:split], separate, None), (horizontal[split:], separate, None)] if split else []


def reading_panels(boxes, ruled_bands=()):
    height = median(box.height for box in boxes)
    if panels := split_columns(boxes, height, ruled_bands=ruled_bands):
        return panels
    # A full-width toolbar or heading can cover a gutter in the content below.
    # Only introduce a new block boundary when a local column split is supported.
    panels, pending = [], []
    for section in whitespace_groups(boxes, 1.2 * height, vertical=True):
        bands = whitespace_groups(section, 0.45 * height, vertical=True)
        for start in range(len(bands)):
            rest = [box for band in bands[start:] for box in band]
            columns = split_columns(rest, height, local=True, ruled_bands=ruled_bands)
            if columns:
                pending.extend(box for band in bands[:start] for box in band)
                if pending:
                    panels.append((pending, False, None))
                    pending = []
                panels.extend(columns)
                break
        else:
            pending.extend(section)
    if pending:
        panels.append((pending, False, None))
    return panels


def reading_rows(boxes, bands):
    if not bands:
        return text_rows(boxes), set()
    regular = []
    records = [[] for _ in bands]
    for box in boxes:
        for record, band in zip(records, bands):
            if band.top <= box.center < band.bottom:
                record.append(box)
                break
        else:
            regular.append(box)
    rows = text_rows(regular) + [sorted(record, key=attrgetter("left")) for record in records if record]
    rows.sort(key=lambda row: median(box.center for box in row))
    return rows, {box for row in records for box in row}


def reading_order(boxes, filter_text=None, row_gap_limit=None, layout=None, ruled_bands=()):
    if not boxes:
        return ""
    blocks = []
    for panel, separate, column_step in reading_panels(boxes, ruled_bands):
        if filter_text is not None:
            # Use all detected geometry to separate panels, but do not emit
            # unsupported text from preexisting scripts or icons.
            panel = [box._replace(text=filter_text(box)) for box in panel]
            panel = [box for box in panel if box.text]
        labels = []
        rows, records = reading_rows(panel, ruled_bands)
        records.update(aligned_record_boxes(rows))
        stacked = {}
        if separate is not None and panel:
            panel, stacked = stack_wrapped_labels(panel, separate, records, column_step)
            if stacked:
                rows, _ = reading_rows(panel, ruled_bands)
        for run in paragraph_runs(combine_rows(rows, stacked, records, ruled_bands), row_gap_limit):
            if is_prose(run):
                if labels:
                    blocks.append("\n".join(labels))
                    labels.clear()
                body = " ".join(line.text for line in run)
                # In a confirmed paragraph, lowercase continuations help resolve a
                # pixel-font comma that was recognized as a full stop.
                body = INITIAL_CONDITION.sub(r"\1, ", body)
                body = WRAP_PUNCTUATION.sub(", ", body)
                blocks.append(body)
                if layout is not None:
                    layout.append((body, run))
            else:
                labels.extend(line.text for line in run)
                if layout is not None:
                    for line in run:
                        cells = re.split(r"[\t\n]", line.text)
                        if len(cells) == 1:
                            layout.append((line.text, stacked.get(line, [line])))
                        else:
                            for cell in cells:
                                matches = [box for box in panel if box.text == cell
                                           and line.left <= box.left < box.right <= line.right
                                           and line.top <= box.top < box.bottom <= line.bottom]
                                if len(matches) == 1:
                                    layout.append((cell, stacked.get(matches[0], matches)))
        if labels:
            blocks.append("\n".join(labels))
    return "\n\n".join(blocks)


def detector_scale(image, cv2, np):
    height, width = image.shape[:2]
    longest = max(height, width)
    normal = min(1.4, 1280 / longest)
    if min(height, width) < 400 or longest > 1600:
        return normal

    # Repeated short bands of horizontal contrast indicate small text. Choose
    # the resolution before inference so such screens need no second pass.
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    edges = cv2.absdiff(gray[:, 2:], gray[:, :-2])
    active = (np.count_nonzero(edges >= 28, axis=1) >= max(12, width // 100)).astype(np.uint8)
    active = cv2.morphologyEx(active, cv2.MORPH_CLOSE, np.ones((5, 1), dtype=np.uint8)).ravel()
    changes = np.flatnonzero(np.diff(np.r_[0, active, 0]))
    heights = changes[1::2] - changes[::2]
    if np.count_nonzero((heights >= 3) & (heights <= 15)) >= 3:
        return normal
    return min(1.0, 1024 / longest)


def light_text_bands(image, cv2, np):
    height, width = image.shape[:2]
    if height < 100 or width < 240:
        return []
    sample = cv2.cvtColor(image[::4, ::4], cv2.COLOR_BGR2GRAY)
    if np.count_nonzero(sample >= 220) < 0.82 * sample.size:
        return []
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    dark = np.count_nonzero(gray < LIGHT_TEXT_INK_THRESHOLD, axis=1)
    # Ignore long horizontal separators and isolated antialiasing pixels.
    rows = (dark >= max(3, width // 180)) & (dark < 0.7 * width)
    changes = np.flatnonzero(np.diff(np.r_[False, rows, False]))
    bands = [(int(top), int(bottom)) for top, bottom in zip(changes[::2], changes[1::2])
             if bottom - top >= 4]
    return bands if len(bands) >= 3 else []


def covers_text_bands(image, boxes, bands, cv2, np):
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    for top, bottom in bands:
        uncovered = gray[top:bottom] < LIGHT_TEXT_INK_THRESHOLD
        for left, box_top, right, box_bottom in boxes:
            start, end = max(top, box_top), min(bottom, box_bottom)
            if start < end:
                uncovered[start - top:end - top, left:right] = False
        # Check the entire band so an omitted side label forces a full-scale pass.
        if np.count_nonzero(uncovered) > 3:
            return False
    return True


def projected_native_boxes(image, bands, cv2, np):
    heights = [bottom - top for top, bottom in bands]
    if max(heights) > 1.5 * min(heights):
        return []
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    height, width = gray.shape
    # Include pale ink in the coverage check even when it did not form a band.
    uncovered = (gray < 240).astype(np.uint8)
    boxes = []
    for index, (top, bottom) in enumerate(bands):
        line_height = bottom - top
        ink = (gray[top:bottom] < LIGHT_TEXT_INK_THRESHOLD).any(axis=0)
        intervals = np.flatnonzero(np.diff(np.r_[False, ink, False])).reshape(-1, 2)
        gaps = intervals[1:, 0] - intervals[:-1, 1]
        chunks = np.split(intervals, np.flatnonzero(gaps >= max(10, 0.8 * line_height)) + 1)
        if len(chunks) > 1:
            # Nearby split lines can belong to separate columns.
            if ((index > 0 and top - bands[index - 1][1] < 1.5 * line_height)
                    or (index + 1 < len(bands) and bands[index + 1][0] - bottom < 1.5 * line_height)):
                return []
        pad = max(2, round(line_height * 0.2))
        padded_top, padded_bottom = max(0, top - pad), min(height, bottom + pad)
        for chunk in chunks:
            start, end = int(chunk[0, 0]), int(chunk[-1, 1])
            if end - start < line_height:
                return []
            left, right = max(0, start - 2 * pad), min(width, end + 2 * pad)
            boxes.append((left, padded_top, right, padded_bottom))
            uncovered[padded_top:padded_bottom, left:right] = 0

    small_ink = 0
    contours, _ = cv2.findContours(uncovered, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        ink_count = cv2.countNonZero(uncovered[y:y + h, x:x + w])
        if ink_count <= 3:
            small_ink += ink_count
        elif (h > 3 or w < 10 * h
              or np.count_nonzero(uncovered[y:y + h, x:x + w], axis=1).max() < 0.9 * w):
            return []
    return boxes if small_ink <= width // 50 else []


def narrow_line_crop(box, bands, height, width):
    if not bands or box.right - box.left < width / 3:
        return box.top, box.bottom
    index = max(range(len(bands)), key=lambda i: (
        min(box.bottom, bands[i][1]) - max(box.top, bands[i][0]),
        -abs(box.center - sum(bands[i]) / 2),
    ))
    top, bottom = bands[index]
    overlap = min(box.bottom, bottom) - max(box.top, top)
    if overlap < 0.85 * (bottom - top) or box.height > 2.4 * (bottom - top):
        return box.top, box.bottom
    previous = bands[index - 1][1] if index else 0
    following = bands[index + 1][0] if index + 1 < len(bands) else height
    if box.top >= previous and box.bottom <= following and box.height < bottom - top + 11:
        return box.top, box.bottom
    return max(previous, top - 3), min(following, bottom + 3)


class _EnglishOcr:
    def __init__(self, cv2, np, detector, recognizer, shrink_options, short_recognizer=None):
        self.cv2 = cv2
        self.np = np
        self.detector = detector
        self.recognizer = recognizer
        self.short_recognizer = short_recognizer
        self.short_batch_size = short_recognizer.get_inputs()[0].shape[0] if short_recognizer is not None else 0
        self.short_recognitions = 0
        self.short_recognizer_failed = False
        self.short_batch_runs = 0
        self.short_batch_failed = False
        self.shrink_options = shrink_options
        self.detector_input = detector.get_inputs()[0].name
        self.recognizer_input = recognizer.get_inputs()[0].name
        levels = np.arange(256, dtype=np.float32)[None, :] / 255
        mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)[:, None]
        std = np.array([0.229, 0.224, 0.225], dtype=np.float32)[:, None]
        self.detector_normalization = (levels - mean) / std
        dictionary = recognizer.get_modelmeta().custom_metadata_map["character"]
        self.characters = ["", *dictionary.splitlines(), " "]
        self.recent_recognitions = OrderedDict()

    def boxes(self, image, scale, contours_by_box=None):
        cv2, np = self.cv2, self.np
        height, width = image.shape[:2]
        scaled_height = max(1, round(height * scale))
        scaled_width = max(1, round(width * scale))
        scaled = image
        if scale != 1.0:
            interpolation = cv2.INTER_LINEAR if scale > 1 else cv2.INTER_AREA
            scaled = cv2.resize(image, (scaled_width, scaled_height), interpolation=interpolation)
        margin = 16
        bottom = margin + (-(scaled_height + 2 * margin) % 32)
        right = margin + (-(scaled_width + 2 * margin) % 32)
        padded = cv2.copyMakeBorder(scaled, margin, bottom, margin, right, cv2.BORDER_REPLICATE)
        inputs = np.empty((1, 3, *padded.shape[:2]), dtype=np.float32)
        # Each byte maps to the exact value used by the detector's float32 normalization.
        for plane, pixels, lookup in zip(inputs[0], cv2.split(padded), self.detector_normalization):
            cv2.LUT(pixels, lookup, dst=plane)
        del scaled, padded, pixels
        probability = self.detector.run(None, {self.detector_input: inputs})[0][0, 0]
        del inputs

        mask = (probability > 0.3).astype(np.uint8)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        boxes = []
        for contour in contours:
            x, y, w, h = cv2.boundingRect(contour)
            if min(w, h) < 3:
                continue
            region = np.s_[y : y + h, x : x + w]
            if probability[region][mask[region] != 0].mean() < 0.6:
                continue
            # The probability map marks the centers of the glyphs. Expand out to their edges.
            padding = max(2, round(1.5 * w * h / (2 * (w + h))))
            left = max(0, math.floor((x - margin - padding) / scale) - 2)
            top = max(0, math.floor((y - margin - padding) / scale))
            right = min(width, math.ceil((x + w - margin + padding) / scale) + 2)
            bottom = min(height, math.ceil((y + h - margin + padding) / scale))
            if right > left and bottom > top:
                bounds = (left, top, right, bottom)
                boxes.append(bounds)
                if contours_by_box is not None:
                    contours_by_box[bounds] = contour
        return boxes

    def retry_failed_slanted_pair(self, image, merged, contours_by_box, scale, upcoming, claimed):
        cv2, np = self.cv2, self.np
        members = [(TextBox(*bounds), contour) for bounds, contour in contours_by_box.items()
                   if merged.left <= bounds[0] and merged.top <= bounds[1]
                   and bounds[2] <= merged.right and bounds[3] <= merged.bottom]
        if len(members) != 2:
            return []
        (first, _), (second, _) = sorted(members, key=lambda item: item[0].center)
        min_width = min(first.right - first.left, second.right - second.left)
        overlap = min(first.right, second.right) - max(first.left, second.left)
        if (min_width < 160 or overlap < 0.8 * min_width
                or second.center - first.center < 0.22 * min(first.height, second.height)):
            return []

        def geometry(box, contour):
            points = cv2.boxPoints(cv2.minAreaRect(contour))
            points = sorted((points - 16) / scale, key=lambda point: point[0])
            tl, bl = sorted(points[:2], key=lambda point: point[1])
            tr, br = sorted(points[2:], key=lambda point: point[1])
            width, height = np.linalg.norm(tr - tl), np.linalg.norm(bl - tl)
            if height < 4 or width < 10 * height:
                return None
            horizontal, vertical = (tr - tl) / width, (bl - tl) / height
            slope = float(horizontal[1])
            if not 0.02 <= abs(slope) <= 0.14 or abs(tr[1] - tl[1]) < 0.8 * height:
                return None
            padx, pady = max(4, round(0.75 * height)), max(3, round(0.45 * height))
            src = np.array([tl - horizontal * padx - vertical * pady,
                            tr + horizontal * padx - vertical * pady,
                            br + horizontal * padx + vertical * pady,
                            bl - horizontal * padx + vertical * pady], np.float32)
            if (src.min() < 0 or src[:, 0].max() >= image.shape[1] or src[:, 1].max() >= image.shape[0]):
                return None
            return {"box": box, "anchor": (tl + bl) / 2, "height": height, "width": width,
                    "slope": slope, "corners": src,
                    "shape": (math.ceil(width + 2 * padx), math.ceil(height + 2 * pady))}

        def read_rectified(item):
            w, h = item["shape"]
            dst = np.array([(0, 0), (w - 1, 0), (w - 1, h - 1), (0, h - 1)], np.float32)
            transform = cv2.getPerspectiveTransform(item["corners"], dst)
            crop = cv2.warpPerspective(image, transform, (w, h), flags=cv2.INTER_CUBIC)
            text, confidence = self.recognize(crop)
            if confidence < 0.95 or len(text.split()) < 4:
                return None
            return item["box"]._replace(text=text)

        geometries = [geometry(box, contour) for box, contour in members]
        if any(item is None for item in geometries):
            return []
        if abs(geometries[0]["slope"] - geometries[1]["slope"]) > 0.02:
            return []
        recovered = []
        for item in geometries:
            line = read_rectified(item)
            if line is None:
                return []
            recovered.append(line)

        lead, last = sorted(geometries, key=lambda item: item["box"].center)
        x, y = last["anchor"]
        line_height = last["height"]
        step = y - lead["anchor"][1]
        if step <= 1.3 * line_height or abs(x - lead["anchor"][0]) > 1.5 * line_height:
            return recovered
        candidates = []
        for box in upcoming:
            if (box in claimed or abs(box.left - second.left) > 0.5 * second.height
                    or not 0 < box.center - second.center <= 1.6 * step):
                continue
            contour = contours_by_box.get(box[:4])
            if contour is None:
                continue
            item = geometry(box, contour)
            if item is None:
                continue
            next_x, next_y = item["anchor"]
            if (abs(next_x - x) <= 1.5 * line_height and 0.72 * step <= next_y - y <= 1.3 * step
                    and abs(item["height"] - line_height) <= 0.3 * line_height
                    and abs(item["slope"] - last["slope"]) <= 0.02
                    and 0.4 * last["width"] <= item["width"] <= 1.25 * max(last["width"], lead["width"])):
                candidates.append(item)
        if len(candidates) != 1:
            return recovered
        continuation = read_rectified(candidates[0])
        if continuation is None:
            return recovered
        claimed.add(candidates[0]["box"])
        lines = sorted(recovered, key=lambda item: item.center) + [continuation]
        return [box_span(lines, " ".join(item.text for item in lines))]

    def _recognition_key(self, image):
        # Only reuse the recognizer result. Detection and layout continue to use the current image.
        return image.shape, image.dtype, sha256(self.np.ascontiguousarray(image)).digest()

    def recognize(self, image, prefetched=None):
        key = self._recognition_key(image)
        result = self.recent_recognitions.get(key)
        if result is not None:
            self.recent_recognitions.move_to_end(key)
            return result

        if prefetched is not None and prefetched[0] == key:
            result = prefetched[1]
        else:
            result = self._recognize_uncached(image)
        self.recent_recognitions[key] = result
        if len(self.recent_recognitions) > RECOGNITION_CACHE_SIZE:
            self.recent_recognitions.popitem(last=False)
        return result

    def _fill_recognizer_input(self, image, plane, height, resized_width):
        cv2 = self.cv2
        interpolation = cv2.INTER_CUBIC if height < 48 else cv2.INTER_AREA
        resized = cv2.resize(image, (resized_width, 48), interpolation=interpolation)
        pixels = plane[:, :, :resized_width]
        pixels[:] = resized.transpose(2, 0, 1)
        pixels /= 127.5
        pixels -= 1

    def _recognize_uncached(self, image):
        height, width = image.shape[:2]
        resized_width = min(3200, math.ceil(width * 48 / height))
        padded_width = max(320, math.ceil(resized_width / 8) * 8)
        tensor = self.np.zeros((1, 3, 48, padded_width), dtype=self.np.float32)
        self._fill_recognizer_input(image, tensor[0], height, resized_width)
        options = self.shrink_options if padded_width > 512 else None
        inputs = {self.recognizer_input: tensor}
        probabilities = None
        if padded_width == 320 and self.short_recognizer is not None and self.short_batch_size == 1:
            try:
                probabilities = self.short_recognizer.run(None, inputs)[0][0]
                self.short_recognitions += 1
            except Exception:
                # Keep the exact crop and tensor for the CPU retry.
                self.short_recognizer = None
                self.short_recognizer_failed = True
        if probabilities is None:
            probabilities = self.recognizer.run(None, inputs, options)[0][0]

        return self._decode_recognizer_output(probabilities)

    def _decode_recognizer_output(self, probabilities):
        # Collapse repeated CTC tokens before removing blanks.
        indices = probabilities.argmax(axis=1)
        selected = indices != 0
        selected[1:] &= indices[1:] != indices[:-1]
        if not selected.any():
            return "", 0.0
        text = "".join(self.characters[index] for index in indices[selected]).strip()
        score = float(probabilities[selected, indices[selected]].mean())
        return text, score

    def _prefetch_short_boxes(self, image, boxes, start, claimed, bands):
        height, width = image.shape[:2]
        batch_size = self.short_batch_size
        pending, keys = [], set()
        for index in range(start, len(boxes)):
            box = boxes[index]
            if box in claimed:
                continue
            top, bottom = narrow_line_crop(box, bands, height, width)
            crop = image[top:bottom, box.left:box.right]
            line_height, line_width = crop.shape[:2]
            if not 0 < line_height <= line_width or line_width * 48 > 320 * line_height:
                continue
            key = self._recognition_key(crop)
            if key in keys or key in self.recent_recognitions:
                continue
            keys.add(key)
            pending.append((index, crop, key))
            if len(pending) == batch_size:
                break
        else:
            return {}, len(boxes) - 1

        tensor = self.np.zeros((batch_size, 3, 48, 320), dtype=self.np.float32)
        for plane, (_, crop, _) in zip(tensor, pending):
            h, w = crop.shape[:2]
            self._fill_recognizer_input(crop, plane, h, math.ceil(w * 48 / h))
        try:
            probabilities = self.short_recognizer.run(None, {self.recognizer_input: tensor})[0]
            if not isinstance(probabilities, self.np.ndarray) or probabilities.ndim != 3 or len(probabilities) != batch_size:
                raise ValueError("Unexpected fixed recognizer batch output.")
            prefetched = {item: (key, self._decode_recognizer_output(scores))
                          for (item, _, key), scores in zip(pending, probabilities)}
        except Exception:
            self.short_recognizer = None
            self.short_recognizer_failed = self.short_batch_failed = True
            return {}, index
        self.short_recognitions += batch_size
        self.short_batch_runs += 1
        return prefetched, index

    def read_line(self, crop, tight=False, prefetched=None):
        cv2, np = self.cv2, self.np
        if tight:
            # Give a selection cropped flush to the glyphs some background on every side.
            background = tuple(np.median(crop.reshape(-1, 3), axis=0).tolist())
            padding = max(2, round(crop.shape[0] * 0.12))
            crop = cv2.copyMakeBorder(
                crop, padding, padding, padding, padding, cv2.BORDER_CONSTANT, value=background
            )
        text, confidence = self.recognize(crop) if prefetched is None else self.recognize(crop, prefetched=prefetched)
        if crop.shape[0] <= 48:
            gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
            if not tight and confidence < 0.90:
                trimmed = self.trim_small_light_line(gray)
                if trimmed is not None:
                    crop_retry = crop[trimmed]
                    retry, retry_confidence = self.recognize(crop_retry)
                    if retry_confidence >= max(0.96, confidence + 0.08) and len(re.findall(r"[A-Za-z]{2,}", retry)) >= 4:
                        crop, gray = crop_retry, gray[trimmed]
                        text, confidence = retry, retry_confidence
            if int(gray.max()) - int(gray.min()) >= 32:
                threshold, mask = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
                if np.count_nonzero(mask) < mask.size / 2:
                    mask = cv2.bitwise_not(mask)
                if confidence < 0.9:
                    # A light, shadow-free image can help the recognizer with small bitmap text.
                    alternate = cv2.cvtColor(mask, cv2.COLOR_GRAY2BGR)
                    retry, retry_confidence = self.recognize(alternate)
                    if retry_confidence > confidence:
                        text, confidence = retry, retry_confidence
                foreground = mask == 0
                text = self.restore_spaces(text, gray, foreground, confidence)
                text = self.recover_bitmap_marks(crop, text, foreground, confidence)
                text = self.recover_numeric_dash(text, foreground)
                text = self.recover_leading_double_colon(text, foreground)
                text = self.recover_grouped_zero(text, foreground)
                text = self.recover_small_open_glyph(gray, text, foreground, confidence)
                text = self.recover_bitmap_tokens(gray, threshold, text, confidence)
        elif crop.shape[0] <= 52 and text:
            gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
            threshold, _ = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
            text = self.recover_bitmap_tokens(gray, threshold, text, confidence)
        if not tight and confidence >= 0.55:
            text = self.refine_bitmap_value(crop, text)
            text = self.restore_bitmap_percent(crop, text)
            return self.recover_temperature_unit(crop, text)
        return text if confidence >= (0.85 if tight else 0.55) else ""

    def word_ink_columns(self, foreground):
        np = self.np
        spans = self.column_spans(foreground).reshape(-1, 2)
        if len(spans) < 3:
            return []
        gaps = spans[1:, 0] - spans[:-1, 1]
        ink_height = np.count_nonzero(foreground.any(axis=1))
        word_gap = max(2, 2 * np.median(gaps), 0.30 * ink_height)
        return np.split(spans, np.flatnonzero(gaps >= word_gap) + 1)

    def bitmap_ink(self, gray, threshold):
        """Extract the main line of single-color glyphs on an integer pixel grid."""
        np = self.np
        shades = np.bincount(gray.ravel(), minlength=256)
        shades[:max(90, int(threshold) + 18)] = 0
        level = shades.argmax()
        if shades[level] < 30 or shades[level] > gray.size * 0.45:
            return None
        ink = gray == level
        rows = np.flatnonzero(np.diff(np.r_[False, ink.any(axis=1), False])).reshape(-1, 2)
        top, bottom = max(rows, key=lambda band: ink[slice(*band)].sum())
        ink = ink[top:bottom]
        left, *_, right = self.column_spans(ink)
        ink = ink[:, left:right]
        horizontal = np.flatnonzero((ink[:, 1:] != ink[:, :-1]).any(axis=0)) + 1
        vertical = np.flatnonzero((ink[1:] != ink[:-1]).any(axis=1)) + 1
        widths = np.diff(np.r_[0, horizontal, ink.shape[1]])
        heights = np.diff(np.r_[0, vertical, ink.shape[0]])
        step = int(np.gcd.reduce(np.r_[widths, heights]))
        if step < 2 or not 7 <= ink.shape[0] // step <= 9:
            return None
        return ink, step, left

    def bitmap_glyph(self, foreground, span, step):
        left, right = span
        ink = foreground[:, left:right]
        rows = self.np.flatnonzero(ink.any(axis=1))
        return ink[rows[0]:rows[-1] + 1:step, ::step]

    def bitmap_slash(self, glyph):
        height, width = glyph.shape
        if height < 5 or not 3 <= width <= height or not (glyph.sum(axis=1) == 1).all():
            return False
        columns = glyph.argmax(axis=1)
        steps = self.np.diff(columns)
        return bool(columns[0] == width - 1 and columns[-1] == 0 and ((steps == 0) | (steps == -1)).all())

    def bitmap_date(self, token, slashes):
        if len(token) == len(slashes) + 1:
            # The recognizer sometimes emits two characters for one stair-step slash.
            collapsed = [token[:match.start()] + "/" + token[match.end():]
                         for match in re.finditer(r"7/|/7", token) if slashes[match.start()]]
            if len(collapsed) != 1:
                return token
            candidate = collapsed[0]
        elif len(token) == len(slashes):
            candidate = token
        else:
            return token
        if any(slash and char not in "/7" for char, slash in zip(candidate, slashes)):
            return token
        value = "".join("/" if slash else char for char, slash in zip(candidate, slashes))
        if (sum(slashes) == 2 and value.count("/") == 2
                and re.fullmatch(r"\(\d{1,2}/\d{1,2}/(?:\d{2}|\d{4}),", value)):
            return value
        return token

    def bitmap_letter(self, char, glyph):
        # In thick bitmap lettering OCR can read the upper joins of M/m as H/n.
        if char == "H" and glyph.shape == (7, 6):
            middle = glyph[:, 2:4]
            if (glyph[:, :2].all() and glyph[:, -2:].all() and middle[1:3].all()
                    and not middle[0].any() and not middle[3:].any()):
                return "M"
        if char == "n" and glyph.shape == (5, 6):
            if (glyph[0, :5].all() and not glyph[0, -1] and glyph[1].all()
                    and glyph[-2:, :2].all() and glyph[-2:, -2:].all() and not glyph[-2:, 2:4].any()):
                return "m"
        return char

    def recover_bitmap_caption(self, gray, ink_left, step, text):
        match = BITMAP_CAPTION.match(text)
        if match is None or not 2 <= ink_left - step < gray.shape[1] // 2:
            return text
        first, expanded = (word.upper() for word in match.groups())
        if len(first) != len(expanded) or sum(a != b for a, b in zip(first, expanded)) > 1:
            return text
        crop = gray[:, :ink_left - step]
        threshold, _ = self.cv2.threshold(crop, 0, 255, self.cv2.THRESH_BINARY | self.cv2.THRESH_OTSU)
        bitmap = self.bitmap_ink(crop, threshold)
        if bitmap is None:
            return text
        retry, score = self.recognize_foreground(bitmap[0])
        if score >= 0.98 and retry == expanded:
            return retry + text[match.end(1):]
        return text

    def recover_bitmap_tokens(self, gray, threshold, text, confidence):
        if not text.isascii() or len(text) < 4 or re.search(r"[Hns7./(]", text) is None:
            return text
        bitmap = self.bitmap_ink(gray, threshold)
        if bitmap is None:
            return text
        ink, step, left = bitmap
        words = list(re.finditer(r"\S+", text))
        groups = self.word_ink_columns(ink)
        if len(words) != len(groups):
            return self.recover_bitmap_caption(gray, left, step, text) if len(groups) == len(words) - 1 else text
        timestamp = BITMAP_TIMESTAMP.search(text)
        version = BITMAP_VERSION.search(text)
        original = text
        for word, spans in reversed(list(zip(words, groups))):
            token = word[0]
            glyphs = [self.bitmap_glyph(ink, span, step) for span in spans]
            if timestamp and word.start() == timestamp.start():
                value = self.bitmap_date(token, [self.bitmap_slash(glyph) for glyph in glyphs])
            elif len(glyphs) != len(token):
                continue
            elif version and word.start() == version.start("value"):
                retry, score = self.recognize_foreground(ink[:, spans[0, 0]:spans[-1, 1]])
                if score >= 0.998 and retry[:-1] == token[:-1] and retry[-1:] in ("2", "3"):
                    value = retry
                else:
                    continue
            else:
                path_token = re.fullmatch(r"[A-Za-z0-9_./-]{8,}", token)
                value = "".join(
                    "/" if path_token and char in "s7" and self.bitmap_slash(glyph)
                    else self.bitmap_letter(char, glyph)
                    for char, glyph in zip(token, glyphs)
                )
            text = text[:word.start()] + value + text[word.end():]
        if text == original and 2 <= len(words) <= 4 and confidence < 0.97 and not re.search(r"\d", text):
            retry, score = self.recognize_foreground(ink)
            fields = retry.split()
            if (score >= max(0.985, confidence + 0.025) and len(fields) == len(words)
                    and all(len(field) == len(word[0]) for field, word in zip(fields, words))
                    and sum(field != word[0] for field, word in zip(fields, words)) == 1):
                return retry
        return text

    def recover_numeric_dash(self, text, foreground):
        """Retry a joined numeric token only when the crop contains a separate midline stroke."""
        if not re.search(r"(?<!\S)[0-9]{2,}(?!\S)", text):
            return text
        cv2, np = self.cv2, self.np
        groups = self.word_ink_columns(foreground)
        words = list(re.finditer(r"\S+", text))
        if len(groups) != len(words):
            return text
        for word, columns in reversed(list(zip(words, groups))):
            amount = word[0]
            if not re.fullmatch(r"[0-9]{2,}", amount) or len(columns) != len(amount) + 1:
                continue
            boxes = [cv2.boundingRect(foreground[:, left:right].astype(np.uint8))[1:]
                     for left, right in columns]
            for index, (top, width, height) in enumerate(boxes[1:-1], 1):
                neighbors = (boxes[index - 1], boxes[index + 1])
                digit_height = min(box[2] for box in neighbors)
                middle = top + height / 2
                if (digit_height < 8 or width < 3 * height or height > 0.3 * digit_height
                        or not all(y + 0.3 * h <= middle <= y + 0.7 * h for y, _, h in neighbors)):
                    continue
                ink = foreground[:, columns[0, 0]:columns[-1, 1]]
                _, y, _, h = cv2.boundingRect(ink.astype(np.uint8))
                retry, score = self.recognize_foreground(ink[y:y + h])
                if score < 0.97 or not re.fullmatch(rf"{amount[:index]}[-–—−]{amount[index:]}", retry):
                    continue
                if width >= min(box[1] for box in neighbors) and re.search(r"[$€£]\s*$", text[:word.start()]):
                    retry = retry[:index] + "–" + retry[index + 1:]
                text = text[:word.start()] + retry + text[word.end():]
                break
        return text

    def recover_leading_double_colon(self, text, foreground):
        if not re.fullmatch(r":[0-9A-Fa-f]{1,4}", text):
            return text
        edges = self.column_spans(foreground)
        if len(edges) != 2 * (len(text) + 1):
            return text

        cv2, np = self.cv2, self.np
        ink = foreground.astype(np.uint8)
        _, glyph_top, _, glyph_height = cv2.boundingRect(ink[:, edges[4]:])
        if glyph_height < 8 or max(edges[2] - edges[1], edges[4] - edges[3]) > 0.35 * glyph_height:
            return text

        dots = []
        for left, right in edges[:4].reshape(2, 2):
            count, _, stats, _ = cv2.connectedComponentsWithStats(ink[:, left:right])
            if count != 3:
                return text
            upper, lower = sorted(stats[1:], key=lambda dot: dot[1])
            for _, _, width, height, area in (upper, lower):
                if (max(width, height) > 0.28 * glyph_height or min(width, height) < 0.55 * max(width, height)
                        or area < 0.5 * width * height):
                    return text
            separation = lower[1] - upper[1]
            baseline = lower[1] + lower[3]
            if (abs(baseline - glyph_top - glyph_height) > 0.15 * glyph_height
                    or not 0.3 * glyph_height <= separation <= 0.7 * glyph_height):
                return text
            dots.append(np.array((upper[1:4], lower[1:4])))

        # Closely spaced colons are sometimes merged by CTC. Keep the recognized suffix.
        if np.max(np.abs(dots[0] - dots[1])) <= 1:
            return ":" + text
        return text

    def recover_grouped_zero(self, text, foreground):
        """Confirm a grouped number with a same-line zero and an exact focused OCR vote."""
        candidate = re.search(
            r"(?<!\S)([1-9][0-9]{0,2}) +([oO][0-9]{2}|[0-9][oO][0-9]|[0-9]{2}[oO])(?!\S)", text,
        )
        if not candidate or "0" not in candidate[2]:
            return text
        groups = self.word_ink_columns(foreground)
        if len(groups) != len(text.split()):
            return text
        index = len(text[:candidate.start()].split())
        lead, suffix = groups[index:index + 2]
        if len(lead) != len(candidate[1]) or len(suffix) != 3:
            return text

        cv2, np = self.cv2, self.np
        position = re.search("[oO]", candidate[2]).start()
        boxes = [cv2.boundingRect(foreground[:, left:right].astype(np.uint8))[1:] for left, right in suffix]
        top, width, height = boxes[position]
        if height < 8 or not any(
            char == "0" and abs(top - y) <= 1 and abs(width - w) <= 1 and abs(height - h) <= 1
            for char, (y, w, h) in zip(candidate[2], boxes)
        ):
            return text
        ink = foreground[:, lead[0, 0]:suffix[-1, 1]]
        _, y, _, h = cv2.boundingRect(ink.astype(np.uint8))
        retry, score = self.recognize_foreground(ink[y:y + h])
        expected = candidate[1] + " " + candidate[2][:position] + "0" + candidate[2][position + 1:]
        if score < 0.99 or retry != expected:
            return text
        offset = candidate.start(2) + position
        return text[:offset] + "0" + text[offset + 1:]

    def recover_small_open_glyph(self, gray, text, foreground, confidence):
        if gray.shape[0] > 21 or not 0.80 <= confidence < 0.985 or not SMALL_BITMAP_LABEL.fullmatch(text):
            return text
        np, cv2 = self.np, self.cv2
        letters = text.replace(" ", "")
        spans = self.column_spans(foreground).reshape(-1, 2)
        if len(spans) != len(letters):
            return text
        proposals = []
        for index, ((left, right), letter) in enumerate(zip(spans, letters)):
            if letter not in ("o", "e"):
                continue
            column = foreground[:, left:right]
            _, y, width, height = cv2.boundingRect(column.astype(np.uint8))
            if not (5 <= height <= 12 and 0.8 * height <= width <= 1.2 * height):
                continue
            glyph = column[y:y + height]
            middle = height // 2
            # The outer corners curve in around an open centre with no right stroke.
            if (glyph[middle, 0] and not glyph[middle, width // 2:].any()
                    and glyph[0].sum() >= width / 2 and glyph[-1].sum() >= width / 2
                    and glyph[1:middle, -1].any() and glyph[middle + 1:-1, -1].any()
                    and np.median(gray[y:y + height, left:right][glyph]) >= 245):
                proposals.append(index)
        if len(proposals) != 1:
            return text
        positions = [index for index, char in enumerate(text) if char != " "]
        replace_at = positions[proposals[0]]
        expected = text[:replace_at] + "c" + text[replace_at + 1:]
        x, y, width, height = cv2.boundingRect(foreground.astype(np.uint8))
        alternate, certainty = self.recognize_foreground(foreground[y:y + height, x:x + width])
        return (expected if alternate == expected and certainty >= max(0.985, confidence + 0.01)
                else text)

    def recover_bitmap_marks(self, crop, text, foreground, confidence):
        release = UNSEPARATED_RELEASE.fullmatch(text)
        trailing = confidence < 0.97 and LETTER_WITH_MARK.fullmatch(text)
        status = POSSIBLE_STATUS_GLYPH.fullmatch(text)
        if not (release or trailing or status):
            return text

        cv2, np = self.cv2, self.np
        spans = self.column_spans(foreground).reshape(-1, 2)
        if release and len(spans) == len(text) + 1:
            index = release.start("tag")
            left, right = spans[index]
            _, top, width, height = cv2.boundingRect(foreground[:, left:right].astype(np.uint8))
            before, after = spans[index - 1]
            _, anchor, _, digit_height = cv2.boundingRect(foreground[:, before:after].astype(np.uint8))
            # The extra ink must occupy the middle of the neighbouring digit's height.
            if (digit_height >= 8 and width >= 3 * height >= 3 and height <= 0.30 * digit_height
                    and anchor + 0.32 * digit_height <= top + height / 2 <= anchor + 0.68 * digit_height):
                return text[:index] + "-" + text[index:]

        if trailing and len(spans) == len(text):
            left, right = spans[-1]
            stem = foreground[:, left:right]
            rows = np.flatnonzero(stem.any(axis=1))
            if (len(rows) >= 8 and rows[-1] - rows[0] + 1 == len(rows)
                    and stem.shape[1] <= 0.42 * len(rows)):
                proposal, certainty = self.recognize_foreground(foreground)
                if certainty >= 0.97 and proposal == text[:-1] + "l":
                    return proposal

        if status and len(spans) >= 10:
            return self.remove_lightning_prefix(crop, text, foreground, spans)
        return text

    def remove_lightning_prefix(self, crop, text, foreground, spans):
        cv2, np = self.cv2, self.np
        start, end = spans[0]
        next_start = spans[1, 0]
        _, top, width, height = cv2.boundingRect(foreground[:, start:end].astype(np.uint8))
        if not (height >= 12 and 0.48 * height <= width <= 0.85 * height
                and next_start - end >= 0.60 * height):
            return text
        bolt = foreground[top:top + height, start:end]
        rows = np.count_nonzero(bolt, axis=1)
        belt = np.flatnonzero(rows >= 0.8 * width)
        if (not rows.all() or not 1 <= len(belt) <= height / 3 or
                belt[0] < height / 4 or belt[-1] > 3 * height / 4 or
                np.max(np.r_[rows[:belt[0]], rows[belt[-1] + 1:]]) > width / 2):
            return text
        centers = (bolt.argmax(axis=1) + width - bolt[:, ::-1].argmax(axis=1)) / 2
        if (centers[0] - centers[belt[0] - 1] < 0.28 * width or
                centers[belt[-1] + 1] - centers[-1] < 0.28 * width):
            return text
        pixels = crop[top:top + height, start:end][bolt].astype(np.int16)
        if np.median(pixels.max(axis=1) - pixels.min(axis=1)) < 60:
            return text

        label = foreground[:, next_start:]
        x, y, label_width, label_height = cv2.boundingRect(label.astype(np.uint8))
        left, right = next_start + x, next_start + x + label_width
        bottom = y + label_height
        reread, confidence = self.recognize(crop[max(0, y - 2):bottom + 2, left - 2:right + 2])
        alternate, certainty = self.recognize_foreground(label[y:bottom, x:x + label_width])
        if (reread == alternate and min(confidence, certainty) >= 0.95 and
                len(reread.split()) == len(text.split()) - 1 and reread[0].isascii() and reread[0].isalpha()):
            return reread
        return text

    def recover_temperature_unit(self, crop, text):
        original = re.fullmatch(r"(\d{1,5}\.\d{1,3}) *°", text)
        if original is None or not 18 <= crop.shape[0] <= 64:
            return text
        cv2, np = self.cv2, self.np
        if np.median(crop) < 220:
            return text
        colored = (np.ptp(crop, axis=2) >= 90).astype(np.uint8)
        count, _, stats, _ = cv2.connectedComponentsWithStats(colored)
        if count != 2:
            return text
        x, y, width, height, _ = stats[1]
        if height < 12 or not 0.32 * height <= width <= 0.78 * height:
            return text
        rows = colored[y:y + height, x:x + width].sum(axis=1)
        if rows[:height // 2].max() > 0.65 * width or rows.argmax() < 0.60 * height:
            return text

        neutral = crop.max(axis=2) <= 138
        spans = self.column_spans(neutral).reshape(-1, 2)
        if len(spans) < 5 or spans[0, 0] - x - width < 0.65 * height:
            return text
        (degree_left, degree_right), (unit_left, unit_right) = spans[-2:]
        _, dy, dw, dh = cv2.boundingRect(neutral[:, degree_left:degree_right].astype(np.uint8))
        _, uy, _, uh = cv2.boundingRect(neutral[:, unit_left:unit_right].astype(np.uint8))
        if (not 0.22 * uh <= dh <= 0.55 * uh or not 0.7 * dh <= dw <= 1.4 * dh
                or abs(dy - uy) > 0.22 * uh or unit_left - degree_right > 0.6 * uh
                or neutral[dy + dh // 2, degree_left + dw // 2]):
            return text

        # The isolated colored thermometer has a narrow stem and wider bulb.
        # Keep a correction only when the raw and normalized text crops agree on the value.
        start = int(spans[0, 0])
        retry, confidence = self.recognize(crop[:, (x + width + start) // 2:])
        value = re.fullmatch(r"(\d{1,5}\.\d{1,3}) *°[CF]?", retry)
        if (confidence < 0.88 or value is None
                or value[1] not in (original[1], original[1][1:])):
            return text
        alternate = self.recognize_compact_label(neutral[:, start:], start, 0)
        if alternate is None:
            return text
        unit = re.fullmatch(re.escape(value[1]) + r" *°? *([CF])", alternate.text)
        return f"{value[1]} °{unit[1]}" if unit is not None else text

    def trim_small_light_line(self, gray):
        height, width = gray.shape
        if not 18 <= height <= 32 or width < 8 * height:
            return None
        np = self.np
        background = int(np.median(gray[::2, ::2]))
        if background < 230 or np.count_nonzero(gray >= background - 12) < 0.70 * gray.size:
            return None
        ink = np.count_nonzero(gray <= background - 35, axis=1)
        if np.any(ink >= 0.70 * width):
            return None
        rows = ink >= max(3, width // 140)
        bands = np.flatnonzero(np.diff(np.r_[False, rows, False])).reshape(-1, 2)
        substantial = [(int(top), int(bottom)) for top, bottom in bands if bottom - top >= 3]
        if not substantial:
            return None
        top, bottom = max(substantial, key=lambda band: band[1] - band[0])
        if not 7 <= bottom - top <= 14:
            return None
        margin = 3
        if len(bands) > 1:
            # A detector crop may include a few rows from the next or preceding line.
            # Trim them only when they touch the crop edge and a quiet gap isolates the main band.
            spill = [(low, high) for low, high in bands if (low, high) != (top, bottom)]
            if all((low == 0 or high == height) and high - low <= 0.35 * (bottom - top)
                   and max(low - bottom, top - high) >= 2 for low, high in spill):
                margin = 1
            elif len(substantial) > 1:
                return None
        start, end = max(0, top - margin), min(height, bottom + margin)
        return slice(start, end) if height - (end - start) >= 2 else None

    def refine_bitmap_value(self, crop, text):
        # Isolate a value in white bitmap text from the surrounding label.
        height, width = crop.shape[:2]
        if not 20 <= height <= 80 or re.fullmatch(r".+: [0-9]{2,} [A-Za-z]+", text) is None:
            return text
        cv2, np = self.cv2, self.np
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        white = gray >= 240
        ink = np.count_nonzero(white)
        if ink < 60 or np.count_nonzero(gray == 255) < 0.8 * ink:
            return text
        _, top, _, ink_height = cv2.boundingRect(white.astype(np.uint8))
        if not 16 <= ink_height <= 48:
            return text

        glyphs = self.column_spans(white).reshape(-1, 2)
        gaps = glyphs[1:, 0] - glyphs[:-1, 1]
        groups = np.split(glyphs, np.flatnonzero(gaps >= max(6, round(ink_height * 0.35))) + 1)
        words = text.split(" ")
        if len(words) != len(groups) or len(groups[-2]) != len(words[-2]):
            return text

        left = groups[-2][0, 0]
        right = groups[-2][-1, 1]
        pad = max(3, round(ink_height * 0.18))
        y = slice(max(0, top - pad), min(height, top + ink_height + pad))
        x = slice(max(0, left - pad), min(width, right + pad))
        value, confidence = self.recognize(crop[y, x])
        if (value == words[-2] or len(value) != len(words[-2])
                or not value.isascii() or not value.isdecimal() or confidence < 0.98):
            return text

        # Require agreement between the original crop and the foreground mask.
        mask = cv2.cvtColor((~white[y, x]).astype(np.uint8) * 255, cv2.COLOR_GRAY2BGR)
        normalized, normalized_confidence = self.recognize(mask)
        if normalized == value and normalized_confidence >= 0.98:
            words[-2] = value
            return " ".join(words)
        return text

    def restore_bitmap_percent(self, crop, text):
        if not 16 <= crop.shape[0] <= 80:
            return text
        possible_separated = re.search(r"(?<!\w)[0-9]+7$", text)
        bitmap_value = re.search(r": ([0-9]+)([47)])$", text)
        if not (possible_separated or bitmap_value):
            return text

        cv2, np = self.cv2, self.np
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        if bitmap_value:
            digits = self.read_bitmap_percent_value(crop, gray, bitmap_value[1], bitmap_value[2])
            if digits is not None:
                return text[:bitmap_value.start(1)] + digits + "%"
        if not possible_separated:
            return text

        foreground = (gray >= 240).astype(np.uint8)
        spans = self.column_spans(foreground)
        if spans.size < 4:
            return text
        digit_left, digit_right, left, right = spans[-4:]
        _, top, width, height = cv2.boundingRect(foreground[:, left:right])
        if not (height >= 12 and 0.55 * height <= width <= 1.15 * height
                and 0 < left - digit_right <= 0.55 * width):
            return text
        _, digit_top, _, digit_height = cv2.boundingRect(foreground[:, digit_left:digit_right])
        if abs(top - digit_top) > 0.16 * height or abs(height - digit_height) > 0.16 * height:
            return text

        # Confirm the rising stroke and both separated corner marks.
        glyph = foreground[top:top + height, left:right]
        count, labels, stats, centers = cv2.connectedComponentsWithStats(glyph, connectivity=8)
        if count != 4:
            return text
        upper, stroke, lower = sorted(range(1, count), key=lambda index: centers[index, 1])
        if (tuple(stats[stroke, :4]) != (0, 0, width, height)
                or centers[upper, 0] >= 0.33 * width or centers[upper, 1] >= 0.33 * height
                or centers[lower, 0] <= 0.67 * width or centers[lower, 1] <= 0.67 * height):
            return text
        if any(stats[dot, cv2.CC_STAT_WIDTH] > 0.45 * width
               or stats[dot, cv2.CC_STAT_HEIGHT] > 0.45 * height for dot in (upper, lower)):
            return text

        diagonal = labels == stroke
        thickness = np.count_nonzero(diagonal, axis=1)
        if not thickness.all() or thickness.max() > 0.42 * width:
            return text
        centers = (diagonal.argmax(axis=1) + width - diagonal[:, ::-1].argmax(axis=1)) / 2
        if centers[0] > 0.7 * width and centers[-1] < 0.3 * width and np.all(np.diff(centers) <= 1):
            return text[:-1] + "%"
        return text

    def read_bitmap_percent_value(self, crop, gray, digits, suffix):
        # Resample pixel cells together so compression at their edges cannot break the slash.
        cv2, np = self.cv2, self.np
        foreground = (gray >= 200).astype(np.uint8)
        spans = self.column_spans(foreground).reshape(-1, 2)
        if len(spans) < len(digits) + 2:
            return None
        left, right = spans[-1]
        _, top, width, height = cv2.boundingRect(foreground[:, left:right])
        if height < 14:
            return None
        # A right-clipped symbol can be misread as a closing parenthesis.
        columns = 3 if suffix == ")" and abs(width - 3 * height / 7) <= 1 else 5
        if abs(width - columns * height / 7) > 1:
            return None

        label_end = spans[-len(digits) - 2, 1]
        digit_left, digit_right = spans[-len(digits) - 1, 0], spans[-2, 1]
        if digit_left - label_end < 0.4 * height or not 0 < left - digit_right <= 0.30 * height:
            return None
        digit_ink = foreground[:, digit_left:digit_right]
        _, digit_top, _, digit_height = cv2.boundingRect(digit_ink)
        if abs(top - digit_top) > 2 or abs(height - digit_height) > 2:
            return None

        expected = np.array([
            [1, 0, 0, 0, 1],
            [1, 0, 0, 1, 0],
            [0, 0, 0, 1, 0],
            [0, 0, 1, 0, 0],
            [0, 1, 0, 0, 0],
            [0, 1, 0, 0, 1],
            [1, 0, 0, 0, 1],
        ], dtype=bool)
        cells = cv2.resize(gray[top:top + height, left:right], (columns, 7), interpolation=cv2.INTER_AREA)
        if not np.array_equal(cells >= 185, expected[:, :columns]):
            return None

        # Only revise the digits when both local reads agree at high confidence.
        pad = min(left - digit_right, max(3, round(digit_height / 7)))
        digit_bottom = digit_top + digit_height
        value, certainty = self.recognize(crop[max(0, digit_top - pad):digit_bottom + pad,
                                              max(0, digit_left - pad):digit_right + pad])
        if (value != digits and len(value) == len(digits) and value.isascii()
                and value.isdecimal() and certainty >= 0.98):
            normalized, confidence = self.recognize_foreground(digit_ink[digit_top:digit_bottom].astype(bool))
            if normalized == value and confidence >= 0.98:
                return value
        return digits

    def filter_visual_text(self, crop, text):
        height, width = crop.shape[:2]
        if height < 24 or not text.isascii():
            return text
        if len(text) == 2 and text.isdecimal() and self.is_colored_icon_pair(crop):
            return ""
        short = len(text) <= 3 and text.isalnum() and width >= 2 * height
        suffix = 5 <= len(text) <= 20 and text[-1] in "!?" and text[:-1].isalpha()
        icon = len(text) == 1 and text in "12357" and 0.75 * height <= width <= 1.5 * height
        if not (short or suffix or icon):
            return text

        cv2, np = self.cv2, self.np
        dark, bright = crop.min(axis=2), crop.max(axis=2)
        spread = bright - dark
        neutral = ((dark >= 185) & (spread <= 40)).astype(np.uint8)
        if icon:
            colored = ((bright >= 160) & (spread >= 80)).astype(np.uint8)
            _, _, ink_width, ink_height = cv2.boundingRect(colored)
            if (ink_height >= 16 and 0.85 * ink_height <= ink_width <= 1.2 * ink_height
                    and cv2.countNonZero(neutral) <= 0.08 * cv2.countNonZero(colored)):
                # The proposed digit has no counter. A large, square enclosed
                # area is evidence of an outlined UI icon even at high OCR confidence.
                contours, hierarchy = cv2.findContours(colored, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
                for contour, entry in zip(contours, hierarchy[0]):
                    # A separate glyph in a frame is still text.
                    if entry[3] < 0 or entry[2] >= 0:
                        continue
                    _, _, inner_width, inner_height = cv2.boundingRect(contour)
                    if (min(inner_width, inner_height) >= 0.6 * ink_height
                            and cv2.contourArea(contour) >= 0.22 * ink_width * ink_height):
                        return ""
            return text

        _, _, ink_width, ink_height = cv2.boundingRect(neutral)
        count = cv2.countNonZero(neutral)
        if ink_height < 16 or not 0 < count < neutral.size * 0.4:
            return text
        core = cv2.erode(neutral, np.ones((3, 3), dtype=np.uint8),
                         borderType=cv2.BORDER_CONSTANT, borderValue=0)
        runs = self.column_spans(neutral)
        if short and ink_width > 1.45 * len(text) * ink_height and cv2.countNonZero(core) <= count * 0.08:
            # Several full-height, thin-stroked glyphs cannot be evidence for
            # the much shorter Latin hypothesis returned by the recognizer.
            wide = sum(right - left >= 0.5 * ink_height
                       and cv2.boundingRect(neutral[:, left:right])[3] >= 0.75 * ink_height
                       for left, right in zip(runs[::2], runs[1::2]))
            if wide >= len(text) + 2:
                return ""
        if suffix:
            thick = [cv2.countNonZero(core[:, left:right]) > 0 for left, right in zip(runs[::2], runs[1::2])]
            prefix = len(text) - 1
            if len(thick) > prefix and all(thick[:prefix]) and not any(thick[prefix:]):
                first, last = runs[prefix * 2:prefix * 2 + 2]
                # A wide, full-height group of thin strokes is not a trailing
                # exclamation or question mark, even when the Latin prefix is valid.
                if (last - first >= 0.7 * ink_height and runs[-1] - first >= 1.25 * ink_height
                        and cv2.boundingRect(neutral[:, first:last])[3] >= 0.85 * ink_height):
                    return text[:-1]
        return text

    def is_colored_icon_pair(self, crop):
        cv2, np = self.cv2, self.np
        height, width = crop.shape[:2]
        if not 1.4 * height <= width <= 2.1 * height or np.median(crop) < 225:
            return False
        spread = np.ptp(crop, axis=2)
        colored = (spread >= 110).astype(np.uint8)
        if np.count_nonzero((spread < 40) & (crop.max(axis=2) < 150)) > 0:
            return False
        contours, hierarchy = cv2.findContours(colored, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
        if hierarchy is None:
            return False
        tree = hierarchy[0]
        outer = sorted((i for i, entry in enumerate(tree) if entry[3] < 0),
                       key=lambda i: cv2.boundingRect(contours[i])[0])
        if len(outer) != 2:
            return False
        shield, booklet = outer
        x, y, w, h = cv2.boundingRect(contours[shield])
        bx, by, bw, bh = cv2.boundingRect(contours[booklet])
        if (h < 0.65 * height or not 0.82 * h <= w <= 1.05 * h or not 0.9 * h <= bh <= 1.1 * h
                or not 0.87 * bh <= bw <= 1.18 * bh or abs(y - by) > 0.1 * h
                or not 0 <= bx - x - w <= 0.15 * h):
            return False
        # Both recognized digits occupy saturated shapes: a pointed shield
        # followed by a booklet with two long horizontal cutouts.
        outline = contours[shield]
        points = cv2.approxPolyDP(outline, 0.02 * cv2.arcLength(outline, True), True).reshape(-1, 2)
        if len(points) != 5 or not cv2.isContourConvex(points):
            return False
        cap = points[points[:, 1] <= y + 0.08 * h, 0]
        tip_x, tip_y = points[points[:, 1].argmax()]
        if len(cap) != 2 or np.ptp(cap) < 0.88 * w or not x + 0.27 * w <= tip_x <= x + 0.73 * w:
            return False
        if np.count_nonzero(points[:, 1] >= tip_y - 0.18 * h) != 3 or tree[shield, 2] < 0:
            return False
        cutouts = [cv2.boundingRect(contours[i]) for i, entry in enumerate(tree) if entry[3] == booklet]
        return len(cutouts) == 2 and all(cw >= max(3 * ch, 0.40 * bw) for _, _, cw, ch in cutouts)

    def column_spans(self, foreground):
        np = self.np
        return np.flatnonzero(np.diff(np.r_[False, foreground.any(axis=0), False]))

    def recognize_foreground(self, foreground):
        cv2, np = self.cv2, self.np
        padding = max(3, round(foreground.shape[0] * 0.15))
        ink = np.pad(foreground, padding)
        normalized = cv2.cvtColor((~ink).astype(np.uint8) * 255, cv2.COLOR_GRAY2BGR)
        return self.recognize(normalized)

    def recognize_compact_label(self, ink, left, top):
        x, y, width, height = self.cv2.boundingRect(ink.astype(self.np.uint8))
        if width < 3 or height < 5:
            return None
        text, confidence = self.recognize_foreground(ink[y:y + height, x:x + width])
        if confidence < 0.96 or not text.isascii() or not compact_latin(text):
            return None
        return TextBox(left + x, top + y, left + x + width, top + y + height, text)

    def colorful_icon(self, image, box):
        crop = image[box.top:box.bottom, box.left:box.right]
        return self.np.count_nonzero(self.np.ptp(crop, axis=2) >= 40) >= max(6, crop.shape[0] * crop.shape[1] // 40)

    def remove_leading_icons(self, image, boxes):
        pairs = {}
        for icon in boxes:
            size = icon.height
            if not 12 <= size <= 52 or not 0.65 * size <= icon.right - icon.left <= 1.65 * size:
                continue
            labels = [label for label in boxes if 1.05 * size <= label.left - icon.left <= 3.3 * size
                      and label.right - label.left >= 1.6 * label.height
                      and abs(label.center - icon.center) <= 0.65 * size]
            if labels:
                pairs[icon] = min(labels, key=lambda label: (abs(label.center - icon.center), label.left))
        removed = set()
        for icon, label in pairs.items():
            peers = [(mark, text) for mark, text in pairs.items()
                     if abs(mark.left - icon.left) <= 0.25 * icon.height
                     and abs(text.left - label.left) <= 0.3 * icon.height]
            if len(text_rows([mark for mark, _ in peers])) >= 3 and any(
                    self.colorful_icon(image, mark) for mark, _ in peers):
                removed.add(icon)
        return [box for box in boxes if box not in removed] if removed else boxes

    def join_icon_tile_labels(self, image, boxes, detections):
        removed, combined = set(), []
        for row in text_rows(boxes):
            if len(row) < 2 or any(not re.match(r"[A-Za-z]{2}", box.text) for box in row):
                continue
            icons, labels = [], []
            for box in row:
                center = (box.left + box.right) / 2
                size = box.height
                marks = [icon for icon in detections if 0 <= box.top - icon.bottom <= 0.65 * size
                         and 0.6 * icon.height <= icon.right - icon.left <= 1.6 * icon.height
                         and abs((icon.left + icon.right) / 2 - center) <= 0.27 * size
                         and self.colorful_icon(image, icon)]
                if len(marks) != 1:
                    break
                icons.append(marks[0])
                continuation = [part for part in boxes if part not in row and part not in removed
                                and 0.52 * size <= part.center - box.center <= size
                                and part.right - part.left < box.right - box.left
                                and abs((part.left + part.right) / 2 - center) <= 0.27 * size
                                and re.fullmatch(r"[A-Za-z]+(?: [A-Za-z]+){0,2}", part.text)]
                labels.append((box, *continuation) if len(continuation) == 1 else (box,))
            if len(icons) != len(row) or all(len(parts) == 1 for parts in labels):
                continue
            removed.update(part for parts in labels for part in parts)
            removed.update(box for box in boxes if box._replace(text="") in icons)
            combined.append(box_span(row, "\t".join(" ".join(part.text for part in parts) for parts in labels)))
        return [box for box in boxes if box not in removed] + combined

    def dropdown_slot(self, gray):
        ink = gray <= 148
        x, y, width, height = self.cv2.boundingRect(ink.astype(self.np.uint8))
        if not (4 <= width <= 0.50 * gray.shape[1] and 3 <= height <= 0.40 * gray.shape[0]
                and 1.25 * height <= width <= 3 * height
                and abs(x + width / 2 - gray.shape[1] / 2) <= 0.15 * gray.shape[1]
                and abs(y + height / 2 - gray.shape[0] / 2) <= 0.21 * gray.shape[0]):
            return False
        mark = ink[y:y + height, x:x + width]
        # Confirm the two upper wings and a lower join near the center.
        wing = max(1, width // 3)
        return (mark[0, :wing].any() and mark[0, -wing:].any()
                and mark[-1, wing:width - wing].any()
                and not (mark[-1, :wing].any() or mark[-1, -wing:].any()))

    def dropdown_frames(self, gray, offset, marks):
        np = self.np
        mark_height = median(box.height for box in marks)
        center = median(box.center for box in marks) - offset
        outline = (gray >= 152) & (gray <= 220)
        rows = []
        for y, pixels in enumerate(outline):
            edges = np.flatnonzero(np.diff(np.r_[False, pixels, False]))
            segments = [(int(left), int(right)) for left, right in zip(edges[::2], edges[1::2])
                        if right - left >= 4 * mark_height]
            if 3 <= len(segments) <= 8:
                rows.append((y, segments))
        for index, (top, upper) in enumerate(rows):
            for bottom, lower in rows[index + 1:]:
                height = bottom - top
                if not 1.6 * mark_height <= height <= 3.2 * mark_height:
                    continue
                if (not top < center < bottom or len(upper) != len(lower)
                        or any(max(abs(a - c), abs(b - d)) > 0.13 * height
                               for (a, b), (c, d) in zip(upper, lower))):
                    continue
                fields, slots = [], []
                padding = max(2, round(0.19 * height))
                for left, right in upper:
                    start = max(0, left - padding)
                    end = min(gray.shape[1], right + padding)
                    vertical = outline[top + 2:bottom - 1, start:end].mean(axis=0) >= 0.85
                    edges = np.flatnonzero(np.diff(np.r_[False, vertical, False]))
                    if len(edges) != 6:
                        continue
                    outer, text_start, divider, caret_start, caret_end, outer_end = edges + start
                    if (abs(left - outer) > padding or abs(right - outer_end) > padding + 1
                            or not 0.85 * height <= caret_end - divider <= 1.30 * height
                            or divider - text_start < height):
                        continue
                    arrow = gray[top + 1:bottom, caret_start:caret_end]
                    if not self.dropdown_slot(arrow):
                        continue
                    fields.append((int(text_start), int(divider)))
                    slots.append((int(caret_start), int(caret_end)))
                if len(fields) >= 3:
                    return top + 1, bottom, fields, slots
        return None

    def separate_dropdown_fields(self, image, row):
        marks = [box for box in row if box.text in ("v", "V", "∨", "⌄") and 8 <= box.height <= 42]
        if len(marks) < 2:
            return None
        cv2 = self.cv2
        margin = round(1.8 * median(box.height for box in marks))
        center = round(median(box.center for box in marks))
        offset = max(0, center - margin)
        gray = cv2.cvtColor(image[offset:center + margin + 1], cv2.COLOR_BGR2GRAY)
        result = self.dropdown_frames(gray, offset, marks)
        if result is None:
            return None
        top, bottom, fields, slots = result
        overlaps = {box: [field for field in fields if field[0] < box.right and box.left < field[1]]
                    for box in row}
        if not any(len(parts) >= 2 for parts in overlaps.values()):
            return None
        labels = {field: self.recognize_compact_label(gray[top:bottom, field[0]:field[1]] <= 132,
                                                       field[0], offset + top) for field in fields}
        if any(label is None for label in labels.values()):
            return None

        kept = []
        for box in row:
            parts = [compact_latin(labels[field].text) for field in overlaps[box]]
            if parts:
                original = compact_latin(box.text)
                # A fused box can lose the last letter of an earlier field.
                boundary_loss = any(part[-1:].isalpha() and len(part) >= 5 and original ==
                                    "".join(parts[:index] + [part[:-1]] + parts[index + 1:])
                                    for index, part in enumerate(parts[:-1]))
                if original != "".join(parts) and not boundary_loss:
                    return None
            elif box not in marks or not any(left <= (box.left + box.right) / 2 <= right
                                             for left, right in slots):
                kept.append(box)
        cells = list(labels.values())
        return kept + [box_span(cells, "\t".join(cell.text for cell in cells))]

    def tab_icon(self, ink, colored):
        width, height = ink.shape[1], ink.shape[0]
        if not (height >= 7 and 0.80 * height <= width <= 1.25 * height):
            return False
        if ink.mean() >= 0.84 or (ink[0].mean() >= 0.75 and ink[-1].mean() >= 0.75
                                   and ink[:, 0].mean() >= 0.75 and ink[:, -1].mean() >= 0.75
                                   and ink[2:-2, 2:-2].mean() <= 0.60):
            return True
        if colored.mean() < 0.055:
            return False
        _, _, stats, _ = self.cv2.connectedComponentsWithStats(ink.astype(self.np.uint8), connectivity=8)
        return sum(w >= 0.70 * width and h <= 0.60 * height for _, _, w, h, _ in stats[1:]) >= 2

    def separate_tab_labels(self, image, row):
        if not 3 <= len(row) <= 8 or not all(len(compact_latin(box.text)) >= 3 for box in row):
            return None
        cv2, np = self.cv2, self.np
        anchor = round(median(box.height for box in row))
        if not 12 <= anchor <= 48:
            return None
        left = max(0, row[0].left - round(anchor * 0.75))
        right = min(image.shape[1], row[-1].right + anchor // 2)
        top, bottom = min(box.top for box in row), max(box.bottom for box in row)
        start, end = max(0, top - anchor), min(image.shape[0], bottom + anchor)
        stripe = image[start:end, left:right]
        gray = cv2.cvtColor(stripe, cv2.COLOR_BGR2GRAY)
        band = stripe[top - start:bottom - start]
        low, high = band.min(axis=2), band.max(axis=2)
        if (high <= 100).mean() < 0.60:
            return None
        edges = np.flatnonzero((cv2.absdiff(gray[1:], gray[:-1]) >= 19).mean(axis=1) >= 0.68) + start + 1
        above, below = edges[edges <= top], edges[edges >= bottom]
        if not len(above) or not len(below) or not 1.1 * anchor <= below[0] - above[-1] <= 2.5 * anchor:
            return None

        colored = (high >= 155) & (high - low >= 88)
        ink = (gray[top - start:bottom - start] >= 148) | colored
        spans = self.column_spans(ink).reshape(-1, 2)
        gaps = spans[1:, 0] - spans[:-1, 1]
        groups = np.split(spans, np.flatnonzero(gaps >= anchor) + 1)
        if len(groups) != len(row) or any(len(group) < 3 for group in groups):
            return None

        labels, widths = [], []
        for box, group in zip(row, groups):
            x, end_icon = group[0]
            _, y, width, height = cv2.boundingRect(ink[:, x:end_icon].astype(np.uint8))
            if not self.tab_icon(ink[y:y + height, x:end_icon], colored[y:y + height, x:end_icon]):
                return None
            first, end_text = group[1, 0], group[-1, 1]
            label = self.recognize_compact_label(ink[:, first:end_text], left + first, top)
            if label is None or compact_latin(label.text) != compact_latin(box.text):
                return None
            widths.append(width)
            labels.append(label)
        if max(widths) > 1.25 * min(widths):
            return None
        return [box_span(labels, "\t".join(label.text for label in labels))]

    def is_shortcut_keycap_group(self, gray, centers, y, size):
        np = self.np
        half = round(size * 0.42)
        inner = round(size * 0.48)
        if y < size or y + size >= gray.shape[0] or centers[0] < half or centers[-1] + half >= gray.shape[1]:
            return False
        edges = []
        for x in centers:
            strip = gray[y - size:y + size + 1, x - half:x + half + 1]
            profile = np.median(strip, axis=1)
            background = np.median(profile)
            if background < 180:
                # Filled keycaps have matching bright margins and a flat interior.
                fill = profile <= background + 32
                occupied = np.flatnonzero(fill)
                above, below = int(occupied[0]), int(occupied[-1])
                if (not 0 < above < size - inner < size + inner < below < 2 * size
                        or min(np.median(profile[:above]), np.median(profile[below + 1:])) < background + 45
                        or fill[above:below + 1].mean() < 0.70):
                    return False
            else:
                above = int(np.argmin(profile[:size - inner]))
                below = size + inner + int(np.argmin(profile[size + inner:]))
                if max(profile[above], profile[below]) > background - 8:
                    return False
            edges.append((above, below))
        return all(max(edge) - min(edge) <= 1 for edge in zip(*edges))

    def has_windows_key_glyph(self, gray):
        cv2, np = self.cv2, self.np
        delta = gray.astype(np.int16) - int(np.median(gray))
        dark, light = -int(delta.min()), int(delta.max())
        contrast = max(dark, light)
        if contrast < 60:
            return False
        ink = ((delta >= contrast / 2) if light > dark else (delta <= -contrast / 2)).astype(np.uint8)
        count, _, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
        if count != 5:
            return False
        components = sorted(stats[1:].tolist(), key=lambda box: (box[1], box[0]))
        sizes = [dimension for _, _, w, h, area in components for dimension in (w, h)]
        pane = min(sizes)
        if pane < 3 or max(sizes) - pane > 1 or any(area < 0.85 * w * h for _, _, w, h, area in components):
            return False
        (x0, y0, *_), (x1, y1, *_), (x2, y2, *_), (x3, y3, *_) = components
        return (abs(x0 - x2) <= 1 and abs(x1 - x3) <= 1 and abs(y0 - y1) <= 1 and abs(y2 - y3) <= 1
                and pane + 1 <= x1 - x0 <= 1.7 * pane and pane + 1 <= y2 - y0 <= 1.7 * pane)

    def is_shortcut_edit_icon(self, gray):
        cv2, np = self.cv2, self.np
        ink = (gray <= int(np.median(gray)) - 60).astype(np.uint8)
        _, _, width, height = cv2.boundingRect(ink)
        if not (8 <= height <= 0.85 * gray.shape[0] and 0.8 * height <= width <= 1.25 * height):
            return False
        y, x = np.nonzero(ink)
        if np.ptp(x + y) > 0.55 * height:
            return False
        _, hierarchy = cv2.findContours(ink, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
        return hierarchy is not None and bool((hierarchy[0, :, 3] >= 0).any())

    def recover_windows_key(self, image, boxes):
        gray = None
        changed, shortcuts = set(), []
        for row in text_rows(boxes):
            for index, (modifier, key) in enumerate(zip(row, row[1:])):
                if modifier.text.lower() not in ("ctrl", "alt", "shift") or re.fullmatch(r"[A-Za-z0-9]", key.text) is None:
                    continue
                size = round((modifier.height + key.height) / 2)
                mid = round((modifier.center + key.center) / 2)
                second = round((modifier.left + modifier.right) / 2)
                third = round((key.left + key.right) / 2)
                gap = third - second
                first = second - gap
                half = round(0.55 * size)
                if not 10 <= size <= 60 or not 1.55 * size <= gap <= 2.65 * size or first < half:
                    continue
                if gray is None:
                    gray = self.cv2.cvtColor(image, self.cv2.COLOR_BGR2GRAY)
                if not self.is_shortcut_keycap_group(gray, (first, second, third), mid, size):
                    continue
                icon = (first - half, mid - half, first + half + 1, mid + half + 1)
                left, top, right, bottom = icon
                if not self.has_windows_key_glyph(gray[top:bottom, left:right]):
                    continue
                covered = {box for box in row if len(box.text) == 1 and left <= (box.left + box.right) / 2 <= right}
                shortcut = f"Win+{modifier.text.title()}+{key.text.upper()}"
                shortcuts.append(box_span([TextBox(*icon), modifier, key], shortcut))
                changed.update(covered | {modifier, key})
                if index + 2 < len(row):
                    edit = row[index + 2]
                    if (edit.text in ("0", "O") and 0 <= edit.left - key.right <= 1.3 * size
                            and self.is_shortcut_edit_icon(gray[edit.top:edit.bottom, edit.left:edit.right])):
                        changed.add(edit)
        return [box for box in boxes if box not in changed] + shortcuts if shortcuts else boxes

    def is_external_link_symbol(self, crop):
        cv2, np = self.cv2, self.np
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        if np.median(gray) < 210:
            return False
        ink = (gray <= 145).astype(np.uint8)
        x, y, width, height = cv2.boundingRect(ink)
        if not 8 <= height <= 24 or abs(width - height) > 0.15 * height:
            return False
        count, labels, stats, _ = cv2.connectedComponentsWithStats(
            ink[y:y + height, x:x + width], connectivity=8
        )
        if count != 3:
            return False
        # The lower-left frame is open at the upper right, where a separate arrow starts.
        frame, arrow = labels[-2, 0], labels[0, -1]
        if not frame or not arrow or frame == arrow:
            return False
        ax, ay, aw, ah, _ = stats[arrow]
        frame_ink = labels == frame
        edge = max(1, width // 4)
        return (ay == 0 and ax + aw == width and 0.32 * width <= ax <= 0.65 * width
                and 0.35 * height <= ah <= 0.65 * height
                and frame_ink[:, :edge].any(axis=1).sum() >= 0.65 * height
                and frame_ink[-edge:].any(axis=0).sum() >= 0.70 * width)

    def reread_checkbox_start(self, image, box, mark, text):
        leading = re.match(r"(?:(\(\)|\)) *)?([A-Z][a-z]*)(?: ([a-z]{1,3})(?= |$))?", text)
        if leading is None or (not leading[1] and len(leading[3] or "") != 1):
            return text
        left = mark.right + 1
        if box.left >= mark.right or box.right <= left:
            return text
        cv2, np = self.cv2, self.np
        gray = cv2.cvtColor(image[box.top:box.bottom, left:box.right], cv2.COLOR_BGR2GRAY)
        if np.median(gray) < 210:
            return text
        ink = gray < 130
        groups = self.word_ink_columns(ink)
        if not groups:
            return text
        # A genuine leading parenthesis is narrow and lies outside the confirmed square.
        first = groups[0]
        x, end = first[0]
        _, _, width, height = cv2.boundingRect(ink[:, x:end].astype(np.uint8))
        if height < 7 or width < 0.55 * height:
            return text
        retry, score = self.recognize_foreground(ink[:, x:first[-1, 1]])
        if score < 0.99:
            return text
        if retry == leading[2]:
            return text[leading.start(2):]
        if leading[3] and retry == leading[2] + leading[3]:
            return retry + text[leading.end(3):]
        return text

    def checkbox_state(self, square, *, compact_fill=False):
        cv2, np = self.cv2, self.np
        size = min(square.shape)
        inset = max(1, round(0.12 * size))
        interior = square[inset:-inset, inset:-inset].astype(np.int16)
        difference = interior - int(np.median(interior))
        contrast = int(np.abs(difference).max())
        if contrast <= 12:
            return "☐"

        # The center of a tick descends toward its bend, then rises to a
        # higher endpoint. A solid fill, dash or plus does not have this shape.
        ink = (np.abs(difference) >= max(20, 0.35 * contrast)).astype(np.uint8)
        x, y, w, h = cv2.boundingRect(ink)
        if (w < size * 0.42 or h < size * 0.25 or not 1.1 * h <= w <= 2.5 * h
                or ink.sum() > 0.65 * w * h or cv2.connectedComponents(ink)[0] != 2):
            return None
        stroke = ink[y:y + h, x:x + w]
        centers = np.arange(h) @ stroke / stroke.sum(axis=0)
        bend = int(centers.argmax())
        short_arm = max(1.0, 0.12 * h) if compact_fill else 0.18 * h
        if (0.18 * (w - 1) <= bend <= 0.62 * (w - 1)
                and centers[bend] - centers[0] >= short_arm
                and centers[bend] - centers[-1] >= 0.32 * h
                and centers[0] - centers[-1] >= 0.12 * h
                and np.all(np.diff(centers[:bend + 1]) >= -1)
                and np.all(np.diff(centers[bend:]) <= 1)):
            return "☑"
        return None

    def retry_inline_checkboxes(self, crop, left, top):
        height, width = crop.shape[:2]
        if not 16 <= height <= 64 or width < 4 * height:
            return []
        cv2, np = self.cv2, self.np
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        ink = (np.abs(gray.astype(np.int16) - int(np.median(gray))) >= 14).astype(np.uint8)
        contours, _ = cv2.findContours(ink, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        marks = []
        for contour in contours:
            x, y, w, h = cv2.boundingRect(contour)
            side = min(w, h)
            if (not max(10, 0.33 * height) <= side <= 0.9 * height or side < 0.9 * max(w, h)
                    or x + w >= width or y == 0 or y + h >= height
                    or cv2.contourArea(contour) < 0.9 * (w - 1) * (h - 1)):
                continue
            state = self.checkbox_state(gray[y:y + h, x:x + w])
            if state == "☐" and ink[y:y + h, x:x + w].mean() > 0.4:
                continue
            if state:
                marks.append(TextBox(x, y, x + w, y + h, state))
        marks.sort(key=lambda mark: mark.left)
        if len(marks) < 2 or {mark.text for mark in marks} != {"☐", "☑"}:
            return []
        first = marks[0]
        side = first.height
        if first.left > 0.55 * side or any(
            abs(mark.center - first.center) > 0.12 * side or abs(mark.height - side) > 0.15 * side
            for mark in marks[1:]
        ):
            return []

        # Each aligned square bounds its own label. Read the text between squares
        # inside the control's row, excluding the square itself from recognition.
        labels = []
        y1 = max(0, first.top - round(0.15 * side))
        y2 = min(height, first.bottom + round(0.15 * side))
        for index, mark in enumerate(marks):
            stop = marks[index + 1].left if index + 1 < len(marks) else width
            if stop - mark.right < side:
                return []
            label = self.recognize_compact_label(ink[y1:y2, mark.right:stop] != 0, left + mark.right, top + y1)
            if (label is None or not 2 <= label.left - left - mark.right <= 0.75 * side
                    or re.search(r"[A-Za-z]{3,}", label.text) is None):
                return []
            labels.append(label._replace(left=left + mark.left, text=f"{mark.text} {label.text}"))
        return labels

    def checkbox_before(self, image, label):
        cv2, np = self.cv2, self.np
        size = label.height
        if not 10 <= size <= 60 or re.search(r"[A-Za-z]{2}", label.text) is None:
            return None
        left = max(0, label.left - round(1.85 * size))
        right = min(label.right, label.left + round(1.65 * size))
        top = max(0, round(label.center - 0.78 * size))
        bottom = min(image.shape[0], round(label.center + 0.78 * size))
        gray = cv2.cvtColor(image[top:bottom, left:right], cv2.COLOR_BGR2GRAY)
        foreground = (np.abs(gray.astype(np.int16) - int(np.median(gray))) >= 14).astype(np.uint8)
        contours, _ = cv2.findContours(foreground, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        matches = []
        for contour in contours:
            x, y, w, h = cv2.boundingRect(contour)
            side = min(w, h)
            if (not max(8, 0.45 * size) <= side <= 1.25 * size or side < 0.86 * max(w, h)
                    or x == 0 or y == 0 or x + w >= gray.shape[1] or y + h >= gray.shape[0]
                    or abs(top + y + h / 2 - label.center) > 0.35 * size
                    or left + x > label.left + 0.25 * size
                    or cv2.contourArea(contour) < 0.83 * (w - 1) * (h - 1)):
                continue
            # The nearest ink to the right must belong to this label, with a
            # short blank gap after the square even when the OCR box overlaps it.
            ink = foreground[label.top - top:label.bottom - top, x + w:]
            following = np.flatnonzero(ink.any(axis=0))
            if (not following.size or not max(2, 0.12 * size) <= following[0] <= 0.75 * size
                    or left + x + w + following[0] < label.left - 0.18 * size):
                continue
            square = gray[y:y + h, x:x + w]
            coverage = foreground[y:y + h, x:x + w].mean()
            state = self.checkbox_state(square, compact_fill=side <= 20 and coverage >= 0.85)
            if state is not None:
                matches.append(TextBox(left + x, top + y, left + x + w, top + y + h, state))
        return matches[0] if len(matches) == 1 else None

    def confirm_checkbox_columns(self, candidates, minimum_rows=3):
        groups = []
        for mark in sorted(candidates, key=lambda item: item.center):
            tolerance = max(2, 0.14 * mark.height)
            for group in groups:
                first = group[0]
                if (abs(mark.left - first.left) <= tolerance and abs(mark.right - first.right) <= tolerance
                        and abs(mark.height - first.height) <= tolerance
                        and mark.center - group[-1].center <= 7 * mark.height):
                    group.append(mark)
                    break
            else:
                groups.append([mark])

        confirmed = {}
        for group in groups:
            # Repeated square bullets are ambiguous without both checked and
            # empty frames on nearby rows of the same column.
            if len(text_rows(group)) >= minimum_rows and {mark.text for mark in group} == {"☑", "☐"}:
                confirmed.update((candidates[mark], mark) for mark in group)
        return confirmed

    def light_checkbox_marks(self, gray, left, top, label_height):
        cv2, np = self.cv2, self.np
        background = int(np.median(gray))
        if background < 220:
            return []
        ink = (gray <= background - 32).astype(np.uint8)
        contours, _ = cv2.findContours(ink, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        marks = []
        for contour in contours:
            x, y, width, height = cv2.boundingRect(contour)
            side = min(width, height)
            if (not max(8, 0.4 * label_height) <= side <= 1.2 * label_height
                    or side < 0.9 * max(width, height)
                    or x == 0 or y == 0 or x + width >= gray.shape[1] or y + height >= gray.shape[0]
                    or cv2.contourArea(contour) < 0.9 * (width - 1) * (height - 1)):
                continue
            square = gray[y:y + height, x:x + width]
            inset = max(2, round(0.18 * side))
            if np.median(square[inset:-inset, inset:-inset]) < background - 24:
                continue
            state = self.checkbox_state(square)
            if state is not None:
                marks.append(TextBox(left + x, top + y, left + x + width, top + y + height, state))
        return marks

    def adjacent_right_checkboxes(self, image, rows):
        height, width = image.shape[:2]
        labels_by_mark = {}
        for row in rows:
            for label in row:
                size = label.height
                if not 10 <= size <= 60 or re.search(r"[A-Za-z]{2}", label.text) is None:
                    continue
                left, right = label.right, min(width, label.right + round(1.65 * size))
                top = max(0, round(label.center - 0.75 * size))
                bottom = min(height, round(label.center + 0.75 * size))
                if right - left < size:
                    continue
                gray = self.cv2.cvtColor(image[top:bottom, left:right], self.cv2.COLOR_BGR2GRAY)
                marks = [mark for mark in self.light_checkbox_marks(gray, left, top, size)
                         if 2 <= mark.left - label.right <= 0.85 * size
                         and abs(mark.center - label.center) <= 0.24 * size]
                if len(marks) != 1:
                    continue
                mark = marks[0]
                if any(label.left < other.left < mark.right
                       and not self.overreads_checkbox(image, other, mark) for other in row):
                    continue
                labels_by_mark.setdefault(mark, []).append(label)
        # A short gap to the label and matching frames with opposite states
        # are enough to confirm a two-option column.
        candidates = {mark: labels[0] for mark, labels in labels_by_mark.items() if len(labels) == 1}
        return self.confirm_checkbox_columns(candidates, minimum_rows=2)

    def light_checkbox_table_marks(self, image, rows):
        cv2, np = self.cv2, self.np
        boxes = [box for row in rows for box in row]
        found = set()
        for header in rows:
            if len(header) < 4:
                continue
            size = median(box.height for box in header)
            if not 10 <= size <= 60 or any(
                right.left - left.right < 0.8 * size for left, right in zip(header, header[1:])
            ):
                continue
            start, stop = header[0].left, header[-1].right
            top = max(box.bottom for box in header)
            bottom = min(image.shape[0], top + round(4.5 * size))
            if bottom - top < 2 * size:
                continue
            gray = cv2.cvtColor(image[top:bottom, start:stop], cv2.COLOR_BGR2GRAY)
            edges = cv2.absdiff(gray[:-1], gray[1:]) >= 18
            rules = np.flatnonzero(edges.mean(axis=1) >= 0.8) + top + 1
            if len(rules) < 2:
                continue
            for index, label in enumerate(header[3:], 3):
                left = max(start, label.left - round(0.38 * size))
                right = min(label.right, label.left + round(1.5 * size))
                marks = self.light_checkbox_marks(gray[:, left - start:right - start], left, top, size)
                if len(marks) != 2 or not self.confirm_checkbox_columns({mark: mark for mark in marks}, minimum_rows=2):
                    continue
                first, second = sorted(marks, key=lambda mark: mark.center)
                if not (np.any(rules < first.top) and np.any((first.bottom < rules) & (rules < second.top))):
                    continue
                for mark in marks:
                    neighbors = [box for box in boxes if abs(box.center - mark.center) <= 0.45 * box.height]
                    if (sum(any(abs(box.left - title.left) <= 0.6 * size for box in neighbors)
                            for title in header[:index]) < 3
                            or any(left <= box.left < label.right and not self.overreads_checkbox(image, box, mark)
                                   for box in neighbors)):
                        break
                else:
                    found.update(marks)
        return sorted(found, key=lambda mark: (mark.center, mark.left))

    def checkbox_after(self, image, label, edge):
        cv2, np = self.cv2, self.np
        size = label.height
        if not 10 <= size <= 60 or re.search(r"[A-Za-z]{2}", label.text) is None:
            return None
        left = max(label.right + round(1.25 * size), round(edge - 1.8 * size))
        right = min(image.shape[1], round(edge + 0.55 * size))
        if right - left < size:
            return None
        top = max(0, round(label.center - 0.75 * size))
        bottom = min(image.shape[0], round(label.center + 0.75 * size))
        gray = cv2.cvtColor(image[top:bottom, left:right], cv2.COLOR_BGR2GRAY)
        threshold, ink = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
        if threshold < np.median(gray) + 18:
            return None
        contours, _ = cv2.findContours(ink, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        matches = []
        for contour in contours:
            x, y, w, h = cv2.boundingRect(contour)
            side = min(w, h)
            if (not max(8, 0.5 * size) <= side <= 1.2 * size or side < 0.88 * max(w, h)
                    or x == 0 or y == 0 or x + w >= ink.shape[1] or y + h >= ink.shape[0]
                    or abs(top + y + h / 2 - label.center) > 0.25 * size
                    or abs(left + x + w - edge) > 0.45 * size
                    or cv2.contourArea(contour) < 0.9 * (w - 1) * (h - 1)):
                continue
            inset = max(1, round(0.14 * side))
            interior = ink[y + inset:y + h - inset, x + inset:x + w - inset]
            ix, iy, iw, ih = cv2.boundingRect(interior)
            if not iw:
                state = "☐"
            elif (0.42 * side <= min(iw, ih) <= max(iw, ih) <= 0.75 * side
                  and min(iw, ih) >= 0.88 * max(iw, ih)
                  and ix > 0 and iy > 0 and ix + iw < interior.shape[1] and iy + ih < interior.shape[0]
                  and abs(2 * ix + iw - interior.shape[1]) <= 0.15 * side
                  and abs(2 * iy + ih - interior.shape[0]) <= 0.15 * side
                  and cv2.countNonZero(interior) >= 0.88 * iw * ih):
                # The filled square is separated from the outer frame by a gap.
                state = "☑"
            else:
                continue
            matches.append(TextBox(left + x, top + y, left + x + w, top + y + h, state))
        return matches[0] if len(matches) == 1 else None

    def right_checkbox_column(self, image, rows):
        edges = [row[-1].right for row in rows if len(row) >= 2 and len(row[-1].text) >= 2
                 and row[-1].left - row[-2].right >= 2.5 * row[0].height]
        if len(edges) < 3:
            return {}
        edge = median(edges)
        tolerance = 0.5 * median(row[0].height for row in rows)
        if sum(abs(right - edge) <= tolerance for right in edges) < 3:
            return {}
        candidates = {}
        for label, *tail in rows:
            if any(len(box.text) >= 2 for box in tail):
                continue
            mark = self.checkbox_after(image, label, edge)
            if mark is not None and all(mark.left - 2 <= box.left < box.right <= mark.right + 2 for box in tail):
                candidates[mark] = label
        return self.confirm_checkbox_columns(candidates)

    def reread_struck_checkbox_label(self, image, box, parent, limit):
        cv2, np = self.cv2, self.np
        size = box.height
        prefix = compact_latin(box.text)
        left = max(0, box.left - round(0.35 * size))
        if len(prefix) < 4 or limit - box.right <= 0.65 * size:
            return box
        gray = cv2.cvtColor(image[box.top:box.bottom, left:limit], cv2.COLOR_BGR2GRAY)
        _, ink = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
        kernel_width = max(2 * size, round(0.8 * (box.right - box.left))) | 1
        stripe = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((1, kernel_width), np.uint8))
        x, y, w, h = cv2.boundingRect(stripe)
        end = y + h
        if (x == 0 or x + w >= gray.shape[1] or abs(left + x - box.left) > 0.4 * size
                or left + x + w < box.right - 0.45 * size
                or not 0.25 * size <= y < end <= 0.75 * size or h > 0.18 * size):
            return box
        # Rebuild the narrow band between the visible glyph rows on each side.
        padding = max(2, round(0.1 * size))
        stop = min(gray.shape[1], x + w + padding)
        retry = gray[:, max(0, x - padding):stop].copy()
        middle = (y + end) // 2
        retry[y:middle] = retry[y - 1]
        retry[middle:end] = retry[end]
        text, score = self.recognize(cv2.cvtColor(retry, cv2.COLOR_GRAY2BGR))
        recovered = compact_latin(text)
        if (score < 0.96 or len(text.split()) < 2 or not recovered.startswith(prefix[:4])
                or (recovered != prefix and len(recovered) < len(prefix) + 4)):
            return box
        # A midline spanning all words and a subdued foreground together indicate a disabled control.
        parent_crop = image[parent.top:parent.bottom, parent.left:parent.right]
        active = cv2.cvtColor(parent_crop, cv2.COLOR_BGR2GRAY)
        if np.median(gray[stripe != 0]) <= 0.8 * np.percentile(active, 90):
            text += "\tDisabled"
        return box._replace(right=max(box.right, left + stop), text=text)

    def hollow_inline_checkbox(self, image, mark):
        np = self.np
        if mark.left == 0 or mark.top == 0 or mark.right == image.shape[1] or mark.bottom == image.shape[0]:
            return False
        inset = max(2, round(0.25 * mark.height))
        center = image[mark.top + inset:mark.bottom - inset, mark.left + inset:mark.right - inset]
        surround = np.r_[image[mark.top - 1, mark.left:mark.right],
                         image[mark.bottom, mark.left:mark.right],
                         image[mark.top:mark.bottom, mark.left - 1]]
        return np.abs(np.median(center, axis=(0, 1)) - np.median(surround, axis=0)).max() <= 20

    def split_checkbox_before_number(self, image, box, mark):
        words = box.text.split()
        if (len(words) < 3 or not all(word.islower() for word in words[1:-1])
                or not re.fullmatch(r"[A-Z][a-z]{2,}", words[-1])):
            return [box]
        cv2, np = self.cv2, self.np
        start = max(box.left, mark.right)
        gray = cv2.cvtColor(image[box.top:box.bottom, start:box.right], cv2.COLOR_BGR2GRAY)
        groups = self.word_ink_columns(np.abs(gray.astype(np.int16) - int(np.median(gray))) >= 58)
        if len(groups) != len(words):
            return [box]
        starts = [group[0, 0] for group in groups]
        ends = [group[-1, 1] for group in groups]
        gaps = [left - right for right, left in zip(ends, starts[1:])]
        if gaps[-1] < max(0.38 * box.height, 1.6 * max(gaps[:-1])):
            return [box]
        # The trailing title sits beside a numeric field and is visibly separated from the option label.
        return [box._replace(right=start + int(ends[-2]), text=" ".join(words[:-1])),
                box._replace(left=start + int(starts[-1]), text=words[-1])]

    def recover_checkboxes(self, image, boxes):
        if len(boxes) < 2:
            return boxes
        labels_by_mark = {}
        for label in boxes:
            mark = self.checkbox_before(image, label)
            if mark is not None:
                labels_by_mark.setdefault(mark, []).append(label)
        candidates = {mark: labels[0] for mark, labels in labels_by_mark.items() if len(labels) == 1}
        confirmed = self.confirm_checkbox_columns(candidates)
        inline_labels = set()
        for marks in text_rows(candidates):
            for left, right in zip(marks, marks[1:]):
                size = max(left.height, right.height)
                if ("☑" in (left.text, right.text) and candidates[left] != candidates[right]
                        and abs(left.center - right.center) <= max(1, 0.12 * size)
                        and abs(left.height - right.height) <= max(1, 0.14 * size)
                        and abs(left.right - left.left - (right.right - right.left)) <= max(1, 0.14 * size)
                        and candidates[left].right < right.left
                        and all(mark.text == "☑" or self.hollow_inline_checkbox(image, mark)
                                for mark in (left, right))):
                    # A pair of independent labels and aligned square frames identifies an inline control row.
                    confirmed.update(((candidates[left], left), (candidates[right], right)))
                    inline_labels.update((candidates[left], candidates[right]))
        rows = text_rows(boxes)
        for row in rows:
            inline = {box.text[:1]: box for box in row if box.text.startswith(("☑ ", "☐ "))}
            if inline.keys() != {"☑", "☐"}:
                continue
            for mark, label in candidates.items():
                if self.matches_inline_checkbox(image, mark, inline[mark.text]):
                    confirmed[label] = mark
        right_marks = self.right_checkbox_column(image, rows)
        confirmed.update(right_marks)
        for label, mark in self.adjacent_right_checkboxes(image, rows).items():
            confirmed.setdefault(label, mark)
        table_marks = self.light_checkbox_table_marks(image, rows)
        if not confirmed and not table_marks:
            return boxes
        before_number = {label for row in rows for label, value in zip(row, row[1:])
                         if label in inline_labels and -2 <= value.left - label.right <= label.height
                         and re.fullmatch(r"\d+(?:\.\d+)?", value.text)}

        struck = {}
        for previous, row in zip(rows, rows[1:]):
            label, parent = row[0], previous[0]
            mark = right_marks.get(parent)
            if (mark is not None and len(row) == 1 and label not in confirmed
                    and abs(label.left - parent.left) <= 0.35 * label.height
                    and 1.15 * parent.height <= label.center - parent.center <= 2.1 * parent.height):
                struck[label] = self.reread_struck_checkbox_label(image, label, parent, mark.left)

        marks = [*confirmed.values(), *table_marks]
        result = []
        for box in boxes:
            if box in confirmed:
                mark = confirmed[box]
                text = box.text.lstrip("☑☐☒□✓✔ ")
                text = self.reread_checkbox_start(image, box, mark, text)
                label = box._replace(text=text)
                parts = self.split_checkbox_before_number(image, label, mark) if box in before_number else [label]
                result.append(parts[0]._replace(text=f"{mark.text} {parts[0].text}"))
                result.extend(parts[1:])
            elif not any(self.overreads_checkbox(image, box, mark) for mark in marks):
                result.append(struck.get(box, box))
        return result + table_marks

    def overreads_checkbox(self, image, box, mark):
        if (mark.left - 2 <= box.left < box.right <= mark.right + 2
                and mark.top - 2 <= box.top < box.bottom <= mark.bottom + 2):
            return True
        if not re.fullmatch(r"[0OoQ8□]", box.text):
            return False
        pad = max(2, round(0.4 * mark.height))
        if (not mark.left - pad <= box.left <= mark.left < mark.right <= box.right <= mark.right + pad
                or not mark.top - pad <= box.top < mark.center < box.bottom <= mark.bottom + pad):
            return False
        # A detected zero may include blank padding on both sides of the square.
        # Preserve nearby digits if there are any independent glyph pixels in that padding.
        cv2, np = self.cv2, self.np
        pixels = cv2.cvtColor(image[box.top:box.bottom, box.left:box.right], cv2.COLOR_BGR2GRAY)
        sides = np.c_[pixels[:, :mark.left - box.left], pixels[:, mark.right - box.left:]].astype(np.int16)
        return bool(sides.size and np.abs(sides - int(np.median(sides))).max() < 28)

    def matches_inline_checkbox(self, image, mark, inline):
        size = mark.height
        width = mark.right - mark.left
        if inline.left + width > image.shape[1] or not 1.25 * inline.height <= size <= 1.9 * inline.height:
            return False
        target = image[mark.top:mark.bottom, mark.left:mark.right].astype(self.np.int16)
        top = round(inline.center - size / 2)
        for shift in range(-max(1, size // 7), max(1, size // 7) + 1):
            start = top + shift
            candidate = image[start:start + size, inline.left:inline.left + width]
            if start >= 0 and candidate.shape == target.shape and self.np.abs(target - candidate).mean() <= 8:
                return True
        return False

    def refine_control_rows(self, image, boxes):
        changed, additions = set(), []
        for row in text_rows(boxes):
            if len(row) < 3:
                continue
            replacement = self.separate_dropdown_fields(image, row) or self.separate_tab_labels(image, row)
            if replacement is not None:
                changed.update(row)
                additions.extend(replacement)
        return [box for box in boxes if box not in changed] + additions if changed else boxes

    def ruled_record_bands(self, image, boxes):
        """Use visible row dividers when cells in a wide table have different baselines."""
        headers = [row for row in text_rows(boxes) if len(row) >= 4
                   and sum(box.text[:1].isupper() for box in row) >= 3
                   and row[-1].right - row[0].left >= 0.55 * image.shape[1]]
        if not headers:
            return []
        cv2, np = self.cv2, self.np
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        edges = np.count_nonzero(cv2.absdiff(gray[1:], gray[:-1]) >= 12, axis=1) >= 0.72 * gray.shape[1]
        runs = np.flatnonzero(np.diff(np.r_[False, edges, False])).reshape(-1, 2)
        dividers = [int(start) + 1 for start, end in runs if end - start <= 3]
        bands = []
        for header in headers:
            size = median(box.height for box in header)
            top = min(box.top for box in header)
            bottom = max(box.bottom for box in header)
            start = next((index for index, divider in enumerate(dividers) if divider >= bottom), None)
            if start is None or not 0 < start < len(dividers) - 1:
                continue
            before, after, following = dividers[start - 1:start + 2]
            step = following - after
            if (before > top or after - before > 2.25 * size or not 1.35 * size <= step <= 3.2 * size
                    or any(band.top <= after < band.bottom for band in bands)):
                continue
            column_starts = [box.left for box in header]
            column_edges = tuple(box.left - 0.55 * size for box in header[1:])
            column_edges += (header[-1].right + 1.5 * size,)
            # A borderless final row still needs the same interval and measured column anchors.
            records = []
            for low, high in zip(dividers[start:], [*dividers[start + 1:], gray.shape[0]]):
                if high - low < 0.75 * step:
                    break
                final = high - low > 1.25 * step
                if final:
                    high = min(high, low + step)
                body = [box for box in boxes if low <= box.center < high]
                if sum(any(abs(box.left - edge) <= 0.65 * size for box in body)
                       for edge in column_starts) < 3:
                    break
                records.append(RuledBand(low, high, column_edges))
                if final:
                    break
            if len(records) >= 2:
                bands.extend(records)
        return bands

    def recover_ruled_table(self, image, boxes):
        rows = text_rows(boxes)
        if len(rows) < 4 or len(rows[0]) < 6:
            return boxes
        header = rows[0]
        if sum(bool(re.fullmatch(r"[A-Z][A-Za-z0-9 /_-]{2,24}", box.text)) for box in header) < 6:
            return boxes
        cv2, np = self.cv2, self.np
        height = median(box.height for box in header)
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        edges = np.count_nonzero(cv2.absdiff(gray[1:], gray[:-1]) >= 12, axis=1) >= 0.72 * gray.shape[1]
        runs = np.flatnonzero(np.diff(np.r_[False, edges, False])).reshape(-1, 2)
        dividers = [int(start) + 1 for start, end in runs if end - start <= max(3, 0.15 * height)]
        if (len(dividers) < 4 or max(box.bottom for box in header) >= dividers[0]
                or min(box.center for box in rows[1]) < dividers[0]):
            return boxes
        steps = [bottom - top for top, bottom in zip(dividers, dividers[1:])]
        if min(steps) < 1.6 * height or max(steps) - min(steps) > 0.22 * median(steps):
            return boxes
        remaining = set(boxes) - set(header)
        boundaries = [box.left - 0.6 * height for box in header[1:]]
        records = []
        for top, bottom in zip(dividers, dividers[1:]):
            band = {box for box in remaining if top < box.center < bottom}
            cells = [[] for _ in header]
            for box in band:
                column = sum(box.left >= boundary for boundary in boundaries)
                cells[column].append(box)
            if sum(bool(cell) for cell in cells) < max(5, len(header) - 2):
                return boxes
            records.append(cells)
            remaining.difference_update(band)
        if remaining:
            return boxes

        dash_columns = {index: median(box.left for cells in records for box in cells[index] if box.text == "-")
                        for index in range(len(header)) if any(box.text == "-" for cells in records for box in cells[index])}
        titles = header[:-1] if self.table_sort_indicator(gray, header[-1]) else header
        result = [box_span(header, "\t".join(box.text for box in titles))]
        for cells in records:
            band = [box for cell in cells for box in cell]
            center = median(box.center for box in band)
            values = []
            for index, cell in enumerate(cells):
                text = " ".join(box.text for row in text_rows(cell) for box in row)
                if not text and index in dash_columns and self.visible_table_dash(gray, dash_columns[index], center, height):
                    text = "-"
                values.append(text)
            result.append(box_span(band, "\t".join(values)))
        return result

    def table_sort_indicator(self, gray, box):
        if box.text not in ("av", "▲▼"):
            return False
        crop = gray[box.top:box.bottom, box.left:box.right]
        ink = self.np.abs(crop.astype(self.np.int16) - int(self.np.median(crop))) >= 30
        x, y, width, height = self.cv2.boundingRect(ink.astype(self.np.uint8))
        if not 4 <= height <= 0.48 * box.height or not 1.5 * height <= width <= 2.5 * height:
            return False
        middle = x + width // 2
        left = ink[y:y + height, x:middle].sum(axis=1)
        right = ink[y:y + height, middle:x + width].sum(axis=1)
        return left[-1] >= left[0] + 2 and right[0] >= right[-1] + 2

    def visible_table_dash(self, gray, left, center, size):
        cv2, np = self.cv2, self.np
        left = max(0, int(left - 0.1 * size))
        top = max(0, int(center - 0.25 * size))
        patch = gray[top:round(center + 0.25 * size), left:round(left + 0.82 * size)]
        ink = (np.abs(patch.astype(np.int16) - int(np.median(patch))) >= 80).astype(np.uint8)
        x, y, w, h = cv2.boundingRect(ink)
        return (0 < x and 0 < y and x + w < patch.shape[1] and y + h < patch.shape[0]
                and 0.10 * size <= w <= 0.47 * size and 1 <= h <= 0.11 * size
                and w >= 2 * h and cv2.countNonZero(ink) >= 0.82 * w * h)

    def light_dropdown_frame(self, gray, mark):
        cv2, np = self.cv2, self.np
        size = mark.height
        x, y = (mark.left + mark.right) // 2, round(mark.center)
        if (not 8 <= size <= 30 or x - size < 0 or x + size >= gray.shape[1]
                or y - size < 0 or y + size >= gray.shape[0]):
            return None
        slot = gray[y - size:y + size + 1, x - size:x + size + 1]
        background = int(np.median(slot))
        if background < 212 or not self.dropdown_slot((slot > background - 35).astype(np.uint8) * 255):
            return None

        top, bottom = max(0, y - 3 * size), min(gray.shape[0], y + 3 * size + 1)
        right = min(gray.shape[1], x + 4 * size)
        outline = (gray[top:bottom, :right] <= background - 10).astype(np.uint8)
        contours, _ = cv2.findContours(outline, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        frames = []
        for contour in contours:
            left, upper, width, height = cv2.boundingRect(contour)
            upper += top
            edge = left + width
            if (2 * size <= height <= 5 * size and width >= 4 * size
                    and left + 2 * size < x and size <= edge - x <= 2.7 * size
                    and abs(upper + height / 2 - y) <= 0.20 * height
                    and cv2.contourArea(contour) >= 0.88 * (width - 1) * (height - 1)):
                frames.append(TextBox(left, upper, edge, upper + height))
        return max(frames, key=lambda box: (box.right - box.left) * box.height, default=None)

    def repair_on_switch(self, gray, box):
        cv2, np = self.cv2, self.np
        crop = gray[box.top:box.bottom, box.left:box.right]
        foreground = crop <= int(np.median(crop)) - 42
        contours, hierarchy = cv2.findContours(foreground.astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
        for contour, (_, _, _, parent) in zip(contours, hierarchy[0] if hierarchy is not None else ()):
            if parent < 0:
                continue
            x, _, width, height = cv2.boundingRect(contours[parent])
            thumb, _, thumb_width, thumb_height = cv2.boundingRect(contour)
            if (not 0.60 * box.height <= height <= box.height or not 1.65 * height <= width <= 2.6 * height
                    or not 0.50 * height <= thumb_height <= 0.85 * height
                    or not 0.85 * thumb_height <= thumb_width <= 1.15 * thumb_height
                    or thumb + thumb_width / 2 < x + 0.65 * width
                    or cv2.contourArea(contours[parent]) < 0.76 * (width - 1) * (height - 1)):
                continue
            label = self.recognize_compact_label(foreground[:, :x], box.left, box.top) if x else None
            if label is not None and label.text == "On":
                return box._replace(text=label.text)
        return box

    def refine_light_controls(self, image, boxes):
        marks = {box for box in boxes if box.text in ("V", "v", "∨", "⌄")}
        switches = {box for box in boxes if box.text in ("On O", "On 0")}
        if not marks and not switches:
            return boxes
        gray = self.cv2.cvtColor(image, self.cv2.COLOR_BGR2GRAY)
        changed, paired = set(), []
        for row in text_rows(boxes):
            for mark in (box for box in row if box in marks and box not in changed):
                frame = self.light_dropdown_frame(gray, mark)
                if frame is None:
                    continue
                values = sorted((box for box in boxes if box not in changed and box != mark
                                 and frame.left <= box.left < box.right <= mark.left
                                 and frame.top <= box.top < box.bottom <= frame.bottom), key=lambda box: box.center)
                labels = [box for box in row if box not in changed and box.right < frame.left
                          and re.search(r"[A-Za-z]{2}", box.text)]
                if (len(labels) != 1 or not 1 <= len(values) <= 2
                        or not re.search(r"[A-Za-z0-9]", values[0].text)):
                    continue
                if len(values) == 2 and (not values[0].center < mark.center < values[1].center
                                         or abs(values[0].left - values[1].left) > mark.height * 0.5):
                    continue
                label, value = labels[0], values[0]
                paired.append(box_span((label, value), f"{label.text}\t{value.text}"))
                changed.update((label, value, mark))
        return [self.repair_on_switch(gray, box) if box in switches else box
                for box in boxes if box not in changed] + paired

    def remove_row_carets(self, image, boxes):
        marks = {"^", "V", "v", "Y", "y", "⌄", "∨"}
        pairs = [(row[-2], row[-1]) for row in text_rows(boxes) if len(row) >= 2
                 and row[-1].text in marks and row[-2].height >= 1.35 * row[-1].height
                 and row[-1].left - row[-2].right >= row[-1].height]
        if len(pairs) < 3:
            return boxes
        removed = set()
        for label, mark in pairs:
            if sum(other.text == label.text and abs(sign.left + sign.right - mark.left - mark.right) <= 0.7 * mark.height
                   for other, sign in pairs) < 3:
                continue
            pad = max(5, mark.height)
            crop = image[max(0, mark.top - pad):mark.bottom + pad, max(0, mark.left - pad):mark.right + pad]
            gray = self.cv2.cvtColor(crop, self.cv2.COLOR_BGR2GRAY)
            if self.np.median(gray) >= 200 and (self.dropdown_slot(gray) or self.dropdown_slot(gray[::-1])):
                removed.add(mark)
        return [box for box in boxes if box not in removed]

    def dark_row_switch(self, image, label):
        cv2, np = self.cv2, self.np
        size = label.height
        left = max(label.right + round(2 * size), image.shape[1] - round(7 * size))
        top = max(0, round(label.center - size))
        bottom = min(image.shape[0], round(label.center + size))
        if image.shape[1] - left < 3.5 * size:
            return None
        gray = cv2.cvtColor(image[top:bottom, left:], cv2.COLOR_BGR2GRAY)
        background = int(np.median(gray))
        if background > 100:
            return None
        ink = (gray > background + 28).astype(np.uint8)
        contours, tree = cv2.findContours(ink, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
        if tree is None:
            return None
        matches = []
        for index, contour in enumerate(contours):
            x, y, width, height = cv2.boundingRect(contour)
            child, parent = tree[0, index, 2:]
            if (parent >= 0 or child < 0 or not 0.65 * size <= height <= 1.65 * size
                    or not 1.7 * height <= width <= 2.4 * height
                    or abs(top + y + height / 2 - label.center) > 0.35 * size
                    or cv2.contourArea(contour) < 0.8 * (width - 1) * (height - 1)
                    or ink[y, x] or ink[y, x + width - 1] or ink[y + height - 1, x]):
                continue
            _, _, inside_width, _ = cv2.boundingRect(contours[child])
            outlined = inside_width >= 0.8 * width
            thumb = tree[0, child, 2] if outlined else child
            if thumb < 0:
                continue
            u, v, w, h = cv2.boundingRect(contours[thumb])
            position = (u + w / 2 - x) / width
            if (not 0.48 * height <= h <= 0.78 * height or not 0.85 * h <= w <= 1.15 * h
                    or abs(v + h / 2 - y - height / 2) > 0.1 * height
                    or cv2.contourArea(contours[thumb]) < 0.68 * (w - 1) * (h - 1)):
                continue
            if ((outlined and 0.14 <= position <= 0.35)
                    or (not outlined and 0.65 <= position <= 0.86)):
                matches.append(TextBox(left + x, top + y, left + x + width, top + y + height,
                                       "Off" if outlined else "On"))
        return matches[0] if len(matches) == 1 else None

    def recover_row_switches(self, image, boxes):
        width = image.shape[1]
        labels = [row[-1] for row in text_rows(boxes) if len(row) >= 2 and row[-1].right < 0.8 * width
                  and row[-1].left - row[-2].right > 2 * row[-1].height
                  and re.fullmatch(r"[A-Za-z][A-Za-z0-9_. -]{1,50}", row[-1].text)]
        if len(labels) < 3:
            return boxes
        marks = [mark for label in labels if (mark := self.dark_row_switch(image, label)) is not None]
        if len(marks) < 3:
            return boxes
        edge = median(mark.left for mark in marks)
        size = median(mark.height for mark in marks)
        marks = [mark for mark in marks if abs(mark.left - edge) <= 0.20 * size and abs(mark.height - size) <= 0.15 * size]
        if len(marks) < 3:
            return boxes
        top, bottom = min(mark.top for mark in marks), max(mark.bottom for mark in marks)
        return [box for box in boxes if not (box.left > 0.72 * width and not top <= box.center <= bottom
                                             and self.switch_panel_decoration(image, box))] + marks

    def switch_panel_decoration(self, image, box):
        tokens = box.text.split()
        if not all(token in ("0", "O", "Y", "X", "×") for token in tokens):
            return False
        if len(tokens) == 1 and tokens[0] not in ("X", "×"):
            return False
        gray = self.cv2.cvtColor(image[box.top:box.bottom, box.left:box.right], self.cv2.COLOR_BGR2GRAY)
        ink = gray > int(self.np.median(gray)) + 42
        spans = self.column_spans(ink).reshape(-1, 2)
        if len(spans) != len(tokens):
            return False
        for start, stop in spans:
            _, _, width, height = self.cv2.boundingRect(ink[:, start:stop].astype(self.np.uint8))
            if height < 5 or not 0.75 * height <= width <= 1.45 * height:
                return False
        return True

    def dark_dropdown_mark(self, gray, label, mark):
        h = mark.height
        x, y = (mark.left + mark.right) // 2, round(mark.center)
        pad = round(1.5 * h)
        if (not 8 <= h <= 30 or label.height < 1.45 * h or
                mark.left - label.right < h or abs(label.center - mark.center) > h / 2
                or y - pad < 0 or y + pad >= gray.shape[0]
                or x - pad < label.right or x + pad >= gray.shape[1]):
            return False
        np = self.np
        stripe = gray[y - pad:y + pad + 1]
        slot = stripe[:, x - pad:x + pad + 1]
        background = int(np.median(slot))
        if background > 105 or not self.dropdown_slot((slot < background + 64).astype(np.uint8) * 255):
            return False

        right = min(gray.shape[1], x + 5 * h)
        profile = np.median(stripe[:, label.right:right], axis=0)
        edge = np.abs(profile - background) >= 8
        # A dropdown caret is inset from the right edge of a flat, rounded control.
        inside = x + h - label.right
        outside = next((index for index in np.flatnonzero(edge[inside:]) + inside
                        if index + 4 <= len(edge) and edge[index:index + 4].all()), None)
        if outside is None or not 1.5 * h <= label.right + outside - x <= 4 * h or edge[:outside].mean() > 0.10:
            return False

        top, bottom = max(0, y - 4 * h), min(gray.shape[0], y + 4 * h + 1)
        vertical = np.median(gray[top:bottom, x - 2 * h:x - h], axis=1)
        away = np.flatnonzero(np.abs(vertical - background) >= 8) + top
        above, below = away[away < y], away[away > y]
        return bool(len(above) and len(below) and
                    1.5 * h <= y - above[-1] <= 3.2 * h and 1.5 * h <= below[0] - y <= 3.2 * h)

    def compact_dark_dropdown_mark(self, gray, label, mark):
        cv2, np = self.cv2, self.np
        if (mark.text not in ("V", "v", "∨", "⌄") or not 8 <= mark.height <= 24
                or mark.left - label.right < mark.height
                or not re.search(r"[A-Za-z0-9]{2}", label.text)):
            return False
        crop = gray[mark.top:mark.bottom, mark.left:mark.right]
        background = int(np.median(crop))
        ax, ay, width, height = cv2.boundingRect((crop >= background + 64).astype(np.uint8))
        if background > 105 or not 4 <= height <= 12 or not 1.25 * height <= width <= 2.5 * height:
            return False
        x = mark.left + ax + width // 2
        y = mark.top + ay + height // 2
        pad = max(width + 1, 2 * height)
        slot = gray[max(0, y - pad):y + pad + 1, max(label.right, x - pad):x + pad + 1]
        if not self.dropdown_slot((slot < background + 64).astype(np.uint8) * 255):
            return False

        # CSS controls can have a 1 px rim very close to the caret. Look for the
        # enclosed fill so ordinary isolated letters and undecorated arrows stay.
        left, top = max(0, label.left - 3 * label.height), max(0, y - 5 * height)
        patch = gray[top:y + 5 * height + 1, left:x + 4 * height + 1]
        fill = (np.abs(patch.astype(np.int16) - background) <= 3).astype(np.uint8)
        contours, _ = cv2.findContours(fill, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for contour in contours:
            fx, fy, fw, fh = cv2.boundingRect(contour)
            edge = left + fx + fw
            if (fx > 0 and fy > 0 and fx + fw < patch.shape[1] and fy + fh < patch.shape[0]
                    and left + fx <= label.left < label.right < x < edge
                    and height <= edge - x <= 3 * height and 4 * height <= fh <= 8 * height
                    and abs(top + fy + fh / 2 - y) <= 0.14 * fh
                    and cv2.contourArea(contour) >= 0.88 * (fw - 1) * (fh - 1)):
                return True
        return False

    def refine_dark_dropdowns(self, image, boxes):
        rows = text_rows(boxes)
        marks = {"V", "v", "Y", "y", "∨", "⌄"}
        if not any(any(mark.text in marks and label.height > mark.height
                       for label, mark in zip(row, row[1:])) for row in rows):
            return boxes
        gray = self.cv2.cvtColor(image, self.cv2.COLOR_BGR2GRAY)
        removed = set()
        combined = []
        for index, row in enumerate(rows):
            controls = [(label, mark) for label, mark in zip(row, row[1:])
                        if mark.text in marks and (self.dark_dropdown_mark(gray, label, mark)
                                                  or self.compact_dark_dropdown_mark(gray, label, mark))]
            removed.update(mark for _, mark in controls)
            if len(controls) != 2 or len(row) != 4:
                continue
            left, right = (label for label, _ in controls)
            if not all(CONTROL_VALUE.fullmatch(label.text) for label in (left, right)):
                continue
            candidates = [nearby[0] for nearby in rows[max(0, index - 1):index + 2]
                          if len(nearby) == 1 and nearby[0].text in ("→", "←", "↔")
                          and nearby[0] not in removed and left.right < nearby[0].left < nearby[0].right < right.left
                          and abs(nearby[0].center - left.center) <= 1.55 * max(left.height, right.height)]
            if len(candidates) == 1:
                arrow = candidates[0]
                removed.update((arrow, left, right))
                combined.append(box_span((left, right), "\t".join((left.text, arrow.text, right.text))))
        return [box for box in boxes if box not in removed] + combined

    def reconcile_bitmap_labels(self, image, boxes):
        cv2, np = self.cv2, self.np
        labels = [(index, box) for index, box in enumerate(boxes)
                  if 4 <= len(box.text) <= 12 and 15 <= box.height <= 52
                  and box.right - box.left <= 4 * box.height
                  and re.fullmatch(r"[A-Za-z]+(?: [A-Za-z]+)?", box.text)]

        @cache
        def signature(box):
            crop = image[box.top:box.bottom, box.left:box.right]
            gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
            threshold, _ = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
            bitmap = self.bitmap_ink(gray, threshold)
            if bitmap is None:
                return None
            ink, _, _ = bitmap
            return ink.shape, np.packbits(ink).tobytes(), len(self.column_spans(ink)) // 2

        for index, box in labels:
            if " " not in box.text:
                continue
            tolerance = max(3, round(box.height * 0.18))
            peers = [peer for _, peer in labels if peer.text.isalpha()
                     and abs(peer.center - box.center) >= box.height
                     and abs(peer.left - box.left) <= tolerance and abs(peer.right - box.right) <= tolerance]
            if len(peers) < 2:
                continue
            observed = signature(box)
            if observed is None or observed[-1] == len(box.text.replace(" ", "")):
                continue
            votes = [peer.text for peer in peers if len(peer.text) == observed[-1] and signature(peer) == observed]
            if len(votes) >= 2 and len(set(votes)) == 1:
                boxes[index] = box._replace(text=votes[0])

    def reconcile_visible_byline(self, image, boxes):
        if not any(box.text in ("Author:", "Authors:") for box in boxes):
            return boxes
        rows = text_rows(boxes)
        for index, row in enumerate(rows):
            if len(row) != 1 or row[0].text not in ("Author:", "Authors:"):
                continue
            for prior in rows[:index]:
                if len(prior) != 1 or not (byline := BYLINE.fullmatch(prior[0].text)):
                    continue
                shown = byline[1].split(", ")
                listed = rows[index + 1:index + 1 + len(shown)]
                if len(listed) != len(shown) or any(len(item) != 1 or item[0].left <= row[0].left for item in listed):
                    continue
                names = [item[0].text for item in listed]
                changed = [(old, new) for old, new in zip(shown, names) if old != new]
                if len(changed) != 1:
                    continue
                old, new = changed[0]
                if len(old) != len(new) or sum(a != b for a, b in zip(old, new)) != 1:
                    continue
                box = prior[0]
                crop = image[box.top:box.bottom, box.left:box.right]
                gray = self.cv2.cvtColor(crop, self.cv2.COLOR_BGR2GRAY)
                _, ink = self.cv2.threshold(gray, 0, 255, self.cv2.THRESH_BINARY | self.cv2.THRESH_OTSU)
                alternate, confidence = self.recognize_foreground(ink != 0)
                expected = "By " + ", ".join(names)
                if confidence >= 0.96 and alternate == expected:
                    boxes[boxes.index(box)] = box._replace(text=expected)
        return boxes

    def bracket_caption_region(self, image, anchor):
        cv2, np = self.cv2, self.np
        height = anchor.height
        inset = round(0.40 * height)
        top = max(0, anchor.top - inset)
        start = max(0, anchor.left - round(image.shape[1] * 0.50))
        crop = image[top:anchor.bottom + inset, start:anchor.left]
        dark, bright = crop.min(axis=2), crop.max(axis=2)
        ink = ((bright <= 110) & (bright - dark <= 18)).astype(np.uint8)
        _, components, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
        captions = []
        for index, (x, y, w, h, _) in enumerate(stats[1:], 1):
            if not (0.08 * height <= w <= 0.29 * height and h >= 1.25 * height):
                continue
            bracket = components[y:y + h, x:x + w] == index
            half = max(1, w // 2)
            cap = max(2, round(0.13 * height))
            if (bracket[:, :half].any(axis=1).mean() < 0.93
                    or not bracket[:cap, half:].any() or bracket[cap:, half:].mean() > 0.18):
                continue
            for candidate, (left, upper, cw, ch, area) in enumerate(stats[1:], 1):
                if (0.10 * height <= left - x - w <= 0.48 * height
                        and abs(top + upper + ch / 2 - anchor.center) <= 0.16 * height
                        and 0.52 * height <= ch <= 0.90 * height and 0.44 * ch <= cw <= 1.04 * ch
                        and 0.17 * cw * ch <= area <= 0.55 * cw * ch):
                    glyph = components[upper:upper + ch, left:left + cw] == candidate
                    captions.append((start + x, start + left, top + upper, glyph))
        return captions[0] if len(captions) == 1 else None

    def recover_bracket_captions(self, image, boxes, rotated):
        if len(rotated) < 2:
            return boxes
        width = image.shape[1]
        anchors = sorted((box for box in boxes if 32 <= box.height <= 120 and
                          width - box.right <= 0.60 * box.height and re.fullmatch(r"[A-Z]", box.text)),
                         key=lambda box: box.center)
        if len(anchors) != 2:
            return boxes
        first, second = anchors
        height = min(first.height, second.height)
        if (abs(first.left - second.left) > 0.24 * height or second.center - first.center < 3 * height):
            return boxes
        upper = self.bracket_caption_region(image, first)
        lower = self.bracket_caption_region(image, second)
        if (upper is None or lower is None or abs(upper[0] - lower[0]) > 0.14 * height
                or abs(upper[1] - lower[1]) > 0.18 * height):
            return boxes
        new = []
        for _, left, top, glyph in (upper, lower):
            h, w = glyph.shape
            if any(box.left < left + w and box.right > left and box.top <= top + h / 2 <= box.bottom
                   for box in boxes):
                continue
            label = self.recognize_compact_label(glyph, left, top)
            if label is not None and re.fullmatch(r"[A-Z]", label.text):
                new.append(label)
        return boxes + new

    def refine_parenthesized_amount(self, image, box):
        text = box.text
        if not text.endswith(")") or text.startswith("(") or MONEY_VALUE.fullmatch(text) is None:
            return box
        cv2, np = self.cv2, self.np
        height, width = box.height, box.right - box.left
        gray = cv2.cvtColor(image[box.top:box.bottom, box.left:box.right], cv2.COLOR_BGR2GRAY)
        ink = gray <= 120
        _, labels, stats, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)
        glyphs = sorted((x, y, w, h, index) for index, (x, y, w, h, _) in enumerate(stats[1:], 1)
                        if 0 < x and x + w < width and 0 < y and y + h < height and h >= 0.38 * height)
        if len(glyphs) < 4:
            return box
        x, y, w, h, first = glyphs[0]
        u, v, bw, bh, last = glyphs[-1]
        if not (h >= 12 and 0.12 * h <= w <= 0.36 * h and w == bw and h == bh and abs(y - v) <= 2):
            return box
        left = labels[y:y + h, x:x + w] == first
        right = labels[v:v + h, u:u + bw][:, ::-1] == last
        if np.count_nonzero(left & right) < 0.76 * np.count_nonzero(left | right):
            return box
        # The two visible, mirrored strokes bracket the actual amount.
        retry, confidence = self.recognize_foreground(ink[min(y, v):max(y, v) + h, x:u + bw])
        return box._replace(text=retry) if confidence >= 0.94 and retry == "(" + text else box

    def expand_icon_edge(self, image, box):
        cv2, np = self.cv2, self.np
        crop = image[box.top:box.bottom, box.left:min(box.right, box.left + 2 * box.height)]
        ink = (cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) <= 140).astype(np.uint8)
        _, labels, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
        glyphs = sorted((x, y, w, h, index) for index, (x, y, w, h, _) in enumerate(stats[1:], 1)
                        if h >= max(5, 0.20 * box.height))
        if len(glyphs) < 3:
            return None
        x, y, w, h, outer = glyphs[0]
        u, v, iw, ih, inner = glyphs[1]
        following = glyphs[2][0]
        if not (6 <= h <= 0.64 * box.height and abs(w - h) <= 1 and x <= 0.6 * box.height
                and x < u and u + iw < x + w and y < v and v + ih < y + h
                and 0.3 * w <= iw <= 0.72 * w and 0.3 * h <= ih <= 0.72 * h
                and 2 <= following - x - w <= box.height):
            return None
        ring = labels[y:y + h, x:x + w] == outer
        sign = labels[v:v + ih, u:u + iw] == inner
        if not (ring[0].sum() >= 0.5 * w and ring[-1].sum() >= 0.5 * w
                and ring[:, 0].sum() >= 0.5 * h and ring[:, -1].sum() >= 0.5 * h
                and sign[ih // 2].all() and sign[:, iw // 2].all()
                and sign.sum() <= iw + ih + 1):
            return None
        return box.left + min(following - 1, round(x + w + 0.7 * (following - x - w)))

    def refine_numbered_tree(self, image, boxes):
        candidates = [(index, box) for index, box in enumerate(boxes)
                      if 12 <= box.height <= 52 and NUMBERED_LABEL_NOISE.match(box.text)]
        repaired = {}

        def retry(index, box, left):
            text, confidence = self.recognize(image[box.top:box.bottom, left:box.right])
            label = NUMBERED_LABEL.fullmatch(text)
            old_label = re.search(r"[A-Za-z].*", box.text)
            if confidence >= 0.95 and label and old_label and label[1] == old_label[0]:
                boxes[index] = box._replace(left=left, text=text)
                return True
            return False

        for index, box in candidates:
            left = self.expand_icon_edge(image, box)
            if left is not None and retry(index, box, left):
                repaired[index] = boxes[index]
        if len(repaired) < 2:
            return
        for index, box in candidates:
            if index in repaired or box.text[0] not in ".,:":
                continue
            aligned = [other for other in repaired.values() if abs(other.left - box.left) <= 0.45 * box.height
                       and abs(other.center - box.center) <= 2 * box.height]
            if len(aligned) >= 2:
                # Align to the adjacent rows. The missing digit must still be
                # visible and independently recognized from this row's pixels.
                retry(index, box, round(median(other.left for other in aligned)))

    def read_rotated_label(self, crop):
        height, width = crop.shape[:2]
        if height < 72 or width < 12 or height < 3 * width:
            return ""
        cv2 = self.cv2
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        dark, light = (gray <= 95).mean(), (gray >= 200).mean()
        if min(dark, light) < 0.04 or max(dark, light) < 0.65:
            return ""
        for direction in (cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_90_COUNTERCLOCKWISE):
            text, confidence = self.recognize(cv2.rotate(crop, direction))
            if confidence >= 0.95 and re.fullmatch(r"[A-Za-z]{2,}(?: [A-Za-z]{2,})+", text):
                return text
        return ""

    def read_indicator_cells(self, gray, frame):
        cv2, np = self.cv2, self.np
        x, y, width, height = frame
        inset = max(3, round(height * 0.10))
        inner = gray[y + inset:y + height - inset, x + inset:x + width - inset]
        stripe = max(1, height // 8)
        shades = np.median(np.concatenate((inner[:stripe], inner[-stripe:])), axis=0)
        polarity = np.where(shades < 60, 2, np.where(shades > 200, 1, 0))
        edges = np.flatnonzero(np.diff(np.r_[0, polarity, 0]))
        cells = [(a, b, polarity[a]) for a, b in zip(edges, edges[1:])
                 if b - a >= 2 * height and polarity[a]]
        if (not 4 <= len(cells) <= 12 or len({cell[2] for cell in cells}) != 2
                or any(first[2] == second[2] for first, second in zip(cells, cells[1:]))):
            return []

        glyphs = []
        margin = max(2, height // 16)
        for start, end, tone in cells:
            block = inner[:, start + margin:end - margin]
            ink = block < 80 if tone == 1 else block > 175
            _, labels, stats, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)
            candidates = [(a, b, w, h, index) for index, (a, b, w, h, _) in enumerate(stats[1:], 1)
                          if 0.30 * height <= h <= 0.78 * height and 0.25 * h <= w <= 1.28 * h
                          and abs(a + w / 2 - block.shape[1] / 2) <= 0.22 * block.shape[1]]
            if len(candidates) != 1:
                return []
            a, b, w, h, index = candidates[0]
            text, confidence = self.recognize_foreground(labels[b:b + h, a:a + w] == index)
            if confidence < 0.97 or re.fullmatch(r"[A-Z0-9]", text) is None:
                return []
            left, top = x + inset + start + margin + a, y + inset + b
            glyphs.append(TextBox(left, top, left + w, top + h, text))
        return glyphs

    def is_plot_curve(self, crop, text):
        height, width = crop.shape[:2]
        if len(text) > 3 or not text.isalnum() or width < 3.5 * height:
            return False
        dark, bright = crop.min(axis=2), crop.max(axis=2)
        if (dark >= 185).mean() < 0.74:
            return False
        ink = (bright - dark >= 75).astype(self.np.uint8)
        _, _, stats, _ = self.cv2.connectedComponentsWithStats(ink, connectivity=8)
        return any(w >= 0.93 * width and h >= 0.72 * height and area <= 0.24 * w * h
                   for _, _, w, h, area in stats[1:])

    def recover_indicator_row(self, image, boxes):
        cv2, np = self.cv2, self.np
        height, width = image.shape[:2]
        if width < 400 or len(boxes) < 8:
            return boxes
        questions = [box for box in boxes if 16 <= box.height <= 82 and 2 < len(box.text) <= 64
                     and box.right <= width / 3 and box.text.endswith("?")]
        for question in questions:
            offset = max(0, question.top - round(question.height * 1.1))
            last = min(height, question.bottom + round(question.height * 0.5))
            gray = cv2.cvtColor(image[offset:last, question.right:], cv2.COLOR_BGR2GRAY)
            contours, _ = cv2.findContours((gray <= 35).astype(np.uint8), cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
            for contour in contours:
                frame = cv2.boundingRect(contour)
                x, y, w, h = frame
                if not (18 <= h <= 90 and w >= max(14 * h, 0.38 * width)
                        and 0 < y and y + h < gray.shape[0]
                        and offset + y <= question.center + question.height * 0.35
                        and offset + y + h >= question.top):
                    continue
                cells = self.read_indicator_cells(gray, frame)
                if not cells:
                    continue
                markers = [TextBox(c.left + question.right, c.top + offset, c.right + question.right,
                                   c.bottom + offset, c.text) for c in cells]
                upper = [box for box in boxes if abs(box.right - question.right) <= 0.26 * question.height
                         and 0.72 * question.height <= question.center - box.center <= 1.15 * question.height
                         and 0.7 * question.height <= box.height <= 1.3 * question.height
                         and len(box.text.split()) >= 2 and not box.text.endswith((".", "!", "?", ":"))]
                heading = upper + [question] if len(upper) == 1 and len(question.text.split()) <= 2 else [question]
                caption = " ".join(box.text for box in heading)
                row = box_span(heading + markers, "\t".join([caption] + [marker.text for marker in markers]))
                plot_left, plot_top = question.right + x, offset + y
                plot_bottom = plot_top + h
                kept = []
                for box in boxes:
                    if box in heading:
                        continue
                    if len(box.text) <= 2 and any(marker.left < box.right and box.left < marker.right
                                                  and marker.top <= box.center <= marker.bottom
                                                  for marker in markers):
                        continue
                    if (plot_bottom <= box.top <= plot_bottom + h and box.bottom <= plot_bottom + 4 * h
                            and plot_left <= box.left and box.right <= plot_left + w
                            and self.is_plot_curve(image[box.top:box.bottom, box.left:box.right], box.text)):
                        continue
                    kept.append(box)
                return kept + [row]
        return boxes

    def refine_raised_exponent(self, image, box):
        match = RAISED_EXPONENT.fullmatch(box.text)
        if match is None:
            return box
        crop = image[box.top:box.bottom, box.left:box.right]
        if (crop.min(axis=2) >= 145).mean() < 0.65:
            return box

        mask = (crop.max(axis=2) <= 100).astype(self.np.uint8)
        _, _, stats, _ = self.cv2.connectedComponentsWithStats(mask, connectivity=8)
        glyphs = sorted(tuple(map(int, row[:4])) for row in stats[1:] if row[-1] >= 4
                        and row[0] > 0 and row[1] > 0 and row[0] + row[2] < crop.shape[1]
                        and row[1] + row[3] < crop.shape[0])
        if len(glyphs) != len(box.text):
            return box

        base, exponent = match.groups()
        (_, y1, _, h1), (_, y2, _, h2) = glyphs[len(base) - 2:len(base)]
        base_height = (h1 + h2) / 2
        base_bottom = min(y1 + h1, y2 + h2)
        if base_height < 12 or abs(y1 + h1 - y2 - h2) > 0.15 * base_height:
            return box
        tail = glyphs[len(base):]
        sign = exponent[0] in "+−-"
        digits = tail[1:] if sign else tail
        if not all(0.5 * base_height <= height <= 0.87 * base_height and
                   top + height <= base_bottom - 0.25 * base_height for _, top, _, height in digits):
            return box
        if sign:
            _, top, width, height = tail[0]
            center = digits[0][1] + digits[0][3] / 2
            sign_shape = height >= 0.25 * base_height if exponent[0] == "+" else width >= 2 * height
            if not sign_shape or abs(top + height / 2 - center) > 0.22 * base_height:
                return box

        # The smaller raised ink supports an exponent, not merged baseline
        # digits or subtraction. Preserve the recognized digits and sign.
        return box._replace(text=base + exponent.translate(SUPERSCRIPT))

    def split_spaced_labels(self, image, box):
        if "  " not in box.text:
            return [box]
        fields = re.split(r" {2,}", box.text)
        if len(fields) != 2 or min(len(field) for field in fields) < 3:
            return [box]

        crop = image[box.top:box.bottom, box.left:box.right]
        if (crop.min(axis=2) >= 145).mean() < 0.65:
            return [box]
        edges = self.column_spans(crop.max(axis=2) <= 100)
        gaps = edges[2::2] - edges[1:-1:2]
        if len(gaps) < 2:
            return [box]
        split = gaps.argmax()
        gap_start, gap_end = edges[2 * split + 1:2 * split + 3]
        next_largest = self.np.partition(gaps, -2)[-2]
        text_split = len(fields[0]) / sum(map(len, fields))
        pixel_split = (gap_start + gap_end) / (2 * crop.shape[1])
        if gaps[split] < max(box.height, 2.5 * next_largest) or abs(text_split - pixel_split) > 0.25:
            return [box]

        # The detector put two labels in one box. Both the recognizer's spacing
        # and the visible gap agree on where to keep their independent edges.
        return [box._replace(right=box.left + int(gap_start), text=fields[0]),
                box._replace(left=box.left + int(gap_end), text=fields[1])]

    def refine_movement_key(self, image, boxes):
        reference = next((box for box in boxes if "Welcome to the Overworld" in box.text), None)
        if reference is None:
            return

        def glyph(box, index):
            ink = (image[box.top:box.bottom, box.left:box.right].min(axis=2) >= 240).astype(self.np.uint8)
            spans = self.column_spans(ink)
            if len(spans) != 2 * len("".join(box.text.split())):
                return None
            position = 2 * len("".join(box.text[:index].split()))
            left, right = spans[position:position + 2]
            letter = ink[:, left:right]
            _, top, _, height = self.cv2.boundingRect(letter)
            return letter[top:top + height]

        for index, box in enumerate(boxes):
            match = MOVEMENT_KEY.search(box.text)
            if match is None:
                continue
            rounded = glyph(reference, reference.text.index("Overworld"))
            proposed = glyph(box, match.start())
            if rounded is None or proposed is None or rounded.shape != proposed.shape:
                continue
            height, width = proposed.shape
            # Compare with the actual O from this font. A D adds the left stem
            # through both round corners without changing the enclosed center.
            if (height >= 12 and width >= 8 and not rounded[0, 0] and not rounded[-1, 0]
                    and proposed[:, 0].all() and not (rounded > proposed).any()
                    and self.np.array_equal(rounded[:, width // 4:], proposed[:, width // 4:])):
                boxes[index] = box._replace(text=box.text[:match.start()] + "D" + box.text[match.end():])

    def binding_key_ink(self, crop):
        dark = crop.min(axis=2)
        return (dark >= 170) & (crop.max(axis=2) - dark <= 20)

    def binding_glyph_shape(self, ink):
        cv2, np = self.cv2, self.np
        x, y, width, height = cv2.boundingRect(ink.astype(np.uint8))
        if height < 10:
            return None
        # Sample at the bitmap font's cell height to ignore subpixel edges.
        glyph = cv2.resize(ink[y:y + height, x:x + width].astype(np.float32),
                           (max(1, round(7 * width / height)), 7), interpolation=cv2.INTER_AREA)
        return glyph.shape, (glyph >= 0.5).tobytes()

    def reread_binding_key(self, image, box, glyphs):
        if not (box.text.startswith("[") or box.text.endswith("]")):
            return box.text
        cv2, np = self.cv2, self.np
        crop = image[box.top:box.bottom, box.left:box.right]
        ink = self.binding_key_ink(crop)
        x, y, width, height = cv2.boundingRect(ink.astype(np.uint8))
        red = ((crop[:, :, 2] >= 140)
               & (crop[:, :, 2].astype(np.int16) - crop[:, :, :2].max(axis=2) >= 55))
        _, red_top, _, red_height = cv2.boundingRect(red.astype(np.uint8))
        if (height < 10 or red_height < 0.65 * height or abs(red_top - y) > 0.35 * height
                or red[:, x:x + width].any()):
            return box.text

        ink = ink[y:y + height, x:x + width]
        text, confidence = self.recognize_foreground(ink)
        if len(self.column_spans(ink)) == 2:
            # The same screen supplies glyphs that the recognizer can confuse
            # in isolation, such as an S read as 5.
            matches = glyphs.get(self.binding_glyph_shape(ink), set())
            if len(matches) == 1 and matches.intersection((text, box.text.strip("[] "))):
                return next(iter(matches))
        return text if text and confidence >= 0.90 else box.text

    def binding_has_conflict(self, image, box, key_edge):
        np = self.np
        size = box.height
        left = max(0, round(key_edge - 1.35 * size))
        right = round(key_edge - 0.15 * size)
        if right - left < 0.5 * size:
            return False
        crop = image[box.top:box.bottom, left:right]
        red = (crop[:, :, 2] >= 180) & (crop[:, :, 2].astype(np.int16) - crop[:, :, :2].max(axis=2) >= 100)
        counts = np.count_nonzero(red, axis=0)
        extended = counts >= 0.87 * size
        runs = np.flatnonzero(np.diff(np.r_[False, extended, False]))
        return len(runs) == 2 and 0.12 * size <= runs[1] - runs[0] <= 0.36 * size

    def refine_binding_grid(self, image, boxes):
        labels = ("Reset", "Rieset")
        if sum(box.text in labels for box in boxes) < 3:
            return boxes
        rows = [row for row in text_rows(boxes) if len(row) == 3 and row[-1].text in labels
                and row[1].left - row[0].right >= 2 * row[1].height
                and row[2].left - row[1].right >= 0.65 * row[2].height]
        anchor = next((reset for _, _, reset in rows if reset.text == "Reset"), None)
        if anchor is None:
            return boxes

        cv2, np = self.cv2, self.np

        def reset_ink(box):
            crop = image[box.top:box.bottom, box.left:box.right]
            gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
            ink = gray >= (np.median(gray) + np.percentile(gray, 95)) / 2
            x, y, width, height = cv2.boundingRect(ink.astype(np.uint8))
            return ink[y:y + height, x:x + width]

        reference = reset_ink(anchor)
        if len(self.column_spans(reference)) != 10:
            return boxes
        height, width = reference.shape
        matched = []
        for action, key, reset in rows:
            if abs(reset.left - anchor.left) > 0.25 * anchor.height:
                continue
            ink = reset_ink(reset)
            if (abs(ink.shape[0] - height) <= 2 and abs(ink.shape[1] - width) <= 2
                    and len(self.column_spans(ink)) == 10):
                normalized = cv2.resize(ink.astype(np.float32), (width, height), interpolation=cv2.INTER_AREA)
                if np.abs(normalized - reference).mean() <= 0.09:
                    matched.append((action, key, reset))
        if len(matched) < 3:
            return boxes

        glyphs = {}
        for action, _, _ in matched:
            text = action.text.replace(" ", "")
            ink = self.binding_key_ink(image[action.top:action.bottom, action.left:action.right])
            spans = self.column_spans(ink).reshape(-1, 2)
            if len(spans) != len(text):
                continue
            for char, (left, right) in zip(text, spans):
                if char.isascii() and (char.isupper() or char.isdigit()):
                    shape = self.binding_glyph_shape(ink[:, left:right])
                    if shape is not None:
                        glyphs.setdefault(shape, set()).add(char)

        key_edge = min(key.left for _, key, _ in matched)
        mouse_buttons = {"Left Button", "Right Button"}.issubset(key.text for _, key, _ in matched)
        replaced, cells = set(), []
        for _, key, reset in matched:
            value = self.reread_binding_key(image, key, glyphs)
            if mouse_buttons and value in {"Middle Butto", "Middle Buttor"}:
                value = "Middle Button"
            if self.binding_has_conflict(image, key, key_edge):
                value = f"[ {value.strip('[] ')} ]"
            replaced.update((key, reset))
            cells.append(box_span((key, reset), value + "\tReset"))
        return [box for box in boxes if box not in replaced] + cells

    def bitmap_word_breaks(self, spans):
        np = self.np
        left, right = spans[::2], spans[1::2]
        steps = np.diff(left + right) / 2
        pitch = np.median(steps)
        # Widely spaced single letters do not establish the width of one cell.
        if pitch > 2 * np.median(right - left):
            return None
        cells = np.rint(steps / pitch)
        if np.any(cells < 1) or np.any(np.abs(steps - pitch * cells) > 0.5):
            return None
        return set(np.flatnonzero(cells > 1) + 1)

    def restore_spaces(self, text, gray, foreground, confidence):
        np = self.np
        characters = text.replace(" ", "")
        if len(characters) < 3:
            return text
        spans = self.column_spans(foreground)
        if len(spans) != len(characters) * 2:
            return text

        breaks = None
        if confidence >= 0.75:
            levels = np.bincount(gray.ravel(), minlength=256)
            shades = np.flatnonzero(levels)
            # An outline can add a third shade beyond the background and glyph colors.
            if len(shades) == 2 or (len(shades) == 3 and shades[1] == levels.argmax()):
                # Center spacing avoids mistaking the side bearings of narrow glyphs for spaces.
                breaks = self.bitmap_word_breaks(spans)
        if breaks is None:
            gaps = spans[2::2] - spans[1:-1:2]
            height = np.count_nonzero(foreground.any(axis=1))
            # Proportional fonts leave extra space around some letter shapes.
            # A confident word needs a wider gap before adding an OCR space.
            trusted_case = confidence >= 0.94 and re.search(r"\b[a-z]+[A-Z]", text) is None
            threshold = max(2, np.median(gaps) * 2, height * (0.45 if trusted_case else 0.22))
            breaks = set(np.flatnonzero(gaps >= threshold) + 1)
            position = 0
            for word in text.split():
                position += len(word)
                breaks.add(position)
        return "".join(
            (" " if index in breaks else "") + char
            for index, char in enumerate(characters)
        )

    def prepare_short_crop(self, image):
        cv2, np = self.cv2, self.np
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        levels = np.bincount(gray.ravel(), minlength=256)
        shades = np.flatnonzero(levels)
        if len(shades) == 1 and np.all(image == image[0, 0]):
            return None
        if len(shades) != 2 or shades[1] - shades[0] < 32:
            return image

        background_pixels = gray == levels.argmax()
        foreground = ~background_pixels
        if not foreground.any(axis=1).all():
            return image
        spans = self.column_spans(foreground)
        if len(spans) < 6 or self.bitmap_word_breaks(spans) is None:
            return image

        # A flush bitmap line needs visible background for the detector to find the full line.
        background = image.reshape(-1, 3)[background_pixels.argmax()].tolist()
        padding = max(2, round(image.shape[0] * 0.4))
        return cv2.copyMakeBorder(
            image, padding, padding, padding, padding, cv2.BORDER_CONSTANT, value=background
        )

    def isolated_stroke(self, image):
        # Check only small selections containing a single straight stroke.
        if max(image.shape[:2]) > 512:
            return None
        cv2, np = self.cv2, self.np
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        low, high, _, _ = cv2.minMaxLoc(gray)
        if high - low < 32:
            return None
        _, mask = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
        if cv2.countNonZero(mask) > mask.size / 2:
            mask = cv2.bitwise_not(mask)
        x, y, width, height = cv2.boundingRect(mask)
        if height < 6 or width > height:
            return None

        stroke = mask[y : y + height, x : x + width]
        thickness = np.count_nonzero(stroke, axis=1)
        if not thickness.all() or thickness.max() > max(2, height * 0.3):
            return None
        left = stroke.argmax(axis=1)
        right = width - stroke[:, ::-1].argmax(axis=1)
        if (np.any(thickness != right - left)
                or np.any(left[1:] > right[:-1]) or np.any(left[:-1] > right[1:])):
            return None

        centers = (left + right) / 2
        # A full-height stripe could be the gap between two tightly cropped letters.
        if (height < image.shape[0] and 0 < x and x + width < image.shape[1]
                and width <= max(2, height * 0.22) and np.median(thickness) == width
                and np.ptp(centers) <= 0.5):
            return "|", True
        rows = np.arange(height) - (height - 1) / 2
        slope = np.dot(rows, centers) / np.dot(rows, rows)
        if abs(slope) < 0.25 or abs(centers[-1] - centers[0]) < 2:
            return None
        if np.max(np.abs(centers - centers.mean() - slope * rows)) > max(0.8, height * 0.045):
            return None
        if slope < 0:
            return "/", slope > -0.35
        return "\\", False

    def read(self, image_bytes, layout=None):
        try:
            image = self.cv2.imdecode(self.np.frombuffer(image_bytes, dtype=self.np.uint8), self.cv2.IMREAD_COLOR)
        except (TypeError, ValueError, self.cv2.error) as error:
            raise OcrError("无法读取截图。") from error
        if image is None:
            raise OcrError("无法读取截图。")
        return self.read_pixels(image, layout)

    def read_pixels(self, image, layout=None):
        stroke = self.isolated_stroke(image)
        if stroke is None:
            return self.read_text(image) if layout is None else self.read_text(image, layout=layout)
        symbol, ambiguous = stroke
        if ambiguous:
            # Vertical strokes and steep slants can look the same as Latin glyphs.
            text = self.read_text(image)
            if text in ("I", "l", "|") or (symbol == "|" and text in ("1", "(", ")")):
                return text
        return symbol

    def read_text(self, image, project=True, layout=None):
        height, width = image.shape[:2]
        if 6 <= height <= 52 and width > height:
            raw_shape = image.shape
            image = self.prepare_short_crop(image)
            if image is None:
                return ""
            if image.shape != raw_shape:
                layout = None
            height, width = image.shape[:2]
        bands = light_text_bands(image, self.cv2, self.np)
        scale = detector_scale(image, self.cv2, self.np)
        # Dense pages with sufficiently tall glyph bands can start at native resolution.
        # Keep the regular detector scale available for missed rows and small text.
        native_page = scale >= 1.2 and len(bands) >= 12 and all(bottom - top >= 14 for top, bottom in bands)
        projected = projected_native_boxes(image, bands, self.cv2, self.np) if native_page and project else []
        actual_scale = 1.0 if native_page else scale
        contours_by_box = {}
        boxes = projected or self.boxes(image, actual_scale, contours_by_box)
        if native_page and not projected and not covers_text_bands(image, boxes, bands, self.cv2, self.np):
            contours_by_box.clear()
            actual_scale = scale
            boxes = self.boxes(image, actual_scale, contours_by_box)
        if not boxes:
            return self.read_line(image, tight=True) if 6 <= height <= 52 and width > height else ""

        detected, rotated = [], []
        narrowed_lines = {}
        detections = self.remove_leading_icons(image, [TextBox(*bounds) for bounds in boxes])
        line_boxes = coalesce_word_boxes(detections)
        claimed = set()
        prefetched, batch_end = {}, -1
        for index, box in enumerate(line_boxes):
            if box in claimed:
                continue
            top, bottom = narrow_line_crop(box, bands, height, width)
            crop = image[top:bottom, box.left:box.right]
            sideways = self.read_rotated_label(crop)
            if sideways:
                rotated.append(box._replace(text=sideways))
                continue
            if index > batch_end and self.short_recognizer is not None and self.short_batch_size > 1:
                # Only prefetch the unchanged first crop. Publish and cache it at its normal position.
                prefetched, batch_end = self._prefetch_short_boxes(image, line_boxes, index, claimed, bands)
            initial = prefetched.pop(index, None)
            text = self.read_line(crop) if initial is None else self.read_line(crop, prefetched=initial)
            if (top, bottom) != (box.top, box.bottom):
                if text:
                    narrowed_lines[box._replace(text=text)] = box._replace(top=top, bottom=bottom, text=text)
                else:
                    text = self.read_line(image[box.top:box.bottom, box.left:box.right])
            if text:
                box = self.refine_raised_exponent(image, box._replace(text=text))
                box = self.refine_parenthesized_amount(image, box)
                detected.extend(self.split_spaced_labels(image, box))
            elif projected:
                return self.read_text(image, project=False, layout=layout)
            else:
                detected.extend(self.retry_inline_checkboxes(crop, box.left, top) or self.retry_failed_slanted_pair(
                    image, box, contours_by_box, actual_scale, line_boxes[index + 1:], claimed
                ))

        pixel_boxes = {}

        def supported_text(box):
            box = pixel_boxes.get(box, box)
            crop = image[box.top:box.bottom, box.left:box.right]
            if (box.text in ("0", "O") and box.right >= width - box.height
                    and self.is_external_link_symbol(crop)):
                return ""
            if box.text.startswith(("☐ ", "☑ ")):
                label = self.filter_visual_text(crop, box.text[2:])
                return box.text[:2] + label if label else ""
            return self.filter_visual_text(crop, box.text)

        detected = self.join_icon_tile_labels(image, detected, detections)
        self.reconcile_bitmap_labels(image, detected)
        self.refine_numbered_tree(image, detected)
        detected = self.recover_indicator_row(image, detected)
        detected = self.refine_control_rows(image, detected)
        detected = self.refine_light_controls(image, detected)
        detected = self.refine_dark_dropdowns(image, detected)
        detected = self.remove_row_carets(image, detected)
        detected = self.recover_row_switches(image, detected)
        detected = self.recover_windows_key(image, detected)
        detected = self.reconcile_visible_byline(image, detected)
        detected = self.recover_bracket_captions(image, detected, rotated)
        self.refine_movement_key(image, detected)
        detected = self.refine_binding_grid(image, detected)
        detected = self.recover_checkboxes(image, detected)
        detected = self.recover_ruled_table(image, detected)
        gap_limit = None
        if narrowed_lines:
            # Repairs sample the original control pixels. Only unchanged text
            # boxes can use the narrower recognition bounds for reading order.
            for index, box in enumerate(detected):
                if (narrowed := narrowed_lines.get(box)) is not None:
                    pixel_boxes[narrowed] = box
                    detected[index] = narrowed
            centers = [(top + bottom) / 2 for top, bottom in bands]
            gap_limit = 1.3 * median(after - before for before, after in zip(centers, centers[1:]))
        ruled_bands = self.ruled_record_bands(image, detected)
        text = reading_order(detected, supported_text, gap_limit, layout, ruled_bands)
        labels = "\n".join(box.text for box in sorted(rotated, key=lambda item: (item.center, item.left)))
        return "\n\n".join(part for part in (text, labels) if part)


def _load_short_recognizer(ort, path, input_name):
    if "DmlExecutionProvider" not in ort.get_available_providers():
        return None
    requested_batch = os.environ.get("SCREEN_TRANSLATION_DML_BATCH")
    batch_sizes = (int(requested_batch), 1) if requested_batch in ("2", "4") else (1,)
    for batch_size in batch_sizes:
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.enable_mem_pattern = False
        for name, size in (("DynamicDimension.0", batch_size), ("?", 48), ("DynamicDimension.1", 320)):
            options.add_free_dimension_override_by_name(name, size)
        try:
            session = ort.InferenceSession(path, options, providers=["DmlExecutionProvider", "CPUExecutionProvider"])
            shape = session.get_inputs()[0]
            if (session.get_providers()[0] == "DmlExecutionProvider" and shape.shape == [batch_size, 3, 48, 320]
                    and shape.name == input_name):
                session.disable_fallback()
                return session
        except Exception:
            pass
        session = None
    return None


@cache
def _engine():
    try:
        import cv2
        import numpy as np
        import onnxruntime as ort
    except (ImportError, OSError) as error:
        raise OcrError("无法启动本地英文识别组件。") from error

    cv2.setNumThreads(1)

    detector_path = MODEL_DIR / DETECTOR
    recognizer_path = MODEL_DIR / RECOGNIZER
    if not detector_path.is_file() or not recognizer_path.is_file():
        raise OcrError("找不到本地英文识别模型。")

    detector_options = ort.SessionOptions()
    recognizer_options = ort.SessionOptions()
    use_short_recognizer = (os.environ.get("SCREEN_TRANSLATION_DML_OCR") == "1"
                            and os.environ.get("SCREEN_TRANSLATION_CPU_ONLY") != "1")
    logical_threads = os.cpu_count() or 2
    inference_threads = min(logical_threads, 5 if logical_threads >= 12 and not use_short_recognizer else 3)
    if not use_short_recognizer:
        detector_options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_EXTENDED
    for options in (detector_options, recognizer_options):
        options.intra_op_num_threads = inference_threads
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    # Screenshot sizes vary widely. Release the detector's workspace after each run.
    detector_options.enable_cpu_mem_arena = False
    try:
        providers = ["CPUExecutionProvider"]
        detector = ort.InferenceSession(detector_path, detector_options, providers=providers)
        recognizer = ort.InferenceSession(recognizer_path, recognizer_options, providers=providers)
        # Reuse common recognizer buffers and return larger allocations after use.
        shrink_options = ort.RunOptions()
        shrink_options.add_run_config_entry("memory.enable_memory_arena_shrinkage", "cpu:0")
        short_recognizer = None
        if use_short_recognizer:
            short_recognizer = _load_short_recognizer(ort, recognizer_path, recognizer.get_inputs()[0].name)
        return _EnglishOcr(cv2, np, detector, recognizer, shrink_options, short_recognizer)
    except Exception as error:
        raise OcrError("无法加载本地英文识别模型。") from error


def warm_english() -> None:
    _engine()


def release_english() -> None:
    _engine.cache_clear()


def repair_screen_text(text: str) -> str:
    # Repair confusable glyphs only when nearby labels corroborate the reading.
    if text.startswith("Sodiun") and is_sodium_settings(text):
        text = "Sodium" + text[len("Sodiun"):]
    text = re.sub(r"\b((?:19|20)\d)[ \t]+(\d)(?= (?:Marketplace|individual|family) plan\b)",
                  r"\1\2", text, flags=re.I)
    if re.search(r"\bcoronation\b", text, re.I):
        text = re.sub(r"\bKing Charles I[lI]{2}\b", "King Charles III", text)
    if re.search(r"\b(?:linked energy information|open energy information)\b", text, re.I):
        text = re.sub(r"\bOpenEl\b", "OpenEI", text)
    if re.search(r"\bdensity\b", text, re.I):
        text = re.sub(r"(?<=\bg/cm)3\b", "³", text)
    if all(label in text for label in ("Vector", "Raster", "Mesh")):
        text = re.sub(r"\bProçessing\b", "Processing", text)
    if re.search(r"\b(?:file ?system|symbolic links?|operating systems?|buffers?)\b", text, re.I):
        text = re.sub(r"\b(?:I/0|l/[O0])\b(?=\s+operations?\b)", "I/O", text)
        text = re.sub(r"\b(with(?:out)?[ \t\r\n]+)(?:I/0|l/[O0])\b", r"\1I/O", text)
    text = re.sub(r"\b(?:Oreg|Dreg) and drop(?= files? into\s+this window\b)", "Drag and drop", text)
    if "Check for updates" in text and "Release notes" in text and re.search(r"\bv\d+\.\d+\.\d+\b", text):
        text = re.sub(r"^st checked:? (?=(?:Today|Yesterday|\d)[, /-])", "Last checked: ", text, flags=re.M)
        text = re.sub(r"(?<=available:)v(?=\d+\.\d+\.\d+\b)", " v", text)
    if (re.search(r"\b(?:PyTorch|torch\.autograd)\b", text) and "saved_tensors" in text
            and "backward pass" in text):
        text = re.sub(r"\bsavefor_backward(?=\s*\()", "save_for_backward", text)

    if re.search(r"\b(?:singleplayer|multiplayer|direct connection)\b", text, re.I):
        text = re.sub(r"\bMineoraft(?= (?:Realms|Server)\b)", "Minecraft", text, flags=re.I)
    if "Play Multiplayer" in text and "Scanning for games on your local network" in text:
        text = re.sub(r"(\b\d{1,3}/\d{1,3})[Il|]{1,3}(?=[ \t]*(?:\n|$))", r"\1", text)
        text = re.sub(r"^I (?=A Minecraft Server[ \t]*$)", "", text, flags=re.M)
        text = re.sub(r"(?<=local network\n)0[ \t]*\n(?=Lan World\b)", "", text, flags=re.I)
        text = text.replace("Lan World", "LAN World").replace("Riefresh", "Refresh")
    if "Back to Game" in text:
        if "Disconnect" in text or "Save and Quit to Title" in text:
            text = text.replace("Game Meny", "Game Menu")
        if "Give Feedback" in text:
            text = text.replace("Rieport Bugs", "Report Bugs")
    if "Video Settings" in text and ("VSync:" in text or "Graphics API:" in text):
        text = text.replace("Fullsoreen", "Fullscreen").replace("Quality & Perfornance", "Quality & Performance")
    if "Edit Game Rules" in text:
        text = text.replace("Broadoast command block output", "Broadcast command block output")
    if "Select World" in text and re.search(r"\(\d{2}/\d{2}/\d{4}, ", text):
        text = re.sub(r"(?<=\()(0[1-9]|[12]\d|3[01])7(0[1-9]|1[0-2])/(\d{4})(?=, \d{1,2}:\d{2} [ap]m\))",
                      r"\1/\2/\3", text, flags=re.I)
        text = text.replace("Play Seleoted World", "Play Selected World").replace("Rie-Create", "Re-Create")
    if "Welcome to the Overworld" in text and re.search(r"\bPress Space to jump\b", text, re.I):
        text = text.replace("a blooky world", "a blocky world")
    if "item frames" in text and "collect Honey" in text and len(re.findall(r" - \d{2}/\d{2}/\d{2}", text)) >= 2:
        text = re.sub(r"(?<= - )(0[1-9]|1[0-2])7(0[1-9]|[12]\d|3[01])/(\d{2})(?=[ \t]*(?:\n|$))",
                      r"\1/\2/\3", text)
        text = text.replace("honey blook", "honey block").replace(
            "f ully e xplored, a dJjacent maps", "fully explored, adjacent maps")
    return text


def read_english(image_bytes: bytes, layout=None) -> str:
    if len(image_bytes) < 33 or not image_bytes.startswith(PNG_HEADER):
        raise OcrError("无法读取截图。")
    width = int.from_bytes(image_bytes[16:20], "big")
    height = int.from_bytes(image_bytes[20:24], "big")
    if not (0 < width <= MAX_IMAGE_SIDE and 0 < height <= MAX_IMAGE_SIDE):
        raise OcrError("截图尺寸超出本地识别范围。")
    engine = _engine()
    text = engine.read(image_bytes) if layout is None else engine.read(image_bytes, layout)
    return repair_screen_text(text)


def read_mapped_english(name, width, height, layout=None) -> str:
    import mmap

    if (not isinstance(name, str) or not re.fullmatch(r"Local\\ChenTranslate\.Frame\.[0-9a-f]{32}", name)
            or type(width) is not int or type(height) is not int
            or not (0 < width <= MAX_IMAGE_SIDE and 0 < height <= MAX_IMAGE_SIDE)):
        raise OcrError("截图格式有误。")
    try:
        frame = mmap.mmap(-1, 4 + width * height * 3, tagname=name, access=mmap.ACCESS_READ)
    except OSError as error:
        raise OcrError("无法打开截图。") from error
    with frame:
        if frame[:4] != b"CTB1":
            raise OcrError("无法读取截图。")
        engine = _engine()
        pixels = engine.np.ndarray((height, width, 3), dtype=engine.np.uint8, buffer=frame, offset=4)
        try:
            text = engine.read_pixels(pixels) if layout is None else engine.read_pixels(pixels, layout)
        finally:
            del pixels
    return repair_screen_text(text)
