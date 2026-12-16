"""Detect explicit reversals of procedure order and spatial direction."""

import re
from unicodedata import normalize

from fidelity_checks import FidelityIssue


_ACTIONS = {
    "archive": ("archiving", "归档"),
    "check": ("checking", "检查|核对|查看"),
    "close": ("closing", "关闭|关上"),
    "copy": ("copying", "复制|拷贝"),
    "delete": ("deleting", "删除|删掉|移除"),
    "download": ("downloading", "下载"),
    "export": ("exporting", "导出"),
    "import": ("importing", "导入"),
    "install": ("installing", "安装"),
    "move": ("moving", "移动|挪动"),
    "open": ("opening", "打开"),
    "print": ("printing", "打印"),
    "restart": ("restarting", "重启|重新启动"),
    "restore": ("restoring", "恢复|还原"),
    "save": ("saving", "保存"),
    "select": ("selecting", "选择|选中|选取"),
    "upload": ("uploading", "上传"),
}
_GERUNDS = {forms[0]: action for action, forms in _ACTIONS.items()}
_ZH_NAMES = {name: action for action, forms in _ACTIONS.items() for name in forms[1].split("|")}
_VERBS = "|".join(_ACTIONS)
_ING_VERBS = "|".join(_GERUNDS)
_ZH_VERBS = "|".join(sorted(_ZH_NAMES, key=len, reverse=True))
_EN_AMBIGUOUS = re.compile(
    r"\b(?:if|unless|otherwise|when|until|except|or|and|not|no|never|without|only|already|instead|"
    r"might|may|could|beforehand|afterward|first|then|either)\b|'"
)
_ZH_AMBIGUOUS = re.compile(r"不|没|未|勿|别|避免|禁止|无[须需]|如果|若|除非|否则|一旦|直到|或者|取决于|只要|只有|仅在")
_EN_FRONT_ORDER = re.compile(r"(before|after) ([^,]+), ([^,]+)")
_EN_BACK_ORDER = re.compile(r"([^,]+?) (before|after) ([^,]+)")
_EN_MAIN = re.compile(rf"(?:please |you )?(?P<verb>{_VERBS}) (?P<object>[a-z0-9 -]+)")
_EN_EMBEDDED = re.compile(rf"(?:you (?P<finite>{_VERBS})|(?P<gerund>{_ING_VERBS})) (?P<object>[a-z0-9 -]+)")
_EN_OBJECT_VERB = re.compile(rf"\b(?:{_VERBS}|{_ING_VERBS})\b")
_ZH_FIRST_THEN = re.compile(r"(?:请|务必|必须)?(?:首先|先)([^,]+?),?(?:然后|接着|随后|再)([^,]+)")
_ZH_BOUNDED_ORDER = re.compile(
    r"(?:请|务必|必须)?(?:在)?([^,]+?)(之前|之后|以前|以后|前(?=,)|后(?=,)),?(?:然后|接着|随后|再|才)?([^,]+)"
)
_ZH_ACTION_HEAD = re.compile(rf"(?:请|务必|必须|应当)?(?P<verb>{_ZH_VERBS})(?P<object>[\w-]+)")
_ZH_ACTION_TAIL = re.compile(rf"(?:请|务必|必须|应当)?(?:把|将)(?P<object>[\w-]+?)(?P<verb>{_ZH_VERBS})")
_ZH_OBJECT_VERB = re.compile(_ZH_VERBS)
_ZH_OBJECT_AMBIGUOUS = re.compile(r"按钮|字样|标签|快捷键|选项|术语")

_HORIZONTAL = "left|right|north|south|east|west"
_LOCATION = r"(?:[a-z0-9-]+ ){0,5}[a-z0-9-]+"
_MOVE = "turn|go|head|walk|step|move|rotate|slide|scroll|swipe|drag|shift|look"
_POSITION = "move|slide|drag|shift|place|put|position"
_LANDMARK = rf"(?: (?:at|past|of) (?:the|your) {_LOCATION})?"
_EN_DIRECTIONS = (
    re.compile(rf"(?:please )?(?:{_MOVE}) (?P<direction>{_HORIZONTAL}){_LANDMARK}"),
    re.compile(r"(?:please )?(?:scroll|swipe|slide) (?P<direction>up|down)"),
    re.compile(
        rf"(?:please )?(?:(?:{_MOVE}|click|tap)|(?:{_POSITION}) (?:the|your|a|an) {_LOCATION}) "
        rf"(?:to|toward|towards|on|at) (?:the |your )?(?P<direction>{_HORIZONTAL})"
        rf"(?:[- ]hand)?(?: (?:side|edge|end|corner|column|lane|panel))?{_LANDMARK}"
    ),
)
_OPPOSITE = {"left": "右", "right": "左", "north": "南", "south": "北",
             "east": "西", "west": "东", "up": "下", "down": "上"}
_DIRECTION_LETTERS = "上下左右东西南北前后"
_ZH_SPATIAL_DIRECTION = re.compile(
    rf"(?<![{_DIRECTION_LETTERS}])(?P<direction>[{_DIRECTION_LETTERS}]+)(?![{_DIRECTION_LETTERS}])"
)
_ZH_SPATIAL_SUFFIX = re.compile(r"^(?:边|侧|方|面|部|端|角|转|拐|移|滑)")
_ZH_SPATIAL_PREFIX = re.compile(r"(?:向|往|朝|到|至|靠)$")
_ZH_MOTION = re.compile(r"移|拖|放|转|拐|走|前进|滚|滑|挪|靠|行进|步行|去|看|点|轻触|置于")
_ZH_VERTICAL_MOTION = re.compile(r"移|滚|滑|拖")
_ZH_DIRECTION_AMBIGUOUS = re.compile(r"[或再才从]|然后|之后|之前|当.+时|沿着|越过|绕过|背对|避开")
_EN_DIRECTION_WORDS = re.compile(r"\b(?:left|right|north|south|east|west|up|down)\b")
_EN_ORDER_WORDS = re.compile(r"\b(?:before|after)\b")


def _en_action(clause, pattern):
    match = pattern.fullmatch(clause.strip())
    if not match or _EN_OBJECT_VERB.search(match["object"]):
        return None
    if pattern is _EN_MAIN:
        return match["verb"]
    return match["finite"] or _GERUNDS[match["gerund"]]


def _zh_action(clause):
    clause = clause.removesuffix("完成").removesuffix("完")
    for pattern in (_ZH_ACTION_HEAD, _ZH_ACTION_TAIL):
        if match := pattern.fullmatch(clause):
            obj = match["object"]
            if not _ZH_OBJECT_AMBIGUOUS.search(obj) and not _ZH_OBJECT_VERB.search(obj):
                return _ZH_NAMES[match["verb"]]
    return None


def _english_order(source):
    if len(_EN_ORDER_WORDS.findall(source)) != 1:
        return None
    if match := _EN_FRONT_ORDER.fullmatch(source):
        relation, dependent, main = match.groups()
    elif match := _EN_BACK_ORDER.fullmatch(source):
        main, relation, dependent = match.groups()
    else:
        return None
    main_action = _en_action(main, _EN_MAIN)
    dependent_action = _en_action(dependent, _EN_EMBEDDED)
    if not main_action or not dependent_action or main_action == dependent_action:
        return None
    return (main_action, dependent_action) if relation == "before" else (dependent_action, main_action)


def _chinese_order(target):
    if match := _ZH_FIRST_THEN.fullmatch(target):
        first, second = match.groups()
    elif match := _ZH_BOUNDED_ORDER.fullmatch(target):
        first, relation, second = match.groups()
        if relation.endswith("前"):
            first, second = second, first
    else:
        return None
    return _zh_action(first), _zh_action(second)


def _direction_issue(original, source, target):
    if "," in source or "," in target or len(_EN_DIRECTION_WORDS.findall(source)) != 1:
        return None
    match = next((match for pattern in _EN_DIRECTIONS if (match := pattern.fullmatch(source))), None)
    if match is None or _ZH_DIRECTION_AMBIGUOUS.search(target):
        return None
    expected = match["direction"]
    motion = _ZH_VERTICAL_MOTION if expected in ("up", "down") else _ZH_MOTION
    if not motion.search(target):
        return None
    translations = [
        part["direction"] for part in _ZH_SPATIAL_DIRECTION.finditer(target)
        if _ZH_SPATIAL_PREFIX.search(target[:part.start()]) or _ZH_SPATIAL_SUFFIX.match(target[part.end():])
    ]
    if translations == [_OPPOSITE[expected]]:
        return FidelityIssue("direction", original, f"Keep the explicit source direction: {expected}.")
    return None


def check_procedural_fidelity(source: str, target: str) -> tuple[FidelityIssue, ...]:
    """Flag only an explicitly reversed sequence or a single opposite direction."""
    original = source.strip()
    source = re.sub(r"[.!]$", "", normalize("NFKC", original).lower())
    target = re.sub(r"[。.!]$", "", normalize("NFKC", target.strip())).replace(" ", "")
    if not source or not target or len(source) > 190 or len(target) > 95:
        return ()
    punctuation = "\r\n\t.。!?;:、（）()[]{}‘’“”\""
    if any(symbol in source or symbol in target for symbol in punctuation):
        return ()
    if _EN_AMBIGUOUS.search(source) or _ZH_AMBIGUOUS.search(target):
        return ()
    if (order := _english_order(source)) and _chinese_order(target) == order[::-1]:
        first, second = order
        return (FidelityIssue("action_order", original, f"Keep the source order: {first} before {second}."),)
    issue = _direction_issue(original, source, target)
    return (issue,) if issue else ()
