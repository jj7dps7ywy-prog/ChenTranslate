"""Preserve literal text and check fidelity across local translation backends."""

import re
from collections import Counter

from screen_symbols import bracketed_email_matches, date_matches, measurement_matches, numeric_bounds, scaled_usd_spans
from screen_terms import (build_context, event_date_spans, locked_terms, minecraft_term_spans,
                          screen_label_spans, specific_context_spans, structured_ui_spans)
from source_technical_spans import technical_spans
from source_web_spans import web_relation_spans


INLINE_CODE = re.compile(r"\x60([^\x60\r\n]+)\x60")
FILE_FORMAT = re.compile(r"\b(?:ZIP|PDF|CSV|JSON)\b")
INSTRUMENT_PREFIX = re.compile(r"\b(?:with|using)(?:[ \t]+(?:an?|the))?[ \t]*$", re.I)
INSTRUMENT_SUFFIX = re.compile(r"[ \t]+(?:tool|pickaxe|axe|shovel|bottle|sword)\b", re.I)
INSTRUMENT_END = re.compile(r"\b(?:tool|pickaxe|axe|shovel|bottle|sword)$", re.I)
NUMERIC_BOUND = re.compile(r"^(?:严格低于|低于|高于|超过|不高于|不低于|不超过|至少|至多)\s+\S")
QUALIFIED_IDENTIFIER = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+")
BARE_IDENTIFIER = re.compile(r"[a-z][a-z_]{2,}")
SLASH_ABBREVIATION = re.compile(r"[A-Z]+/[A-Z]+")
GUARDED_TERMS = frozenset((
    "附魔书", "传送门", "潜行", "潜行模式", "主世界", "Mipmap 层级",
    "半颗心", "蜂箱", "蜂蜜块", "海带块", "物品展示框", "用瓶子", "且不激怒蜜蜂",
    "建造、收集、合成，并与怪物战斗", "暂离", "敌对生物会生成并造成标准伤害", "方块世界",
    "副手", "宝库", "普通宝库", "不祥宝库", "进入候补名单不会为你预留座位", "票", "请抓紧时间，别错过截止时间",
    "镐", "工作进程",
))
LONG_SOURCE_CHARS = 600
_DOCUMENT_INSTRUCTIONS = ("按原顺序完整翻译各句，保留分句、并列项、主语、条件、限定和否定范围，"
                          "原样保留参考文献编号及占位符。",)
_DECODE_EXHAUSTED = frozenset(("timeout", "retry_limit"))


def movable_instrument(source, span):
    start, end, value = span
    return (source[start:end] != value and not any(char.isdigit() for char in value)
            and INSTRUMENT_PREFIX.search(source[:start]) is not None
            and (INSTRUMENT_SUFFIX.match(source, end) is not None or INSTRUMENT_END.search(source[start:end])))


def markers_intact(source, output, markers, spans):
    ordered = []
    for marker, span in zip(markers, spans):
        if output.count(marker) != 1:
            return False
        match = re.search(r"(?<![A-Za-z0-9_])" + re.escape(marker) + r"(?![A-Za-z0-9_])", output)
        if match is None:
            return False
        # Chinese may move an explicit instrument in front of the action and object.
        # Other terms, values and literals continue to follow the source order.
        if not movable_instrument(source, span):
            ordered.append(match.start())
    return ordered == sorted(ordered)


def protected_spans(source, protect_permissions=False, label_context=None):
    codes = [(match.start(), match.end(), match[0]) for match in INLINE_CODE.finditer(source)]
    technical = sorted(technical_spans(source), key=lambda part: (part[0], -part[1]))
    codes.extend(span for span in [*event_date_spans(source), *structured_ui_spans(source), *technical]
                 if all(span[1] <= lo or span[0] >= hi for lo, hi, _ in codes))
    codes.extend(span for span in numeric_bounds(source)
                 if all(span[1] <= lo or span[0] >= hi for lo, hi, _ in codes))
    codes.extend(span for span in scaled_usd_spans(source)
                 if all(span[1] <= lo or span[0] >= hi for lo, hi, _ in codes))
    for match in [*FILE_FORMAT.finditer(source), *measurement_matches(source), *date_matches(source),
                  *bracketed_email_matches(source)]:
        if all(match.end() <= lo or match.start() >= hi for lo, hi, _ in codes):
            codes.append((match.start(), match.end(), match[0]))
    guarded = GUARDED_TERMS | {"可换票，但不可退款"} if protect_permissions else GUARDED_TERMS
    context = label_context or build_context(source)
    glossary = set(screen_label_spans(source, context))
    glossary.update(minecraft_term_spans(source, context))
    glossary.update(specific_context_spans(source, context))
    terms = [span for span in locked_terms(source, context)
             if span[2] in guarded or span in glossary or (context.minecraft and span[2].startswith("相邻的"))]
    for span in sorted(set(terms + web_relation_spans(source)), key=lambda part: (part[0], -part[1])):
        if all(span[1] <= lo or span[0] >= hi for lo, hi, _ in codes):
            codes.append(span)
    return sorted(codes)


def translation_token_budget(source):
    # Leave room for long crops while bounding repeated output from a failed decode.
    return max(64, min(768, len(source.encode("utf-8")) + 24))


def complete_with_cues(port, key, source, spans, decoder, max_attempts=3, *, first_attempt=1, **guidance):
    token_budget = translation_token_budget(source)
    if not spans:
        return decoder(port, key, source, token_budget, **guidance)

    total = 0
    formats = ("ZXQCODE{:04}ZX", "[X{}]", "[X{}]")
    for attempt in range(first_attempt, min(first_attempt + max_attempts, len(formats) + 1)):
        template = formats[attempt - 1]
        markers = [template.format(index) for index in range(1, len(spans) + 1)]
        if any(marker in source for marker in markers):
            continue
        masked = source
        for marker, (start, end, _) in reversed(list(zip(markers, spans))):
            masked = masked[:start] + marker + masked[end:]
        result = decoder(port, key, masked, token_budget, preserve_markers=attempt == 3, **guidance)
        total += result["wall_ms"]
        if result["finish"] in _DECODE_EXHAUSTED:
            return dict(result, wall_ms=round(total, 3))
        output = result["text"]
        if result["finish"] != "stop" or not markers_intact(source, output, markers, spans):
            continue
        for marker, (_, _, literal) in zip(markers, spans):
            if NUMERIC_BOUND.match(literal):
                # The protected comparison supplies its own relation in Chinese.
                output = re.sub(r"((?:设置|设定|保持)[^。！？\r\n；，、]{1,30}(?:限制|上限|下限|限额))为[ \t]*"
                                + re.escape(marker), lambda match: match[1] + marker, output)
            output = output.replace(marker, literal)
        result.update(text=output, wall_ms=round(total, 3), protection_attempts=attempt)
        return result
    return {"text": "", "finish": "literal_mismatch", "wall_ms": round(total, 3)}


def verified_translation(port, key, original, source, spans, *, policy, decoder, prefer_glossary=False,
                         keep_partial=False, include_alignment=False):
    from fidelity_checks import check_fidelity
    from fidelity_recovery import glossary_instruction, glossary_intact
    from procedural_fidelity import check_procedural_fidelity
    from translation_structure import (has_prose_translation, split_at_known_clauses, split_source,
                                       stitch_translations, verified_blocks)

    def usable(reply):
        return reply["finish"] == "stop" and bool(reply["text"])

    def findings(body, target):
        return check_fidelity(body, target) + check_procedural_fidelity(body, target)

    def issues_for(reply):
        return findings(original, reply["text"]) if usable(reply) else ()

    def chunk_spans(chunk):
        return [(start - chunk.start, end - chunk.start, value) for start, end, value in spans
                if chunk.start <= start < end <= chunk.end]

    total_ms = 0

    def translate_with_glossary():
        nonlocal total_ms
        instruction = glossary_instruction(source, spans)
        if instruction is None:
            return None, False
        reply = decoder(port, key, source, translation_token_budget(source), instructions=(instruction,))
        total_ms += reply["wall_ms"]
        ordered = [index for index, span in enumerate(spans) if not movable_instrument(source, span)]
        if usable(reply) and glossary_intact(reply["text"], spans, ordered) and not issues_for(reply):
            return dict(reply, wall_ms=round(total_ms, 3)), True
        return None, True

    def translate_with_literals():
        nonlocal total_ms
        reply = decoder(port, key, source, translation_token_budget(source))
        total_ms += reply["wall_ms"]
        if usable(reply) and glossary_intact(reply["text"], spans, range(len(spans))) and not issues_for(reply):
            return dict(reply, wall_ms=round(total_ms, 3))
        return None

    def assemble_chunks(chunks, translations, *, checked=False):
        bodies = [source[chunk.start:chunk.end].strip() for chunk in chunks]
        missing = set(chunks) - translations.keys()
        parts = [translations.get(chunk, body) for chunk, body in zip(chunks, bodies)]
        reply = {"text": stitch_translations(source, chunks, parts), "finish": "partial" if missing else "stop"}
        if include_alignment and source == original:
            sources = Counter(bodies)
            verified = [(body, part.strip()) for chunk, body, part in zip(chunks, bodies, parts)
                        if chunk not in missing and body and (checked or not findings(body, part))]
            reply["aligned"] = {body: part for body, part in verified if sources[body] == 1}
            if missing:
                checked_blocks = verified_blocks(verified)
                reply["verified_blocks"] = checked_blocks
                reply["verified_text"] = "\n".join(block["text"] for block in checked_blocks)
                reply["failed_blocks"] = len(missing)
                reply["preserved_blocks"] = len(verified) - len(checked_blocks)
        return reply

    def translate_chunks(chunks, budget_ms, fixed=None, *, verify_each=False):
        nonlocal total_ms
        started_at_ms = total_ms
        translations = dict(fixed or {})
        for chunk in chunks:
            if chunk in translations:
                continue
            if total_ms - started_at_ms >= budget_ms:
                return None
            body = source[chunk.start:chunk.end]
            reply = complete_with_cues(port, key, body, chunk_spans(chunk), decoder,
                                       max_attempts=2 if verify_each else 1, heading=chunk.heading)
            total_ms += reply["wall_ms"]
            if usable(reply) and (not verify_each or (
                    reply["text"].strip() != body.strip() and not findings(body, reply["text"]))):
                translations[chunk] = reply["text"]
            elif not verify_each:
                return None
            elif reply["finish"] in _DECODE_EXHAUSTED:
                break
        if translations:
            return assemble_chunks(chunks, translations, checked=verify_each)
        return None

    def translate_document(chunks):
        nonlocal total_ms
        translations = {}
        pending = []
        terminal = None

        def attempt(chunk, body, ranges, marker_attempt, fixes=()):
            nonlocal total_ms
            options = {"heading": chunk.heading, "instructions": _DOCUMENT_INSTRUCTIONS + fixes}
            if marker_attempt:
                reply = complete_with_cues(port, key, body, ranges, decoder, max_attempts=1,
                                           first_attempt=marker_attempt, **options)
            else:
                reply = decoder(port, key, body, translation_token_budget(body), **options)
            total_ms += reply["wall_ms"]
            if not usable(reply):
                return reply, ()
            if not marker_attempt and not glossary_intact(reply["text"], ranges, range(len(ranges))):
                return dict(reply, finish="literal_mismatch"), ()
            if not has_prose_translation(body, reply["text"], ranges):
                return dict(reply, finish="incomplete_translation"), ()
            return reply, findings(body, reply["text"])

        for chunk in chunks:
            body = source[chunk.start:chunk.end]
            ranges = chunk_spans(chunk)
            # A literal-only passage can copy its values and citations directly.
            # Mask translated glossary terms when exact target wording is required.
            marker_attempt = int(any(body[start:end] != value for start, end, value in ranges))
            reply, issues = attempt(chunk, body, ranges, marker_attempt)
            if usable(reply) and not issues:
                translations[chunk] = reply["text"]
            elif reply["finish"] in _DECODE_EXHAUSTED:
                terminal = reply
                break
            else:
                pending.append((chunk, body, ranges, marker_attempt, reply, issues))

        # A retry costs another decode. Give every block its first attempt before
        # correcting a failed one, so a difficult opening cannot starve the rest.
        if terminal is None:
            for chunk, body, ranges, marker_attempt, failure, issues in pending:
                fixes = tuple(dict.fromkeys(issue.instruction for issue in issues))[:4]
                if failure["finish"] == "literal_mismatch":
                    marker_attempt += 1
                elif failure["finish"] == "incomplete_translation":
                    fixes = ("逐一翻译原文的每个句子和从句。",)
                elif not issues:
                    continue
                reply, issues = attempt(chunk, body, ranges, marker_attempt, fixes)
                if usable(reply) and not issues:
                    translations[chunk] = reply["text"]
                elif reply["finish"] in _DECODE_EXHAUSTED:
                    terminal = reply
                    break

        if translations:
            return assemble_chunks(chunks, translations, checked=True)
        return terminal

    long_first = keep_partial and policy == "fast" and len(source) >= LONG_SOURCE_CHARS
    # A long crop can exhaust the budget before a full decode completes. Split
    # oversized paragraphs without crossing protected names or dependent clauses.
    long_document = long_first and len(source) >= 2 * LONG_SOURCE_CHARS
    if long_document and (chunks := split_source(source, spans, max_chunks=12, target_chars=LONG_SOURCE_CHARS)):
        segmented = translate_document(chunks)
        if segmented and (segmented["finish"] != "stop" or not issues_for(segmented)):
            return dict(segmented, wall_ms=round(total_ms, 3))

    partial = None
    # Keep quotes and protected references with the surrounding context on
    # the initial pass, including examples quoted across OCR lines.
    has_quotation = '"' in source or "“" in source or "”" in source
    if long_first and not long_document and not spans and not has_quotation and (
            chunks := split_source(source, spans, max_chunks=4)):
        segmented = translate_chunks(chunks, float("inf"), verify_each=True)
        if segmented:
            if segmented["finish"] == "partial":
                partial = segmented
            elif not issues_for(segmented):
                return dict(segmented, wall_ms=round(total_ms, 3))

    anchors = split_at_known_clauses(source, spans)
    literal_only = bool(spans) and all(source[start:end] == target for start, end, target in spans)
    values = {target for _, _, target in spans}
    api_with_bare_name = (literal_only and any(QUALIFIED_IDENTIFIER.fullmatch(value) for value in values)
                          and any(BARE_IDENTIFIER.fullmatch(value) for value in values))
    repeated_abbreviation = (literal_only and len(spans) > 1 and len(values) == 1
                             and SLASH_ABBREVIATION.fullmatch(spans[0][2]) is not None)
    compact_fast_paragraph = policy == "fast" and 240 <= len(source) < LONG_SOURCE_CHARS and "\t" not in source
    protect_names_first = compact_fast_paragraph and api_with_bare_name
    reference_attempt = False
    # A coherent paragraph with a large protected clause can otherwise pay
    # for several fragments and then repeat the entire passage to recover.
    if ((prefer_glossary and len(spans) >= 2)
            or (compact_fast_paragraph and (repeated_abbreviation or (anchors and 3 <= len(spans) <= 8)))):
        plain, reference_attempt = translate_with_glossary()
        if plain:
            return dict(plain, verification={"triggered": True, "remaining": [], "reference_attempt": True,
                                             "reference_first": True})

    if literal_only and not protect_names_first and (plain := translate_with_literals()):
        return plain

    if anchors:
        stitched = translate_chunks([chunk for chunk, _ in anchors], 6000 if policy == "fast" else 16000,
                                    {chunk: target for chunk, target in anchors if target is not None})
        if stitched and not issues_for(stitched):
            return dict(stitched, wall_ms=round(total_ms, 3), anchored_clauses=True)

    first_chunks = ()
    if policy == "quality" and len(spans) >= 3:
        # Keep a compact original paragraph together so later sentences can use its earlier context.
        compact_paragraph = source == original and len(source.encode("utf-8")) <= 512 and "\t" not in source
        if compact_paragraph and ("\r" in source or "\n" in source):
            from translate import english_paragraphs

            compact_paragraph = (not source.startswith("【")
                                 and not any("\r" in value or "\n" in value for _, _, value in spans)
                                 and len(english_paragraphs(source)) == 1)
        if not compact_paragraph:
            first_chunks = split_source(source, spans, max_chunks=3)
    if first_chunks:
        stitched = translate_chunks(first_chunks, 18000)
        if stitched and usable(stitched) and not issues_for(stitched):
            return dict(stitched, wall_ms=round(total_ms, 3), verification={
                "triggered": True, "remaining": [], "split_attempted": True,
                "split_first": True, "reference_attempt": False, "initial_instructions": 0,
            })

    best = complete_with_cues(port, key, source, spans, decoder, max_attempts=2)
    total_ms += best["wall_ms"]
    if best["finish"] in _DECODE_EXHAUSTED:
        return dict(partial or best, wall_ms=round(total_ms, 3))
    issues = issues_for(best)
    if protect_names_first and (not usable(best) or issues) and (plain := translate_with_literals()):
        return plain
    if usable(best) and not issues:
        if not first_chunks and not reference_attempt:
            return dict(best, wall_ms=round(total_ms, 3))
        return dict(best, wall_ms=round(total_ms, 3), verification={
            "triggered": True, "remaining": [], "split_attempted": bool(first_chunks),
            "split_first": bool(first_chunks), "reference_attempt": reference_attempt, "initial_instructions": 0,
        })

    initial = tuple(dict.fromkeys(issue.instruction for issue in issues))
    if issues:
        retry = complete_with_cues(port, key, source, spans, decoder, max_attempts=1,
                                   first_attempt=best.get("protection_attempts", 1), instructions=initial[:4])
        total_ms += retry["wall_ms"]
        if usable(retry):
            old = {(issue.code, issue.source) for issue in issues}
            replacement = issues_for(retry)
            if {(issue.code, issue.source) for issue in replacement} < old:
                best, issues = retry, replacement

    if not usable(best) and not reference_attempt:
        recovered, reference_attempt = translate_with_glossary()
        if recovered:
            best, issues = recovered, ()

    split = ()
    if not first_chunks and (not usable(best) or (issues and policy == "quality")):
        if policy == "quality" or total_ms < 4500:
            split = split_source(source, spans, max_chunks=3)
    if split and (stitched := translate_chunks(split, 18000 if policy == "quality" else max(0, 4500 - total_ms))):
        replacement = issues_for(stitched)
        old = {(issue.code, issue.source) for issue in issues}
        if usable(stitched) and ((not usable(best) and not replacement)
                or {(issue.code, issue.source) for issue in replacement} < old):
            best, issues = stitched, replacement

    if partial is not None and (not usable(best) or issues):
        return dict(partial, wall_ms=round(total_ms, 3))
    return dict(best, wall_ms=round(total_ms, 3), verification={
        "triggered": True, "remaining": [issue.code for issue in issues],
        "split_attempted": bool(first_chunks or split), "split_first": bool(first_chunks),
        "reference_attempt": reference_attempt,
        "initial_instructions": len(initial),
    })
