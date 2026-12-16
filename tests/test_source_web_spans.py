import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from offline_models import candidate_translation
from source_fact_spans import source_fact_translation
from source_web_spans import clarify_web_relations, web_relation_spans


class WebSourceControls(unittest.TestCase):
    def test_expiry_wake_and_specific_permission_recipient(self):
        fixtures = (
            ("This download link expires seven days after the email is sent.", "下载链接将在邮件发出 7 天后失效"),
            ("This folder is available offline until the end of the month.", "该文件夹可离线访问至本月底"),
            ("If the computer is asleep at that time, the backup starts the next time it wakes.",
             "如果届时电脑处于睡眠状态，备份将在电脑下次唤醒时开始"),
            ("Mina shared a folder with you as a viewer.", "Mina 向你分享了一个文件夹，并授予你查看权限"),
            ("Your browser will ask for permission before sharing your location with this site.",
             "浏览器会在向此网站共享你的位置前征求你的许可"),
        )
        for source, target in fixtures:
            self.assertIn(target, [value for _, _, value in web_relation_spans(source)])
        self.assertFalse(web_relation_spans("This download link may expire within seven days."))

    def test_scheduled_backup_requires_power_when_it_runs(self):
        source = "Your backup is scheduled to run every Sunday at 2:00 a.m. while the computer is connected to power."
        self.assertEqual(web_relation_spans(source),
                         [(0, len(source) - 1, "备份计划每周日上午 2:00 运行，前提是电脑接通电源")])
        variant = "The backup is scheduled to run every Friday at 9:30 PM\nonly when the device is plugged in."
        self.assertEqual([target for _, _, target in web_relation_spans(variant)],
                         ["备份计划每周五下午 9:30 运行，前提是设备接通电源"])
        self.assertFalse(web_relation_spans(source.replace("to power.", "to power or on battery.")))

    def test_download_and_edit_are_permissions_of_different_roles(self):
        source = "You can download the files, but only an editor can change them."
        self.assertEqual(web_relation_spans(source), [(0, len(source) - 1, "你可以下载这些文件，但只有编辑者才能修改")])
        variant = "You can download these files,\nbut only editors can modify them."
        self.assertEqual([target for _, _, target in web_relation_spans(variant)], ["你可以下载这些文件，但只有编辑者才能修改"])
        self.assertFalse(web_relation_spans(source.replace("an editor", "the editor")))

    def test_indoor_touch_warning_applies_to_all_three_objects(self):
        source = "When inside, do not touch anything that is plugged into an electrical outlet, plumbing, and corded phones."
        self.assertEqual(web_relation_spans(source),
                         [(0, len(source) - 1, "在室内时，请勿触摸插在电源插座上的物品、管道或有线电话")])
        variant = "When indoors, don't touch anything plugged into an electrical outlet,\nplumbing or corded telephones."
        self.assertEqual([target for _, _, target in web_relation_spans(variant)],
                         ["在室内时，请勿触摸插在电源插座上的物品、管道或有线电话"])
        self.assertFalse(web_relation_spans(source.replace("corded phones.", "cordless phones.")))

    def test_restoring_unsaved_document_and_signing_out_in_advance(self):
        head = "The editor found an unsaved version of this document from 14:06."
        after = "Restoring does not overwrite the saved file until you choose Save."
        self.assertEqual({part for _, _, part in web_relation_spans(head + " " + after)},
                         {"编辑器找到了此文档在 14:06 的未保存版本",
                          "恢复操作不会覆盖已保存的文件，除非你选择「保存」"})
        advance = "Return to a safe place and log out five minutes beforehand."
        self.assertEqual([part for _, _, part in web_relation_spans(advance)], ["提前 5 分钟退出登录"])
        self.assertFalse(web_relation_spans(advance.replace("beforehand", "afterward")))

    def test_webpage_privacy_refers_to_page_identity(self):
        source = ("Firefox speaks your language The Firefox Translations feature is another way Mozilla keeps your "
                  "internet personalized and more private. Mozilla doesn't track what webpages you translate. "
                  "With millions of users worldwide, Mozilla wants to ensure people can stay informed.")
        self.assertEqual([target for _, _, target in web_relation_spans(source)],
                         ["Mozilla 不会追踪你翻译了哪些网页"])
        self.assertEqual([target for _, _, target in web_relation_spans(
            "Mozilla doesn’t track which web pages you\ntranslate.")], ["Mozilla 不会追踪你翻译了哪些网页"])
        self.assertFalse(web_relation_spans("Mozilla doesn't track the content of the webpages you translate."))

    def test_enrollment_preserves_actual_attendance_and_level(self):
        source = ("The world has made great strides towards universal education. In the early 1950s, only half of\n"
                  "the kids who should have been in primary school were. Today, that's risen to nearly 90%.")
        self.assertEqual([target for _, _, target in web_relation_spans(source)],
                         ["20 世纪 50 年代初，应上小学的孩子中，实际在读的只有一半"])
        self.assertEqual([target for _, _, target in web_relation_spans(
            "Only 45% of students who were supposed to be in secondary school were.")],
                         ["应上中学的学生中，实际在读的只有45%"])
        self.assertFalse(web_relation_spans(source.replace("were.", "were able to attend.")))
        self.assertFalse(web_relation_spans(source.replace("were.", "were\nnot able to attend.")))
        self.assertFalse(web_relation_spans(source.replace("only half", "more than half")))

    def test_webpage_terms_keep_the_source_scope_and_qualifier(self):
        cases = (
            ("can be informed contributors and creators of the Web", "了解情况的贡献者"),
            ("Safe and readily available water is important for public health, whether it is used for drinking, "
             "domestic use, food production or recreational purposes.", "安全且易于获取的水"),
            ("Provide the hygienic environment children need.", "卫生的环境"),
        )
        for source, expected in cases:
            with self.subTest(source=source):
                self.assertEqual([target for _, _, target in web_relation_spans(source)], [expected])
        self.assertFalse(web_relation_spans("Safe and readily available drinking water is important."))
        self.assertFalse(web_relation_spans("Contributors support an environment where children can learn."))

    def test_sanitation_components_and_global_actor_keep_their_roles(self):
        source = ("Sanitation is about more than just toilets. Behaviours, facilities and services together provide the "
                  "hygienic environment children need to fight diseases and grow up healthy.")
        self.assertIn("环境卫生涉及的远不止厕所", [target for _, _, target in web_relation_spans(source)])
        self.assertIn("行为、设施和服务共同为儿童提供抵御疾病和健康成长所需的卫生环境",
                      [target for _, _, target in web_relation_spans(source)])
        source = "With millions of users worldwide, Mozilla wants to ensure that people can read in their language."
        self.assertIn("Mozilla 在全球拥有数百万用户，希望确保",
                      [target for _, _, target in web_relation_spans(source)])

    def test_scaled_dollar_range_keeps_both_endpoints(self):
        self.assertEqual([value for _, _, value in web_relation_spans("between US$ 2–4 billion per year")],
                         ["20 亿至 40 亿美元"])
        self.assertEqual([value for _, _, value in web_relation_spans("USD 0.5 to 2 million")],
                         ["50 万至 200 万美元"])
        self.assertFalse(web_relation_spans("US$ 24 billion"))
        sentence = "is expected to cause about 123 000 additional deaths per year"
        self.assertIn("每年增加约 123,000 例死亡", [value for _, _, value in web_relation_spans(sentence)])
        subject = "Climate change " + sentence
        self.assertEqual([value for _, _, value in web_relation_spans(subject)],
                         ["预计气候变化将每年增加约 123,000 例死亡"])
        projection = f"Between 2040 and 2060, {subject.lower()} from malnutrition and heat stress alone."
        self.assertIn("预计 2040 年至 2060 年间，气候变化仅通过营养不良和热应激这些因素，每年就会额外造成约 123,000 例死亡",
                      [value for _, _, value in web_relation_spans(projection)])
        self.assertFalse(web_relation_spans("cause 0B321 additional deaths per year"))

    def test_heat_illness_protects_the_medical_sense_of_stroke(self):
        source = "Heat cramps may be the first sign of heat-related illness, and may lead to heat exhaustion or stroke."
        self.assertEqual({source[start:end]: value for start, end, value in web_relation_spans(source)}, {
            "Heat cramps": "热痉挛",
            "heat-related illness": "热相关疾病",
            "heat exhaustion or stroke": "热衰竭或热射病",
        })
        self.assertEqual([value for _, _, value in web_relation_spans("The report describes heatstroke.")], ["热射病"])
        unrelated = "Heat-related illnesses are common. The study enrolled patients with heat exhaustion or stroke."
        self.assertEqual({value for _, _, value in web_relation_spans(unrelated)}, {"热相关疾病", "热衰竭"})
        self.assertFalse(web_relation_spans("The doctor examined the patient for signs of a stroke."))
        self.assertFalse(web_relation_spans("Adjust the stroke paint and fill."))

    def test_venue_closure_waitlist_and_library_actions(self):
        notice = "The west entrance to the museum is closed for maintenance until the end of May. Wait in the west hall."
        self.assertEqual([value for _, _, value in web_relation_spans(notice)],
                         ["博物馆西侧入口因维护关闭，直至 5 月底", "西厅"])
        self.assertIn("如果有名额空出", [value for _, _, value in web_relation_spans(
            "Join the waiting list. We will email you if one seat becomes available.")])
        self.assertFalse(web_relation_spans("Show an alert if one slot becomes available."))
        self.assertIn("办理图书预约", [value for _, _, value in web_relation_spans(
            "Contact the library before placing a hold on a book.")])
        self.assertFalse(web_relation_spans("The bank will place a hold on the payment."))

    def test_only_grounded_right_applies_to_new_context(self):
        right = "Everyone has a right to clean air. This holds true in every country."
        self.assertEqual(clarify_web_relations(right), "Everyone has a right to clean air. This same right applies in every country.")
        self.assertEqual(clarify_web_relations("This holds true in every country."), "This holds true in every country.")

    def test_fees_and_equality_stay_together(self):
        clause = "shipping costs $4.50 if the cart subtotal after discounts is under $30, and free if it is $30 or more"
        self.assertEqual(source_fact_translation(clause), "折扣后的购物车小计低于 $30 时，运费为 $4.50，达到 $30 时免运费")
        self.assertIsNone(source_fact_translation(clause.replace("it is $30", "it is $40")))
        self.assertIsNone(source_fact_translation(clause.replace("under", "at most")))

    def test_search_results_and_saving_for_later(self):
        source = "No documents match the query. Remove a filter."
        self.assertEqual(clarify_web_relations(source), "The search found no documents matching the query. Remove a filter.")
        self.assertEqual(clarify_web_relations("No articles match these conditions."), "No articles match these conditions.")
        dated = "No documents match habitat restoration in 2024. Try removing the year filter."
        self.assertEqual(clarify_web_relations(dated), "With the year filter set to 2024, the search found no documents matching habitat restoration. Try removing the year filter.")
        self.assertIn("it is not allowed to access the camera while editing", clarify_web_relations(
            "The app can access the camera while recording, but not while editing."))
        self.assertEqual(source_fact_translation("log in to save this page for later"), "登录后即可收藏这个页面，方便稍后查看")
        self.assertIsNone(source_fact_translation("log in to save time later"))

    def test_context_and_wrong_sense_negatives(self):
        terms = lambda value: {span[2] for span in web_relation_spans(value)}
        self.assertEqual(terms("Send notifications for successful transfers and transfer failures."), {"成功的传输", "传输失败"})
        self.assertFalse(terms("Send bank notifications for successful transfers and transfer failures."))
        self.assertIn("请勿擦除该驱动器", terms("The removable drive is disconnected. Do not erase the drive."))
        self.assertIn("比平时晚 20 分钟", terms("The café opens twenty minutes later than usual."))
        self.assertIn("商店于上午 8:45 开放，比平时早 15 分钟",
                      terms("The store opens at 8:45 AM, fifteen minutes earlier than usual."))
        self.assertIn("压缩包", terms("Download the archive before verifying the checksum."))
        self.assertFalse(terms("We manage an archive of old photographs."))
        self.assertEqual(terms("Unsubscribe from the Indigo Daily email. Your Indigo account stays active."),
                         {"Indigo Daily", "Indigo"})

    def test_windows_limits_and_cancellation_keep_their_scope(self):
        def terms(value):
            return {span[2] for span in web_relation_spans(value)}

        self.assertIn("送达后 5 个工作日内", terms("Contact support within 5 business days of delivery."))
        self.assertFalse(terms("Returns must be filed within 5 days of dispatch."))
        self.assertIn("每秒最多可处理 1,200 次调用", terms("It can handle up to 1,200 calls per second."))
        self.assertFalse(terms("It can handle at least 1,200 calls per second."))
        self.assertEqual(clarify_web_relations("Keep watching until that date, and no further charges will be collected."),
                         "Keep watching until that date. No further charges will be collected.")
        after = "Keep watching until that date, and no further charges will be collected after that date."
        self.assertEqual(clarify_web_relations(after), after)

    def test_search_loans_and_backup_do_not_generalize_to_other_senses(self):
        self.assertEqual([content for _, _, content in web_relation_spans('Search results for “Jaguar”')], ["Jaguar"])
        self.assertFalse(web_relation_spans('The article is titled "Jaguar".'))
        self.assertEqual([content for _, _, content in web_relation_spans(
            "The library will accept borrowed items, but new items cannot be borrowed.")], ["已借物品", "新的物品"])
        self.assertFalse(web_relation_spans("Shopping cart: new items cannot be borrowed."))
        self.assertEqual([content for _, _, content in web_relation_spans(
            "Backup paused. Retry the skipped file later.")], ["稍后重新备份被跳过的文件"])
        self.assertFalse(web_relation_spans("Scan paused. Retry the skipped file later."))

    def test_backup_time_and_lending_direction_are_explicit(self):
        completed = "The folder FamilyPhotos was backed up at 08:35."
        self.assertIn("FamilyPhotos 文件夹已于 08:35 完成备份", [text for _, _, text in web_relation_spans(completed)])
        self.assertFalse(web_relation_spans(completed.replace("at", "until")))
        loans = ("Library card renewal. Borrowed items can still be returned after the card expires, "
                 "but new items cannot be borrowed until the card is renewed.")
        self.assertIn("借阅证到期后仍可归还已借物品，续期后才能借阅新的物品",
                      [text for _, _, text in web_relation_spans(loans)])

    def test_pickup_order_keeps_its_deadline(self):
        plain = "The store will hold your order at the store until 4:30 p.m. on Wednesday."
        self.assertEqual([value for _, _, value in web_relation_spans(plain)],
                         ["门店会为您保留订单至周三下午 4 点 30 分"])
        referred = "Your order is ready for pickup. We will hold it at the store until 9 a.m. on Friday."
        self.assertIn("保留订单至周五上午 9 点", web_relation_spans(referred)[0][2])
        self.assertFalse(web_relation_spans(referred.split(". ", 1)[1]))

    def test_stock_cancellation_and_news_context(self):
        source = "The coat is still in stock online. Late cancelation fees may still apply."
        self.assertEqual({value for _, _, value in web_relation_spans(source)}, {"线上仍有货", "逾期取消费"})
        self.assertFalse(web_relation_spans("Learn about investing in stock online. This story is developing."))
        self.assertFalse(web_relation_spans("That jacket is not in stock online."))
        self.assertIn("此事仍在发展中", [value for _, _, value in web_relation_spans(
            "This story is developing. Figures were updated at 10:42.")])

    def test_waitlist_is_not_the_acceptance_email(self):
        source = ("If the seminar is full, please join the waitlist. "
                  "Your registration is confirmed only after you receive an acceptance email.")
        self.assertEqual([value for _, _, value in web_relation_spans(source)],
                         ["如果研讨会名额已满，请加入候补名单", "只有收到录取邮件，报名才算确认"])
        self.assertFalse(web_relation_spans(source.replace("acceptance email", "confirmation email")
                                                  .split(". ", 1)[1]))

    def test_offline_content_and_payment_retry(self):
        source = ("Videos already downloaded for offline viewing stay on your device. "
                  "Downloads remain available only while this app stays installed on your device. "
                  "If your payment fails, we will email you twice before retrying the payment 4 days later.")
        self.assertEqual([value for _, _, value in web_relation_spans(source)],
                         ["只有应用仍安装在你的设备上，已下载的内容才可用",
                          "若您的付款失败，我们会先发给您两封邮件，并在 4 天后重试付款"])
        self.assertFalse(web_relation_spans(source.split(". ", 1)[1].split(". ", 1)[0]))
        self.assertFalse(web_relation_spans("If your payment fails, we will email you twice after trying again."))

    def test_recovery_discard_and_power_conditions_keep_their_scope(self):
        recover = "Discarding it does not delete the original document, but the recovered changes cannot be restored from that file."
        self.assertIn("丢弃它不会删除原文档，但已恢复的更改将无法再从该文件中找回",
                      [value for _, _, value in web_relation_spans(recover)])
        saver = "Battery saver turns on below 20%. It turns off automatically when the device is plugged in."
        self.assertIn("设备接通电源时，节电模式会自动关闭", [value for _, _, value in web_relation_spans(saver)])
        unrelated = "Battery saver is enabled. Open the screen reader. It turns off automatically when the device is plugged in."
        self.assertNotIn("设备接通电源时，节电模式会自动关闭",
                         [value for _, _, value in web_relation_spans(unrelated)])
        pickup = "Your order is ready for pickup. Bring a collection code."
        self.assertIn("取货码", [value for _, _, value in web_relation_spans(pickup)])
        self.assertFalse(web_relation_spans("Enter the collection code for the museum inventory."))

    def test_file_targets_recovery_origin_and_battery(self):
        source = 'Move the file to "Archive 2027". The editor found three recovery files from the previous session.'
        self.assertEqual([value for _, _, value in web_relation_spans(source)],
                         ['将文件移动到 "Archive 2027"', '编辑器找到了上次会话的 3 个恢复文件'])
        self.assertFalse(web_relation_spans("Copy the file to another drive. The editor found three files."))
        self.assertFalse(web_relation_spans("The sensor sends a signal when the device is plugged in."))
        self.assertIn("该设备接通电源时", [value for _, _, value in web_relation_spans(
            "Battery saver turns off when the device is plugged in.")])

    def test_bounded_application_commands(self):
        self.assertEqual(source_fact_translation("move up to 2,000 photos at a time"), "每次最多移动 2,000 张照片")
        self.assertIsNone(source_fact_translation("move up to the next folder"))
        self.assertEqual(source_fact_translation("sort files by size, descending"), "按大小降序排列文件")
        self.assertEqual(source_fact_translation("keep folders below files"), "文件夹始终排在文件后面")
        self.assertEqual(source_fact_translation("sign out of this device"), "在此设备上退出登录")
        self.assertEqual(source_fact_translation("duplicate tab"), "复制标签页")
        self.assertEqual(source_fact_translation("power saving mode turns on when battery falls below 7.5%"),
                         "电量低于 7.5% 时，省电模式会开启")
        self.assertIsNone(source_fact_translation("power saving mode turns on when battery rises above 20%"))

    def test_save_path_languages_and_backup_scope(self):
        saved = ("The document is saved under its path and name on the current local data medium or network "
                 "drive or on the Internet, overwriting any file of the same name.")
        self.assertEqual([value for _, _, value in web_relation_spans(saved)],
                         ["该文档按原路径和原名称保存到当前本地存储介质、网络驱动器或互联网，并覆盖同名文件"])
        variant = "The file will be saved under its existing path and filename on a local drive or on the Internet."
        self.assertEqual([value for _, _, value in web_relation_spans(variant)],
                         ["该文件将按原路径和原名称保存到本地驱动器或互联网"])
        self.assertFalse(web_relation_spans(saved.replace("under its path and name", "at a new path")))
        self.assertIn("英语和西班牙语两种语言", {part for _, _, part in web_relation_spans(
            "Information and resources in both English and Spanish.")})
        scope = "Files in the Temporary folder are excluded, but everything in Documents and Pictures is included."
        self.assertIn("「临时」文件夹中的文件不纳入备份，但「文档」和「图片」中的所有内容都会备份",
                      {part for _, _, part in web_relation_spans("Review your backup. " + scope)})
        self.assertFalse(web_relation_spans(scope))
        self.assertEqual(source_fact_translation("dismiss all reminders"), "关闭所有提醒")

    def test_bilingual_resource_caption_keeps_provider(self):
        lead = "Cars can heat up quickly in the sun. "
        caption = ("Information and resources in both English and Spanish from the National Highway Traffic\n"
                   "Safety Administration")
        target = "美国国家公路交通安全管理局提供英语和西班牙语的信息和资源"
        self.assertIn((len(lead), len(lead) + len(caption), target), web_relation_spans(lead + caption + "."))
        self.assertIn("Harbor City Library 提供法语和德语的指南", [value for _, _, value in web_relation_spans(
            "Guidance in both French and German from Harbor City Library.")])
        for unrelated in (
            "We borrowed " + caption,
            caption.replace("Traffic\nSafety", "Traffic\n\nSafety"),
            caption + " are no longer available.",
            caption.replace("from the", "and from the"),
        ):
            with self.subTest(unrelated=unrelated):
                self.assertEqual(["英语和西班牙语两种语言"], [value for _, _, value in web_relation_spans(unrelated)])

    def test_energy_crowdsourcing_keeps_providers_attached_to_the_collection(self):
        source = "Linked energy information on hundreds of topics crowdsourced from industry and government agencies."
        reply = candidate_translation(None, None, source, "fast", lambda *args, **kwargs: self.fail("Unexpected model call"))
        self.assertEqual("stop", reply["finish"])
        self.assertIn("通过众包从业界和政府机构征集的相互关联的能源信息，涵盖数百个主题", reply["text"])
        variant = "Energy data about thousands of topics\ncrowdsourced from government agencies."
        self.assertIn("通过众包从政府机构征集的能源数据，涵盖数千个主题",
                      {value for _, _, value in web_relation_spans(variant)})
        self.assertFalse(web_relation_spans(source.replace("industry and government agencies", "users")))

    def test_map_community_builds_the_project_and_maintains_worldwide_data(self):
        source = ("OpenStreetMap is built by a community of mappers that contribute and maintain data about "
                  "roads, trails, cafés, railway stations, and much more, all over the world.")
        reply = candidate_translation(None, None, source, "fast", lambda *args, **kwargs: self.fail("Unexpected model call"))
        self.assertEqual("stop", reply["finish"])
        self.assertIn("OpenStreetMap 由地图绘制者社群共同创建，成员贡献并维护全球各地的道路、步道、咖啡馆、火车站等相关数据",
                      reply["text"])
        variant = source.replace("mappers that", "people like you who").replace("maintain data", "maintain\nmapping data")
        self.assertIn("OpenStreetMap 由和你一样的社区成员共同创建，成员贡献并维护全球各地的道路、步道、咖啡馆、火车站等相关地图数据",
                      {value for _, _, value in web_relation_spans(variant)})
        self.assertFalse(web_relation_spans(source.replace("contribute and maintain", "download")))


if __name__ == "__main__":
    unittest.main()
