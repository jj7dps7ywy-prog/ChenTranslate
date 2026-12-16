"""Translate complete Minecraft item-to-slot associations without guessing missing roles."""

import re
from collections.abc import Callable

from minecraft_locale import exact_locale_label


_COUNTS = {"a": 1, "an": 1, **dict(zip("one two three four five six seven eight nine ten".split(), range(1, 11)))}
_ORDINALS = dict(zip("first second third fourth fifth sixth seventh eighth ninth tenth".split(), range(1, 11)))
_POSITION_WORDS = {
    "left": "左", "right": "右", "top": "上", "upper": "上", "bottom": "下", "lower": "下",
    "middle": "中间", "center": "中间", "centre": "中间",
    "top left": "左上", "upper left": "左上", "top right": "右上", "upper right": "右上",
    "bottom left": "左下", "lower left": "左下", "bottom right": "右下", "lower right": "右下",
}
_POSITION = "|".join(sorted(_POSITION_WORDS, key=len, reverse=True)).replace(" ", "[- ]")
_NUMBERED = r"slot #?[0-9]{1,3}"
_ORDINAL = rf"(?:{'|'.join(_ORDINALS)}|last|[0-9]{{1,3}}(?:st|nd|rd|th)) slot"
_LOCATION = rf"(?:the )?(?P<location>{_NUMBERED}|{_ORDINAL}|(?:{_POSITION})(?: slot| row| column)?)"
_WORD = r"[a-z]+(?:['’-][a-z]+)*"
_OBJECT = (rf"(?:(?P<quantity>the|[0-9]{{1,3}}|{'|'.join(_COUNTS)}) )?"
           rf"(?P<item>{_WORD}(?: {_WORD}){{0,6}}?)")
_END = r"(?=$|,? and |, )"
_COMMAND = re.compile(rf"(?:put |place )?{_OBJECT} (?:in|into|on) {_LOCATION}{_END}")
_STATEMENT = re.compile(rf"{_OBJECT} (?:goes|go) (?:in|into|on) {_LOCATION}{_END}")
_CONNECTOR = re.compile(r",? and |, ")
_UNSUPPORTED = re.compile(r"\b(?:before|after|if|unless|until|otherwise|except|without|only|not|never|or|then)\b")
_COUNTED = re.compile(r"[0-9]{1,3}")
_NUMBERED_SLOT = re.compile(r"slot #?([0-9]{1,3})")
_NUMERIC_ORDINAL = re.compile(r"([0-9]{1,3})(st|nd|rd|th)")
_ROLE = {"slot": "格", "row": "排", "column": "列"}


def _location_name(location: str) -> tuple[str, bool] | None:
    if numbered := _NUMBERED_SLOT.fullmatch(location):
        return f"第 {int(numbered[1])} 格", True
    position, _, role = location.replace("-", " ").rpartition(" ")
    if role == "slot":
        if position == "last":
            return "最后一格", True
        if position in _ORDINALS:
            return f"第 {_ORDINALS[position]} 格", True
        if numeric := _NUMERIC_ORDINAL.fullmatch(position):
            number = int(numeric[1])
            end = {1: "st", 2: "nd", 3: "rd"}.get(number % 10, "th")
            if 11 <= number % 100 <= 13:
                end = "th"
            if numeric[2] != end:
                return None
            return f"第 {number} 格", True
    if role not in _ROLE:
        direction = _POSITION_WORDS[location.replace("-", " ")]
        return ("中间" if direction == "中间" else direction + "方"), False
    if ((role == "row" and position not in ("top", "upper", "middle", "center", "centre", "bottom", "lower"))
            or (role == "column" and position not in ("left", "middle", "center", "centre", "right"))):
        return None
    direction = _POSITION_WORDS[position]
    if direction == "中间" and role != "slot":
        direction = "中"
    return direction + _ROLE[role], role == "slot"


def _item_name(item: str, count: int | None, lookup: Callable[[str], str | None]) -> str | None:
    label = lookup(item)
    if label or count is None or count < 2:
        return label
    # The installed glossary may use the singular. Accept an inflection only if one known name matches.
    variants = set()
    if item.endswith("ies"):
        variants.add(item[:-3] + "y")
    if item.endswith(("ches", "shes", "sses", "xes", "zes")):
        variants.add(item[:-2])
    if item.endswith("s") and not item.endswith("ss"):
        variants.add(item[:-1])
    translations = {target for variant in variants if (target := lookup(variant))}
    return translations.pop() if len(translations) == 1 else None


def translate_placement(
    source: str, lookup_item: Callable[[str], str | None] | None = None,
) -> str | None:
    """Translate two to four unambiguous relations. The caller supplies the Minecraft context."""
    if len(source) > 320 or "\n" in source or "\r" in source or "\t" in source:
        return None
    text = " ".join(source.lower().replace("’", "'").split())
    polite = text.startswith("please ")
    if polite:
        text = text.removeprefix("please ")
    if text.endswith((".", "!")):
        text = text[:-1]
    if _UNSUPPORTED.search(text):
        return None

    is_command = text.startswith(("put ", "place "))
    if polite and not is_command:
        return None
    pattern = _COMMAND if is_command else _STATEMENT
    lookup = exact_locale_label if lookup_item is None else lookup_item
    cursor = 0
    placements = []
    used_slots = set()
    needs_and = False
    while len(placements) < 4:
        clause = pattern.match(text, cursor)
        if clause is None:
            return None
        quantity = clause["quantity"]
        count = int(quantity) if quantity and _COUNTED.fullmatch(quantity) else _COUNTS.get(quantity)
        if count == 0:
            return None
        label = _item_name(clause["item"], count, lookup)
        location = _location_name(clause["location"])
        if not label or location is None:
            return None
        place, exact_slot = location
        if exact_slot and place in used_slots:
            return None
        if exact_slot:
            used_slots.add(place)
        item = label if count is None else f"{count} 个{label}"
        prefix = ("把 " if count is not None else "把") if is_command else ""
        placements.append(f"{prefix}{item}放在{place}")
        cursor = clause.end()
        if cursor == len(text):
            if len(placements) >= 2 and not needs_and:
                return ("请" if polite else "") + "，".join(placements)
            return None
        connector = _CONNECTOR.match(text, cursor)
        if connector is None:
            return None
        needs_and = connector[0] == ", "
        cursor = connector.end()
    return None
