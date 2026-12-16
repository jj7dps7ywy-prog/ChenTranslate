import binascii
import json
import os
import re
import sys
from collections import Counter, OrderedDict
from datetime import date
from functools import lru_cache
from pathlib import Path
from time import perf_counter, process_time
from typing import NamedTuple

_script_entered = perf_counter()
_worker_init_ms = None

from screen_terms import (
    build_context, canonicalize_english, canonicalize_rendering_label, exact_translation, guide_platform_labels,
    join_screen_label_lines, locked_terms, rendering_source, rendering_target, technology_source, technology_target,
    translate_structured_crop, wraps_technical_term,
)
import screen_symbols
from source_web_spans import clarify_web_relations


ENGLISH_MODEL = Path(__file__).resolve().parent / "models" / "translate-en_zh-1_9"
TOKEN_LIMIT = 160
DECODE_CACHE_LIMIT = 256
DECODE_CACHE_ITEM_CHARACTERS = 2048
# Base64 expands the host's 2048 × 2048 32-bit PNG to about 22 MiB.
MAX_SCREENSHOT_BASE64_LENGTH = 24 * 1024 * 1024
SENTENCE_ENDS = (".", "!", "?", "。", "！", "？")
WORD_MARKER = "▁"
ENGLISH_WORD = re.compile(r"[A-Za-z]+")
PIXEL_CASE = re.compile(r"[A-Z]{2}[a-z]+")
UI_ABBREVIATIONS = frozenset("API CLI CPU FPS GPU HDR HP HUD IP NPC OK PR PVP RAM RGB SDK UI USB VR XP".split())
PRODUCT_NAMES = (
    "GitHub Copilot", "GitHub Codespaces", "GitHub Actions", "GitHub Desktop", "GitHub Pages",
    "GitHub CLI", "GitHub Mobile", "GitHub", "GitLab", "Bitbucket", "OpenAI", "ChatGPT", "Visual Studio Code",
    "Visual Studio", "VS Code", "PowerShell", "macOS", "JavaScript", "TypeScript", "Python",
    "Node.js", "Blender", "Unity", "Unreal Engine", "NVIDIA", "OpenGL", "Tencent QQ", "QQ Music", "QQ",
)
PRODUCT_CASE = {name.lower(): name for name in PRODUCT_NAMES}
PRODUCT_PATTERN = "|".join(map(re.escape, PRODUCT_NAMES))
AMBIGUOUS_PRODUCTS = frozenset(("blender", "python", "unity"))
SOFTWARE_CONTEXT = re.compile(
    r"\b(?:software|install(?:ing|ed)?|download(?:ing|ed)?|script|pip|version|plug-in|plugin|"
    r"game engine|openai|github|vscode|vs code|render(?:ing|er)?|cycles|compiler|ide|source code)\b",
    re.IGNORECASE,
)
PRODUCT_COMMON_SENSES = {
    "blender": ("搅拌机", re.compile(r"\b(?:coffee|kitchen|cook|smoothies?|batter|fruit|juice|soup)\b", re.I)),
    "python": ("蟒蛇", re.compile(r"\b(?:snakes?|reptile|venom|zoo|pet|prey|rodents?)\b", re.I)),
    "unity": ("团结", re.compile(r"\b(?:solidarity|cohesion|harmony|community|workers|among|national)\b", re.I)),
}
URL_TAIL = r"[^\s<>\[\]{}\"'“”‘’`|｜¦∣∥│┃╏→←↔⇒⇐⇔↑↓›‹≫≪❯，。！？；：、]"
WINDOWS_PATH_PART = r"[^\s<>\"|?*｜¦∣∥│┃╏→←↔⇒⇐⇔↑↓›‹≫≪❯]"
PROTECTED_ENGLISH = re.compile(
    r"^\$ [A-Za-z_][^\r\n]*"                               # A displayed shell command.
    r"|`[^`\r\n]+`"                                        # Inline code.
    rf"|(?P<url>(?i:https?://|ftp://|www\.)(?:\[[A-Fa-f0-9:.]+\]{URL_TAIL}*|{URL_TAIL}+)"
    rf"|(?<![A-Za-z0-9_@.-])(?:[A-Za-z0-9][A-Za-z0-9-]*\.)+"
    rf"(?i:com|org|net|io|dev|edu|gov|cn|uk|app|ai)(?![A-Za-z0-9_-]|\.[A-Za-z0-9])(?:[/?#]{URL_TAIL}*)?)"
    r"|(?P<email><[A-Za-z0-9_.+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+>"
    r"|\b[A-Za-z0-9_.+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+\b)"
    rf"|(?P<path>\b[A-Za-z]:[/\\](?:(?i:Program Files(?: \(x86\))?)(?=[/\\]|$))?{WINDOWS_PATH_PART}*"  # Windows paths.
    r"|\\\\[\w.-]+(?:\\[\w.$-]+)+"                     # UNC paths.
    r'|"[A-Za-z]:[/\\][^\"\r\n]+"'
    r"|(?<!\w)(?:\.\.?/|/)[\w.-]+(?:/[\w.-]+)*)"          # Absolute and relative paths.
    r"|(?<!\w)@[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\b"           # Scoped packages.
    r"|\b[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)+@[\w.-]+\b"   # Versioned workflow actions.
    r"|\b[\w.-]+(?:/[\w.-]+)*\.(?i:py|js|ts|jsx|tsx|html|css|json|toml|ini|ya?ml|md|txt|dll|exe|ps1|sh|cs|cpp|c|h|rb|java|rs|go|sql|png|jpe?g|svg|pdf|zip|git)\b"
    r"|(?<![\w-])--[A-Za-z0-9][A-Za-z0-9-]*(?:=[^\s,;!?]+)?"
    r"|\b[A-Za-z_][A-Za-z0-9_]*\([^()\r\n]*\)"            # Function calls.
    r"|\b[A-Za-z0-9]+(?:_[A-Za-z0-9]+)+\b"                  # Identifiers such as x86_64.
    r"|(?P<version>\b[vV]?\d+(?:\.\d+)+(?:[-+][A-Za-z0-9.]+)?\b)"  # Versions.
    r"|\bgit (?:add|branch|checkout|clone|commit|fetch|init|merge|pull|push|rebase|status|switch)\b"
    rf"|\b(?P<product>(?i:{PRODUCT_PATTERN}))\b"
    r"|(?<!\w)C(?:/C\+\+|\+\+|#)(?!\w)"
    r"|(?P<abbreviation>\b(?:API|CLI|CPU|FPS|GPU|HDR|HUD|NPC|PR|SDK|UI|USB|VR)\b)"
    r"|(?P<mixed_case>\b[A-Za-z][a-z0-9]*(?:[A-Z][a-z0-9]+)+\b)"  # camelCase and PascalCase.
    r"|[\[［]\s*[A-Za-z]\s*\d+\s*[\]］]"                  # Bracketed IDs, including possible marker collisions.
    r"|\[\d{1,4}\]"                                      # Numeric references and bracketed labels.
)
PLACEHOLDER = re.compile(r"[\[［]\s*[Aa]\s*(\d+)\s*[\]］]")
ALTERNATE_PLACEHOLDER = re.compile(r"[\[［]\s*[Xx]\s*(\d+)\s*[\]］]")
NORMALIZABLE_WORD = re.compile(r"\[A\d+\]|[A-Za-z]+")
NATURAL_TERMS = ("GitHub", "OpenAI", "VS Code", "ChatGPT", "API", "CLI", "SDK", "Python", "Unity", "Blender", "QQ")
NATURAL_CASE = {term.casefold(): term for term in NATURAL_TERMS}
NATURAL_PATTERN = re.compile(
    r"(?<![A-Za-z0-9_])(?:" + "|".join(map(re.escape, NATURAL_TERMS)) + r")(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
NUMBERED_ITEM = r"(?:\d{1,3}[.)](?:[ \t]+|(?=[A-Z]))|\((?:i{1,3}|iv|v|vi{1,3}|ix|x)\)[ \t]+)"
NUMBERED_PREFIX = re.compile(r"^" + NUMBERED_ITEM)
INLINE_ROMAN_ITEM = re.compile(r"(?<!\S)\((i{1,3}|iv|v|vi{1,3}|ix|x)\)[ \t]+(?=[A-Za-z])")
ROMAN_ITEM_ORDER = "i ii iii iv v vi vii viii ix x".split()
DECLARED_OUTLINE = re.compile(
    r"\b(three|four|five|[3-5]) (?:dimensions|criteria|stages|steps|components|categories):$", re.I,
)
OUTLINE_COUNTS = {"three": 3, "four": 4, "five": 5, "3": 3, "4": 4, "5": 5}
OUTLINE_TRAILING_JOIN = re.compile(r";(?:\s+and)?\s*$", re.I)
LIST_START = re.compile(r"^(?:[•▪◦*#>]\s*|[-+]\s+|" + NUMBERED_ITEM + ")")
CONTINUATION_END = re.compile(r"\b(?:a|an|the|and|or|of|for|to|from|by|with|in|on|at|as|that|your|this)$", re.IGNORECASE)
CONTINUATION_START = re.compile(r"^(?:and|or|but|so|because|before|after|when|while|unless|until|where|which|that|than|if|by|of|to|in|on|at|for|from|with|without|into|using)\b")
WRAPPED_HYPHEN = re.compile(r"[A-Za-z]{2,}-$")
CONTINUED_ABBREVIATION = re.compile(r"^\([A-Z](?=[A-Za-z0-9]*[A-Z])[A-Za-z0-9]{1,11}\)")
JOINED_ARTICLE_HEADING = re.compile(
    r"^(History|Overview|Background|Development|Early history|Reception) (?=(?:The|An?|This|It|In|On)"
    r"\b[^.!?\r\n]{2,84}\b(?:was|were|is|are|has|began|started|announced)\b)", re.M,
)
WRAPPED_UPPERCASE_HEADING = re.compile(
    r"^(THE|AN?)\n([A-Z][A-Z -]{2,})\n((?:OF|FOR|IN|ON) [A-Z][A-Z -]{2,})$", re.M
)
ACCOUNT_SUBJECT_CONTINUATION = re.compile(
    r"(\baccount, which was (?:briefly |temporarily )?suspended\b[^.!?\r\n]*)"
    r"\.[ \t]+It was ((?:(?:quickly|promptly|later) )?(?:reinstated|restored)\b)", re.I,
)
ACCOUNT_REPAIR_LEAD = re.compile(
    r"(\bvulnerabilit(?:y|ies) (?:was|were) (?:(?:promptly|quickly|immediately) )?fixed), and since\b", re.I,
)
CITATIONS = r"\[\d{1,4}\](?:[ \t]*\[\d{1,4}\])*"
CITED_END = re.compile(rf"(?P<mark>[.!?])[ \t]*(?P<refs>{CITATIONS})[.!?]?$")
SENTENCE_BREAK = re.compile(rf"[.!?](?:[ \t]*{CITATIONS})?[ \t]+(?=[\"“'‘]?[A-Z])")
SENTENCE_MARKS = {".": "。", "!": "！", "?": "？"}
TAB_SEPARATOR = re.compile(r"\t+")
SHORT_UPPER_LABEL = re.compile(r"[A-Z]{2,4}")
SUBMITTED_DATE = re.compile(r"\[Submitted on (\d{1,2}) ([A-Za-z]{3}) (\d{4})\]", re.I)
VIDEO_STATS = re.compile(
    r"(?P<views>\d[\d,.]*(?:[KMB])?) views?\s*[·•]\s*(?P<count>\d+) "
    r"(?P<unit>second|minute|hour|day|week|month|year)s? ago", re.I,
)
VIDEO_CHANNEL = re.compile(r"@[A-Za-z0-9_.-]{2,40}|[A-Z][A-Za-z0-9'’-]*(?: [A-Z][A-Za-z0-9'’-]*){0,3} [A-Z]{2,8}")
AGE_UNITS = {"second": "秒", "minute": "分钟", "hour": "小时", "day": "天",
             "week": "周", "month": "个月", "year": "年"}
ENGLISH_MONTHS = {name: month for month, name in enumerate(
    "jan feb mar apr may jun jul aug sep oct nov dec".split(), 1
)}
AUTHOR_NAME = re.compile(r"[A-Z][a-z'’-]+(?:[- ][A-Z](?:[a-z'’-]+|\.)){0,3}")
FILE_LIST_ROW = re.compile(
    r"^(?P<name>\S.*?)\s+(?:19|20)\d{2}/[0-9 ]{1,4}/[0-9 ]{1,4}\s+[0-9 ]{1,4}:\d{2}(?=\s|$)"
)
FILE_LIST_IDENTIFIER = re.compile(r"^\.[\w.-]+$|\.[A-Za-z0-9]{2,5}$")
SHORT_ABBREVIATION = re.compile(
    r"(?:\b(?:Mr|Mrs|Ms|Dr|Prof|St|Sr|Jr|No|Fig|Inc|Ltd|Co|vs|etc)\.|"
    r"\b[A-Z]\.|\b(?:e\.g|i\.e|a\.m|p\.m)\.)$", re.IGNORECASE,
)
UI_LABELS = {
    "sign in": "登录", "log in": "登录", "login": "登录",
    "sign out": "退出登录", "log out": "退出登录", "logout": "退出登录",
    "english": "英语", "japanese": "日语", "chinese": "中文", "korean": "韩语",
}
LOGIN_PROVIDER = re.compile(r"(?:sign|log) in (with|using|via|to) (.+)", re.IGNORECASE)
LOGIN_VERB = re.compile(r"\bsign in(?=\s+(?:to|with|using|via|as|first|before|after)\b)", re.IGNORECASE)
AUTH_CONTEXT = re.compile(
    r"\b(?:accounts?|password|credentials?|e-mail|email|username|login|verification code|"
    r"google|gemini|github|microsoft|profile|website|oauth|online|app|dashboard)\b", re.IGNORECASE,
)
MANUAL_SIGN_IN = re.compile(
    r"\b(?:pencil|pen|guest[ -]?book|visitor log|clipboard|front desk|reception|on paper|sign-in sheet)\b",
    re.IGNORECASE,
)
INLINE_COMMAND = re.compile(r"\brun(?=\s+\[A\d+\])", re.IGNORECASE)
CLOSED_UNTIL_WEEKDAY = re.compile(
    r"\b((?:is|are) closed) until (?=(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)\b)",
    re.IGNORECASE,
)
PULL_REQUEST = re.compile(r"\bpull requests?\b", re.IGNORECASE)
MERGE_REQUEST = re.compile(r"\bmerge requests?\b", re.IGNORECASE)
REPOSITORY = re.compile(r"\brepositor(?:y|ies)\b", re.IGNORECASE)
GIT_CONTEXT = re.compile(r"\b(?:git|github|gitlab|bitbucket|fork|clone|commit|source code)\b", re.IGNORECASE)
CLONE = re.compile(r"\bclon(?:e[sd]?|ing)\b", re.IGNORECASE)
OTHER_COPY = re.compile(r"\b(?:cop(?:y|ies|ied|ying)|duplicat(?:e[sd]?|ing)|fork(?:s|ed|ing)?)\b", re.IGNORECASE)
STAR_REPOSITORY = re.compile(r"\bstar ((?:this|the|a|your) (?:[\w-]+ )?repositor(?:y|ies))\b", re.IGNORECASE)
FORK_REPOSITORY = re.compile(r"\bfork (?=(?:it|(?:this|the|a|your) (?:[\w-]+ )?repository)\b)", re.IGNORECASE)
ISSUE_ACTION = re.compile(
    r"\b((?:open|create|file|close|resolve|report|view) (?:a|an|the|this|that) (?:new )?)"
    r"(issues?) on GitHub(?=$|[.,;:!?)]|\s+(?:and|or|to|for|with|before|after|then)\b)",
    re.IGNORECASE,
)
SOURCE_CODE_ACTION = re.compile(r"\b((?:deploy|compile|debug) (?:your|our|the|this) )code\b", re.IGNORECASE)
CHINESE_COMMA = re.compile(r"(?<=[\u3400-\u9fff]), *(?=[\u3400-\u9fff])")
CHINESE_PERIOD = re.compile(r"(?<=[\u3400-\u9fff])\.$")
SMOOTHIE = re.compile(r"\bsmoothies?\b", re.IGNORECASE)
PRIVATE_API = re.compile(r"\bprivate API\b", re.IGNORECASE)
CHINESE_REPEAT = re.compile(r"(?P<phrase>[\u3400-\u9fff]{2,18})(?:[\s，,。!！]*\1){2,}[。.!！]?")
FRAGMENT_WORDS = {
    "a": "", "an": "", "the": "", "and": "和", "or": "或", "in": "在", "in the": "在",
    "on": "在", "at": "在", "with": "用", "using": "用", "to": "到", "from": "从",
    "for": "用于", "by": "由", "as": "作为", "is": "是", "are": "是",
}


class TranslationError(Exception):
    pass


@lru_cache(maxsize=1)
def load_model():
    model_path = ENGLISH_MODEL / "model"
    vocabulary = ENGLISH_MODEL / "sentencepiece.model"
    if not (model_path / "model.bin").is_file() or not vocabulary.is_file():
        raise TranslationError("找不到英译中离线模型。")

    try:
        import ctranslate2
        import sentencepiece
    except (ImportError, OSError) as error:
        print(error, file=sys.stderr)
        raise TranslationError("离线翻译组件无法启动。") from error

    try:
        tokenizer = sentencepiece.SentencePieceProcessor(
            model_proto=vocabulary.read_bytes()
        )
        threads = min(4, os.cpu_count() or 1)
        engine = ctranslate2.Translator(
            str(model_path), device="cpu", compute_type="auto", intra_threads=threads
        )
    except (OSError, RuntimeError, ValueError) as error:
        print(error, file=sys.stderr)
        raise TranslationError("无法读取英译中离线模型。") from error
    return tokenizer, engine


def chunk_tokens(tokens):
    start = 0
    while start < len(tokens):
        end = min(start + TOKEN_LIMIT, len(tokens))
        if end < len(tokens):
            candidates = range(end, start + TOKEN_LIMIT // 2, -1)
            for cut in candidates:
                if tokens[cut - 1].endswith(SENTENCE_ENDS):
                    end = cut
                    break
            else:
                for cut in candidates:
                    if tokens[cut].startswith(WORD_MARKER):
                        end = cut
                        break
        yield tokens[start:end]
        start = end


_english_decoded_lines = OrderedDict()


def decode_lines(source_lines):
    tokenizer, engine = load_model()
    lines = [
        list(chunk_tokens(tokenizer.encode(line, out_type=str)))
        for line in source_lines
    ]
    chunks = [chunk for line in lines for chunk in line]
    if not chunks:
        return list(source_lines)

    results = engine.translate_batch(
        chunks, max_batch_size=4, max_decoding_length=384,
        length_penalty=0.2, replace_unknowns=True
    )
    decoded = iter(
        tokenizer.decode(result.hypotheses[0]).replace(WORD_MARKER, " ").strip()
        for result in results
    )
    return ["".join(next(decoded) for _ in line) for line in lines]


def translate_lines(source_lines):
    if not any(line.strip() for line in source_lines):
        return list(source_lines)
    outputs = {}
    missing = []
    for source in dict.fromkeys(source_lines):
        if not source.strip():
            outputs[source] = ""
        elif source in _english_decoded_lines:
            outputs[source] = _english_decoded_lines[source]
            _english_decoded_lines.move_to_end(source)
        else:
            missing.append(source)
    if missing:
        for source, output in zip(missing, decode_lines(missing)):
            outputs[source] = output
            # Store raw model output. Each screen still resolves its own terminology and literal spans.
            if len(source) + len(output) <= DECODE_CACHE_ITEM_CHARACTERS:
                _english_decoded_lines[source] = output
                if len(_english_decoded_lines) > DECODE_CACHE_LIMIT:
                    _english_decoded_lines.popitem(last=False)
    return [outputs[source] for source in source_lines]


def normalize_english_line(line):
    words = [word for word in NORMALIZABLE_WORD.finditer(line) if not word.group().startswith("[")]
    if not 2 <= len(words) <= 10:
        return line
    letters = "".join(word.group() for word in words)
    mostly_caps = sum(char.isupper() for char in letters) * 2 >= len(letters)
    odd_prefix = any(PIXEL_CASE.fullmatch(word.group()) for word in words)
    if not mostly_caps and not odd_prefix:
        return line

    first_word = words[0].start()

    def sentence_case(match):
        word = match.group()
        if word.startswith("["):
            return word
        if word.upper() in UI_ABBREVIATIONS:
            return word.upper()
        if not mostly_caps and match.start() != first_word and not PIXEL_CASE.fullmatch(word):
            return word
        return word.capitalize() if match.start() == first_word else word.lower()

    normalized = NORMALIZABLE_WORD.sub(sentence_case, line)
    final_char = normalized[-1]
    return normalized + "." if final_char.isascii() and final_char.islower() else normalized


def english_paragraphs(text, *, label_context=None):
    text = WRAPPED_UPPERCASE_HEADING.sub(r"\1 \2 \3", text)
    text = join_screen_label_lines(text, label_context)
    previous = ""
    paragraphs = []
    for line in JOINED_ARTICLE_HEADING.sub(r"\1\n", text).splitlines():
        line = line.strip()
        prior_item = NUMBERED_PREFIX.match(previous)
        prior_body = previous[prior_item.end():] if prior_item else previous
        tail = previous.rstrip("\"'”’)]")
        word_count = len(ENGLISH_WORD.findall(previous))
        lowercase_continuation = line and line[0].isascii() and line[0].islower() and (
            word_count >= 7 or CONTINUATION_START.match(line) or tail.lower().endswith(" into")
        )
        clause_continuation = tail.endswith(",") and word_count >= 6 and re.match(r"[A-Z]", line)
        hyphenated = bool(WRAPPED_HYPHEN.search(tail) and re.match(r"[A-Za-z]", line))
        wraps = (
            line and tail and not LIST_START.match(line)
            and (prior_item or not LIST_START.match(previous)) and not PROTECTED_ENGLISH.fullmatch(previous)
            and "\t" not in line and "\t" not in prior_body
            and not has_screen_separator(line) and not has_screen_separator(prior_body)
            and not tail.endswith((*SENTENCE_ENDS, ":", ";", "：", "；"))
            and not CITED_END.search(previous)
            and not guide_platform_labels(line)
            and not screen_symbols.key_prompt(line)
            and word_count >= 3
            and (lowercase_continuation or clause_continuation or hyphenated or CONTINUATION_END.search(tail)
                 or CONTINUED_ABBREVIATION.match(line) or wraps_technical_term(tail, line))
        )
        if wraps:
            paragraphs[-1] += ("" if hyphenated else " ") + line
        else:
            paragraphs.append(line)
        previous = line
    organized = []
    for paragraph in paragraphs:
        items = list(INLINE_ROMAN_ITEM.finditer(paragraph))
        if len(items) >= 3:
            lead = paragraph[:items[0].start()].rstrip()
            numbers = [item[1] for item in items]
            expected = ROMAN_ITEM_ORDER[:len(items)]
            declared = DECLARED_OUTLINE.search(lead)
            intact = numbers == expected and lead.endswith(":")
            # On a declared list, broken middle markers can still outline ordered clauses.
            # Display bullet markers in that case so the OCR guess is not shown as an index.
            corrupt = (declared and OUTLINE_COUNTS[declared[1].lower()] == len(items)
                       and numbers[0] == expected[0] and numbers[-1] == expected[-1])
            if intact or corrupt:
                organized.append(lead)
                stops = [item.start() for item in items[1:]] + [len(paragraph)]
                for item, stop in zip(items, stops):
                    part = OUTLINE_TRAILING_JOIN.sub("", paragraph[item.end():stop].strip())
                    organized.append((item[0] if intact else "• ") + part)
                continue
        organized.append(paragraph)
    return organized


def english_sentences(line):
    if not SENTENCE_BREAK.search(line):
        return [line]
    spans = [match.span() for match in PROTECTED_ENGLISH.finditer(line)]
    sentences = []
    start = 0
    for match in SENTENCE_BREAK.finditer(line):
        if any(left <= match.start() < right for left, right in spans):
            continue
        before_citations = line[start:match.start() + 1]
        if SHORT_ABBREVIATION.search(before_citations) and not CITED_END.search(line[start:match.end()].rstrip()):
            continue
        if len(ENGLISH_WORD.findall(before_citations)) < 2:
            continue
        sentences.append(line[start:match.end()].rstrip())
        start = match.end()
    return [*sentences, line[start:]]


def join_translated_sentences(sources, translations):
    if len(sources) == 1:
        return translations[0]
    return "".join(
        translated + (SENTENCE_MARKS.get(source[-1], " ") if translated and index < len(sources) - 1
                      and not CITED_END.search(source) and not translated.endswith((*SENTENCE_ENDS, "…")) else "")
        for index, (source, translated) in enumerate(zip(sources, translations))
    )


def reserved_ranges(line):
    return [match.span() for match in PROTECTED_ENGLISH.finditer(line)]


def has_screen_separator(line):
    return screen_symbols.has_separator(line) and bool(screen_symbols.separator_matches(line, reserved_ranges(line)))


def english_row(line):
    parts = []
    prefix = NUMBERED_PREFIX.match(line)
    if prefix and prefix.end() < len(line):
        label = prefix[0] if prefix[0][-1].isspace() else prefix[0] + " "
        parts.append(screen_symbols.Segment(label, True))
        line = line[prefix.end():]
    line = canonicalize_rendering_label(line)
    reserved = reserved_ranges(line)
    # OCR uses tabs between a menu label and its displayed value. A literal may also contain a tab.
    if "\t" not in line or screen_symbols.is_console_command(line):
        return parts + screen_symbols.split_labels(line, reserved)
    separators = [match for match in TAB_SEPARATOR.finditer(line)
                  if not any(start < match.end() and match.start() < end for start, end in reserved)]
    if not separators:
        return parts + screen_symbols.split_labels(line, reserved)
    start = 0
    for match in separators:
        cell = canonicalize_rendering_label(line[start:match.start()].strip())
        if cell:
            parts.extend(screen_symbols.split_labels(cell, reserved_ranges(cell)))
        parts.append(screen_symbols.Segment(match.group(), True))
        start = match.end()
    cell = canonicalize_rendering_label(line[start:].strip())
    if cell:
        parts.extend(screen_symbols.split_labels(cell, reserved_ranges(cell)))
    return parts


def span_parts(line, spans):
    fragments = []
    values = []
    end = 0
    for start, stop, value in sorted(spans, key=lambda span: (span[0], -span[1])):
        if start < end:
            continue
        fragments.append(line[end:start])
        values.append(value)
        end = stop
    fragments.append(line[end:])
    return fragments, values


def append_symbol_spans(line, spans, other_ranges=()):
    occupied = [(start, end) for start, end, _ in spans] + list(other_ranges)
    for match in screen_symbols.notation_matches(line):
        if not any(match.start() < end and match.end() > start for start, end in occupied):
            spans.append((match.start(), match.end(), match.group()))
            occupied.append(match.span())
    for match in screen_symbols.separator_matches(line, occupied):
        symbol = match.group().strip()
        start = match.start() + len(match.group()) - len(match.group().lstrip())
        spans.append((start, start + len(symbol), symbol))


def english_fragments(line, context):
    literal_spans = []
    name_spans = []
    measurements = screen_symbols.measurement_matches(line)
    for match in PROTECTED_ENGLISH.finditer(line):
        if match.group("version") and any(unit.start() <= match.start() and match.end() <= unit.end()
                                          for unit in measurements):
            continue
        value = match.group()
        is_name = any(match.group(kind) for kind in ("product", "mixed_case", "version", "abbreviation"))
        if match.group("product"):
            key = value.casefold()
            value = PRODUCT_CASE[key]
            if key in AMBIGUOUS_PRODUCTS:
                everyday_target, everyday_pattern = PRODUCT_COMMON_SENSES[key]
                if not SOFTWARE_CONTEXT.search(line):
                    if everyday_pattern.search(line):
                        value = everyday_target
                    elif line.strip().casefold() != key:
                        continue
        stop = match.end()
        if match.group("url") or match.group("path"):
            value = value.rstrip(".,;:!?")
            while value.endswith(")") and value.count(")") > value.count("("):
                value = value[:-1]
            stop = match.start() + len(value)
        spans = name_spans if is_name else literal_spans
        spans.append((match.start(), stop, value))

    for start, stop, target in screen_symbols.numeric_bounds(line):
        if not any(start < end and stop > begin for begin, end, _ in literal_spans + name_spans):
            literal_spans.append((start, stop, target))
    append_symbol_spans(line, literal_spans, ((start, stop) for start, stop, _ in name_spans))

    def overlaps(span, others):
        return any(span[0] < other[1] and span[1] > other[0] for other in others)

    requested_terms = locked_terms(line, context)
    requested_terms.extend((match.start(), match.end(), "果昔") for match in SMOOTHIE.finditer(line))
    terms = [span for span in requested_terms if not overlaps(span, literal_spans)]
    names = [span for span in name_spans if not overlaps(span, terms)]
    return span_parts(line, literal_spans + names + terms)


def join_fragments(fragments, protected):
    return "".join(fragment + value for fragment, value in zip(fragments, [*protected, ""]))


def screen_wording(source, normalized):
    if AUTH_CONTEXT.search(source) and not MANUAL_SIGN_IN.search(source):
        normalized = LOGIN_VERB.sub("log in", normalized)
    if re.search(r"\brun\s+`", source, re.I):
        normalized = INLINE_COMMAND.sub("execute", normalized)
    normalized = CLOSED_UNTIL_WEEKDAY.sub(r"\1 now and will reopen on ", normalized)
    normalized = SOURCE_CODE_ACTION.sub(r"\1source code", normalized)
    if PULL_REQUEST.search(source) and not MERGE_REQUEST.search(source):
        normalized = PULL_REQUEST.sub(lambda match: match.group().lower().replace("pull", "merge"), normalized)
    if REPOSITORY.search(source) and GIT_CONTEXT.search(source):
        normalized = STAR_REPOSITORY.sub(r"add \1 to your favorites", normalized)
        normalized = FORK_REPOSITORY.sub("create a copy of ", normalized)
    return normalized


def translated_wording(source, translation):
    if PULL_REQUEST.search(source) and not MERGE_REQUEST.search(source):
        translation = translation.replace("合并请求", "拉取请求")
    if REPOSITORY.search(source) and GIT_CONTEXT.search(source):
        if not re.search(r"\bregisters?\b", source, re.I):
            translation = translation.replace("寄存器", "仓库")
        if CLONE.search(source) and not OTHER_COPY.search(source):
            translation = translation.replace("复制", "克隆")
    if PRIVATE_API.search(source):
        translation = re.sub(r"私人\s*API", "私有 API", translation, flags=re.I)
    translation = CHINESE_COMMA.sub("，", translation)
    translation = CHINESE_PERIOD.sub("。", translation)
    source_words = [word.casefold() for word in ENGLISH_WORD.findall(source)]
    repeat = CHINESE_REPEAT.fullmatch(translation)
    if repeat and source_words and len(source_words) == len(set(source_words)):
        return repeat.group("phrase")
    return re.sub(r" +([，。！？、；：])", r"\1", translation)


class TranslationUnit(NamedTuple):
    source: str
    fragments: list[str]
    protected: list[str]
    masked: str
    direct: str | None
    references: str = ""


def prepare_english(line, context):
    references = ""
    if citation := CITED_END.search(line):
        references = citation["refs"]
        line = line[:citation.start() + 1]
    direct = line if screen_symbols.is_verbatim_line(line) else (
        screen_symbols.key_prompt(line) or exact_translation(line, context)
    )
    if direct is not None:
        return TranslationUnit(line, [], [], "", direct, references)
    working = preserve_literals(line, technology_source(line, context))
    fragments, protected = english_fragments(working, context)
    if not any(ENGLISH_WORD.search(fragment) for fragment in fragments):
        return TranslationUnit(line, fragments, protected, "", join_fragments(fragments, protected), references)

    label = UI_LABELS.get(line.lower())
    provider = LOGIN_PROVIDER.fullmatch(line.rstrip("."))
    if provider and len(protected) == 1 and provider.group(2).lower() == protected[0].lower():
        prefix = "登录" if provider.group(1).lower() == "to" else "使用"
        suffix = "" if prefix == "登录" else " 登录"
        label = f"{prefix} {protected[0]}{suffix}" + ("。" if line.endswith(".") else "")

    markers = [f"[A{index}]" for index in range(len(protected))]
    masked = normalize_english_line(join_fragments(fragments, markers))
    return TranslationUnit(line, fragments, protected, screen_wording(line, masked), label, references)


def restore_protected(unit, translation, marker=PLACEHOLDER):
    # An omitted or duplicated marker means the decoder did not preserve the source span.
    unused_marker = ALTERNATE_PLACEHOLDER if marker is PLACEHOLDER else PLACEHOLDER
    if unused_marker.search(translation):
        return None
    indices = [int(match.group(1)) for match in marker.finditer(translation)]
    if sorted(indices) != list(range(len(unit.protected))):
        return None
    return marker.sub(lambda match: unit.protected[int(match.group(1))], translation)


def natural_terms_intact(unit, translation):
    source_counts = Counter(term.casefold() for term in unit.protected)
    target_counts = Counter(match.group().casefold() for match in NATURAL_PATTERN.finditer(translation))
    return source_counts == target_counts


def recover_markers(units, outputs, failed):
    alternatives = [PLACEHOLDER.sub(lambda match: f"[X{match.group(1)}]", units[index].masked)
                    for index in failed]
    unresolved = []
    for index, translation in zip(failed, translate_lines(alternatives)):
        unit = units[index]
        translation = translated_wording(unit.source, translation)
        restored = restore_protected(unit, translation, ALTERNATE_PLACEHOLDER)
        if restored is None:
            unresolved.append(index)
        else:
            outputs[index] = restored
    return unresolved


def verbatim_parts(text):
    return tuple(
        value for line in text.splitlines()
        for value in ([line] if screen_symbols.is_console_command(line) else
                      [match.group() for match in PROTECTED_ENGLISH.finditer(line)
                       if not any(match.group(kind) for kind in ("product", "mixed_case", "version", "abbreviation"))])
    )


def preserve_literals(text, formatted):
    return formatted if text == formatted or verbatim_parts(text) == verbatim_parts(formatted) else text


def finish_unit(unit, output, context):
    output = preserve_literals(output, technology_target(unit.source, rendering_target(unit.source, output, context), context))
    if unit.references:
        mark = SENTENCE_MARKS[unit.source[-1]]
        return output.rstrip(".!?。！？") + mark + unit.references
    return output


def display_metadata(lines):
    direct = {}
    for index, line in enumerate(lines):
        if stats := VIDEO_STATS.fullmatch(line):
            unit = AGE_UNITS[stats["unit"].lower()]
            direct[line] = f'{stats["views"]} 次观看 · {stats["count"]} {unit}前'
            if index + 1 < len(lines) and VIDEO_CHANNEL.fullmatch(channel := lines[index + 1]):
                direct[channel] = channel
            continue
        submitted = SUBMITTED_DATE.fullmatch(line)
        if not submitted:
            continue
        day, month_name, year = submitted.groups()
        month = ENGLISH_MONTHS.get(month_name.lower())
        if month is None:
            continue
        try:
            submitted_date = date(int(year), month, int(day))
        except ValueError:
            continue
        direct[line] = f"［提交于 {submitted_date.year} 年 {month} 月 {submitted_date.day} 日］"
    if direct:
        for line in lines:
            parts = [part.strip() for part in line.split(",")]
            if (len(parts) >= 4 and all(AUTHOR_NAME.fullmatch(part) for part in parts)
                    and sum(" " in part for part in parts) >= len(parts) - 2):
                direct[line] = line

    file_rows = [(line, match["name"]) for line in lines if (match := FILE_LIST_ROW.match(line))]
    if len(file_rows) >= 3 and sum(bool(FILE_LIST_IDENTIFIER.search(name)) for _, name in file_rows) >= 2:
        direct.update((line, line) for line, _ in file_rows)
    return direct


def translate_english(text):
    text = clarify_web_relations(text)
    if direct := translate_structured_crop(text):
        return direct
    text = preserve_literals(text, canonicalize_english(text))
    lines = english_paragraphs(text)
    metadata = display_metadata(lines)
    rows = [english_row(line) for line in lines]
    labels = [piece.text for row in rows if len(row) > 1 for piece in row if not piece.literal]
    context = build_context("\n".join([text, *labels]))
    groups = []
    units = []
    for line, row in zip(lines, rows):
        direct = metadata.get(line) or screen_symbols.key_prompt(line) or exact_translation(line, context)
        if direct is not None or screen_symbols.is_verbatim_line(line):
            groups.append([[line]])
            units.append(TranslationUnit(line, [], [], "", line if direct is None else direct))
            continue
        group = []
        for piece in row:
            label = screen_symbols.ui_label(piece.text) if len(row) > 1 and not piece.literal else None
            if label is None and context.rendering and "\t" in line and SHORT_UPPER_LABEL.fullmatch(piece.text):
                label = piece.text
            if piece.literal or label is not None:
                group.append([piece.text])
                units.append(TranslationUnit(piece.text, [], [], "", piece.text if label is None else label))
            else:
                source = rendering_source(piece.text, context)
                if context.development or context.account_guide:
                    source = ACCOUNT_SUBJECT_CONTINUATION.sub(r"\1, was \2", source)
                    source = ACCOUNT_REPAIR_LEAD.sub(r"\1. Since", source)
                sentences = english_sentences(preserve_literals(piece.text, source))
                group.append(sentences)
                units.extend(prepare_english(sentence, context) for sentence in sentences)
        groups.append(group)
    # Keep established Latin spellings in context when the decoder can copy them accurately.
    natural = [unit.direct is None and bool(unit.protected) and
               all(term.casefold() in NATURAL_CASE for term in unit.protected) for unit in units]
    input_lines = []
    for unit, has_name in zip(units, natural):
        source = "" if unit.direct is not None else unit.masked
        if has_name:
            source = ISSUE_ACTION.sub(r"\1GitHub \2",
                PLACEHOLDER.sub(lambda match: unit.protected[int(match.group(1))], source))
        input_lines.append(source)
    outputs = translate_lines(input_lines)
    retry = [index for index, has_name in enumerate(natural)
             if has_name and not natural_terms_intact(units[index], outputs[index])]
    for index, translation in zip(retry, translate_lines([units[index].masked for index in retry])):
        outputs[index] = translation
        natural[index] = False

    failed = []
    for index, (unit, output, has_name) in enumerate(zip(units, outputs, natural)):
        if unit.direct is not None:
            outputs[index] = unit.direct
            continue
        output = translated_wording(unit.source, output)
        restored = NATURAL_PATTERN.sub(lambda match: NATURAL_CASE[match.group().casefold()], output) \
            if has_name else restore_protected(unit, output)
        if restored is None:
            failed.append(index)
        else:
            outputs[index] = restored

    unresolved = recover_markers(units, outputs, failed)
    # Isolated grammar words are poor model inputs when both full-sentence attempts fail.
    fragments = [fragment.strip() for index in unresolved for fragment in units[index].fragments]
    decoded = iter(translate_lines([s if ENGLISH_WORD.search(s) and s.casefold() not in FRAGMENT_WORDS
                                   else "" for s in fragments]))
    for index in unresolved:
        unit = units[index]
        translated_fragments = []
        for fragment in unit.fragments:
            decoded_fragment = next(decoded)
            key = fragment.strip().casefold()
            if key in FRAGMENT_WORDS:
                words = FRAGMENT_WORDS[key]
                translated_fragments.append(" " + words + " " if words else " ")
                continue
            if decoded_fragment:
                words = translated_wording(unit.source, decoded_fragment)
                translated_fragments.append(" " + words + " ")
            else:
                translated_fragments.append(fragment)
        outputs[index] = join_fragments(translated_fragments, unit.protected).strip()
    translated_sentences = (finish_unit(unit, output, context) for unit, output in zip(units, outputs))
    return "\n".join("".join(join_translated_sentences(segment, [next(translated_sentences) for _ in segment])
                             for segment in group) for group in groups)


@lru_cache(maxsize=128)
def translate(text):
    model = candidate_model()
    if model is not None and text:
        return model.translate(text)
    return translate_english(text)


@lru_cache(maxsize=1)
def candidate_model():
    if os.environ.get("SCREEN_TRANSLATION_ENABLE_CANDIDATE_TIERS") != "1":
        return None
    if tier := os.environ.get("SCREEN_TRANSLATION_MODEL_TIER"):
        from offline_models import LocalModel

        return LocalModel(tier, os.environ.get("SCREEN_TRANSLATION_MODEL_PATH", ""),
                          os.environ.get("SCREEN_TRANSLATION_LLAMA_SERVER", ""))
    return None


def screen_layout(text, layout):
    context = build_context(text)
    # Match whole emitted lines. A later OCR repair can change the wording; stale
    # coordinates must never be used to bind that repaired text to a different line.
    counts = Counter(re.split(r"[\t\n]", text))
    blocks = []
    for source, spans in layout:
        if counts[source] != 1 or not 2 <= len(source) <= 1500 or not ENGLISH_WORD.search(source):
            continue
        blocks.append({
            "source": source,
            "exact": exact_translation(source, context) if len(spans) == 1 and len(source) <= 100 else None,
            "spans": [{"source": box.text, "left": int(box.left), "top": int(box.top),
                       "right": int(box.right), "bottom": int(box.bottom)} for box in spans],
        })
        if len(blocks) == 96:
            break
    return blocks


def ocr_request(request, command):
    try:
        from english_ocr import OcrError, read_english, read_mapped_english, warm_english
    except (ImportError, OSError) as error:
        print(error, file=sys.stderr)
        raise TranslationError("英文识别组件无法启动。") from error

    try:
        if command == "warm_ocr":
            warm_english()
            return {"ready": True}
        if command == "ocr_map":
            if request.get("layout") is True:
                layout = []
                text = read_mapped_english(request.get("name"), request.get("width"), request.get("height"), layout)
                return {"text": text, "layout": screen_layout(text, layout)}
            return {"text": read_mapped_english(request.get("name"), request.get("width"), request.get("height"))}

        image = request.pop("image", None)
        if not isinstance(image, str) or not image:
            raise TranslationError("识别请求缺少截图。")
        if len(image) > MAX_SCREENSHOT_BASE64_LENGTH:
            raise TranslationError("截图尺寸超出本地识别范围。")
        try:
            png = binascii.a2b_base64(image, strict_mode=True)
        except ValueError as error:
            raise TranslationError("截图格式有误。") from error
        del image
        if request.get("layout") is True:
            layout = []
            text = read_english(png, layout)
            return {"text": text, "layout": screen_layout(text, layout)}
        if request.get("measure_ocr") is True:
            started, cpu = perf_counter(), process_time()
            text = read_english(png)
            timing = {"wall_ms": (perf_counter() - started) * 1000, "cpu_ms": (process_time() - cpu) * 1000}
            from english_ocr import _engine as ocr_engine

            engine = ocr_engine()
            timing.update(dml_boxes_total=engine.short_recognitions, dml_failed=engine.short_recognizer_failed)
            if os.environ.get("SCREEN_TRANSLATION_DML_BATCH") in ("2", "4"):
                timing.update(dml_batches_total=engine.short_batch_runs, dml_batch_failed=engine.short_batch_failed)
            return {"text": text, "ocr_timing": timing}
        return {"text": read_english(png)}
    except OcrError as error:
        raise TranslationError(str(error)) from error


def handle_request(request):
    if not isinstance(request, dict):
        raise TranslationError("翻译请求格式有误。")
    command = request.get("command", "translate")
    if command == "shutdown":
        close_candidate_model()
        return {"ready": True}
    if command in ("ocr", "ocr_map", "warm_ocr"):
        return ocr_request(request, command)

    if request.get("language") != "en":
        raise TranslationError("目前只支持离线英译中。")
    if command == "warmup":
        started = perf_counter()
        model = candidate_model()
        performance = {"worker_init_ms": _worker_init_ms,
                       "model_resolve_ms": round((perf_counter() - started) * 1000, 2)}
        if model is None:
            started = perf_counter()
            load_model()
            performance["model_load_ms"] = round((perf_counter() - started) * 1000, 2)
        else:
            from offline_models import ModelError

            try:
                model.start()
            except Exception as error:
                print(type(error).__name__, file=sys.stderr)
                message = str(error) if isinstance(error, ModelError) else "离线翻译失败，请重试。"
                return {"error": message, "performance": performance | (model.last_startup or {})}
            performance.update(model.last_startup or {"model_load_ms": 0, "start_attempts": 0})
        return {"ready": True, "performance": performance}
    if command != "translate":
        raise TranslationError("不支持此翻译命令。")

    text = request.get("text")
    if not isinstance(text, str):
        raise TranslationError("翻译请求缺少文字内容。")

    model = candidate_model()
    if model is None:
        return {"text": translate(text.strip())}

    from offline_models import ModelError, TranslationCancelled, cancellation_signal

    def timed_result(**result):
        performance = model.last_performance
        if performance is not None and performance.get("start_attempts"):
            performance["worker_init_ms"] = _worker_init_ms
        return dict(result, performance=performance)

    model.last_performance = None
    include_alignment = request.get("align") is True
    try:
        source = text.strip()
        with cancellation_signal(request.get("cancel_event")) as cancelled:
            value = (model.translate(source, cancelled, include_alignment=include_alignment)
                     if include_alignment or cancelled is not None else translate(source))
        reply = timed_result(text=value)
        if include_alignment and model.last_alignment:
            reply["aligned"] = model.last_alignment
        return reply
    except TranslationCancelled:
        return {"status": "cancelled"}
    except ModelError as error:
        if error.partial:
            reply = timed_result(text=error.partial, status="partial")
            if include_alignment:
                if error.aligned:
                    reply["aligned"] = error.aligned
                if error.verified_text:
                    reply["verified_text"] = error.verified_text
                if error.verified_blocks is not None:
                    reply["verified_blocks"] = error.verified_blocks
                    reply["failed_blocks"] = error.failed_blocks
                    reply["preserved_blocks"] = error.preserved_blocks
            return reply
        return timed_result(error=str(error))


def disable_legacy_extension_points():
    if sys.platform != "win32":
        return

    # The worker has no windows or UI hooks. Keep desktop overlays out of its native libraries.
    import ctypes

    try:
        set_policy = ctypes.WinDLL("kernel32", use_last_error=True).SetProcessMitigationPolicy
        set_policy.argtypes = (ctypes.c_int, ctypes.c_void_p, ctypes.c_size_t)
        set_policy.restype = ctypes.c_int
        disable_extension_points = ctypes.c_uint32(1)
        process_extension_point_disable_policy = 6
        if not set_policy(
            process_extension_point_disable_policy,
            ctypes.byref(disable_extension_points),
            ctypes.sizeof(disable_extension_points),
        ):
            print(f"Unable to disable legacy extension points: {ctypes.get_last_error()}", file=sys.stderr)
    except (AttributeError, OSError) as error:
        print(error, file=sys.stderr)


def close_candidate_model():
    if candidate_model.cache_info().currsize:
        model = candidate_model()
        if model is not None:
            model.close()


def serve():
    for line in sys.stdin.buffer:
        stop = False
        try:
            try:
                request = json.loads(line)
            finally:
                del line
            stop = isinstance(request, dict) and request.get("command") == "shutdown"
            response = handle_request(request)
        except (json.JSONDecodeError, UnicodeDecodeError):
            response = {"error": "翻译请求格式有误。"}
        except TranslationError as error:
            response = {"error": str(error)}
        except Exception as error:
            print(type(error).__name__, file=sys.stderr)
            from offline_models import ModelError

            response = {"error": str(error) if isinstance(error, ModelError) else "离线翻译失败，请重试。"}
        output = json.dumps(response, ensure_ascii=False) + "\n"
        sys.stdout.buffer.write(output.encode("utf-8"))
        sys.stdout.buffer.flush()
        if stop:
            return


def main():
    global _worker_init_ms
    disable_legacy_extension_points()
    # OCR uses NumPy elementwise operations. The default BLAS pool allocates a scratch buffer per CPU.
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    os.environ["OPENCV_OPENCL_RUNTIME"] = "disabled"
    _worker_init_ms = round((perf_counter() - _script_entered) * 1000, 2)
    try:
        serve()
    finally:
        close_candidate_model()


if __name__ == "__main__":
    # The candidate layout reuses this worker's text preparation functions.
    sys.modules.setdefault("translate", sys.modules[__name__])
    main()
