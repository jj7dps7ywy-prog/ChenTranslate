import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fidelity_checks import check_fidelity
from model_fidelity import protected_spans
from source_technical_spans import technical_spans
from translation_structure import split_at_known_clauses


def terms(source):
    return {text for _, _, text in technical_spans(source)}


class TechnicalSourceFidelity(unittest.TestCase):
    def test_mod_title_and_addon_relationship_require_metadata(self):
        card = ("Create: Rails for Valleys\nVersion: 2.0.1\nMod ID: valley_rails State: loaded\n"
                "License: MIT\nCreate add-on: Build rail bridges.")
        self.assertTrue({"Create: Rails for Valleys", "Create 扩展"} <= terms(card))
        self.assertFalse(terms(card.replace("Mod ID:", "Article ID:")))

    def test_command_palette_context_length_and_export_scope(self):
        self.assertIn("命令面板", terms("Open the command palette."))
        self.assertIn("最大上下文长度：8,192 个词元", terms("Maximum context length: 8,192 tokens"))
        self.assertFalse(terms("An API key is a token."))
        sample = "The export includes only visible rows; hidden rows are excluded."
        self.assertIn("导出结果只包含可见行，隐藏行不会导出", terms(sample))
        self.assertIn("先用新模型重建索引，再用重建后的索引比对新查询",
                      terms("Rebuild the index with the new model before comparing new queries against it."))

    def test_array_pairs_iterable_and_autograd_type_are_preserved(self):
        numpy = "NumPy operations are usually done on pairs of arrays on an element-by-element basis."
        self.assertEqual(terms(numpy), {"NumPy 通常对成对数组进行逐元素运算"})
        loader = "The torch.utils.data.DataLoaderclass represents a Python\niterable over a dataset."
        self.assertEqual(terms(loader), {"torch.utils.data.DataLoader 类", "一个可遍历数据集的 Python 可迭代对象"})
        autograd = "When defining a custom Python Function, use save_for_backward() and saved_tensors."
        self.assertIn("Function", terms(autograd))
        self.assertNotIn("Function", terms("When defining a custom Python Function, add a docstring."))

    def test_cosine_similarity_keeps_the_same_model_requirement(self):
        source = "Compare vectors using cosine similarity only after confirming both vectors come from the same model."
        self.assertEqual(terms(source), {"只有确认这些向量来自同一个模型后，才能用余弦相似度比较"})

    def test_key_remapping_and_plot_command_keep_exact_names(self):
        remap = "Remap a key\nInsert toIME Non-Convert"
        self.assertIn("Insert 键 → IME Non-Convert 键", terms(remap))
        self.assertFalse(terms("Create a desktop shortcut for the file."))
        self.assertIn("show", terms("With Matplotlib, use show to display the figure."))
        self.assertIn("show", terms("With Matplotlib, use show to\n\ndisplay the figure."))
        self.assertFalse(terms("Put on a show to display the figure."))
        self.assertIn("DBSCAN", terms("sklearn.cluster exposes DBscAN."))

    def test_scikit_learn_preserves_the_heading_and_qualified_paths(self):
        source = ("Input data One important thing to note is that the algorithms implemented in this module can take "
                  "different kinds of matrix as input. These can be obtained from the classes in the "
                  "sklearn.feature_extraction module. For AffinityPropagation, SpectralClustering and DBscAN "
                  "one can also input similarity matrices. These can be obtained from the functions in the "
                  "sklearn. metrics.pairwise module.")
        self.assertEqual({target for _, _, target in protected_spans(source)},
                         {"输入数据", "sklearn.feature_extraction", "DBSCAN", "sklearn.metrics.pairwise"})
        self.assertFalse(terms("Input data from the DBscAN file."))
        self.assertFalse(terms("Read about sklearn. Next, choose a project."))

    def test_matplotlib_commands_and_rust_explanation_keep_distinct_roles(self):
        source = ("The simplest way of creating a Figure with an Axes is using pyplot.subplots. "
                  "We can then use Axes.plot to draw some data on the Axes, and show to\n\ndisplay the figure:")
        self.assertEqual(terms(source), {"pyplot.subplots", "Axes.plot", "show"})
        source = ("Let's explore how and why Rust encourages you to favor immutability and why sometimes you might "
                  "want to opt out.")
        self.assertEqual(terms(source), {"Rust 如何以及为何鼓励你优先采用不可变设计，以及为何有时可以选择让变量可变"})
        self.assertFalse(terms("Let's explore why Rust encourages you to favor immutability."))
        self.assertIn("AI 可能出错。OpenAI 条款 | OpenAI 隐私",
                      terms("Al can make mistakes. OpenAl Terms | OpenAl Privacy"))
        self.assertFalse(terms("Read the OpenAL documentation."))

    def test_remap_destination_types_and_application_scope_survive(self):
        source = ("Remap a shortcut Remap shortcuts to other shortcuts, keys or text snippets for all or specific "
                  "applications\t0")
        self.assertIn("将快捷键重映射为其他快捷键、按键或文本片段，适用于所有或指定应用",
                      {target for _, _, target in protected_spans(source)})
        self.assertIn("将按键重映射为其他按键、快捷键或文本",
                      terms("Remap keys to other keys, shortcuts or text."))
        self.assertFalse(terms("Create desktop shortcuts to other files."))

    def test_audio_export_and_browser_states(self):
        audio = "Export the recording as an uncompressed copy. Soloed tracks are included."
        self.assertEqual(terms(audio), {"未压缩的副本", "处于独奏状态的音轨"})
        self.assertFalse(terms("Export the recording as a losslessly compressed copy."))
        self.assertEqual(terms("This tab was put to sleep to save memory."),
                         {"该标签页已进入休眠以节省内存"})
        self.assertFalse(terms("This tab was closed to save memory."))
        audio_range = ("Check the range marked by the two handles. Only the audio between them will be exported, "
                       "even if other tracks remain visible on the timeline.")
        self.assertIn("即使时间轴上还有其他音轨，也只会导出两个手柄之间的音频", terms(audio_range))
        self.assertIn("静音的音轨不会导出，处于独奏状态的音轨则正常导出",
                      terms("Export the audio. Muted tracks are excluded, while soloed tracks are exported normally."))

    def test_training_layer_tokens_and_padding_targets(self):
        self.assertIn("解码器的第一层", terms("Keep training; unfreeze the first decoder layer."))
        self.assertIn("词元不一定等同于单词", terms("A token is not necessarily a word: a tokenizer can split a word."))
        self.assertFalse(terms("A token is not necessarily a word written on an arcade coin."))
        self.assertIn("将较短序列补齐到每批中最长序列的长度",
                      terms("Pad shorter sequences to the length of the longest sequence in each batch."))
        self.assertFalse(terms("Remove the longest sequence in the batch."))

    def test_retries_count_extra_attempts_and_exclude_malformed_requests(self):
        text = "Retry the request up to 3 times, with a delay between retries; do not retry malformed requests."
        self.assertEqual(terms(text), {"最多重试该请求 3 次，每次重试之间留出间隔", "请勿重试格式错误的请求"})
        self.assertFalse(terms("Do not retry the request up to 3 times."))

    def test_audiovisual_transcript_and_database_transaction(self):
        self.assertIn("转写文本", terms("Listen to the recording and review its transcript."))
        self.assertFalse(terms("The university issued a transcript."))
        self.assertIn("事务状态", terms("The SQL connection dropped before commit. Check the transaction status."))
        self.assertFalse(terms("Check your card transaction status."))

    def test_both_metrics_are_requested(self):
        source = "Evaluate retrieval. Report retrieval recall separately from answer accuracy."
        self.assertIn("将检索召回率与答案准确率分开报告", terms(source))
        self.assertIn("验证集", terms("Use the validation split for checkpoint selection after each training epoch."))
        self.assertIn("调优集", terms("Evaluate retrieval recall using passages outside the tuning set."))

    def test_final_evaluation_split_is_an_independent_rule(self):
        source = ("Keep the document IDs. The samples used for final evaluation must not appear in the tuning set. "
                  "Report answer accuracy separately from retrieval recall.")
        plan = split_at_known_clauses(source, protected_spans(source))
        self.assertIn("用于最终评估的样本不得出现在调优集中", [target for _, target in plan])
        self.assertFalse(terms("Samples used for final evaluation may appear in the training set."))

    def test_ui_assignment_and_method_identity(self):
        self.assertIn("data.pop()", terms("If no index is supplied, data. pop() takes the last item."))
        self.assertFalse(terms("See Fig. preview() below."))
        remap = 'Example of a remapping: Select Z and send "Ctrl+V", "Z" would be your "Select" and "Ctrl+V" would be your "To send" command.'
        self.assertEqual(terms(remap), {"重映射示例：选择 Z、发送 Ctrl+V 时，「选择」填 Z，「要发送」填 Ctrl+V"})
        self.assertFalse(terms(remap.replace('"Z" would', '"X" would')))

    def test_signed_temperature_and_an_actual_decline_are_distinct(self):
        source = "Temperature change: −2.3 °C over 14 minutes. The sensor was calibrated before the test."
        spans = protected_spans(source)
        self.assertIn("14 分钟内的温度变化：−2.3 °C", {value for _, _, value in spans})
        self.assertFalse(terms("The temperature fell 2.3 °C over 14 minutes."))

    def test_astronomy_and_instruction_have_grounded_scope(self):
        self.assertEqual(terms("The image shows the constellation Gemini."), {"双子座"})
        self.assertFalse(terms("Gemini is an AI assistant."))
        names = "Gemini, Google’s AI assistant, can answer a question about the Gemini constellation."
        self.assertEqual(terms(names), {"Gemini", "双子座"})
        source = "Translate the term based on the context, not as a company name."
        self.assertEqual(terms(source), {"请结合上下文翻译，不要译成公司名"})
        self.assertFalse(terms("Do not translate the term based on the context."))
        text = "The label has a different meaning here. " + source
        self.assertTrue(split_at_known_clauses(text, protected_spans(text)))

    def test_closed_technical_units_keep_their_scale_and_presence(self):
        source = "The transfer rate is 1.25 MiB/s."
        self.assertFalse(check_fidelity(source, "传输速率为 1.25 MiB/s。"))
        self.assertIn("unit_changed", {issue.code for issue in check_fidelity(source, "传输速率为 1.25 MB/s。")})
        self.assertIn("measurement_missing", {issue.code for issue in check_fidelity(source, "速率为 1.25。")})
        self.assertFalse(check_fidelity("Temperature is 3.5 °C.", "温度为 3.5 摄氏度。"))

    def test_digital_identity_roles_and_named_vessels_are_distinct(self):
        self.assertEqual(terms("For digital identity, the verifier checks the authenticator."), {"核验方", "认证器"})
        self.assertFalse(terms("The verifier checks this proof."))
        self.assertIn("HMS Endeavour", terms("They sailed on the HMS Endeavour, and later went ashore."))

    def test_data_collection_scope_threads_and_interface_are_grounded(self):
        self.assertIn("正在从 eth0 抓包", terms("Capturing from eth0"))
        self.assertFalse(terms("Capturing from a camera"))
        self.assertIn("42 个线程", terms("Tasks: 12, 42 thr; 2 running"))
        self.assertFalse(terms("42 thr per sample"))
        self.assertIn("无法要求在单次请求的范围之外也能观察到这些变化",
                      terms("We cannot require that these changes be observable outside a single request."))
        self.assertFalse(terms("These changes must be observable outside a single request."))

    def test_historical_horse_team_does_not_consume_independent_items(self):
        self.assertIn("6 匹马拉的马车", terms("They arrived in a coach and six."))
        self.assertFalse(terms("A carriage and four drivers were waiting outside."))

    def test_source_date_range_requires_both_unambiguous_dates(self):
        from screen_terms import event_date_spans
        self.assertEqual(event_date_spans("Closed Sep. 6–8, 2025."), [(7, 21, "2025年9月6日至8日")])
        self.assertFalse(event_date_spans("Closed Feb. 29–31, 2025."))
        self.assertFalse(event_date_spans("Closed Sep. 68, 2025."))
        self.assertIn("unreadable_calendar_day",
                      {issue.code for issue in check_fidelity("Closed Sep. 68, 2025.", "2025年9月68日关闭。")})

    def test_foreign_glyphs_can_survive_if_in_source(self):
        self.assertEqual([issue.code for issue in check_fidelity("Power settings", "电源 절약 设置")],
                         ["unexpected_script"])
        self.assertEqual(check_fidelity("Open ブラウザ", "打开 ブラウザ"), ())
        self.assertEqual(check_fidelity("Copy `가` exactly.", "原样复制 `가`。"), ())


if __name__ == "__main__":
    unittest.main()
