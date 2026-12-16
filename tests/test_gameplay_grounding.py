"""Exercise source-grounded game translations without any installed game or model."""

from pathlib import Path
import re
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from model_fidelity import protected_spans
from offline_models import candidate_translation
from screen_terms import (build_context, clarify_source_relations, exact_translation, minecraft_gameplay_spans, minecraft_term_spans,
                          translate_structured_crop)


def terms_for(source):
    return {source[start:stop]: value for start, stop, value in protected_spans(source)}


class GameplayGrounding(unittest.TestCase):
    def setUp(self):
        fixture = patch("screen_terms.locale_term_spans", side_effect=lambda _: [])
        fixture.start()
        self.addCleanup(fixture.stop)

    def test_accessibility_controls_keep_opacity_and_numeric_units(self):
        context = build_context("Accessibility Settings\nView Bobbing: OFF\nGlint Strength: 75%")
        self.assertTrue(context.minecraft)
        self.assertEqual(exact_translation("Chat Text Opacity: 100%", context), "聊天文字不透明度：100%")
        self.assertEqual(exact_translation("Render Distance\t19 chunks", context), "渲染距离\t19 个区块")
        self.assertEqual(exact_translation("Auto-Jump: OFF", context), "自动跳跃：关闭")

    def test_movement_and_mouse_assignment_labels_keep_operator_and_key(self):
        context = build_context("Movement\nStrafe Left\tD\tReset\nStrafe Right\tA\tReset\nGameplay")
        self.assertEqual(exact_translation("Strafe Left\tD\tReset", context), "向左平移\tD\t重置")
        self.assertEqual(exact_translation("Use Item/Place Block\tRight Button\tReset", context),
                         "使用物品／放置方块\t鼠标右键\t重置")

    def test_mining_preserves_grade_and_drop_condition_without_rewriting(self):
        source = ("In Minecraft, mine emerald ore with an iron pickaxe or better. "
                  "A lower-grade pickaxe will destroy this block without dropping emeralds.")
        self.assertEqual(clarify_source_relations(source), source)
        self.assertEqual(translate_structured_crop(source),
                         "在《我的世界》中，用铁镐或更高等级的镐开采绿宝石矿石。等级较低的镐会破坏方块，但不会掉落绿宝石。")
        self.assertEqual(minecraft_gameplay_spans("A weaker pickaxe breaks the block while dropping diamonds."), [])

    def test_villager_offer_keeps_goods_and_payment_distinct(self):
        source = ("Minecraft trade: the villager sells three enchanted books for 8 emeralds. "
                  "The cost is 8 emeralds, not three books.")
        self.assertEqual(translate_structured_crop(source),
                         "Minecraft 村民交易：这位村民出售 3 本附魔书，价格为 8 个绿宝石。花费是 8 个绿宝石，不是 3 本书。")
        self.assertEqual(minecraft_gameplay_spans("Minecraft: this villager buys three books for 8 emeralds."), [])
        self.assertEqual(terms_for("This villager sells one map for two emeralds."), {})

    def test_furnace_progress_and_crafting_labels(self):
        source = ("A furnace has finished smelting 7 copper ingots. "
                  "There are 3 raw copper items left in the output slot.")
        self.assertEqual(translate_structured_crop(source),
                         "熔炉已烧炼完成 7 个铜锭。输出槽中还剩 3 个粗铜。")
        self.assertIsNone(translate_structured_crop("Industrial furnace report. " + source))
        self.assertEqual(translate_structured_crop("Crafting\n-\nInventory"), "合成\n-\n物品栏")
        self.assertIsNone(translate_structured_crop("Warehouse logistics\nCrafting\nInventory"))
        pause = build_context("Game Menu\nBack to Game\nSave and Quit to Title")
        self.assertEqual(exact_translation("Options..", pause), "选项……")

    def test_wax_state_and_honey_depletion(self):
        source = ("Minecraft: use an axe on unwaxed copper blocks. "
                  "Either harvest uses up the honey available in the hive.")
        targets = terms_for(source)
        self.assertEqual(targets["unwaxed copper blocks"], "未上蜡的铜块")
        self.assertEqual(targets["Either harvest uses up the honey available in the hive"],
                         "无论采用哪种采集方式，都会耗尽蜂箱中现有的蜂蜜")
        self.assertNotIn("耗尽", " ".join(terms_for(source.replace("uses up", "uses")).values()))

    def test_beekeeping_keeps_comb_hive_and_tool_separate(self):
        source = ("Minecraft beekeeping: use the full beehive to collect honey. "
                  "If you want honeycomb instead, use shears on the full bee nest.")
        spans = terms_for(source)
        self.assertEqual(spans["full beehive"], "装满蜂蜜的蜂箱")
        self.assertEqual(spans["If you want honeycomb instead, use shears on the full bee nest"],
                         "如果想改采蜜脾，就对装满蜂蜜的蜂巢使用剪刀")
        self.assertEqual(terms_for("Minecraft: use a glass bottle to collect honey without angering the bees."), {
            "use a glass bottle to collect honey without angering the bees": "用玻璃瓶采集蜂蜜，且不会激怒蜜蜂",
        })
        self.assertNotIn("满蜂蜜", " ".join(terms_for("Minecraft beekeeping observes a full bee nest of bees.").values()))
        self.assertEqual(terms_for("Use shears to cut the hedge."), {})

    def test_only_named_game_entities_and_explicit_actions_are_locked(self):
        game = "In Hollow Knight, take your Geo back from the Shade. Equip Shade Cloak."
        self.assertEqual(terms_for(game), {"Geo": "吉欧", "Shade": "暗影"})
        self.assertEqual(terms_for("The Geo team checked the shade."), {})
        minecraft = ("Minecraft: mine the ender chest with a Silk Touch pickaxe before sunset. "
                     "Hold the filled map while you explore.")
        spans = terms_for(minecraft)
        self.assertEqual(spans["a Silk Touch pickaxe"], "带有精准采集附魔的镐")
        self.assertEqual(spans["before sunset"], "日落前")
        self.assertEqual(spans["Hold the filled map"], "手持已绘制的地图")
        icon = "Minecraft: hold the filled map icon to keep the menu open."
        self.assertNotIn("手持已绘制的地图", terms_for(icon).values())
        self.assertEqual(minecraft_term_spans("Silk Touch pillow", build_context("Silk Touch pillow")), [])

    def test_silk_touch_binds_tool_to_the_breaking_action(self):
        source = "In Minecraft, break a glass block using a pickaxe enchanted with Silk Touch to obtain the block intact."
        rendered = next(iter(terms_for(source).values()))
        self.assertEqual(rendered, "在《我的世界》中，用带有精准采集附魔的镐打破玻璃方块，以获得完整的玻璃方块")
        mismatch = "In Minecraft, break a glass block with a Silk Touch pickaxe to recover the chest itself."
        self.assertEqual(minecraft_gameplay_spans(mismatch), [])

    def test_full_inventory_moves_one_item_before_pickup(self):
        source = "Your inventory is full. Before collecting a torch, put one item into the storage chest."
        self.assertEqual(translate_structured_crop(source), "物品栏已满。拾取火把前，先将一件物品放入储物箱。")
        reversed_order = "Inventory full. Move one item to your stash after picking up a potion."
        business = "Warehouse logistics: inventory full. Move one item to storage before picking up the lantern."
        two = "Inventory full. Move two items to storage before picking up the lantern."
        for text in (reversed_order, business, two):
            with self.subTest(text=text):
                self.assertFalse(build_context(text).gameplay)
                self.assertIsNone(translate_structured_crop(text))

    def test_stowing_unneeded_tools_keeps_the_destination_and_entry_condition(self):
        command = "Before anyone enters the portal, leave tools that are not needed in the chest at the stronghold entrance"
        source = ("Our group is preparing for a trip to the End in Minecraft. "
                  "Mei will carry the spare armor, and Ravi will bring food for everyone. "
                  f"{command}. Stay close to the platform and wait for Mei.")
        expected = "在任何人进入传送门前，把不需要的工具放进要塞入口处的箱子"
        self.assertEqual(terms_for(source)[command], expected)
        self.assertEqual(terms_for(source)["Stay close to the platform"], "待在平台附近")
        guarded = [value for _, _, value in protected_spans(source)]
        self.assertIn("Mei 会携带备用盔甲，Ravi 会为大家带上食物", guarded)
        self.assertEqual(" ".join(guarded).count("Mei"), 2)
        self.assertEqual(" ".join(guarded).count("Ravi"), 1)
        self.assertNotIn(expected, terms_for(source.replace(", leave tools", ", do not leave tools")).values())
        self.assertNotIn(expected, terms_for(source.replace("in the chest", "near the chest")).values())

    def test_game_marker_instruction_keeps_the_arrival_and_named_actor_together(self):
        command = "After the team arrives, please remain near the platform and wait for Arun to set the marker"
        expected = "队伍到达后，请留在平台附近，等 Arun 放置标记"
        source = "Prepare for a trip to the End in Minecraft. Arun will bring food. " + command + "."
        self.assertEqual(terms_for(source)[command], expected)
        self.assertEqual([value for _, _, value in protected_spans(source)].count("Arun"), 1)
        for changed in (source.replace("please remain", "please do not\nremain"),
                        source.replace("and wait", "or wait"),
                        source.replace("the marker.", "the marker\nunless the route changes."),
                        "Railway operations. " + command + "."):
            with self.subTest(source=changed):
                self.assertNotIn(expected, terms_for(changed).values())

    def test_game_trip_assignments_schedule_and_marker_are_anchored_in_both_tiers(self):
        command = "Once the group arrives, stay close to the platform and wait for Mei to place a marker"
        source = ("Our group is preparing for a trip to the End in Minecraft. "
                  "Mei will carry the spare armor, and Ravi will bring food for everyone. "
                  "Before anyone enters the portal, leave tools that are not needed in the chest at the stronghold entrance. "
                  f"{command}. The meeting time is Saturday at 7:00 p.m.")

        def decode(_port, _key, text, _limit, **_options):
            self.assertNotRegex(text, r"wait for|spare armor|bring food|meeting time")
            markers = re.findall(r"ZXQCODE\d+ZX", text)
            return {"text": "译文 " + " ".join(markers), "finish": "stop", "wall_ms": 1}

        for tier in ("fast", "quality"):
            with self.subTest(tier=tier):
                result = candidate_translation(None, None, source, tier, decode)
                self.assertTrue(result["anchored_clauses"])
                self.assertIn("Mei 会携带备用盔甲，Ravi 会为大家带上食物", result["text"])
                self.assertIn("小队到达后，留在平台附近，等 Mei 放置标记", result["text"])
                self.assertIn("集合时间是周六晚上 7:00", result["text"])

    def test_group_trip_assignments_keep_other_names_items_and_clock(self):
        assignment = "Hana will carry the tools and Luis will bring equipment for the team"
        schedule = "Our meeting time will be Wednesday at 09:05 AM"
        trip = "Quest: Our party is getting ready for an expedition to the dungeon. "
        spans = terms_for(f"{trip}{assignment}. {schedule}.")
        self.assertEqual(spans[assignment], "Hana 会携带工具，Luis 会为队伍带上装备")
        self.assertEqual(spans[schedule], "集合时间是周三上午 09:05")
        alternatives = assignment.replace(" and Luis", " or Luis")
        self.assertNotIn(alternatives, terms_for(f"{trip}{alternatives}."))

    def test_group_trip_schedule_does_not_replace_an_ordinary_meeting(self):
        schedule = "The meeting time is Tuesday at 9:05 a.m"
        for prefix in ("Our group is preparing for a trip to the branch office. ",
                       "The Minecraft studio is preparing the next release. ",
                       "Quest: Our party is preparing for a trip to the dungeon.\n\nOffice notes. "):
            with self.subTest(prefix=prefix):
                self.assertNotIn(schedule, terms_for(prefix + schedule + "."))

    def test_group_transport_is_distinct_from_preparation(self):
        action = "will bring supplies for the team"
        source = "In Minecraft, Tessa " + action + "."
        self.assertIn("会为队伍带上补给", [value for _, _, value in protected_spans(source)])
        for control in (source.replace("bring", "prepare"), source.replace("will", "will not"),
                        "For the meeting, Tessa " + action + "."):
            self.assertNotIn("会为队伍带上补给", terms_for(control).values())

    def test_minimum_pickaxe_tier_and_lack_of_drops(self):
        source = "Mine diamond ore with at least an iron pickaxe; a stone pickaxe will not drop diamonds."
        self.assertEqual(translate_structured_crop(source), "开采钻石矿石至少要用铁镐。用石镐不会掉落钻石。")
        self.assertIsNone(translate_structured_crop(source.replace("at least ", "")))

    def test_world_profiles_keep_custom_names_and_enabled_cheats(self):
        source = ("Try Spyglass-Improvements\nTry Spyglass-Improvements (4/22/23, 5:13 PM)\n"
                  "Survival Mode, Version: 1.18.2\nTry BedrockIfy!\nTry BedrockIfy! (4/22/23, 5:13 PM)\n"
                  "Creative Mode, Cheats, Version: 1.18.2")
        result = translate_structured_crop(source)
        self.assertIn("Try BedrockIfy! (4/22/23, 5:13 PM)", result)
        self.assertIn("创造模式，已启用作弊，版本 1.18.2", result)
        self.assertIn("生存模式，版本 1.18.2", result)

    def test_quest_key_remains_for_gate_and_not_at_gate(self):
        source = "Quest: return to the village. Keep the bronze key for the northern gate."
        self.assertEqual(terms_for(source)["Keep the bronze key for the northern gate"], "留着青铜钥匙，用来打开北门")
        for text in ("Keep the bronze key for the northern gate.",
                     "Quest: return to the village. Keep the bronze key at the northern gate."):
            with self.subTest(text=text):
                self.assertNotIn("留着青铜钥匙，用来打开北门", terms_for(text).values())

    def test_descoping_no_longer_widens_ground_or_homeward_use(self):
        source = "Minecraft: save your apples for the trip home. Loot left on the ground might despawn."
        spans = terms_for(source)
        self.assertEqual(spans["for the trip home"], "回家路上用")
        self.assertEqual(spans["Loot left on the ground"], "留在地上的战利品")
        for text in ("Prepare supplies for the trip home.", "Discard items left on the ground during cleanup."):
            self.assertEqual(terms_for(text), {})

    def test_scene_cues_without_title_preserve_official_materials(self):
        examples = (
            ("Place two gold nuggets in the middle slot and a gold ingot above them.", "gold nuggets", "金粒"),
            ("The furnace smelted iron ingots. Four raw iron items remain in the input slot.", "raw iron items", "粗铁"),
            ("The hopper sends items from the chest above to a chest below.", "hopper", "漏斗"),
            ("Lapis lazuli is used for enchantments. Nearby bookshelves improve the available choices.",
             "bookshelves", "书架"),
            ("Apply honeycomb to a copper block to stop oxidation.", "honeycomb", "蜜脾"),
            ("Rotate the map inside an item frame by interacting with the frame.", "item frame", "物品展示框"),
            ("Place raw cod in the smoker's input slot.", "smoker", "烟熏炉"),
            ("The player can crouch to avoid falling from a block's edge.", "crouch", "潜行"),
        )
        for source, english, expected in examples:
            with self.subTest(english=english):
                self.assertTrue(build_context(source).minecraft)
                self.assertEqual(terms_for(source)[english], expected)

    def test_warehouse_factory_and_map_editor_are_not_minecraft(self):
        sources = (
            "Warehouse inventory: store an iron nugget and an iron ingot in each labeled slot.",
            "An industrial furnace holds raw iron items in the input slot.",
            "On the factory floor, the hopper moves items from the chest above to the container below.",
            "QGIS map layout: rotate the map in the item frame by interacting with the frame.",
            "At the industrial kitchen the raw salmon goes into the smoker input slot.",
            "Without crouching, the installer could fall from the block's edge.",
        )
        for source in sources:
            with self.subTest(source=source):
                self.assertFalse(build_context(source).minecraft)
        self.assertEqual(terms_for("A shield blocks attacks from the direction you are facing.")["shield"], "盾牌")
        self.assertNotIn("shield", terms_for("An energy shield blocks attacks from the direction you are facing."))

    def test_while_keeps_both_hand_assignments(self):
        source = "Keep a torch in your main hand while holding the map in your off-hand."
        self.assertEqual(next(iter(terms_for(source).values())), "用副手握着地图时，将火把留在主手")
        same_hand = "Keep a torch in your main hand while holding the map in your main hand."
        self.assertFalse(build_context(same_hand).minecraft)

    def test_brewing_position_and_vault_ability_are_not_changed(self):
        source = ("The brewing stand uses blaze powder as fuel. Place glass bottles into the bottom slots "
                  "before adding the ingredient.")
        self.assertEqual(terms_for(source)["Place glass bottles into the bottom slots before adding the ingredient"],
                         "加入原料前，先把玻璃瓶放入底部的槽位")
        vaults = "An ominous trial key can open an ominous vault. A regular vault requires a trial key."
        self.assertEqual(translate_structured_crop(vaults), "不祥试炼钥匙可开启不祥宝库。开启普通宝库需要试炼钥匙。")
        past = "A trial key opened a regular vault."
        self.assertNotIn("试炼钥匙可开启普通宝库", terms_for(past).values())

    def test_completed_respawn_and_inventory_commands(self):
        self.assertEqual(terms_for("Respawn point set. Sleep later.")["Respawn point set"], "已设置重生点")
        self.assertNotIn("已设置重生点", terms_for("No respawn point set.").values())
        self.assertEqual(translate_structured_crop("Press E to open the inventory. Press Esc to close the screen."),
                         "按 E 键打开物品栏。按 Esc 键关闭界面。")

    def test_campfire_placement_preserves_light_and_smoke_direction(self):
        source = "Beekeeping: put a lit soul campfire beneath a full beehive so that smoke can reach it."
        target = "养蜂：在装满蜂蜜的蜂箱下方放置点燃的灵魂营火，让烟飘到蜂箱处"
        self.assertEqual(next(iter(terms_for(source).values())), target)
        plain = "Place a campfire below a bee nest so smoke reaches it."
        self.assertEqual(next(iter(terms_for(plain).values())), "在蜂巢下方放置营火，让烟飘到蜂巢处")
        above = "Put a lit campfire above the beehive so that no smoke reaches it."
        self.assertEqual(minecraft_gameplay_spans(above), [])

    def test_shield_and_use_key_keep_the_hand_and_facing_direction(self):
        source = ("Equip a shield in your off-hand. Hold down the use key to block incoming attacks "
                  "from the direction you are facing.")
        self.assertEqual(translate_structured_crop(source), "将盾牌装备在副手。按住使用键可格挡正前方的攻击。")
        self.assertFalse(build_context("She made an offhand remark about the shield.").minecraft)
        self.assertIsNone(translate_structured_crop(source.replace("incoming attacks", "incoming damage from behind")))

    def test_switching_a_weapon_does_not_change_refilling_into_reloading(self):
        source = "My crossbow needs arrows. Switching to the bow will not replenish your ammo."
        spans = terms_for(source)
        self.assertEqual(spans["crossbow"], "弩")
        self.assertEqual(spans["replenish your ammo"], "补充你的弹药")
        self.assertNotIn("补充你的弹药", terms_for(source.replace("replenish", "reload")).values())

    def test_powered_door_uses_the_stated_object_and_each_transition(self):
        source = "This trapdoor will open only if the lever is powered. Switching off the lever closes it."
        self.assertEqual(translate_structured_crop(source),
                         "只有拉杆通电时，这扇活板门才会打开。关闭拉杆会使活板门关闭。")
        paired = source.replace("closes it", "opens the trapdoor")
        self.assertTrue(translate_structured_crop(paired).endswith("关闭拉杆会使活板门打开。"))
        self.assertIsNone(translate_structured_crop(source.replace("closes it", "closes the door")))
        self.assertFalse(build_context("Industrial gate controls. " + source).minecraft)

    def test_merchant_exchange_keeps_cost_and_reward_in_their_roles(self):
        heading = "Trade with a merchant\n"
        self.assertEqual(translate_structured_crop(heading + "Give three emeralds to get one map."),
                         "与商人交易\n用 3 个绿宝石换取 1 张地图。")
        self.assertEqual(translate_structured_crop(heading + "Pay 2 books to obtain 4 emeralds."),
                         "与商人交易\n用 2 本书换取 4 个绿宝石。")
        self.assertFalse(build_context("Jewelry appraisal. " + heading + "Pay for the certified emerald.").minecraft)

    def test_game_only_damage_crafting_and_tool_tiers(self):
        status = "A Fire Resistance potion protects from fire damage and does not prevent fall damage."
        self.assertEqual(terms_for(status)["Fire Resistance"], "抗火")
        self.assertEqual(terms_for(status)["fire damage"], "火焰伤害")
        self.assertEqual(terms_for(status)["fall damage"], "摔落伤害")
        weapon = "Switching to the crossbow does not refill its ammunition"
        self.assertEqual(terms_for(weapon + ".")[weapon], "切换到弩不会补充其弹药")
        self.assertNotIn("Fire Resistance", terms_for("Fire resistance is a building material fire rating."))
        crafting = "Use the crafting grid to make sticks and take them from the result slot."
        self.assertEqual(terms_for(crafting), {"crafting grid": "合成网格", "result slot": "结果槽"})
        mining = "Mine coal ore with an iron pickaxe or a higher-tier pickaxe."
        self.assertEqual(terms_for(mining)[mining[:-1]], "用铁镐或更高等级的镐开采煤矿石")
        no_match = "Mine coal ore with an iron pickaxe or a stronger axe."
        self.assertNotIn(no_match[:-1], terms_for(no_match))

    def test_minecraft_counted_stacks_and_lobby_roles(self):
        storage = "We left four stacks of cobblestone in the chest."
        self.assertEqual(terms_for(storage)["four stacks of cobblestone"], "4 组圆石")
        self.assertFalse(build_context("Warehouse receipt: stacks of cobblestone beside the barrels.").minecraft)
        lobby = "The match starts when all players are ready. The host can change the map."
        self.assertEqual(terms_for(lobby)["host"], "房主")
        self.assertNotIn("host", terms_for("The host can change the next television segment."))
        spawn = "Sleep in a bed to set your spawn point before exploring farther from the base."
        self.assertEqual(terms_for(spawn)[spawn[:-1]], "离开基地去更远处探索前，先在床上睡觉来设置重生点")

    def test_now_playing_keeps_music_credit_and_disabled_track_effect(self):
        label = "Now playing: C418 - Living Mice"
        source = "Preset: 70 of 70 tracks enabled\n" + label + "\nDelay between tracks: 60 to 300 seconds"
        self.assertEqual(terms_for(source)[label], "正在播放：C418 - Living Mice")
        self.assertNotIn(label, terms_for("Streaming current lecture\n" + label))
        control = "Marking a disabled track has no effect until it is enabled again."
        self.assertEqual(terms_for(control)[control[:-1]], "标记已禁用的曲目不会生效，直到该曲目重新启用")

    def test_gameplay_dimensions_and_tool_labels_use_the_right_terms(self):
        bridge = "The bridge is 12 blocks long and 3 blocks wide; put fences on both sides."
        self.assertEqual(terms_for(bridge)["The bridge is 12 blocks long and 3 blocks wide"], "这座桥长 12 格、宽 3 格")
        self.assertFalse(build_context("The street is 12 blocks long and 3 blocks wide.").minecraft)
        self.assertEqual(terms_for("Select an empty hotbar slot.")["hotbar slot"], "快捷栏格位")
        self.assertEqual(terms_for("Craft a stone pickaxe")["Craft a stone pickaxe"], "制作石镐")

    def test_gameplay_plan_preserves_dimension_location_and_return_scope(self):
        source = "Water placed directly from a bucket evaporates in the Nether. Leave the portal."
        self.assertEqual(terms_for(source)["the Nether"], "下界")
        coords = "The camp is at X 120, Z -80 in the Overworld. Walk west until X reaches 40, then look for a stone tower."
        facts = terms_for(coords)
        self.assertIn("营地位于主世界（X 120，Z -80）", facts.values())
        self.assertIn("向西走到 X 40 后，再寻找石塔", facts.values())
        forest = "Please leave the oak trees on the east bank standing until she marks the boundary."
        self.assertIn("在她标记边界前，保留东岸的橡树", terms_for(forest).values())
        tools = ("Put items in a chest. Please do not remove the shared tools from the item frames "
                 "unless you return them after use.")
        self.assertIn("从物品展示框取用共用工具后，必须放回原处", terms_for(tools).values())

    def test_return_trip_and_requirement_to_check_a_landing_keep_scope(self):
        source = ("Your inventory is full. Bring enough rations for the return journey. "
                  "Do not jump over the pit until you've checked the landing spot on the other side.")
        spans = terms_for("Quest: " + source)
        self.assertEqual(spans["enough rations for the return journey"], "足够返程用的口粮")
        last = source.split(". ")[-1][:-1]
        self.assertEqual(spans[last], "检查对面的落脚点之前，不要跳过坑")
        self.assertNotIn("安全", spans[last])
        self.assertNotIn(last, terms_for("Industrial safety briefing. " + last))

    def test_grounded_hud_master_state_biome_and_subcraft_labels(self):
        hud = build_context("HUD Elements\tHUD Master:OFF\nHUD Scale 75")
        self.assertEqual(exact_translation("HUD Master:OFF", hud), "HUD 总开关：关闭")
        self.assertIsNone(exact_translation("HUD Master:OFF", build_context("HUD Master:OFF")))
        location = "XYZ: 8 -4 13\r\nFacing: North\r\nBiome: plains\r\nMode: Creative\r\n"
        self.assertEqual(terms_for(location)["Biome"], "生物群系")
        self.assertEqual(terms_for("Stone Axe\nRequires sub-orafting")["Requires sub-orafting"], "需要子合成")
        self.assertNotIn("Requires sub-orafting", terms_for("Release note: Requires sub-orafting"))


if __name__ == "__main__":
    unittest.main()
