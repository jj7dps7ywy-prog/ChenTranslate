"""Keep familiar symbols and notation out of the translation model when possible."""

import re
from decimal import Decimal
from typing import NamedTuple


class Segment(NamedTuple):
    text: str
    literal: bool


_SIGN = r"[/\\|／＼｜∣∥¦⁄∕∖丨ǀ│┃╏→←↔⇒⇐⇔↑↓›‹≫≪❯≠≤≥•·・⋮…×÷±⌘⌥⇧✓✕]"
_SEPARATOR = re.compile(r"[ \t]*" + _SIGN + r"+[ \t]*")
_QUOTED_SIGN = "(?:" + "|".join(
    re.escape(left) + _SIGN + "+" + re.escape(right)
    for left, right in ('""', "''", "“”", "‘’", "「」", "『』", "（）", "()")
) + ")"
_NAMED_KEYS = {
    "space": "空格键", "spacebar": "空格键", "space bar": "空格键",
    "enter": "回车键", "return": "回车键", "escape": "Esc", "esc": "Esc",
    "tab": "Tab", "backspace": "退格键",
}
_NAMED_KEY = re.compile(
    r"(?<![A-Za-z0-9_])(?:" + "|".join(re.escape(key) for key in sorted(_NAMED_KEYS, key=len, reverse=True))
    + r")(?![A-Za-z0-9_])", re.I
)
_KEY_TOKEN = "(?:" + _QUOTED_SIGN + "|" + _SIGN + "+|" + _NAMED_KEY.pattern + ")"
_ATOM = r"(?:[+\-−±]?\d+(?:[.,]\d+)?(?:[%‰])?|[A-Za-z]\d*)"
_OPERATOR = r"(?:>=|<=|!=|==|&&|\|\||[+\-−×÷*/\\⁄∕∖／＼|｜∣:：=<>≤≥≠])"
_EXPRESSION = re.compile(
    r"(?<![A-Za-z0-9_])" + _ATOM + r"(?:[ \t]*" + _OPERATOR + r"[ \t]*" + _ATOM + r")+(?![A-Za-z0-9_])"
)
_SHORTCUT = re.compile(r"(?<![\w+])(?:Win|Ctrl|Alt|Shift)(?:\+(?:Win|Ctrl|Alt|Shift))*\+[A-Z0-9](?![\w+])", re.I)
_NUMERIC_RANGE = re.compile(r"(?<![\w.])(?:[+\-−±]?\d+(?:\.\d+)?[%‰°℃℉])(?![\w.])")
_CALENDAR_DATE = re.compile(r"(?<![\w./])(?:\d{1,2}/\d{1,2}/\d{2,4}|\d{4}-\d{2}-\d{2})(?![\w/]|[.,]\d)")
MONTH_NUMBERS = {name: i for i, month in enumerate(
    "january february march april may june july august september october november december".split(), 1)
    for name in (month, month[:3])}
_BRACKETED_EMAIL = re.compile(r"<[A-Za-z0-9_.+\-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+>")
_NUMBER = r"[+\-−±]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_MONEY_AMOUNT = r"(?:[+\-−][$€£]|[$€£][ \t]*[+\-−]?)[ \t]*\d+(?:[.,]\d+)*[KMBT]?"
_USD_SCALES = {"thousand": (0, "千"), "million": (2, "万"), "billion": (1, "亿"), "trillion": (0, "万亿")}
_USD_PREFIX = r"(?:US\$|USD[ \t]+|\$)[ \t]*"
_USD_NUMBER = r"(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?"
SCALED_USD_PATTERN = rf"{_USD_PREFIX}{_USD_NUMBER}[ \t]+(?:{'|'.join(_USD_SCALES)})\b"
_SCALED_USD = re.compile(
    rf"(?<![\w.$+−-]){_USD_PREFIX}(?P<value>{_USD_NUMBER})[ \t]+(?P<scale>{'|'.join(_USD_SCALES)})\b", re.I,
)
_POWER_SUFFIX = r"(?:\^[+\-−]?\d+|[⁺⁻]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+)"
_UNIT = r"(?:[kMG]?eV|[μµ]B|g/cm[³3]|kg/m[³3]|m/s[²2]|[kcm]?m[²³]|[μµ]m|MHz|GHz|kHz|lx|(?i:fps|pt))"
_MEASUREMENT = re.compile(
    rf"(?<![\w.])(?:\([ \t]*{_MONEY_AMOUNT}[ \t]*\)|{_MONEY_AMOUNT}"
    rf"|(?:{_NUMBER}[ \t]*[×xX][ \t]*)?[+\-−±]?10{_POWER_SUFFIX}(?:[ \t]*{_UNIT})?"
    rf"|{_NUMBER}[ \t]*{_UNIT})"
    r"(?!\w|[.,]\d|[⁰¹²³⁴⁵⁶⁷⁸⁹])"
)
_BOUND_WORDS = {
    "strictly below": "严格低于", "less than": "低于", "lower than": "低于", "below": "低于",
    "strictly above": "严格高于", "more than": "超过", "greater than": "高于", "above": "高于",
    "at least": "至少", "no less than": "不低于", "not less than": "不低于", "not below": "不低于",
    "at most": "至多", "no more than": "不超过", "not more than": "不超过", "not above": "不高于",
}
_BOUND_OPERATOR = "|".join(term.replace(" ", r"[ \t]+") for term in _BOUND_WORDS)
_UNIT_AMOUNT = rf"{_NUMBER}[ \t]*(?:[%‰]|°[CF]|℃|℉|[KMGT]?i?B|[kMGT]?Hz|fps|ms|pt)"
_NUMERIC_BOUND = re.compile(
    rf"(?<![\w-])(?P<operator>{_BOUND_OPERATOR})[ \t]+"
    rf"(?P<value>{SCALED_USD_PATTERN}|{_MONEY_AMOUNT}|{_UNIT_AMOUNT})(?![\w%‰]|[.,]\d)", re.I
)
_QUOTED_SIGNS = re.compile(_QUOTED_SIGN)
_CONSOLE_COMMAND = re.compile(
    r"^\s*/(?:give|gamemode|tp|teleport|locate|summon|gamerule|effect|fill|setblock|time|weather|"
    r"datapack|scoreboard|execute|help|say|clear|enchant|seed|advancement|kill|spawnpoint|setworldspawn)(?=\s|$)",
    re.I,
)
_KEY_VERBS = {"press": "按下", "hit": "按下", "tap": "点按", "type": "输入", "enter": "输入"}
_KEY_ACTIONS = {
    "continue": "继续", "open chat": "打开聊天", "open the menu": "打开菜单",
    "go back": "返回", "confirm": "确认", "cancel": "取消", "exit": "退出",
    "jump": "跳跃", "save": "保存",
}
_KEY_PREFIX = re.compile(r"^\s*(?:press|hit|tap|type|enter)\s+" + _KEY_TOKEN, re.I)
_KEY_PROMPT = re.compile(
    r"^(press|hit|tap|type|enter)\s+(" + _KEY_TOKEN + r"(?:\s+(?:or|and)\s+" + _KEY_TOKEN + r")*)"
    r"(?:\s+to\s+([a-z ]+))?([.!?])?$", re.I,
)
_WASD_PROMPT = re.compile(r"move(?: around(?: the world)?)? using w[ \t]*a[ \t]*s[ \t]*d([,.!?])?", re.I)
_KEY_PUNCTUATION = {",": "，", ".": "。", "!": "！", "?": "？"}
_UI_LABELS = {
    "on": "开启", "off": "关闭", "enabled": "已启用", "disabled": "已禁用",
    "yes": "是", "no": "否", "next": "下一项", "previous": "上一项",
    "back": "返回", "pick": "选取",
}


def key_prompt(line):
    line = line.strip()
    if movement := _WASD_PROMPT.fullmatch(line):
        return "使用 W、A、S、D 键移动" + _KEY_PUNCTUATION.get(movement[1], "")
    match = _KEY_PROMPT.fullmatch(line)
    if not match:
        return None
    verb, keys, purpose, mark = match.groups()
    action = " ".join(purpose.lower().split()) if purpose else None
    if action and action not in _KEY_ACTIONS:
        return None
    if verb.lower() in ("type", "enter") and _NAMED_KEY.search(keys):
        return None
    keys = _NAMED_KEY.sub(lambda m: _NAMED_KEYS[m[0].lower()], keys)
    keys = re.sub(r"\s+(or|and)\s+", lambda m: " 或 " if m[1].lower() == "or" else " 和 ", keys, flags=re.I)
    suffix = " " + _KEY_ACTIONS[action] if action else ""
    return _KEY_VERBS[verb.lower()] + " " + keys + suffix + _KEY_PUNCTUATION.get(mark, "")


def is_console_command(line):
    return bool(_CONSOLE_COMMAND.match(line))


def measurement_matches(line):
    scaled = [match.span() for match in scaled_usd_matches(line)]
    return [match for match in _MEASUREMENT.finditer(line) if not _overlaps(*match.span(), scaled)]


def scaled_usd_matches(line):
    return _SCALED_USD.finditer(line)


def scaled_usd_value(number, scale):
    exponent, unit = _USD_SCALES[scale.lower()]
    value = Decimal(number.replace(",", "")).as_tuple()
    # Move the decimal point exactly, including amounts with more than 28 digits.
    amount = format(Decimal((value.sign, value.digits, value.exponent + exponent)), "f")
    if "." in amount:
        amount = amount.rstrip("0").rstrip(".")
    return f"{amount} {unit}"


def scaled_usd_spans(line):
    return [(*match.span(), f"{scaled_usd_value(match['value'], match['scale'])}美元")
            for match in scaled_usd_matches(line)]


def date_matches(line):
    return list(_CALENDAR_DATE.finditer(line))


def bracketed_email_matches(line):
    return list(_BRACKETED_EMAIL.finditer(line))


def numeric_bounds(line):
    results = []
    for match in _NUMERIC_BOUND.finditer(line):
        value = match["value"]
        if scaled := _SCALED_USD.fullmatch(value):
            value = f"{scaled_usd_value(scaled['value'], scaled['scale'])}美元"
        relation = _BOUND_WORDS[" ".join(match["operator"].lower().split())]
        results.append((*match.span(), f"{relation} {value}"))
    return results


def notation_matches(line):
    return [*measurement_matches(line), *date_matches(line), *bracketed_email_matches(line), *_EXPRESSION.finditer(line),
            *_SHORTCUT.finditer(line), *_NUMERIC_RANGE.finditer(line), *_QUOTED_SIGNS.finditer(line)]


def is_verbatim_line(line):
    text = line.strip()
    return not any(char.isalpha() and char not in "丨ǀ℃℉" for char in text) or bool(
        _MEASUREMENT.fullmatch(text) or _EXPRESSION.fullmatch(text) or _SHORTCUT.fullmatch(text)
        or _CONSOLE_COMMAND.match(text)
    )


def _overlaps(start, end, ranges):
    return any(start < right and end > left for left, right in ranges)


def separator_matches(line, reserved=()):
    excluded = [*reserved, *(match.span() for match in notation_matches(line))]
    return [match for match in _SEPARATOR.finditer(line) if not _overlaps(*match.span(), excluded)]


def has_separator(line):
    return bool(_SEPARATOR.search(line))


def split_labels(line, reserved=()):
    if is_verbatim_line(line):
        return [Segment(line, True)]
    if _KEY_PREFIX.match(line):
        return [Segment(line, False)]
    separators = separator_matches(line, reserved)
    if not separators:
        return [Segment(line, False)]
    start = 0
    parts = []
    for separator in separators:
        if separator.start() > start:
            parts.append(Segment(line[start:separator.start()], False))
        parts.append(Segment(separator.group(), True))
        start = separator.end()
    if start < len(line):
        parts.append(Segment(line[start:], False))
    return parts


def ui_label(segment):
    return _UI_LABELS.get(segment.strip().casefold())
