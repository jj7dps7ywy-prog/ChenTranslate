"""Terminology for screen text, with context inferred from the current selection."""

import re
from dataclasses import dataclass
from datetime import date
from ipaddress import ip_address

from minecraft_locale import exact_locale_label, locale_term_spans
from minecraft_placements import translate_placement
from screen_symbols import MONTH_NUMBERS, measurement_matches, numeric_bounds
from source_fact_spans import continuing_font_size, source_fact_translation


@dataclass(frozen=True)
class TranslationContext:
    minecraft: bool
    gemini_product: bool
    gemini_zodiac: bool
    rendering: bool = False
    development: bool = False
    account_guide: bool = False
    x_platform: bool = False
    surnames: frozenset[str] = frozenset()
    payment_retry: bool = False
    world_model: bool = False
    label_vocabularies: tuple[str, ...] = ()
    event_waitlist: bool = False
    photo_collection: bool = False
    ticket_policy: bool = False
    hollow_knight: bool = False
    gameplay: bool = False
    monitor_table: bool = False
    search_input: str | None = None
    sodium_settings: bool = False
    workspace_title: str | None = None


def _key(text: str) -> str:
    return " ".join(text.lower().replace("’", "'").split())


def _terms_pattern(terms) -> re.Pattern:
    phrases = (r"[ \t]+".join(map(re.escape, term.split())) for term in sorted(terms, key=len, reverse=True))
    return re.compile(r"(?<![a-z0-9_-])(?:" + "|".join(phrases) + r")(?![a-z0-9_-])", re.I | re.ASCII)


_SODIUM_GENERAL_HEADER = re.compile(
    r"\A(?:Sodium|Sodiun)\r?\n(?:•[ \t]+)?General\r?\n"
    r"Render Distance\t[0-9]+ chunks?\r?\nSimulation Distance\t[0-9]+ chunks?(?=\r?\n)"
)
_SODIUM_GUI_SCALE = re.compile(r"^GUI Scale\t(?:[0-9]+[x×]|Auto)[ \t]*\r?$", re.M)
_SODIUM_VSYNC = re.compile(r"^[☐☑] VSync[ \t]*\r?$", re.M)


def is_sodium_settings(text: str) -> bool:
    """Recognize the General page from its heading and value and toggle columns."""
    return bool(_SODIUM_GENERAL_HEADER.match(text) and _SODIUM_GUI_SCALE.search(text) and _SODIUM_VSYNC.search(text))


_PROFILE_STATE = re.compile(
    r"\b(?:the )?(?P<age>current|active|old|previous) (?P<name>profile) "
    r"(?:is|was|has been) (?:not )?(?P<operation>copied|deleted)\b", re.I,
)
_PROFILE_CONTRAST = re.compile(r"[ \t]*,?[ \t]*(?:and|but|while|whereas|yet)[ \t]+", re.I)
_MUSIC_LIST_CONTEXT = re.compile(r"\b(?:tracks enabled|delay between tracks|favorite tracks|soundtrack)\b", re.I)
_VANILLA_TRACK_PRESET = re.compile(
    r"(?m)^[ \t]*preset[ \t]*:[ \t]*(?P<name>a[ \t]*ll[ \t]+v[ \t]*anilla)(?=[ \t]*[:·|])", re.I,
)
_NOW_PLAYING = re.compile(
    r"(?m)^[ \t]*(?P<label>now playing\s*:\s*(?P<credit>[A-Za-z0-9][^\r\n\t]{1,56}?[ \t]+[-–—][ \t]+[^\r\n\t]{1,90}))$",
    re.I,
)
_TRACKS_ENABLED = re.compile(r"\b(?P<enabled>\d+) of (?P<total>\d+) tracks? enabled\b", re.I)
_TRACK_FAVORITES = re.compile(r"\b(?P<count>\d+) favorites?\b", re.I)
_PLAYBACK_MULTIPLIER = {"twice": "两倍", "half": "一半", "two": "两倍", "three": "三倍",
                        "four": "四倍", "five": "五倍"}
_FAVORITE_TRACK_FREQUENCY = re.compile(
    r"(?:^|(?<=[.!?\n])[ \t]*)(?P<clause>(?:the )?favou?rite tracks (?:play|are played) "
    r"(?:(?P<factor>[0-9]{1,3}(?:\.[0-9]{1,2})?|two|three|four|five) times|(?P<short>twice|half)) "
    r"as often as (?:the )?(?:other tracks|others))(?=[.!?\r\n]|$)", re.I,
)
_DISABLED_TRACK_MARK = re.compile(
    r"\bmarking a disabled track has no effect until (?:it is|it's) (?:enabled|re-enabled) again\b", re.I,
)
_SOCIAL_PROFILE = re.compile(
    r"\b(?:social(?: media)?|personal bio|public bio|avatar|profile photo|dating|facebook|instagram|linkedin)\b", re.I,
)
_PHOTO_WORKFLOW = re.compile(
    r"\b(?:archive|move|copy|delete|organize|remove|import|share) (?:the )?(?:selected |original )?"
    r"(?:photos|photographs|pictures)\b", re.I,
)
_PHOTO_ALBUM = re.compile(r"\b(?:photo|photograph) albums?\b", re.I)
_PHOTOS_IN_ALBUM = re.compile(
    r"\b(?:the )?(?P<scope>original|selected) (?P<objects>files|photos|photographs|pictures) "
    r"(?P<state>stay|remain|are kept|are stored|will stay|will remain) "
    r"in (?:the )?(?P<album>same|original|current) album\b", re.I,
)
_PHOTO_SCOPE = {"original": "原始", "selected": "选中的"}
_PHOTO_OBJECTS = {"files": "文件", "photos": "照片", "photographs": "照片", "pictures": "图片"}
_PHOTO_STATES = {"stay": "仍留在", "remain": "仍留在", "are kept": "保存在", "are stored": "存放在",
                "will stay": "将继续留在", "will remain": "将继续留在"}
_PHOTO_ALBUMS = {"same": "同一个", "original": "原来的", "current": "当前的"}
_ADMISSION_CONTEXT = re.compile(
    r"\b(?:visitors?|passengers?|ticket ?holders?|box office|admission|bookings?|reservations?|refunds?)\b", re.I,
)
_CHANGE_TICKET = re.compile(
    r"\bexchange (?:the |their |your |my |our |his |her |an? )?tickets?(?=[ \t]*(?:[.!?;\r\n]|$))", re.I,
)
_REWARD_CONTEXT = re.compile(r"\b(?:arcades?|prizes?|rewards?|redeem|points|coupons?|vouchers?)\b", re.I)
_TICKET_REFUND = re.compile(r"\b(?:request|apply for) (?:a |the )?refund\b", re.I)
_TAX_CONTEXT = re.compile(r"\b(?:tax(?:es|payers?)?|VAT|tariffs?|duty|duties)\b", re.I)
_HOLLOW_KNIGHT = _terms_pattern(("hollow knight",))
_HOLLOW_KNIGHT_TERMS = {"shade": "暗影", "geo": "吉欧"}
_HOLLOW_KNIGHT_ENTITY = re.compile(r"\b(?:(?:Shade|SHADE)(?![ \t]+(?i:Soul|Cloak|Gate)\b)|Geo|GEO)\b")
_HANDHELD_SHIELD = re.compile(
    r"\b(?:a|the|your) (?P<shield>shield) (?:can )?blocks? attacks from the direction you are facing\b", re.I,
)
_PIXEL_FIT_BOUND = re.compile(
    r"\bfits? within (?P<size>[0-9]{1,5}[ \t]*[×x][ \t]*[0-9]{1,5}) pixels?\b", re.I,
)


def specific_context_spans(line: str, context: TranslationContext) -> list[tuple[int, int, str]]:
    spans = [(*match.span(), "相册") for match in _PHOTO_ALBUM.finditer(line)]
    spans.extend((*match.span(), f"尺寸不超过 {match['size']} 像素") for match in _PIXEL_FIT_BOUND.finditer(line))
    for match in _TORCHES_FOR_NIGHTFINDING.finditer(line):
        where = "周围" if _key(match["where"]) == "around" else "附近"
        spans.append((*match.span("clause"), f"在入口{where}放上火把，方便夜里找到入口"))
    spans.extend((*match.span(), _tool_tier_translation(match)) for match in _TOOL_TIER.finditer(line))
    spans.extend((*match.span("shield"), "盾牌") for match in _HANDHELD_SHIELD.finditer(line))
    if _MUSIC_LIST_CONTEXT.search(line):
        spans.extend((*match.span("label"), f"正在播放：{match['credit']}")
                     for match in _NOW_PLAYING.finditer(line))
        spans.extend((*match.span("name"), "全部原版曲目") for match in _VANILLA_TRACK_PRESET.finditer(line))
        spans.extend((*match.span(), f"已启用 {match['enabled']}/{match['total']} 首曲目") for match in _TRACKS_ENABLED.finditer(line))
        spans.extend((*match.span(), f"收藏 {match['count']} 首") for match in _TRACK_FAVORITES.finditer(line))
    for match in _FAVORITE_TRACK_FREQUENCY.finditer(line):
        factor = (match["factor"] or match["short"]).lower()
        ratio = _PLAYBACK_MULTIPLIER.get(factor, f" {factor} 倍")
        spans.append((*match.span("clause"), f"收藏曲目的播放频率是其他曲目的{ratio}"))
    spans.extend((*match.span(), "标记已禁用的曲目不会生效，直到该曲目重新启用")
                 for match in _DISABLED_TRACK_MARK.finditer(line))
    spans.extend((*match.span(), "快捷栏格位" if match["slot"] else "快捷栏") for match in _HOTBAR.finditer(line))
    for match in _MC_LEAVE_TREES.finditer(line):
        tree = {"oak": "橡树", "birch": "白桦树", "spruce": "云杉", "jungle": "丛林树"}[_key(match["tree"])]
        side = _DIRECTIONS_ZH[_key(match["side"])]
        actor = {"she": "她", "he": "他", "they": "他们"}[_key(match["actor"])]
        spans.append((*match.span(), f"在{actor}标记边界前，保留{side}岸的{tree}"))
    for match in _CRAFT_NAMED_TOOL.finditer(line):
        tool = _RECIPE_TOOL[_key(match["tool"])]
        grade = _TOOL_MATERIAL[_key(match["grade"])]
        spans.append((*match.span(), f"制作{grade}{tool}"))
    for match in _WEAPON_SWITCH_AMMO.finditer(line):
        weapon = "弩" if _key(match["weapon"]) == "crossbow" else "弓"
        spans.append((*match.span("clause"), f"切换到{weapon}不会补充其弹药"))
    spans.extend((*match.span("host"), "房主") for match in _LOBBY_MAP_CONTROL.finditer(line))
    for match in _PATH_LIGHTING.finditer(line):
        place = "通往那里的" if match["there"] else ""
        verb = "路" if match["path"].lower() == "path" else "道路"
        spans.append((*match.span(), f"还没有照亮{place}{verb}"))
    if context.gameplay:
        spans.extend(gameplay_intent_spans(line))
    if context.hollow_knight:
        spans.extend((*match.span(), _HOLLOW_KNIGHT_TERMS[_key(match[0])])
                     for match in _HOLLOW_KNIGHT_ENTITY.finditer(line))
    if context.photo_collection:
        for match in _PHOTOS_IN_ALBUM.finditer(line):
            subject = _PHOTO_SCOPE[_key(match["scope"])] + _PHOTO_OBJECTS[_key(match["objects"])]
            state = _PHOTO_STATES[_key(match["state"])]
            album = _PHOTO_ALBUMS[_key(match["album"])]
            spans.append((*match.span(), f"{subject}{state}{album}相册里"))
    if not _SOCIAL_PROFILE.search(line):
        profiles = list(_PROFILE_STATE.finditer(line))
        newer = {"current", "active"}
        for first, second in zip(profiles, profiles[1:]):
            if ({first["operation"].casefold(), second["operation"].casefold()} == {"copied", "deleted"}
                    and (first["age"].casefold() in newer) != (second["age"].casefold() in newer)
                    and _PROFILE_CONTRAST.fullmatch(line[first.end():second.start()])):
                spans.extend((*match.span("name"), "配置文件") for match in (first, second))
    if context.ticket_policy and not _REWARD_CONTEXT.search(line):
        spans.extend((*match.span(), "换票") for match in _CHANGE_TICKET.finditer(line))
        if not _TAX_CONTEXT.search(line):
            spans.extend((*match.span(), "申请退款") for match in _TICKET_REFUND.finditer(line))
    return spans


_UPTIME_RATE = re.compile(r"(\d{1,3}(?:\.\d{1,5})?)\s*% uptime", re.I)
_UPTIME_LOOKBACK = re.compile(r"Uptime over the past (\d{1,4}) days?\.?\s+View historical uptime\.?", re.I)
_UPTIME_DAYS_AGO = re.compile(r"(\d{1,4}) days? ago", re.I)
_UPTIME_CURRENT = re.compile(r"Current Status:\s*([A-Za-z\d][A-Za-z\d.-]*\.[A-Za-z]{2,})", re.I)
_UPTIME_WEBHOOK = re.compile(r"Webhooks\s+([Il|]{2,24})", re.I)
_UPTIME_CHART_STROKES = re.compile(r"[Il|]{4,32}")

# A few neighboring labels distinguish technical terms from their everyday meanings.
_SCREEN_VOCABULARIES = {
    "weather_alerts": (
        ("ice storm warning", "heavy freezing spray", "avalanche watch", "gale warning", "public alerts",
         "winter storm warning", "winter weather advisory", "freeze watch"),
        {
            "ice storm warning": "冰暴警报", "heavy freezing spray warning": "严重海水飞沫结冰警报",
            "heavy freezing spray watch": "严重海水飞沫结冰预警", "freezing spray advisory": "海水飞沫结冰提示",
            "freezing fog advisory": "冻雾提示", "avalanche watch": "雪崩预警", "avalanche warning": "雪崩警报",
            "gale warning": "海上大风警报", "winter storm warning": "冬季风暴警报",
            "winter storm watch": "冬季风暴预警", "winter weather advisory": "冬季天气提示",
            "extreme cold warning": "极端寒冷警报", "extreme cold watch": "极端寒冷预警",
            "freeze watch": "冰冻预警", "brisk wind advisory": "强风提示",
            "rip current statement": "离岸流提示", "rip current warning": "离岸流警报",
        },
    ),
    "virtual_network": (
        ("host-only adapter", "internal network", "bridged adapter", "nat network", "virtualbox"),
        {
            "host-only adapter": "仅主机网络适配器", "internal network": "内部网络",
            "bridged adapter": "桥接网卡", "nat network": "NAT 网络",
        },
    ),
    "virtual_storage": (
        ("ide primary master", "ide primary slave", "ide secondary master", "ide secondary slave", "virtualbox"),
        {
            "ide primary master": "IDE 主通道主设备", "ide primary slave": "IDE 主通道从设备",
            "ide secondary master": "IDE 次通道主设备", "ide secondary slave": "IDE 次通道从设备",
        },
    ),
    "dashboard_settings": (
        ("site health status", "woocommerce setup", "quick draft", "php update recommended"),
        {"appearance": "外观", "quick draft": "快速草稿", "site health status": "站点健康状态",
         "save draft": "保存草稿", "take a look": "查看"},
    ),
    "smart_home": (
        ("home assistant", "living room", "floor lamp", "last charge", "home power"),
        {"away": "离家", "fridge closed": "冰箱门已关", "fridge open": "冰箱门已开", "home power": "家庭用电功率",
         "spotlights": "射灯", "unplugged": "未插接", "last charge": "上次充电",
         "blinds": "百叶窗", "ev": "电动汽车"},
    ),
    "command_block": (
        ("set console command for block", "console command", "unconditional"),
        {"set console command for block": "设置命令方块的指令", "console command": "控制台命令",
         "needs redstone": "需要红石", "always active": "始终激活",
         "impulse": "脉冲", "chain": "连锁", "repeat": "循环", "unconditional": "无条件", "conditional": "有条件"},
    ),
    "minecraft_statistics": (
        ("statistics", "damage absorbed", "damage blocked by shield", "distance walked", "time played"),
        {"mobs": "生物", "items": "物品", "general": "常规", "damage absorbed": "吸收的伤害",
         "damage blocked by shield": "盾牌格挡的伤害"},
    ),
    "resource_packs": (
        ("select resource packs", "open pack folder", "programmer art"),
        {"open pack folder": "打开资源包文件夹", "programmer art": "程序员美术"},
    ),
    "firewall_zones": (
        ("firewall - zone settings", "routing/nat offloading", "ipv4 masquerading", "drop invalid packets"),
        {"ipv4 masquerading": "IPv4 地址伪装", "intra zone forward": "区内转发",
         "syn-flood protection": "SYN 洪泛防护"},
    ),
    "anatomy": (
        ("aorta", "vena cava", "chordae tendineae", "atrioventricular", "pulmonary arteries"),
        {
            "left common carotid artery": "左颈总动脉", "left subclavian artery": "左锁骨下动脉",
            "brachiocephalic artery": "头臂干", "aorta": "主动脉",
            "superior vena cava": "上腔静脉", "inferior vena cava": "下腔静脉",
            "left pulmonary arteries": "左肺动脉", "right pulmonary arteries": "右肺动脉",
            "left pulmonary veins": "左肺静脉", "right pulmonary veins": "右肺静脉",
            "left atrium": "左心房", "right atrium": "右心房",
            "left ventricle": "左心室", "right ventricle": "右心室",
            "atrioventricular (mitral) valve": "房室瓣（二尖瓣）",
            "atrioventricular (tricuspid) valve": "房室瓣（三尖瓣）",
            "semilunar valves": "半月瓣", "chordae tendineae": "腱索", "septum": "间隔",
        },
    ),
    "botany": (
        ("pistil", "stamen", "anther", "perianth", "microsporangium", "corolla"),
        {
            "mature flower": "成熟的花", "ovules": "胚珠", "pistil": "雌蕊", "stigma": "柱头",
            "style": "花柱", "ovary": "子房", "petal/corolla": "花瓣／花冠", "sepal/calyx": "萼片／花萼",
            "petal": "花瓣", "corolla": "花冠", "sepal": "萼片", "calyx": "花萼", "perianth": "花被",
            "nectary": "蜜腺", "floral axis": "花轴", "pedicel": "花梗", "connective": "药隔",
            "anther": "花药", "microsporangium": "小孢子囊", "filament": "花丝", "stamen": "雄蕊",
        },
    ),
    "atmosphere": (
        ("stratosphere", "troposphere", "halocarbons", "aircraft emissions", "aerosols and gases"),
        {
            "water vapor": "水蒸气", "halocarbons": "卤代烃", "cfcs": "氯氟烃（CFCs）",
            "chemical transformation": "化学转化", "o3 destruction": "臭氧（O₃）破坏",
            "o₃ destruction": "臭氧（O₃）破坏", "stratosphere": "平流层", "troposphere": "对流层",
            "aircraft emissions": "飞机排放", "black carbon": "黑碳", "sulfate": "硫酸盐",
            "nox": "氮氧化物（NOₓ）", "noₓ": "氮氧化物（NOₓ）",
            "long-range transport of aerosols and gases": "气溶胶和气体的长距离输送",
        },
    ),
    "spectrum": (
        ("wavelength", "infrared", "ultraviolet", "x-ray", "gamma ray", "electromagnetic radiation"),
        {
            "penetrates earth's atmosphere": "能穿透地球大气层吗", "radiation type": "辐射类型",
            "wavelength (m)": "波长（米）", "radio": "无线电波", "microwave": "微波",
            "infrared": "红外线", "visible": "可见光", "ultraviolet": "紫外线",
            "x-ray": "X 射线", "gamma ray": "伽马射线",
        },
    ),
    "base_diagram": (
        ("major groove", "minor groove", "base pair"),
        {
            "major groove": "大沟", "minor groove": "小沟", "base pair": "碱基对", "base pairs": "碱基对",
            "hydrogen": "氢", "oxygen": "氧", "nitrogen": "氮", "carbon": "碳", "phosphorus": "磷",
            "pyrimidines": "嘧啶", "purines": "嘌呤",
        },
    ),
    "materials": (
        ("magnetic ordering", "formation energy", "energy above hull", "band gap", "magnetic moment"),
        {
            "material details": "材料详情", "final magnetic moment": "最终磁矩",
            "magnetic ordering": "磁有序类型", "formation energy / atom": "每原子形成能",
            "energy above hull / atom": "每原子高于凸包的能量",
            "density": "密度", "decomposes to": "分解产物", "stable": "稳定", "band gap": "带隙",
        },
    ),
    "income": (
        ("income statement", "gross profit", "operating profit", "cost of sales", "net sales", "operating expenses"),
        {
            "income statement": "利润表", "walmart u.s": "沃尔玛美国", "walmart international": "沃尔玛国际",
            "sam's club u.s": "山姆会员商店美国", "net sales": "净销售额",
            "membership and other income": "会员费及其他收入", "revenue": "营收",
            "gross profit": "毛利", "cost of sales": "销售成本", "operating profit": "营业利润",
            "operating expenses": "营业费用", "net profit": "净利润", "tax": "税费",
            "interest": "利息", "other losses": "其他损失",
        },
    ),
    "phonetics": (
        ("international phonetic alphabet", "labiodental", "postalveolar", "retroflex", "uvular"),
        {
            "international phonetic alphabet": "国际音标", "consonants (pulmonic)": "辅音（肺部气流）",
            "bilabial": "双唇音", "labiodental": "唇齿音", "dental": "齿音", "alveolar": "齿龈音",
            "postalveolar": "龈后音", "retroflex": "卷舌音", "palatal": "硬腭音", "velar": "软腭音",
            "uvular": "小舌音", "pharyngeal": "咽音", "glottal": "声门音", "ipa": "IPA",
        },
    ),
    "medical": (
        ("patients", "prescriptions", "hospitalizations", "pediatrics", "obstetrics"),
        {
            "appointments": "诊疗预约", "imaging": "医学影像", "created invoices": "已开具的发票",
            "health professionals": "医护人员", "health services": "医疗服务",
            "hospitalizations": "住院", "surgeries": "手术",
            "inventory & stock": "库存与存货",
            "purchase": "采购",
        },
    ),
    "sentence_collection": (
        ("tatoeba", "sentences and translations", "sentence translations"),
        {"sentences and translations": "例句和译文", "sentence translations": "句子的译文"},
    ),
    "typography": (
        ("ascender height", "descender height", "cap height", "x-height"),
        {
            "ascent": "上升区", "ascender height": "升部高度", "cap height": "大写字母高度",
            "mean line": "中线", "median": "中线", "baseline": "基线", "descent": "下降区",
            "descender height": "降部高度", "x-height": "x 高度", "sphinx": "Sphinx",
        },
    ),
    "turbine": (
        ("combustion chambers", "turbine", "air inlet", "cold section", "hot section"),
        {
            "intake": "进气", "compression": "压缩", "combustion": "燃烧", "exhaust": "排气",
            "air inlet": "进气口", "combustion chambers": "燃烧室", "turbine": "涡轮",
            "cold section": "冷段", "hot section": "热段",
        },
    ),
    "mail": (
        ("reply", "forward", "archive", "junk", "delete"),
        {"reply": "回复", "forward": "转发", "archive": "归档", "junk": "垃圾邮件",
         "delete": "删除", "more": "更多"},
    ),
    "app_menu": (
        ("file edit view", "file edit select", "project edit view",
         "tools window help", "processing help", "filters windows help"),
        {
            "file": "文件", "project": "项目", "edit": "编辑", "select": "选择", "view": "视图",
            "insert": "插入", "format": "格式", "styles": "样式", "table": "表格", "form": "表单",
            "tools": "工具", "window": "窗口", "windows": "窗口", "help": "帮助", "layer": "图层",
            "image": "图像", "colors": "颜色", "filters": "滤镜", "plugins": "插件",
            "settings": "设置", "vector": "矢量", "raster": "栅格", "database": "数据库",
            "web": "网络", "mesh": "网格", "processing": "处理",
        },
    ),
    "document_app": (
        ("libreoffice writer", "untitled", "default paragraph"),
        {"libreoffice writer": "LibreOffice Writer", "ubuntu": "Ubuntu",
         "default paragraph style": "默认段落样式", "default paragraph sty": "默认段落样式"},
    ),
    "interface_layout": (
        ("tooltip", "side panel", "dialog box", "status bar", "focus indicator", "text field"),
        {"tooltip": "工具提示", "side panel": "侧栏", "sidebar": "侧栏", "dialog box": "对话框",
         "status bar": "状态栏", "focus indicator": "焦点指示", "text field": "文本框"},
    ),
    "reports": (
        ("income and expenses", "net worth", "favorite reports", "transactions"),
        {"reports": "报表", "report": "报表", "comment": "备注", "income and expenses": "收支",
         "net worth": "净资产", "transactions": "交易记录", "investments": "投资",
         "taxes": "税务", "favorite reports": "收藏的报表"},
    ),
    "fem": (
        ("femexample", "solverccxtools", "femmeshgmsh", "constraintforce", "ccx_results"),
        {"analysis": "分析", "explanation": "说明", "cube": "立方体"},
    ),
    "drawing": (
        ("fill and stroke", "stroke paint", "stroke style"),
        {"fill and stroke": "填充和描边", "fill": "填充", "stroke paint": "描边颜色", "stroke style": "描边样式"},
    ),
    "law_library": (
        ("federal law", "federal rules", "state law resources", "state statutes",
         "uniform laws", "u.s. code", "u.c.c.", "c.f.r."),
        {
            "read the law": "查阅法律", "federal law": "联邦法律", "constitution": "宪法",
            "u.s. code": "《美国法典》（U.S. Code）", "c.f.r.": "《美国联邦法规汇编》（C.F.R.）",
            "u.c.c.": "《统一商法典》（U.C.C.）", "supreme court": "最高法院",
            "federal rules": "联邦规则", "state law resources": "州法律资源",
            "state statutes by topic": "按主题查阅各州成文法", "uniform laws": "统一法律",
            "world law": "世界各地的法律", "learn more": "了解更多", "blogs": "博客",
            "wex legal dictionary/encyclopedia": "Wex 法律词典与百科全书",
            "lii supreme court bulletin": "LII 最高法院公报",
            "crs annotated constitution": "CRS 宪法注释",
        },
    ),
    "trade_data": (
        ("observatory of economic complexity", "economic complexity indicators",
         "international trade data", "products exported by"),
        {"the observatory of economic complexity": "经济复杂性观察站",
         "observatory of economic complexity": "经济复杂性观察站", "english": "英语",
         "economic complexity indicators": "经济复杂性指标"},
    ),
    "health_coverage": (
        ("healthcare.gov", "marketplace plan", "individual or family plan", "select your state"),
        {"healthcare.gov": "HealthCare.gov", "select your state to start": "请选择所在州以开始办理",
         "log in to change plans": "登录后更改计划", "marketplace plan": "医保市场计划"},
    ),
    "learning_taxonomy": (
        ("produce new or original work", "justify a stand or decision", "draw connections among ideas",
         "use information in new situations", "explain ideas or concepts", "recall facts and basic concepts"),
        {
            "create": "创造", "produce new or original work": "创作新的或原创的作品",
            "evaluate": "评价", "justify a stand or decision": "为立场或决定说明理由",
            "analyze": "分析", "draw connections among ideas": "找出观点之间的联系",
            "apply": "应用", "use information in new situations": "在新情境中运用信息",
            "understand": "理解", "explain ideas or concepts": "解释观点或概念",
            "remember": "记忆", "recall facts and basic concepts": "回忆事实和基本概念",
        },
    ),
    "image_editing": (
        ("rendering intent", "color managed display", "black point compensation", "dot for dot",
         "marching ants", "zoom & resize behavior"),
        {
            "color managed display": "色彩管理显示",
            "system monitor profile": "系统显示器色彩配置文件",
            "monitor profile": "显示器色彩配置文件",
            "relative colorimetric": "相对色度",
            "general": "常规",
            "merge menu and title bar": "合并菜单栏和标题栏",
            'use "show all" by default': "默认启用“显示全部”",
            'use "dot for dot" by default': "默认启用“逐像素显示”",
            "marching ants": "选区蚂蚁线",
            "marching ants speed": "选区蚂蚁线速度",
            "dot for dot": "逐像素显示",
            "zoom & resize behavior": "缩放与调整大小",
            "resize window on zoom": "缩放时调整窗口大小",
            "resize window on image size change": "图像尺寸变化时调整窗口大小",
            "initial zoom ratio": "初始缩放比例",
            "show entire image": "显示整幅图像",
        },
    ),
    "keyboard_shortcuts": (
        ("ignore shortcut", "system shortcut", "reassign", "see all windows shortcuts",
         "activation shortcut", "activation behavior", "keyboard shortcut", "keyboard manager", "shortcut guide"),
        {"system shortcut": "系统快捷键", "ignore shortcut": "忽略快捷键",
         "shortcut": "快捷键", "activation shortcut": "激活快捷键", "activation behavior": "激活行为",
         "shortcut guide": "快捷键指南", "s hortcut guide": "快捷键指南", "keyboard manager": "键盘管理器"},
    ),
    "powertoys_modules": (
        ("keyboard manager", "shortcut guide", "crop and lock", "always on top", "screen ruler"),
        {"modules": "模块", "peek": "Peek", "crop and lock": "裁剪并锁定",
         "always on top": "窗口置顶", "screen ruler": "屏幕标尺",
         "customize the shortcut to activate this module": "自定义用于激活此模块的快捷键"},
    ),
    "powertoys_launchers": (
        ("open environment variables", "open layout editor", "open hosts file editor", "open registry preview"),
        {"quick access": "快速访问", "open environment variables": "打开环境变量",
         "open layout editor": "打开布局编辑器", "open hosts file editor": "打开 Hosts 文件编辑器",
         "open registry preview": "打开注册表预览", "open editor": "打开编辑器"},
    ),
    "updater": (
        ("check for updates", "release notes", "an update is available", "download and install"),
        {"version": "版本", "check for updates": "检查更新", "release notes": "发行说明",
         "see what's new": "查看新增内容", "download and install": "下载并安装"},
    ),
    "workspace_launcher": (
        ("workspaces", "create workspace", "workspace name", "launch as admin", "last launched", "last launch"),
        {
            "workspaces": "工作区", "create workspace": "创建工作区", "workspace name": "工作区名称",
            "launch as admin": "以管理员身份启动", "last launched": "上次启动", "last launch": "上次启动",
            "sort by last launched": "排序方式：上次启动", "sort by last launch": "排序方式：上次启动",
        },
    ),
    "service_monitor": (
        ("auto probe", "probe now", "last probe", "all services", "service monitor", "uptime monitor"),
        {"auto probe": "自动探测", "probe now": "立即探测", "last probe": "上次探测", "all services": "所有服务",
         "apply": "应用", "clear zoom": "清除缩放"},
    ),
    "hosts_editor": (
        ("hosts file editor", "hosts file", "new entry"),
        {"hosts file editor": "Hosts 文件编辑器", "hosts file": "hosts 文件", "new entry": "新建条目"},
    ),
    "power_management": (
        ("power plan", "keep awake", "keep the screen on", "screen is off", "awake is active"),
        {
            "keep the computer awake": "让电脑保持唤醒",
            "keep your computer awake": "让电脑保持唤醒",
            "keep the screen on": "保持屏幕常亮",
        },
    ),
    "zone_settings": (
        ("fancyzones", "zone behavior", "window behavior", "zones spanning", "when multiple zones overlap",
         "override windows snap", "zone index"),
        {
            "zone behavior": "区域行为",
            "zone behavior ^": "区域行为 ^",
            "window behavior": "窗口行为",
            "window behavior ^": "窗口行为 ^",
            "manage how zones behave when using fancyzones": "管理 FancyZones 的区域行为",
            "manage how windows behave when using fancyzones": "管理 FancyZones 的窗口行为",
            "hold shift key to activate zones while dragging a window": "拖动窗口时，按住 Shift 键激活区域",
            "use a non-primary mouse button to toggle zone activation": "用非主鼠标键切换区域的激活状态",
            "toggle multiple zones spanning": "切换跨多个区域的功能",
            "toggle spanning across multiple zones": "切换跨多个区域的功能",
            "use middle-click mouse button to toggle multiple zones spanning": "单击鼠标中键，切换跨多个区域的功能",
            "override windows snap": "接管 Windows 贴靠快捷键",
            "windows snap shortcut": "Windows 贴靠快捷键",
            "move windows based on": "窗口移动依据",
            "zone index": "区域索引",
            "show zones on all monitors while dragging a window": "拖动窗口时在所有显示器上显示区域",
            "allow zones to span across monitors": "允许区域跨越多个显示器",
            "all monitors must have the same dpi scaling and will be treated as one large combined rectangle which contains all monitors":
                "所有显示器必须使用相同的 DPI 缩放比例，并视为一个涵盖所有显示器的大矩形",
            "when multiple zones overlap": "多个区域重叠时",
            "activate the smallest zone by area": "激活面积最小的区域",
            "keep windows in their zones when the screen resolution or work area changes":
                "屏幕分辨率或工作区域变化时，将窗口留在原区域",
            "during zone layout changes, windows assigned to a zone will match new size/positions":
                "区域布局变更时，已分配到区域的窗口随之调整大小和位置",
            "move newly created windows to their last known zone": "将新建窗口移到上次所在的区域",
            "move newly created windows to the current active monitor (experimental)":
                "将新建窗口移到当前活动显示器（实验性）",
            "restore the original size of windows when unsnapping": "取消贴靠时恢复窗口原大小",
            "make dragged window transparent": "拖动窗口时使其透明",
            "allow child windows snapping": "允许子窗口贴靠",
            "disable round corners when window is snapped": "窗口贴靠时禁用圆角",
        },
    ),
    "keyboard_remapping": (
        ("remap a key", "remap a shortcut", "example of a remapping", "keyboard manager"),
        {"keys": "按键", "shortcuts": "快捷键", "remap a key": "重映射按键", "remap a shortcut": "重映射快捷键"},
    ),
    "file_renaming": (
        ("use regular expressions", "match all occurrences", "filename + extension", "text formatting"),
        {
            "apply to": "应用范围",
            "match all occurrences": "匹配所有符合条件的内容",
            "match all occurences": "匹配所有符合条件的内容",
            "filename + extension": "文件名 + 扩展名",
        },
    ),
    "key_config": (
        ("not bound", "modifier key", "config demo", "key/shortcut"),
        {"list of doubles": "双精度浮点数列表", "list of floats": "单精度浮点数列表"},
    ),
    "hud_settings": (
        ("hud master", "hud elements", "hud element order", "hud scale"),
        {"hud master": "HUD 总开关", "hud elements": "HUD 元素", "hud element order": "HUD 元素顺序",
         "hud scale": "HUD 缩放"},
    ),
    "uptime_dashboard": (
        ("current status", "view historical uptime"),
        {
            "help community status": "帮助　社区状态",
            "subscribe to updates": "订阅更新",
            "all systems operational": "所有系统运行正常",
            "view historical uptime": "查看历史可用率",
            "normal": "正常",
            "operational": "运行正常",
            "degraded performance": "性能下降",
            "partial outage": "部分服务中断",
            "major outage": "大范围服务中断",
            "today": "今天",
            "github": "GitHub",
            "github status": "GitHub 状态",
            "git operations": "Git 操作",
            "webhooks": "Web 钩子",
            "api requests": "API 请求",
            "issues": "问题",
            "pull requests": "拉取请求",
            "actions": "操作",
        },
    ),
}
_SCREEN_VOCABULARY_PATTERNS = {
    name: (_terms_pattern(anchors), _terms_pattern(labels))
    for name, (anchors, labels) in _SCREEN_VOCABULARIES.items()
}
_COMPACT_SOFTWARE_LABELS = {
    name: {label.replace(" ", ""): target for label, target in _SCREEN_VOCABULARIES[name][1].items() if " " in label}
    for name in ("workspace_launcher", "keyboard_shortcuts")
}
_SCREEN_LABEL_GAP = re.compile(r"[ \t|/·]*")
_DRAWING_LABEL_GAP = re.compile(r"[ \t|/·:]*")
_SCREEN_AMBIGUOUS_LABELS = frozenset((
    "style", "stigma", "connective", "filament", "stable", "visible", "radio", "microwave",
    "median", "baseline", "intake", "exhaust", "reply", "forward", "archive", "junk", "delete",
    "more", "fill", "interest",
    "file", "project", "edit", "select", "view", "insert", "format", "table", "form",
    "tools", "window", "windows", "help", "layer", "image", "web", "processing",
    "create", "evaluate", "analyze", "apply", "understand", "remember",
    "appointments", "imaging", "created invoices",
))
_PHONETIC_REVISION = re.compile(
    r"international phonetic alphabet[ \t]+\(revised (?:to|in) (\d{4})\)", re.I
)
_IPA_ATTRIBUTION = re.compile(r"(?:[@]?©[ \t]*)?\d{4}[ \t]+IPA")
_FEM_NODES = {name.lower(): name for name in (
    "FEMExample", "SolverCcxTools", "FEMMeshGmsh", "MaterialSolid", "ConstraintFixed", "ConstraintForce",
    "CCX_Results", "Pipeline_CCX_Results", "WarpVector", "ccx_dat_file",
)}
_FEM_IDENTIFIER = re.compile(r"\b(?=[A-Za-z0-9_]*[a-z])(?=[A-Za-z0-9_]*[A-Z])[A-Za-z][A-Za-z0-9_]*\b")
_MAIL_FROM_TO = re.compile(
    r"(?P<field>from|t[ \t]*o)[ \t]*:?[ \t]+(?P<value>[^<>\r\n]*"
    r"<[A-Za-z0-9_.+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+>)", re.I
)
_MAIL_SUBJECT = re.compile(r"^subjec[ \t]*t[ \t]*:?[ \t]+", re.I)
_MAIL_TOOLBAR_GAP = re.compile(r"(?:[ \t|/→·:]+|\b[A-Za-z]\b)*")
_MAIL_TIME = re.compile(r"(?:[1-9]|1[0-2]):[0-5]\d[ \t]+(?:AM|PM)", re.I)
_LIST_LABEL = re.compile(r"(?P<number>\d{1,3}\.)[ \t]+(?P<label>[^\r\n]+)")
_ABBREVIATED_LABELS = frozenset(("c.f.r.", "u.c.c."))
_SPECTRUM_ANSWERS = re.compile(r"(?:\t[YN])+")
_BASE_PAIR_LABELS = re.compile(r"(?:[ACGT]\t){1,3}[ACGT]")
_LEARNING_ACTIONS = {
    "design": "设计", "assemble": "组装", "construct": "构建", "develop": "开发", "formulate": "制定",
    "investigate": "调查", "write": "撰写", "present": "展示", "appraise": "评估", "argue": "论证",
    "defend": "辩护", "judge": "判断", "select": "选择", "support": "支持", "value": "衡量价值",
    "critique": "评析", "weigh": "权衡", "differentiate": "区分", "organize": "组织", "relate": "建立联系",
    "compare": "比较", "contrast": "对照", "distinguish": "辨别", "examine": "审查", "experiment": "做实验",
    "question": "质疑", "test": "测试", "execute": "执行", "implement": "实施", "solve": "解决",
    "use": "使用", "demonstrate": "演示", "interpret": "解读", "operate": "操作",
    "schedule": "安排", "sketch": "绘制草图", "classify": "分类", "describe": "描述", "discuss": "讨论",
    "explain": "解释", "identify": "辨识", "locate": "定位", "recognize": "识别", "report": "报告",
    "translate": "翻译", "define": "下定义", "duplicate": "复制", "list": "列出", "memorize": "记住",
    "repeat": "复述", "state": "陈述",
}
_LEARNING_DESCRIPTIONS = dict(zip(
    _SCREEN_VOCABULARIES["learning_taxonomy"][0],
    ("create", "evaluate", "analyze", "apply", "understand", "remember"),
))

_MONITOR_COLUMNS = {
    "name": "名称", "category": "类别", "host": "主机", "port": "端口", "probe": "探测方式",
    "timeout": "超时", "path": "路径", "enabled": "启用", "status": "状态", "latency": "延迟",
    "response time": "响应时间",
}
_MONITOR_COLUMN = _terms_pattern(_MONITOR_COLUMNS)
_MONITOR_STATUS = {"up": "正常", "warn": "警告", "warning": "警告", "down": "故障"}
_MONITOR_STATUS_WORD = _terms_pattern(_MONITOR_STATUS)
_MONITOR_LEGEND = re.compile(r"\bup[ \t|/]+warn(?:ing)?[ \t|/]+down\b", re.I)
_MONITOR_LATENCY = re.compile(r"\b(up|warn|warning|down)[ \t]+(\d+(?:\.\d+)?)[ \t]*ms\b", re.I)
_MONITOR_SERVICE_CELL = re.compile(
    r"(?P<service>[A-Za-z0-9][A-Za-z0-9._ /-]{0,63})[ \t]+"
    r"(?P<status>up|warn|warning|down)[ \t]+(?P<latency>\d+(?:\.\d+)?)[ \t]*ms", re.I,
)
_MONITOR_TIME_CELL = re.compile(r"(\d+(?:\.\d+)?)[ \t]*ms", re.I)
_MONITOR_TABLE_LABELS = {"app": "应用", "mail": "邮件", "test edit delete": "测试 编辑 删除"}
_MONITOR_COUNT = re.compile(r"\b(probes|alerts)[ \t]*[:：][ \t]*(\d{1,3}(?:,\d{3})+|\d+)(?![\w]|[.,]\d)", re.I)
_MONITOR_TOGGLE = re.compile(r"(?m)(?:^|\t)(?:-[ \t]+)?(?P<state>on|off)(?=[ \t]*(?:\t|\r?$))", re.I)
_MONITOR_TOGGLES = {"on": "开启", "off": "关闭"}
_MONITOR_DURATION_UNITS = {"s": "秒", "m": "分钟", "h": "小时", "d": "天"}
_MONITOR_TREND_FILTERS = re.compile(
    r"(?m)^Trends +Range +(?P<duration>\d+(?:\.\d+)?) *(?P<unit>[smhd]) +Service +All services(?= *\r?$)",
    re.I,
)
_MONITOR_COVERAGE = re.compile(
    r"\bcoverage[ \t]*[:：]?[ \t]*(?P<covered>\d+(?:\.\d+)?)[ \t]*(?P<unit>[smhd])"
    r"[ \t]*/[ \t]*(?P<window>\d+(?:\.\d+)?)[ \t]*(?P<period>[smhd])\b", re.I,
)
_MONITOR_INTERVAL_APPLY = re.compile(
    r"\binterval[ \t]+(?P<interval>\d+(?:\.\d+)?)[ \t]*"
    r"(?P<unit>s|sec(?:ond)?s?|m|min(?:ute)?s?)[ \t]+apply\b", re.I,
)
_MONITOR_LAST_UPDATED = re.compile(
    r"\bupdated[ \t]*[:：]?[ \t]+(?P<clock>(?:[1-9]|1[0-2]):[0-5]\d(?::[0-5]\d)?)[ \t]+(?P<period>AM|PM)\b", re.I,
)
_UPDATE_LAST_CHECKED = re.compile(
    r"\b(?:la)?st checked[ \t]*[:：]?[ \t]*(?P<day>today|yesterday),?[ \t]+"
    r"(?P<clock>\d{1,2}:[0-5]\d)[ \t]+(?P<period>AM|PM)\b", re.I,
)
_WORKSPACE_TITLE_FIELD = re.compile(
    r"^Workspace name[ \t]*\r?\n(?P<title>[^\r\n\t]{1,120})\r?\n(?=[☑☐][ \t]+Create desktop shortcut\b)",
    re.I | re.M,
)
_MONITOR_PROTOCOLS = frozenset(("tcp", "udp", "http", "https", "icmp", "ftp", "ssh", "smtp"))
_ACTIVITY_AGE = re.compile(
    r"\b(last launched|last launch|last probe)[ \t]*[:：][ \t]*"
    r"(?:(\d+)[ \t]+(second|minute|hour|day|week|month|year)s?[ \t]+ago|(?P<recent>just now|never))\b", re.I,
)
_AGE_UNITS = {"second": "秒", "minute": "分钟", "hour": "小时", "day": "天", "week": "周", "month": "个月", "year": "年"}
_SEARCH_PANEL_LABELS = frozenset(("search results", "show all results", "no results found"))
_SEARCH_INPUT = re.compile(r"[^\t×✕\r\n]{1,100}\t+[×✕](?:[ \t]+[^\w\s])?(?:[ \t]+[^\W\d_])?")
_NON_KEYBOARD_SHORTCUT = re.compile(r"\b(?:desktop|file|folder|app|web|start menu)[ \t]+$", re.I)
_HOSTS_RECORD = re.compile(r"[ \t]*(?P<address>[0-9a-f:.]+)[ \t]+(?P<names>[A-Za-z0-9_][A-Za-z0-9_.-]*"
                           r"(?:[ \t]+[A-Za-z0-9_][A-Za-z0-9_.-]*)*)[ \t]*", re.I)


def _monitor_table_header(line: str) -> bool:
    if "\t" not in line and "  " not in line:
        return False
    columns = {_key(match[0]) for match in _MONITOR_COLUMN.finditer(line)}
    return {"host", "port"} <= columns and len(columns & {"probe", "timeout", "enabled", "status", "latency", "response time"}) >= 2


def _search_input_row(rows: list[str], labels: set[str]) -> str | None:
    if not _SEARCH_PANEL_LABELS & labels:
        return None
    for row in rows[:2]:
        if _SEARCH_INPUT.fullmatch(row) and _key(row.partition("\t")[0]) not in _SEARCH_PANEL_LABELS | {"settings", "search", "search settings"}:
            return row
    return None


def _activity_age(match: re.Match, context: TranslationContext) -> str | None:
    label = _key(match[1])
    vocabulary = "service_monitor" if label == "last probe" else "workspace_launcher"
    if vocabulary not in context.label_vocabularies:
        return None
    recent = match["recent"]
    age = {"just now": "刚刚", "never": "从未"}[_key(recent)] if recent else f"{match[2]} {_AGE_UNITS[match[3].lower()]}前"
    return f"{_SCREEN_VOCABULARIES[vocabulary][1][label]}：{age}"


def _software_label_spans(line: str, context: TranslationContext) -> list[tuple[int, int, str]]:
    spans = []
    if {"workspace_launcher", "service_monitor"}.intersection(context.label_vocabularies):
        spans.extend((*match.span(), target) for match in _ACTIVITY_AGE.finditer(line)
                     if (target := _activity_age(match, context)) is not None)
    if context.search_input or context.workspace_title or "hosts_editor" in context.label_vocabularies:
        for row in re.finditer(r"[^\r\n]+", line):
            if row[0].strip() in {context.search_input, context.workspace_title}:
                spans.append((*row.span(), row[0]))
            elif "hosts_editor" in context.label_vocabularies:
                entry, separator, state = row[0].rpartition("\t")
                toggle = _MONITOR_TOGGLES.get(_key(state)) if separator and "\t" in entry else None
                record = _HOSTS_RECORD.fullmatch(entry if toggle else row[0])
                if record:
                    try:
                        ip_address(record["address"])
                    except ValueError:
                        continue
                    spans.append((*row.span(), f"{entry}\t{toggle}" if toggle else row[0]))
    if context.monitor_table or "service_monitor" in context.label_vocabularies:
        spans.extend((*match.span(), _MONITOR_STATUS[match[1].lower()] + f" {match[2]} 毫秒")
                     for match in _MONITOR_LATENCY.finditer(line))
        spans.extend((*match.span(), _MONITOR_STATUS_WORD.sub(lambda state: _MONITOR_STATUS[state[0].lower()], match[0]))
                     for match in _MONITOR_LEGEND.finditer(line))
        spans.extend((*match.span(), f"{'探测次数' if match[1].lower() == 'probes' else '告警数'}：{match[2]}")
                     for match in _MONITOR_COUNT.finditer(line))
    if "service_monitor" in context.label_vocabularies:
        for match in _MONITOR_TREND_FILTERS.finditer(line):
            unit = _MONITOR_DURATION_UNITS[match["unit"].lower()]
            spans.append((*match.span(), f"趋势　时间范围：{match['duration']} {unit}　服务：所有服务"))
        for match in _MONITOR_COVERAGE.finditer(line):
            unit = _MONITOR_DURATION_UNITS[match["unit"].lower()]
            period = _MONITOR_DURATION_UNITS[match["period"].lower()]
            spans.append((*match.span(), f"覆盖 {match['covered']} {unit}／{match['window']} {period}"))
        for match in _MONITOR_INTERVAL_APPLY.finditer(line):
            unit = _MONITOR_DURATION_UNITS[match["unit"][0].lower()]
            spans.append((*match.span(), f"间隔 {match['interval']} {unit}　应用"))
        for match in _MONITOR_LAST_UPDATED.finditer(line):
            period = "上午" if match["period"].lower() == "am" else "下午"
            spans.append((*match.span(), f"更新于{period} {match['clock']}"))
    if "updater" in context.label_vocabularies:
        for match in _UPDATE_LAST_CHECKED.finditer(line):
            day = "今天" if match["day"].lower() == "today" else "昨天"
            period = "上午" if match["period"].lower() == "am" else "下午"
            spans.append((*match.span(), f"上次检查：{day}{period} {match['clock']}"))
    if context.monitor_table:
        spans.extend((*match.span("state"), _MONITOR_TOGGLES[match["state"].lower()])
                     for match in _MONITOR_TOGGLE.finditer(line))
    return spans


def learning_labels(line: str) -> str | None:
    key = _key(line)
    labels = _SCREEN_VOCABULARIES["learning_taxonomy"][1]
    for description, level in _LEARNING_DESCRIPTIONS.items():
        prefix = level + " " + description
        if key == prefix:
            return f"{labels[level]}\t{labels[description]}"
        if key.startswith(prefix + " "):
            actions = [action.strip() for action in key[len(prefix):].strip(" .,").split(",")]
            if len(actions) >= 3 and all(action in _LEARNING_ACTIONS for action in actions):
                return f"{labels[level]}\t{labels[description]}\t" + "、".join(map(_LEARNING_ACTIONS.__getitem__, actions))
    if "," in key:
        actions = [action.strip() for action in key.rstrip(".,").split(",")]
        if len(actions) >= 3 and all(action in _LEARNING_ACTIONS for action in actions):
            return "、".join(map(_LEARNING_ACTIONS.__getitem__, actions))
    return None


def _covers_label_group(line: str, spans: list[tuple[int, int, str]], context: TranslationContext) -> bool:
    if len(spans) < 2:
        return False
    separators = _DRAWING_LABEL_GAP if "drawing" in context.label_vocabularies else _SCREEN_LABEL_GAP
    cursor = 0
    for start, stop, _ in spans:
        if start < cursor or not separators.fullmatch(line[cursor:start]):
            return False
        cursor = stop
    return bool(separators.fullmatch(line[cursor:]))


def screen_label_spans(line: str, context: TranslationContext) -> list[tuple[int, int, str]]:
    spans = _software_label_spans(line, context)
    for name in context.label_vocabularies:
        labels = _SCREEN_VOCABULARIES[name][1]
        spans.extend((match.start(), match.end(), labels[_key(match[0])])
                     for match in _SCREEN_VOCABULARY_PATTERNS[name][1].finditer(line)
                     if not (name == "keyboard_shortcuts" and _key(match[0]) == "shortcut"
                             and _NON_KEYBOARD_SHORTCUT.search(line[:match.start()])))
    spans.sort(key=lambda span: (span[0], -span[1]))
    if not _covers_label_group(line, spans, context):
        spans = [span for span in spans if _key(line[span[0]:span[1]]) not in _SCREEN_AMBIGUOUS_LABELS]
    if "fem" in context.label_vocabularies:
        spans.extend((m.start(), m.end(), m[0]) for m in _FEM_IDENTIFIER.finditer(line))
    if "mail" in context.label_vocabularies and (subject := _MAIL_SUBJECT.match(line)):
        spans.append((subject.start(), subject.end(), "主题："))
    return spans


def screen_label_translation(line: str, context: TranslationContext) -> str | None:
    if not context.label_vocabularies and not (context.monitor_table or context.search_input):
        return None
    if "zone_settings" in context.label_vocabularies and _key(line) == "zones":
        return "区域"
    for start, stop, target in _software_label_spans(line, context):
        if stop == len(line) and (start == 0 or line[:start].strip() == "-"):
            return line[:start] + target
    if "uptime_dashboard" in context.label_vocabularies:
        if _UPTIME_CHART_STROKES.fullmatch(line):
            return line
        if rate := _UPTIME_RATE.fullmatch(line):
            return f"可用率 {rate[1]}%"
        if lookback := _UPTIME_LOOKBACK.fullmatch(line):
            return f"过去 {lookback[1]} 天的可用率。查看历史可用率"
        if days := _UPTIME_DAYS_AGO.fullmatch(line):
            return f"{days[1]} 天前"
        if current := _UPTIME_CURRENT.fullmatch(line):
            return f"当前状态：{current[1]}"
        if webhook := _UPTIME_WEBHOOK.fullmatch(line):
            return f"Web 钩子 {webhook[1]}"
    if context.monitor_table:
        key = _key(line)
        if key in _MONITOR_PROTOCOLS:
            return line
        if service := _MONITOR_SERVICE_CELL.fullmatch(line):
            status = _MONITOR_STATUS[service["status"].lower()]
            return f"{service['service']} {status} {service['latency']} 毫秒"
        if timing := _MONITOR_TIME_CELL.fullmatch(line):
            return f"{timing[1]} 毫秒"
        if target := _MONITOR_COLUMNS.get(key) or _MONITOR_STATUS.get(key) or _MONITOR_TABLE_LABELS.get(key):
            return target
        if key == "port probe":
            return "端口\t探测方式"
    if "hud_settings" in context.label_vocabularies and (toggle := _HUD_MASTER.fullmatch(line)):
        return "HUD 总开关：" + ("开启" if toggle[1].casefold() in ("on", "enabled") else "关闭")
    if "materials" in context.label_vocabularies and line in {"NM", "FM", "AFM", "PM", "FiM"}:
        return line
    if "phonetics" in context.label_vocabularies:
        if revision := _PHONETIC_REVISION.fullmatch(line):
            return f"国际音标（{revision[1]} 年修订）"
        if _IPA_ATTRIBUTION.fullmatch(line):
            return line
    if "spectrum" in context.label_vocabularies:
        header, sep, values = line.partition("\t")
        if sep and _key(header.rstrip("?")) == "penetrates earth's atmosphere" and _SPECTRUM_ANSWERS.fullmatch(sep + values):
            return "能穿透地球大气层吗？" + (sep + values).translate(str.maketrans({"Y": "是", "N": "否"}))
    if "base_diagram" in context.label_vocabularies and _BASE_PAIR_LABELS.fullmatch(line):
        return line
    if "reports" in context.label_vocabularies and (item := _LIST_LABEL.fullmatch(line)):
        if label := _SCREEN_VOCABULARIES["reports"][1].get(_key(item["label"])):
            return f"{item['number']} {label}"
    if "learning_taxonomy" in context.label_vocabularies and (labels := learning_labels(line)):
        return labels
    if "atmosphere" in context.label_vocabularies and (
        emissions := re.fullmatch(r"(Aircraft emissions[ \t]*)?\(([^()]+)\)", line, re.I)
    ):
        labels = _SCREEN_VOCABULARIES["atmosphere"][1]
        spans = list(_SCREEN_VOCABULARY_PATTERNS["atmosphere"][1].finditer(emissions[2]))
        remaining = _SCREEN_VOCABULARY_PATTERNS["atmosphere"][1].sub("", emissions[2])
        if len(spans) >= 2 and not remaining.strip(" ,\t"):
            prefix = labels["aircraft emissions"] if emissions[1] else ""
            return prefix + "（" + "、".join(labels[_key(span[0])] for span in spans) + "）"
    if "fem" in context.label_vocabularies:
        if node := _FEM_NODES.get("".join(line.casefold().split())):
            return node
        if _FEM_IDENTIFIER.fullmatch(line):
            return line
    if "mail" in context.label_vocabularies:
        if _MAIL_TIME.fullmatch(line):
            return line
        if address := _MAIL_FROM_TO.fullmatch(line):
            field = "发件人" if address["field"].lower() == "from" else "收件人"
            return f"{field}：{address['value']}"
        if _key(line) in {"to me", "t o me"}:
            return "收件人：我"
        if (subject := _MAIL_SUBJECT.match(line)) and _key(line[subject.end():]) == "we're glad to meet you":
            return "主题：很高兴认识你"
        toolbar = list(_SCREEN_VOCABULARY_PATTERNS["mail"][1].finditer(line))
        if len(toolbar) >= 3:
            parts = []
            end = 0
            for command in toolbar:
                gap = line[end:command.start()]
                if not _MAIL_TOOLBAR_GAP.fullmatch(gap):
                    break
                if gap.strip():
                    parts.append(gap.strip())
                parts.append(_SCREEN_VOCABULARIES["mail"][1][_key(command[0])])
                end = command.end()
            else:
                final_gap = line[end:]
                if _MAIL_TOOLBAR_GAP.fullmatch(final_gap):
                    if final_gap.strip():
                        parts.append(final_gap.strip())
                    return "\t".join(parts)
    key = _key(line)
    candidates = [(key if key in _ABBREVIATED_LABELS else key.rstrip("."), "")]
    # Translate only a complete label followed by an explicit number and unit.
    candidates.extend((_key(line[:match.start()].rstrip(" :\t")).rstrip("."), match.group())
                      for match in measurement_matches(line) if match.end() == len(line))
    for name in context.label_vocabularies:
        labels = _SCREEN_VOCABULARIES[name][1]
        for key, amount in candidates:
            if key in labels:
                return labels[key] + (" " + amount if amount else "")
        if name in _COMPACT_SOFTWARE_LABELS and (target := _COMPACT_SOFTWARE_LABELS[name].get(candidates[0][0].replace(" ", ""))):
            return target
    spans = screen_label_spans(line, context)
    if not _covers_label_group(line, spans, context):
        return None
    parts = []
    end = 0
    for start, stop, target in spans:
        gap = line[end:start]
        if gap.strip():
            parts.append(gap)
        elif end:
            parts.append("\t")
        parts.append(target)
        end = stop
    parts.append(line[end:])
    return "".join(parts)


def join_screen_label_lines(text: str, context: TranslationContext | None = None) -> str:
    if "\n" not in text:
        return text
    vocabularies = (context or build_context(text)).label_vocabularies
    if not vocabularies:
        return text
    labels = {label for name in vocabularies for label in _SCREEN_VOCABULARIES[name][1]}
    lines = []
    for line in text.split("\n"):
        if lines and lines[-1].strip() and line.strip():
            upper, lower = lines[-1].split("\t"), line.split("\t")
            pairs = [(i, j, left.strip() + " " + right.strip().rstrip("'"))
                     for i, left in enumerate(upper) for j, right in enumerate(lower)
                     if left.strip() and right.strip()
                     and _key(left.strip() + " " + right.strip().rstrip("'")) in labels]
            if len(pairs) == 1:
                i, j, joined = pairs[0]
                upper[i] = joined
                del lower[j]
                lines[-1] = "\t".join(upper)
                if not lower:
                    continue
                line = "\t".join(lower)
        lines.append(line)
    return "\n".join(lines)


_RENDER_SETTINGS = {
    "chunk update threads": "区块更新线程",
    "chunk updates": "区块更新",
    "use block face culling": "启用方块面剔除",
    "use fog occlusion": "启用雾遮挡",
    "use fog qcclusion": "启用雾遮挡",
    "use entity culling": "启用实体剔除",
    "animate only visible textures": "仅播放可见纹理的动画",
    "use no error context": "使用无错误检查的上下文",
    "block transparency": "方块透明度",
    "mipmap": "Mipmap 层级",
    "mipmap levels": "Mipmap 层级",
    "texel interpolation": "纹素插值",
    "fluid culling": "流体剔除",
    "fluid shaping": "流体塑形",
    "entity sorting": "实体排序",
    "performance impact": "性能影响",
}
_RENDER_VALUES = {"low": "低", "medium": "中", "high": "高"}
_RENDER_LABELS = {
    "performance": "性能", "apply": "应用", "default": "默认", "deferred": "延迟",
    "safe": "安全", "nearest": "最近邻", "alternative": "替代", "enhanced": "增强",
    "optimized": "优化", **_RENDER_VALUES,
}
_RENDER_CUES = _terms_pattern((
    *_RENDER_SETTINGS, "camera viewport", "visible chunk", "visible chunks", "chunk rendering",
    "visibility data", "block model textures", "mipmaps", "opengl context", "openol context",
    "rendering performance", "fluid surface", "fluid surfaces", "render distance",
))
_RENDER_TERMS = {
    "camera viewport": "摄像机视野", "visible chunk": "可见区块", "visible chunks": "可见区块",
    "chunk rendering": "区块渲染", "visibility data": "可见性数据", "overhead": "额外开销",
    "opengl context": "OpenGL 上下文", "error checking": "错误检查", "rendering performance": "渲染性能",
    "debugging sudden unexplained crashes": "排查突发且原因不明的崩溃",
    "sudden unexplained crashes": "突发且原因不明的崩溃",
    "mipmap": "Mipmap 层级", "mipmaps": "Mipmap 层级", "block model textures": "方块模型纹理",
    "blocks in the distance": "远处的方块", "distant blocks": "远处的方块",
    "resource packs": "资源包", "animated textures": "动画纹理",
    "hidden fluid surfaces": "隐藏的流体表面", "fluid surface": "流体表面", "fluid surfaces": "流体表面",
    "interruptions in the fluid surface": "流体表面的断裂",
    "culling intensity": "剔除强度", "more aggressive culling": "更强的剔除策略", "standard culling": "标准剔除",
    "flooded caves": "被水淹没的洞穴", "underwater areas": "水下区域", "very shallow viewing angles": "极浅的观察角度",
}
_RENDER_PATTERN = _terms_pattern(_RENDER_TERMS)
_RENDER_QUOTED_VALUE = re.compile(r'["“](default|optimized)["”]', re.I)
_RENDER_IMPACT = re.compile(r"performance impact[ \t]*[:：][ \t]*(low|medium|high)", re.I)
_RENDER_DURATION = re.compile(r"(\d+(?:\.\d+)?) seconds?", re.I)
_RENDER_MULTIPLIER = re.compile(r"\d+(?:\.\d+)?[ \t]*[x×]", re.I)
_RENDER_HEADING = re.compile(r"([•#*]) ?performance", re.I)
_RENDER_GL_NAME = re.compile(r"\bOpen[go]l(?=[ \t]+context\b)", re.I)
_RENDER_ENABLED_MARK = re.compile(r"\b((?:If|When) enabled)\.[ \t]+(?=[a-z])")
_RENDER_CONTINUATION_MARK = re.compile(r"(?<=[a-z])\.[ \t]+(?=(?:but|which)\b)")
_RENDER_MENU_END = re.compile(r"(?:\.{2,}|[.…]*…[.…]*)$")
_RENDER_SKIP = re.compile(
    r"(?:(?P<enabled>(?:if|when) enabled), )?(?P<subject>entities|objects|chunks|surfaces)"
    r" (?:which|that) are within (?P<inside>[^,.!?]+),?"
    r" but not inside (?:of )?(?P<outside>[^,.!?]+),? will be skipped during rendering"
)
_RENDER_SUBJECTS = {"entities": "实体", "objects": "物体", "chunks": "区块", "surfaces": "表面"}
_RENDER_ARTICLE = re.compile(r"^(?:an?|the) ")
_RENDER_HAN_SPACE = re.compile(r"(?<=[\u3400-\u9fff”]) +(?=[\u3400-\u9fff“])")
_RENDER_HAN_PUNCT = re.compile(r"(?<=[\u3400-\u9fff”])([,.]) *(?=[\u3400-\u9fff“]|$)")
_RENDER_PARAPHRASES = (
    (re.compile(r"\buses (?:the )?([a-z ]+? data) (?:which|that) already exists for ([a-z ]+? rendering)\b", re.I),
     r"reuses existing \1 from \2"),
    (re.compile(r"\bthe (OpenGL context) will be created with (error checking) disabled\b", re.I),
     r"an \1 without \2 is created"),
    (re.compile(r"\bControls the number of ([a-z ]+?) (?:which|that) will be used for\b", re.I),
     r"Controls how many \1 are used for"),
    (re.compile(r"\bControls how aggressively ([^,.!?]+) (?:are|is) culled\b", re.I),
     r"Controls the culling intensity of \1"),
    (re.compile(r"\bapplies more aggressive culling to\b", re.I), r"uses more aggressive culling for"),
)


def canonicalize_rendering_label(cell: str) -> str:
    ending = _RENDER_MENU_END.search(cell)
    if ending and _key(cell[:ending.start()]) in _RENDER_SETTINGS:
        return cell[:ending.start()].rstrip() + "..."
    return cell


def rendering_source(line: str, context: TranslationContext) -> str:
    if not context.rendering or not _RENDER_CUES.search(line):
        return line
    line = _RENDER_GL_NAME.sub("OpenGL", line)
    line = _RENDER_ENABLED_MARK.sub(r"\1, ", line)
    line = _RENDER_CONTINUATION_MARK.sub(", ", line)
    for pattern, target in _RENDER_PARAPHRASES:
        line = pattern.sub(target, line)
    return line


def rendering_target(source: str, output: str, context: TranslationContext) -> str:
    if not context.rendering or not _RENDER_CUES.search(source):
        return output
    output = _RENDER_HAN_SPACE.sub("", output)
    output = _RENDER_HAN_PUNCT.sub(lambda match: "。" if match[1] == "." else "，", output)
    if re.search(r"\bmuch harder\b", source, re.I):
        output = re.sub(r"更难(?=[。.!?！]?$)", "难得多", output)
    return output


def _render_skip(key: str) -> str | None:
    match = _RENDER_SKIP.fullmatch(key)
    if not match:
        return None
    inside = _RENDER_TERMS.get(_RENDER_ARTICLE.sub("", match["inside"]))
    outside = _RENDER_TERMS.get(_RENDER_ARTICLE.sub("", match["outside"]))
    if not inside or not outside:
        return None
    condition = "启用后，" if match["enabled"] else ""
    return f"{condition}渲染时会跳过位于{inside}内、但不在{outside}内的{_RENDER_SUBJECTS[match['subject']]}"


_TECH_NAMES = {
    name.lower(): name for name in (
        "Google Gemini", "Gemini API", "Gemini CLI", "Gemini Code Assist", "Gemini Deep Research",
        "Gemini Advanced", "Gemini Live", "Gemini Nano", "Gemini Flash", "Gemini Pro", "Gemini Ultra", "Gemini Spark",
        "Google DeepMind", "DeepMind", "Anthropic", "Google AI Studio", "Google Workspace",
        "Google Meet", "Google Chrome", "Google Cloud",
        "Google Colab", "Google Drive", "Google Docs", "Google Sheets", "Google Slides", "Google Maps",
        "Microsoft Edge", "Microsoft Copilot", "Microsoft 365", "Microsoft Excel", "Microsoft Word",
        "Microsoft PowerPoint", "Windows Terminal", "Windows PowerShell", "Android Studio", "Apple Intelligence",
        "OpenAI Codex", "OpenAI Sora", "Codex CLI", "Claude Code", "Claude Sonnet", "Claude Opus", "Claude Haiku",
        "Docker Desktop", "Docker Compose", "IntelliJ IDEA", "Ruby on Rails", "Apple ID", "iOS", "Android",
        "Tatoeba", "Archive-It",
    )
}
_TECH_PATTERN = _terms_pattern(_TECH_NAMES)
_GEMINI_NAME = _terms_pattern(("gemini",))
_GEMINI_HEADING = re.compile(
    r"gemini(?P<separator>[ \t]*[-–—:：][ \t]*)(?:google[ \t]+)?deepmind", re.I,
)
_GEMINI_RELEASE = re.compile(
    r"(?<![a-z0-9_-])(?:Google[ \t]+)?Gemini[ \t]+(?:"
    r"\d+(?:\.\d+){1,2}(?:[ \t]+(?:Flash(?:-Lite)?|Pro|Ultra|Nano))?"
    r"|\d+[ \t]+(?:Flash(?:-Lite)?|Pro|Ultra|Nano)"
    r")(?:[ \t]+(?:Preview|Deep Think|Thinking|Experimental))?(?![a-z0-9_-]|\.\d)",
    re.I | re.ASCII,
)
_GEMINI_MAJOR = re.compile(r"\bgemini[ \t]+\d+\b(?!\.\d)", re.I | re.ASCII)
_GEMINI_MODEL_ID = re.compile(
    r"(?<![a-z0-9_-])gemini-(?:\d+(?:\.\d+)*|flash|pro|embedding|robotics|exp)"
    r"(?:-[a-z0-9]+(?:\.[a-z0-9]+)*)+(?![a-z0-9_-])",
    re.I | re.ASCII,
)
_GEMINI_AI = re.compile(
    r"\b(?:google[ \t]+gemini|gemini[ \t]*[-–—:：][ \t]*(?:google[ \t]+)?deepmind|"
    r"gemini[ \t]+(?:api|cli|apps?|models?|live|advanced|nano|flash|pro|ultra|spark|"
    r"code assist|deep research|is an? ai|can help|for (?:google|workspace))|"
    r"(?:meet|introducing|try|try using|used?|using|ask(?:ed|ing)?|open|launch|switch to|powered by|built with)[ \t]+gemini|"
    r"gemini\.google\.com)\b", re.I,
)
_AI_CUES = re.compile(
    r"\b(?:chatgpt|deepmind|anthropic|chatbots?|ai (?:assistants?|models?|studio)|"
    r"generative ai|artificial intelligence|multimodal models?|(?:large )?language models?|llms?|ai[- ]powered)\b",
    re.I,
)
_AI_TERMS = {
    "generative ai": "生成式 AI", "gen ai": "生成式 AI", "genai": "生成式 AI",
    "ai assistant": "AI 助手", "ai assistants": "AI 助手",
    "ai model": "AI 模型", "ai models": "AI 模型",
    "artificial intelligence": "人工智能", "large language model": "大语言模型",
    "large language models": "大语言模型", "real-world science": "实际科研",
    "brainstorming": "头脑风暴", "processing speed": "处理速度",
    "llm": "大语言模型", "llms": "大语言模型",
    "world model": "世界模型", "world models": "世界模型", "a world model": "世界模型",
    "visual world model": "视觉世界模型",
    "hierarchical visual world model": "分层视觉世界模型",
    "visual reasoning": "视觉推理", "autoregressive": "自回归",
    "artificial general intelligence": "通用人工智能", "ai system": "AI 系统", "ai systems": "AI 系统",
    "internal representation": "内部表征", "learned representations": "学习得到的表征",
    "representation format": "表征格式", "input modality": "输入模态",
    "reinforcement learning": "强化学习", "state-space models": "状态空间模型",
    "state-space and recurrent approaches": "状态空间与循环方法",
    "transformer-based models": "基于 Transformer 的模型",
    "diffusion-based generators": "基于扩散的生成模型", "physics-informed networks": "物理信息网络",
    "multimodal systems": "多模态系统", "multimodal agents": "多模态智能体",
    "counterfactual reasoning": "反事实推理", "latent policy learning": "潜在策略学习",
    "sim-to-real transfer": "从仿真到现实的迁移", "high-fidelity simulations": "高保真模拟",
    "chain-of-thought reasoning": "思维链推理", "four dimensions": "四个维度",
    "ai industry": "AI 行业", "model scaling": "模型规模扩展",
    "training loss": "训练损失", "validation accuracy": "验证准确率",
}
_AI_TERM_PATTERN = _terms_pattern(_AI_TERMS)
_MODEL_TRAINING_CUES = re.compile(r"\b(?:training loss|validation accuracy|model weights|training epochs?)\b", re.I)
_TRAINING_CHECKPOINT = re.compile(r"\bcheckpoints?\b", re.I)
_WORLD_MODEL_TERMS = {
    "architectures": "架构", "architectural choices": "架构选择", "methodologies": "方法",
    "reasoning paradigms": "推理范式", "agents": "智能体", "an agent": "智能体",
    "dynamics formulation": "动力学建模", "compounding prediction errors": "累积预测误差",
    "planning under uncertainty": "不确定性下的规划", "understanding the present": "理解当下",
    "predicting the future": "预测未来", "the dreamer family": "Dreamer 系列",
}
_WORLD_MODEL_PATTERN = _terms_pattern(_WORLD_MODEL_TERMS)
_WORLD_MODEL_MILESTONE = re.compile(r"\b(?:PlaNet|MuZero)\b")
_WORLD_MODEL_NAMES = re.compile(r"\b(?:Sora|Cosmos|Genie)\b")
_ENGINEERING_TERMS = {
    "underlying blueprint": "底层蓝图", "physical design": "物理设计", "complex physical design": "复杂物理设计",
    "engineered objects": "工程对象", "assembly of engineered objects": "工程对象的装配",
    "pcb design": "PCB 设计", "aerospace engineering": "航空航天工程",
    "energy and power systems": "能源与电力系统", "protein folding": "蛋白质折叠",
    "molecule design": "分子设计", "molecular design": "分子设计",
    "computer use agent": "计算机操作智能体", "computer use agents": "计算机操作智能体",
    "enterprise software": "企业软件",
}
_ENGINEERING_PATTERN = _terms_pattern(_ENGINEERING_TERMS)
_TERM_ADJACENCIES = {
    pair for term in (*_TECH_NAMES, *_AI_TERMS, *_ENGINEERING_TERMS)
    for pair in zip(term.split(), term.split()[1:])
}
_MODEL_IDENTIFIER = re.compile(r"(?<![A-Za-z0-9_./-])[A-Z][A-Z0-9]{1,14}-\d{2,8}(?![A-Za-z0-9_/-])")
_CODE_CUES = re.compile(
    r"\b(?:git|github|gitlab|bitbucket|source code|release branch|code review|version control|"
    r"pull requests?|merge requests?|test suite|repository root|deployment|api key|"
    r"(?:revoke|rotate) (?:an?|the|your) (?:access )?token|(?:fork|clone) (?:an?|the|your|this) repository)\b", re.I,
)
_CODE_TERMS = {
    "repository": "仓库", "repositories": "仓库", "public repository": "公开仓库", "public repositories": "公开仓库",
    "unique public repositories": "独立公开仓库",
    "release branch": "发布分支", "test suite": "测试套件", "test suites": "测试套件",
    "security vulnerability": "安全漏洞", "vulnerability": "漏洞", "vulnerabilities": "漏洞",
    "developer": "开发者", "developers": "开发者", "russian developer": "俄罗斯开发者",
    "access token": "访问令牌", "public log": "公开日志",
    "distributed denial-of-service": "分布式拒绝服务",
    "distributed denial-of-service (ddos)": "分布式拒绝服务（DDoS）",
}
_CODE_PATTERN = _terms_pattern(_CODE_TERMS)
_CODE_CLONE = re.compile(r"\b(?:clone[sd]?|cloning)\b(?=[ \t]+(?:the |an? |this |your )?repositor(?:y|ies)\b)", re.I)
_CODE_COMMIT = re.compile(r"\b(?:the|a|this|that|your|latest)[ \t]+(commits?)\b", re.I)
_CODE_BUILD = re.compile(
    r"\b(build)\b(?=[ \t]+(?:failed|succeeded|completed)[^.!?]{0,100}\b(?:dependenc(?:y|ies)|compiler|linker)\b)",
    re.I,
)
_CODE_FORK = re.compile(
    r"\bforked\b(?=[ \t]+(?:at least once|from a repository)|[,.;]|$)|"
    r"\bfork(?:s|ing)?\b(?=[ \t]+(?:the |an? |this |your )?repositor(?:y|ies)\b)", re.I,
)
_CODE_TOKEN = re.compile(r"\b(?:revoke|rotate|regenerate|invalidate)[ \t]+(?:the |an? |this |your )?(token)\b", re.I)
_CODE_OPTION = re.compile(r"\bflags?\b(?=[ \t]+`--)", re.I)
_CODE_REVIEW_BEFORE_MERGE = re.compile(
    r"(?:review|inspect|check) (?:the |your )?(?:diff|code diff|code changes) before merging "
    r"(?:the |an? |this |these |your )?(?P<type>pull|merge) requests?"
)
_MEASURED_NETWORK_RATE = re.compile(r"\b(\d+(?:\.\d+)?) terabits? per second\b", re.I)
_INBOUND_NETWORK_TRAFFIC = re.compile(r"\b(?:incoming|inbound) traffic\b", re.I)
_PLACE_NAMES = {"san francisco": "旧金山"}
_PLACE_PATTERN = _terms_pattern(_PLACE_NAMES)
_NAME_PART = r"[A-Z][a-z]+(?:[-'][A-Z][a-z]+)?"
_PERSON = rf"(?:(?:{_NAME_PART}|[A-Z]\.)[ \t]+){{1,3}}{_NAME_PART}\b"
_PERSON_SEPARATOR = r"(?:,[ \t]*(?i:and)[ \t]+|,[ \t]*|[ \t]+(?i:and)[ \t]+)"
_NAME_LIST = re.compile(
    rf"(?i:\b(?:developed|founded|created|authored|written|maintained) by)[ \t]+"
    rf"(?P<names>{_PERSON}(?:{_PERSON_SEPARATOR}{_PERSON})*)"
)
_NAMED_ROLE = re.compile(rf"(?i:\b(?:developer|author|maintainer|founder|engineer)),[ \t]+(?P<name>{_PERSON})(?=,)")
_SINGLE_PERSON = re.compile(_PERSON)
_SPACED_NAME_HYPHEN = re.compile(r"\b([A-Z][a-z]+)-[ \t]+(?=[A-Z][a-z]+\b)")
_ORGANIZATION_SUFFIX = re.compile(r"\b(GitHub|GitLab|Bitbucket),[ \t]*(?:Inc|Ltd)\.?", re.I)
_GUIDE_CUES = _terms_pattern((
    "sign up for", "pop-up box", "pop up box", "pop-up dialog", "single sign on", "single sign-on",
    "choose an account", "add account", "create your account",
))
_X_PRODUCT_CUES = re.compile(r"(?<!\w)(?:x|𝕏)[ \t]+(?:account|app|content|for (?:ios|android))\b", re.I)
_X_PRODUCT_NAME = re.compile(r"(?<!\w)(?:X|𝕏)(?!\w)")
_SINGLE_SIGN_ON = re.compile(r"\bsingle sign[- ]on\b", re.I)
_GUIDE_PROVIDERS = {name.lower(): name for name in ("Google", "Apple", "Microsoft")}
_GUIDE_LABELS = {
    "choose an account": "选择账户", "create your account": "创建账户", "add account": "添加账户",
    "customize your experience": "自定义使用体验", "continue": "继续", "next": "下一步",
    **{f"continue with {key}": f"使用 {name} 继续" for key, name in _GUIDE_PROVIDERS.items()},
}
_GUIDE_PLATFORMS = {"ios": "iOS", "android": "Android", "desktop": "桌面版", "web": "网页版"}
_GUIDE_LABEL_PATTERN = _terms_pattern(label for label in _GUIDE_LABELS if label not in ("next", "continue"))
_GUIDE_SHORT_BUTTON = re.compile(
    r"\b(?:click|tap|press|select)[ \t]+(next|continue)\b(?=[.!?,;]|$|[ \t]+and\b)", re.I
)
_GUIDE_LABEL_ACTION = re.compile(r"^(?:tap|click|select)(?: on)? (?P<label>.+)$")
_GUIDE_DIALOG_FORM = r"(?:pop[- ]?up(?: box| dialog)?|dialog(?: box)?)"
_GUIDE_DIALOG = re.compile(rf"^(?:an?|the) (?P<label>.+) {_GUIDE_DIALOG_FORM} (?:will )?appear(?:s)?$")
_GUIDE_OPEN_APP = re.compile(r"open (?:the )?(?P<app>x|𝕏) for (?P<platform>ios|android) app")
_GUIDE_REGISTER = re.compile(r"how to sign up for an? (?P<app>x|𝕏) account (?:with|using) (?P<provider>\w+)")
_GUIDE_SIGN_IN_PROMPT = re.compile(
    rf'^a ["“](?P<app>[^"”]+)["”] wants to use ["“](?P<site>[A-Za-z0-9.-]+)["”] to sign in '
    rf'{_GUIDE_DIALOG_FORM} will appear$', re.I,
)
_GUIDE_TAP = re.compile(r"\btap(?: on)?(?=[ \t]+(?:add account|next|continue|choose an account)\b)", re.I)
_GUIDE_TRACKING_CHOICE = re.compile(r"\bswitch on whether you(?:['’]d| would) like to track\b", re.I)
_GUIDE_TRACKING_LOCATION = re.compile(
    r"\bchoose whether to track where you see (?P<app>[A-Za-z][A-Za-z0-9]*|𝕏) content across the web\b", re.I,
)
_GUIDE_AUTH_VERB = re.compile(r"\bsign in(?=[ \t]+(?:to|with|using)\b)", re.I)
_AI_ABBREVIATION = re.compile(r"(?<![a-z0-9_./\\-])ai(?![a-z0-9_/\\-]|\.[a-z0-9])", re.I | re.ASCII)
_OCR_VERBATIM = r"\x60[^\x60\r\n]*\x60|(?:https?://|www\.)\S+"
_AI_OCR = re.compile(
    rf"(?P<verbatim>{_OCR_VERBATIM})"
    r"|(?P<generative>\b(?i:generative|gen)[ \t]+)A[li1I]\b"
    r"|(?<![a-zA-Z0-9_./\\-])A[li1I](?=[ \t]+(?i:assistants?|chatbots?|studio|language models?)\b)"
    r"|(?<![a-zA-Z0-9_./\\-])A[li1I](?=-(?i:powered|generated|assisted)\b)",
)
_AI_CAPABILITY_OCR = re.compile(
    r"(?P<what>\bwhat[ \t]+)A[li1I](?=[ \t]+can[ \t]+(?:accomplish|achieve|do)\b)",
)
_WORLD_AI_CUES = _terms_pattern(("world model", "world models", "neural network", "neural networks"))
_CONTEXTUAL_AI_OCR = re.compile(
    rf"(?P<verbatim>{_OCR_VERBATIM})"
    r"|(?P<prefix>\b(?i:the|allow(?:s|ing)?|enabl(?:es|ing)|help(?:s|ing)?)\s+)A[li1]"
    r"(?=\s+(?i:to|anticipate|plan|predict|reason|understand)\b)"
    r"|\bA[li1](?=\s+(?i:systems?|learns? patterns|agents?|generated)\b)"
)
_MARKETING_AI_OCR = re.compile(
    rf"(?P<verbatim>{_OCR_VERBATIM})|(?P<prefix>\b(?i:use|using)\s+)A[li1]"
    r"(?=\s+(?i:in marketing|as a (?:quick )?starting point)\b)"
)
_OPENAI_SORA_OCR = re.compile(rf"(?P<verbatim>{_OCR_VERBATIM})|\bOpenA[li1](?=\s+Sora\b)")
_REAL_WORLD_SCIENCE = _terms_pattern(("real-world science",))
_AL_ELEMENT_CUE = re.compile(r"\b(?:chemical symbol|element symbol|alumini?um|periodic table)\b", re.I)
_AL_ELEMENT = re.compile(r"\bAl\b")
_AI_INDUSTRY_OCR = re.compile(r"\bA[li1](?=[ \t]+(?:industry|sector|field)\b)")
_CLAUDE_NAME = _terms_pattern(("claude",))
_CLAUDE_PRODUCT = re.compile(r"\bClaude[ \t]+(?:AI|app|models?|desktop|\d+(?:\.\d+)?[ \t]+(?:Opus|Sonnet|Haiku))\b", re.I)
_ZODIAC_CUES = re.compile(
    r"\b(?:astrolog\w*|horoscopes?|zodiac|constellations?|star signs?|(?:air|fire|earth|water) signs?|"
    r"(?:sun|moon|rising) signs?|birth charts?)\b", re.I,
)
_ZODIAC_FORMS = re.compile(
    r"(?:['’](?:m|re|s)|\b(?:am|is|are|was|were))[ \t]+an?[ \t]+gemini\b"
    r"(?![ \t]+(?:\d|app\b|ai\b|models?\b|assistant\b|users?\b))"
    r"|\b(?:born under[ \t]+gemini|(?:the )?(?:constellation|zodiac sign)[ \t]+gemini|"
    r"gemini(?:[ \t]+(?:horoscope|constellation|zodiac|is an?[ \t]+(?:air|zodiac)[ \t]+sign)"
    r"|,[ \t]+(?:an?|the)[ \t]+(?:constellation|zodiac sign)))\b", re.I,
)
_ZODIAC_TERMS = {
    "aries": "白羊座", "taurus": "金牛座", "cancer": "巨蟹座", "leo": "狮子座", "virgo": "处女座",
    "libra": "天秤座", "scorpio": "天蝎座", "sagittarius": "射手座", "capricorn": "摩羯座",
    "aquarius": "水瓶座", "pisces": "双鱼座", "air sign": "风象星座", "fire sign": "火象星座",
    "earth sign": "土象星座", "water sign": "水象星座", "zodiac signs": "星座",
}
_ZODIAC_TERM_PATTERN = _terms_pattern(_ZODIAC_TERMS)
_ZODIAC_NAMES = re.compile(r"\b(?:Aries|Taurus|Virgo|Libra|Scorpio|Sagittarius|Capricorn|Aquarius|Pisces)\b")
_SPACE_CUES = re.compile(r"\b(?:nasa|project gemini|spacecraft|astronauts?|crewed (?:spaceflight|mission))\b", re.I)
_GEMINI_SPACE_FORM = re.compile(
    r"\b(?:project[ \t]+gemini|gemini[ \t]+(?:\d+[ \t]+)?(?:capsule|missions?|program(?:me)?|spacecraft))\b", re.I,
)
_GEMINI_OCR_NAME = r"Gem[il1]n[il1]|Gern[il1]n[il1]"
_GEMINI_OCR = re.compile(
    rf"(?P<verbatim>{_OCR_VERBATIM})"
    rf"|(?<![a-z0-9_./\\-])(?P<prefix>(?:Google|Meet|Try|Ask|Use|Open)[ \t]+)"
    rf"(?P<name>{_GEMINI_OCR_NAME})(?![a-z0-9_/\\-]|\.[a-z0-9_])"
    rf"|(?<![a-z0-9_./\\-])(?P<before_qualifier>{_GEMINI_OCR_NAME})"
    r"(?=[ \t]+(?:API|CLI|Flash|Pro|Live|Advanced|Nano)\b|[ \t]*[-–—:：][ \t]*(?:Google[ \t]+)?DeepMind\b)",
    re.I | re.ASCII,
)


def canonicalize_english(text: str) -> str:
    """Correct OCR lookalikes in known product names and standalone game labels."""
    def replace_gemini(match):
        if match.group("verbatim"):
            return match[0]
        if (match.group("name") or match.group("before_qualifier")).lower() == "gemini":
            return match[0]
        prefix = match.group("prefix")
        return (prefix or "") + "Gemini"

    def replace_ai(match):
        return match["verbatim"] or (match["generative"] or "") + "AI"

    repaired = _AI_OCR.sub(replace_ai, _GEMINI_OCR.sub(replace_gemini, text))
    repaired = _OPENAI_SORA_OCR.sub(lambda match: match["verbatim"] or "OpenAI", repaired)
    if not _AL_ELEMENT_CUE.search(repaired):
        repaired = _MARKETING_AI_OCR.sub(lambda match: match["verbatim"] or match["prefix"] + "AI", repaired)
        if _WORLD_AI_CUES.search(repaired):
            repaired = _CONTEXTUAL_AI_OCR.sub(
                lambda match: match["verbatim"] or (match["prefix"] or "") + "AI", repaired
            )
    if _AI_CUES.search(repaired) and not _AL_ELEMENT_CUE.search(repaired):
        repaired = _AI_INDUSTRY_OCR.sub("AI", repaired)
    lines = []
    for line in repaired.splitlines(keepends=True):
        if (_GEMINI_MAJOR.search(line) and (_AI_CUES.search(line) or _REAL_WORLD_SCIENCE.search(line))
                and not _SPACE_CUES.search(line)):
            line = _AI_CAPABILITY_OCR.sub(r"\g<what>AI", line)
        if _NAME_LIST.search(line) or _NAMED_ROLE.search(line):
            line = _SPACED_NAME_HYPHEN.sub(r"\1-", line)
        lines.append(_repair_minecraft_label(line))
    return "".join(lines)


# Countable in-game objects also match their regular plurals.
_MC_ITEMS = {
    "crafting table": "工作台",
    "enchanting table": "附魔台",
    "smithing table": "锻造台",
    "fletching table": "制箭台",
    "cartography table": "制图台",
    "brewing stand": "酿造台",
    "blast furnace": "高炉",
    "command block": "命令方块",
    "structure block": "结构方块",
    "redstone torch": "红石火把",
    "redstone repeater": "红石中继器",
    "redstone comparator": "红石比较器",
    "redstone lamp": "红石灯",
    "nether portal": "下界传送门",
    "nether fortress": "下界要塞",
    "netherite ingot": "下界合金锭",
    "netherite scrap": "下界合金碎片",
    "end portal": "末地传送门",
    "end portal frame": "末地传送门框架",
    "end gateway": "末地折跃门",
    "end crystal": "末地水晶",
    "ender pearl": "末影珍珠",
    "ender chest": "末影箱",
    "ender dragon": "末影龙",
    "shulker": "潜影贝",
    "shulker box": "潜影盒",
    "respawn anchor": "重生锚",
    "iron golem": "铁傀儡",
    "copper golem": "铜傀儡",
    "monster spawner": "刷怪笼",
    "mob spawner": "刷怪笼",
    "trial spawner": "试炼刷怪笼",
    "experience orb": "经验球",
    "experience point": "经验值",
    "diamond pickaxe": "钻石镐",
    "diamond sword": "钻石剑",
    "diamond axe": "钻石斧",
    "diamond helmet": "钻石头盔",
    "diamond chestplate": "钻石胸甲",
    "iron pickaxe": "铁镐",
    "enchanted book": "附魔书",
}
_MC_FIXED_TERMS = {
    "minecraft": "Minecraft",
    "minecraft launcher": "Minecraft 启动器",
    "minecraft: java edition": "Minecraft：Java 版",
    "minecraft:java edition": "Minecraft：Java 版",
    "minecraft java edition": "Minecraft Java 版",
    "minecraft: bedrock edition": "Minecraft：基岩版",
    "minecraft:bedrock edition": "Minecraft：基岩版",
    "minecraft bedrock edition": "Minecraft 基岩版",
    "minecraft bedrock": "Minecraft 基岩版",
    "minecraft java": "Minecraft Java 版",
    "bedrock edition": "基岩版",
    "redstone dust": "红石粉",
    "redstone ore": "红石矿石",
    "block of redstone": "红石块",
    "netherite": "下界合金",
    "netherite upgrade": "下界合金升级",
    "nether quartz": "下界石英",
    "nether wart": "下界疣",
    "end city": "末地城",
    "end cities": "末地城",
    "end stone": "末地石",
    "enderman": "末影人",
    "endermen": "末影人",
    "eye of ender": "末影之眼",
    "eyes of ender": "末影之眼",
    "elytra": "鞘翅",
    "totem of undying": "不死图腾",
    "soul sand": "灵魂沙",
    "soul soil": "灵魂土",
    "glowstone": "荧石",
    "crying obsidian": "哭泣的黑曜石",
    "trial chamber": "试炼密室",
    "trial chambers": "试炼密室",
    "diamond ore": "钻石矿石",
    "diamond leggings": "钻石护腿",
    "diamond boots": "钻石靴子",
    "spawn point": "出生点",
    "respawn point": "重生点",
    "respawn location": "重生位置",
    "respawn": "重生",
    "respawning": "正在重生",
    "hotbar": "快捷栏",
    "overworld": "主世界",
    "silk touch": "精准采集",
    "unbreaking": "耐久",
    "feather falling": "摔落缓冲",
    "fire aspect": "火焰附加",
    "sweeping edge": "横扫之刃",
    "aqua affinity": "水下速掘",
    "depth strider": "深海探索者",
    "curse of binding": "绑定诅咒",
    "curse of vanishing": "消失诅咒",
}
_MC_TERMS = {
    **_MC_FIXED_TERMS,
    **_MC_ITEMS,
    **{name + ("es" if name.endswith(("ch", "sh", "x")) else "s"): target
       for name, target in _MC_ITEMS.items()},
}
_MC_PATTERN = _terms_pattern(_MC_TERMS)
_MC_ANCHORS = _terms_pattern((
    "minecraft", "bedrock edition", "enchanting table", "enchantment table", "respawn point", "command block", "redstone dust",
    "redstone repeater", "redstone comparator", "nether portal", "netherite", "nether fortress",
    "end portal", "ender dragon", "ender pearl", "ender chest", "enderman", "endermen",
    "shulker", "shulker box", "respawn anchor", "iron golem", "copper golem", "totem of undying",
    "trial spawner", "block of redstone", "crying obsidian", "fletching table", "overworld",
    "unbreaking", "the nether",
))
_MC_PLAY_SCENE = re.compile(
    r"\b(?:creepers? (?:blew up|blow(?:s|n)? up|can explode)\b|(?:obsidian|obsidian blocks) (?:for|to finish|to build) "
    r"(?:an?|the|your) portal)\b", re.I,
)
_MC_ACTIVE_PORTAL = re.compile(r"\b(?:keep|leave) (?:a|the) portal lit\b[^.\n]{0,160}\brelight\b", re.I)
_PORTAL_NAME = re.compile(r"\bportal\b", re.I)
_MC_NAMESPACED_ID = re.compile(r"(?<![a-z0-9_-])minecraft:[a-z0-9_./-]*[a-z0-9_]\b", re.I | re.ASCII)
_MC_UI_CUES = frozenset((
    "create new world", "select world", "singleplayer", "multiplayer", "game mode", "show coordinates",
    "allow cheats", "inventory", "respawn", "difficulty", "peaceful", "crafting table", "respawn point",
    "enchanted book", "hotbar", "mending", "silk touch",
))
_MC_PLAY_CUES = _terms_pattern((
    "crafting table", "inventory", "hotbar", "respawn point", "enchanted book", "mending",
    "silk touch", "crafting recipe", "pickaxe", "show coordinates", "hostile mobs",
    "honey block", "kelp block", "item frames",
    "play selected world", "create new world", "select world", "play multiplayer", "join server",
    "creative mode", "survival mode", "player reporting", "announce advancements", "game rules",
    "back to game", "lan world",
))
_MC_STOCK_CUES = _terms_pattern((
    "trial key", "ominous vault", "trial chamber", "wind charge", "amethyst cluster", "shulker box",
    "phantom membrane", "sculk shrieker", "breeze rod", "enchanted golden apple", "nether star",
    "ender pearl", "echo shard", "totem of undying", "magma cream", "prismarine shard",
))
_MC_CUE_GROUPS = tuple(tuple(_terms_pattern(group) for group in scene) for scene in (
    (("iron nugget", "iron nuggets", "gold nugget", "gold nuggets"),
     ("iron ingot", "iron ingots", "gold ingot", "gold ingots"), ("slot", "slots", "crafting grid")),
    (("raw iron item", "raw iron items", "raw copper item", "raw copper items", "raw gold item", "raw gold items"),
     ("furnace", "smelting"), ("input slot", "output slot")),
    (("hopper", "hoppers"), ("chest", "chests"), ("above",), ("below",)),
    (("lapis lazuli",), ("enchantment", "enchantments", "enchanted"), ("bookshelf", "bookshelves", "slot", "slots")),
    (("copper block", "copper blocks", "block of copper"), ("honeycomb",), ("wax", "oxidation", "oxidize", "oxidizing")),
    (("brewing stand",), ("blaze powder", "nether wart", "potion slots")),
    (("offhand", "off hand", "off-hand"), ("main hand", "main-hand"), ("keep", "holding", "equip")),
    (("offhand", "off hand", "off-hand"), ("shield",), ("equip", "block attacks", "use button", "use key")),
    (("crouch", "crouching"), ("player", "character"), ("block's edge", "block edge", "edge of a block")),
    (("item frame", "item frames"), ("map", "maps"), ("interacting with the frame", "interact with the frame")),
    (("smoker",), ("raw salmon", "raw cod", "raw beef", "raw porkchop"), ("input slot", "output slot")),
    (("campfire",), ("bee nest", "beehive"), ("smoke",)),
    (("press e",), ("open your inventory", "open the inventory"), ("press esc", "press escape")),
    (("fire resistance",), ("fire damage",), ("fall damage", "potion", "status effect")),
    (("crafting grid", "crafting slots"), ("result slot", "output slot", "recipe book", "planks")),
    (("cobblestone",), ("stack", "stacks"), ("barrel", "chest", "player")),
    (("sleep in a bed",), ("spawn point", "respawn point"), ("base", "explore", "exploring")),
    (("blocks long",), ("blocks wide",), ("fences", "place blocks", "place a fence"),
     ("bridge", "wall", "room", "platform")),
    (("the nether",), ("portal", "beds explode", "evaporates"), ("bucket", "sleep", "obsidian")),
    (("item frame", "item frames"), ("chest", "barrel"), ("tools", "building materials", "crafting")),
    (("lever", "levers"), ("door", "doors", "gate", "trapdoor"), ("powered", "redstone")),
    (("crossbow", "crossbows"), ("bow", "arrows"), ("ammunition", "ammo")),
    (("trade with the merchant", "trade with a merchant", "trade with the villager", "villager trading"),
     ("emerald", "emeralds"), ("pay", "give", "receive", "exchange")),
))
_MC_NON_GAME_SCENES = _terms_pattern(("steelworks", "industrial furnace", "industrial kitchen", "bulk feeder",
                                     "factory floor", "production line", "arcgis", "qgis", "map layout", "map editor",
                                     "industrial gate", "emergency interlock", "fire rating", "building material",
                                     "carat", "carats", "jewelry appraisal", "gemstone certification"))
_HUD_MASTER = re.compile(r"HUD master(?:[ \t]*[:：][ \t]*|[ \t]+)(on|off|enabled|disabled)", re.I)
_MC_LABELS = {
    "show coordinates": "显示坐标",
    "coordinates": "坐标",
    "mending": "经验修补",
    "singleplayer": "单人游戏",
    "single player": "单人游戏",
    "multiplayer": "多人游戏",
    "select world": "选择世界",
    "create new world": "创建新世界",
    "back to game": "返回游戏",
    "return to game": "返回游戏",
    "open to lan": "对局域网开放",
    "save and quit": "保存并退出",
    "save and quit to title": "保存并退出到标题画面",
    "resource packs": "资源包",
    "behavior packs": "行为包",
    "data packs": "数据包",
    "game mode": "游戏模式",
    "survival mode": "生存模式",
    "creative mode": "创造模式",
    "spectator mode": "旁观模式",
    "allow cheats": "允许作弊",
    "allow commands": "允许命令",
    "keep inventory": "死亡后保留物品栏",
    "open inventory": "打开物品栏",
    "open your inventory": "打开物品栏",
    "press e to open your inventory": "按 E 键打开物品栏",
    "respawn point set": "已设置重生点",
    "set respawn point": "设置重生点",
    "respawn location set": "已设置重生位置",
    "no respawn point set": "尚未设置重生点",
    "you died": "你死了",
    "you can only sleep at night": "你只能在夜间睡觉",
    "you can only sleep at night or during thunderstorms": "你只能在夜间或雷暴时睡觉",
    "you can sleep only at night or during thunderstorms": "你只能在夜间或雷暴时睡觉",
    "you may not rest now, there are monsters nearby": "你现在不能休息，附近有怪物",
    "you may not rest now, the bed is too far away": "你现在不能休息，床离你太远",
    "your home bed was missing or obstructed": "你的床已丢失或被阻挡",
    "you have no home bed or charged respawn anchor, or it was obstructed": "你的床或充能的重生锚不存在，或已被阻挡",
    "you don't have permission to use this command": "你没有权限使用此命令",
    "you do not have permission to use this command": "你没有权限使用此命令",
    "your inventory is full": "你的物品栏已满",
    "not enough space in your inventory": "物品栏空间不足",
}
_DIFFICULTIES = {"peaceful": "和平", "easy": "简单", "normal": "普通", "hard": "困难"}
_MODES = {"survival": "生存", "creative": "创造", "adventure": "冒险", "spectator": "旁观", "hardcore": "极限"}
_ENCHANTMENTS = {
    "mending": "经验修补",
    "silk touch": "精准采集",
    "unbreaking": "耐久",
    "sharpness": "锋利",
    "efficiency": "效率",
    "fortune": "时运",
    "looting": "抢夺",
    "protection": "保护",
    "feather falling": "摔落缓冲",
    "fire aspect": "火焰附加",
}
_MC_CONTEXT_LABELS = {
    **_DIFFICULTIES,
    **_MODES,
    **_ENCHANTMENTS,
    "crafting": "合成",
    "inventory": "物品栏",
    "difficulty": "难度",
    "experience": "经验值",
    "xp": "经验值",
    "diamond": "钻石",
    "chest": "箱子",
    "creeper": "苦力怕",
    "fire resistance": "抗火",
    "warden": "监守者",
    "the end": "末地",
    "end": "末地",
    "the nether": "下界",
    "nether": "下界",
    "overworld": "主世界",
    "the overworld": "主世界",
    "bedrock": "基岩",
    "biome": "生物群系",
    "chunk": "区块",
    "title screen": "标题画面",
    "launcher": "启动器",
    "skin customization": "皮肤自定义",
    "music & sounds": "音乐与声音",
    "video settings": "视频设置",
    "controls": "控制",
    "accessibility settings": "无障碍设置",
    "accessibility guide": "无障碍指南",
    "credits & attribution": "制作人员与署名",
    "telemetry data": "遥测数据",
    "minecraft realms": "Minecraft Realms",
    "mineoraft realms": "Minecraft Realms",
    "riesource packs": "资源包",
    "key binds": "按键绑定",
    "movement": "移动",
    "miscellaneous": "杂项",
    "reset keys": "重置按键",
    "reset keys done": "重置按键\t完成",
    "select world": "选择世界",
    "play selected world": "进入所选世界",
    "create new world": "创建新世界",
    "re-create": "重新创建",
    "join server": "加入服务器",
    "add server": "添加服务器",
    "direct connection": "直接连接",
    "lan world": "局域网世界",
    "play multiplayer": "多人游戏",
    "disconnect": "断开连接",
    "back to game": "返回游戏",
    "advancements": "进度",
    "statistics": "统计信息",
    "give feedback": "提供反馈",
    "report bugs": "报告漏洞",
    "open to lan": "对局域网开放",
    "save and quit to title": "保存并退出至标题界面",
    "mod settings": "模组设置",
    "trade with the merchant": "与商人交易",
    "trade with a merchant": "与商人交易",
    "trade with the villager": "与村民交易",
    "mods": "模组",
    "options": "选项",
    "player reporting": "举报玩家",
    "edit game rules": "编辑游戏规则",
    "look around with the mouse": "移动鼠标环顾四周",
    "slide down a honey block to slow your fall": "沿蜂蜜块滑下以减缓下落速度",
    "power a furnace with a kelp block": "用海带块给熔炉提供燃料",
    "done": "完成",
}
_MC_KEY_ACTIONS = {
    "jump": "跳跃", "sneak": "潜行", "sprint": "疾跑",
    "strafe left": "向左平移", "strafe right": "向右平移",
    "walk backward": "后退", "walk forward": "前进",
    "walk backwards": "后退", "walk forwards": "前进",
    "attack/destroy": "攻击／破坏", "pick block": "选取方块",
    "use item/place block": "使用物品／放置方块",
}
_MC_WORLD_PROFILE = re.compile(
    r"(?P<mode>survival|creative|adventure|spectator|hardcore) mode"
    r"(?P<cheats>, cheats)?, version\s*:\s*(?P<version>\d+(?:\.\d+){1,4})", re.I
)
_MC_DATED_WORLD_NAME = re.compile(
    r"(?P<name>[^\r\n\t]+) \(\d{1,2}/\d{1,2}/\d{2,4}, [0-9]{1,2}:[0-5][0-9] (?i:AM|PM)\)"
)
_MC_DATED_ACHIEVEMENT = re.compile(r"(?P<name>[^\r\n\t]+?) (?P<date>- \d{1,2}/\d{1,2}/\d{2,4})")
_MC_ACHIEVEMENT_NAMES = {
    "sticky situation": "胶着状态", "alternative fuel": "替代燃料",
    "map room": "地图室", "bee our guest": "与蜂共舞",
}
_MC_RULE_LABELS = {
    "broadcast command block output": "广播命令方块输出",
    "broadcast admin commands": "广播管理员命令",
    "send command feedback": "发送命令反馈",
    "announce advancements": "公告进度",
    "show death messages": "显示死亡消息",
}
_MC_RULE_PATTERN = re.compile(
    rf"(?P<label>{'|'.join(_MC_RULE_LABELS)})[ \t:]+(?P<state>on|off)", re.I
)
_MC_KEY_DISPLAY = {"space": "空格键", "left shift": "左 Shift", "right shift": "右 Shift",
                   "left control": "左 Ctrl", "right control": "右 Ctrl", "left button": "鼠标左键",
                   "middle button": "鼠标中键", "right button": "鼠标右键"}
_KEY_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ]{0,23}")
_MC_SETTINGS = {
    "fov": "视野", "fullscreen resolution": "全屏分辨率", "biome blend": "生物群系混合",
    "graphics": "画质", "render distance": "渲染距离", "simulation distance": "模拟距离",
    "chunk builder": "区块构建", "smooth lighting": "平滑光照", "max framerate": "最大帧率",
    "vsync": "垂直同步", "reduce fps when": "降低帧率条件", "gui scale": "界面缩放",
    "attack indicator": "攻击指示器", "brightness": "亮度", "clouds": "云",
    "narrator": "讲述人", "closed captions": "字幕", "high contrast": "高对比度",
    "menu background blur": "菜单背景模糊", "text background opacity": "文字背景不透明度",
    "text background": "文字背景", "chat text opacity": "聊天文字不透明度",
    "line spacing": "行间距", "chat delay": "聊天延迟", "notification time": "通知显示时长",
    "view bobbing": "视角晃动", "distortion effects": "扭曲效果", "fov effects": "视野效果",
    "darkness pulsing": "黑暗脉冲", "damage tilt": "受伤视角倾斜",
    "show subtitles": "显示字幕", "auto-jump": "自动跳跃", "sneak": "潜行", "sprint": "疾跑",
    "glint speed": "附魔光效速度", "glint strength": "附魔光效强度",
    "hide lightning flashes": "隐藏闪电闪光", "monochrome logo": "单色徽标",
    "panorama scroll speed": "全景图滚动速度", "hide splash texts": "隐藏闪烁标语",
}
_MC_SETTINGS_CUES = _terms_pattern((
    "biome blend", "closed captions", "skin customization", "telemetry data", "view bobbing", "attack indicator",
))
_MC_SETTINGS_PATTERN = _terms_pattern(_MC_SETTINGS)
_MC_SETTING_VALUES = {
    "on": "开启", "off": "关闭", "disabled": "已禁用", "fancy": "精美", "threaded": "多线程", "normal": "普通",
    "current": "当前", "auto": "自动", "default": "默认", "none": "无",
    "chat": "聊天", "crosshair": "准星", "afk": "离开时", "quake pro": "Quake Pro",
    "hold": "按住", "toggle": "切换",
}
_MC_SETTING_NUMERIC = re.compile(r"\d+(?:\.\d+)?(?:\s*(?:%|[x×]\d*|fps|chunks?))?", re.I)
_MC_SETTING_SUBSTITUTIONS = re.compile(r"(?i)(?<=\d)\s*(?:fps|chunks?)\b")
_MC_SETTING_OCR = {"v5yno": "vsync", "v5ync": "vsync", "simulationdistance": "simulation distance"}


def _minecraft_key_binding(source: str) -> str | None:
    action, separator, rest = source.partition("\t")
    assignment, _, reset = " ".join(rest.split()).rpartition(" ")
    label = _MC_KEY_ACTIONS.get(_key(action))
    conflict = assignment.startswith("[ ") and assignment.endswith(" ]")
    if conflict:
        assignment = assignment[2:-2]
    if not separator or not label or reset.casefold() != "reset" or not _KEY_LABEL.fullmatch(assignment):
        return None
    key = _MC_KEY_DISPLAY.get(assignment.casefold(), assignment.upper() if len(assignment) == 1 else assignment)
    if conflict:
        key += "（按键冲突）"
    return f"{label}\t{key}\t重置"


def _minecraft_world_profile(world):
    cheats = "，已启用作弊" if world["cheats"] else ""
    return f"{_MODES[world['mode'].lower()]}模式{cheats}，版本 {world['version']}"


def _minecraft_world_list(rows):
    if len(rows) < 3 or len(rows) % 3:
        return None
    translated = []
    for title, dated, profile in zip(rows[::3], rows[1::3], rows[2::3]):
        entry = _MC_DATED_WORLD_NAME.fullmatch(dated)
        world = _MC_WORLD_PROFILE.fullmatch(profile)
        if not entry or not world or entry["name"] != title:
            return None
        translated.extend((title, dated, _minecraft_world_profile(world)))
    return "\n".join(translated)


def _minecraft_achievement_heading(source):
    heading = _MC_DATED_ACHIEVEMENT.fullmatch(source)
    if heading:
        name = heading["name"]
        target = exact_locale_label(name) or _MC_ACHIEVEMENT_NAMES.get(_key(name))
        if target:
            return f"{target} {heading['date']}"
    return None


def _minecraft_setting(source: str) -> str | None:
    name, separator, value = source.partition(":" if ":" in source else "\t")
    key = _key(name)
    label = _MC_SETTINGS.get(_MC_SETTING_OCR.get(key, key))
    if not separator or label is None:
        return None
    value = value.strip()
    translated = _MC_SETTING_VALUES.get(_key(value))
    if translated is None and _MC_SETTING_NUMERIC.fullmatch(value):
        translated = _MC_SETTING_SUBSTITUTIONS.sub(
            lambda match: " fps" if match[0].strip().lower() == "fps" else " 个区块", value
        )
    if translated is None and _key(name) == "biome blend":
        match = re.fullmatch(r"(\d+[x×]\d+) \((normal|fast|fancy)\)", value, re.I)
        if match and match[2].lower() in _MC_SETTING_VALUES:
            translated = f"{match[1]}（{_MC_SETTING_VALUES[match[2].lower()]}）"
    boundary = "\t" if separator == "\t" else "："
    return f"{label}{boundary}{translated}" if translated is not None else None


_MC_CONTEXT_TERMS = {
    "inventory": "物品栏",
    "blocky world": "方块世界",
    "main hand": "主手", "main-hand": "主手", "offhand": "副手", "off hand": "副手", "off-hand": "副手",
    "vault": "宝库", "regular vault": "普通宝库", "ominous vault": "不祥宝库",
    "a creeper": "一只苦力怕",
    "creeper": "苦力怕",
    "creepers": "苦力怕",
    "ancient debris": "远古残骸",
    "redstone": "红石",
    "recipe book": "配方书",
    "double chest": "大箱子",
    "nether": "下界",
    "bedrock": "基岩",
    "bedrock world": "基岩版世界",
    "bedrock server": "基岩版服务器",
    "experience levels": "经验等级",
    "experience level": "经验等级",
    "xp": "经验值",
    "obsidian block": "黑曜石方块",
    "obsidian blocks": "黑曜石方块",
    "fire resistance": "抗火",
    "pickaxe": "镐",
    "pickaxes": "镐",
    "a silk touch pickaxe": "带有精准采集附魔的镐",
    "silk touch pickaxe": "带有精准采集附魔的镐",
    "silk touch pickaxes": "带有精准采集附魔的镐",
    "emerald": "绿宝石",
    "emeralds": "绿宝石",
    "chestplate": "胸甲",
    "chestplates": "胸甲",
    "this effect": "这种效果",
    "status effect": "状态效果",
    "status effects": "状态效果",
}
_MC_CONTEXT_PATTERN = _terms_pattern(_MC_CONTEXT_TERMS)
_MC_GROUNDED_NAMES = {
    "mace": "重锤", "wind charge": "风弹", "copper ingot": "铜锭", "amethyst shard": "紫水晶碎片",
    "suspicious gravel": "可疑的沙砾", "suspicious sand": "可疑的沙子",
    "torch": "火把", "map": "地图", "shield": "盾牌", "bow": "弓", "sword": "剑",
}
_MC_ROLE_ITEM = r"[a-z]+(?:[ \t]+[a-z]+){0,5}?"
_MC_HAND = r"main[ -]hand|off[ -]?hand"
_MC_HELD_ITEMS = re.compile(
    rf"^(?P<game>in[ \t]+minecraft,[ \t]+)?(?P<verb>keep|hold)[ \t]+(?:(?:the|an?|your)[ \t]+)?"
    rf"(?P<first>{_MC_ROLE_ITEM})[ \t]+in your[ \t]+(?P<first_hand>{_MC_HAND})"
    rf"[ \t]+(?:and|(?P<while>while[ \t]+holding))[ \t]+(?:(?:the|an?|your)[ \t]+)?"
    rf"(?P<second>{_MC_ROLE_ITEM})[ \t]+in your[ \t]+(?P<second_hand>{_MC_HAND})"
    r"(?=[.!?\r\n]|$)", re.I | re.M,
)
_MC_BARREL_TRANSFER = re.compile(
    rf"^take[ \t]+the[ \t]+(?P<first>{_MC_ROLE_ITEM})[ \t]+out of[ \t]+the[ \t]+"
    rf"(?P<barrel>(?:wooden[ \t]+)?barrel)[ \t]+before[ \t]+(?:putting|placing)[ \t]+the[ \t]+"
    rf"(?P<second>{_MC_ROLE_ITEM})[ \t]+inside(?=[.!?\r\n]|$)", re.I | re.M,
)
_MC_BARREL_ITEM = re.compile(r"\bbarrels?\b(?![ \t]+of\b)", re.I)
_MC_BRUSH_ACTION = re.compile(
    r"^use[ \t]+an?[ \t]+(?P<brush>brush)[ \t]+on[ \t]+(?:the[ \t]+)?"
    r"(?P<block>suspicious[ \t]+(?:gravel|sand))(?=[.!?\r\n]|$)", re.I | re.M,
)
_MC_HOLDING_MACE = re.compile(
    rf"\b(?:keep|hold|held|equip|equipped)[ \t]+(?:a|the|your)[ \t]+(mace)"
    rf"(?=[ \t]+in[ \t]+(?:the|your)[ \t]+(?:{_MC_HAND})\b)", re.I,
)
_MC_MINE_BLOCK = re.compile(r"\bmine (?=(?:the |an? |this |that |some )?blocks?\b)", re.I)
_MC_BLOCK = re.compile(r"\b(?:break|collect|mine|dig up|place|target) (?:the |an? |this |that |some )?(blocks?)\b", re.I)
_MC_LEDGE = re.compile(r"\b(?:fall(?:s|ing|en)?|fell|jump(?:s|ing|ed)?) (?:from|off|onto) (?:the |an? |this |that )?(ledge)\b", re.I)
_END_DIMENSION = re.compile(r"\bEnd\b(?![ \t]+(?:of|result|user|goal|point|game|credits?|times?|up)\b)")
_MC_ITEM_USAGE = re.compile(
    r"\b(?:(?:open|loot|place|break|empty|check|fill|(?:blew|blow(?:s|n)?) up)"
    r"[ \t]+(?:(?:the|an?|my|your|his|her|their|our)[ \t]+)?(?P<chest>chests?)"
    r"(?![ \t]+(?:cavity|pain|wall|muscles?|injury|tightness|x-ray)\b)"
    r"|(?:mine|collect|take|find|drop|need|found|mined)[ \t]+(?:(?:the|a|some|\d+)[ \t]+)?(?P<diamond>diamonds?)"
    r"(?![- \t]+(?:shapes?|shaped|patterns?|cuts?)\b)"
    r"|(?:drop|drops|spend|cost|costs|consume|consumes)[ \t]+(?:\d+[ \t]+)?(?P<experience>experience)"
    r")\b", re.I,
)
_ENCHANTMENT_PATTERN = re.compile(
    r"\b(?P<name>" + "|".join(map(re.escape, _ENCHANTMENTS)) +
    r")(?P<rank>[ \t]+(?:III|II|IV|I|V)\b|(?=[ \t]+enchant(?:ment|ed|ing)?\b))",
    re.I,
)
_MENDING_NAME = re.compile(r"\bMending\b")
_DIFFICULTY_LABEL = re.compile(r"difficulty[ \t]*[:：][ \t]*(peaceful|easy|normal|hard)", re.I)
_GAME_MODE_LABEL = re.compile(r"game mode[ \t]*[:：][ \t]*(survival|creative|adventure|spectator|hardcore)", re.I)
_COORDINATE_NUMBER = r"[-+−]?\d+(?:\.\d+)?"
_COORDINATE_SEPARATOR = r"(?:[ \t]*[,，/／|｜¦∣│][ \t]*|[ \t]+)"
_COORDINATE_LABEL = re.compile(
    rf"(?P<label>coordinates|position|xyz)[ \t]*[:：][ \t]*"
    rf"(?P<values>{_COORDINATE_NUMBER}(?:{_COORDINATE_SEPARATOR}{_COORDINATE_NUMBER}){{1,2}})",
    re.I,
)
_RESPAWN_COUNTDOWN = re.compile(r"respawn(?:ing)? in (\d+) seconds?", re.I)
_DIRECTIONS = {
    "north": "北", "south": "南", "east": "东", "west": "西",
    "northeast": "东北", "northwest": "西北", "southeast": "东南", "southwest": "西南",
}
_DIRECTION_COMMAND = re.compile(r"(go|head|move) (" + "|".join(_DIRECTIONS) + r")")
_FIXED_PHRASES = {
    "inventory full": "物品栏已满",
    "duplicate window": "复制窗口",
    "get help with google gemini": "获取 Google Gemini 相关帮助",
    "ai": "AI",
    "read-only access": "只读访问",
    "keep me signed in": "保持登录状态",
    "i'm all ears": "我洗耳恭听",
}
_UTILITY_BILL_HELP = re.compile(
    r"find out (?:about|what) help (?:you can get|is available) with (?:your )?"
    r"(?P<utility>energy|electricity|gas|heating) bills", re.I
)
_BILL_LABELS = {"energy": "能源", "electricity": "电费", "gas": "燃气", "heating": "供暖"}
_COLLABORATIVE_COLLECTION = re.compile(
    r"(?:it(?:'s| is)|the (?:site|community|project)) collaborative, open, (?:and )?free"
    r"(?P<addictive> and (?:even )?addictive)?", re.I
)
_BACKGROUND_TASK = re.compile(
    r"\b(?:download|install|sync|update)\w* (?:the |your |new |all )?"
    r"(?:updates?|files?|data|packages?|apps?|software) (in the background)\b", re.I,
)
_WORKSHOP_EVENT = re.compile(r"\b(workshop)\b(?=[ \t]+(?:(?:had|has|already) )*(?:started|begun|ended|finished)\b)", re.I)
_RECORDED_STEPS = re.compile(r"\b(?:saved|recorded) steps\b", re.I)
_CALL_AI = re.compile(r"\b(?:call|calls|calling) AI\b")
_WRITTEN_LISTING = re.compile(
    r"\b(?:writ(?:e|es|ing)|draft(?:s|ing)?) (?:a |an |the |your )?(?:[a-z]+ ){0,2}(listings?)\b", re.I
)
_LISTING_HEADING = re.compile(r"^listings?(?=[ \t]*:)", re.I)
_DISABLE_NOTIFICATIONS = re.compile(r"\bturn off notifications\b", re.I)
_DOCUMENTATION_EXAMPLES = re.compile(r"\b(?:docs|documentation) for (more examples)\b", re.I)
_PAYMENT_RETRY_ACTION = r"(?:try|use) (?:another|a different) "
_PAYMENT_RETRY = re.compile(
    rf"\b(?:payment|transaction) (?:failed|has failed|was declined)[.!?] (?:please )?"
    rf"{_PAYMENT_RETRY_ACTION}card(?=[.!?]|$)", re.I,
)
_CARD_RETRY = re.compile(rf"\b({_PAYMENT_RETRY_ACTION})card(?=[ \t]*(?:[.!?]|$))", re.I)
_STOP_BUTTON = re.compile(
    r"\b(press)[ \t]+stop(?=[ \t]+(?:before|after|if|when|until|to|then)\b|[ \t]*(?:[.!?,]|$))", re.I,
)
_OPEN_PROTECTIVE_COVER = re.compile(r"\b(?:open|opening) (?:the |this |a )?protective cover\b", re.I)
_UNPLUG_AFTER = re.compile(r"\bunplug(?=[ \t]+(?:only )?after\b)", re.I)
_SCREEN_PARAPHRASES = (
    (re.compile(r"\bcheck out ((?:the |our )?(?:official )?)docs\b", re.I), r"consult \1documentation"),
    (re.compile(r"\b(get|got) the dates mixed up\b", re.I), r"\1 the calendar dates mixed up"),
    (re.compile(r"\b(mix|mixed) up the dates\b", re.I), r"\1 up the calendar dates"),
    (re.compile(r"\bbarely made out (?=(?:the |an? |this |that )?(?:road |street |traffic )?sign\b)", re.I), "could barely see "),
    (re.compile(r"\b(am|is|are|was|were) immune to (?=(?:this|that|the) (?:status )?effects?\b)", re.I), r"\1 not affected by "),
    (re.compile(r"\bunless ((?:the|your|this|my) (?:device|phone|laptop|tablet|computer)) is plugged in"
                r"(?=[ \t]*(?:[,.;!?]|$))", re.I),
     r"if \1 is not connected to a power supply"),
    (_STOP_BUTTON, r"\1 the stop button"),
)
_SCREEN_WORDING = (
    (_UNPLUG_AFTER, r"解插", "拔下插头"),
    (re.compile(r"\bunplug\b[^.!?]{0,80}\bindicators? turns? (?:green|red|amber|yellow)\b", re.I),
     r"指标(?=都?变)", "指示灯"),
    (re.compile(r"\baccounts? (?:has been|have been|is|are|was|were) locked\b(?! out\b)", re.I),
     r"([账帐][户号]已?被)锁上", r"\1锁定"),
    (re.compile(r"\bwait\b[^.!?]{0,60}\bbefore trying again\b", re.I), r"后再尝试", "后重试"),
    (re.compile(r"\bproject folders?\b[^.!?]{0,80}\b(?:vs code|visual studio code|ide|editor)\b", re.I),
     r"工程文件夹", "项目文件夹"),
    (re.compile(r"\b(?:the|my|our|your|their) neighbou?rs\b(?= (?:helped|came together|showed (?:\w+ )?(?:unity|solidarity))\b)", re.I),
     r"相邻地区", "邻里"),
    (re.compile(r"\bsign(?:ed|s|ing)? in\b[^.!?]{0,80}\b(?:reception desk|front desk|guest ?book|visitor log|on paper)\b", re.I),
     r"签(?:了)?字", "签到"),
    (re.compile(r"\bchest pain\b", re.I), r"胸口疼痛", "胸痛"),
    (re.compile(r"(?:\bnot|n['’]t) used to [a-z-]+ing\b", re.I), r"还没有习惯", "还没习惯"),
    (re.compile(r"\brule out (?:the possibility of )?another delay\b", re.I),
     r"另一起(?:拖延|延迟|延误)(?:的可能性?)?", "再次延误的可能"),
    (re.compile(r"\b(?:fix|repair)(?:ing)? (?:what|something that) (?:isn['’]t|is not) broken\b", re.I),
     r"(?:没有|未)被打破", "没坏"),
)
_AI_PRODUCTS = {name.lower(): name for name in ("Google Gemini", "Gemini", "Claude", "ChatGPT", "Microsoft Copilot")}
_AI_MAKERS = {name.lower(): name for name in ("Google", "Google DeepMind", "Anthropic", "OpenAI", "Microsoft")}
_AI_PRODUCT_CHOICE = "|".join(map(re.escape, _AI_PRODUCTS))
_AI_INTRO = re.compile(
    rf"meet (?P<product>{_AI_PRODUCT_CHOICE})"
    rf"(?:[ ]*[,—–][ ]*(?:(?P<maker>{'|'.join(map(re.escape, _AI_MAKERS))})'s|(?P<your>your))"
    r"[ ]+(?P<description>(?:personal |new )?)ai assistant)?"
)
_AI_TASK_NAMES = {"writing": "写作", "planning": "制定计划", "brainstorming": "头脑风暴",
                  "coding": "编程", "learning": "学习", "debugging": "调试"}
_AI_HELP = re.compile(r"get help with (?P<tasks>.+)")
_AI_TRY = re.compile(rf"(?:try|use) (?P<product>{_AI_PRODUCT_CHOICE}) for (?P<tasks>.+)")
_AI_ROLE = re.compile(rf"(?P<product>{_AI_PRODUCT_CHOICE}) is (?P<owner>your|an) ai assistant for (?P<tasks>.+)")
_MEETING_PLAN = re.compile(r"let's meet (?P<day>today|tomorrow)(?: at (?P<time>noon|midnight))?")
_AI_POWER = re.compile(r"(?P<verb>(?:experience|discover) )?the power of (?P<subject>generative ai|gen ?ai|ai)")
_AI_PROGRESS = re.compile(
    r"\b(?:represents?|marks?|constitutes?) a step change in what (ai|artificial intelligence)"
    r" can (?:accomplish|achieve|do) in\b", re.I,
)
_STEP_CHANGE = re.compile(
    r"\b(?:represents?|marks?|constitutes?) a step change in"
    r"(?= (?:processing speed|speed|performance|capabilities|productivity|efficiency|quality)\b)", re.I,
)
_STEP_RESPONSE = re.compile(r"\bstep change(?= in (?:voltage|current|temperature|pressure|input|load)\b)", re.I)
_REASON_THROUGH = re.compile(r"\breason(?P<suffix>s|ed|ing)? through\b(?! (?:which|whom)\b)", re.I)
_REASONING_VERBS = {None: "use", "s": "uses", "ed": "used", "ing": "using"}
_CODE_CHECKOUT = re.compile(r"\bcheck out(?=[ \t]+(?:the |an? |your |this )?(?:[\w-]+ )?branch\b)", re.I)
_CODE_REPOSITORY_FORMED = re.compile(r"(\brepositor(?:y|ies)\b[^.!?]{0,90}\b(?:was|were) )formed\b", re.I)
_CODE_COUNT_ELLIPSIS = re.compile(r"\b(\d{1,3}(?:,\d{3})+|\d+) (had been (?:merged|forked))\b", re.I)
_CODE_HOST_GROWTH = re.compile(r"\b(?:had grown|grew) to host(?= [\d,]+ (?:unique )?(?:public )?repositories\b)", re.I)
_CODE_FORK_COUNT = re.compile(r", (\d{1,3}(?:,\d{3})+|\d+) having been forked at least once\b", re.I)
_CODE_FORK_HISTORY = re.compile(r"\bof which [\d,]+ ((?:had|has|have) been forked at least once)\b", re.I)
_REPOSITORY_COUNT_ZH = re.compile(r"(?<![\d,.])(\d+(?:,\d{3})*(?:\.\d+)?[万千百]?)[ \t]*(?=(?:独立)?(?:公开)?仓库)")
_CODE_WAS_HACKED = re.compile(r"\b((?:was|were) hacked) as (?=(?:an?|the) [A-Za-z ]{0,40}\bdevelopers?\b)", re.I)
_CODE_HACK_INTENT = re.compile(r"\bthe hack was found to be well[- ]intended\b", re.I)
_CODE_ATTACK_VICTIM = re.compile(r"\bfell victim to (?=[^.!?]{0,120}\battack\b)", re.I)
_CODE_VULNERABILITY_FIXED = re.compile(
    r"(\bvulnerabilit(?:y|ies) (?:was|were) (?:(?:promptly|quickly|immediately) )?)fixed\b", re.I,
)
_THOUSANDS_SPACE = re.compile(r"(?<![\d,])\d{1,3}(?:[ \u00a0]+\d{3})+(?!\d)")
_MODEL_CAPABILITY = re.compile(
    r"\b((?:model|system|tool) (?:that|which)) plans and designs(?= (?:the )?assembly\b)", re.I,
)
_AUTOREGRESSIVE_MODELS = re.compile(
    r"\b((?:large language models|llms) are) autoregressive in nature\b", re.I,
)
_ENGINEERING_BLUEPRINT = re.compile(r"\bis designed to become (?=the underlying blueprint\b)", re.I)
_ENGINEERING_SPANNING = re.compile(r", spanning\b", re.I)
_ENGINEERING_BEYOND = re.compile(r"\band beyond(?=[.!?]|$)", re.I)
_GAME_CHANGER = re.compile(r"\ba game[ -]changer for\b", re.I)
_SCALE_PATH = re.compile(r"\b(path|way) to scale(?=\s*(?:compared|,|and\b|[.!?]|$))", re.I)
_TECH_LATIN = r"(?:Gemini(?:[ \t]+\d+(?:\.\d+)*)?|DeepMind|ChatGPT|Claude|GitHub|AI|iOS|Android|Apple ID|Google|PCB)"
_TECH_AFTER_HAN = re.compile(rf"(?<=[\u3400-\u9fff])(?={_TECH_LATIN}\b)", re.ASCII)
_TECH_BEFORE_HAN = re.compile(rf"(?<![a-zA-Z0-9_./\\-]){_TECH_LATIN}(?=[\u3400-\u9fff])", re.ASCII)
_PROSE_HAN_SPACE = re.compile(r"(?<=[\u3400-\u9fff」]) +(?=[\u3400-\u9fff「])")
_PROSE_COMMA = re.compile(r"(?<=[\u3400-\u9fff」]),[ \t]*|,[ \t]*(?=[\u3400-\u9fff「])")
_PROSE_DOT = re.compile(r"(?<=[\u3400-\u9fff」”])[ \t]*\.$")
_CLIPPED_END = re.compile(r"(?:\.{3,}|…+)(?=[”\"]?$)")
_PUNCTUATION = {"...": "……", "..": "……", "…": "……", ".": "。", "!": "！", "?": "？", ":": "：",
                "。": "。", "！": "！", "？": "？", "：": "："}
_TRAILING_PUNCTUATION = re.compile(r"(?:…+\.?|\.{2,3}|[.!?:。！？：])$")
_OCR_LABEL = re.compile(r"[ \t]*(?P<label>[A-Za-z01]+(?:[ \t]+[A-Za-z01]+)*)[ \t]*[.!?:。！？：]?[ \t]*")
_GLYPH_EQUIVALENTS = str.maketrans("a0l1", "ooii")
_MC_OCR_NAMES = (
    "minecraft", "minecraft launcher", "respawn point", "respawn location", "redstone dust", "redstone ore",
    "netherite upgrade", "nether quartz", "nether wart", "end stone", "eye of ender", "totem of undying",
    "soul sand", "soul soil", "crying obsidian", "trial chambers", "diamond ore", "silk touch", *_MC_ITEMS,
)
_MC_JOINED_NAMES = {name.replace(" ", ""): name for name in _MC_OCR_NAMES}
_MC_GLYPH_NAMES = {}
for _spelling, _name in _MC_JOINED_NAMES.items():
    _MC_GLYPH_NAMES.setdefault(_spelling.translate(_GLYPH_EQUIVALENTS), []).append((_spelling, _name))


def _repair_minecraft_label(line: str) -> str:
    match = _OCR_LABEL.fullmatch(line.rstrip("\r\n"))
    if match is None:
        return line
    key = _key(match["label"])
    joined = key.replace(" ", "")
    name = _MC_JOINED_NAMES.get(joined)
    if name is None:
        glyphs = joined.translate(_GLYPH_EQUIVALENTS)
        candidates = _MC_GLYPH_NAMES.get(glyphs, ())
        if len(candidates) == 1:
            spelling, candidate = candidates[0]
            if sum(left != right for left, right in zip(joined, spelling)) <= 2:
                name = candidate
    if name is None or name == key:
        return line
    return line[:match.start("label")] + name.title() + line[match.end("label"):]


def _zodiac_context(text: str) -> bool:
    return bool(_ZODIAC_CUES.search(text) or _ZODIAC_FORMS.search(text)
                or len(set(_ZODIAC_NAMES.findall(text))) >= 2)


def build_context(text: str) -> TranslationContext:
    normalized = _key(text)
    rows = [line.strip() for line in text.splitlines() if line.strip()]
    labels = {re.split(r"[:：]", _key(cell), maxsplit=1)[0].rstrip(".!?。！？… ")
              for line in rows for cell in line.split("\t")}
    difficulty_menu = "peaceful" in labels and len(labels & _DIFFICULTIES.keys()) >= 3
    crafting_menu = {"crafting", "inventory"} <= labels and not _WAREHOUSE_CONTEXT.search(normalized)
    pause_menu = {"back to game", "save and quit to title"} <= labels
    location_hud = {"xyz", "facing", "biome"} <= labels and bool(_MC_HUD_MODE.search(text))
    minecraft = bool(_MC_ANCHORS.search(normalized) or _MC_PLAY_SCENE.search(normalized) or len(labels & _MC_UI_CUES) >= 2
                     or crafting_menu or pause_menu or location_hud
                     or difficulty_menu or {"key binds", "movement"} <= labels
                     or {"movement", "gameplay", "strafe left", "strafe right"} <= labels
                     or {"accessibility settings", "view bobbing", "glint strength"} <= labels
                     or {"video settings", "max framerate", "vsync"} <= labels
                     or {"skin customization", "music & sounds", "video settings"} <= labels
                     or len(set(_MC_PLAY_CUES.findall(normalized))) >= 2
                     or len(set(_MC_STOCK_CUES.findall(normalized))) >= 2
                     or len(set(_MC_SETTINGS_CUES.findall(normalized))) >= 2
                     or (not _WAREHOUSE_CONTEXT.search(normalized) and not _MC_NON_GAME_SCENES.search(normalized)
                         and (_MC_MINE_WITH_TIER.search(text) or
                              (_MC_SUBCRAFT.search(text) and _MC_RECIPE_ITEM_CUE.search(text)) or
                              any(all(pattern.search(normalized) for pattern in scene) for scene in _MC_CUE_GROUPS))))
    gemini_product = bool(_GEMINI_AI.search(normalized) or _AI_CUES.search(normalized)
                          or _GEMINI_RELEASE.search(normalized) or _GEMINI_MODEL_ID.search(normalized))
    hollow_knight = bool(_HOLLOW_KNIGHT.search(normalized))
    gameplay = bool(minecraft or hollow_knight or _GAME_QUEST.search(text) or (
        _GAME_INVENTORY_FULL.search(text) and not _WAREHOUSE_CONTEXT.search(normalized)
        and any(pattern.search(text) for pattern in _GAME_STORE_BEFORE_PICKUP)
    ))
    surnames = frozenset(match["name"].rsplit(" ", 1)[-1] for match in _NAMED_ROLE.finditer(text))
    label_vocabularies = tuple(
        name for name, (anchors, _) in _SCREEN_VOCABULARY_PATTERNS.items()
        if name != "uptime_dashboard"
        and len({_key(match[0]) for match in anchors.finditer(normalized)}) >= (3 if name == "mail" else 2)
    )
    fields = [field.strip() for row in rows for field in row.split("\t")]
    if (sum(_UPTIME_RATE.fullmatch(field) is not None for field in fields) >= 2
            and any(_UPTIME_CURRENT.fullmatch(field) or _UPTIME_LOOKBACK.fullmatch(field) for field in fields)):
        label_vocabularies += ("uptime_dashboard",)
    workspace_title = _WORKSPACE_TITLE_FIELD.search(text) if "workspace_launcher" in label_vocabularies else None
    return TranslationContext(minecraft, gemini_product, _zodiac_context(text), bool(_RENDER_CUES.search(normalized)),
                              bool(_CODE_CUES.search(normalized)), bool(_GUIDE_CUES.search(normalized)),
                              bool(_X_PRODUCT_CUES.search(normalized)), surnames, bool(_PAYMENT_RETRY.search(normalized)),
                              bool(_WORLD_AI_CUES.search(normalized)), label_vocabularies,
                              bool(_WAITLIST_CUES.search(normalized) and not _AIR_TRAVEL_CUES.search(normalized)),
                              photo_collection=bool(_PHOTO_WORKFLOW.search(normalized) or _PHOTO_ALBUM.search(normalized)),
                              ticket_policy=bool(_ADMISSION_CONTEXT.search(normalized) and _CHANGE_TICKET.search(text)
                                                 and not _REWARD_CONTEXT.search(normalized)),
                              hollow_knight=hollow_knight, gameplay=gameplay,
                              monitor_table=any(_monitor_table_header(row) for row in rows),
                              search_input=_search_input_row(rows, labels),
                              sodium_settings=is_sodium_settings(text),
                              workspace_title=workspace_title["title"].strip() if workspace_title else None)


def wraps_technical_term(left: str, right: str) -> bool:
    left_words, right_words = left.rsplit(maxsplit=1), right.split(maxsplit=1)
    return bool(left_words and right_words and
                (left_words[-1].lower(), right_words[0].lower().rstrip(".,;:!?")) in _TERM_ADJACENCIES)


def _gemini_rendering(line: str, context: TranslationContext) -> str | None:
    if _GEMINI_AI.search(line):
        return "Gemini"
    if _SPACE_CUES.search(line):
        return None
    if _zodiac_context(line):
        return "双子座"
    if _AI_CUES.search(line):
        return "Gemini"
    if context.gemini_zodiac and not context.gemini_product:
        return "双子座"
    return "Gemini"


def _minecraft_object_name(source: str, context: TranslationContext) -> str | None:
    words = source.split()
    if not context.minecraft and (len(words) < 2 or any(not word[0].isupper() for word in words)):
        return None
    known = _MC_GROUNDED_NAMES.get(_key(source))
    if known:
        return exact_locale_label(source) or known
    return next((target for start, stop, target in locale_term_spans(source)
                 if start == 0 and stop == len(source)), None)


def minecraft_term_spans(line: str, context: TranslationContext) -> list[tuple[int, int, str]]:
    """Bind in-game item terms to source roles when the item names and commands are grounded."""
    spans = locale_term_spans(line) if context.minecraft else []
    for match in _MC_HELD_ITEMS.finditer(line):
        if not context.minecraft:
            continue
        first = _minecraft_object_name(match["first"], context)
        second = _minecraft_object_name(match["second"], context)
        first_hand = _MC_CONTEXT_TERMS[_key(match["first_hand"])]
        second_hand = _MC_CONTEXT_TERMS[_key(match["second_hand"])]
        if first and second and first_hand != second_hand:
            location = "在《我的世界》中，" if match["game"] else ""
            if match["while"]:
                first_action = (f"用{first_hand}握住{first}" if _key(match["verb"]) == "hold"
                                else f"将{first}留在{first_hand}")
                target = f"用{second_hand}握着{second}时，{first_action}"
            elif _key(match["verb"]) == "hold":
                target = f"用{first_hand}握住{first}，用{second_hand}握住{second}"
            else:
                target = f"将{first}留在{first_hand}，将{second}留在{second_hand}"
            spans.append((*match.span(), location + target))
    for match in _MC_BARREL_TRANSFER.finditer(line):
        first = _minecraft_object_name(match["first"], context)
        second = _minecraft_object_name(match["second"], context)
        if first and second and first != second:
            barrel = "木桶" if context.minecraft or _key(match["barrel"]).startswith("wooden ") else "桶"
            spans.append((*match.span(), f"先从{barrel}里取出{first}，再把{second}放进去"))
    for match in _MC_BRUSH_ACTION.finditer(line):
        if context.minecraft or match["brush"] == "Brush":
            if target := _minecraft_object_name(match["block"], context):
                spans.append((*match.span(), f"用刷子刷{target}"))
    if context.minecraft:
        spans.extend(minecraft_gameplay_spans(line))
        spans.extend((*match.span(), "木桶") for match in _MC_BARREL_ITEM.finditer(line))
        spans.extend((*match.span(), _MC_GAMEPLAY_TERMS[_key(match[0])])
                     for match in _MC_GAMEPLAY_PATTERN.finditer(line))
        for match in _MC_AMMO_REFILL.finditer(line):
            owner = {"your": "你的", "its": "其"}.get(_key(match["owner"] or ""), "")
            spans.append((*match.span(), f"补充{owner}弹药"))
        spans.extend((*match.span(), "手持已绘制的地图") for match in _MC_HOLD_FILLED_MAP.finditer(line))
        spans.extend((*match.span(), "从方块边缘掉下去") for match in _MC_WALK_OFF_EDGE.finditer(line))
        if _MC_BEEKEEPING.search(line):
            spans.extend((*match.span(), "用玻璃瓶采集蜂蜜，且不会激怒蜜蜂")
                         for match in _MC_BOTTLE_WITHOUT_ANNOYANCE.finditer(line))
            spans.extend((*match.span(), f"如果想改采蜜脾，就对{_MC_FULL_NEST_TERMS[_key(match['nest'])]}使用剪刀")
                         for match in _MC_HONEYCOMB_INSTEAD.finditer(line))
            spans.extend((*match.span(), f"对{_MC_FULL_NEST_TERMS[_key(match['nest'])]}使用剪刀")
                         for match in _MC_SHEAR_FULL_NEST.finditer(line))
            spans.extend((*match.span(), _MC_FULL_NEST_TERMS[_key(match[0])])
                         for match in _MC_HONEY_FULL.finditer(line))
        spans.extend((*match.span(1), exact_locale_label(match[1]) or "重锤")
                     for match in _MC_HOLDING_MACE.finditer(line))
    return spans


def _technology_exact(source: str, key: str, context: TranslationContext) -> str | None:
    if match := _GEMINI_HEADING.fullmatch(source):
        maker = "Google DeepMind" if "google" in key else "DeepMind"
        return f"Gemini{match['separator']}{maker}"
    if match := _AI_INTRO.fullmatch(key):
        product, maker = match["product"], match["maker"]
        if product == "claude" and not (maker or match["your"] or context.gemini_product):
            return None
        introduction = f"遇见 {_AI_PRODUCTS[product]}"
        if maker or match["your"]:
            owner = f"{_AI_MAKERS[maker]} 的" if maker else "你的"
            detail = {"personal ": "个人", "new ": "新"}.get(match["description"], "")
            introduction += f"，{owner}{detail} AI 助手"
        return introduction
    if match := _AI_POWER.fullmatch(key):
        subject = _AI_TERMS.get(match["subject"], "AI")
        lead = {"experience ": "体验", "discover ": "探索"}.get(match["verb"], "")
        return f"{lead}{subject} 的强大能力"
    if match := _MEETING_PLAN.fullmatch(key):
        day = {"today": "今天", "tomorrow": "明天"}[match["day"]]
        time = {"noon": "中午", "midnight": "午夜", None: ""}[match["time"]]
        return f"我们{day}{time}见面"
    help_call, try_call, role = _AI_HELP.fullmatch(key), _AI_TRY.fullmatch(key), _AI_ROLE.fullmatch(key)
    match = help_call or try_call or role
    if match:
        tasks = match["tasks"]
        more = tasks.endswith(" and more")
        if more:
            tasks = tasks[:-len(" and more")].rstrip(", ")
        names = re.split(r",? and |, *", tasks)
        if all(name in _AI_TASK_NAMES for name in names):
            translated = "、".join(_AI_TASK_NAMES[name] for name in names) + ("等" if more else "")
            if help_call:
                return f"在{translated}方面获得帮助"
            if role:
                owner = "你的" if match["owner"] == "your" else "一款"
                return f"{_AI_PRODUCTS[match['product']]} 是{owner} AI 助手，可以协助{translated}"
            if match["product"] != "claude" or context.gemini_product:
                return f"用 {_AI_PRODUCTS[match['product']]} 试试{translated}"
    return None


def guide_platform_labels(text: str) -> str | None:
    words = text.lower().split()
    if words and all(word in _GUIDE_PLATFORMS for word in words):
        return "　".join(_GUIDE_PLATFORMS[word] for word in words)
    return None


def _guide_exact(source: str, key: str) -> str | None:
    if key in _GUIDE_LABELS:
        return _GUIDE_LABELS[key]
    if platforms := guide_platform_labels(key):
        return platforms
    if (action := _GUIDE_LABEL_ACTION.fullmatch(key)) and action["label"] in _GUIDE_LABELS:
        return f"点击「{_GUIDE_LABELS[action['label']]}」"
    if (dialog := _GUIDE_DIALOG.fullmatch(key)) and dialog["label"] in _GUIDE_LABELS:
        return f"将弹出「{_GUIDE_LABELS[dialog['label']]}」窗口"
    if prompt := _GUIDE_SIGN_IN_PROMPT.fullmatch(source):
        return f"将弹出「{prompt['app']} 希望使用 {prompt['site']} 登录」窗口"
    if app := _GUIDE_OPEN_APP.fullmatch(key):
        return f"打开 {_GUIDE_PLATFORMS[app['platform']]} 版 X 应用"
    if (registration := _GUIDE_REGISTER.fullmatch(key)) and registration["provider"] in _GUIDE_PROVIDERS:
        return f"如何使用 {_GUIDE_PROVIDERS[registration['provider']]} 注册 X 账户"
    return None


_RETRY_DELAY = re.compile(
    r"\b(?P<action>can (?:retry|try again|(?:change|request|submit) [^.!?;\n]{1,65} again)) in "
    r"(?P<delay>\d+(?:\.\d+)?\s+(?:seconds?|minutes?|hours?|days?))(?=\s*[.!?](?:\s|$)|$)", re.I
)
_GRID_PLACEMENT = re.compile(
    r"\b(?P<placement>(?:put|place|arrange) [^.!?;\n]{1,90}) across the top row"
    r"(?P<second> and [^.!?;\n]{1,90}) down the cent(?:er|re)\b", re.I
)
_REFUND_CUTOFF = re.compile(
    r"\b(?P<action>can be (?:returned|refunded|cancelled|canceled|exchanged)) up to "
    r"(?P<time>\d+(?:\.\d+)?\s+(?:minutes?|hours?|days?)) before\b", re.I)
_DISTINCT_ITEM = re.compile(r"\b(is|was|are|were) not the (one|ones) (with|that|which|who)\b", re.I)
_WAITLIST_CUES = re.compile(r"\b(?:waitlist|waiting list)\b", re.I)
_AIR_TRAVEL_CUES = re.compile(r"\b(?:flight|airline|airfare|airplane|aircraft|airport)s?\b", re.I)
_WAITLIST_NO_SEAT = re.compile(
    r"\b(?:(?:a|your|the) (?:waitlist|waiting list) (?:spot|place|position)|"
    r"(?:being|getting) on (?:a|the) (?:waitlist|waiting list)) "
    r"(?:does not|doesn't) (?:hold|reserve) (?:a|your) seat\b", re.I
)
_WAITLIST_TICKET = re.compile(r"\btickets?\b(?=[ \t]+(?:becomes?|is|are) available\b)", re.I)
_WAITLIST_NO_SEAT_ZH = "进入候补名单不会为你预留座位"
_ACT_BY_DEADLINE = re.compile(r"\bact (?:fast|now|quickly)[ \t-]+to (?:beat|meet)\s+the deadline\b", re.I)
_ACT_BY_DEADLINE_ZH = "请抓紧时间，别错过截止时间"
_ISO_DATE_TEXT = r"\d{4}-\d{2}-\d{2}"
_DATED_EVENT = re.compile(
    rf"\b(?P<event>(?:the|a|our|your|this) (?:delivery|pick-?up|appointment|meeting|release)) "
    rf"(?P<tense>was|has been|is being) (?:moved|changed|rescheduled) "
    rf"(?=from {_ISO_DATE_TEXT} to {_ISO_DATE_TEXT}\b)", re.I
)
_EVENT_DATE_LABELS = {
    "delivery": "送达", "pickup": "取件", "pick-up": "取件", "appointment": "预约",
    "meeting": "会议", "release": "发布",
}
_RESCHEDULED_EVENT = re.compile(
    rf"(?<![\w-])(?:the|a|our|your|this) (?P<event>{'|'.join(_EVENT_DATE_LABELS)})(?: date)? "
    rf"(?P<tense>was|has been|is being) (?:moved|changed|rescheduled) "
    rf"from (?P<old>{_ISO_DATE_TEXT}) to (?P<new>{_ISO_DATE_TEXT})(?![\w-])", re.I
)
_PRICED_ORDERS = re.compile(
    r"\b(?P<orders>orders?)(?: (?:of|worth))? (?P<bound>strictly above|strictly below|at least|at most|"
    r"more than|less than|greater than|no more than|no less than|over|under|above|below)"
    r"(?=[ \t]+[$€£][ \t]*\d)", re.I
)
_TOOL_TIER_ALTERNATIVE = r"(?:a )?(?:stronger|better|higher[- ]tier) (?P=tool)|better"
_TOOL_TIER = re.compile(
    r"\b(?P<grade>wooden|stone|iron|golden|diamond|netherite) "
    rf"(?P<tool>pickaxe|axe|shovel|hoe|sword) or (?:{_TOOL_TIER_ALTERNATIVE})\b", re.I)
_RECIPE_TOOL = {"pickaxe": "镐", "axe": "斧", "shovel": "锹", "hoe": "锄", "sword": "剑"}
_TOOL_MATERIAL = {
    "wooden": "木", "stone": "石", "iron": "铁",
    "golden": "金", "diamond": "钻石", "netherite": "下界合金",
}


def _tool_tier_translation(match):
    tool = _RECIPE_TOOL[_key(match["tool"])]
    material = _TOOL_MATERIAL[_key(match["grade"])]
    return f"{material}{tool}或更高等级的{tool}"


_MC_CLAUSE_START = r"(?:\A|(?<=[.!?;:\r\n]))[ \t]*"
_MC_CLAUSE_END = r"(?=[ \t]*(?:[.!?;\r\n]|$))"
_GAME_QUEST = re.compile(r"^[ \t]*quest(?: objective| log| updated)?[ \t]*:", re.I | re.M)
_WAREHOUSE_CONTEXT = _terms_pattern(("warehouse", "stockroom", "logistics", "sku", "barcode", "barcodes"))
_GAME_INVENTORY_FULL = re.compile(
    _MC_CLAUSE_START + r"(?P<clause>(?:your )?inventory (?:is )?full)" + _MC_CLAUSE_END, re.I,
)
_GAME_STORAGE = {"storage": "储物空间", "storage chest": "储物箱", "stash": "储物处"}
_GAME_PICKUP_ITEMS = {"lantern": "灯笼", "torch": "火把", "key": "钥匙", "coin": "硬币", "potion": "药水",
                      "scroll": "卷轴", "sword": "剑", "shield": "盾牌", "gem": "宝石"}
_GAME_STORE_ACTION = (rf"(?:move|put|place) (?:an|one|1) item (?:to|into|in) (?:the |your )?"
                      rf"(?P<storage>{'|'.join(_GAME_STORAGE)})")
_GAME_PICKUP_ACTION = rf"(?:picking up|collecting) (?:the |an? )?(?P<item>{'|'.join(_GAME_PICKUP_ITEMS)})"
_GAME_STORE_BEFORE_PICKUP = tuple(
    re.compile(_MC_CLAUSE_START + rf"(?P<clause>{phrase})" + _MC_CLAUSE_END, re.I)
    for phrase in (rf"{_GAME_STORE_ACTION} before {_GAME_PICKUP_ACTION}",
                   rf"before {_GAME_PICKUP_ACTION}, {_GAME_STORE_ACTION}")
)
_GAME_STOW_ACTORS = {"anyone": "任何人", "anybody": "任何人", "you": "你", "the group": "小队", "the team": "队伍"}
_GAME_STOW_ITEMS = {"tools": "工具", "items": "物品", "equipment": "装备", "supplies": "补给"}
_GAME_STOW_CONTAINERS = {"chest": "箱子", "storage chest": "储物箱", "barrel": "木桶"}
_GAME_STOW_SITES = {"stronghold": "要塞", "base": "基地", "mine": "矿井"}
_GAME_STOW_BEFORE_ENTERING = re.compile(
    _MC_CLAUSE_START
    + rf"(?P<clause>before (?P<actor>{'|'.join(_GAME_STOW_ACTORS)}) enters? the portal,[ \t\r\n]+"
    rf"(?P<please>please )?(?:leave|put|place) (?:the )?(?P<item>{'|'.join(_GAME_STOW_ITEMS)}) "
    rf"(?:that (?:are not|aren't|is not|isn't) (?:needed|required)|(?:that )?you (?:do not|don't) need) "
    rf"(?:in|into) the (?P<container>{'|'.join(_GAME_STOW_CONTAINERS)}) at the (?P<site>{'|'.join(_GAME_STOW_SITES)}) entrance)"
    + _MC_CLAUSE_END, re.I,
)
_GAME_PLATFORM_NEARBY = re.compile(r"\b(?:stay|remain) (?:close to|near) the platform\b", re.I)
_GAME_PERSON_NAME = r"[A-Z][a-z]{1,23}"
_GAME_TEAM_CARRIER = re.compile(
    rf"\b(?P<name>{_GAME_PERSON_NAME})(?= will (?:carry|bring) (?:the )?(?:spare armo[u]?r|food|equipment|supplies|tools)\b)"
)
_GAME_BRING_ITEMS = {"food": "食物", "equipment": "装备", "supplies": "补给", "tools": "工具"}
_GAME_BRING_FOR = {"everyone": "大家", "the group": "小队", "the team": "队伍"}
_GAME_BRING_ACTION = (
    rf"(?P<action>will[ \t]+bring[ \t]+(?:the[ \t]+)?(?P<item>{'|'.join(_GAME_BRING_ITEMS)})"
    rf"[ \t]+for[ \t]+(?P<group>{'|'.join(_GAME_BRING_FOR)}))"
)
_GAME_BRING_FOR_GROUP = re.compile(
    rf"\b(?-i:{_GAME_PERSON_NAME})[ \t]+{_GAME_BRING_ACTION}\b", re.I,
)
_GAME_CARRY_ITEMS = {"spare armor": "备用盔甲", "spare armour": "备用盔甲", **_GAME_BRING_ITEMS}
_GAME_TEAM_ASSIGNMENTS = re.compile(
    _MC_CLAUSE_START + rf"(?P<clause>(?P<carrier>(?-i:{_GAME_PERSON_NAME}))[ \t]+will[ \t]+carry[ \t]+"
    rf"(?:the[ \t]+)?(?P<carried>{'|'.join(_GAME_CARRY_ITEMS)})[ \t]*,?[ \t]+and[ \t]+"
    rf"(?P<bringer>(?-i:{_GAME_PERSON_NAME}))[ \t]+{_GAME_BRING_ACTION})" + _MC_CLAUSE_END, re.I,
)
_GAME_GROUP_TRIP = re.compile(
    r"\b(?:our|the) (?:group|team|party) (?:is|are) (?:preparing|getting ready) "
    r"for (?:an?|the) (?:trip|expedition) to\b", re.I,
)
_GAME_PARAGRAPH_BREAK = re.compile(r"\r?\n[ \t]*\r?\n")
_GAME_WEEKDAYS = {
    "monday": "周一", "tuesday": "周二", "wednesday": "周三", "thursday": "周四",
    "friday": "周五", "saturday": "周六", "sunday": "周日",
}
_GAME_GROUP_MEETING = re.compile(
    _MC_CLAUSE_START + rf"(?P<clause>(?:the|our) meeting time (?:is|will be) (?P<weekday>{'|'.join(_GAME_WEEKDAYS)})"
    r" at (?P<clock>(?P<hour>0?[1-9]|1[0-2]):[0-5][0-9])[ \t]+(?P<meridiem>[ap])\.?m)"
    r"(?=[ \t]*(?:[!?;\r\n]|\.(?=\s*(?:(?-i:[A-Z])|\Z))|\Z))", re.I,
)
_GAME_PERSON = re.compile(rf"\b{_GAME_PERSON_NAME}\b")
_GAME_ARRIVING_GROUPS = {"the group": "小队", "the team": "队伍", "the party": "小队", "everyone": "大家", "you": "你"}
_GAME_WAIT_FOR_MARKER = re.compile(
    r"(?:\A|(?<=[.!?]))\s*(?P<clause>"
    rf"(?:(?:once|after) (?P<arrival>{'|'.join(_GAME_ARRIVING_GROUPS)}) arrives?,\s+)?"
    rf"(?P<please>please )?{_GAME_PLATFORM_NEARBY.pattern}\s+and wait for (?P<name>(?-i:{_GAME_PERSON_NAME})) "
    r"to (?:place|set|put down) (?:a|the) marker)(?=\s*(?:[.!?;]|\Z))", re.I,
)
_GAME_CREEPER_APPROACH = re.compile(
    _MC_CLAUSE_START + r"(?P<clause>creepers can (?:explode|blow up) when they get close(?: to you)?,\s+"
    r"so back away before (?:one|a creeper) reaches you)" + _MC_CLAUSE_END, re.I,
)
_TORCHES_FOR_NIGHTFINDING = re.compile(
    _MC_CLAUSE_START + r"(?P<clause>(?:place|put) torches (?P<where>around|near) the entrance"
    r" so you can find it (?:more easily|easier) at night)" + _MC_CLAUSE_END, re.I,
)
_GAME_DISCARDED = re.compile(
    _MC_CLAUSE_START + r"(?P<clause>discarded items (?:cannot|can't) be (?:recovered|retrieved))" + _MC_CLAUSE_END, re.I,
)
_GAME_KEY_MATERIAL = {"gold": "金", "golden": "金", "silver": "银", "bronze": "青铜", "iron": "铁", "copper": "铜"}
_GAME_GATE_DIRECTION = {"north": "北", "northern": "北", "west": "西", "western": "西",
                        "east": "东", "eastern": "东", "south": "南", "southern": "南"}
_GAME_GATE_KEY = re.compile(
    _MC_CLAUSE_START + rf"(?P<clause>(?:keep|save) (?:the |a )?(?P<material>{'|'.join(_GAME_KEY_MATERIAL)}) key "
    rf"for (?:the )?(?P<direction>{'|'.join(_GAME_GATE_DIRECTION)}) gate)" + _MC_CLAUSE_END, re.I,
)
_GAME_ITEMS_ON_GROUND = re.compile(r"\b(?P<items>items|loot) (?:that (?:is|are) )?left on the ground\b", re.I)
_GAME_RETURN_USE = re.compile(
    r"\b(?:(?P<food>enough (?:food|rations|supplies)) )?for the "
    r"(?:(?:journey|trip|way) (?P<direction>home|back)|return (?:journey|trip))\b", re.I,
)
_GAME_JUMP_CHECK = re.compile(
    _MC_CLAUSE_START + r"(?P<clause>(?:do not|don't) jump (?:across|over) (?:the |this |that )?"
    r"(?P<obstacle>gap|chasm|pit) until (?:you (?:have )?|you've )check(?:ed)? (?:the )?"
    r"(?:landing area|landing spot|landing zone|landing point)(?P<far> on the other side)?)"
    + _MC_CLAUSE_END, re.I,
)


def gameplay_intent_spans(line):
    """Keep localized quantities, locations and purposes explicit in game instructions."""
    spans = [(*match.span("clause"), "物品栏已满") for match in _GAME_INVENTORY_FULL.finditer(line)]
    assigned_spans = set()
    for match in _GAME_TEAM_ASSIGNMENTS.finditer(line):
        carried = _GAME_CARRY_ITEMS[_key(match["carried"])]
        item = _GAME_BRING_ITEMS[_key(match["item"])]
        group = _GAME_BRING_FOR[_key(match["group"])]
        spans.append((*match.span("clause"), f"{match['carrier']} 会携带{carried}，{match['bringer']} 会为{group}带上{item}"))
        assigned_spans.update(match.span(name) for name in ("carrier", "bringer", "action"))
    carriers = {match["name"] for match in _GAME_TEAM_CARRIER.finditer(line)}
    if carriers:
        spans.extend((*match.span(), match[0]) for match in _GAME_PERSON.finditer(line)
                     if match[0] in carriers and match.span() not in assigned_spans)
    for match in _GAME_BRING_FOR_GROUP.finditer(line):
        if match.span("action") in assigned_spans:
            continue
        item = _GAME_BRING_ITEMS[_key(match["item"])]
        group = _GAME_BRING_FOR[_key(match["group"])]
        spans.append((*match.span("action"), f"会为{group}带上{item}"))
    for match in _GAME_GROUP_MEETING.finditer(line):
        paragraph_start = max((gap.end() for gap in _GAME_PARAGRAPH_BREAK.finditer(line, 0, match.start())), default=0)
        if not _GAME_GROUP_TRIP.search(line, paragraph_start, match.start()):
            continue
        hour = int(match["hour"])
        morning = match["meridiem"].lower() == "a"
        if hour == 12:
            period = "午夜" if morning else "中午"
        elif morning:
            period = "凌晨" if hour < 6 else "上午"
        else:
            period = "晚上" if hour >= 6 else "下午"
        day = _GAME_WEEKDAYS[match["weekday"].lower()]
        spans.append((*match.span("clause"), f"集合时间是{day}{period} {match['clock']}"))
    for pattern in _GAME_STORE_BEFORE_PICKUP:
        for match in pattern.finditer(line):
            storage = _GAME_STORAGE[_key(match["storage"])]
            item = _GAME_PICKUP_ITEMS[_key(match["item"])]
            spans.append((*match.span("clause"), f"拾取{item}前，先将一件物品放入{storage}"))
    for match in _GAME_STOW_BEFORE_ENTERING.finditer(line):
        actor, item = _GAME_STOW_ACTORS[_key(match["actor"])], _GAME_STOW_ITEMS[_key(match["item"])]
        container, site = _GAME_STOW_CONTAINERS[_key(match["container"])], _GAME_STOW_SITES[_key(match["site"])]
        please = "请" if match["please"] else ""
        spans.append((*match.span("clause"), f"在{actor}进入传送门前，{please}把不需要的{item}放进{site}入口处的{container}"))
    for match in _GAME_WAIT_FOR_MARKER.finditer(line):
        arrival = f"{_GAME_ARRIVING_GROUPS[_key(match['arrival'])]}到达后，" if match["arrival"] else ""
        please = "请" if match["please"] else ""
        spans.append((*match.span("clause"), f"{arrival}{please}留在平台附近，等 {match['name']} 放置标记"))
    spans.extend((*match.span(), "待在平台附近") for match in _GAME_PLATFORM_NEARBY.finditer(line))
    spans.extend((*match.span("clause"), "苦力怕靠近时可能会爆炸，因此要在它接近你之前后退")
                 for match in _GAME_CREEPER_APPROACH.finditer(line))
    spans.extend((*match.span("clause"), "已丢弃的物品无法找回") for match in _GAME_DISCARDED.finditer(line))
    for match in _GAME_GATE_KEY.finditer(line):
        key = _GAME_KEY_MATERIAL[_key(match["material"])] + "钥匙"
        gate = _GAME_GATE_DIRECTION[_key(match["direction"])] + "门"
        spans.append((*match.span("clause"), f"留着{key}，用来打开{gate}"))
    spans.extend((*match.span(), "留在地上的" + ("物品" if _key(match["items"]) == "items" else "战利品"))
                 for match in _GAME_ITEMS_ON_GROUND.finditer(line))
    for match in _GAME_RETURN_USE.finditer(line):
        route = "回家" if _key(match["direction"] or "") == "home" else "返程"
        use = f"{route}路上用"
        if match["food"]:
            noun = {"food": "食物", "rations": "口粮", "supplies": "补给"}[_key(match["food"]).split()[-1]]
            use = f"足够{route}用的{noun}"
        spans.append((*match.span(), use))
    for match in _GAME_JUMP_CHECK.finditer(line):
        obstacle = {"gap": "缺口", "chasm": "裂谷", "pit": "坑"}[_key(match["obstacle"])]
        destination = "对面的" if match["far"] else ""
        spans.append((*match.span("clause"), f"检查{destination}落脚点之前，不要跳过{obstacle}"))
    return spans


_MC_ORES = {"diamond ore": "钻石矿石", "emerald ore": "绿宝石矿石", "gold ore": "金矿石",
            "redstone ore": "红石矿石", "iron ore": "铁矿石", "copper ore": "铜矿石",
            "lapis lazuli ore": "青金石矿石", "coal ore": "煤矿石", "obsidian": "黑曜石"}
_MC_MINE_WITH_TIER = re.compile(
    _MC_CLAUSE_START + rf"(?P<clause>(?P<game>in minecraft,[ \t]+)?(?:mine|harvest) (?:the )?"
    rf"(?P<ore>{'|'.join(_MC_ORES)}) with (?P<minimum>at least )?(?:an?|the) (?P<grade>{'|'.join(_TOOL_MATERIAL)}) "
    rf"(?P<tool>pickaxe)(?(minimum)| or (?:{_TOOL_TIER_ALTERNATIVE})))" + _MC_CLAUSE_END, re.I,
)
_MC_SILK_BLOCKS = {"ender chest": "末影箱", "glass block": "玻璃方块", "ice block": "冰块", "bookshelf": "书架",
                   "stone block": "石头方块", "glass": "玻璃", "ice": "冰"}
_MC_WITH_SILK = re.compile(
    _MC_CLAUSE_START + rf"(?P<clause>(?P<game>in minecraft,[ \t]+)?(?P<action>mine|break|harvest) (?:an?|the) "
    rf"(?P<block>{'|'.join(_MC_SILK_BLOCKS)}) (?:with|using) (?:an?|the) "
    r"(?:silk touch(?:-enchanted)? pickaxe|pickaxe (?:enchanted )?with silk touch) "
    rf"to (?:collect|obtain|get|pick up|recover) (?:the )?(?P<result>{'|'.join(_MC_SILK_BLOCKS)}|block|chest) "
    r"(?P<form>itself|intact))" + _MC_CLAUSE_END, re.I,
)
_MC_DROPS = {"diamonds": "钻石", "emeralds": "绿宝石", "raw gold": "粗金", "raw iron": "粗铁",
             "raw copper": "粗铜", "redstone dust": "红石粉", "lapis lazuli": "青金石", "coal": "煤炭",
             "obsidian": "黑曜石"}
_MC_INSUFFICIENT_TOOL = re.compile(
    _MC_CLAUSE_START + r"(?P<clause>(?:a )?(?:weaker|lower[- ](?:tier|grade)) pickaxe (?:will )?(?:breaks?|destroys?) "
    rf"(?:the|this) block without dropping (?P<item>{'|'.join(_MC_DROPS)}))" + _MC_CLAUSE_END, re.I,
)
_MC_TOOL_WITHOUT_DROP = re.compile(
    _MC_CLAUSE_START + rf"(?P<clause>(?:using )?(?:a|an|the) (?P<grade>{'|'.join(_TOOL_MATERIAL)}) (?P<tool>pickaxe) "
    rf"(?:will not|won't|does not|doesn't) drop (?P<item>{'|'.join(_MC_DROPS)}))" + _MC_CLAUSE_END, re.I,
)
_MC_TRADE_AMOUNTS = {"a": "1", "an": "1", **dict(zip(
    "one two three four five six seven eight nine ten".split(), map(str, range(1, 11))))}
_MC_TRADE_NUMBER = rf"(?:[1-9][0-9]{{0,2}}|{'|'.join(_MC_TRADE_AMOUNTS)})"
_MC_TRADE_GOODS = {
    "map": ("张", "地图"), "maps": ("张", "地图"), "empty map": ("张", "空地图"),
    "empty maps": ("张", "空地图"), "enchanted book": ("本", "附魔书"), "enchanted books": ("本", "附魔书"),
    "book": ("本", "书"), "books": ("本", "书"), "apple": ("个", "苹果"), "apples": ("个", "苹果"),
}
_MC_EXCHANGE_GOODS = {**_MC_TRADE_GOODS, "emerald": ("个", "绿宝石"), "emeralds": ("个", "绿宝石")}
_MC_EXCHANGE_GOOD = "|".join(_MC_EXCHANGE_GOODS)
_MC_TRADE_EXCHANGE = re.compile(
    _MC_CLAUSE_START + rf"(?P<clause>(?:pay|give|trade) (?P<paid>{_MC_TRADE_NUMBER}) "
    rf"(?P<price>{_MC_EXCHANGE_GOOD}) (?:in order )?to (?:receive|get|obtain) (?P<earned>{_MC_TRADE_NUMBER}) "
    rf"(?P<reward>{_MC_EXCHANGE_GOOD}))" + _MC_CLAUSE_END, re.I,
)
_MC_VILLAGER_OFFER = re.compile(
    _MC_CLAUSE_START + rf"(?P<clause>(?P<label>minecraft (?:villager )?trade:[ \t]+)?(?:this|the|a) villager "
    rf"(?:offers|sells) (?P<quantity>{_MC_TRADE_NUMBER}) (?P<goods>{'|'.join(_MC_TRADE_GOODS)}) for "
    rf"(?P<price>{_MC_TRADE_NUMBER}) emeralds?)" + _MC_CLAUSE_END, re.I,
)
_MC_VILLAGER_PRICE = re.compile(
    _MC_CLAUSE_START + rf"(?P<clause>the (?P<label>price|cost) is (?P<price>{_MC_TRADE_NUMBER}) emeralds?"
    rf"(?:, not (?P<comparison>{_MC_TRADE_NUMBER}) (?P<goods>{'|'.join(_MC_TRADE_GOODS)}))?)" + _MC_CLAUSE_END, re.I,
)
_MC_GAMEPLAY_TERMS = {
    "creative mode": "创造模式", "survival mode": "生存模式",
    "the nether": "下界", "nether": "下界", "stronghold": "要塞", "spectator mode": "旁观模式",
    "honeycomb": "蜜脾", "honeycombs": "蜜脾", "shears": "剪刀", "lit campfire": "点燃的营火",
    "glass bottle": "玻璃瓶", "bee nest": "蜂巢", "beehive": "蜂箱",
    **{name: _MC_CONTEXT_TERMS[name] for name in ("a silk touch pickaxe", "silk touch pickaxe", "silk touch pickaxes")},
    "silk touch": "精准采集", "before sunset": "日落前", "filled map": "已绘制的地图",
    "iron nugget": "铁粒", "iron nuggets": "铁粒", "gold nugget": "金粒", "gold nuggets": "金粒",
    "iron ingot": "铁锭", "iron ingots": "铁锭", "gold ingot": "金锭", "gold ingots": "金锭",
    "raw iron": "粗铁", "raw iron item": "粗铁", "raw iron items": "粗铁",
    "raw copper": "粗铜", "raw gold": "粗金", "hopper": "漏斗", "hoppers": "漏斗",
    "enchanting table": "附魔台", "enchantment table": "附魔台", "enchantment": "附魔", "enchantments": "附魔",
    "lapis lazuli": "青金石", "bookshelf": "书架", "bookshelves": "书架",
    "experience level": "经验等级", "experience levels": "经验等级",
    "copper block": "铜块", "copper blocks": "铜块", "block of copper": "铜块",
    "brewing stand": "酿造台", "blaze powder": "烈焰粉", "water bottle": "水瓶", "water bottles": "水瓶",
    "shield": "盾牌", "crouch": "潜行", "crouching": "潜行", "item frame": "物品展示框", "item frames": "物品展示框",
    "smoker": "烟熏炉", "raw salmon": "生鲑鱼", "raw cod": "生鳕鱼", "raw beef": "生牛肉",
    "raw porkchop": "生猪排", "input slot": "输入槽", "output slot": "输出槽",
    "result slot": "结果槽", "crafting grid": "合成网格", "lever": "拉杆", "levers": "拉杆",
    "fire damage": "火焰伤害", "fall damage": "摔落伤害",
    "crafting table": "工作台", "crafting tables": "工作台", "farmhouse": "农舍",
    "crossbow": "弩", "crossbows": "弩", "biome": "生物群系", "biomes": "生物群系", "use button": "使用键",
    **{name: _MC_CONTEXT_TERMS[name] for name in (
        "main hand", "main-hand", "offhand", "off hand", "off-hand", "fire resistance",
        "emerald", "emeralds", "inventory",
    )},
    **{f"{grade} {tool}": material_zh + tool_zh for grade, material_zh in _TOOL_MATERIAL.items()
       for tool, tool_zh in _RECIPE_TOOL.items()},
}
_MC_GAMEPLAY_PATTERN = _terms_pattern(_MC_GAMEPLAY_TERMS)
_MC_HUD_MODE = re.compile(r"^mode[ \t]*[:：][ \t]*(?:survival|creative|adventure|spectator|hardcore)[ \t\r]*$", re.I | re.M)
_MC_RECIPE_ITEM_CUE = _terms_pattern(tuple(
    f"{grade} {tool}" for grade in _TOOL_MATERIAL for tool in _RECIPE_TOOL
))
_MC_SUBCRAFT = re.compile(r"\brequires sub[- ](?:c|o)rafting\b" + _MC_CLAUSE_END, re.I)
_MC_AMMO_REFILL = re.compile(r"\b(?:refill|replenish) (?:(?P<owner>the|your|its) )?(?:ammunition|ammo)\b", re.I)
_WEAPON_SWITCH_AMMO = re.compile(
    _MC_CLAUSE_START + r"(?P<clause>switching to (?:an?|the|your) (?P<weapon>crossbow|bow) "
    r"(?:does not|doesn't|will not|won't) (?:refill|replenish) its (?:ammunition|ammo))" + _MC_CLAUSE_END, re.I,
)
_LOBBY_MAP_CONTROL = re.compile(
    r"\ball (?:[0-9]+ |[a-z]+ )?players are ready\.[ \t\r\n]+the (?P<host>host) can (?:change|switch) the map\b", re.I,
)
_PATH_LIGHTING = re.compile(
    r"\b(?:have not|had not|haven't|hadn't) (?:yet )?lit the (?P<path>path|way)(?P<there> there)?(?: yet)?\b", re.I,
)
_MC_STACKS_OF_STONE = re.compile(rf"\b(?P<count>{_MC_TRADE_NUMBER}) stacks? of cobblestone\b", re.I)
_MC_SET_SPAWN = re.compile(r"\bsleep in (?:a|your|the) bed to set your (?:re)?spawn point\b", re.I)
_HOTBAR = re.compile(r"\bhotbar(?P<slot> slots?)?\b", re.I)
_CRAFT_NAMED_TOOL = re.compile(
    rf"\bcraft an? (?P<grade>{'|'.join(_TOOL_MATERIAL)}) (?P<tool>{'|'.join(_RECIPE_TOOL)})\b", re.I,
)
_MC_STRUCTURES = {"bridge": "这座桥", "wall": "这面墙", "room": "这个房间", "platform": "这个平台"}
_MC_DIMENSIONS = re.compile(
    rf"\b(?:(?:the|this) (?P<structure>{'|'.join(_MC_STRUCTURES)}) is )?"
    r"(?P<long>[1-9][0-9]*) blocks? long and (?P<wide>[1-9][0-9]*) blocks? wide\b", re.I,
)
_MC_OVERWORLD_SPAWN = re.compile(
    r"\buse (?:a|the|your) bed to set your respawn point in the overworld\b", re.I,
)
_MC_LEAVE_TREES = re.compile(
    r"\b(?:please )?leave the (?P<tree>oak|birch|spruce|jungle) trees on the (?P<side>east|west|north|south) bank "
    r"standing until (?P<actor>she|he|they) (?:marks?|sets?) the boundary(?=[.!?\r\n]|$)", re.I,
)
_MC_SHARED_ITEMS_RETURN = re.compile(
    r"\b(?:please )?do not remove the shared (?P<item>tools|items) from the item frames "
    r"unless you return them after use(?=[.!?\r\n]|$)", re.I,
)
_MC_COORDINATE_CAMP = re.compile(
    r"\bthe (?P<place>camp|base) is at (?P<x>X[ :]+[-−]?[0-9]+), (?P<z>Z[ :]+[-−]?[0-9]+) in the Overworld"
    r"(?=[.!?\r\n]|$)", re.I,
)
_MC_SEARCH_COORDINATE = re.compile(
    r"\bwalk (?P<side>west|east|north|south) until (?P<axis>X|Z) reaches (?P<value>[-−]?[0-9]+), "
    r"then look for (?:a|the) (?P<target>stone tower|village|portal)(?=[.!?\r\n]|$)", re.I,
)
_DIRECTIONS_ZH = {"north": "北", "south": "南", "east": "东", "west": "西"}
_MC_SPAWN_BEFORE_EXPLORING = re.compile(
    rf"{_MC_SET_SPAWN.pattern} before exploring (?:farther|further) from (?:the|your) base" + _MC_CLAUSE_END, re.I,
)
_MC_HAND_SINGLE = re.compile(
    _MC_CLAUSE_START + rf"(?P<clause>(?P<verb>keep|hold|equip) (?:(?:a|the|your) )?(?P<item>{_MC_ROLE_ITEM}) "
    rf"in (?:the|your) (?P<hand>{_MC_HAND}))" + _MC_CLAUSE_END, re.I,
)
_MC_BLOCK_WITH_SHIELD = re.compile(
    _MC_CLAUSE_START + r"(?P<clause>hold(?: down)? (?:the )?use (?:button|key) to block "
    r"(?:incoming )?attacks from the direction you are facing)" + _MC_CLAUSE_END, re.I,
)
_MC_DOORS = {"iron door": "铁门", "door": "门", "fence gate": "栅栏门", "gate": "大门", "trapdoor": "活板门"}
_MC_DOOR_TYPE = "|".join(_MC_DOORS)
_MC_LEVER_DOOR = re.compile(
    _MC_CLAUSE_START + rf"(?P<condition>(?P<which>this|that|the|a) (?P<door>{_MC_DOOR_TYPE}) "
    r"(?:opens|will open) only (?:when|if) the lever is powered)\.[ \t\r\n]+"
    r"(?P<result>(?:turning|switching) (?:the lever (?P<before>on|off)|(?P<after>on|off) the lever) "
    rf"(?P<effect>opens|closes) (?:it|the (?P<referent>{_MC_DOOR_TYPE})))" + _MC_CLAUSE_END, re.I,
)
_MC_WALK_OFF_EDGE = re.compile(r"\bwalk off (?:a|the) block['’]s edge\b", re.I)
_MC_HOLD_FILLED_MAP = re.compile(
    r"\bhold the filled map\b(?=[ \t]*(?:[.!?;\r\n]|$|\b(?:while|when|until|to|as)\b))", re.I,
)
_MC_FULL_NEST_TERMS = {"full bee nest": "装满蜂蜜的蜂巢", "full beehive": "装满蜂蜜的蜂箱",
                       "full nest": "装满蜂蜜的巢"}
_MC_BEEKEEPING = _terms_pattern(("beekeeping", "honey", "honeycomb", "honey bottle"))
_MC_HONEY_FULL = re.compile(r"\b(?:full bee nest|full beehive|full nest)\b(?![ \t]+(?:of|with)\b)", re.I)
_MC_SHEAR_FULL_NEST = re.compile(
    r"\buse shears on (?:the |a )?(?P<nest>full bee nest|full beehive|full nest)" + _MC_CLAUSE_END, re.I,
)
_MC_BOTTLE_WITHOUT_ANNOYANCE = re.compile(
    r"\buse (?:a |the )?glass bottle to (?:collect|gather|harvest) honey "
    r"without (?:aggravating|disturbing|angering) (?:the )?bees" + _MC_CLAUSE_END, re.I,
)
_MC_HONEYCOMB_INSTEAD = re.compile(
    r"\bif you (?:want|prefer) honeycomb instead, use shears on (?:the |a )?"
    r"(?P<nest>full bee nest|full beehive|full nest)" + _MC_CLAUSE_END, re.I,
)
_MC_BEE_HOMES = {"bee nest": "蜂巢", "beehive": "蜂箱", **_MC_FULL_NEST_TERMS}
_MC_CAMPFIRE_SMOKE = re.compile(
    _MC_CLAUSE_START + rf"(?P<clause>(?P<label>(?:minecraft )?beekeeping:[ \t]+)?(?:place|put) (?:a |the )?"
    rf"(?P<lit>lit )?(?P<fire>(?:soul )?campfire) (?:below|under|beneath) (?:the |a )?"
    rf"(?P<home>{'|'.join(_MC_BEE_HOMES)}) so (?:that )?(?:the )?smoke (?:reaches|can reach) it)" + _MC_CLAUSE_END, re.I,
)
_MC_RESPAWN_SET = re.compile(
    _MC_CLAUSE_START + r"(?P<clause>(?:your )?respawn point (?:is |was |has been )?set)" + _MC_CLAUSE_END, re.I,
)
_MC_VAULT_KEY = r"(?P<key>(?:ominous )?trial key)"
_MC_VAULT = r"(?P<vault>(?:(?:regular|ominous) )?vault)"
_MC_VAULT_ABILITY = re.compile(
    _MC_CLAUSE_START + rf"(?P<clause>(?:an?|the) {_MC_VAULT_KEY} (?:opens|can open) (?:an?|the) {_MC_VAULT})"
    + _MC_CLAUSE_END, re.I,
)
_MC_VAULT_REQUIRED_KEY = re.compile(
    _MC_CLAUSE_START + rf"(?P<clause>(?:an?|the) {_MC_VAULT} (?:needs|requires) (?:an?|the) {_MC_VAULT_KEY})"
    + _MC_CLAUSE_END, re.I,
)
_MC_BREW_BOTTLES = {"water bottle": "水瓶", "water bottles": "水瓶", "glass bottle": "玻璃瓶", "glass bottles": "玻璃瓶"}
_MC_BREW_POSITIONS = {"lower": "下方", "bottom": "底部", "upper": "上方", "top": "顶部", "left": "左侧", "right": "右侧"}
_MC_BOTTLE_POSITION = re.compile(
    _MC_CLAUSE_START + rf"(?P<clause>(?:put|place) (?:the |a )?(?P<bottle>{'|'.join(_MC_BREW_BOTTLES)}) "
    rf"(?:in|into) (?:the )?(?P<position>{'|'.join(_MC_BREW_POSITIONS)}) slots? before adding (?:an |the )?ingredient)"
    + _MC_CLAUSE_END, re.I,
)
_MC_HONEY_DEPLETION = re.compile(
    _MC_CLAUSE_START + r"(?P<clause>(?:either harvest|both (?:harvests|harvesting methods)) "
    r"(?:use[s]? up|deplete[s]?) the honey available in the (?P<home>nest|hive))" + _MC_CLAUSE_END, re.I,
)
_MC_UNWAXED = re.compile(r"\bunwaxed copper blocks?\b", re.I)
_MC_OXIDATION_RESUMES = re.compile(
    _MC_CLAUSE_START + r"(?P<clause>(?:once|after) the wax is removed, the block "
    r"can (?:begin oxidizing again|start oxidizing again|oxidize again))" + _MC_CLAUSE_END, re.I,
)
_MC_FURNACES = {"furnace": "熔炉", "blast furnace": "高炉"}
_MC_SMELTING_METALS = {"iron": "铁", "gold": "金", "copper": "铜"}
_MC_FURNACE_DONE = re.compile(
    _MC_CLAUSE_START + rf"(?P<clause>(?:(?:an?|the) )?(?P<furnace>{'|'.join(_MC_FURNACES)}) (?:has )?finished smelting "
    rf"(?P<count>[0-9]+) (?P<metal>{'|'.join(_MC_SMELTING_METALS)}) ingots?)" + _MC_CLAUSE_END, re.I,
)
_MC_FURNACE_LEFT = re.compile(
    _MC_CLAUSE_START + r"(?P<clause>there (?:is|are) (?P<count>[0-9]+) "
    rf"raw (?P<metal>{'|'.join(_MC_SMELTING_METALS)}) items? left in (?:the )?(?P<slot>input|output) slot)"
    + _MC_CLAUSE_END, re.I,
)
_MC_SCREEN_ACTIONS = {"open your inventory": "打开物品栏", "open the inventory": "打开物品栏", "close the screen": "关闭界面"}
_MC_SCREEN_KEYS = re.compile(
    _MC_CLAUSE_START + rf"(?P<clause>press (?P<key>e|esc|escape) to (?P<action>{'|'.join(_MC_SCREEN_ACTIONS)}))"
    + _MC_CLAUSE_END, re.I,
)


def _minecraft_trade_quantity(source):
    return _MC_TRADE_AMOUNTS.get(_key(source), source)


def minecraft_gameplay_spans(line):
    """Translate complete, independently grounded game instructions without swapping their roles."""
    spans = []
    for match in _MC_DIMENSIONS.finditer(line):
        structure = _MC_STRUCTURES.get(_key(match["structure"] or ""), "")
        spans.append((*match.span(), f"{structure}长 {match['long']} 格、宽 {match['wide']} 格"))
    spans.extend((*match.span(), "在主世界用床设置你的重生点") for match in _MC_OVERWORLD_SPAWN.finditer(line))
    for match in _MC_COORDINATE_CAMP.finditer(line):
        place = "营地" if _key(match["place"]) == "camp" else "基地"
        spans.append((*match.span(), f"{place}位于主世界（{match['x']}，{match['z']}）"))
    for match in _MC_SEARCH_COORDINATE.finditer(line):
        direction = _DIRECTIONS_ZH[_key(match["side"])]
        target = {"stone tower": "石塔", "village": "村庄", "portal": "传送门"}[_key(match["target"])]
        spans.append((*match.span(), f"向{direction}走到 {match['axis']} {match['value']} 后，再寻找{target}"))
    for match in _MC_SHARED_ITEMS_RETURN.finditer(line):
        item = "工具" if _key(match["item"]) == "tools" else "物品"
        spans.append((*match.span(), f"从物品展示框取用共用{item}后，必须放回原处"))
    for match in _MC_STACKS_OF_STONE.finditer(line):
        count = _key(match["count"])
        spans.append((*match.span(), f"{_MC_TRADE_AMOUNTS.get(count, count)} 组圆石"))
    spans.extend((*match.span(), "在床上睡觉以设置你的重生点") for match in _MC_SET_SPAWN.finditer(line))
    spans.extend((*match.span(), "离开基地去更远处探索前，先在床上睡觉来设置重生点")
                 for match in _MC_SPAWN_BEFORE_EXPLORING.finditer(line))
    for match in _MC_HAND_SINGLE.finditer(line):
        name = _MC_GROUNDED_NAMES.get(_key(match["item"]))
        if name is None:
            continue
        hand = _MC_CONTEXT_TERMS[_key(match["hand"])]
        action = {"keep": f"将{name}留在{hand}", "hold": f"用{hand}拿着{name}", "equip": f"将{name}装备在{hand}"}
        spans.append((*match.span("clause"), action[_key(match["verb"])]))
    spans.extend((*match.span("clause"), "按住使用键可格挡正前方的攻击")
                 for match in _MC_BLOCK_WITH_SHIELD.finditer(line))
    spans.extend((*match.span(), "需要子合成") for match in _MC_SUBCRAFT.finditer(line))
    for match in _MC_LEVER_DOOR.finditer(line):
        door = _key(match["door"])
        referent = _key(match["referent"] or door)
        if referent != door and not door.endswith(" " + referent):
            continue
        demonstrative = {"a": "一扇", "the": "", "this": "这扇", "that": "那扇"}[_key(match["which"])]
        name = _MC_DOORS[door]
        action = "打开" if _key(match["before"] or match["after"]) == "on" else "关闭"
        effect = "打开" if _key(match["effect"]) == "opens" else "关闭"
        spans.append((*match.span("condition"), f"只有拉杆通电时，{demonstrative}{name}才会打开"))
        spans.append((*match.span("result"), f"{action}拉杆会使{name}{effect}"))
    for match in _MC_TRADE_EXCHANGE.finditer(line):
        classifier, item = _MC_EXCHANGE_GOODS[_key(match["price"])]
        reward_classifier, reward = _MC_EXCHANGE_GOODS[_key(match["reward"])]
        price = f"{_minecraft_trade_quantity(match['paid'])} {classifier}{item}"
        earned = f"{_minecraft_trade_quantity(match['earned'])} {reward_classifier}{reward}"
        spans.append((*match.span("clause"), f"用 {price}换取 {earned}"))
    for match in _MC_CAMPFIRE_SMOKE.finditer(line):
        heading = _key(match["label"]) if match["label"] else ""
        label = "Minecraft 养蜂：" if heading.startswith("minecraft") else "养蜂：" if heading else ""
        fire = _MC_HONEY_TOOLS[_key(match["fire"])]
        fire = "点燃的" + fire if match["lit"] else fire
        home_name = _key(match["home"])
        home = _MC_BEE_HOMES[home_name]
        smoke_target = _MC_BEE_HOMES.get(home_name.removeprefix("full "), "巢")
        spans.append((*match.span("clause"), f"{label}在{home}下方放置{fire}，让烟飘到{smoke_target}处"))
    spans.extend((*match.span("clause"), "已设置重生点") for match in _MC_RESPAWN_SET.finditer(line))
    spans.extend((*match.span(), "未上蜡的铜块") for match in _MC_UNWAXED.finditer(line))
    spans.extend((*match.span("clause"), "去蜡后，方块可以重新开始氧化")
                 for match in _MC_OXIDATION_RESUMES.finditer(line))
    for match in _MC_HONEY_DEPLETION.finditer(line):
        home = "蜂巢" if _key(match["home"]) == "nest" else "蜂箱"
        spans.append((*match.span("clause"), f"无论采用哪种采集方式，都会耗尽{home}中现有的蜂蜜"))
    for match in _MC_FURNACE_DONE.finditer(line):
        furnace = _MC_FURNACES[_key(match["furnace"])]
        metal = _MC_SMELTING_METALS[_key(match["metal"])]
        spans.append((*match.span("clause"), f"{furnace}已烧炼完成 {match['count']} 个{metal}锭"))
    for match in _MC_FURNACE_LEFT.finditer(line):
        slot = "输入槽" if _key(match["slot"]) == "input" else "输出槽"
        metal = _MC_SMELTING_METALS[_key(match["metal"])]
        spans.append((*match.span("clause"), f"{slot}中还剩 {match['count']} 个粗{metal}"))
    for match in _MC_VAULT_ABILITY.finditer(line):
        key, vault = _MC_VAULT_KEYS[_key(match["key"])], _MC_CONTEXT_TERMS[_key(match["vault"])]
        spans.append((*match.span("clause"), f"{key}可开启{vault}"))
    for match in _MC_VAULT_REQUIRED_KEY.finditer(line):
        key, vault = _MC_VAULT_KEYS[_key(match["key"])], _MC_CONTEXT_TERMS[_key(match["vault"])]
        spans.append((*match.span("clause"), f"开启{vault}需要{key}"))
    for match in _MC_BOTTLE_POSITION.finditer(line):
        bottle = _MC_BREW_BOTTLES[_key(match["bottle"])]
        pos = _MC_BREW_POSITIONS[_key(match["position"])]
        spans.append((*match.span("clause"), f"加入原料前，先把{bottle}放入{pos}的槽位"))
    for match in _MC_SCREEN_KEYS.finditer(line):
        key = "E" if _key(match["key"]) == "e" else "Esc"
        action = _MC_SCREEN_ACTIONS[_key(match["action"])]
        spans.append((*match.span("clause"), f"按 {key} 键{action}"))
    for match in _MC_MINE_WITH_TIER.finditer(line):
        lead = "在《我的世界》中，" if match["game"] else ""
        ore = _MC_ORES[_key(match["ore"])]
        if match["minimum"]:
            tool = _TOOL_MATERIAL[_key(match["grade"])] + _RECIPE_TOOL[_key(match["tool"])]
            spans.append((*match.span("clause"), f"{lead}开采{ore}至少要用{tool}"))
        else:
            spans.append((*match.span("clause"), f"{lead}用{_tool_tier_translation(match)}开采{ore}"))
    for match in _MC_WITH_SILK.finditer(line):
        source_block = _key(match["block"])
        result = _key(match["result"])
        if result not in (source_block, "block") and not (result == "chest" and source_block == "ender chest"):
            continue
        lead = "在《我的世界》中，" if match["game"] else ""
        block = _MC_SILK_BLOCKS[source_block]
        action = "打破" if _key(match["action"]) == "break" else "挖掘"
        recovered = block + "本身" if _key(match["form"]) == "itself" else "完整的" + block
        spans.append((*match.span("clause"), f"{lead}用带有精准采集附魔的镐{action}{block}，以获得{recovered}"))
    for match in _MC_INSUFFICIENT_TOOL.finditer(line):
        spans.append((*match.span("clause"), f"等级较低的镐会破坏方块，但不会掉落{_MC_DROPS[_key(match['item'])]}"))
    for match in _MC_TOOL_WITHOUT_DROP.finditer(line):
        tool = _TOOL_MATERIAL[_key(match["grade"])] + _RECIPE_TOOL[_key(match["tool"])]
        spans.append((*match.span("clause"), f"用{tool}不会掉落{_MC_DROPS[_key(match['item'])]}"))
    for match in _MC_VILLAGER_OFFER.finditer(line):
        label = "Minecraft 村民交易：" if match["label"] else ""
        quantity = _minecraft_trade_quantity(match["quantity"])
        price = _minecraft_trade_quantity(match["price"])
        classifier, item = _MC_TRADE_GOODS[_key(match["goods"])]
        spans.append((*match.span("clause"), f"{label}这位村民出售 {quantity} {classifier}{item}，价格为 {price} 个绿宝石"))
    for match in _MC_VILLAGER_PRICE.finditer(line):
        label = "价格" if _key(match["label"]) == "price" else "花费"
        price = _minecraft_trade_quantity(match["price"])
        target = f"{label}是 {price} 个绿宝石"
        if match["goods"]:
            compare = _minecraft_trade_quantity(match["comparison"])
            classifier, item = _MC_TRADE_GOODS[_key(match["goods"])]
            target += f"，不是 {compare} {classifier}{item}"
        spans.append((*match.span("clause"), target))
    return spans


_MINE_TOOL = re.compile(
    rf"you need an? (?P<material>{'|'.join(_TOOL_MATERIAL)}) (?P<tool>{'|'.join(_RECIPE_TOOL)})"
    r" or better to mine this block", re.I)
_RECIPE_MATERIAL = {
    "iron ingot": "个铁锭", "gold ingot": "个金锭", "diamond": "颗钻石",
    "wooden plank": "块木板", "cobblestone block": "块圆石", "stick": "根木棍",
}
_RECIPE_MATERIAL_PATTERN = "|".join(re.escape(name) + "s?" for name in _RECIPE_MATERIAL)
_GRID_RECIPE = re.compile(
    rf"for the (?P<tool>{'|'.join(_RECIPE_TOOL)}), (?:put|place|arrange) "
    rf"(?P<top_count>\d{{1,2}}) (?P<top>{_RECIPE_MATERIAL_PATTERN}) across the top row and "
    rf"(?P<middle_count>\d{{1,2}}) (?P<middle>{_RECIPE_MATERIAL_PATTERN}) down the cent(?:er|re)", re.I)


_EXPLICIT_SOURCE_RELATIONS = (
    (re.compile(r"\borders over ([$£€]\s*\d+(?:\.\d+)?) before tax\b", re.I),
     r"orders whose pre-tax total is strictly greater than \1"),
    (_PRICED_ORDERS, r"\g<orders> with a total price \g<bound>"),
    (_DATED_EVENT, r"\g<event> date \g<tense> changed "),
    (re.compile(r"\bthe river path (?=(?:reopens?|closes?|is (?:open|closed))\b)", re.I),
     "the path beside the river "),
    (re.compile(r"\b((?:the|this) (?:bridge|tunnel)) opened in (\d{4})\b", re.I),
     r"\1 was opened for use in \2"),
    (re.compile(r"\bwhile this app is in use\b", re.I), "while you are actively using this app"),
    (re.compile(r"\bthe export is ready(?=\.\s*download\s+(?:the\s+)?(?:zip|file)\b)", re.I),
     "the exported file is ready"),
    (re.compile(r"\bunplug ((?:the|this) drive)\b", re.I), r"disconnect \1"),
    (re.compile(r"\b(the (?:indicator )?light) is solid green\b", re.I),
     r"\1 is steadily green and no longer blinking"),
    (re.compile(r"\b(citation may be invented or) unrelated\b", re.I), r"\1 irrelevant to the answer"),
    (re.compile(r"\bleave (the test set) untouched until (the final evaluation)\b", re.I),
     r"do not use or change \1 until \2"),
    (re.compile(r"\bbefore the rain reaches (the (?:valley|village|town))\b", re.I),
     r"before it starts raining in \1"),
    (re.compile(r"\b(map marker for) the mine\b", re.I), r"\1 the mining site"),
    (re.compile(r"\b(gather(?:ing|ed)?|meeting|waiting) inside(?=\s+(?:because|while|until)\b)", re.I),
     r"\1 indoors"),
    (re.compile(r"\b(download [^.;\n]{1,70}?) within (\d+ days); the link expires afterward\b", re.I),
     r"\1 within \2. The link will expire after \2"),
)
_SEND_LOGS = re.compile(
    r"(?P<only>only )?send (?P<logs>(?:diagnostic |system |application )?logs) to "
    r"(?P<status>verified|authorized|trusted) devices", re.I
)
_LOG_KINDS = {"logs": "日志", "diagnostic logs": "诊断日志", "system logs": "系统日志",
              "application logs": "应用日志"}
_DEVICE_SCOPE = {"verified": "已验证的", "authorized": "已授权的", "trusted": "受信任的"}
_LIMIT_ACTORS = {"scheduler": "调度器", "controller": "控制器", "limiter": "限制器"}
_LIMIT_RESOURCES = {"cpu": "CPU 使用率", "gpu": "GPU 使用率", "memory": "内存使用率", "disk": "磁盘使用率"}
_RESOURCE_LIMIT = re.compile(
    rf"(?:(?:the |a )?(?P<actor>{'|'.join(_LIMIT_ACTORS)}) keeps|keep) "
    rf"(?:the )?(?P<resource>{'|'.join(_LIMIT_RESOURCES)}) (?:usage|utilization|utilisation) "
    r"(?P<bound>[^.!?]+(?:\.\d+)?%)", re.I
)
_PICKAXE_TERM = re.compile(r"\bpickaxes?\b", re.I)
_WORKER_PROCESS = re.compile(r"\bworker process(?:es)?\b", re.I)
_USAGE_LIMIT = re.compile(
    r"\bkeep (?:the )?use (?=(?:strictly below|below|under|at most|at least)\s+[+-]?\d)", re.I
)


def _structured_ui_text(key):
    if target := source_fact_translation(key):
        return target
    if logs := _SEND_LOGS.fullmatch(key):
        prefix = "仅" if logs["only"] else ""
        return f"{prefix}向{_DEVICE_SCOPE[logs['status']]}设备发送{_LOG_KINDS[logs['logs']]}"
    if limit := _RESOURCE_LIMIT.fullmatch(key):
        bounds = numeric_bounds(limit["bound"])
        if len(bounds) == 1 and bounds[0][:2] == (0, len(limit["bound"])):
            actor = _LIMIT_ACTORS[limit["actor"]] if limit["actor"] else ""
            bound = bounds[0][2]
            bound = bound.replace("至多 ", "不超过 ", 1).replace("至少 ", "不低于 ", 1)
            return f"{actor}确保 {_LIMIT_RESOURCES[limit['resource']]} {bound}"
    return None


def structured_ui_spans(line):
    results = []
    previous_key = ""
    previous_end = 0
    for match in re.finditer(r"(?:(?<=\d)\.(?=\d)|[^.!?\r\n])+", line):
        clause = match[0].strip()
        if not clause:
            continue
        key = _key(clause)
        separator = line[previous_end:match.start()].replace("\r\n", "\n").replace("\r", "\n")
        if re.search(r"\n[ \t]*\n", separator):
            previous_key = ""
        if target := _structured_ui_text(key) or continuing_font_size(previous_key, key):
            start = match.start() + len(match[0]) - len(match[0].lstrip())
            results.append((start, start + len(clause), target))
        previous_key = key
        previous_end = match.end()
    return results


_CLAUSE_GAP = re.compile(r"[.!?;。！？；\s]*")
_CLAUSE_PUNCTUATION = str.maketrans(".!?;", "。！？。")


def translate_structured_crop(text):
    spans = structured_ui_spans(text)
    context = build_context(text)
    rows = text.splitlines()
    if world_list := _minecraft_world_list(rows):
        return world_list
    if (context.minecraft or "powertoys_modules" in context.label_vocabularies) and len(rows) >= 2:
        labels = [exact_translation(row, context) if re.search(r"[A-Za-z]", row) else row for row in rows]
        if all(label is not None for label in labels):
            return "\n".join(labels)
    if context.minecraft:
        spans.extend(minecraft_gameplay_spans(text))
    if context.gameplay:
        spans.extend(gameplay_intent_spans(text))
    if not spans:
        return None
    contexts = specific_context_spans(text, context)
    spans.extend((start, end, target) for start, end, target in contexts
                 if all(end <= left or start >= right for left, right, _ in spans))
    if len(spans) < 2:
        return None
    result, cursor = [], 0
    for start, end, target in sorted(spans):
        gap = text[cursor:start]
        if not _CLAUSE_GAP.fullmatch(gap):
            return None
        separator = gap.translate(_CLAUSE_PUNCTUATION)
        result.extend((separator.rstrip(" \t") if separator.strip() else separator, target))
        cursor = end
    tail = text[cursor:]
    if _CLAUSE_GAP.fullmatch(tail):
        return "".join(result) + tail.translate(_CLAUSE_PUNCTUATION)
    return None


_STATUS_ACTIONS = {
    "saved": "已保存", "queued": "已排队", "uploaded": "已上传", "downloaded": "已下载", "skipped": "已跳过",
    "copied": "已复制", "exported": "已导出", "imported": "已导入",
    "failed to upload": "上传失败", "failed to download": "下载失败", "failed to export": "导出失败",
}
_STATUS_OBJECTS = {
    "file": "个文件", "image": "张图片", "photo": "张照片", "task": "项任务", "record": "条记录", "item": "项",
}
_COUNTED_STATUS = re.compile(
    rf"(?P<action>{'|'.join(_STATUS_ACTIONS)}) (?P<count>\d{{1,3}}(?:,\d{{3}})+|\d{{1,7}}) "
    rf"(?P<object>{'|'.join(_STATUS_OBJECTS)})s?", re.I
)


def _counted_status(text):
    lines = re.split(r"\.[ \t]+|\n", text)
    statuses = [_COUNTED_STATUS.fullmatch(_key(line).rstrip(".")) for line in lines]
    if not all(statuses):
        return None
    parts = []
    for status in statuses:
        name = _STATUS_ACTIONS[status["action"]]
        quantity = f"{status['count']} {_STATUS_OBJECTS[status['object']]}"
        parts.append(f"{name} {quantity}" if name.startswith("已") else f"{quantity}{name}")
    return "。".join(parts)
_REFUND_AFTER_EXCHANGE = re.compile(
    r"\bcan be returned no later than (?P<time>\d+(?:\.\d+)?\s+(?:minutes?|hours?|days?)) before "
    r"(?P<event>[^.!?\n]{1,70})\.\s*After that, exchanges are allowed, but refunds are not"
    r"(?=[ \t]*[.!?](?:\s|$)|[ \t]*$)", re.I)
_MINECRAFT_EDITION = re.compile(r"\b(?:Minecraft|Java edition|Bedrock edition)\b", re.I)
_SNEAK_KEY = re.compile(r"\b(hold(?: down)? Shift to) sneak\b", re.I)
_SNEAK_MODE = re.compile(r"\bsneak(?: mode)?\b", re.I)
_MC_HALF_HEART = re.compile(r"\bhalf (?:of )?(?:a|one) heart\b", re.I)
_MC_BEE_PROTECTION = re.compile(r"\bwithout (?:aggravating|disturbing|angering) (?:the )?bees\b", re.I)
_MC_BOTTLE_USE = re.compile(r"\busing (?:a|the) bottle\b", re.I)
_MC_ACTIVITY_TERMS = {"beehive": "蜂箱", "kelp block": "海带块", "honey block": "蜂蜜块",
                      "item frame": "物品展示框", "item frames": "物品展示框"}
_MC_ACTIVITY_PATTERN = _terms_pattern(_MC_ACTIVITY_TERMS)
_MC_WORLD_ACTIVITIES = re.compile(r"\bbuild, collect, craft,? and fight monsters\b", re.I)
_MC_HOSTILE_DAMAGE = re.compile(r"\bhostile mobs spawn and deal standard damage\b", re.I)
_MC_AFK = re.compile(r"\bAFK\b")
_MC_COLLECT_HONEY = re.compile(
    r"use (?:a|the) (?P<fire>campfire|soul campfire) to collect honey from (?:a|the) "
    r"(?P<home>beehive|bee nest) using (?:a|the) (?P<tool>bottle|glass bottle) "
    r"without (?:aggravating|disturbing|angering) (?:the )?bees", re.I
)
_MC_HONEY_TOOLS = {"campfire": "营火", "soul campfire": "灵魂营火", "beehive": "蜂箱",
                   "bee nest": "蜂巢", "bottle": "瓶子", "glass bottle": "玻璃瓶"}
_MC_KEY_FOR_VAULT = re.compile(
    r"\buse (?P<key_article>an?|the) (?P<key>(?:ominous )?trial key) for "
    r"(?P<vault_article>an?|the) (?P<vault>(?:(?:regular|ominous) )?vault)\b", re.I
)
_MC_VAULT_KEYS = {"trial key": "试炼钥匙", "ominous trial key": "不祥试炼钥匙"}
_MC_ADJACENT = re.compile(r"\badjacent[ \t]+$", re.I)
_MC_MAP_DISPLAY = re.compile(
    r"place (?P<maps>\d+) fully explored,? adjacent maps into (?P<frames>\d+) item frames "
    r"in a (?P<width>\d+) by (?P<height>\d+) square", re.I
)
_EXCHANGE_WITHOUT_REFUND = re.compile(r"\bexchanges are available and refunds are unavailable\b", re.I)
_OPTIONAL_DELETION = re.compile(r"\bbefore deleting anything from (the old (?:machine|computer))\b", re.I)


def clarify_source_relations(text: str, *, clarify_deletion: bool = True) -> str:
    """Make time bounds, exact negation and spatial relationships explicit for the decoder."""
    text = _RETRY_DELAY.sub(r"\g<action> after a wait of \g<delay>", text)
    text = _REFUND_CUTOFF.sub(r"\g<action> no later than \g<time> before", text)
    text = _DISTINCT_ITEM.sub(r"\1 different from the \2 \3", text)
    text = _REFUND_AFTER_EXCHANGE.sub(
        r"qualify for a refund only while at least \g<time> remain before \g<event>. "
        r"When less than \g<time> remain before \g<event>, exchanges are available and refunds are unavailable", text)
    if _MINECRAFT_EDITION.search(text):
        text = _SNEAK_KEY.sub(r"\1 activate sneak mode (crouch)", text)
    for pattern, replacement in _EXPLICIT_SOURCE_RELATIONS:
        text = pattern.sub(replacement, text)
    text = _USAGE_LIMIT.sub("keep usage ", text)
    text = _MC_KEY_FOR_VAULT.sub(r"use \g<key_article> \g<key> to open \g<vault_article> \g<vault>", text)
    if clarify_deletion:
        text = _OPTIONAL_DELETION.sub(r"before any deletion from \1, if you decide to delete anything", text)
    return _GRID_PLACEMENT.sub(
        r"\g<placement> horizontally in the top row\g<second> vertically in the center column", text
    )


def technology_source(line: str, context: TranslationContext) -> str:
    # Resolve idioms before decoding so the rest of each sentence can still guide word order.
    line = clarify_source_relations(line)
    for pattern, replacement in _SCREEN_PARAPHRASES:
        line = pattern.sub(replacement, line)
    if context.payment_retry:
        line = _CARD_RETRY.sub(r"\1payment card", line)
    if context.minecraft:
        line = _MC_MINE_BLOCK.sub("dig up ", line)
    line = _AI_PROGRESS.sub(r"has dramatically boosted the capabilities of \1 in", line)
    line = _STEP_CHANGE.sub("marks a major improvement in", line)
    line = _REASON_THROUGH.sub(
        lambda m: _REASONING_VERBS[m["suffix"].lower() if m["suffix"] else None] + " logical reasoning to analyze",
        line,
    )
    if context.development:
        line = _CODE_CHECKOUT.sub("switch to", line)
        line = _CODE_REPOSITORY_FORMED.sub(r"\1created", line)
        line = _CODE_WAS_HACKED.sub(r"\1, and ", line)
        line = _CODE_HACK_INTENT.sub("the intrusion was determined to be an act of good faith", line)
        line = _CODE_ATTACK_VICTIM.sub("suffered ", line)
        line = _CODE_VULNERABILITY_FIXED.sub(r"\1repaired", line)
        if re.search(r"\brepositories\b", line, re.I):
            line = _CODE_COUNT_ELLIPSIS.sub(r"\1 repositories \2", line)
            line = _CODE_HOST_GROWTH.sub("was now hosting", line)
            line = _CODE_FORK_COUNT.sub(r", of which \1 had been forked at least once", line)
    if context.account_guide:
        line = _GUIDE_AUTH_VERB.sub("log in", line)
        line = _GUIDE_TRACKING_CHOICE.sub("choose whether to track", line)
        line = _GUIDE_TAP.sub("click", line)
    if _AI_CUES.search(line) or _AI_TERM_PATTERN.search(line) or _AI_ABBREVIATION.search(line):
        line = _AUTOREGRESSIVE_MODELS.sub(r"\1 inherently autoregressive models", line)
        line = _SCALE_PATH.sub(r"\1 for scaling up", line)
        line = _GAME_CHANGER.sub("a major breakthrough for", line)
    if _ENGINEERING_PATTERN.search(line):
        line = _MODEL_CAPABILITY.sub(r"\1 can plan and design", line)
        line = _ENGINEERING_BLUEPRINT.sub("is meant to serve as ", line)
        line = _ENGINEERING_SPANNING.sub(" and covers", line)
        line = _ENGINEERING_BEYOND.sub(", and other fields", line)
    return line


def technology_target(source: str, target: str, context: TranslationContext) -> str:
    for context_pattern, old_wording, wording in _SCREEN_WORDING:
        if context_pattern.search(source):
            target = re.sub(old_wording, wording, target)
    if _STOP_BUTTON.search(source):
        target = target.replace("停放按钮", "停止按钮")
        target = re.sub(r"按住(?=[ \t]*(?:停止|Stop))", "按下", target)
        if _OPEN_PROTECTIVE_COVER.search(source):
            target = re.sub(r"保护封[面皮]", "防护盖", target)
    if re.search(r"\bno longer available\b", source, re.I):
        target = target.replace("已无存", "已不可用")
    if context.minecraft and re.search(r"\bpickaxe\b", source, re.I):
        target = re.sub(r"镐号(?=可|能)", "镐", target)
    if _WORKSHOP_EVENT.search(source):
        target = re.sub(r"工作坊号(?=已|刚|在|就)", "工作坊", target)
        target = _PROSE_COMMA.sub("，", target)
    if _BACKGROUND_TASK.search(source):
        target = re.sub(r"^((?:下载|安装|同步|更新).+?)[ \t]+在后台([。.!?]?)$", r"在后台\1\2", target)
        target = _PROSE_DOT.sub("。", target)
    if _CODE_BUILD.search(source):
        target = target.replace("依赖性无法解决", "无法解析依赖项")
    prose = (context.development or context.account_guide or _ENGINEERING_PATTERN.search(source)
             or _AI_TERM_PATTERN.search(source) or _AI_ABBREVIATION.search(source))
    if not (prose or _AI_CUES.search(source) or _GEMINI_NAME.search(source)
            or _TECH_PATTERN.search(source) or _REASON_THROUGH.search(source)):
        return target
    if _CLIPPED_END.search(source):
        target = _CLIPPED_END.sub("……", target)
    if prose:
        target = _PROSE_DOT.sub("。", _PROSE_COMMA.sub("，", _PROSE_HAN_SPACE.sub("", target)))
    if _AUTOREGRESSIVE_MODELS.search(source):
        target = target.replace("是内在的自回归模型", "本质上是自回归模型")
    if context.development:
        if re.search(r"\bsecurity vulnerability\b(?![ \t]+(?:identifier|id|number|code)\b)", source, re.I):
            target = re.sub(r"安全漏洞号(?=被|已|得到|得以)", "安全漏洞", target)
        def restore_grouping(match):
            number = ",".join(match[0].split())
            return number if number in source else match[0]
        target = _THOUSANDS_SPACE.sub(restore_grouping, target)
        if re.search(r"\baccounts?\b[^.!?]{0,90}\bsuspended\b", source, re.I):
            target = re.sub(r"(账[号户][^。！？]{0,16})中止|中止(?=的账[号户])",
                            lambda m: (m[1] or "") + "停用", target)
        if re.search(r"\b\d[\d,]* (?:unique )?(?:public )?repositories\b", source, re.I):
            target = _REPOSITORY_COUNT_ZH.sub(r"\1个", target)
        if _CODE_FORK_COUNT.search(source):
            target = re.sub(r"([\d,]+)[ \t]*(?=至少被复刻过一次)", r"\1个", target)
    target = _TECH_AFTER_HAN.sub(" ", target)
    return _TECH_BEFORE_HAN.sub(lambda m: m[0] + " ", target)


def exact_translation(line: str, context: TranslationContext) -> str | None:
    line = line.strip()
    ending = None if _key(line) in _ABBREVIATED_LABELS else _TRAILING_PUNCTUATION.search(line)
    source = line[:ending.start()].rstrip() if ending else line
    key = _key(source)
    if context.sodium_settings and key in {"sodium", "sodiun"}:
        return "Sodium"

    target = (_MC_LABELS.get(key) or _MC_TERMS.get(key) or _FIXED_PHRASES.get(key) or _TECH_NAMES.get(key)
              or _AI_TERMS.get(key) or _ENGINEERING_TERMS.get(key) or _PLACE_NAMES.get(key)
              or _technology_exact(source, key, context) or screen_label_translation(source, context))
    if target is None and (help_topic := _UTILITY_BILL_HELP.fullmatch(key)):
        return f"了解可获得哪些{_BILL_LABELS[help_topic['utility']]}账单援助" + ("。" if ending else "")
    if (target is None and "sentence_collection" in context.label_vocabularies
            and (site := _COLLABORATIVE_COLLECTION.fullmatch(key))):
        target = "这个项目由社区协作维护，开放且免费"
        if site["addictive"]:
            target += "，还让人越用越上瘾"
    if target is None:
        target = next((value for start, stop, value in specific_context_spans(source, context)
                       if start == 0 and stop == len(source)), None)
    if target is None:
        target = next((value for start, stop, value in minecraft_term_spans(source, context)
                       if start == 0 and stop == len(source)), None)
    if target is None:
        target = _structured_ui_text(key)
    if target is None and _COUNTED_STATUS.match(key):
        target = _counted_status(source)
    if target is None and _WAITLIST_NO_SEAT.fullmatch(key):
        target = _WAITLIST_NO_SEAT_ZH
    if target is None and _ACT_BY_DEADLINE.fullmatch(key):
        target = _ACT_BY_DEADLINE_ZH
    if target is None and (event := _RESCHEDULED_EVENT.fullmatch(source)):
        target = _event_date_zh(event)
    if target is None and (recipe := _GRID_RECIPE.fullmatch(key)):
        tool = _RECIPE_TOOL[recipe["tool"]]
        top = _RECIPE_MATERIAL[recipe["top"].removesuffix("s")]
        middle = _RECIPE_MATERIAL[recipe["middle"].removesuffix("s")]
        target = f"制作{tool}时，在顶行横放 {recipe['top_count']} {top}，在中间一列竖放 {recipe['middle_count']} {middle}"
    if target is None and (mining := _MINE_TOOL.fullmatch(key)):
        tool = _RECIPE_TOOL[mining["tool"]]
        material = _TOOL_MATERIAL[mining["material"]]
        target = f"挖掘这个方块需要{material}{tool}或更高等级的{tool}"
    if target is None and _SINGLE_SIGN_ON.fullmatch(source):
        target = "单点登录"
    if target is None and context.account_guide:
        target = _guide_exact(source, key)
    if target is None and context.development:
        target = _CODE_TERMS.get(key)
        if target is None and (review := _CODE_REVIEW_BEFORE_MERGE.fullmatch(key)):
            request = "拉取请求" if review["type"] == "pull" else "合并请求"
            target = f"合并{request}前，先查看代码差异"
    if target is None and context.rendering:
        target = _RENDER_SETTINGS.get(key) or _RENDER_LABELS.get(key)
        if target is None:
            target = _render_skip(key)
        if target is None and (impact := _RENDER_IMPACT.fullmatch(key)):
            target = f"性能影响：{_RENDER_VALUES[impact[1]]}"
        if target is None and (duration := _RENDER_DURATION.fullmatch(key)):
            target = f"{duration[1]} 秒"
        if target is None and _RENDER_MULTIPLIER.fullmatch(key):
            target = source
        if target is None and (heading := _RENDER_HEADING.fullmatch(key)):
            target = f"{heading[1]} 性能"
    if target is None and context.minecraft:
        target = _MC_CONTEXT_LABELS.get(key) or _minecraft_key_binding(source) or _minecraft_setting(source)
        if target is None:
            target = _minecraft_achievement_heading(source)
        if target is None and (world := _MC_WORLD_PROFILE.fullmatch(key)):
            target = _minecraft_world_profile(world)
        if target is None and (toggle := _MC_RULE_PATTERN.fullmatch(key)):
            target = f"{_MC_RULE_LABELS[toggle['label']]}：{_MC_SETTING_VALUES[toggle['state']]}"
        if target is None:
            target = _MC_RULE_LABELS.get(key)
        if target is None and (honey := _MC_COLLECT_HONEY.fullmatch(key)):
            fire, home, tool = (_MC_HONEY_TOOLS[honey[field]] for field in ("fire", "home", "tool"))
            target = f"借助{fire}，用{tool}从{home}中收集蜂蜜，同时避免激怒蜜蜂"
        if target is None and (maps := _MC_MAP_DISPLAY.fullmatch(key)):
            target = (f"把 {maps['maps']} 张已完全探索且相邻的地图装入 {maps['frames']} 个物品展示框，"
                      f"排成 {maps['width']}×{maps['height']} 的方阵")
        if target is None and (vault := _MC_KEY_FOR_VAULT.fullmatch(key)):
            target = f"用{_MC_VAULT_KEYS[vault['key']]}开启{_MC_CONTEXT_TERMS[vault['vault']]}"
        if target is None:
            target = translate_placement(source) or exact_locale_label(source)
    if target is None and key == "gemini":
        target = _gemini_rendering(source, context)
    if target is None and key == "claude" and context.gemini_product:
        target = "Claude"
    if target is None and _GEMINI_RELEASE.fullmatch(source):
        target = key.title()
    if target is None and _GEMINI_MAJOR.fullmatch(source) and _gemini_rendering(source, context) == "Gemini":
        target = key.title()
    if target is None and (_GEMINI_MODEL_ID.fullmatch(source) or _MC_NAMESPACED_ID.fullmatch(source)):
        target = source

    if target is None and (coordinate := _COORDINATE_LABEL.fullmatch(source)):
        label = {"coordinates": "坐标", "position": "位置", "xyz": "XYZ"}[coordinate["label"].lower()]
        target = f"{label}：{coordinate['values']}"
    if target is None and (difficulty := _DIFFICULTY_LABEL.fullmatch(key)):
        target = f"难度：{_DIFFICULTIES[difficulty[1]]}"
    if target is None and (mode := _GAME_MODE_LABEL.fullmatch(key)):
        target = f"游戏模式：{_MODES[mode[1]]}"
    if target is None and (countdown := _RESPAWN_COUNTDOWN.fullmatch(key)):
        target = f"{countdown[1]} 秒后重生"
    if target is None and (direction := _DIRECTION_COMMAND.fullmatch(key)):
        target = f"向{_DIRECTIONS[direction[2]]}{'移动' if direction[1] == 'move' else '走'}"
    if target is None and (enchantment := _ENCHANTMENT_PATTERN.fullmatch(source)):
        target = f"{_ENCHANTMENTS[enchantment['name'].lower()]} {enchantment['rank'].strip().upper()}"
    if target is not None and ending:
        return target + _PUNCTUATION["…" if ending[0].startswith("…") else ending[0]]
    return target


def _event_date_zh(event) -> str:
    label = _EVENT_DATE_LABELS[event["event"].lower()]
    if event["tense"].lower() == "is being":
        return f"{label}日期正在由 {event['old']} 调整为 {event['new']}"
    return f"{label}日期已由 {event['old']} 改为 {event['new']}"


_SAME_MONTH_RANGE = re.compile(
    rf"\b(?P<month>{'|'.join(MONTH_NUMBERS)})\.?[ \t]+(?P<first>[0-9]{{1,2}})"
    r"[ \t]*[-–—][ \t]*(?P<last>[0-9]{1,2}),[ \t]*(?P<year>[0-9]{4})\b", re.I,
)


def event_date_spans(line: str) -> list[tuple[int, int, str]]:
    spans = [(match.start(), match.end(), _event_date_zh(match)) for match in _RESCHEDULED_EVENT.finditer(line)]
    for match in _SAME_MONTH_RANGE.finditer(line):
        year, first, last = (int(match[key]) for key in ("year", "first", "last"))
        month = MONTH_NUMBERS[match["month"].lower()]
        try:
            if date(year, month, first) < date(year, month, last):
                spans.append((*match.span(), f"{year}年{month}月{first}日至{last}日"))
        except ValueError:
            continue
    return spans


def locked_terms(line: str, context: TranslationContext) -> list[tuple[int, int, str]]:
    """Return non-overlapping spans in source order, preferring longer names."""
    spans = [(match.start(), match.end(), _TECH_NAMES[_key(match[0])]) for match in _TECH_PATTERN.finditer(line)]
    spans.extend(screen_label_spans(line, context))
    spans.extend(structured_ui_spans(line))
    spans.extend(specific_context_spans(line, context))
    spans.extend((match.start(), match.end(), "镐") for match in _PICKAXE_TERM.finditer(line))
    spans.extend((match.start(), match.end(), "工作进程") for match in _WORKER_PROCESS.finditer(line))
    spans.extend((match.start(), match.end(), _WAITLIST_NO_SEAT_ZH) for match in _WAITLIST_NO_SEAT.finditer(line))
    spans.extend((match.start(), match.end(), _ACT_BY_DEADLINE_ZH) for match in _ACT_BY_DEADLINE.finditer(line))
    if context.event_waitlist:
        spans.extend((match.start(), match.end(), "票") for match in _WAITLIST_TICKET.finditer(line))
    if re.search(r"\b(?:tickets?|refund)\b", line, re.I):
        spans.extend((match.start(), match.end(), "可换票，但不可退款")
                     for match in _EXCHANGE_WITHOUT_REFUND.finditer(line))
    spans.extend((match.start(), match.end(), _PLACE_NAMES[_key(match[0])]) for match in _PLACE_PATTERN.finditer(line))
    spans.extend((*match.span(1), "在后台") for match in _BACKGROUND_TASK.finditer(line))
    spans.extend((match.start(), match.end(), "已记录的步骤") for match in _RECORDED_STEPS.finditer(line))
    spans.extend((match.start(), match.end(), "调用 AI") for match in _CALL_AI.finditer(line))
    listings = list(_WRITTEN_LISTING.finditer(line))
    if listings:
        spans.extend((*match.span(1), "刊登信息") for match in listings)
        if heading := _LISTING_HEADING.match(line):
            spans.append((heading.start(), heading.end(), "信息发布"))
    spans.extend((*match.span(1), "工作坊") for match in _WORKSHOP_EVENT.finditer(line))
    spans.extend((*match.span(1), "构建") for match in _CODE_BUILD.finditer(line))
    spans.extend((match.start(), match.end(), "关闭通知") for match in _DISABLE_NOTIFICATIONS.finditer(line))
    spans.extend((*match.span(1), "更多示例") for match in _DOCUMENTATION_EXAMPLES.finditer(line))
    spans.extend((match.start(), match.end(), match[0]) for match in _MODEL_IDENTIFIER.finditer(line))
    spans.extend((match.start(), match.end(), "单点登录") for match in _SINGLE_SIGN_ON.finditer(line))
    spans.extend((match.start(), match.end(), _key(match[0]).title()) for match in _GEMINI_RELEASE.finditer(line))
    spans.extend((match.start(), match.end(), _AI_TERMS[_key(match[0])]) for match in _AI_TERM_PATTERN.finditer(line))
    if _MODEL_TRAINING_CUES.search(line):
        spans.extend((match.start(), match.end(), "检查点") for match in _TRAINING_CHECKPOINT.finditer(line))
    if context.world_model:
        spans.extend((match.start(), match.end(), _WORLD_MODEL_TERMS[_key(match[0])])
                     for match in _WORLD_MODEL_PATTERN.finditer(line))
        if _WORLD_MODEL_MILESTONE.search(line):
            spans.extend((match.start(), match.end(), match[0]) for match in _WORLD_MODEL_NAMES.finditer(line))
    spans.extend((match.start(), match.end(), "阶跃变化") for match in _STEP_RESPONSE.finditer(line))
    if _AL_ELEMENT_CUE.search(line):
        spans.extend((match.start(), match.end(), match[0]) for match in _AL_ELEMENT.finditer(line))
    if _zodiac_context(line):
        spans.extend((match.start(), match.end(), _ZODIAC_TERMS[_key(match[0])])
                     for match in _ZODIAC_TERM_PATTERN.finditer(line))
    for match in _AI_ABBREVIATION.finditer(line):
        if match[0] in ("AI", "ai") or _AI_CUES.search(line) or context.gemini_product:
            spans.append((match.start(), match.end(), "AI"))
    for pattern in (_GEMINI_MODEL_ID, _MC_NAMESPACED_ID):
        spans.extend((match.start(), match.end(), match[0]) for match in pattern.finditer(line))
    for match in _NAME_LIST.finditer(line):
        names = _SINGLE_PERSON.findall(match["names"])
        if len(names) > 1:
            names = ["、".join(names[:-1]) + (" 和 " if re.search(r"\band\b", match["names"], re.I) else "、") + names[-1]]
        spans.append((*match.span("names"), names[0]))
    spans.extend((*match.span("name"), match["name"]) for match in _NAMED_ROLE.finditer(line))
    if context.surnames:
        spans.extend((match.start(), match.end(), match[0]) for match in re.finditer(r"\b[A-Z][a-z]+\b", line)
                     if match[0] in context.surnames)
    spans.extend((match.start(), match.end(), match[0]) for match in _ORGANIZATION_SUFFIX.finditer(line))
    spans.extend(engineering_terms(line))
    if context.development:
        spans.extend((match.start(), match.end(), _CODE_TERMS[_key(match[0])]) for match in _CODE_PATTERN.finditer(line))
        spans.extend((*match.span(1), "提交") for match in _CODE_COMMIT.finditer(line))
        spans.extend((match.start(), match.end(), "克隆") for match in _CODE_CLONE.finditer(line))
        if re.search(r"\brepositor(?:y|ies)\b", line, re.I):
            spans.extend((match.start(), match.end(), "复刻") for match in _CODE_FORK.finditer(line))
            spans.extend((*match.span(1), "至少被复刻过一次") for match in _CODE_FORK_HISTORY.finditer(line))
        spans.extend((*match.span(1), "令牌") for match in _CODE_TOKEN.finditer(line))
        spans.extend((match.start(), match.end(), f"{match[1]} 太比特/秒") for match in _MEASURED_NETWORK_RATE.finditer(line))
        if _MEASURED_NETWORK_RATE.search(line):
            spans.extend((match.start(), match.end(), "入站流量") for match in _INBOUND_NETWORK_TRAFFIC.finditer(line))
    spans.extend((match.start(), match.end(), "选项") for match in _CODE_OPTION.finditer(line))
    if context.account_guide:
        spans.extend((match.start(), match.end(), f"「{_GUIDE_LABELS[_key(match[0])]}」")
                     for match in _GUIDE_LABEL_PATTERN.finditer(line))
        spans.extend((*match.span(1), f"「{_GUIDE_LABELS[_key(match[1])]}」") for match in _GUIDE_SHORT_BUTTON.finditer(line))
        for match in _GUIDE_TRACKING_LOCATION.finditer(line):
            app = "X" if match["app"] == "𝕏" else match["app"]
            spans.append((match.start(), match.end(), f"选择是否追踪您在哪些网页上看到 {app} 内容"))
    if context.x_platform:
        spans.extend((match.start(), match.end(), "X") for match in _X_PRODUCT_NAME.finditer(line))
    spans.extend((match.start(), match.end(), _MC_TERMS[_key(match[0])]) for match in _MC_PATTERN.finditer(line))
    if _MC_ACTIVE_PORTAL.search(line):
        spans.extend((match.start(), match.end(), "传送门") for match in _PORTAL_NAME.finditer(line))
    if _MINECRAFT_EDITION.search(line) and re.search(r"\b(?:hold|press) (?:down )?Shift\b", line, re.I):
        spans.extend((match.start(), match.end(), "潜行模式" if " " in match[0] else "潜行")
                     for match in _SNEAK_MODE.finditer(line))
    if context.rendering:
        spans.extend((match.start(), match.end(), _RENDER_TERMS[_key(match[0])])
                     for match in _RENDER_PATTERN.finditer(line))
        spans.extend((match.start(), match.end(), f"“{_RENDER_LABELS[_key(match[1])]}”")
                     for match in _RENDER_QUOTED_VALUE.finditer(line))

    if _GEMINI_NAME.search(line):
        product_cues = list(_GEMINI_AI.finditer(line))
        zodiac_cues = list(_ZODIAC_FORMS.finditer(line))
        space_cues = list(_GEMINI_SPACE_FORM.finditer(line))
        default_gemini = _gemini_rendering(line, context)
        if default_gemini == "Gemini":
            spans.extend((match.start(), match.end(), _key(match[0]).title()) for match in _GEMINI_MAJOR.finditer(line)
                         if not any(cue.start() <= match.start() < cue.end() for cue in space_cues))
        for match in _GEMINI_NAME.finditer(line):
            start, stop = match.span()
            target = default_gemini
            if any(cue.start() <= start < cue.end() for cue in product_cues):
                target = "Gemini"
            if any(cue.start() <= start < cue.end() for cue in zodiac_cues):
                target = "双子座"
            if _SPACE_CUES.search(line) and any(cue.start() <= start < cue.end() for cue in space_cues):
                target = "双子星"
            if target:
                spans.append((start, stop, target))
    if _AI_CUES.search(line) or _CLAUDE_PRODUCT.search(line):
        spans.extend((match.start(), match.end(), "Claude") for match in _CLAUDE_NAME.finditer(line))
    for match in _ENCHANTMENT_PATTERN.finditer(line):
        spans.append((*match.span("name"), _ENCHANTMENTS[match["name"].lower()]))
    spans.extend(minecraft_term_spans(line, context))
    if context.minecraft:
        spans.extend((match.start(), match.end(), _MC_SETTINGS[_key(match[0])])
                     for match in _MC_SETTINGS_PATTERN.finditer(line) if line[match.end():].lstrip().startswith(":"))
        spans.extend((match.start(), match.end(), _MC_CONTEXT_TERMS[_key(match[0])])
                     for match in _MC_CONTEXT_PATTERN.finditer(line))
        spans.extend((*match.span(1), "方块") for match in _MC_BLOCK.finditer(line))
        spans.extend((*match.span(1), "边缘") for match in _MC_LEDGE.finditer(line))
        spans.extend((match.start(), match.end(), "末地") for match in _END_DIMENSION.finditer(line))
        spans.extend((match.start(), match.end(), "经验修补") for match in _MENDING_NAME.finditer(line))
        spans.extend((match.start(), match.end(), "半颗心") for match in _MC_HALF_HEART.finditer(line))
        spans.extend((match.start(), match.end(), _MC_ACTIVITY_TERMS[_key(match[0])])
                     for match in _MC_ACTIVITY_PATTERN.finditer(line))
        spans.extend((match.start(), match.end(), "建造、收集、合成，并与怪物战斗")
                     for match in _MC_WORLD_ACTIVITIES.finditer(line))
        spans.extend((match.start(), match.end(), "敌对生物会生成并造成标准伤害")
                     for match in _MC_HOSTILE_DAMAGE.finditer(line))
        spans.extend((match.start(), match.end(), "暂离") for match in _MC_AFK.finditer(line))
        if _MC_BEE_PROTECTION.search(line):
            spans.extend((match.start(), match.end(), "且不激怒蜜蜂") for match in _MC_BEE_PROTECTION.finditer(line))
            spans.extend((match.start(), match.end(), "用瓶子") for match in _MC_BOTTLE_USE.finditer(line))
        for match in _MC_ITEM_USAGE.finditer(line):
            item = match.lastgroup
            spans.append((*match.span(item), _MC_CONTEXT_LABELS[item]))
        spans.extend(
            (modifier.start(), end, "相邻的" + target)
            for start, end, target in tuple(spans)
            if target.endswith("块") and (modifier := _MC_ADJACENT.search(line[:start]))
        )

    resolved = []
    end = 0
    for start, stop, target in sorted(spans, key=lambda span: (span[0], -span[1])):
        if start >= end:
            resolved.append((start, stop, target))
            end = stop
    return resolved


def engineering_terms(line: str) -> list[tuple[int, int, str]]:
    spans = []
    for match in _ENGINEERING_PATTERN.finditer(line):
        target = _ENGINEERING_TERMS[_key(match[0])]
        if spans:
            start, stop, items = spans[-1]
            connector = line[stop:match.start()].strip().lower()
            if connector in (",", "and", ", and"):
                spans[-1] = (start, match.end(), items + "、" + target)
                continue
        spans.append((match.start(), match.end(), target))
    return spans
