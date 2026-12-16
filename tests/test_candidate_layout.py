"""Exercise the screenshot layout path with a deterministic decoder."""

from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from candidate_layout import _entry_names, literal_spans, translate_layout
from model_fidelity import protected_spans
from offline_models import candidate_translation
from screen_terms import build_context, exact_translation, screen_label_spans, translate_structured_crop
from translate import english_paragraphs


class RecordingDecoder:
    def __init__(self, translations, corrupt_batch=None):
        self.translations = translations
        self.corrupt_batch = corrupt_batch
        self.calls = []

    def __call__(self, source, spans, *, instructions=()):
        self.calls.append((source, spans, instructions))
        if not instructions:
            output = self.translations.get(source, "")
        elif self.corrupt_batch is not None:
            output = self.corrupt_batch
        else:
            match = re.compile(r"^(【\d+】)(.*)$")
            records = [match.fullmatch(line) for line in source.splitlines()]
            output = "\n".join(record[1] + self.translations[record[2]] for record in records)
        return {"text": output, "finish": "stop" if output else "empty", "wall_ms": 5.0}


class CandidateLayoutTests(unittest.TestCase):
    def test_alert_query_preserves_expression_rows_and_rule_identifier(self):
        text = ('Enter alert rule name\nName\nHighLatencyByEndpoint\n'
                'Metrics browser > sum by (endpoint) (\nrate(http_request_duration_seconds_count[5m])\n)\n'
                'Run queries\tCancel')
        values = {value for _, _, value in literal_spans(text)}
        self.assertTrue({"HighLatencyByEndpoint", "sum by (endpoint) (",
                         "rate(http_request_duration_seconds_count[5m])"} <= values)
        self.assertFalse(literal_spans("Enter a name\nName\nHighLatencyByEndpoint"))

    def test_control_marks_stay_at_their_original_column(self):
        decode = RecordingDecoder({"Zone": "区域", "Guard": "防护", "Guard ☑": "防护 ☑", "Firewall": "防火墙"})
        source = "Zone\tFirewall\nGuard ☑\t☐"
        result = translate_layout(source, decode)
        self.assertEqual(result["text"], "区域\t防火墙\n防护 ☑\t☐")
        self.assertEqual(result["finish"], "stop")

    def test_process_and_packet_records_are_data_under_their_respective_headers(self):
        rows = [
            ("PID USER PRI NI VIRT RES SHR S CPU% MEM% TIME+ Command",
             "142 printer\t20 0 912M 6152 2984 S 1.1 0.2 0:00.81 /usr/bin/helper", "调度优先级"),
            ("No.\tTime\tSource\tDestination\tProtocol\tLength\tInfo",
             "1 0.500 192.0.2.1\t192.0.2.2\tTCP 48 [ACK] TSecr=17", "编号"),
        ]
        for header, data, expected in rows:
            with self.subTest(header=header):
                text = f"{header}\r\n{data}\r\n"
                result = translate_layout(text, RecordingDecoder({}))
                self.assertIn(expected, result["text"])
                self.assertIn(data, result["text"])
                self.assertNotIn(data, {value for _, _, value in literal_spans("Notes\n" + data)})

    def test_weather_and_device_states_require_nearby_context(self):
        alerts = build_context("Ice Storm Warning\tAvalanche Watch")
        self.assertEqual(exact_translation("Avalanche Watch", alerts), "雪崩预警")
        home = build_context("Home Assistant\nLast charge\nAway")
        self.assertEqual(exact_translation("Away", home), "离家")
        self.assertNotEqual(exact_translation("Away", build_context("Away")), "离家")

    def test_menu_labels_distinguish_resources_and_statistics(self):
        packs = build_context("Select Resource Packs\nOpen Pack Folder\tDone")
        self.assertEqual(exact_translation("Open Pack Folder", packs), "打开资源包文件夹")
        stats = build_context("Statistics\nDamage Absorbed\t0\nGeneral\tItems\tMobs")
        self.assertEqual(exact_translation("Mobs", stats), "生物")

    def test_command_block_editor_preserves_unprefixed_command_suggestions(self):
        source = "Set Console Command for Block\nConsole Command\nweather\nweather time teleport\t1\nDone\tCancel"
        spans = literal_spans(source)
        self.assertIn("weather time teleport\t1", [value for _, _, value in spans])
        decoder = RecordingDecoder({"Console Command": "控制台命令", "Done": "完成", "Cancel": "取消",
                                    "Set Console Command for Block": "设置命令方块指令"})
        result = translate_layout(source, decoder)
        self.assertIn("weather\nweather time teleport\t1", result["text"])
        self.assertNotIn("weather", [value for _, _, value in literal_spans("weather\nDone\tCancel")])

    def test_context_preserves_inventory_and_middle_click(self):
        medical = build_context("Patients\nPrescriptions\nInventory & Stock")
        self.assertEqual(exact_translation("Inventory & Stock", medical), "库存与存货")
        zones = build_context("FancyZones\nZone behavior")
        self.assertEqual(exact_translation("Use middle-click mouse button to toggle multiple zones spanning", zones),
                         "单击鼠标中键，切换跨多个区域的功能")

    def test_fancyzones_translates_controls_without_a_model_and_keeps_checkbox_states(self):
        source = ("Window behavior ^\nManage how windows behave when using FancyZones\n"
                  "☑ Hold Shift key to activate zones while dragging a window\n"
                  "☐ Move newly created windows to the current active monitor (Experimental)")
        decode = RecordingDecoder({})
        result = translate_layout(source, decode)
        self.assertEqual(result["text"], "窗口行为 ^\n管理 FancyZones 的窗口行为\n"
                         "☑ 拖动窗口时，按住 Shift 键激活区域\n"
                         "☐ 将新建窗口移到当前活动显示器（实验性）")
        self.assertFalse(decode.calls)
        self.assertIsNone(exact_translation("Window behavior", build_context("Window behavior\nWindow size")))
        context = build_context(source)
        self.assertEqual(exact_translation("Zones", context), "区域")
        self.assertNotIn("区域", [value for _, _, value in screen_label_spans(
            "Move windows between zones across all monitors", context)])

    def test_minecraft_barrel_and_a_measure_of_oil_are_distinct(self):
        game = "In Minecraft, place the tools in the barrel near the village."
        oil = "Each barrel of oil is delivered by truck."
        self.assertIn("木桶", [value for _, _, value in protected_spans(game)])
        self.assertNotIn("木桶", [value for _, _, value in protected_spans(oil)])

    def test_technical_relations_preserve_layer_position_and_callback_roles(self):
        container = ("The container uses the image's layers as they are and adds a thin writable layer of "
                     "its own on top.")
        callback = ("The new array contains the results of\ncalling a given function on each element "
                    "in the original array.")
        self.assertIn("原样使用镜像中的各层，并在最上面添加一层容器专属的薄可写层",
                      [value for _, _, value in protected_spans(container)])
        self.assertIn("对原数组的每个元素调用指定函数所得到的结果",
                      [value for _, _, value in protected_spans(callback)])

    def test_numeric_type_comparison_does_not_remove_python_support(self):
        source = ("NumPy supports a wider variety of numerical types than Python does. "
                  "This section shows which are available, and how to modify an array's data-type.")
        protected = [value for _, _, value in protected_spans(source)]
        self.assertIn("NumPy 支持的数值类型比 Python 更丰富", protected)
        self.assertIn("本节介绍有哪些数值类型可用，并说明如何修改数组的数据类型", protected)

    def test_remapping_keeps_the_same_quoted_field_names_as_the_controls(self):
        source = ('Choose an input under "Select", then configure the key, shortcut or text you want it to send '
                  '("To send").')
        protected = [value for _, _, value in protected_spans(source)]
        self.assertIn("「选择」", protected)
        self.assertIn("「要发送」", protected)
        self.assertNotIn("「要发送」", [value for _, _, value in protected_spans('The report calls this "To send".')])

    def test_minecraft_achievement_crop_keeps_dates_and_action_roles(self):
        source = ("Sticky Situation - 06/12/20\nSlide down a honey block to slow your fall.\n"
                  "Alternative Fuel - 03/22/20\nPower a furnace with a kelp block\n"
                  "Bee Our Guest - 12/15/19\nUse a Soul Campfire to collect Honey from a Bee Nest "
                  "using a Glass Bottle without disturbing the bees.")
        result = translate_structured_crop(source)
        self.assertIn(" - 06/12/20\n沿蜂蜜块滑下以减缓下落速度。", result)
        self.assertIn(" - 12/15/19\n借助灵魂营火，用玻璃瓶从蜂巢中收集蜂蜜，同时避免激怒蜜蜂。", result)
        self.assertIsNone(translate_structured_crop("Map Room - 06/12/20\nThe gallery opens next week."))

    def test_uptime_dashboard_keeps_each_percentage_and_service_state(self):
        source = ("Current Status: example.net\tUptime over the past 21 days. View historical uptime.\n"
                  "API Requests\tWebhooks\n21 days ago\t99.79% uptime\tToday\t98.4% uptime\n"
                  "Degraded performance\tMajor outage")
        decode = RecordingDecoder({})
        reply = translate_layout(source, decode)
        self.assertEqual(reply["finish"], "stop")
        self.assertEqual(reply["text"],
                         "当前状态：example.net\t过去 21 天的可用率。查看历史可用率。\n"
                         "API 请求\tWeb 钩子\n21 天前\t可用率 99.79%\t今天\t可用率 98.4%\n"
                         "性能下降\t大范围服务中断")
        self.assertFalse(decode.calls)
        context = build_context("Current Status: data is stale\nRead about events 21 days ago.")
        self.assertNotIn("uptime_dashboard", context.label_vocabularies)

    def test_workspace_activity_follows_each_app_row(self):
        source = ("Workspaces\tCreate Workspace\nSort by Last Launched\n"
                  "Editor\tLast launched: 2 days ago\nShell\tLast launch: 1 hour ago")
        decode = RecordingDecoder({"Editor": "编辑器", "Shell": "终端"})
        self.assertEqual(translate_layout(source, decode)["text"],
                         "工作区\t创建工作区\n排序方式：上次启动\n编辑器\t上次启动：2 天前\n终端\t上次启动：1 小时前")
        release = "Company news\nLast launch: 2 days ago"
        self.assertIsNone(exact_translation(release.splitlines()[1], build_context(release)))

    def test_inline_alignment_uses_only_verified_unique_cells(self):
        source = ("Workspaces\tCreate Workspace\nSort by Last Launched\n"
                  "Editor\tLast launched: 2 days ago\nShell\tLast launch: 1 hour ago")
        values = {"Editor": "编辑器", "Shell": "终端"}
        ordinary = RecordingDecoder(values)
        inline = RecordingDecoder(values)
        baseline = translate_layout(source, ordinary)
        result = translate_layout(source, inline, include_alignment=True)
        self.assertEqual(result.pop("aligned"), values)
        self.assertEqual(result, baseline)
        self.assertEqual(inline.calls, ordinary.calls)

    def test_partial_inline_layout_keeps_verified_cells_and_original_failed_cell(self):
        source = "Shadows\tDisabled\nBloom\tEnabled"
        decode = RecordingDecoder({"Shadows": "阴影"}, "【1】阴影")
        result = translate_layout(source, decode, include_alignment=True)
        self.assertEqual(result["finish"], "partial")
        self.assertEqual(result["text"], "阴影\t已禁用\nBloom\t已启用")
        self.assertEqual(result["aligned"], {"Shadows": "阴影"})
        self.assertEqual(result["verified_text"], "阴影\n已禁用\n已启用")
        self.assertEqual(result["verified_blocks"], [
            {"source": "Shadows", "text": "阴影"},
            {"source": "Disabled", "text": "已禁用"},
            {"source": "Enabled", "text": "已启用"},
        ])
        self.assertEqual((result["preserved_blocks"], result["failed_blocks"]), (0, 1))

    def test_partial_inline_layout_keeps_exact_labels_when_all_model_cells_fail(self):
        source = "Shadows\tDisabled\nBloom\tEnabled"
        result = translate_layout(source, RecordingDecoder({}, ""), include_alignment=True)
        self.assertEqual(result["finish"], "partial")
        self.assertEqual(result["text"], "Shadows\t已禁用\nBloom\t已启用")
        self.assertEqual(result["aligned"], {})
        self.assertEqual(result["verified_text"], "已禁用\n已启用")

    def test_bare_domain_boundary_keeps_adjacent_prose_and_filenames(self):
        source = "打开Claude.ai查看，also see Claude.ai.com and config.com.txt."
        values = [value for _, _, value in literal_spans(source)]
        self.assertEqual(values, ["打开", "Claude.ai", "查看", "Claude.ai.com", "config.com.txt"])

    def test_standalone_web_addresses_do_not_call_the_model(self):
        def unexpected_decode(*args, **kwargs):
            self.fail("Standalone web addresses require no translation")

        for source in ("Claude.ai", "claude.com", "https://Claude.ai/a?x=2", "Name@Claude.ai"):
            with self.subTest(source=source):
                result = candidate_translation(None, None, source, "fast", unexpected_decode)
                self.assertEqual((result["finish"], result["text"]), ("stop", source))

    def test_mixed_prose_translates_with_exact_ai_domain(self):
        source = "Open Claude.ai"

        def decode(port, key, text, limit, **options):
            output = "打开 claude.ai" if text == source else "打开" + text.split()[-1]
            return {"text": output, "finish": "stop", "wall_ms": 5.0}

        result = candidate_translation(None, None, source, "fast", decode)
        self.assertEqual((result["finish"], result["text"]), ("stop", "打开Claude.ai"))

    def test_monitor_table_uses_status_and_enabled_values_in_their_cells(self):
        source = ("Host\tPort Probe\tTimeout\tEnabled\n"
                  "127.0.0.1\t21\tTCP\tUP 12.5 ms\t- On\n127.0.0.2\t22\tSSH\tDown\tOff")
        decode = RecordingDecoder({})
        self.assertEqual(translate_layout(source, decode)["text"],
                         "主机\t端口\t探测方式\t超时\t启用\n"
                         "127.0.0.1\t21\tTCP\t正常 12.5 毫秒\t- 开启\n127.0.0.2\t22\tSSH\t故障\t关闭")
        self.assertFalse(decode.calls)
        context = build_context(source)
        self.assertIsNone(exact_translation("Down the street", context))
        self.assertIsNone(exact_translation("- On", build_context("Host\tPort\tName\nExample\t- On")))

    def test_monitor_duration_applies_to_the_time_filter(self):
        filters = "Trends Range 24h Service All services"
        context = build_context(filters + "\nAuto probe\nProbe now\nLast probe: just now")
        self.assertEqual(exact_translation(filters, context), "趋势　时间范围：24 小时　服务：所有服务")
        self.assertIsNone(exact_translation(filters, build_context("Unrelated article")))
        self.assertIsNone(exact_translation(filters.replace("All services", "database maintenance"), context))

    def test_monitor_legend_and_count_have_service_meanings(self):
        source = ("Auto probe\nBaseline Up Warn Down\nInterval 60 sec Apply Running every 60s\n"
                  "Probes: 19,408 · Alerts: 0 · Coverage 5.6h/1d · Updated 7:17:31 PM\nLast probe: just now Clear zoom")
        terms = {source[start:end]: value for start, end, value in protected_spans(source)}
        self.assertEqual(terms["Up Warn Down"], "正常 警告 故障")
        self.assertEqual(terms["Probes: 19,408"], "探测次数：19,408")
        self.assertEqual(terms["Last probe: just now"], "上次探测：刚刚")
        self.assertEqual(terms["Interval 60 sec Apply"], "间隔 60 秒　应用")
        self.assertEqual(terms["Coverage 5.6h/1d"], "覆盖 5.6 小时／1 天")
        self.assertEqual(terms["Updated 7:17:31 PM"], "更新于下午 7:17:31")
        self.assertEqual(terms["Clear zoom"], "清除缩放")
        directions = "Baseline Up Warn Down"
        self.assertFalse(protected_spans(directions))

    def test_settings_search_preserves_query_only_in_the_input_row(self):
        source = ("Settings\nSync filter\t× α\nS hortcut Guide\nActivation shortcut\tKeyboard Manager\n"
                  "Sync filter\tHelp\nShow all results")
        decode = RecordingDecoder({"Settings": "设置", "Sync filter": "同步筛选器", "Help": "帮助",
                                   "Show all results": "显示所有结果"})
        self.assertEqual(translate_layout(source, decode)["text"],
                         "设置\nSync filter\t× α\n快捷键指南\n激活快捷键\t键盘管理器\n"
                         "同步筛选器\t帮助\n显示所有结果")
        self.assertIsNone(build_context("Sync filter\t× α\nSettings").search_input)
        other = "Create desktop shortcut"
        self.assertFalse(screen_label_spans(other, build_context(source + "\n" + other)))

    def test_hosts_file_keeps_names_attached_to_valid_addresses(self):
        source = "Hosts File Editor\tNew entry\n127.0.0.1\trouter\n::1\tgateway"
        decode = RecordingDecoder({})
        self.assertEqual(translate_layout(source, decode)["text"],
                         "Hosts 文件编辑器\t新建条目\n127.0.0.1\trouter\n::1\tgateway")
        self.assertFalse(decode.calls)
        self.assertIsNone(exact_translation(":1\tgateway", build_context(source)))
        self.assertIsNone(exact_translation("127.0.0.1\trouter", build_context("Addresses\tDevices")))

    def test_hosts_status_and_monitor_service_names_stay_in_their_rows(self):
        decode = RecordingDecoder({})
        hosts = "Hosts File Editor\tNew entry\n127.0.0.1\tlocalhost\tOff\n::1\tlocalhost\tOn"
        self.assertEqual(translate_layout(hosts, decode)["text"],
                         "Hosts 文件编辑器\t新建条目\n127.0.0.1\tlocalhost\t关闭\n::1\tlocalhost\t开启")
        monitor = ("Name\tCategory\tHost\tPort\tProbe\tTimeout\tPath\tEnabled\n"
                   "FTP UP 0 ms\tapp\t127.0.0.1\t21\ttcp\t800 ms\t-\tOn\tTest Edit Delete")
        self.assertIn("FTP 正常 0 毫秒\t应用\t127.0.0.1\t21\ttcp\t800 毫秒\t-\t开启\t测试 编辑 删除",
                      translate_layout(monitor, decode)["text"])
        self.assertFalse(decode.calls)

    def test_powertoys_module_labels_and_launchers_keep_their_identity(self):
        modules = ("Modules\nShortcut Guide\nPeek\nKeyboard Manager\nCrop And Lock\nPeek\n"
                   "Activation shortcut\nCustomize the shortcut to activate this module")
        translated = translate_structured_crop(modules)
        self.assertEqual(translated.splitlines().count("Peek"), 2)
        self.assertIn("快捷键指南", translated)
        launchers = ("Quick access\nOpen Environment Variables\tOpen layout editor\tOpen Hosts File Editor\n"
                     "Open Registry Preview\tOpen editor")
        decode = RecordingDecoder({})
        self.assertEqual(translate_layout(launchers, decode)["text"],
                         "快速访问\n打开环境变量\t打开布局编辑器\t打开 Hosts 文件编辑器\n打开注册表预览\t打开编辑器")
        self.assertFalse(decode.calls)

    def test_minecraft_two_column_menu_keeps_all_labels(self):
        text = "Skin Customization...\tMusic & Sounds..\nVideo Settings..\tControls...\nLanguage...\tChat Settings...\nResource Packs...\tAccessibility Settings.."
        decode = RecordingDecoder({})
        result = translate_layout(text, decode)
        self.assertEqual(result["finish"], "stop")
        self.assertIn("皮肤自定义", result["text"])
        self.assertIn("无障碍设置", result["text"])
        self.assertFalse(decode.calls)

    def test_preserves_adjacent_states_and_windows_line_endings(self):
        decode = RecordingDecoder({"Shadows": "阴影", "Bloom": "泛光"})
        result = translate_layout("Shadows\tDisabled\r\nBloom\tEnabled", decode)
        self.assertEqual(result["text"], "阴影\t已禁用\r\n泛光\t已启用")
        self.assertEqual(result["wall_ms"], 5.0)
        self.assertEqual(len(decode.calls), 1)

    def test_checkbox_state_stays_with_each_label_and_out_of_decoder(self):
        decode = RecordingDecoder({"Restore panels": "恢复面板", "Open at startup": "启动时打开", "Dock": "停靠"})
        text = "☑ Restore panels\r\n☐ Open at startup\n☐ Dock\tEnabled"
        self.assertEqual(translate_layout(text, decode)["text"], "☑ 恢复面板\r\n☐ 启动时打开\n☐ 停靠\t已启用")
        self.assertTrue(all("☑" not in call[0] and "☐" not in call[0] for call in decode.calls))
        self.assertIsNone(translate_layout("```\n☐ Example\n```", decode))

    def test_image_editing_checkboxes_and_key_mapping_are_source_bound(self):
        decode = RecordingDecoder({})
        source = '☐ Use "Show all" by default\n☑ Use "Dot for dot" by default\nZoom & Resize Behavior'
        result = translate_layout(source, decode)
        self.assertEqual(result["text"], "☐ 默认启用“显示全部”\n☑ 默认启用“逐像素显示”\n缩放与调整大小")
        mapping = "Remap a key\tInsert toIME Non-Convert\nRemap a shortcut\tEnabled"
        result = translate_layout(mapping, decode)
        self.assertEqual(result["text"], "重映射按键\tInsert 键 → IME Non-Convert 键\n重映射快捷键\t已启用")
        self.assertFalse(decode.calls)

    def test_mixed_existing_text_and_urls_stay_in_their_cells(self):
        url = "https://example.com/a?q=7"
        path = '"C:\\Program Files\\dir\\test.txt"'
        decode = RecordingDecoder({f"Open {url}": f"打开 {url}", f"Load {path}": f"加载 {path}"})
        text = f"Open {url}\t已保存\nLoad {path}\t設定済み"
        result = translate_layout(text, decode)
        self.assertEqual(result["text"], f"打开 {url}\t已保存\n加载 {path}\t設定済み")
        self.assertEqual([value for _, _, value in decode.calls[0][1]], [url, path])
        self.assertEqual(len(decode.calls), 1)

    def test_only_tabs_outside_code_and_path_are_cells(self):
        decode = RecordingDecoder({})
        for text in ("Read `a\tb` before continuing.", 'Open "C:\\dir\\a\tb".', "```\n1\t2\n```"):
            with self.subTest(text=text):
                self.assertIsNone(translate_layout(text, decode))
        self.assertFalse(decode.calls)

        code = "`a\tb`"
        path = '"C:\\dir\\a\tb"'
        decode = RecordingDecoder({f"Open {path}": f"打开 {path}", f"Read {code}": f"查看 {code}"})
        result = translate_layout(f"Open {path}\tRead {code}", decode)
        self.assertEqual(result["text"], f"打开 {path}\t查看 {code}")

    def test_ordinary_paragraphs_have_no_layout_route(self):
        decode = RecordingDecoder({})
        text = "The device connected to the controller.\n\nIts status changed after the reboot."
        self.assertIsNone(translate_layout(text, decode))
        self.assertFalse(decode.calls)

    def test_named_entry_lists_preserve_titles_but_translate_controls(self):
        music = "- C418 (32)\nAria Math\tYes\tReset\nAlpha\tNo\tReset\nBallad of the Cats\tYes\tReset"
        self.assertEqual(_entry_names(music), {"Aria Math", "Alpha", "Ballad of the Cats"})
        decode = RecordingDecoder({"- C418 (32)": "- C418 (32)", "Reset": "重置"})
        result = translate_layout(music, decode)
        self.assertIn("Aria Math\t是\t重置", result["text"])
        self.assertIn("Ballad of the Cats\t是\t重置", result["text"])
        mods = "Mod Settings\nReiMap\tBright Sky\nMusic Labels\tFastHud\nFaster Settings\tLeaf Helper\nDone"
        self.assertIn("Bright Sky", _entry_names(mods))
        self.assertFalse(_entry_names(mods.replace("FastHud", "Disabled")))
        self.assertFalse(_entry_names(music.replace("C418", "Logging categories")))

    def test_mod_update_rows_keep_names_versions_and_provider_links_in_place(self):
        notice = "Some of the installed mods are outdated."
        updates = ("BCLib 3.0.14 -> 3.0.18\t[CurseForge]\r\n"
                   "Bettr End 40.11 > 4.0.14\t[CurseForge]\r\n"
                   "Better Nether 9.0.10 -> 9.0.13\tDownload\r\n"
                   "Bright Water \t v2.0.1-rc.1 → v2.0.2 \t[Modrinth]")
        source = f"Mod Updates\r\n{notice}\r\n{updates}"
        target = "模组更新\r\n部分已安装的模组已过时。\r\n" + updates.replace("Download", "下载")
        decoder = RecordingDecoder({"Mod Updates": "模组更新", notice: "部分已安装的模组已过时。",
                                    "Download": "下载"})
        for aligned in (False, True):
            with self.subTest(aligned=aligned):
                result = translate_layout(source, decoder, include_alignment=aligned)
                self.assertEqual((result["text"], result["finish"], result["missing_blocks"]), (target, "stop", 0))

    def test_mod_update_context_keeps_literal_checks_on_ordinary_controls(self):
        controls = ("Enable Notifications\tDownload\n"
                    "Wait 250 ms\tPress Ctrl+K during the test")
        source = "Mod Updates\nEnable Notifications 2.0 -> 3.0\tDownload\n" + controls
        decoder = RecordingDecoder({"Mod Updates": "模组更新", "Download": "下载",
                                    "Enable Notifications": "Enable Notifications",
                                    "Wait 250 ms": "等待 250 秒", "Press Ctrl+K during the test": "测试期间按下 Ctrl+J"})
        result = translate_layout(source, decoder, include_alignment=True)
        self.assertEqual((result["finish"], result["failed_blocks"]), ("partial", 3))
        self.assertEqual(result["text"], "模组更新\nEnable Notifications 2.0 -> 3.0\t下载\n" +
                         controls.replace("Download", "下载"))
        self.assertEqual([block["source"] for block in result["verified_blocks"]],
                         ["Mod Updates", "Download", "Download"])
        unrelated = "Application Updates\nEnable Notifications 2.0 -> 3.0\tDownload"
        decoder = RecordingDecoder({"Application Updates": "应用更新", "Download": "下载",
                                    "Enable Notifications 2.0 -> 3.0": "启用通知 2.0 -> 3.0"})
        result = translate_layout(unrelated, decoder)
        self.assertEqual((result["finish"], result["text"]), ("stop", "应用更新\n启用通知 2.0 -> 3.0\t下载"))

    def test_music_heading_can_follow_explanation_with_one_damaged_action(self):
        text = ("Favorite tracks play more often.\n- C418 (32)\n"
                "Aria Math\tNo\tRiese t\nAlpha\tYes\tReset\nLiving Mice\tNo\tReset\nAxolotl\tNo\tReset")
        self.assertEqual(_entry_names(text), {"Aria Math", "Alpha", "Living Mice", "Axolotl"})
        self.assertFalse(_entry_names(text.replace("C418", "Logging categories")))

    def test_favorite_tracks_preserve_playback_frequency_not_total_count(self):
        relative = "Favorite tracks play three times as often as the others."
        text = (relative + " Marking a disabled track has no effect until it is enabled again.\n"
                "- C418 (32)\nAria Math\tYes\tReset\nAlpha\tNo\tReset\nAxolotl\tNo\tReset")

        def decode(_port, _key, text, _limit, **_guidance):
            self.assertEqual(text, "Reset")
            return {"text": "重置", "finish": "stop", "wall_ms": 0.0}

        output = candidate_translation(None, None, text, "fast", decode)
        self.assertEqual("stop", output["finish"])
        self.assertIn("收藏曲目的播放频率是其他曲目的三倍", output["text"])
        self.assertIn("标记已禁用的曲目不会生效，直到该曲目重新启用", output["text"])
        variant = "Favourite tracks are played twice as often as other tracks."
        self.assertIn("收藏曲目的播放频率是其他曲目的两倍",
                      {value for _, _, value in protected_spans(variant)})
        unrelated = "Favorite tracks play three times in the first hour."
        self.assertNotIn("播放频率", "".join(value for _, _, value in protected_spans(unrelated)))

    def test_console_lines_keep_argument_tabs_even_beside_real_cells(self):
        game = "/time set\tday"
        shell = "$ Get-Date\t-Format u"
        decode = RecordingDecoder({"Device": "设备"})
        self.assertIsNone(translate_layout(game + "\n" + shell, decode))
        result = translate_layout("Device\tEnabled\n" + game + "\n" + shell, decode)
        self.assertEqual(result["text"], "设备\t已启用\n" + game + "\n" + shell)
        self.assertEqual([source for source, _, _ in decode.calls], ["Device"])

    def test_keeps_wrapped_tooltip_in_one_request(self):
        prose = "During a disk check, leave the external drive connected until the status changes."
        target = "检查磁盘时，在状态变化前不要断开外部驱动器。"
        text = "Device\tEnabled\n\nDuring a disk check,\nleave the external drive connected\nuntil the status changes."
        decode = RecordingDecoder({"Device": "设备", prose: target})
        result = translate_layout(text, decode)
        self.assertEqual(result["text"], "设备\t已启用\n\n" + target)
        self.assertEqual([source for source, _, _ in decode.calls], ["Device", prose])

    def test_wrap_uses_labels_from_the_entire_crop(self):
        source = ("Left common\r\ncarotid artery\r\nAorta\tInferior vena cava\r\n"
                  "Right atrium\r\nAtrioventricular\r\n(mitral) valve")
        decode = RecordingDecoder({})
        self.assertEqual(translate_layout(source, decode)["text"],
                         "左颈总动脉\r\n主动脉\t下腔静脉\r\n右心房\r\n房室瓣（二尖瓣）")
        self.assertFalse(decode.calls)

    def test_wrap_preserves_real_column_and_paragraph_boundaries(self):
        ending = "Aorta\tInferior vena cava"
        for separator, translated in (("\tEnabled\n", "\t已启用\n"), ("\n\n", "\n\n")):
            with self.subTest(separator=separator):
                decode = RecordingDecoder({"Left common": "左侧常规", "carotid artery": "颈动脉"})
                source = "Left common" + separator + "carotid artery\n" + ending
                self.assertEqual(translate_layout(source, decode)["text"],
                                 "左侧常规" + translated + "颈动脉\n主动脉\t下腔静脉")

    def test_three_line_heading_stays_together_with_crop_glossary(self):
        heading = "THE\nOBSERVATORY\nOF ECONOMIC COMPLEXITY"
        context = build_context(heading + "\nEnglish\tProducts exported by Iraq\n"
                                "International trade data and economic complexity indicators")
        self.assertIn("trade_data", context.label_vocabularies)
        self.assertEqual(english_paragraphs(heading, label_context=context),
                         ["THE OBSERVATORY OF ECONOMIC COMPLEXITY"])

    def test_short_drag_instruction_keeps_its_destination(self):
        source = "Drag and drop files into\nthis window to add mods\nWebsite\tIssues"
        joined = "Drag and drop files into this window to add mods"
        decode = RecordingDecoder({joined: "将文件拖到此窗口以添加模组", "Website": "网站", "Issues": "问题"})
        self.assertEqual(translate_layout(source, decode)["text"], "将文件拖到此窗口以添加模组\n网站\t问题")
        self.assertIn(joined, [source for source, _, _ in decode.calls])
        self.assertEqual(english_paragraphs("Drag and drop files into\n\nthis window to add mods"),
                         ["Drag and drop files into", "", "this window to add mods"])
        self.assertEqual(english_paragraphs("Drag and drop files into\nReset default settings"),
                         ["Drag and drop files into", "Reset default settings"])

    def test_mod_credits_keep_names_repeated_from_the_byline(self):
        byline = "By Prospector, River Maker"
        decoder = RecordingDecoder({byline: "作者：Prospector、River Maker", "Website": "网站", "Prospector": "勘探者",
                                    "Reset": "重置", "Credits:": "学分：", "Authors:": "作者：", "License:": "许可证：",
                                    "MIT": "麻省理工学院"})
        source = byline + "\nWebsite\tReset\nLicense:\nMIT\nCredits:\nAuthors:\nProspector\nRiver Maker"
        output = translate_layout(source, decoder)["text"]
        self.assertIn("许可证：\nMIT", output)
        self.assertTrue(output.endswith("鸣谢：\n作者：\nProspector\nRiver Maker"))
        unrelated = "Website\tReset\nCredits:\nAuthors:\nProspector\nMIT"
        output = translate_layout(unrelated, decoder)["text"]
        self.assertIn("勘探者", output)
        self.assertTrue(output.endswith("麻省理工学院"))

    def test_retains_ordered_frames_but_retries_reordered_or_duplicate_results(self):
        text = "Shadows\tDisabled\nBloom\tEnabled"
        for malformed, calls in (("【1】阴影", 2), ("【2】泛光\n【1】阴影", 3), ("【1】阴影\n【1】阴影", 3)):
            with self.subTest(output=malformed):
                decode = RecordingDecoder({"Shadows": "阴影", "Bloom": "泛光"}, malformed)
                result = translate_layout(text, decode)
                self.assertEqual(result["text"], "阴影\t已禁用\n泛光\t已启用")
                self.assertEqual(len(decode.calls), calls)
        missing = RecordingDecoder({"Shadows": "阴影"}, "【1】阴影")
        result = translate_layout(text, missing)
        self.assertEqual((result["text"], result["finish"], result["missing_blocks"]),
                         ("阴影\t已禁用\nBloom\t已启用", "partial", 1))

    def test_discarded_batch_preface_does_not_trigger_repeat_inference(self):
        decode = RecordingDecoder({}, "按原顺序翻译所有行。\n\n【1】阴影\n【2】泛光")
        result = translate_layout("Shadows\tBloom", decode)
        self.assertEqual((result["text"], result["finish"]), ("阴影\t泛光", "stop"))
        self.assertEqual(len(decode.calls), 1)

    def test_one_malformed_batch_frame_does_not_discard_other_labels(self):
        batch = "【1】阴影\n【2】错误\n及未编号的续行\n【3】色调"
        decode = RecordingDecoder({"Bloom": "泛光"}, batch)
        result = translate_layout("Shadows\tBloom\tTint", decode)
        self.assertEqual((result["text"], result["finish"]), ("阴影\t泛光\t色调", "stop"))
        self.assertEqual(len(decode.calls), 2)

    def test_truncated_batch_keeps_only_closed_frames(self):
        def decode(source, spans, *, instructions=()):
            output, finish = ("【1】阴影\n【2】不完", "length") if instructions else ("泛光", "stop")
            return {"text": output, "finish": finish, "wall_ms": 1}

        result = translate_layout("Shadows\tBloom", decode)
        self.assertEqual((result["text"], result["finish"]), ("阴影\t泛光", "stop"))

    def test_untranslated_caption_is_retried_but_noise_beside_link_is_kept(self):
        caption = "View historical results"
        link = "←Chttps://example.com"
        decode = RecordingDecoder({caption: "查看历史结果"}, "【1】" + caption + "\n【2】阴影")
        result = translate_layout(f"{caption}\tShadows\n{link}\tO", decode)
        self.assertEqual((result["text"], result["finish"]),
                         (f"查看历史结果\t阴影\n{link}\tO", "stop"))
        self.assertEqual([source for source, _, _ in decode.calls][-1], caption)

    def test_rejects_cross_cell_literal_swap_even_with_valid_frames(self):
        a = "https://example.com/a"
        b = "https://example.com/b"
        decode = RecordingDecoder({f"Open {a}": f"打开 {a}", f"Close {b}": f"关闭 {b}"},
                                  f"【1】打开 {b}\n【2】关闭 {a}")
        result = translate_layout(f"Open {a}\tClose {b}", decode)
        self.assertEqual(result["text"], f"打开 {a}\t关闭 {b}")
        self.assertEqual(len(decode.calls), 3)

    def test_batches_many_unknown_menu_rows_and_reuses_repeated_labels(self):
        labels = [f"Option {index}" for index in range(1, 22)]
        translations = {label: f"选项 {index}" for index, label in enumerate(labels, 1)}
        decode = RecordingDecoder(translations)
        text = "\n".join(f"{label}\tEnabled" for label in [*labels, labels[0]])
        result = translate_layout(text, decode)
        self.assertEqual(result["text"].count("\t已启用"), 22)
        self.assertEqual(len(decode.calls), 3)

    def test_literal_spans_keep_exact_bytes_without_adjacent_prose_punctuation(self):
        text = "Visit https://example.com/a?q=7. 已保存. Run `app.py` and load C:\\Tools\\case.yaml."
        values = [value for start, end, value in literal_spans(text) if text[start:end] == value]
        self.assertEqual(values, ["https://example.com/a?q=7", "已保存", "`app.py`", "C:\\Tools\\case.yaml"])


if __name__ == "__main__":
    unittest.main()
