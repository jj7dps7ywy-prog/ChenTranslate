"""Preserve explicit OCR cells while translating independent labels in batches."""

import re
from collections import Counter
from itertools import islice
from typing import NamedTuple

from screen_symbols import is_console_command, is_verbatim_line, key_prompt, notation_matches, scaled_usd_matches, ui_label
from screen_terms import build_context, canonicalize_rendering_label, exact_translation, rendering_source, rendering_target
from source_technical_spans import technical_spans
from translate import PROTECTED_ENGLISH, english_paragraphs
from translation_structure import verified_blocks


_ENGLISH_WORD = re.compile(r"[A-Za-z]{2,}")
_OTHER_SCRIPT = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]+")
_CODE_FENCE = re.compile(r"```[\s\S]*?(?:```|\Z)")
_SOURCE_LINE = re.compile(r"[^\r\n]+")
_SHELL_COMMAND = re.compile(r"^[ \t]*\$ [A-Za-z_]")
_LINE_END = re.compile(r"\r\n|\n|\r")
_CHECKBOX = re.compile(r"^[ \t]*(?P<mark>[☐☑])[ \t]+(?=\S)", re.M)
_CONTROL_MARK = re.compile(r"[☐☑]")
_COMMA_WRAP = re.compile(r",[ \t]*(?:\r\n|\n|\r)[ \t]*(?=[a-z])")
_TAB = re.compile(r"\t+")
_FRAME = re.compile(r"[ \t]*(?:【(\d{1,2})】|\[(\d{1,2})\]|(\d{1,2})[.)、．])[ \t]*(\S.*)")
_FRAME_INSTRUCTIONS = (
    "每一行是独立的截图标签。按原顺序翻译所有行，保留每行开头的【编号】，只输出这些行。",
)
_MAX_BATCH = 8
_MAX_SHORT_CELL = 72
_MAX_INDIVIDUAL_RETRIES = 6
_MOD_CATALOG = re.compile(r"^mod settings(?:\.{2,3}|…)?$", re.I)
_TRACK_GROUP = re.compile(r"^(?:-\s*)?(?:C418|(?:[A-Za-z]+\s+){0,2}(?:music tracks|soundtrack))\s*\(\d{1,3}\)$", re.I)
_TITLE_CELL = re.compile(r"[A-Z0-9][A-Za-z0-9 ._()&+'’!-]{1,55}$")
_MOD_UPDATES = re.compile(r"mod updates:?", re.I)
_COMMAND_BLOCK_EDITOR = re.compile(r"^[ \t]*set console command for block[ \t]*\r?$", re.I | re.M)
_ALERT_QUERY_EDITOR = re.compile(r"\balert (?:rule|condition)\b", re.I)
_QUERY_SYNTAX = re.compile(
    r"(?m)^[ \t]*(?:[A-Za-z][A-Za-z ]{0,23}[ \t]*>[ \t]*)?"
    r"(?P<query>(?:(?:sum|avg|min|max|count|stddev)[ \t]+(?:by|without)[ \t]*\([^\r\n]+\)[ \t]*\("
    r"|(?:rate|irate|increase|histogram_quantile|[a-z]+_over_time)\([^\r\n]*"
    r"|[a-z_:][a-z0-9_:]*\{[^\r\n]*"
    r"|[a-z_][a-z0-9_]*[ \t]*(?:=|!=|=~|!~)[ \t]*\"[^\r\n]*))[ \t]*\r?$"
)
_ALERT_RULE_NAME = re.compile(
    r"(?mi)^[ \t]*name[ \t]*\r?\n[ \t]*(?P<name>[A-Za-z][A-Za-z0-9_.:-]{7,95})(?=[ \t]*\r?$)"
)
_PROCESS_TABLE_HEADER = re.compile(
    r"(?m)^[ \t]*PID[ \t]+USER[ \t]+PRI[ \t]+NI[ \t]+VIRT[ \t]+RES[ \t]+SHR"
    r"[ \t]+S[ \t]+CPU%[ \t]+MEM%[ \t]+TIME\+[ \t]+Command[ \t]*\r?$",
)
_PROCESS_RECORD = re.compile(r"^[ \t]*(?:[0-9]+[ \t]+)?[a-z_][a-z0-9_.-]*[ \t]+[-0-9]", re.I)
_PACKET_TABLE = re.compile(r"(?mi)^[ \t]*No\.[ \t]+Time[ \t]+Source[ \t]+Destination[ \t]+Protocol\b[^\r\n]{0,35}\r?$")
_PACKET_RECORD = re.compile(r"^[ \t]*[0-9]+[ \t]+[0-9]+\.[0-9]+[ \t]+[0-9a-fA-F:.]+[ \t]+[0-9a-fA-F:.]+\b")
_MOD_UPDATE_ACTION = re.compile(r"(?:Download|CurseForge|Modrinth|\[(?:CurseForge|Modrinth)\])", re.I)
_DOTTED_VERSION = r"v?\d+(?:\.\d+){1,3}(?:[-+][0-9A-Za-z]+(?:[.-][0-9A-Za-z]+)*)?"
_MOD_VERSION_PAIR = re.compile(rf"(?<!\S){_DOTTED_VERSION} *(?:->|→|>) *{_DOTTED_VERSION}$", re.I)
_STYLIZED_TITLE = re.compile(r"\b(?:[A-Za-z]+[0-9]|[A-Z][a-z]+[A-Z][A-Za-z]+)")
_CONTROL_VALUES = frozenset(("yes", "no", "on", "off", "reset", "enabled", "disabled", "default"))
_CREDIT_BYLINE = re.compile(r"^By +([^\t\r\n]+,[^\t\r\n]+) *\r?$", re.M)
_CREDIT_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_. '’-]{0,47}$")
_LICENSE_ID = re.compile(r"(?:MIT|ISC|Zlib|Unlicense|(?:Apache|GPL|LGPL|AGPL|MPL|CC0)-\d+\.\d+(?:-only|-or-later)?|BSD-[234]-Clause)$")


class _Part(NamedTuple):
    text: str
    direct: bool
    cell: bool = False
    direct_source: str | None = None


def literal_spans(text):
    """Find exact code, links, paths, notation and preexisting non-English script."""
    spans = [(match.start(), match.end(), match[0]) for match in _CODE_FENCE.finditer(text)]
    spans.extend((row.start(), row.end(), row[0]) for row in _SOURCE_LINE.finditer(text)
                 if is_console_command(row[0]) or _SHELL_COMMAND.match(row[0]))
    if table := _PROCESS_TABLE_HEADER.search(text):
        for row in _SOURCE_LINE.finditer(text, table.end()):
            if not _PROCESS_RECORD.match(row[0]):
                break
            spans.append((*row.span(), row[0]))
    if table := _PACKET_TABLE.search(text):
        for row in _SOURCE_LINE.finditer(text, table.end()):
            if not _PACKET_RECORD.match(row[0]):
                break
            spans.append((*row.span(), row[0]))
    if _ALERT_QUERY_EDITOR.search(text):
        spans.extend((*match.span("query"), match["query"]) for match in _QUERY_SYNTAX.finditer(text))
        spans.extend((*match.span("name"), match["name"]) for match in _ALERT_RULE_NAME.finditer(text)
                     if re.search(r"[a-z][A-Z]|[_.:-]", match["name"]))
    if _COMMAND_BLOCK_EDITOR.search(text):
        # The command-block editor lists raw identifiers directly below its input label.
        # Keep their positions so an identical word elsewhere can still be translated.
        entered = False
        for row in _SOURCE_LINE.finditer(text):
            if row[0].strip().casefold() == "console command":
                entered = True
            elif entered and re.fullmatch(r"[ \t]*/?[a-z][a-z0-9_:.\-]*(?:[ \t]+[a-z0-9_:.\-]+)*[ \t]*", row[0]):
                spans.append((row.start(), row.end(), row[0]))
            elif entered:
                break
    scaled = tuple(match.span() for match in scaled_usd_matches(text))
    for match in PROTECTED_ENGLISH.finditer(text):
        if any(match.group(kind) for kind in ("product", "mixed_case", "abbreviation")):
            continue
        if match.group("version") and any(start <= match.start() < match.end() <= end for start, end in scaled):
            continue
        literal = match[0]
        if match.group("url") or match.group("path"):
            literal = literal.rstrip(".,;:!?")
            while literal.endswith(")") and literal.count(")") > literal.count("("):
                literal = literal[:-1]
        if literal:
            spans.append((match.start(), match.start() + len(literal), literal))
    spans.extend((match.start(), match.end(), match[0]) for match in notation_matches(text))
    spans.extend((*match.span(), match[0]) for match in _CONTROL_MARK.finditer(text))
    spans.extend((match.start(), match.end(), match[0]) for match in _OTHER_SCRIPT.finditer(text))
    result = []
    for start, end, value in sorted(spans, key=lambda span: (span[0], -span[1])):
        if not result or start >= result[-1][1]:
            result.append((start, end, value))
    return result


def _boundaries(pattern, text, literal):
    return [match for match in pattern.finditer(text)
            if not any(match.start() < end and match.end() > start for start, end, _ in literal)]


def _retains_literals(source, target):
    required = Counter(value for _, _, value in literal_spans(source))
    return all(target.count(value) >= count for value, count in required.items())


def _has_translation_work(text):
    # Preserve single-glyph controls and OCR fragments next to URLs or code.
    start = 0
    for left, right, _ in literal_spans(text):
        if _ENGLISH_WORD.search(text, start, left):
            return True
        start = right
    return bool(_ENGLISH_WORD.search(text, start))


def _part(text, context, *, cell=False, entry_names=frozenset()):
    core = text.strip()
    if not core or core in entry_names or is_verbatim_line(core) or not _has_translation_work(core):
        return [_Part(text, True)]
    if cell:
        core = canonicalize_rendering_label(core)
    known = key_prompt(core) or exact_translation(core, context) or (ui_label(core) if cell else None)
    if known is None and cell:
        known = next((target for start, stop, target in technical_spans(core)
                      if start == 0 and stop == len(core)), None)
    if known is not None and _retains_literals(core, known):
        return [_Part(text[:len(text) - len(text.lstrip())] + known + text[len(text.rstrip()):],
                      True, direct_source=text)]
    left, right = len(text) - len(text.lstrip()), len(text.rstrip())
    return [_Part(text[:left], True), _Part(core, False, cell), _Part(text[right:], True)]


def _entry_names(text):
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if len(lines) < 4:
        return frozenset()
    tracks = set()
    for index, heading in enumerate(lines):
        if not _TRACK_GROUP.fullmatch(heading):
            continue
        section = []
        resets = 0
        for line in lines[index + 1:]:
            row = [cell.strip() for cell in line.split("\t")]
            if (len(row) != 3 or not _TITLE_CELL.fullmatch(row[0])
                    or row[1].lower() not in {"yes", "no"} or len(row[2]) > 12):
                break
            title, _, action = row
            section.append(title)
            resets += action.lower() == "reset"
        if resets >= 3:
            tracks.update(section)
    rows = [tuple(cell.strip() for cell in line.split("\t")) for line in lines[1:]]
    if _MOD_CATALOG.fullmatch(lines[0]) and lines[-1].lower() == "done":
        catalog = [cell for row in rows[:-1] for cell in row]
        if (sum(len(row) == 2 for row in rows) >= 3
                and sum(bool(_STYLIZED_TITLE.search(cell)) for cell in catalog) >= 2
                and all(_TITLE_CELL.fullmatch(cell) and cell.lower() not in _CONTROL_VALUES for cell in catalog)):
            tracks.update(catalog)
    return frozenset(tracks)


def _mod_update_fields(cells):
    if len(cells) not in (2, 3) or not _MOD_UPDATE_ACTION.fullmatch(cells[-1]):
        return 0
    pair = _MOD_VERSION_PAIR.search(cells[-2])
    if pair is None or (len(cells) == 3 and pair.start() != 0):
        return 0
    title = cells[0] if len(cells) == 3 else cells[0][:pair.start()].rstrip()
    return len(cells) - 1 if _TITLE_CELL.fullmatch(title) else 0


def _plan(text, context, tabs, literal):
    plan = []
    pending = []
    entry_names = _entry_names(text)
    code_editor = _COMMAND_BLOCK_EDITOR.search(text) is not None or _ALERT_QUERY_EDITOR.search(text) is not None
    process_table = _PROCESS_TABLE_HEADER.search(text)
    packet_table = _PACKET_TABLE.search(text)
    mod_updates = False
    credit_labels = {}
    if byline := _CREDIT_BYLINE.search(text):
        names = {part.strip() for part in byline[1].split(",") if _CREDIT_NAME.fullmatch(part.strip())}
        lines = text[byline.end():].splitlines()
        for index, line in enumerate(lines[:-2]):
            if line.strip() != "Credits:" or lines[index + 1].strip() != "Authors:":
                continue
            repeated = set()
            for author in lines[index + 2:]:
                if author.strip() not in names:
                    break
                repeated.add(author.strip())
            if len(repeated) >= 2:
                entry_names |= repeated
                credit_labels = {"Credits:": "鸣谢：", "Authors:": "作者："}
                break

    def add_pending():
        if not pending:
            return
        prose = "".join(row + ending for row, ending in pending[:-1]) + pending[-1][0]
        # A fenced or multiline literal already has exact original line boundaries.
        if any("\n" in value or "\r" in value for _, _, value in literal_spans(prose)):
            lines = [prose]
        else:
            # Recognize a wrapped term using the crop's glossary, even when nearby labels are in other rows.
            label_context = context if "\t" not in prose else None
            lines = english_paragraphs(_COMMA_WRAP.sub(", ", prose), label_context=label_context)
        separator = next((ending for _, ending in pending if ending), "\n")
        for index, line in enumerate(lines):
            if index:
                plan.append(_Part(separator, True))
            label = len(lines) >= 2 and len(line.split()) <= 5 and not line.endswith((".", "?", "!", ","))
            if line in credit_labels:
                plan.append(_Part(credit_labels[line], True, direct_source=line))
            elif index and lines[index - 1].casefold().rstrip(":") in {"license", "licence"} and _LICENSE_ID.fullmatch(line):
                plan.append(_Part(line, True))
            else:
                plan.extend(_part(line, context, cell=label, entry_names=entry_names))
        plan.append(_Part(pending[-1][1], True))
        pending.clear()

    cursor = 0
    endings = [(match.start(), match.end()) for match in _boundaries(_LINE_END, text, literal)]
    for end, after in [*endings, (len(text), len(text))]:
        row, ending = text[cursor:end], text[end:after]
        query = _QUERY_SYNTAX.fullmatch(row) if code_editor and ">" in row else None
        if process_table is not None and _PROCESS_TABLE_HEADER.fullmatch(row):
            add_pending()
            labels = "进程 ID\t用户\t调度优先级\tNice 值\t虚拟内存\t驻留内存\t共享内存\t状态\tCPU%\tMEM%\t累计 CPU 时间\t命令"
            plan.append(_Part(labels, True, direct_source=row))
            plan.append(_Part(ending, True))
            cursor = after
            continue
        if packet_table is not None and _PACKET_TABLE.fullmatch(row):
            add_pending()
            plan.append(_Part("编号\t时间\t来源\t目的地\t协议\t长度\t信息", True, direct_source=row))
            plan.append(_Part(ending, True))
            cursor = after
            continue
        if (code_editor or process_table is not None or packet_table is not None) and row and (cursor, end, row) in literal:
            add_pending()
            plan.append(_Part(row + ending, True))
            cursor = after
            continue
        if query and (cursor + query.start("query"), cursor + query.end("query"), query["query"]) in literal:
            add_pending()
            plan.extend(_part(row[:query.start("query")], context, cell=True, entry_names=entry_names))
            plan.append(_Part(row[query.start("query"):] + ending, True))
            cursor = after
            continue
        if _MOD_UPDATES.fullmatch(row.strip()):
            mod_updates = True
        checkbox = _CHECKBOX.match(row)
        if checkbox is not None and (cursor + checkbox.start("mark"), cursor + checkbox.end("mark"), checkbox["mark"]) in literal:
            add_pending()
            plan.append(_Part(row[:checkbox.end()], True))
            cursor += checkbox.end()
            row = text[cursor:end]
        else:
            checkbox = None
        separators = [match for match in tabs if cursor <= match.start() < end]
        if not separators and checkbox is None and row.strip():
            pending.append((row, ending))
        else:
            add_pending()
            if separators:
                # Ground verbatim fields in both the heading and the exact row structure.
                cells = [cell.strip() for cell in _TAB.split(row)]
                mod_fields = _mod_update_fields(cells) if mod_updates and len(cells) == len(separators) + 1 else 0
                known = exact_translation(row, context)
                if (not mod_fields and known is not None and "\t" in known and _retains_literals(row, known)
                        and not any(cell.strip() in entry_names for cell in row.split("\t"))):
                    plan.append(_Part(known, True, direct_source=row))
                else:
                    start = cursor
                    for index, match in enumerate(separators):
                        cell = text[start:match.start()]
                        if index < mod_fields:
                            plan.append(_Part(cell, True))
                        else:
                            plan.extend(_part(cell, context, cell=True, entry_names=entry_names))
                        plan.append(_Part(match[0], True))
                        start = match.end()
                    if mod_fields and cells[-1].casefold() != "download":
                        plan.append(_Part(text[start:end], True))
                    else:
                        plan.extend(_part(text[start:end], context, cell=True, entry_names=entry_names))
            elif checkbox is not None:
                plan.extend(_part(row, context, cell=True, entry_names=entry_names))
            else:
                plan.append(_Part(row, True))
            plan.append(_Part(ending, True))
        cursor = after
    add_pending()
    return plan


def _read_frames(text, count, *, truncated=False):
    result = {}
    previous = 0
    for line in text.strip().splitlines():
        match = _FRAME.fullmatch(line)
        if match is None:
            # Some backends echo the framing prompt before their first label.
            # Never put those lines into a cell or accept an unframed cell.
            if previous and line.strip():
                # The previous record might have wrapped. Retry that cell alone.
                result.pop(previous - 1, None)
            continue
        ordinal = int(next(value for value in match.groups()[:3] if value))
        if not previous < ordinal <= count:
            return {}
        result[ordinal - 1] = match[4].strip()
        previous = ordinal
    if truncated and previous:
        result.pop(previous - 1, None)
    return result


def translate_layout(text, cell_decoder, context=None, *, preserves_terms=None, include_alignment=False):
    """Translate explicit source cells or return None for ordinary paragraphs.

    cell_decoder receives the source plus its exact literal spans and optional
    instructions. It returns text, finish and elapsed milliseconds.
    """
    has_data_header = _PROCESS_TABLE_HEADER.search(text) is not None or _PACKET_TABLE.search(text) is not None
    if not has_data_header and "\t" not in text and _CONTROL_MARK.search(text) is None:
        return None
    literal = literal_spans(text)
    tabs = _boundaries(_TAB, text, literal)
    if not has_data_header and not tabs and not any(value in ("☑", "☐") for _, _, value in literal):
        return None

    from fidelity_checks import check_fidelity
    from procedural_fidelity import check_procedural_fidelity

    context = context or build_context(text)
    plan = _plan(text, context, tabs, literal)
    results = {}
    total_ms = 0.0
    retries = _MAX_INDIVIDUAL_RETRIES

    def decode(source, instructions=()):
        nonlocal total_ms
        reply = cell_decoder(source, literal_spans(source), instructions=instructions)
        total_ms += reply["wall_ms"]
        if reply.get("verification", {}).get("remaining"):
            return "", False
        if reply["finish"] == "stop":
            return reply["text"].strip(), False
        if instructions and reply["finish"] == "length":
            return reply["text"].strip(), True
        return "", False

    def acceptable(part, output):
        if not output or not _retains_literals(part.text, output):
            return False
        if part.text.casefold() == output.casefold():
            words = _ENGLISH_WORD.findall(PROTECTED_ENGLISH.sub(" ", part.text))
            if sum(not word.isupper() and len(set(word.casefold())) > 1 for word in words) >= 2:
                return False
        if part.cell and any(char in output for char in "\t\r\n"):
            protected = literal_spans(output)
            if _boundaries(_TAB, output, protected) or _boundaries(_LINE_END, output, protected):
                return False
        return (not check_fidelity(part.text, output)
                and not check_procedural_fidelity(part.text, output)
                and (preserves_terms is None or preserves_terms(part.text, output)))

    def source_for(part):
        amended = rendering_source(part.text, context)
        return amended if _retains_literals(part.text, amended) else part.text

    def save(part, output):
        formatted = rendering_target(part.text, output, context)
        results[part] = formatted if _retains_literals(part.text, formatted) else output

    def single(part):
        output, _ = decode(source_for(part))
        if not acceptable(part, output):
            return False
        save(part, output)
        return True

    def batch(parts):
        source = "\n".join(f"【{index}】{source_for(part)}" for index, part in enumerate(parts, 1))
        reply, truncated = decode(source, _FRAME_INSTRUCTIONS)
        outputs = _read_frames(reply, len(parts), truncated=truncated)
        for index, part in enumerate(parts):
            output = outputs.get(index, "")
            if acceptable(part, output):
                save(part, output)

    unknown = tuple(dict.fromkeys(part for part in plan if not part.direct))
    short = iter(part for part in unknown if part.cell and len(part.text) <= _MAX_SHORT_CELL
                 and not _LINE_END.search(part.text))
    # Finish the initial pass before consuming the budget on a failed cell.
    batched = set()
    while group := tuple(islice(short, _MAX_BATCH)):
        if len(group) > 1:
            batch(group)
            batched.update(group)
    for part in unknown:
        if part not in results and (part not in batched or retries > 0):
            if part in batched:
                retries -= 1
            single(part)
    missing = {part for part in unknown if part not in results}
    checked = []
    if missing and include_alignment:
        checked = verified_blocks(
            (part.direct_source, part.text) if part.direct else (part.text, results[part])
            for part in plan if part.direct_source is not None or part in results
        )
    if missing and not (results or checked):
        return {"text": "", "finish": "layout_mismatch", "wall_ms": round(total_ms, 3)}
    reply = {"text": "".join(results.get(part, part.text) for part in plan),
             "finish": "partial" if missing else "stop", "missing_blocks": len(missing),
             "wall_ms": round(total_ms, 3), "layout": True}
    if include_alignment:
        sources = Counter(part.text for part in plan if not part.direct)
        reply["aligned"] = {part.text: value for part, value in results.items() if sources[part.text] == 1}
        if missing:
            reply["verified_blocks"] = checked
            reply["verified_text"] = "\n".join(block["text"] for block in checked)
            reply["failed_blocks"] = sum(part in missing for part in plan)
            reply["preserved_blocks"] = sum(bool(part.text.strip()) and part not in missing for part in plan) - len(checked)
    return reply
