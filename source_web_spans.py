"""Disambiguate terms only when the surrounding screen supplies their meaning."""

import re
from screen_symbols import scaled_usd_value


_SEARCH = re.compile(r"\b(?:search results?|filters?|filtered|search query|refine your search)\b", re.I)
_NO_MATCH = re.compile(r"(?m)(^|(?<=[.!?])[ \t]+)No (?P<kind>articles|documents|items|products|results) match\b", re.I)
_YEAR_FILTER_MATCH = re.compile(
    r"(?m)(^|(?<=[.!?])[ \t]+)No (?P<kind>articles|documents|items|products|results) match "
    r"(?P<topic>[^.!?\r\n]+?) in (?P<year>[12][0-9]{3})(?=\.[ \t\r\n]+(?:try )?(?:removing|clearing|changing|resetting|remove|clear|change|reset) the year filter\b)",
    re.I,
)
_IN_STOCK = re.compile(r"\bin[- ]stock filters?\b", re.I)
_VERIFIED_PURCHASE = re.compile(r"\bverified purchases?\b", re.I)
_TRIP_TIME = re.compile(
    r"\b(?P<amount>\d+(?:\.\d+)?|one|two|three|four|five|six|ten|fifteen|twenty|thirty|forty|sixty) "
    r"(?P<unit>minutes?|hours?|days?) (?P<relation>earlier|later) than usual\b", re.I,
)
_TIME_UNIT = {"minute": "分钟", "hour": "小时", "day": "天"}
_SPELLED_AMOUNTS = dict(zip("one two three four five six seven eight nine ten fifteen twenty thirty forty sixty".split(),
                           (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 15, 20, 30, 40, 60)))
_VENUES = {"market": "市场", "store": "商店", "library": "图书馆", "office": "办公室", "train": "列车", "bus": "公交车"}
_SCHEDULE_ACTIONS = {"opens": "开放", "closes": "关闭", "departs": "发车", "arrives": "到达"}
_CLOCK_CHANGE = re.compile(
    rf"\b(?:the )?(?P<venue>{'|'.join(_VENUES)}) (?P<action>{'|'.join(_SCHEDULE_ACTIONS)}) "
    rf"at (?P<clock>(?:1[0-2]|[1-9]):[0-5][0-9]) (?P<period>am|pm), {_TRIP_TIME.pattern}"
    r"(?=[ \t]*(?:[.!?;\r\n]|$))", re.I,
)
_NEWSLETTER = re.compile(r"\b(?P<name>[A-Z][A-Za-z'-]+) (?:Weekly|Daily|Digest|Newsletter)(?=[ \t]+(?:email|newsletter)\b)")
_ACCOUNT = re.compile(r"\b(?P<name>[A-Z][A-Za-z'-]+)(?=[ \t]+account\b)")
_TRANSFER_CONTEXT = re.compile(r"\b(?:notifications?|transfer queue|uploads?|downloads?|files?)\b", re.I)
_TRANSFER_BANKING = re.compile(r"\b(?:bank|banking|currency|funds|money|payments?|finance|wire|remittance)\b", re.I)
_TRANSFER_FAILURE = re.compile(r"\btransfer failures?\b", re.I)
_TRANSFER_SUCCESS = re.compile(r"\bsuccessful transfers?\b", re.I)
_REMOVABLE_STORAGE = re.compile(r"\b(?:removable drive|flash drive|USB (?:device|stick|drive))\b", re.I)
_ERASE_DRIVE = re.compile(r"\b(?P<negative>do not |don't |never )?erase (?:the|this|your) (?:removable )?drive\b", re.I)
_FILE_ARCHIVE = re.compile(r"\barchives?\b", re.I)
_DOWNLOAD = re.compile(r"\b(?:download|downloaded|downloads)\b", re.I)
_STUDY_GROUP = re.compile(r"\bstudy groups?\b", re.I)
_LIBRARY = re.compile(r"\b(?:library|classroom|school|university|reservations?|reading room)\b", re.I)
_LIBRARY_CARD = re.compile(r"\blibrary card\b", re.I)
_LIBRARY_HOLD = re.compile(r"\b(?:place|places|placing) a hold\b", re.I)
_RAG_PASSAGES = re.compile(r"\b(?:retrieval|retrieved passages)\b", re.I)
_QUERY_CONTEXT = re.compile(r"\b(?:question|query|prompt)\b", re.I)
_RELEVANCE = re.compile(r"\bincomplete or irrelevant\b(?![ \t]+to\b)", re.I)
_LIMITED_DEVICE_USE = re.compile(
    r"\b(?P<action>can (?:use|access) (?:your|the) (?:microphone|camera|location))[ \t]+"
    r"(?P<condition>while [^.!?;\r\n]+?), but not (?P<prohibition>while)\b", re.I,
)
_NO_RENEWAL_PAYMENT = re.compile(
    r"(keep (?:reading|watching|listening) until (?:that|the expiration) date), and "
    r"(no further (?:payments?|charges?) will be (?:taken|collected))(?=[.!?]|$)", re.I,
)
_NO_FURTHER_CHARGES = re.compile(r"\bno further (?:payments?|charges?) will be (?:taken|collected)\b", re.I)
_DELIVERY_WINDOW = re.compile(
    r"\bwithin (?P<days>[1-9][0-9]{0,2}) (?P<business>(?:working|business) )?days? of delivery\b", re.I,
)
_RETURN_POLICY = re.compile(
    rf"(?:^|(?<=[.!?\r\n])[ \t]*)Free returns? (?:are|is) available {_DELIVERY_WINDOW.pattern}, "
    r"(?:provided|if) the (?:item|product) is (?P<condition>unused|unopened|undamaged)(?=[.!?]|$)", re.I,
)
_RETURN_CONDITIONS = {"unused": "未使用", "unopened": "未开封", "undamaged": "完好无损"}
_RATE_PERIODS = {"second": "秒", "minute": "分钟", "hour": "小时", "day": "天"}
_RATE_OBJECTS = {"requests": "个请求", "queries": "次查询", "calls": "次调用", "events": "个事件"}
_PROCESSING_LIMIT = re.compile(
    rf"\b(?P<can>can )?(?:process|handle) up to (?P<count>[0-9]+(?:,[0-9]{{3}})*) (?P<objects>{'|'.join(_RATE_OBJECTS)}) "
    rf"per (?P<period>{'|'.join(_RATE_PERIODS)})\b", re.I,
)
_SEARCH_LITERAL = re.compile(
    r'''\b(?:search results for|search query)[ \t]+(?:"([^"\r\n]+)"|“([^”\r\n]+)”)''', re.I,
)
_BORROWED_ITEMS = re.compile(r"\bborrowed items\b", re.I)
_NEW_LOAN_ITEMS = re.compile(r"\bnew items\b(?= can(?:not|'t) be borrowed\b)", re.I)
_RENEWED_LOANS = re.compile(
    r"\bborrowed items can still be returned after (?:the|your) card expires, but new items "
    r"can(?:not|'t) be borrowed until (?:the|your) card is renewed(?=[.!?]|$)", re.I,
)
_BACKUP = re.compile(r"\b(?:backup|backups|backed up)\b", re.I)
_RETRY_BACKUP = re.compile(r"\b(?:can )?retry (?:the|a) skipped (?P<object>folder|file)(?P<later> later)?\b", re.I)
_BACKUP_FOLDERS = {"temporary": "临时", "documents": "文档", "pictures": "图片", "desktop": "桌面",
                   "downloads": "下载", "videos": "视频", "music": "音乐"}
_BACKUP_FOLDER = "|".join(_BACKUP_FOLDERS)
_BACKUP_CONTENTS = re.compile(
    rf"\bfiles in the (?P<excluded>{_BACKUP_FOLDER}) folder are excluded,\s+but "
    rf"everything in (?P<first>{_BACKUP_FOLDER})(?: and (?P<second>{_BACKUP_FOLDER}))? is included"
    r"(?=\s*(?:[.!?]|$))", re.I,
)
_BACKUP_COMPLETION = re.compile(
    r"\bthe (?P<object>folder|file) (?P<name>[a-z0-9_.-]{1,40}) was backed up at "
    r"(?P<time>(?:[01][0-9]|2[0-3]):[0-5][0-9])(?=[.!?]|$)", re.I,
)
_SKIPPED_BACKUP_TARGET = re.compile(
    r"\bthe (?P<name>[a-z0-9_.-]{1,40}) (?P<object>folder|file) was skipped because its destination was unavailable"
    r"(?=[.!?]|$)", re.I,
)
_YEARS_OF_EXPERIENCE = re.compile(
    r"\b(?:(?:combines?|brings?|draws? on|has|have|with) )?"
    r"(?P<bound>over|more than)[ \t\r\n]+(?P<count>[0-9]{1,3}) years?"
    r"(?= of (?:[A-Za-z]+['’]s )?experience\b)", re.I,
)
_AWAKE_ONLY = re.compile(
    r"\bthis setting is only available when (?:keeping (?:the|your) (?:PC|computer|device) awake|"
    r"(?:the|your) (?:PC|computer|device) (?:is|stays) awake)(?=[.!?\r\n]|$)", re.I,
)
_K8S_NUMERONYM = re.compile(
    r'\bK8s as\s+an abbreviation results from counting the eight letters between the ["“]K["”] and the ["“]s["”]',
    re.I,
)
_NAUTICAL_PILOT = re.compile(r"\bhelmsman or pilot\b", re.I)

_WEEKDAY = {day.lower(): f"周{marker}" for day, marker in zip(
    ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"), "一二三四五六日"
)}
_CLOCK = r"(?P<hour>1[0-2]|[1-9])(?::(?P<minute>[0-5][0-9]))? (?P<period>[ap]\.?m\.?)"
_POWERED_BACKUP_SCHEDULE = re.compile(
    rf"\b(?:your|the) backup is scheduled to run\s+every (?P<day>{'|'.join(_WEEKDAY)}) at\s+{_CLOCK}"
    r"\s+(?:only )?(?:while|when) (?:the|your) (?P<device>computer|device) is\s+"
    r"(?:connected to power|plugged in)(?=\s*(?:[.!?]|$))", re.I,
)
_ORDER_READY = re.compile(
    r"\b(?P<order>order|purchase) is ready for (?:in-store )?(?:pick[- ]?up|collection)\.[ \t\r\n]*$", re.I,
)
_IN_STORE_PICKUP = re.compile(r"\b(?:ready for (?:in-store )?(?:pick[- ]?up|collection)|collect your order)\b", re.I)
_COLLECTION_CODE = re.compile(r"\b(?:collection|pick[- ]?up) code\b", re.I)
_PICKUP_HOLD = re.compile(
    r"\b(?P<actor>we|the store) will (?:hold|keep) (?P<object>it|your order|your purchase) at the store "
    rf"until {_CLOCK}(?: on (?P<day>{'|'.join(_WEEKDAY)}))?(?=[.!?\r\n]|$)", re.I,
)
_LATE_CANCELLATION = re.compile(r"\blate cancell?ation (?P<kind>fees?|charges?|penalt(?:y|ies))\b", re.I)
_STOCK_ONLINE = re.compile(
    r"\b(?P<verb>is|are|remains?) (?:(?P<status>currently|still) )?in stock online\b", re.I,
)
_NEWS_UPDATE = re.compile(r"\b(?:news report|breaking news|updated at [0-9]{1,2}:[0-5][0-9]|more information becomes available)\b", re.I)
_DEVELOPING_STORY = re.compile(r"\b(?:this (?:news )?story is (?:still )?developing|this is a developing story)\b", re.I)
_WAITLIST_EVENTS = {"workshop": "工作坊", "seminar": "研讨会", "webinar": "网络研讨会",
                   "event": "活动", "class": "课程", "course": "课程", "tour": "参观活动"}
_WAITLIST_JOIN = re.compile(
    rf"\bif the (?P<event>{'|'.join(_WAITLIST_EVENTS)}) is full, (?:please )?join (?:the|a) "
    r"(?:waiting list|waitlist)(?=[.!?\r\n]|$)", re.I,
)
_WAITLIST = re.compile(r"\b(?:waiting list|waitlist)\b", re.I)
_WAITLIST_ACCEPTANCE = re.compile(
    r"\b(?:a|your) (?P<slot>place|seat|registration) is confirmed only after you (?:receive|get) "
    r"(?:an|the) acceptance email(?=[.!?\r\n]|$)", re.I,
)
_WAITLIST_VACANCY = re.compile(r"\bif (?:a|one) (?:place|seat|slot) (?:opens up|becomes available)\b", re.I)
_TRAVEL_MAP = re.compile(r"\b(?:map shows|cycle lanes?|cyclists?|transport plan)\b", re.I)
_CYCLE_ROUTE = re.compile(r"\bcycle routes?\b", re.I)
_VENUE_NAMES = {"museum": "博物馆", "library": "图书馆", "station": "车站", "gallery": "展览馆"}
_SIDES = {"east": "东", "west": "西", "north": "北", "south": "南"}
_MONTHS = {name: number for number, name in enumerate(
    "january february march april may june july august september october november december".split(), 1)}
_VENUE_CLOSURE = re.compile(
    rf"\bthe (?P<side>{'|'.join(_SIDES)}) entrance to the (?P<venue>{'|'.join(_VENUE_NAMES)}) "
    rf"is closed for (?P<work>repairs?|maintenance) until the end of (?P<month>{'|'.join(_MONTHS)})"
    r"(?=[.!?\r\n]|$)", re.I,
)
_VENUE_HALL = re.compile(rf"\b(?:the )?(?P<side>{'|'.join(_SIDES)}) hall\b", re.I)
_PHOTO_RIGHTS = re.compile(r"\b(?:photo|photograph|image) (?:is |was )?(?:shared|used|reproduced) with permission\b", re.I)
_ASK_PHOTOGRAPHER = re.compile(
    r"\b(?:please )?ask the photographer before using (?:it|the (?:photo|photograph|image)) in your (?:own )?project"
    r"(?=[.!?\r\n]|$)", re.I,
)
_OFFLINE_DOWNLOAD = re.compile(
    r"\bdownloaded(?: [A-Za-z]+){0,4} for offline (?:reading|viewing|listening|use|access)\b", re.I,
)
_OFFLINE_MONTH_END = re.compile(
    r"\b(?P<which>this|the) (?P<item>folder|file|document) is available offline until the end of the month"
    r"(?=[.!?\r\n]|$)", re.I,
)
_LINK_EXPIRES_AFTER_EMAIL = re.compile(
    rf"\b(?:this|the) (?P<kind>download|reset|invitation) link (?:expires|will expire) "
    rf"(?P<count>[0-9]{{1,3}}|{'|'.join(_SPELLED_AMOUNTS)}) (?P<unit>{'|'.join(_TIME_UNIT)})s? "
    r"after the (?:e-?mail|message) is sent(?=[.!?\r\n]|$)", re.I,
)
_BACKUP_ON_WAKE = re.compile(
    r"\bif the (?:computer|device) is asleep at that time, the backup (?:will )?starts? "
    r"the next time it wakes(?: up)?(?=[.!?\r\n]|$)", re.I,
)
_READ_ONLY_CATALOG = re.compile(r"\b(?:catalogue|catalog|account settings) is temporarily read[- ]only\b", re.I)
_ACCOUNT_DETAILS_TOMORROW = re.compile(
    r"\bchanges to account details will be available tomorrow(?=[.!?\r\n]|$)", re.I,
)
_FILE_SHARED_ROLE = re.compile(
    r"\b(?P<sender>(?-i:[A-Z][a-zA-Z]+)) shared (?P<item>a (?:file|folder|document)) with you as "
    r"an? (?P<role>viewer|editor|commenter)\b", re.I,
)
_DOWNLOAD_EDIT_PERMISSION = re.compile(
    r"\byou can download (?:the|these) files,\s+but only (?:an editor|editors) can "
    r"(?:change|edit|modify) them(?=\s*(?:[.!?]|$))", re.I,
)
_LOCATION_PERMISSION = re.compile(
    r"\byour browser will ask for (?:your )?permission before sharing your location with this (?:site|website)"
    r"(?=[.!?\r\n]|$)", re.I,
)
_APP_DEVICE_NAMES = {"this": "此设备", "that": "那台设备", "the": "该设备", "your": "你的设备"}
_APP_DOWNLOAD_ACCESS = re.compile(
    r"\b(?P<stored>downloaded (?:content|articles|videos|files|items)|downloads) (?:are available|remain available) only "
    rf"(?:while|as long as) (?:the|this) app (?:remains?|stays?|is still) installed on (?P<device>{'|'.join(_APP_DEVICE_NAMES)}) device"
    r"(?=[.!?\r\n]|$)", re.I,
)
_RETRY_AFTER_NOTICE = re.compile(
    r"\bif your payment fails, we will email you (?P<frequency>once|twice) before "
    r"(?:making another attempt|retrying(?: the payment)?) "
    rf"(?P<delay>[0-9]{{1,4}}|{'|'.join(_SPELLED_AMOUNTS)}) "
    rf"(?P<unit>{'|'.join(_TIME_UNIT)})s? later(?=[.!?\r\n]|$)", re.I,
)
_RECOVERY_FILES = re.compile(
    rf"\b(?P<actor>the (?:editor|app|application|program)|we) found (?P<count>[0-9]{{1,5}}|{'|'.join(_SPELLED_AMOUNTS)}) "
    r"recovery files? from (?:the previous|the last|your previous|your last) session(?=[.!?\r\n]|$)", re.I,
)
_RECOVERY_FOUND = {"editor": "编辑器", "app": "应用", "application": "应用", "program": "程序", "we": "我们"}
_UNSAVED_DOCUMENT = re.compile(
    r"\bthe (?P<actor>editor|app|application|program) found an unsaved version of (?P<which>this|the) document"
    r" from (?P<time>(?:[01]?[0-9]|2[0-3]):[0-5][0-9])(?=[.!?\r\n]|$)", re.I,
)
_RESTORE_UNTIL_SAVE = re.compile(
    r'\brestoring (?:it )?(?:does not|will not|won\x27t) overwrite the (?P<file>saved|original) file '
    r'until you (?:choose|select|click) ["“]?save["”]?(?=[.!?\r\n]|$)', re.I,
)
_SIGN_OUT_BEFOREHAND = re.compile(
    rf"\b(?P<verb>log out|sign out|log off) (?P<count>[0-9]{{1,3}}|{'|'.join(_SPELLED_AMOUNTS)}) "
    rf"(?P<unit>{'|'.join(_TIME_UNIT)})s? beforehand\b", re.I,
)
_RECOVERY_LIMIT = re.compile(
    r"\bthe recovered changes (?:cannot|can't) be (?:restored|recovered) from (?:that file|the recovery file)"
    r"(?=[.!?\r\n]|$)", re.I,
)
_RECOVERY_DISCARD = re.compile(
    rf"\bdiscarding (?P<discarded>it|the recovery file) (?:does not|doesn't) delete "
    rf"(?:the|your) original (?P<object>document|file), but {_RECOVERY_LIMIT.pattern}", re.I,
)
_NAMED_FILE_DESTINATION = re.compile(
    r"\b(?P<action>copy|move) (?:the )?(?P<object>folder|file) to "
    r'(?P<label>"[^"\r\n]{1,64}"|“[^”\r\n]{1,64}”|\x60[^\x60\r\n]{1,64}\x60|(?-i:[A-Z][A-Za-z0-9_-]{0,39}(?: [A-Z][A-Za-z0-9_-]{0,39}){0,2}))'
    r"(?=[.!?;,\r\n]|$)", re.I,
)
_PLUGGED_IN = re.compile(r"\bwhen (?P<device>the device|your device|the computer) is plugged in\b", re.I)
_BATTERY_CONTEXT = re.compile(r"\b(?:battery saver|battery saving mode|power saving mode)\b", re.I)
_BATTERY_SHUTOFF = re.compile(
    rf"\b(?P<subject>it|the mode|battery saver) (?:turns off|deactivates) automatically {_PLUGGED_IN.pattern}(?=[.!?\r\n]|$)", re.I,
)
_BATTERY_ANTECEDENT = re.compile(r"\b(?:battery saver|battery saving mode|power saving mode)\b[^.!?\r\n]*[.!?]\s*$", re.I)
_INDOOR_CONTACT_WARNING = re.compile(
    r"\bwhen (?:inside|indoors),\s+(?:do not|don['’]t) touch anything (?:that is\s+)?plugged into\s+"
    r"an electrical outlet,\s+plumbing,?\s+(?:and|or) corded (?:phones|telephones)(?=\s*(?:[.!?]|$))", re.I,
)
_RIGHT_CONTEXT = re.compile(
    r"(\b(?:has|have) (?:a|the) (?:human |legal )?right to [^.!?\r\n]+\.[ \t]+)"
    r"This holds true(?= (?:in|for|under|during|across)\b)", re.I,
)
_TRANSLATION_PRIVACY = re.compile(
    r"\b(?P<actor>[A-Z][A-Za-z0-9]+)\s+(?:does\s+not|doesn['’]t)\s+track\s+(?:what|which)\s+"
    r"(?:webpages|web\s+pages)\s+you\s+translate"
    r"(?=[.!?\r\n]|$)",
)
_LARGER_VIEW = re.compile(
    r"\bfor (?:a (?:larger|bigger)|an enlarged) view(?=, [^.!?\r\n]{0,125}\b(?:browser zoom|zoom in)\b)", re.I,
)
_ORIGINAL_SAVE_LOCATION = re.compile(
    r"\bthe (?P<object>document|file) (?P<tense>is|will be) saved "
    r"(?P<destination>under its (?:own |original |existing )?path and (?:file[ \t]*)?name)\b", re.I,
)
_OVERWRITE_SAME_NAME = re.compile(r"\boverwriting (?:any|the|a) files? of the same name\b", re.I)
_SAVE_MEDIA = {
    "local data medium": "本地存储介质", "local storage device": "本地存储设备", "local storage": "本地存储空间",
    "local drive": "本地驱动器", "local disk": "本地磁盘", "network drive": "网络驱动器", "internet": "互联网",
}
_SAVE_MEDIA_ITEM = re.compile(
    rf"(?:on )?(?:the |an? )?(?P<current>current )?(?P<medium>{'|'.join(_SAVE_MEDIA)})", re.I,
)
_SAVE_MEDIA_TAIL = re.compile(
    rf"\s+on\s+(?P<places>[^.!?;]+?)(?P<overwrite>,\s*{_OVERWRITE_SAME_NAME.pattern})?(?=\s*(?:[.!?]|$))",
    re.I,
)
_RESOURCE_LANGUAGES = {"english": "英语", "spanish": "西班牙语", "french": "法语", "german": "德语",
                       "chinese": "中文", "japanese": "日语", "portuguese": "葡萄牙语"}
_RESOURCE_CONTENT = {"information and resources": "信息和资源", "information": "信息", "resources": "资源",
                     "guidance": "指南", "instructions": "说明"}
_RESOURCE_PROVIDER_NAMES = {
    "national highway traffic safety administration": "美国国家公路交通安全管理局",
}
_RESOURCE_WORD_GAP = r"(?: +| *\r?\n *)"
_RESOURCE_LANGUAGES_PAIR = re.compile(
    rf"\b(?P<content>{'|'.join(_RESOURCE_CONTENT)}){_RESOURCE_WORD_GAP}"
    rf"(?P<languages>in both (?P<first>{'|'.join(_RESOURCE_LANGUAGES)})"
    rf"{_RESOURCE_WORD_GAP}and{_RESOURCE_WORD_GAP}(?P<second>{'|'.join(_RESOURCE_LANGUAGES)}))\b",
    re.I,
)
_RESOURCE_FRAGMENT_START = re.compile(r"(?:^|[.!?\n]) *\Z")
_RESOURCE_PROVIDER = re.compile(
    rf"{_RESOURCE_WORD_GAP}(?i:from){_RESOURCE_WORD_GAP}(?:(?i:the){_RESOURCE_WORD_GAP})?"
    rf"(?P<name>(?:[A-Z][A-Za-z'-]+{_RESOURCE_WORD_GAP}){{1,7}}"
    r"(?:Administration|Agency|Department|Institute|Library|Office|Service))(?= *(?:[.!?]|$))"
)
_ENERGY_PROVIDERS = {"industry": "业界", "government agencies": "政府机构"}
_ENERGY_TOPIC_COUNTS = {"hundreds": "数百", "thousands": "数千"}
_ENERGY_CROWDSOURCING = re.compile(
    r"(?:^|(?<=[.!?\r\n])[ \t]*)(?P<caption>(?P<linked>linked )?energy (?P<kind>information|data) "
    rf"(?:on|about) (?P<count>{'|'.join(_ENERGY_TOPIC_COUNTS)}) of topics{_RESOURCE_WORD_GAP}"
    rf"crowd-?sourced from (?P<first>{'|'.join(_ENERGY_PROVIDERS)})"
    rf"(?: and (?P<second>{'|'.join(_ENERGY_PROVIDERS)}))?)(?=[.!?\r\n]|$)", re.I,
)
_MAP_FEATURES = {"roads": "道路", "trails": "步道", "cafés": "咖啡馆", "cafes": "咖啡馆", "railway stations": "火车站"}
_MAP_FEATURE = "(?:" + "|".join(_MAP_FEATURES) + ")"
_COMMUNITY_MAP_DATA = re.compile(
    r"\b(?P<project>OpenStreetMap) is (?:built|created) by a community of (?P<makers>mappers|people like you)"
    rf"{_RESOURCE_WORD_GAP}(?:that|who) contribute and maintain{_RESOURCE_WORD_GAP}(?P<mapping>mapping )?data "
    rf"about (?P<features>{_MAP_FEATURE}(?:, {_MAP_FEATURE}){{0,7}})(?P<more>,? and much more)?, "
    r"(?:all over|around) the world(?=[.!?\r\n]|$)", re.I,
)
_WEB_QUALIFIERS = {
    "informed contributors": "了解情况的贡献者",
    "safe and readily available water": "安全且易于获取的水",
    "hygienic environment": "卫生的环境",
    "health infrastructure": "卫生基础设施",
}
_SANITATION_SCOPE = re.compile(r"\bsanitation is about more than just toilets\b", re.I)
_SANITATION_SUPPORT = re.compile(
    r"\bbehaviou?rs,\s+facilities,?\s+and\s+services\s+together\s+provide\s+the\s+"
    r"hygienic environment\s+(?:that\s+)?children\s+need\s+to\s+(?P<action>fight|prevent)\s+diseases?\s+"
    r"and\s+grow\s+up\s+healthy(?=[.!?\r\n]|$)", re.I,
)
_GLOBAL_PRODUCT_USERS = re.compile(
    r"\bwith millions of users worldwide, (?P<org>(?-i:[A-Z][A-Za-z0-9]+)) wants to ensure that\b", re.I,
)
_QUALIFIED_SUBJECT = re.compile(
    r"\b(?:" + "|".join(phrase.replace(" ", r"\s+") for phrase in _WEB_QUALIFIERS) + r")\b", re.I,
)
_SCHOOL_LEVELS = {"primary school": "小学", "elementary school": "小学", "secondary school": "中学"}
_ACTUAL_ENROLLMENT = re.compile(
    r"\b(?:in the (?P<part>early|mid|late)[ -](?P<decade>[12][0-9]{2}0)s,\s+)?"
    r"only\s+(?P<portion>half|[0-9]{1,3}(?:\.[0-9]+)?%)\s+of\s+(?:the\s+)?"
    r"(?P<learners>kids|children|students)\s+who\s+(?:should\s+have\s+been|were\s+supposed\s+to\s+be)\s+in\s+"
    r"(?P<school>(?:primary|elementary|secondary)\s+school)\s+were(?=\s*(?:[.!?]|\Z))", re.I,
)
_SCALED_DOLLAR_RANGE = re.compile(
    r"\b(?:between )?(?:US\$|USD)[ \t]*(?P<first>[0-9]+(?:\.[0-9]+)?)"
    r"(?:[ \t]*[–—][ \t]*| to )(?P<last>[0-9]+(?:\.[0-9]+)?) (?P<scale>million|billion)\b",
    re.I,
)
_HEAT_ILLNESS_TERMS = {"cramps": "热痉挛", "exhaustion": "热衰竭", "stroke": "热射病"}
_HEAT_RELATED_ILLNESS = re.compile(r"\bheat[ -]+related\s+illness(?:es)?\b", re.I)
_HEAT_ILLNESSES = re.compile(
    r"\bheat(?:[ -]+(?P<first>cramps|exhaustion)\s+(?P<join>and|or)\s+(?P<explicit>heat[ -]*)?(?P<second>stroke)"
    r"|[ -]*(?P<single>stroke)|[ -]+(?P<other>cramps|exhaustion))\b", re.I,
)
_HEAT_CONTEXT = re.compile(r"\bheat[ -]+related\s+illness(?:es)?\b[^.!?]*$", re.I)
_ADDITIONAL_DEATHS = re.compile(
    r"\b(?P<projection>climate change is expected to )?causes? (?P<approximate>(?:approximately|about|around) )?"
    r"(?P<count>[1-9][0-9]{0,2}(?:[ ,\u00a0][0-9]{3})+|[0-9]+) additional deaths per year\b", re.I,
)
_PROJECTION_FACTORS = {
    "malnutrition": "营养不良", "malaria": "疟疾", "diarrhoea": "腹泻", "diarrhea": "腹泻", "heat stress": "热应激",
}
_FACTOR = "(?:" + "|".join(_PROJECTION_FACTORS) + ")"
_CLIMATE_PROJECTION = re.compile(
    rf"\bbetween (?P<start>[0-9]{{4}}) and (?P<end>[0-9]{{4}}), "
    rf"(?P<estimate>{_ADDITIONAL_DEATHS.pattern}) from "
    rf"(?P<factors>{_FACTOR}(?:, {_FACTOR}){{0,4}}(?:,? and {_FACTOR})?) alone(?=[.!?\r\n]|$)", re.I,
)


def clarify_web_relations(text):
    text = _LIMITED_DEVICE_USE.sub(
        lambda match: f"{match['action']} {match['condition']}, but it is not allowed to "
                      f"{match['action'][4:]} {match['prohibition']}", text)
    text = _NO_RENEWAL_PAYMENT.sub(lambda match: f"{match[1]}. {match[2].capitalize()}", text)
    text = _RIGHT_CONTEXT.sub(r"\1This same right applies", text)
    if not _SEARCH.search(text):
        return text
    text = _YEAR_FILTER_MATCH.sub(lambda match: f"{match[1]}With the year filter set to {match['year']}, "
                                  f"the search found no {match['kind'].lower()} matching {match['topic']}", text)
    return _NO_MATCH.sub(lambda match: match[1] + f"The search found no {match['kind'].lower()} matching", text)


def _time_change(match):
    raw = match["amount"].lower()
    amount = _SPELLED_AMOUNTS.get(raw, raw)
    unit = _TIME_UNIT[match["unit"].lower().removesuffix("s")]
    direction = "晚" if match["relation"].lower() == "later" else "早"
    return f"比平时{direction} {amount} {unit}"


def _delivery_window(match):
    unit = "个工作日" if match["business"] else "天"
    return f"送达后 {match['days']} {unit}内"


def _order_hold(text):
    for match in _PICKUP_HOLD.finditer(text):
        ordered = match["object"].lower().removeprefix("your ")
        if ordered == "it":
            ready = _ORDER_READY.search(text[:match.start()])
            if ready is None:
                continue
            ordered = ready["order"].lower()
        when = _WEEKDAY[match["day"].lower()] if match["day"] else ""
        when += "上午" if match["period"].lower().startswith("a") else "下午"
        when += f" {match['hour']} 点"
        if match["minute"]:
            when += f" {match['minute']} 分"
        prefix = "我们会在门店" if match["actor"].lower() == "we" else "门店会"
        item = "订单" if ordered == "order" else "所购商品"
        yield (*match.span(), f"{prefix}为您保留{item}至{when}")


def _file_and_device_spans(text):
    for match in _NAMED_FILE_DESTINATION.finditer(text):
        action = "复制" if match["action"].lower() == "copy" else "移动"
        noun = "文件夹" if match["object"].lower() == "folder" else "文件"
        yield (*match.span(), f"将{noun}{action}到 {match['label']}")
    for match in _RECOVERY_FILES.finditer(text):
        actor = _RECOVERY_FOUND[match["actor"].lower().removeprefix("the ")]
        count = _SPELLED_AMOUNTS.get(match["count"].lower(), match["count"])
        yield (*match.span(), f"{actor}找到了上次会话的 {count} 个恢复文件")
    yield from ((*match.span(), "无法通过该恢复文件找回其中的更改") for match in _RECOVERY_LIMIT.finditer(text))
    for match in _RECOVERY_DISCARD.finditer(text):
        noun = "文档" if match["object"].lower() == "document" else "文件"
        discarded = "它" if match["discarded"].lower() == "it" else "恢复文件"
        yield (*match.span(), f"丢弃{discarded}不会删除原{noun}，但已恢复的更改将无法再从该文件中找回")
    if _BATTERY_CONTEXT.search(text):
        for match in _PLUGGED_IN.finditer(text):
            device = {"the device": "该设备", "your device": "您的设备", "the computer": "电脑"}[match["device"].lower()]
            yield (*match.span(), f"{device}接通电源时")
        for match in _BATTERY_SHUTOFF.finditer(text):
            if match["subject"].lower() != "battery saver" and not _BATTERY_ANTECEDENT.search(text[:match.start()]):
                continue
            device = {"the device": "设备", "your device": "您的设备", "the computer": "电脑"}[match["device"].lower()]
            yield (*match.span(), f"{device}接通电源时，节电模式会自动关闭")


def _availability_spans(text):
    for match in _STOCK_ONLINE.finditer(text):
        status = (match["status"] or "").lower()
        verb = (match["verb"] or "").lower()
        timing = {"currently": "目前", "still": "仍"}.get(status, "仍" if verb.startswith("remain") else "")
        yield (*match.span(), f"线上{timing}有货")
    if _NEWS_UPDATE.search(text):
        yield from ((*match.span(), "此事仍在发展中") for match in _DEVELOPING_STORY.finditer(text))
    for match in _WAITLIST_JOIN.finditer(text):
        yield (*match.span(), f"如果{_WAITLIST_EVENTS[match['event'].lower()]}名额已满，请加入候补名单")
    if _WAITLIST.search(text):
        yield from ((*match.span(), "如果有名额空出") for match in _WAITLIST_VACANCY.finditer(text))
        for match in _WAITLIST_ACCEPTANCE.finditer(text):
            slot = "报名" if match["slot"].lower() == "registration" else "名额"
            yield (*match.span(), f"只有收到录取邮件，{slot}才算确认")
    for match in _APP_DOWNLOAD_ACCESS.finditer(text):
        if match["stored"].lower() == "downloads" and not _OFFLINE_DOWNLOAD.search(
                text, max(0, match.start() - 200), match.start()):
            continue
        stored = {"articles": "文章", "videos": "视频", "files": "文件", "items": "项目"}.get(
            match["stored"].lower().split()[-1], "内容")
        device = _APP_DEVICE_NAMES[match["device"].lower()]
        yield (*match.span(), f"只有应用仍安装在{device}上，已下载的{stored}才可用")


def _original_save_spans(text):
    for original in _ORIGINAL_SAVE_LOCATION.finditer(text):
        tail = _SAVE_MEDIA_TAIL.match(text, original.end())
        if tail:
            raw = tail["places"]
            labels = [_SAVE_MEDIA_ITEM.fullmatch(" ".join(part.split()))
                      for part in re.split(r"\s*,\s*(?:or\s+)?|\s+or\s+", raw, flags=re.I)]
            if all(labels) and (len(labels) == 1 or re.search(r"\bor\b", raw, re.I)):
                places = [("当前" if label["current"] else "") + _SAVE_MEDIA[label["medium"].lower()] for label in labels]
                locations = "、".join(places[:-1]) + "或" + places[-1] if len(places) > 1 else places[0]
                noun = "文档" if original["object"].lower() == "document" else "文件"
                future = "将" if original["tense"].lower() == "will be" else ""
                overwrite = "，并覆盖同名文件" if tail["overwrite"] else ""
                yield (original.start(), tail.end(), f"该{noun}{future}按原路径和原名称保存到{locations}{overwrite}")
                continue
        yield (*original.span("destination"), "按原路径和原名称")
        remainder = re.match(r"[^.!?;]*", text[original.end():])
        for overwrite in _OVERWRITE_SAME_NAME.finditer(text, original.end(), original.end() + remainder.end()):
            yield (*overwrite.span(), "并覆盖同名文件")


def web_relation_spans(text):
    spans = [(*match.span(), "有货筛选条件") for match in _IN_STOCK.finditer(text)]
    spans.extend((*match.span(), "已验证的购买记录") for match in _VERIFIED_PURCHASE.finditer(text))
    spans.extend((*match.span(), "不会再扣费") for match in _NO_FURTHER_CHARGES.finditer(text))
    spans.extend((*match.span(), "此设置仅在电脑保持唤醒时可用") for match in _AWAKE_ONLY.finditer(text))
    spans.extend((*match.span(), "缩写 K8s 中的 8 表示 K 和 s 之间的八个字母")
                 for match in _K8S_NUMERONYM.finditer(text))
    spans.extend((*match.span(), "掌舵者或领航员") for match in _NAUTICAL_PILOT.finditer(text))
    spans.extend((*match.span(), "逾期取消罚款" if match["kind"].lower().startswith("penalt") else "逾期取消费")
                 for match in _LATE_CANCELLATION.finditer(text))
    spans.extend(_order_hold(text))
    if _IN_STORE_PICKUP.search(text):
        spans.extend((*match.span(), "取货码") for match in _COLLECTION_CODE.finditer(text))
    spans.extend(_file_and_device_spans(text))
    spans.extend(_availability_spans(text))
    for match in _OFFLINE_MONTH_END.finditer(text):
        item = {"folder": "文件夹", "file": "文件", "document": "文档"}[match["item"].lower()]
        spans.append((*match.span(), f"该{item}可离线访问至本月底"))
    for match in _LINK_EXPIRES_AFTER_EMAIL.finditer(text):
        link = {"download": "下载", "reset": "重置", "invitation": "邀请"}[match["kind"].lower()]
        count = _SPELLED_AMOUNTS.get(match["count"].lower(), match["count"])
        unit = _TIME_UNIT[match["unit"].lower()]
        spans.append((*match.span(), f"{link}链接将在邮件发出 {count} {unit}后失效"))
    spans.extend((*match.span(), "如果届时电脑处于睡眠状态，备份将在电脑下次唤醒时开始")
                 for match in _BACKUP_ON_WAKE.finditer(text))
    for match in _POWERED_BACKUP_SCHEDULE.finditer(text):
        day = _WEEKDAY[match["day"].lower()]
        period = "上午" if match["period"].lower().startswith("a") else "下午"
        clock = f"{match['hour']}:{match['minute']}" if match["minute"] else f"{match['hour']} 点"
        device = "电脑" if match["device"].lower() == "computer" else "设备"
        spans.append((*match.span(), f"备份计划每{day}{period} {clock} 运行，前提是{device}接通电源"))
    if _READ_ONLY_CATALOG.search(text):
        spans.extend((*match.span(), "明天起可以修改账户资料") for match in _ACCOUNT_DETAILS_TOMORROW.finditer(text))
    for match in _FILE_SHARED_ROLE.finditer(text):
        name = match["sender"]
        item = {"file": "一份文件", "folder": "一个文件夹", "document": "一份文档"}[match["item"].lower().split()[-1]]
        role = {"viewer": "查看", "editor": "编辑", "commenter": "评论"}[match["role"].lower()]
        spans.append((*match.span(), f"{name} 向你分享了{item}，并授予你{role}权限"))
    spans.extend((*match.span(), "你可以下载这些文件，但只有编辑者才能修改")
                 for match in _DOWNLOAD_EDIT_PERMISSION.finditer(text))
    spans.extend((*match.span(), "浏览器会在向此网站共享你的位置前征求你的许可")
                 for match in _LOCATION_PERMISSION.finditer(text))
    spans.extend((*match.span(), "在室内时，请勿触摸插在电源插座上的物品、管道或有线电话")
                 for match in _INDOOR_CONTACT_WARNING.finditer(text))
    for match in _UNSAVED_DOCUMENT.finditer(text):
        actor = _RECOVERY_FOUND[match["actor"].lower()]
        document = "此文档" if match["which"].lower() == "this" else "该文档"
        spans.append((*match.span(), f"{actor}找到了{document}在 {match['time']} 的未保存版本"))
    for match in _RESTORE_UNTIL_SAVE.finditer(text):
        file = "已保存的文件" if match["file"].lower() == "saved" else "原文件"
        spans.append((*match.span(), f"恢复操作不会覆盖{file}，除非你选择「保存」"))
    for match in _SIGN_OUT_BEFOREHAND.finditer(text):
        value = match["count"].lower()
        count = _SPELLED_AMOUNTS.get(value, value)
        unit = _TIME_UNIT[match["unit"].lower()]
        spans.append((*match.span(), f"提前 {count} {unit}退出登录"))
    spans.extend((*match.span(), f"{match['actor']} 不会追踪你翻译了哪些网页")
                 for match in _TRANSLATION_PRIVACY.finditer(text))
    spans.extend((*match.span(), "如需放大查看") for match in _LARGER_VIEW.finditer(text))
    spans.extend(_original_save_spans(text))
    for match in _RESOURCE_LANGUAGES_PAIR.finditer(text):
        first, second = (_RESOURCE_LANGUAGES[match[key].lower()] for key in ("first", "second"))
        # A standalone resource caption can make its provider the subject in Chinese.
        provider = _RESOURCE_PROVIDER.match(text, match.end()) if _RESOURCE_FRAGMENT_START.search(text, 0, match.start()) else None
        if provider and first != second:
            name = " ".join(provider["name"].split())
            name = _RESOURCE_PROVIDER_NAMES.get(name.lower(), name + " ")
            content = _RESOURCE_CONTENT[match["content"].lower()]
            spans.append((match.start(), provider.end(), f"{name}提供{first}和{second}的{content}"))
        else:
            spans.append((*match.span("languages"), f"{first}和{second}两种语言"))
    for match in _ENERGY_CROWDSOURCING.finditer(text):
        providers = "和".join(_ENERGY_PROVIDERS[match[part].lower()] for part in ("first", "second") if match[part])
        count = _ENERGY_TOPIC_COUNTS[match["count"].lower()]
        linked = "相互关联的" if match["linked"] else ""
        kind = "信息" if match["kind"].lower() == "information" else "数据"
        spans.append((*match.span("caption"), f"通过众包从{providers}征集的{linked}能源{kind}，涵盖{count}个主题"))
    for match in _COMMUNITY_MAP_DATA.finditer(text):
        makers = "地图绘制者社群" if match["makers"].lower() == "mappers" else "和你一样的社区成员"
        features = "、".join(_MAP_FEATURES[item.lower()] for item in match["features"].split(", "))
        more = "等" if match["more"] else ""
        data = "地图数据" if match["mapping"] else "数据"
        spans.append((*match.span(), f"{match['project']} 由{makers}共同创建，成员贡献并维护全球各地的{features}{more}相关{data}"))
    spans.extend((*match.span(), _WEB_QUALIFIERS[" ".join(match[0].lower().split())])
                 for match in _QUALIFIED_SUBJECT.finditer(text))
    spans.extend((*match.span(), "环境卫生涉及的远不止厕所") for match in _SANITATION_SCOPE.finditer(text))
    for match in _SANITATION_SUPPORT.finditer(text):
        action = "预防" if match["action"].lower() == "prevent" else "抵御"
        spans.append((*match.span(), f"行为、设施和服务共同为儿童提供{action}疾病和健康成长所需的卫生环境"))
    spans.extend((*match.span(), f"{match['org']} 在全球拥有数百万用户，希望确保")
                 for match in _GLOBAL_PRODUCT_USERS.finditer(text))
    for match in _ACTUAL_ENROLLMENT.finditer(text):
        school = _SCHOOL_LEVELS[" ".join(match["school"].lower().split())]
        portion = "一半" if match["portion"].lower() == "half" else match["portion"]
        learners = "学生" if match["learners"].lower() == "students" else "孩子"
        time = ""
        if match["decade"]:
            year = int(match["decade"])
            part = {"early": "初", "mid": "中期", "late": "末"}[match["part"].lower()]
            time = f"{year // 100 + 1} 世纪 {year % 100:02d} 年代{part}，"
        spans.append((*match.span(), f"{time}应上{school}的{learners}中，实际在读的只有{portion}"))
    for match in _SCALED_DOLLAR_RANGE.finditer(text):
        first, last = (scaled_usd_value(match[name], match["scale"]) for name in ("first", "last"))
        spans.append((*match.span(), f"{first}至 {last}美元"))
    spans.extend((*match.span(), "热相关疾病") for match in _HEAT_RELATED_ILLNESS.finditer(text))
    for match in _HEAT_ILLNESSES.finditer(text):
        first = _HEAT_ILLNESS_TERMS[(match["first"] or match["single"] or match["other"]).lower()]
        end = match.end()
        if match["second"] and (match["explicit"] or _HEAT_CONTEXT.search(text, 0, match.start())):
            conjunction = "或" if match["join"].lower() == "or" else "和"
            first += conjunction + _HEAT_ILLNESS_TERMS[match["second"].lower()]
        elif match["second"]:
            end = match.end("first")
        spans.append((match.start(), end, first))
    for match in _ADDITIONAL_DEATHS.finditer(text):
        count = int(re.sub(r"[^0-9]", "", match["count"]))
        approximate = "约 " if match["approximate"] else ""
        subject = "预计气候变化将" if match["projection"] else ""
        spans.append((*match.span(), f"{subject}每年增加{approximate}{count:,} 例死亡"))
    for match in _CLIMATE_PROJECTION.finditer(text):
        if not match["projection"]:
            continue
        factors = [_PROJECTION_FACTORS[key] for key in re.split(r",? and |, ", match["factors"].lower())]
        factors_text = "、".join(factors[:-1]) + "和" + factors[-1] if len(factors) > 1 else factors[0]
        count = int(re.sub(r"[^0-9]", "", match["count"]))
        approximate = "约 " if match["approximate"] else ""
        spans.append((*match.span(),
                      f"预计 {match['start']} 年至 {match['end']} 年间，气候变化仅通过{factors_text}这些因素，"
                      f"每年就会额外造成{approximate}{count:,} 例死亡"))
    if _TRAVEL_MAP.search(text):
        spans.extend((*match.span(), "自行车路线") for match in _CYCLE_ROUTE.finditer(text))
    for match in _VENUE_CLOSURE.finditer(text):
        side = _SIDES[match["side"].lower()]
        venue = _VENUE_NAMES[match["venue"].lower()]
        reason = "维护" if match["work"].lower() == "maintenance" else "维修"
        month = _MONTHS[match["month"].lower()]
        spans.append((*match.span(), f"{venue}{side}侧入口因{reason}关闭，直至 {month} 月底"))
    if re.search(r"\b(?:museum|gallery|station|library)\b", text, re.I):
        spans.extend((*match.span(), f"{_SIDES[match['side'].lower()]}厅") for match in _VENUE_HALL.finditer(text))
    if _PHOTO_RIGHTS.search(text):
        spans.extend((*match.span(), "在自己的项目中使用这张照片前，请征得摄影师同意")
                     for match in _ASK_PHOTOGRAPHER.finditer(text))
    for match in _RETRY_AFTER_NOTICE.finditer(text):
        frequency = "一" if match["frequency"].lower() == "once" else "两"
        delay = _SPELLED_AMOUNTS.get(match["delay"].lower(), match["delay"])
        unit = _TIME_UNIT[match["unit"].lower()]
        spans.append((*match.span(), f"若您的付款失败，我们会先发给您{frequency}封邮件，并在 {delay} {unit}后重试付款"))
    for match in _DELIVERY_WINDOW.finditer(text):
        spans.append((*match.span(), _delivery_window(match)))
    for match in _RETURN_POLICY.finditer(text):
        condition = _RETURN_CONDITIONS[match["condition"].lower()]
        spans.append((*match.span(), f"商品{_delivery_window(match)}，只要商品{condition}，即可免费退货"))
    for match in _PROCESSING_LIMIT.finditer(text):
        unit = _RATE_PERIODS[match["period"].lower()]
        noun = _RATE_OBJECTS[match["objects"].lower()]
        modal = "可" if match["can"] else ""
        spans.append((*match.span(), f"每{unit}最多{modal}处理 {match['count']} {noun}"))
    for match in _YEARS_OF_EXPERIENCE.finditer(text):
        if match["bound"].lower() == "more than" or match.start() < match.start("bound"):
            spans.append((match.start("bound"), match.end(), f"超过 {match['count']} 年"))
    for match in _SEARCH_LITERAL.finditer(text):
        group = match.lastindex
        spans.append((*match.span(group), match[group]))
    for match in _TRIP_TIME.finditer(text):
        spans.append((*match.span(), _time_change(match)))
    for match in _CLOCK_CHANGE.finditer(text):
        period = "上午" if match["period"].lower() == "am" else "下午"
        venue, action = _VENUES[match["venue"].lower()], _SCHEDULE_ACTIONS[match["action"].lower()]
        spans.append((*match.span(), f"{venue}于{period} {match['clock']} {action}，{_time_change(match)}"))

    accounts = {match["name"]: match for match in _ACCOUNT.finditer(text)}
    for title in _NEWSLETTER.finditer(text):
        account = accounts.get(title["name"])
        if account is not None:
            spans.extend((*match.span(), match[0]) for match in (title, account))

    failures = tuple(_TRANSFER_FAILURE.finditer(text))
    if failures and _TRANSFER_CONTEXT.search(text) and not _TRANSFER_BANKING.search(text):
        spans.extend((*match.span(), "传输失败") for match in failures)
        spans.extend((*match.span(), "成功的传输") for match in _TRANSFER_SUCCESS.finditer(text))
    if _REMOVABLE_STORAGE.search(text):
        spans.extend((*match.span(), ("请勿" if match["negative"] else "") + "擦除该驱动器")
                     for match in _ERASE_DRIVE.finditer(text))
    if re.search(r"\bchecksums?\b", text, re.I) and _DOWNLOAD.search(text):
        spans.extend((*match.span(), "压缩包") for match in _FILE_ARCHIVE.finditer(text))
    if _LIBRARY.search(text):
        spans.extend((*match.span(), "学习小组") for match in _STUDY_GROUP.finditer(text))
        spans.extend((*match.span(), "借阅证") for match in _LIBRARY_CARD.finditer(text))
        if _LIBRARY_CARD.search(text) or re.search(r"\b(?:borrow|book|catalog)\b", text, re.I):
            spans.extend((*match.span(), "办理图书预约") for match in _LIBRARY_HOLD.finditer(text))
        spans.extend((*match.span(), "借阅证到期后仍可归还已借物品，续期后才能借阅新的物品")
                     for match in _RENEWED_LOANS.finditer(text))
        spans.extend((*match.span(), "已借物品") for match in _BORROWED_ITEMS.finditer(text))
        spans.extend((*match.span(), "新的物品") for match in _NEW_LOAN_ITEMS.finditer(text))
    if _BACKUP.search(text):
        for match in _BACKUP_CONTENTS.finditer(text):
            excluded = _BACKUP_FOLDERS[match["excluded"].lower()]
            included = "和".join(f"「{_BACKUP_FOLDERS[folder.lower()]}」"
                                 for folder in (match["first"], match["second"]) if folder)
            spans.append((*match.span(), f"「{excluded}」文件夹中的文件不纳入备份，但{included}中的所有内容都会备份"))
        for match in _BACKUP_COMPLETION.finditer(text):
            noun = "文件夹" if match["object"].lower() == "folder" else "文件"
            spans.append((*match.span(), f"{match['name']} {noun}已于 {match['time']} 完成备份"))
        for match in _SKIPPED_BACKUP_TARGET.finditer(text):
            noun = "文件夹" if match["object"].lower() == "folder" else "文件"
            spans.append((*match.span(), f"{match['name']} {noun}因目标位置不可用而被跳过"))
        for match in _RETRY_BACKUP.finditer(text):
            noun = "文件夹" if match["object"].lower() == "folder" else "文件"
            later = "稍后" if match["later"] else ""
            optional = "可以" if match[0].lower().startswith("can ") else ""
            spans.append((*match.span(), f"{optional}{later}重新备份被跳过的{noun}"))
    if _RAG_PASSAGES.search(text) and _QUERY_CONTEXT.search(text):
        spans.extend((*match.span(), "不完整或与问题无关") for match in _RELEVANCE.finditer(text))
    return spans
