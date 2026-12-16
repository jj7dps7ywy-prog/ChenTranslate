"""Plan conservative translation retries over exact ranges of a screenshot's text."""

import re
from collections import Counter
from collections.abc import Iterable, Sequence
from typing import NamedTuple


class Chunk(NamedTuple):
    start: int
    end: int
    heading: str | None = None


_WORD = re.compile(r"[A-Za-z]+(?:['’-][A-Za-z]+)*")
_HAN = re.compile(r"[\u3400-\u9fff]")
_PARAGRAPH = re.compile(r"(?:[ \t]*\r?\n){2,}[ \t]*")
_LINE = re.compile(r"[^\r\n]+")
_ROMAN = {value: index for index, value in enumerate("i ii iii iv v vi vii viii ix x".split(), 1)}
_ROW = re.compile(r"^[ \t]*(?P<label>\d{1,3}[.)]|\((?:\d{1,3}|i{1,3}|iv|v|vi{1,3}|ix|x)\)|[•▪◦]|[-*+])[ \t]+(?=\S)", re.I)
_SENTENCE = re.compile(r"""[.!?](?:[ \t]*\[\d{1,4}\])*[ \t\r\n]+(?=["“']?[A-Z])""")
_ABBREVIATION = re.compile(
    r"(?:(?<![A-Za-z])(?:[A-Za-z]\.){2,}|(?<![A-Za-z])[A-Z]\.|"
    r"\b(?i:mr|mrs|ms|dr|prof|rev|sr|jr|st|mt|no|fig|eq|vol|sec|ch|etc|vs|cf|approx|incl|dept|al)\.)$"
)
_DEPENDENT = re.compile(
    r'^[\s"“\'‘(]*(?:(?:and|or|but|nor|yet|so|if|unless|until|because|although|while|when|'
    r'whereas|which|who|whose|otherwise|however|instead|therefore|thus|then|it|they|thereof|'
    r'this|that|these|those)\b|only\s+(?:if|when|after|before)\b|'
    r'(?:after|before|except)\b|the\s+(?:former|latter|same|following)\b)', re.I,
)
_INCOMPLETE = re.compile(
    r"(?:[,;:/\\-]|\.{2,}|…|\b(?:a|an|the|to|of|for|with|without|or|and|if|unless|until))$", re.I
)
_LITERALS = re.compile(
    r'```[\s\S]*?(?:```|\Z)|`[^`]*(?:`|\Z)|(?:https?://|www\.)[^\s]+|'
    r'[A-Za-z0-9_.+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}|'
    r'"[^"]*"|“[^”]*”'
)
_BRACKETS = re.compile(r"[()\[\]{}]")
_CLOSE = {"(": ")", "[": "]", "{": "}"}
_HEADING_WORDS = re.compile(r"[A-Za-z][A-Za-z'’ -]*:?", re.ASCII)
_SMALL_WORDS = frozenset(("a", "an", "and", "at", "by", "for", "in", "of", "on", "or", "the", "to", "with"))
_RESTRICTED_HEADING = re.compile(r"\b(?:not|never|only|must|except|unless|can't|cannot)\b", re.I)
_COMMAND_HEADING = re.compile(r"^(?:open|close|reset|press|click|enable|disable|install|delete|try|select|use|keep)\b", re.I)
_REFERENCE = re.compile(r"^[^.!?\r\n]{0,60}\b(?:[Ii]ts|[Tt]heir|[Ii]t|[Tt]hem)\b")
_CLAUSE_BOUNDARY = re.compile(r"[.!?][ \t\r\n]+|[\r\n]+")
_CLAUSE_END = re.compile(r"[ \t]*(?:[.!?](?=[ \t\r\n]|$)|[\r\n]|$)")
_STEP_PREFIXES = {"then": "接着", "next": "然后"}


def verified_blocks(parts: Iterable[tuple[str, str]]) -> list[dict[str, str]]:
    """Keep checked translations and their exact source blocks in reading order."""
    return [{"source": source.strip(), "text": target.strip()} for source, target in parts
            if Counter(_HAN.findall(target)) - Counter(_HAN.findall(source))]


def has_prose_translation(source: str, target: str, protected: Iterable[Sequence]) -> bool:
    """Reject English echoes and severe undertranslation without requiring matching punctuation."""
    plain = []
    protected_han = Counter()
    cursor = 0
    for start, end, value in protected:
        plain.append(source[cursor:start])
        protected_han.update(_HAN.findall(value))
        cursor = end
    plain.append(source[cursor:])
    body = " ".join(plain)
    words = {word.casefold() for word in _WORD.findall(body)}
    added = Counter(_HAN.findall(target)) - protected_han - Counter(_HAN.findall(body))
    return not words or (bool(added) and sum(added.values()) * 4 >= len(words))


def _trim(source: str, start: int, end: int) -> tuple[int, int]:
    while start < end and source[start].isspace():
        start += 1
    while start < end and source[end - 1].isspace():
        end -= 1
    return start, end


def _overlaps(start: int, end: int, ranges: Sequence[tuple[int, int]]) -> bool:
    return any(start < hi and lo < end for lo, hi in ranges)


def _literal_ranges(source: str) -> list[tuple[int, int]]:
    literals = [match.span() for match in _LITERALS.finditer(source)]
    brackets = []
    openers = []
    for marker in _BRACKETS.finditer(source):
        if _overlaps(*marker.span(), literals):
            continue
        token = marker[0]
        if token in _CLOSE:
            openers.append((marker.start(), _CLOSE[token]))
        elif openers and openers[-1][1] == token:
            start, _ = openers.pop()
            if not openers:
                brackets.append((start, marker.end()))
    if openers:
        brackets.append((openers[0][0], len(source)))
    prefixes = [(line.start() + match.start("label"), line.start() + match.end())
                for line in _LINE.finditer(source) if (match := _ROW.match(line[0]))]
    return literals + brackets + prefixes


def _heading(line: str) -> str | None:
    if len(line) > 72 or not _HEADING_WORDS.fullmatch(line):
        return None
    words = _WORD.findall(line)
    if (not 1 <= len(words) <= 8 or _DEPENDENT.match(line) or _RESTRICTED_HEADING.search(line)
            or _COMMAND_HEADING.match(line)):
        return None
    title_case = len(words) >= 2 and all(word[0].isupper() or word in _SMALL_WORDS for word in words)
    if title_case or (line.endswith(":") and line[0].isupper()):
        return line
    return None


def _can_separate(left: str, right: str) -> bool:
    left = left.rstrip().rstrip("\"”'’)] ")
    if left.endswith(("..", "…")):
        return False
    left = left.rstrip(".!? ")
    return bool(_WORD.search(left) and _WORD.search(right) and not _INCOMPLETE.search(left)
                and not _DEPENDENT.match(right) and not _REFERENCE.match(right))


def _ordinal(marker: str) -> tuple[str, int | None]:
    body = marker.strip("().")
    if body.isdigit():
        return marker.replace(body, "#"), int(body)
    if marker.startswith("("):
        return "(i)", _ROMAN[body.lower()]
    return marker, None


def _list_rows(source: str, section: Chunk, guards: Sequence[tuple[int, int]]) -> list[Chunk]:
    rows = []
    markers = []
    indentation = None
    for line in _LINE.finditer(source, section.start, section.end):
        match = _ROW.match(line[0])
        if match is None:
            if not rows and line[0].strip():
                return []
            continue
        start = line.start() + match.end()
        line_offset = line.start()
        physical_start = max(source.rfind("\n", 0, line_offset), source.rfind("\r", 0, line_offset)) + 1
        indent = source[physical_start:line_offset + match.start("label")]
        if indentation is None:
            indentation = indent
        if indent != indentation or any(
            line.start() < hi and lo < start and not line.start() <= lo < hi <= start for lo, hi in guards
        ):
            return []
        markers.append(match["label"])
        rows.append((line.start(), start))
    if len(rows) < 2:
        return []
    shape, number = _ordinal(markers[0])
    if any(_ordinal(marker) != (shape, number + index if number is not None else None)
           for index, marker in enumerate(markers)):
        return []

    stops = [line_start for line_start, _ in rows[1:]] + [section.end]
    chunks = [Chunk(*_trim(source, start, end), section.heading) for (_, start), end in zip(rows, stops)]
    for index, chunk in enumerate(chunks):
        body = source[chunk.start:chunk.end]
        if not _WORD.search(body) or (index and not _can_separate(source[chunks[index - 1].start:chunks[index - 1].end], body)):
            return []
    return chunks


def _sections(source: str, start: int, end: int, guards: Sequence[tuple[int, int]]) -> list[Chunk]:
    regions = []
    cursor = start
    for gap in _PARAGRAPH.finditer(source, start, end):
        left, right = source[cursor:gap.start()], source[gap.end():end]
        if _ROW.match(left) and _ROW.match(right):
            continue
        if not _overlaps(gap.start(), gap.end(), guards) and _can_separate(left, right):
            regions.append(_trim(source, cursor, gap.start()))
            cursor = gap.end()
    regions.append(_trim(source, cursor, end))
    regions = [(left, right) for left, right in regions if left < right]

    chunks = []
    heading = None
    for index, (left, right) in enumerate(regions):
        first_line = _LINE.match(source, left, right)
        line_start, line_end = _trim(source, *first_line.span())
        title = _heading(source[line_start:line_end])
        body_start, _ = _trim(source, line_end, right)
        whole_heading = body_start == right and index + 1 < len(regions)
        separate_heading = body_start < right and not _DEPENDENT.match(source[body_start:right])
        if title and (whole_heading or separate_heading) and not _overlaps(line_end, body_start, guards):
            chunks.append(Chunk(line_start, line_end))
            heading = title
            if whole_heading:
                continue
            left = body_start
        section = Chunk(left, right, heading)
        chunks.extend(_list_rows(source, section, guards) or [section])
    return chunks


def _sentences(source: str, section: Chunk, guards: Sequence[tuple[int, int]], limit: int,
               *, balance: bool = False) -> list[Chunk]:
    start, end, heading = section
    cuts = []
    cursor = start
    for match in _SENTENCE.finditer(source, start, end):
        left, split = _trim(source, cursor, match.end())
        if (_overlaps(match.start(), match.start() + 1, guards) or _overlaps(split, match.end(), guards)
                or _ABBREVIATION.search(source[left:split]) or source[split - 2:split] == ".."
                or len(_WORD.findall(source[left:split])) < 2
                or not _can_separate(source[left:split], source[match.end():end])):
            continue
        cuts.append((split, match.end()))
        cursor = match.end()
    if len(_WORD.findall(source[cursor:end])) < 2 and cuts:
        cuts.pop()
    if balance and cuts:
        cuts = [min(cuts, key=lambda cut: abs(cut[0] + cut[1] - start - end))]
    elif len(cuts) >= limit:
        cuts = [cuts[round(index * len(cuts) / limit) - 1] for index in range(1, limit)]
    return [Chunk(left, right, heading)
            for left, right in zip([start, *(cut[1] for cut in cuts)], [*(cut[0] for cut in cuts), end])]


def split_source(
    source: str, protected: Iterable[Sequence] = (), *, max_chunks: int = 4,
    target_chars: int | None = None,
) -> tuple[Chunk, ...]:
    """Return two or more safe retry spans, or an empty plan if a split is uncertain."""
    start, end = _trim(source, 0, len(source))
    if max_chunks < 2 or not _WORD.search(source, start, end):
        return ()
    reserved = [(span[0], span[1]) for span in protected]
    guards = reserved + _literal_ranges(source)
    section = Chunk(start, end)
    chunks = _list_rows(source, section, guards) or _sections(source, start, end, guards)
    if target_chars is not None:
        # Spend the available splits on the biggest sections, keeping safe
        # paragraph and sentence boundaries even when the limit is soft.
        unsplittable = set()
        while len(chunks) < max_chunks:
            index, chunk = max(enumerate(chunks), key=lambda item: (
                item[1].end - item[1].start if item[1] not in unsplittable else 0))
            if chunk in unsplittable or chunk.end - chunk.start <= target_chars:
                break
            split = _sentences(source, chunk, guards, 2, balance=True)
            if len(split) == 2:
                chunks[index:index + 1] = split
            else:
                unsplittable.add(chunk)
    elif len(chunks) == 1:
        chunks = _sentences(source, chunks[0], guards, max_chunks)
    if not 2 <= len(chunks) <= max_chunks:
        return ()
    if any(not any(chunk.start <= lo < hi <= chunk.end for chunk in chunks) for lo, hi in reserved):
        return ()
    return tuple(chunks)


def split_at_known_clauses(source, spans):
    """Isolate complete, source-verified clauses without asking the decoder to rephrase them."""
    anchors = [0, *(match.end() for match in _CLAUSE_BOUNDARY.finditer(source))]
    fixed = []
    for left, right, target in spans:
        if source[left:right] == target or _CLAUSE_END.match(source, right) is None:
            continue
        start = max(position for position in anchors if position <= left)
        prefix = source[start:left].strip().lower()
        if prefix and prefix not in _STEP_PREFIXES:
            continue
        fixed.append((Chunk(start, right), _STEP_PREFIXES.get(prefix, "") + target))
    if not fixed or (len(fixed) == 1 and len(_WORD.findall(source[fixed[0][0].start:fixed[0][0].end])) < 9):
        return ()

    plan, cursor = [], 0
    for chunk, target in [*fixed, (Chunk(len(source), len(source)), None)]:
        if chunk.start < cursor:
            return ()
        left, right = _trim(source, cursor, chunk.start)
        while left < right and source[left] in ".!?。！？":
            left, right = _trim(source, left + 1, right)
        if _WORD.search(source, left, right):
            if _DEPENDENT.match(source[left:right]):
                return ()
            plan.append((Chunk(left, right), None))
        if target is not None:
            plan.append((chunk, target))
        cursor = chunk.end
    if len(plan) > 6 or any(not any(ch.start <= lo < hi <= ch.end for ch, _ in plan) for lo, hi, _ in spans):
        return ()
    return tuple(plan)


def stitch_translations(source: str, chunks: Sequence[Chunk], outputs: Sequence[str]) -> str:
    """Return a complete retry result, retaining every original label and gap left outside the spans."""
    if len(chunks) != len(outputs) or not chunks:
        raise ValueError("A structural retry requires one translation for each text span.")
    result = []
    cursor = 0
    for chunk, output in zip(chunks, outputs):
        if not cursor <= chunk.start < chunk.end <= len(source) or not output.strip():
            raise ValueError("Cannot stitch an empty or out-of-order retry result.")
        result.extend((source[cursor:chunk.start], output.strip()))
        cursor = chunk.end
    result.append(source[cursor:])
    return "".join(result)
