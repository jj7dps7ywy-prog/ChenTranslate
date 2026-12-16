"""Flag a few explicit English-to-Chinese semantic contradictions for a retry."""

from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
import re
from typing import NamedTuple
from unicodedata import normalize

from screen_symbols import MONTH_NUMBERS, numeric_bounds


class FidelityIssue(NamedTuple):
    code: str
    source: str
    instruction: str


class Quantity(NamedTuple):
    unit: str
    value: Decimal
    start: int
    end: int


def _alternatives(words):
    return "|".join(map(re.escape, sorted(words, key=len, reverse=True)))


_SMALL = dict(zip(("one two three four five six seven eight nine ten eleven twelve thirteen "
                   "fourteen fifteen sixteen seventeen eighteen nineteen").split(), range(1, 20)))
_GROUP_YEARS = re.compile(
    rf"\b(?P<groups>{_alternatives(_SMALL)}|a)[ -]?(?P<unit>score|dozen)"
    rf"(?:[ -]+and[ -]+(?P<extra>{_alternatives(_SMALL)}))?[ -]+years?\s+(?P<when>ago|earlier|later)\b", re.I)
_ZH_DIGITS = dict(zip("零一二三四五六七八九", range(10)), 两=2, 〇=0)
_ZH_YEAR_OFFSET = re.compile(r"(?<![0-9〇零一二两三四五六七八九十百])"
                             r"([0-9]{1,4}|[〇零一二两三四五六七八九十百]{1,8})\s*[年载]\s*(?:以|之)?([前后])")


def counted_year_offsets(source):
    lower = source.lower()
    if "score" not in lower and "dozen" not in lower:
        return
    for match in _GROUP_YEARS.finditer(_clean(source)):
        count = _SMALL.get(match["groups"].lower(), 1)
        count *= 20 if match["unit"].lower() == "score" else 12
        count += _SMALL.get((match["extra"] or "").lower(), 0)
        yield match[0], count, "后" if match["when"].lower() == "later" else "前"


def _chinese_count(text):
    if text.isascii():
        return int(text)
    if not any(c in "十百" for c in text):
        return int("".join(str(_ZH_DIGITS[c]) for c in text))
    total, digit = 0, None
    for char in text:
        if char in "十百":
            total += (1 if digit is None else digit) * (10 if char == "十" else 100)
            digit = None
        else:
            digit = _ZH_DIGITS[char]
    return total + (digit or 0)


def _counted_year_issues(source, target):
    facts = list(counted_year_offsets(source))
    if not facts:
        return
    available = Counter((_chinese_count(m[1]), m[2]) for m in _ZH_YEAR_OFFSET.finditer(target))
    for phrase, count, direction in facts:
        if available[count, direction] > 0:
            available[count, direction] -= 1
        else:
            yield FidelityIssue("counted_years", phrase, f"请将 {phrase} 的准确年数和方向译为“{count} 年{direction}”。")


_FORMATTING = str.maketrans({"−": "-", "‑": "-", "–": "-", "’": "'"})
_LITERALS = re.compile(r"`[^`\n]*`|https?://[^\s<>]+")
_KANA_OR_HANGUL = re.compile(r"[\u3041-\u3096\u30a1-\u30fa\u1100-\u11ff\u3130-\u318f\uac00-\ud7af]+")
_NUMBER = r"[+-]?(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?"
_UNITS = {
    "%": "%|percent|per cent",
    "‰": "‰|per mille",
    "fps": "fps|帧每秒|帧/秒",
    "pt": "pt",
    "px": "px|像素",
    "lx": "lx|lux|勒克斯",
    "B": "B|字节",
    "KB": "KB|kB|千字节",
    "MB": "MB|兆字节",
    "GB": "GB|吉字节",
    "TB": "TB|太字节",
    "KiB": "KiB",
    "MiB": "MiB",
    "GiB": "GiB",
    "TiB": "TiB",
    "kB/s": "kB/s|KB/s",
    "MB/s": "MB/s",
    "GB/s": "GB/s",
    "KiB/s": "KiB/s",
    "MiB/s": "MiB/s",
    "GiB/s": "GiB/s",
    "°C": "°C|° C|摄氏度",
    "°F": "°F|° F|华氏度",
    "ms": "ms|millisecond|milliseconds|毫秒",
    "s": "s|second|seconds|秒",
    "min": "min|mins|minute|minutes|分钟",
    "h": "h|hr|hrs|hour|hours|小时",
    "USD": "USD|美元|美金",
    "EUR": "EUR|欧元",
    "GBP": "GBP|英镑",
}
_UNIT_NAMES = {alias: unit for unit, variants in _UNITS.items() for alias in variants.split("|")}
_CURRENCY = {"$": "USD", "€": "EUR", "£": "GBP"}
_UNIT_FAMILIES = (
    {"ms", "s", "min", "h"}, {"USD", "EUR", "GBP"}, {"pt", "px"},
    {"B", "KB", "MB", "GB", "TB", "KiB", "MiB", "GiB", "TiB"},
    {"kB/s", "MB/s", "GB/s", "KiB/s", "MiB/s", "GiB/s"}, {"°C", "°F"},
)
_EXACT_UNITS = frozenset({"kB/s", "MB/s", "GB/s", "KiB/s", "MiB/s", "GiB/s", "°C", "°F", "lx"})
_QUANTITY = re.compile(
    rf"(?<![A-Za-z0-9_.])(?<![0-9],)(?:"
    rf"(?P<sign>[+-]?)(?P<currency>[$€£])[ \t]*(?P<cash>{_NUMBER})"
    rf"|百分之[ \t]*(?P<percent>{_NUMBER})"
    rf"|(?P<value>{_NUMBER})[ \t]*(?P<unit>{_alternatives(_UNIT_NAMES)}))"
    r"(?![A-Za-z0-9_%‰]|[.,][0-9]|/[A-Za-z])"
)

_RELATION_PHRASES = {
    "lt": "严格低于|低于|小于|少于|不到|不足|<",
    "le": "不高于|不超过|不大于|不多于|不得超过|不得高于|不能超过|不要超过|"
          "最高|最多|至多|至多为|最多为|小于等于|小于或等于|低于或等于|≤|<=",
    "gt": "严格高于|高于|大于|多于|超过|>",
    "ge": "不低于|不小于|不少于|不得低于|不能低于|不要低于|"
          "至少|最少|至少为|至少达到|最低|大于等于|大于或等于|高于或等于|≥|>=",
}
_RELATIONS = {phrase: kind for kind, phrases in _RELATION_PHRASES.items() for phrase in phrases.split("|")}
_PREFIX = re.compile(rf"(?P<kind>{_alternatives(_RELATIONS)})(?:为|是|达到|允许|可使用|可分配)?[ \t]*$")
_SUFFIX = re.compile(r"^[ \t]*(?P<kind>及以下|以下|以内|或更低|及以上|以上|或更高)")
_SUFFIX_RELATIONS = {"及以下": "le", "以下": "le", "以内": "le", "或更低": "le",
                     "及以上": "ge", "以上": "ge", "或更高": "ge"}
_BOUND_MEANINGS = {"lt": "strictly below", "le": "at most (inclusive)", "gt": "strictly above",
                   "ge": "at least (inclusive)"}
_EN_NEGATION = re.compile(r"\b(?:not|never|cannot|don't|doesn't|avoid|prevent)\b[^.;!?\n]{0,24}$", re.I)
_ZH_BRANCH = re.compile(r"如果|若|一旦|除非|否则|只要|惟有|当.{0,14}时")
_ZH_NEGATION = re.compile(r"(?:不|未|非|勿|无需|无须)[^，,。；;!?\n]{0,6}$")
_EN_CHANGE_FROM = re.compile(
    r"\b(?:chang(?:e|es|ed)|mov(?:e|es|ed)|rais(?:e|es|ed)|lower(?:s|ed)?|"
    r"(?:increas|decreas|reduc)(?:e|es|ed)|drop(?:s|ped)?|ris(?:e|es)|rose|grow(?:s)?|grew|fell|"
    rf"went (?:up|down))(?:[ \t]+by[ \t]+{_NUMBER}[ \t]*(?:{_alternatives(_UNIT_NAMES)})?,?)?"
    r"[ \t]+from[ \t]*$", re.I,
)
_EN_CHANGE_TO = re.compile(r"[ \t]+to[ \t]+", re.I)
_ZH_CHANGE_FROM = re.compile(r"(?:从|由|自)[ \t]*$")
_ZH_CHANGE_TO = re.compile(r"[ \t]*(?:(?:增(?:加|长)?|降(?:低)?|升|减(?:少)?|上升|下降|变|调整|改)(?:到|至)|到|至)[ \t]*")

_ISO_DATE = re.compile(
    r"(?<![A-Za-z0-9_/])(?P<year>[12][0-9]{3})(?:"
    r"-(?P<m>[0-9]{1,2})-(?P<d>[0-9]{1,2})|/(?P<slash_month>[0-9]{1,2})/(?P<slash_day>[0-9]{1,2})"
    r"|[ \t]*年[ \t]*(?P<cn_month>[0-9]{1,2})[ \t]*月[ \t]*(?P<cn_day>[0-9]{1,2})[ \t]*[日号])"
    r"(?![A-Za-z0-9_/-])"
)
_NAMED_DATE = re.compile(
    rf"\b(?P<month>{_alternatives(MONTH_NUMBERS)})\.?[ \t]+(?P<day>[0-9]{{1,2}})"
    r",?[ \t]+(?P<year>[12][0-9]{3})\b", re.I,
)
_MALFORMED_DAY = re.compile(
    rf"\b(?:{_alternatives(MONTH_NUMBERS)})\.?[ \t]+(?P<day>[0-9]{{2,4}}),[ \t]*[12][0-9]{{3}}\b", re.I,
)
_ARCHIVE_SOURCE_CUE = re.compile(
    r"\b(?:archiv\w*|retriev\w*|access\w*|sav(?:e|es|ed|ing)|stor(?:e|es|ed|ing)|"
    r"cached?|mirror\w*|snapshot\w*|wayback|preserv\w*|captur\w*)\b|"
    r"(?<![0-9])[12][0-9]{3}(?![0-9])|(?<![0-9])[0-9]{1,2}[/.-][0-9]{1,2}[/.-][0-9]{1,2}(?![0-9])|"
    r"存档|归档|访问|检索",
    re.I,
)
_ZH_ARCHIVE_EVENT = r"(?:存档|归档|封存|检索|查阅|访问|抓取)"
_ZH_ARCHIVE_DATE_HEAD = re.compile(rf"{_ZH_ARCHIVE_EVENT}(?:日期|时间)?(?:于|为|是|:)?[ \t]*$")
_ZH_ARCHIVE_DATE_TAIL = re.compile(rf"^[ \t]*(?:已|被|的)?{_ZH_ARCHIVE_EVENT}")
_REF_LABELS = {
    "order": "订单编号|订单号|订单ID",
    "ticket": "工单编号|工单号|票据编号|票号",
    "case": "案件编号|案件号|案例编号|案例号",
    "reference": "参考编号|参考号|参考代码",
    "build": "构建编号|构建号|构建ID",
}
_ZH_REF_LABELS = {alias: label for label, variants in _REF_LABELS.items() for alias in variants.split("|")}
_REF_VALUE = r"[A-Za-z0-9]+(?:[-_.][A-Za-z0-9]+)*"
_EN_REFERENCE = re.compile(
    rf"^(?P<label>{_alternatives(_REF_LABELS)})[ \t]+(?:id|number)[ \t]*[:#][ \t]*(?P<value>{_REF_VALUE})[.!]?$",
    re.I,
)
_ZH_REFERENCE = re.compile(
    rf"^(?P<label>{_alternatives(_ZH_REF_LABELS)})[ \t]*[:#][ \t]*(?P<value>{_REF_VALUE})[。.!]?$"
)
_EN_STATE = re.compile(r"^[a-z][a-z0-9 -]{1,35}:[ \t]*(?P<state>on|off|enabled|disabled)[.!]?$", re.I)
_STATE_NAMES = {
    "on": True, "enabled": True, "开启": True, "启用": True, "打开": True, "已启用": True, "已开启": True,
    "off": False, "disabled": False, "关闭": False, "禁用": False, "停用": False, "已关闭": False, "已禁用": False,
}
_ZH_STATE = re.compile(
    rf"^[\u3400-\u9FFFa-z0-9 -]{{2,35}}:[ \t]*(?P<state>{_alternatives(_STATE_NAMES)})[。.!]?$", re.I,
)

_ACTIONS = {
    "delete": "删除|移除|删掉",
    "copy": "复制|拷贝",
    "move": "移动|移走|挪动",
    "select": "选择|选中|选取",
    "export": "导出",
    "import": "导入",
    "archive": "归档|存档",
    "restore": "恢复|还原",
    "enable": "启用|开启|启动|激活",
    "disable": "禁用|停用|关闭",
    "cancel": "取消",
    "save": "保存",
    "download": "下载",
    "upload": "上传",
    "hide": "隐藏",
    "show": "显示|展示",
}
_OBJECTS = {
    "items": "项目|条目|项",
    "files": "文件|档案",
    "folders": "文件夹|目录",
    "photos": "照片",
    "images": "图片|图像",
    "messages": "消息",
    "records": "记录",
    "rows": "行|数据行",
    "columns": "列|数据列",
    "layers": "图层",
    "accounts": "账户|账号|帐户|帐号",
    "devices": "设备",
    "tasks": "任务",
    "settings": "设置|设定",
    "options": "选项",
}
_ACTION_NAMES = {alias: key for key, variants in _ACTIONS.items() for alias in variants.split("|")}
_OBJECT_NAMES = {alias: key for key, variants in _OBJECTS.items() for alias in variants.split("|")}
_EN_OBJECTS = {label: key for key in _OBJECTS for label in (key, key.removesuffix("s"))}
_OPPOSITE_ACTIONS = ({"enable", "disable"}, {"show", "hide"})
_EN_SELECTION = r"(?:selected|checked|ticked|unselected|unchecked|unticked)"
_EN_COMMAND = re.compile(
    rf"^(?:please )?(?P<neg>do not |don't |never )?(?:only )?(?P<verb>{_alternatives(_ACTIONS)}) "
    rf"(?:(?:only )?(?P<scope>all (?:of )?(?:the )?{_EN_SELECTION}|(?:the )?{_EN_SELECTION}|all(?: the)?|every) "
    rf"|(?:only )?the )?(?P<object>{_alternatives(_EN_OBJECTS)})(?: only)?[.!]?$",
    re.I,
)
_ZH_SELECTED = r"(?:已?选中|已?选定|已选|所选|已?勾选|打勾)"
_ZH_UNSELECTED = r"(?:(?:未被?|没有被?)(?:选中|选定|勾选|打勾)|未选)"
_ZH_SELECTION = rf"(?:{_ZH_UNSELECTED}|{_ZH_SELECTED})"
_ZH_SCOPE = rf"(?:所有|全部|每个)(?:的)?(?:{_ZH_SELECTION}(?:的)?)?|{_ZH_SELECTION}(?:的)?"
_ZH_MODAL = r"(?:(?P<neg>不要|请勿|切勿|不能|不得|禁止|勿|别)|请|务必|必须|一定要|应当)?"
_ZH_FOCUS = r"(?:仅|只需|只能|只)?"
_ZH_OBJECT = rf"(?P<scope>{_ZH_SCOPE})?(?P<object>{_alternatives(_OBJECT_NAMES)})"
_ZH_ACTION = rf"(?P<verb>{_alternatives(_ACTION_NAMES)})"
_ZH_COMMAND = (
    re.compile(rf"^{_ZH_MODAL}{_ZH_FOCUS}{_ZH_ACTION}{_ZH_OBJECT}[。.!]?$"),
    re.compile(rf"^{_ZH_MODAL}{_ZH_FOCUS}(?:将|把){_ZH_OBJECT}{_ZH_ACTION}[。.!]?$"),
)
_HAN_SPACE = re.compile(r"(?<=[\u3400-\u9FFF])[ \t]+(?=[\u3400-\u9FFF])")


def _clean(text):
    text = normalize("NFKC", text).translate(_FORMATTING)
    return _LITERALS.sub(lambda match: " " * len(match[0]), text)


def _quantities(text):
    by_unit = defaultdict(list)
    for match in _QUANTITY.finditer(text):
        if match["cash"]:
            unit = _CURRENCY[match["currency"]]
            raw = match["sign"] + match["cash"] if not match["cash"].startswith(("+", "-")) else match["cash"]
        elif match["percent"]:
            unit, raw = "%", match["percent"]
        else:
            unit, raw = _UNIT_NAMES[match["unit"]], match["value"]
        by_unit[unit].append(Quantity(unit, Decimal(raw.replace(",", "")), *match.span()))
    return by_unit


def _target_bound(target, quantity):
    before = target[max(0, quantity.start - 28):quantity.start]
    after = target[quantity.end:quantity.end + 14]
    if _ZH_BRANCH.search(before + after) or re.match(r"\s*(?:的)?(?:时|则)", after):
        return None
    prefix, suffix = _PREFIX.search(before), _SUFFIX.match(after)
    if prefix and not _ZH_NEGATION.search(before[:prefix.start()]):
        return _RELATIONS[prefix["kind"]]
    if suffix and not _ZH_NEGATION.search(before):
        return _SUFFIX_RELATIONS[suffix["kind"]]
    return None


def _quantity_range(text, numbers, opener, bridge):
    pairs = sorted(numbers, key=lambda number: number.start)
    matches = [
        (left, right)
        for left, right in zip(pairs, pairs[1:])
        if left.unit == right.unit
        and bridge.fullmatch(text[left.end:right.start])
        and opener.search(text[max(0, left.start - 68):left.start])
    ]
    return matches[0] if len(matches) == 1 else None


def _numeric_issues(source, target):
    source_values, target_values = _quantities(source), _quantities(target)
    for unit, values in source_values.items():
        outputs = target_values.get(unit, ())
        if len(values) == len(outputs) == 1 and values[0].value != outputs[0].value:
            part = source[values[0].start:values[0].end]
            yield FidelityIssue("quantity_changed", part, f"Keep the exact quantity {part} from the source.")
        if unit in _EXACT_UNITS and not outputs:
            # The recognizable measurement is missing, even if the value
            # reappears without its unit elsewhere in the translation.
            part = source[values[0].start:values[0].end]
            yield FidelityIssue("measurement_missing", part, f"Keep both the number and the unit as written in {part}.")

    original_units = [number for values in source_values.values() for number in values]
    translated_units = [number for values in target_values.values() for number in values]
    original_range = _quantity_range(source, original_units, _EN_CHANGE_FROM, _EN_CHANGE_TO)
    if original_range:
        translated_range = _quantity_range(target, translated_units, _ZH_CHANGE_FROM, _ZH_CHANGE_TO)
        if translated_range and original_range[0].unit == translated_range[0].unit:
            left, right = original_range
            if (left.value, right.value) != tuple(number.value for number in translated_range):
                start, end = source[left.start:left.end], source[right.start:right.end]
                part = source[left.start:right.end]
                yield FidelityIssue("range_endpoints_changed", part, f"The original value is {start}; the final value is {end}.")

    if len(original_units) == len(translated_units) == 1:
        original, translated = original_units[0], translated_units[0]
        if (original.value and original.value == translated.value and original.unit != translated.unit
                and any({original.unit, translated.unit} <= family for family in _UNIT_FAMILIES)):
            part = source[original.start:original.end]
            yield FidelityIssue("unit_changed", part, f"Keep both the number and the unit as written in {part}.")

    for left, right, canonical in numeric_bounds(source):
        if _EN_NEGATION.search(source[max(0, left - 26):left]):
            continue
        operator, amount = canonical.split(" ", 1)
        original_values = _quantities(amount)
        if len(original_values) != 1:
            continue
        unit, value = next(iter(original_values.items()))
        expected = value[0].value
        outputs = [number for number in target_values.get(unit, ()) if number.value == expected]
        if len(outputs) != 1 or sum(number.value == expected for number in source_values[unit]) != 1:
            continue
        seen = _target_bound(target, outputs[0])
        if seen and seen != _RELATIONS[operator]:
            part = source[left:right]
            meaning = _BOUND_MEANINGS[_RELATIONS[operator]]
            yield FidelityIssue("bound_changed", part, f"Keep the original comparison: {meaning} {amount}.")


def _date_values(text):
    found = []
    for item in _ISO_DATE.finditer(text):
        try:
            day = date(
                int(item["year"]),
                int(item["m"] or item["slash_month"] or item["cn_month"]),
                int(item["d"] or item["slash_day"] or item["cn_day"]),
            )
        except ValueError:
            continue
        found.append((day, item))
    for item in _NAMED_DATE.finditer(text):
        try:
            day = date(int(item["year"]), MONTH_NUMBERS[item["month"].lower()], int(item["day"]))
        except ValueError:
            continue
        found.append((day, item))
    return found


def _reference_issues(source, target):
    for match in _MALFORMED_DAY.finditer(source):
        if not 1 <= int(match["day"]) <= 31:
            yield FidelityIssue("unreadable_calendar_day", match[0], "The English day is unclear. Keep it in the source.")
    dates, translated_dates = _date_values(source), _date_values(target)
    if len(dates) == len(translated_dates) == 1 and dates[0][0] != translated_dates[0][0]:
        value = dates[0][1][0]
        yield FidelityIssue("date_changed", value, f"Preserve the exact calendar date {value}.")
    if translated_dates and not dates and not _ARCHIVE_SOURCE_CUE.search(source) and any(
        _ZH_ARCHIVE_DATE_HEAD.search(target[max(0, item.start() - 16):item.start()])
        or _ZH_ARCHIVE_DATE_TAIL.match(target[item.end():item.end() + 12])
        for _, item in translated_dates
    ):
        yield FidelityIssue("archive_date_added", source, "Do not add an archive or access date absent from the source.")

    original_ref = _EN_REFERENCE.fullmatch(source)
    translated_ref = _ZH_REFERENCE.fullmatch(target)
    if original_ref and translated_ref and original_ref["label"].lower() == _ZH_REF_LABELS[translated_ref["label"]]:
        value = original_ref["value"]
        if value != translated_ref["value"]:
            yield FidelityIssue("reference_changed", value, f"Copy the source identifier {value} exactly.")

    original_state, translated_state = _EN_STATE.fullmatch(source), _ZH_STATE.fullmatch(target)
    if original_state and translated_state:
        if _STATE_NAMES[original_state["state"].lower()] != _STATE_NAMES[translated_state["state"].lower()]:
            yield FidelityIssue("state_changed", source, "Preserve the displayed on/off state.")


def _command_issues(source, target):
    english = _EN_COMMAND.fullmatch(" ".join(source.split())) if "\n" not in source else None
    if not english:
        return
    compact_target = _HAN_SPACE.sub("", target)
    chinese = next((match for pattern in _ZH_COMMAND if (match := pattern.fullmatch(compact_target))), None)
    if not chinese or _EN_OBJECTS[english["object"].lower()] != _OBJECT_NAMES[chinese["object"]]:
        return
    source_action, target_action = english["verb"].lower(), _ACTION_NAMES[chinese["verb"]]
    negated = bool(english["neg"]) != bool(chinese["neg"])
    inverse_action = negated and {source_action, target_action} in _OPPOSITE_ACTIONS
    en_scope = (english["scope"] or "").lower().split()
    zh_scope = chinese["scope"] or ""
    scope = ("unselected" if any(word in {"unselected", "unchecked", "unticked"} for word in en_scope)
             else "selected" if any(word in {"selected", "checked", "ticked"} for word in en_scope)
             else "all")
    target_scope = ("unselected" if re.search(_ZH_UNSELECTED, zh_scope)
                    else "selected" if re.search(_ZH_SELECTED, zh_scope)
                    else "all")
    if (negated and not english["neg"] and source_action == target_action and
            re.search(r"\bonly\b", source, re.I) and {scope, target_scope} == {"selected", "unselected"}):
        return
    if source_action != target_action and not inverse_action:
        yield FidelityIssue("action_changed", source, "Keep the exact operation in this command.")
    if negated and not inverse_action:
        yield FidelityIssue("polarity_changed", source, "Preserve whether the source commands or forbids the action.")
    if en_scope and zh_scope and scope != target_scope:
        instruction = "Apply the action to all items." if scope == "all" else f"Apply the action only to {scope} items."
        yield FidelityIssue("scope_changed", source, instruction)


def check_fidelity(source: str, target: str) -> tuple[FidelityIssue, ...]:
    """Find explicit contradictions. A result without flags is not proof of correctness."""
    source, target = _clean(source).strip(), _clean(target).strip()
    if not source or not target:
        return ()
    extra_scripts = Counter(_KANA_OR_HANGUL.findall(target)) - Counter(_KANA_OR_HANGUL.findall(source))
    script_issues = (FidelityIssue(
        "unexpected_script", next(iter(extra_scripts)),
        "Use Simplified Chinese. Keep Japanese or Korean characters only when they were already in the source.",
    ),) if extra_scripts else ()
    return (*_numeric_issues(source, target), *_counted_year_issues(source, target), *_reference_issues(source, target),
            *_command_issues(source, target), *script_issues)
