"""Render whole clauses whose action, quantity or dataset role is explicit."""

import re

from screen_symbols import SCALED_USD_PATTERN, scaled_usd_spans


_ACTIONS = {
    "archive": "归档", "copy": "复制", "delete": "删除", "hide": "隐藏", "move": "移动",
    "restore": "恢复", "show": "显示", "export": "导出", "restart": "重启",
}
_SCOPES = {"selected": "选中的", "checked": "勾选的", "marked": "已标记的", "all": "所有",
           "unselected": "未选中的", "unchecked": "未勾选的", "unticked": "未勾选的"}
_OBJECTS = {
    "files": ("文件", "个文件"),
    "folders": ("文件夹", "个文件夹"),
    "photos": ("照片", "张照片"),
    "messages": ("消息", "条消息"),
    "items": ("项目", "项"),
    "rows": ("行", "行"),
    "records": ("记录", "条记录"),
    "devices": ("设备", "台设备"),
    "computers": ("电脑", "台电脑"),
}
_SCOPED_ACTION = re.compile(
    rf"(?:please )?(?P<negative>do not |don't |never )?(?P<action>{'|'.join(_ACTIONS)}) "
    r"(?P<only>only )?(?:the )?(?:(?P<count>[1-9][0-9]{0,2}(?:,[0-9]{3})+|[0-9]{1,7}) )?"
    rf"(?P<scope>{'|'.join(_SCOPES)}) (?P<object>{'|'.join(_OBJECTS)})"
)
_DISMISS_OBJECTS = {"reminders": "提醒", "notifications": "通知", "alerts": "警报"}
_DISMISS_ALL = re.compile(rf"dismiss all (?P<object>{'|'.join(_DISMISS_OBJECTS)})")
_DATASET_SPLITS = {
    "evaluation": "评估集", "validation": "验证集", "test": "测试集",
    "held-out": "留出集", "holdout": "留出集",
}
_TRAINING_EXCLUSION = re.compile(
    rf"(?:the )?(?P<split>{'|'.join(_DATASET_SPLITS)}) (?:split|set|data|dataset) "
    r"(?:is|are) excluded from training"
    r"(?P<including>, including (?:unlabeled (?:examples|samples)|(?:examples|samples) that "
    r"(?:have no labels?|are unlabeled)))?"
)
_FONT_AREAS = {"tooltip": "工具提示", "sidebar": "侧栏", "navigation panel": "导航面板"}
_FONT_SIZE = re.compile(
    rf"(?P<action>set|change) (?P<only>only )?the (?P<area>{'|'.join(_FONT_AREAS)}) font(?: size)? "
    r"to (?P<size>[0-9]{1,3}(?:\.[0-9]{1,2})?) pt"
)
_KEEP_FONT_SIZE = re.compile(
    rf"keep the (?P<area>{'|'.join(_FONT_AREAS)})(?: font(?: size)?)? "
    r"at (?P<size>[0-9]{1,3}(?:\.[0-9]{1,2})?) pt"
)
_UPDATE_TYPES = {"update": "更新", "patch": "补丁", "settings": "设置"}
_UPDATE_SCOPE = re.compile(
    rf"apply (?:the )?(?P<update>{'|'.join(_UPDATE_TYPES)}) to (?:the )?"
    r"(?P<scope>checked|unchecked|selected|unselected) (?P<object>devices|computers)(?P<only> only)?"
)
_POLICY_ROLES = {"residents": "居民", "local residents": "当地居民", "visitors": "访客",
                 "passengers": "乘客", "ticket holders": "持票人", "ticketholders": "持票人"}
_PAYMENT_PERMISSION = re.compile(
    rf"(?P<only>only )?(?P<role>{'|'.join(_POLICY_ROLES)}) (?:may|can) (?P<still>still )?"
    r"(?P<action>(?:request|apply for) (?:a |the )?refund|exchange (?:their |the )?tickets?)"
)
_LATER_OBJECTS = {"article": ("文章", "篇", "阅读"), "post": ("帖子", "则", "阅读"),
                  "page": ("页面", "个", "查看"), "video": ("视频", "个", "观看")}
_SIGN_IN_TO_SAVE = re.compile(
    rf"(?:sign in|log in) to save (?P<which>this|the) (?P<object>{'|'.join(_LATER_OBJECTS)}) for later"
)
_PRICE = r"\$[0-9]+(?:\.[0-9]{2})?"
_BUDGET_OWNERS = {"plan": "计划", "proposal": "提案", "city": "市政府", "council": "议会"}
_BUDGET_USES = {"repairs": "维修", "maintenance": "维护", "construction": "建设", "research": "研究",
                "training": "培训", "equipment": "购置设备"}
_BUDGET_AMOUNT = rf"(?:{SCALED_USD_PATTERN}|{_PRICE})"
_BUDGET_ALLOCATION = re.compile(
    rf"(?P<article>the|this) (?P<owner>{'|'.join(_BUDGET_OWNERS)}) "
    rf"(?:sets? aside|allocates|allocated|earmarks|earmarked) (?P<allocated>{_BUDGET_AMOUNT}) "
    rf"for (?P<purpose>{'|'.join(_BUDGET_USES)}) from (?:a|the|its) total budget of (?P<total>{_BUDGET_AMOUNT})", re.I,
)
_SUBTOTALS = {"item total": "商品小计", "order subtotal": "订单小计", "cart subtotal": "购物车小计"}
_SHIPPING_THRESHOLD = re.compile(
    rf"shipping (?:is|costs) (?P<fee>{_PRICE}) (?:when|if) the (?P<base>{'|'.join(_SUBTOTALS)})"
    rf"(?P<discount> after discounts)? is (?:below|under) (?P<first>{_PRICE}), and free "
    rf"(?:when|if) (?:it|the (?:same )?subtotal) is (?P=first) or (?:more|higher)"
)
_COUNT = r"(?:[1-9][0-9]{0,2}(?:,[0-9]{3})+|[0-9]{1,7})"
_CAPACITY_ACTIONS = {**_ACTIONS, "upload": "上传", "download": "下载", "import": "导入"}
_CAPACITY_OBJECTS = {**_OBJECTS, "videos": ("视频", "段视频")}
_BATCH_LIMIT = re.compile(
    rf"(?P<action>{'|'.join(_CAPACITY_ACTIONS)}) up to (?P<count>{_COUNT}) "
    rf"(?P<object>{'|'.join(_CAPACITY_OBJECTS)}) (?P<period>at a time|per batch)"
)
_SORT_KEYS = {"name": "名称", "size": "大小", "date modified": "修改日期", "type": "类型"}
_SORT_DIRECTION = {"ascending": "升序", "descending": "降序"}
_SORT = re.compile(
    rf"sort (?P<object>{'|'.join(_OBJECTS)}) by (?P<key>{'|'.join(_SORT_KEYS)}), "
    rf"(?P<direction>{'|'.join(_SORT_DIRECTION)})"
)
_FOLDERS_ORDER = re.compile(r"keep folders (?P<position>above|below) files")
_DEVICE_SIGN_OUT = re.compile(r"(?:sign|log) out (?:of|from|on) (?P<device>this|the|your) device")
_KEEP_ORIGINAL = re.compile(
    r"(?:keep|leave) the original (?P<object>file|folder|document) in its (?P<location>current|original) location"
)
_BATTERY_MODES = {
    "battery saver": "节电模式", "battery saver mode": "节电模式",
    "battery saving mode": "节电模式", "power saving mode": "省电模式",
}
_BATTERY_THRESHOLD = re.compile(
    rf"(?P<mode>{'|'.join(_BATTERY_MODES)}) (?:turns on|activates)(?P<auto> automatically)? "
    r"when (?:the )?battery(?: level)? (?:falls below|drops below|is below) (?P<amount>[0-9]{1,3}(?:\.[0-9]+)?[ \t]*%)"
)


def source_fact_translation(key: str) -> str | None:
    """Translate one normalized clause without its terminating punctuation."""
    if dismiss := _DISMISS_ALL.fullmatch(key):
        return f"关闭所有{_DISMISS_OBJECTS[dismiss['object']]}"
    if budget := _BUDGET_ALLOCATION.fullmatch(key):
        owner = _BUDGET_OWNERS[budget["owner"]]
        if budget["article"] == "this":
            owner = f"这项{owner}" if budget["owner"] in {"plan", "proposal"} else f"该{owner}"
        elif budget["owner"] in {"plan", "proposal"}:
            owner = f"该{owner}"
        allocated, total = (next((value for _, _, value in scaled_usd_spans(budget[role])), budget[role])
                            for role in ("allocated", "total"))
        purpose = _BUDGET_USES[budget["purpose"]]
        return f"{owner}从 {total}的总预算中拨出 {allocated}用于{purpose}"
    if batch := _BATCH_LIMIT.fullmatch(key):
        action = _CAPACITY_ACTIONS[batch["action"]]
        target = _CAPACITY_OBJECTS[batch["object"]][1]
        period = "每批" if batch["period"] == "per batch" else "每次"
        return f"{period}最多{action} {batch['count']} {target}"
    if sorting := _SORT.fullmatch(key):
        return (f"按{_SORT_KEYS[sorting['key']]}{_SORT_DIRECTION[sorting['direction']]}排列"
                f"{_OBJECTS[sorting['object']][0]}")
    if folders := _FOLDERS_ORDER.fullmatch(key):
        position = "前" if folders["position"] == "above" else "后"
        return f"文件夹始终排在文件{position}面"
    if sign_out := _DEVICE_SIGN_OUT.fullmatch(key):
        device = {"this": "此设备", "the": "该设备", "your": "你的设备"}[sign_out["device"]]
        return f"在{device}上退出登录"
    if original := _KEEP_ORIGINAL.fullmatch(key):
        noun = {"file": "文件", "folder": "文件夹", "document": "文档"}[original["object"]]
        place = "当前位置" if original["location"] == "current" else "原处"
        return f"将原{noun}保留在{place}"
    if battery := _BATTERY_THRESHOLD.fullmatch(key):
        automatic = "自动" if battery["auto"] else ""
        return f"电量低于 {battery['amount']} 时，{_BATTERY_MODES[battery['mode']]}会{automatic}开启"
    if key == "duplicate tab":
        return "复制标签页"

    if action := _SCOPED_ACTION.fullmatch(key):
        count, scope = action["count"], action["scope"]
        if (action["negative"] and action["only"]) or (count and scope == "all"):
            return None
        prefix = "请勿" if action["negative"] else "仅" if action["only"] else ""
        noun, counted_noun = _OBJECTS[action["object"]]
        target = f" {count} {counted_noun}" if count else noun
        return prefix + _ACTIONS[action["action"]] + _SCOPES[scope] + target

    if update := _UPDATE_SCOPE.fullmatch(key):
        prefix = "仅" if update["only"] else ""
        return f"{prefix}将{_UPDATE_TYPES[update['update']]}应用到{_SCOPES[update['scope']]}{_OBJECTS[update['object']][0]}"

    if policy := _PAYMENT_PERMISSION.fullmatch(key):
        prefix = "只有" if policy["only"] else ""
        permission = "仍可" if policy["still"] else "可以"
        action = "换票" if policy["action"].startswith("exchange ") else "申请退款"
        return f"{prefix}{_POLICY_ROLES[policy['role']]}{permission}{action}"

    if exclusion := _TRAINING_EXCLUSION.fullmatch(key):
        suffix = "，其中的无标签样本也不例外" if exclusion["including"] else ""
        return _DATASET_SPLITS[exclusion["split"]] + "不参与训练" + suffix
    if font := _FONT_SIZE.fullmatch(key):
        prefix = "仅" if font["only"] else ""
        action = "改为" if font["action"] == "change" else "设为"
        return f"{prefix}将{_FONT_AREAS[font['area']]}的字号{action} {font['size']} pt"
    if save := _SIGN_IN_TO_SAVE.fullmatch(key):
        item, classifier, use = _LATER_OBJECTS[save["object"]]
        prefix = "这" if save["which"] == "this" else "该"
        return f"登录后即可收藏{prefix}{classifier}{item}，方便稍后{use}"
    if shipping := _SHIPPING_THRESHOLD.fullmatch(key):
        total = ("折扣后的" if shipping["discount"] else "") + _SUBTOTALS[shipping["base"]]
        return f"{total}低于 {shipping['first']} 时，运费为 {shipping['fee']}，达到 {shipping['first']} 时免运费"
    return None


def continuing_font_size(previous_key: str, key: str) -> str | None:
    if _FONT_SIZE.fullmatch(previous_key) and (font := _KEEP_FONT_SIZE.fullmatch(key)):
        return f"{_FONT_AREAS[font['area']]}的字号保持为 {font['size']} pt"
    return None
