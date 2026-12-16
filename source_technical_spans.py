"""Protect technical terms when the English supplies an unambiguous sense."""

import re


_AUDIO = re.compile(r"\b(?:transcrib\w+|audio|recording|speaker names?)\b", re.I)
_BIOLOGICAL = re.compile(r"\b(?:RNA|genes?|isoforms?)\b", re.I)
_TRANSCRIPT = re.compile(r"\btranscripts?\b", re.I)
_MATPLOTLIB_REFERENCE = re.compile(r"\b(?:pyplot\.[ \t]*subplots|Axes\.[ \t]*plot)\b")
_MATPLOTLIB = re.compile(rf"\bMatplotlib\b|{_MATPLOTLIB_REFERENCE.pattern}", re.I)
_PLOT_SHOW = re.compile(r"\bshow(?=\s+to\s+display\s+(?:the|a)\s+figure\b)", re.I)
_SCIKIT_LEARN = re.compile(r"\bsklearn(?:\.[A-Za-z_][A-Za-z_0-9]*|\.[ \t]+[a-z_][A-Za-z_0-9]*)+\b")
_DBSCAN = re.compile(r"\bDBSCAN\b", re.I)
_INPUT_DATA_HEADING = re.compile(r"(?m)^[ \t]*(?P<label>Input [Dd]ata)(?=[ \t]*(?::|\r?$)|[ \t]+[A-Z][a-z]+\b)")
_RUST_IMMUTABILITY = re.compile(
    r"\bhow and why Rust encourages you to (?:favor|prefer) immutability\b"
    r"(?P<opt_out> and why (?:sometimes you might|you might sometimes) want to opt out\b)?", re.I,
)
_OPENAI_NOTICE = re.compile(
    r"\bA[Il] can make mistakes\.[ \t]+OpenA[Il] Terms[ \t]*\|[ \t]*OpenA[Il] Privacy\b",
)
_TRANSFORMERS_FRAMEWORK = re.compile(
    r"\bTransformers(?= (?:acts as|is) (?:the|a) (?:model-definition framework|library for)\b)", re.I,
)
_TIMESTAMP_WITH_CORRECTIONS = re.compile(
    r"\bsend (?:corrections|a correction) with the (?P<source>episode|recording) timestamp(?=[.!?\r\n]|$)", re.I,
)
_UNCOMPRESSED_COPY = re.compile(r"\b(?:an? )?uncompressed cop(?:y|ies)\b", re.I)
_SOLO_TRACK = re.compile(r"\bsoloed tracks?\b", re.I)
_EXPORT_TRACK_POLICY = re.compile(
    r"\bmuted tracks are (?:excluded|omitted),? (?:while|but) soloed tracks are exported normally"
    r"(?=[.!?\r\n]|$)", re.I,
)
_AUDIO_WINDOW = re.compile(
    r"\brange (?:marked|defined|set) by (?:the|these) two (?:[A-Za-z]+ )?handles\.[ \t]+"
    r"(?P<clause>only the audio between them will be (?:included|exported), even if other tracks "
    r"(?:are|remain) visible on the timeline)(?=[.!?\r\n]|$)", re.I,
)
_SLEEPING_TAB = re.compile(
    r"\b(?P<label>this|the) (?:browser )?tab (?:was|has been) (?:put to sleep|suspended) to save memory(?=[.!?\r\n]|$)", re.I,
)
_LOSSY_COMPRESSION = re.compile(r"\bcompression (?:may|might) reduce quality(?=[.!?\r\n]|$)", re.I)
_TRANSACTION_STATE = re.compile(r"\b(?:commit(?:s|ted)?|roll(?:s|ed)? back|rollback)\b", re.I)
_DATABASE = re.compile(r"\b(?:database|server|connection|queries|query|SQL)\b", re.I)
_TRANSACTIONS = re.compile(r"\btransactions?(?P<status> status)?\b", re.I)
_TRAINING = re.compile(r"\b(?:gradient|checkpoint|training|model evaluation|unfreeze)\b", re.I)
_RETRIEVAL = re.compile(r"\b(?:retrieval|retrieved passages|answer generator)\b", re.I)
_REBUILD_INDEX_FOR_QUERY = re.compile(
    r"\brebuild the index with the new model before comparing new queries against it(?=[.!?\r\n]|$)", re.I,
)
_TECHNICAL_NAMES = {
    "validation split": "验证集", "training epoch": "训练轮次", "training epochs": "训练轮次",
    "answer accuracy": "答案准确率", "retrieval recall": "检索召回率", "tuning set": "调优集",
    "training set": "训练集", "validation set": "验证集",
}
_TRAINING_NAMES = re.compile(r"\b(?:validation split|training epochs?|tuning set)\b", re.I)
_RETRIEVAL_NAMES = re.compile(r"\b(?:answer accuracy|retrieval recall|tuning set)\b", re.I)
_MODEL_LAYER = re.compile(r"\b(?P<where>first|last) (?P<module>encoder|decoder) layer\b", re.I)
_TOKENIZATION = re.compile(r"\b(?:tokenizers?|tokenization)\b", re.I)
_SUBWORD = re.compile(r"\b(?:a token is not necessarily a word|tokens are not necessarily words)\b", re.I)
_SUBWORD_COUNT = re.compile(r"\b(?:several|multiple) tokens\b", re.I)
_PAD_SEQUENCE = re.compile(
    r"\bpad (?:the )?shorter sequences to (?:the length of )?the longest sequence in (?:the|each) batch\b", re.I,
)
_REQUEST_RETRY_CAP = re.compile(
    r"(?:\A|(?<=[.!?;\r\n]))[ \t]*(?P<clause>retry (?:the|a|this) request (?:at most|no more than|up to) "
    r"(?P<times>once|twice|[1-9][0-9]? times|(?:one|two|three|four|five) times)"
    r"(?P<delay>,? with a delay between (?:attempts|retries))?\b)", re.I,
)
_MALFORMED_REQUEST = re.compile(r"\b(?:do not|don't|never) retry (?:an? |the )?malformed requests?\b", re.I)
_RETRIES = {"once": "1", "twice": "2", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5"}
_PROGRAMMING = re.compile(r"\b(?:Python|index|method|function|parameter|argument|exception)\b", re.I)
_DOTTED_CALL = re.compile(
    r'\b(?P<object>[A-Za-z_][A-Za-z0-9_]*)\.[ \t]*'
    r'(?P<call>[A-Za-z_][A-Za-z0-9_]*\((?:[A-Za-z_0-9., +\-]*?)\))', re.ASCII,
)
_COMMON_COMPOUNDS = {
    "command palette": "命令面板",
    "infectious disease": "传染病", "infectious diseases": "传染病",
    "maternal health": "孕产妇健康", "resize window": "调整窗口大小",
    "basic toilets": "基本厕所设施",
    "resize the window": "调整窗口大小", "network and web servers": "网络服务器和 Web 服务器",
    "network and web-servers": "网络服务器和 Web 服务器",
    "map-style and iterable-style datasets": "映射式数据集和可迭代式数据集",
    "map-style datasets": "映射式数据集",
    "analysis of pdes": "偏微分方程分析",
    "partial differential equations": "偏微分方程",
    "ordinary differential equations": "常微分方程",
}
_NUMPY_TYPE_COMPARISON = re.compile(
    r"\bNumPy supports (?:a (?:much )?greater|a (?:much )?wider) variety of numerical (?:data )?types "
    r"than Python(?: does)?\b", re.I,
)
_NUMPY_TYPE_GUIDE = re.compile(
    r"\.\s+(?P<guide>This section shows which(?: types)? are available,? "
    r"and how to modify an array['’]s data[- ]type)\b", re.I,
)
_CONTEXT_LENGTH = re.compile(
    r"\bmaximum context (?:length|size)\s*:[ \t]*(?P<count>[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)[ \t]+tokens?\b", re.I,
)
_VISIBLE_ROWS_EXPORT = re.compile(
    r"\bthe export includes (?:only visible rows|visible rows only)[,;] (?:and )?hidden rows are excluded\b", re.I,
)
_COMPOUNDS = re.compile(r"\b(?:" + "|".join(_COMMON_COMPOUNDS) + r")\b", re.I)
_CROSS_COMMIT_COMPARISON = re.compile(
    r"\bacross\s+(?:[A-Za-z][A-Za-z0-9_.-]*\s+releases,\s*)?(?P<commits>individual commits)\b", re.I
)
_WRITABLE_LAYER = re.compile(r"\bone thin writable layer of its own\b", re.I)
_IMAGE_WRITABLE_LAYER = re.compile(
    r"\buses? (?:the )?image['’]s layers as they are and adds? (?:one|a) thin writable layer of its own\s+on top\b",
    re.I,
)
_ARRAY_CALLBACK_RESULT = re.compile(
    r"\b(?:the )?results of\s+calling (?:a|the) (?:provided|given) function on (?:every|each) element "
    r"in (?:the )?(?:calling|original|source) array\b", re.I,
)
_ELEVATED_APP_WARNING = re.compile(
    r"(?m)^[ \t]*(?P<label>show a warning for functionality issues when running alongside elevated (?:applications|apps))"
    r"(?=[.!?\r\n]|$)", re.I,
)
_IMAGE_CONTAINER = re.compile(r"\bcontainer\b[^.!?]{0,130}\bimage(?:'s)? layers?\b", re.I)
_KEY_REMAP = re.compile(
    r'(?:^|(?<=[.!?\r\n]))[ \t]*(?P<clause>example of a remapping:[ \t]+select '
    r'(?P<key>[A-Z0-9]) and send ["“](?P<chord>[A-Za-z0-9]+(?:\+[A-Za-z0-9]+){1,4})["”], '
    r'["“](?P=key)["”] would be your ["“]Select["”] and ["“](?P=chord)["”] would be your ["“]To send["”] command)'
    r'(?=[.!?\r\n]|$)', re.I,
)
_KEYBOARD_REMAP = re.compile(r"\b(?:remaps?|remapped|remapping)\b[^.!?\r\n]*\b(?:key|shortcut)s?\b", re.I)
_REMAP_CONTENT = re.compile(r"\b(?:the )?key, shortcut or text you want it to send\b", re.I)
_REMAP_FIELD = re.compile(r'["“](?P<field>select|to[ \t]+send)["”]', re.I)
_REMAP_FIELDS = {"select": "选择", "to send": "要发送"}
_REMAP_DESTINATIONS = {"keys": "按键", "shortcuts": "快捷键", "text": "文本", "text snippets": "文本片段"}
_REMAP_SCOPE = re.compile(
    r"\bremap (?P<source>keys|shortcuts) to (?P<other>other )?(?P<first>keys|shortcuts), "
    r"(?P<second>keys|shortcuts),? or (?P<last>text(?: snippets)?)"
    r"(?P<apps> for all or specific (?:applications|apps))?(?=[.!?\r\n\t]|$)", re.I,
)
_SHORTCUT = re.compile(r"\bshortcuts?\b(?!\s+(?:file|link|icon)\b)", re.I)
_KEY_TARGET = re.compile(
    r"(?m)^[ \t]*(?P<keys>(?P<source>Insert|Delete|Home|End|Page Up|Page Down) "
    r"(?:to[ \t]*|[→↦][ \t]*)(?P<target>IME[ \t]+(?:Non[- ]Convert|Convert|Kana)))"
    r"(?=[ \t]*[.!?\r\n]|$)", re.I,
)
_DRAGGED_TRANSPARENCY = re.compile(
    r"(?m)^[ \t]*(?P<label>mak[ \t]*e (?:the )?dragged window transparent)(?=[.!?\r\n]|$)", re.I,
)
_COMMAND_PALETTE = re.compile(r"\b(?:switch between open windows|PowerToys Command Palette)\b", re.I)
_WINDOW_WALKER = re.compile(r"\bWindow Walker\b")
_NUMPY_ARRAY_PAIRS = re.compile(
    r"\bNumPy (?:operations|calculations) are (?P<frequency>usually |typically )?"
    r"(?:done|performed|carried out)\s+on pairs of arrays\s+(?:on an? element-by-element basis|element[- ]wise)\b", re.I,
)
_PYTORCH_DATALOADER = re.compile(r"\b(?P<path>torch\.utils\.data\.DataLoader)(?P<class_name>[ \t]*class\b)?\b")
_DATASET_ITERABLE = re.compile(r"\b(?:a |an )?Python\s+iterable\s+over\s+(?:a|the) dataset\b", re.I)
_COSINE_VECTOR_COMPARISON = re.compile(
    r"\bcompare\s+(?P<embedding>embedding\s+)?vectors\s+(?:with|using)\s+cosine similarity\b"
    r"(?P<same_model>\s+only after confirming (?:they|both vectors) (?:came|come) from the same model\b)?", re.I,
)
_PYTORCH_FUNCTION = re.compile(r"\bcustom\s+Python\s+(?P<name>Function)\b")
_PYTORCH_AUTOGRAD = re.compile(r"\bsave_?for_backward\s*\(")
_METRIC_SEPARATION = re.compile(
    r"\breport (?P<first>answer accuracy|retrieval recall) separately from "
    r"(?P<second>answer accuracy|retrieval recall)\b", re.I,
)
_EVALUATION_ITEMS = {"documents": "文档", "passages": "段落", "samples": "样本", "examples": "示例"}
_HELD_OUT_PURPOSE = {"final testing": "最终测试", "final evaluation": "最终评估"}
_EXCLUDED_FROM_SET = re.compile(
    rf"\b(?:the )?(?P<items>{'|'.join(_EVALUATION_ITEMS)}) used for (?P<purpose>{'|'.join(_HELD_OUT_PURPOSE)}) "
    r"(?:must not|mustn't) (?:appear|be included) in the (?P<set>tuning set|training set|validation set)"
    r"(?=[.!?\r\n]|$)", re.I,
)
_ASTRONOMY = re.compile(r"\b(?:Gemini (?:star )?constellation|constellation Gemini)\b", re.I)
_GEMINI_ASSISTANT = re.compile(
    r"\bGemini(?=[ \t]*(?:(?:,|\()[ \t]*)?Google['’]s (?:AI assistant|AI model)\b)"
    r"|(?<=\bGoogle )Gemini\b", re.I,
)
_TIME_UNITS = {"second": "秒", "minute": "分钟", "hour": "小时", "day": "天"}
_TEMPERATURE_DELTA = re.compile(
    rf"(?:^|(?<=[.!?\r\n]))[ \t]*(?P<clause>temperature (?:change|difference)[:：][ \t]*"
    rf"(?P<delta>[+\-−][0-9]+(?:\.[0-9]+)?[ \t]*°[ \t]*[CF]) over "
    rf"(?P<count>[0-9]+(?:\.[0-9]+)?) (?P<unit>{'|'.join(_TIME_UNITS)})s?)(?=[.!?\r\n]|$)", re.I,
)
_TRANSLATION_SENSES = {
    "financial institution": "金融机构", "company name": "公司名", "product name": "产品名",
    "technical term": "技术术语",
}
_CONTEXT_DIRECTION = re.compile(
    rf"(?:^|(?<=[.!?\r\n]))[ \t]*(?P<clause>translate (?:it|the (?:word|term|phrase)) "
    rf"(?:using|based on) (?:the (?:surrounding words|context)|context)"
    rf"(?:, not as an? (?P<sense>{'|'.join(_TRANSLATION_SENSES)}))?)(?=[.!?\r\n]|$)", re.I,
)
_MOD_CARD = re.compile(
    r"\A[ \t]*(?P<title>[A-Za-z0-9][^\r\n]{1,94}?)[ \t]*\r?\n"
    r"[ \t]*(?i:version)[ \t]*:[ \t]*v?\d[\w.+-]*[ \t]*\r?\n"
    r"[ \t]*(?i:mod[ \t]*id)[ \t]*:[ \t]*[a-z][a-z0-9_]+\b",
)
_SHIP_NAME = re.compile(
    r"(?<![\w.])(?:H\.?M\.?S\.?|U\.?S\.?S\.?)\s+[A-Z][a-zA-Z0-9-]+(?:[ \t]+[A-Z][a-zA-Z0-9-]+){0,2}"
    r"(?=[ \t]*[,.;:!?\r\n]|[ \t]*$)", re.M,
)
_IDENTITY_TERMS = {"authenticator": "认证器", "authenticators": "认证器", "verifier": "核验方", "verifiers": "核验方"}
_IDENTITY_ROLE = re.compile(r"\b(?:authenticators?|verifiers?)\b", re.I)
_DIGITAL_IDENTITY = re.compile(r"\b(?:digital identit(?:y|ies)|credential service providers?|identity providers?|claimants?)\b", re.I)
_RESEARCH_DESIGNS = {"primary studies": "原始研究", "primary study": "原始研究", "meta-analyses": "荟萃分析",
                     "meta-analysis": "荟萃分析"}
_RESEARCH_DESIGN = re.compile(r"\b(?:primary stud(?:y|ies)|meta-analys[ei]s)\b", re.I)
_EVIDENCE_SYNTHESIS = re.compile(r"\b(?:meta-analys[ei]s|systematic reviews?|evidence synthesis)\b", re.I)
_PACKET_CAPTURE = re.compile(r"\b(?:packet capture|wireshark|tcpdump|packet dissector)\b", re.I)
_CAPTURING_INTERFACE = re.compile(r"\bCaptur(?:i|l)ng from[ \t]+(?P<interface>[A-Za-z][A-Za-z0-9_.-]{1,30})\b")
_NETWORK_INTERFACE = re.compile(r"(?:wlan|eth|enp|wlp|tun|tap)[A-Za-z0-9.-]*[0-9Oo][A-Za-z0-9.-]*\Z")
_THREAD_COUNT = re.compile(r"\b(?P<count>[0-9]+)[ \t]+thr(?=;[ \t]+[0-9]+[ \t]+running\b)")
_SIZE = r"[0-9]+(?:\.[0-9]+)?[ \t]+(?:[KMGT]i?B)"
_CAPACITY_USE = re.compile(
    rf"(?<![\w.])(?P<used>{_SIZE})[ \t]+\((?P<percent>[0-9]+(?:\.[0-9]+)?%)\)[ \t]+of[ \t]+(?P<total>{_SIZE})(?![\w/])"
)
_OBSERVABILITY_BOUNDARY = re.compile(
    r"\b(?:we )?cannot require that (?P<object>(?:such |those |these |the )?changes) "
    r"be observable (?:beyond|outside) (?:the scope of )?(?:a|one) single (?P<scope>response|request|transaction)\b", re.I,
)
_BOUNDARY_SCOPES = {"response": "响应", "request": "请求", "transaction": "事务"}
_RESEARCH_COUNTS = dict(zip(
    "two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(),
    range(2, 20),
))
_RESEARCH_OBJECTS = {"journals": "种期刊", "participants": "名参加者", "samples": "份样本", "trials": "项试验", "studies": "项研究"}
_RESEARCH_COUNT = re.compile(
    rf"\b(?P<count>{'|'.join(_RESEARCH_COUNTS)})[ \t]+(?P<object>{'|'.join(_RESEARCH_OBJECTS)})\b", re.I,
)
_HORSE_TEAM = re.compile(
    r"\b(?P<vehicle>coach|chaise|carriage) and (?P<count>two|four|six)"
    r"(?=[ \t]*(?:[.!?,;:]|\r?$)|[ \t]+to[ \t]+[a-z]+\b)", re.I | re.M,
)
_TEAM_SIZE = {"two": 2, "four": 4, "six": 6}


def technical_spans(source):
    spans = [(*match.span(), "双子座") for match in _ASTRONOMY.finditer(source)]
    spans.extend((*match.span(), match[0]) for match in _SHIP_NAME.finditer(source))
    if _DIGITAL_IDENTITY.search(source):
        spans.extend((*match.span(), _IDENTITY_TERMS[match[0].lower()]) for match in _IDENTITY_ROLE.finditer(source))
    if _EVIDENCE_SYNTHESIS.search(source):
        spans.extend((*match.span(), _RESEARCH_DESIGNS[match[0].lower()]) for match in _RESEARCH_DESIGN.finditer(source))
    spans.extend((*match.span(), f"正在从 {match['interface']} 抓包") for match in _CAPTURING_INTERFACE.finditer(source)
                 if _NETWORK_INTERFACE.fullmatch(match["interface"]) or _PACKET_CAPTURE.search(source))
    spans.extend((*match.span(), f"{match['count']} 个线程") for match in _THREAD_COUNT.finditer(source))
    spans.extend((*match.span(), f"{_TEAM_SIZE[match['count'].lower()]} 匹马拉的马车")
                 for match in _HORSE_TEAM.finditer(source))
    spans.extend((*match.span(), f"已用 {match['used']}（{match['percent']}），总量 {match['total']}")
                 for match in _CAPACITY_USE.finditer(source))
    for match in _OBSERVABILITY_BOUNDARY.finditer(source):
        scope = _BOUNDARY_SCOPES[match["scope"].lower()]
        what = "这些变化" if " " in match["object"] else "变化"
        spans.append((*match.span(), f"无法要求在单次{scope}的范围之外也能观察到{what}"))
    if _EVIDENCE_SYNTHESIS.search(source):
        spans.extend((*match.span(), f"{_RESEARCH_COUNTS[match['count'].lower()]} {_RESEARCH_OBJECTS[match['object'].lower()]}")
                     for match in _RESEARCH_COUNT.finditer(source))
    spans.extend((*match.span(), "Gemini") for match in _GEMINI_ASSISTANT.finditer(source))
    spans.extend((*match.span(), _COMMON_COMPOUNDS[match[0].lower()]) for match in _COMPOUNDS.finditer(source))
    for comparison in _NUMPY_TYPE_COMPARISON.finditer(source):
        spans.append((*comparison.span(), "NumPy 支持的数值类型比 Python 更丰富"))
        if guide := _NUMPY_TYPE_GUIDE.match(source, comparison.end()):
            spans.append((*guide.span("guide"), "本节介绍有哪些数值类型可用，并说明如何修改数组的数据类型"))
    spans.extend((*match.span(), "先用新模型重建索引，再用重建后的索引比对新查询")
                 for match in _REBUILD_INDEX_FOR_QUERY.finditer(source))
    spans.extend((*match.span(), f"最大上下文长度：{match['count']} 个词元") for match in _CONTEXT_LENGTH.finditer(source))
    spans.extend((*match.span(), "导出结果只包含可见行，隐藏行不会导出") for match in _VISIBLE_ROWS_EXPORT.finditer(source))
    spans.extend((*match.span(), "Transformers") for match in _TRANSFORMERS_FRAMEWORK.finditer(source))
    for match in _NUMPY_ARRAY_PAIRS.finditer(source):
        frequency = "通常" if match["frequency"] else ""
        spans.append((*match.span(), f"NumPy {frequency}对成对数组进行逐元素运算"))
    spans.extend((*match.span(), match["path"] + (" 类" if match["class_name"] else ""))
                 for match in _PYTORCH_DATALOADER.finditer(source))
    spans.extend((*match.span(), "一个可遍历数据集的 Python 可迭代对象") for match in _DATASET_ITERABLE.finditer(source))
    for match in _COSINE_VECTOR_COMPARISON.finditer(source):
        target = "嵌入向量" if match["embedding"] else "向量"
        wording = (f"只有确认这些{target}来自同一个模型后，才能用余弦相似度比较"
                   if match["same_model"] else f"用余弦相似度比较{target}")
        spans.append((*match.span(), wording))
    if _PYTORCH_AUTOGRAD.search(source) and re.search(r"\bsaved_tensors\b", source):
        spans.extend((*match.span("name"), match["name"]) for match in _PYTORCH_FUNCTION.finditer(source))
    if card := _MOD_CARD.match(source):
        spans.append((*card.span("title"), card["title"]))
        brand, separator, _ = card["title"].partition(":")
        if separator and re.fullmatch(r"[A-Za-z][A-Za-z0-9 .'-]{1,29}", brand):
            brand_literal = re.escape(brand)
            addon = re.compile(r"(?m)^[ \t]*(?P<label>" + brand_literal + r" add[- ]on)[ \t]*:(?P<body>[^\r\n]*)")
            engine = re.compile(rf"\b{brand_literal}\b(?=[ \t]+(?:mechanisms?|components?|tools?)\b)")
            for match in addon.finditer(source, card.end()):
                spans.append((*match.span("label"), brand + " 扩展"))
                spans.extend((*use.span(), brand) for use in engine.finditer(source, *match.span("body")))
    if _MATPLOTLIB.search(source):
        spans.extend((*match.span(), re.sub(r"[ \t]+", "", match[0]))
                     for match in _MATPLOTLIB_REFERENCE.finditer(source))
        spans.extend((*match.span(), "show") for match in _PLOT_SHOW.finditer(source))
    modules = list(_SCIKIT_LEARN.finditer(source))
    if modules:
        spans.extend((*match.span(), re.sub(r"[ \t]+", "", match[0])) for match in modules)
        spans.extend((*match.span(), "DBSCAN") for match in _DBSCAN.finditer(source))
        if _DBSCAN.search(source):
            spans.extend((*match.span("label"), "输入数据") for match in _INPUT_DATA_HEADING.finditer(source))
    for match in _RUST_IMMUTABILITY.finditer(source):
        opt_out = "，以及为何有时可以选择让变量可变" if match["opt_out"] else ""
        spans.append((*match.span(), "Rust 如何以及为何鼓励你优先采用不可变设计" + opt_out))
    spans.extend((*match.span(), "AI 可能出错。OpenAI 条款 | OpenAI 隐私")
                 for match in _OPENAI_NOTICE.finditer(source))
    if _COMMAND_PALETTE.search(source):
        spans.extend((*match.span(), "Window Walker") for match in _WINDOW_WALKER.finditer(source))
    spans.extend((*match.span("commits"), "不同提交") for match in _CROSS_COMMIT_COMPARISON.finditer(source))
    remap_content = list(_REMAP_CONTENT.finditer(source))
    if remap_content:
        spans.extend((*match.span(), "要发送的按键、快捷键或文本") for match in remap_content)
        spans.extend((*match.span(), f"「{_REMAP_FIELDS[' '.join(match['field'].lower().split())]}」")
                     for match in _REMAP_FIELD.finditer(source))
    if _KEYBOARD_REMAP.search(source):
        for match in _REMAP_SCOPE.finditer(source):
            mapped, first, second, last = (_REMAP_DESTINATIONS[match[item].lower()]
                                           for item in ("source", "first", "second", "last"))
            other = "其他" if match["other"] else ""
            apps = "，适用于所有或指定应用" if match["apps"] else ""
            spans.append((*match.span(), f"将{mapped}重映射为{other}{first}、{second}或{last}{apps}"))
        for match in _SHORTCUT.finditer(source):
            if not re.search(r"\b(?:desktop|file|folder)[ \t]+$", source[:match.start()], re.I):
                spans.append((*match.span(), "快捷键"))
    for match in _KEY_TARGET.finditer(source):
        key, target = (match[item].title() for item in ("source", "target"))
        spans.append((*match.span("keys"), f"{key} 键 → IME{target[3:]} 键"))
    spans.extend((*match.span("label"), "拖动窗口时使其透明") for match in _DRAGGED_TRANSPARENCY.finditer(source))
    spans.extend((*match.span("label"), "与以管理员权限运行的应用同时使用时，提示可能存在的功能问题")
                 for match in _ELEVATED_APP_WARNING.finditer(source))
    if _PROGRAMMING.search(source):
        spans.extend((*match.span(), f"{match['object']}.{match['call']}") for match in _DOTTED_CALL.finditer(source))
    spans.extend((*match.span(), "对原数组的每个元素调用指定函数所得到的结果")
                 for match in _ARRAY_CALLBACK_RESULT.finditer(source))
    if _IMAGE_CONTAINER.search(source):
        spans.extend((*match.span(), "原样使用镜像中的各层，并在最上面添加一层容器专属的薄可写层")
                     for match in _IMAGE_WRITABLE_LAYER.finditer(source))
        spans.extend((*match.span(), "一层容器自己的薄可写层") for match in _WRITABLE_LAYER.finditer(source))
    for match in _KEY_REMAP.finditer(source):
        spans.append((*match.span("clause"), f"重映射示例：选择 {match['key']}、发送 {match['chord']} 时，"
                     f"「选择」填 {match['key']}，「要发送」填 {match['chord']}"))
    if _AUDIO.search(source) and not _BIOLOGICAL.search(source):
        spans.extend((*match.span(), "转写文本") for match in _TRANSCRIPT.finditer(source))
        spans.extend((*match.span(), "处于独奏状态的音轨") for match in _SOLO_TRACK.finditer(source))
        spans.extend((*match.span(), "静音的音轨不会导出，处于独奏状态的音轨则正常导出")
                     for match in _EXPORT_TRACK_POLICY.finditer(source))
        spans.extend((*match.span("clause"), "即使时间轴上还有其他音轨，也只会导出两个手柄之间的音频")
                     for match in _AUDIO_WINDOW.finditer(source))
        for match in _TIMESTAMP_WITH_CORRECTIONS.finditer(source):
            recording = "节目" if match["source"].lower() == "episode" else "录音"
            spans.append((*match.span(), f"发送更正内容时，请附上{recording}的时间戳"))
    spans.extend((*match.span(), "未压缩的副本") for match in _UNCOMPRESSED_COPY.finditer(source))
    spans.extend((*match.span(), "该标签页已进入休眠以节省内存") for match in _SLEEPING_TAB.finditer(source))
    spans.extend((*match.span(), "压缩可能会降低质量") for match in _LOSSY_COMPRESSION.finditer(source))
    if _TRANSACTION_STATE.search(source) and _DATABASE.search(source):
        spans.extend((*match.span(), "事务状态" if match["status"] else "事务")
                     for match in _TRANSACTIONS.finditer(source))
    if _TRAINING.search(source):
        spans.extend((*match.span(), _TECHNICAL_NAMES[match[0].lower()]) for match in _TRAINING_NAMES.finditer(source))
        for match in _MODEL_LAYER.finditer(source):
            layer = "第一层" if match["where"].lower() == "first" else "最后一层"
            module = "编码器" if match["module"].lower() == "encoder" else "解码器"
            spans.append((*match.span(), f"{module}的{layer}"))
    if _TOKENIZATION.search(source):
        spans.extend((*match.span(), "词元不一定等同于单词") for match in _SUBWORD.finditer(source))
        if _SUBWORD.search(source):
            spans.extend((*match.span(), "多个词元") for match in _SUBWORD_COUNT.finditer(source))
    for match in _PAD_SEQUENCE.finditer(source):
        batch = "每批" if match[0].lower().endswith("each batch") else "该批次"
        spans.append((*match.span(), f"将较短序列补齐到{batch}中最长序列的长度"))
    for match in _REQUEST_RETRY_CAP.finditer(source):
        number = match["times"].lower().split()[0]
        count = _RETRIES.get(number, number)
        delay = "，每次重试之间留出间隔" if match["delay"] else ""
        spans.append((*match.span("clause"), f"最多重试该请求 {count} 次{delay}"))
    spans.extend((*match.span(), "请勿重试格式错误的请求") for match in _MALFORMED_REQUEST.finditer(source))
    if _RETRIEVAL.search(source):
        spans.extend((*match.span(), _TECHNICAL_NAMES[match[0].lower()]) for match in _RETRIEVAL_NAMES.finditer(source))
        for match in _METRIC_SEPARATION.finditer(source):
            first, second = (_TECHNICAL_NAMES[match[field].lower()] for field in ("first", "second"))
            if first != second:
                spans.append((*match.span(), f"将{first}与{second}分开报告"))
    for match in _EXCLUDED_FROM_SET.finditer(source):
        items = _EVALUATION_ITEMS[match["items"].lower()]
        purpose = _HELD_OUT_PURPOSE[match["purpose"].lower()]
        split = _TECHNICAL_NAMES[match["set"].lower()]
        spans.append((*match.span(), f"用于{purpose}的{items}不得出现在{split}中"))
    for match in _TEMPERATURE_DELTA.finditer(source):
        unit = _TIME_UNITS[match["unit"].lower()]
        noun = "温差" if match["clause"].lower().startswith("temperature difference") else "温度变化"
        spans.append((*match.span("clause"), f"{match['count']} {unit}内的{noun}：{match['delta']}"))
    for match in _CONTEXT_DIRECTION.finditer(source):
        suffix = f"，不要译成{_TRANSLATION_SENSES[match['sense'].lower()]}" if match["sense"] else ""
        spans.append((*match.span("clause"), "请结合上下文翻译" + suffix))
    return spans
