"""Check the order of whole and split translation without loading either model."""

from pathlib import Path
import re
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from candidate_layout import literal_spans
from model_fidelity import protected_spans, translation_token_budget, verified_translation
from offline_models import candidate_translation
from source_fact_spans import source_fact_translation
from translation_structure import split_source


SOURCE = ("The route starts at the Harbor Dome. Mei will carry the spare antenna. "
          "Once everyone arrives, stay close to the platform and wait for Mei. The meeting is at 7:00 p.m.")


class ParagraphContextTests(unittest.TestCase):
    def test_fast_tries_a_glossary_before_repeating_literal_abbreviations(self):
        source = ("The manual describes how local I/O behaves during normal operation. "
                  "The guide explains the surrounding architecture and gives practical advice about reviewing the "
                  "individual components while readers are planning their own project with shared I/O.")
        spans = [(*match.span(), "I/O") for match in re.finditer("I/O", source)]
        text = "本手册介绍本地 I/O 的常规行为，并提供针对共享 I/O 项目的建议。"
        decode = Mock(return_value={"text": text, "finish": "stop", "wall_ms": 15})
        reply = verified_translation(None, None, source, source, spans, policy="fast", decoder=decode)
        decode.assert_called_once()
        self.assertEqual(decode.call_args.args[2], source)
        self.assertIn("'I/O' → 'I/O'", decode.call_args.kwargs["instructions"][0])
        self.assertEqual(reply["text"], text)

    def test_fast_can_recover_an_api_paragraph_after_protected_attempts_fail(self):
        source = ("The guide starts with panel.open and shows how it fits into a typical application. "
                  "The remaining discussion covers choosing an appropriate panel layout and provides examples "
                  "of managing application controls. Use show to make the panel visible.")
        spans = [(*match.span(), match[0]) for match in re.finditer(r"panel\.open|\bshow\b", source)]
        text = "本指南介绍 panel.open 以及面板布局。使用 show 显示面板。"
        incomplete = {"text": "", "finish": "length", "wall_ms": 15}
        decode = Mock(side_effect=[incomplete, incomplete, {"text": text, "finish": "stop", "wall_ms": 7}])
        reply = verified_translation(None, None, source, source, spans, policy="fast", decoder=decode)
        self.assertEqual(reply["text"], text)
        self.assertEqual(reply["wall_ms"], 37)
        self.assertIn("ZXQCODE0001ZX", decode.call_args_list[0].args[2])
        self.assertEqual(decode.call_args_list[-1].args[2], source)

    def translate(self, source=SOURCE, policy="quality", *, fail_full=False):
        terms = (("Harbor Dome", "港口穹顶"), ("antenna", "天线"), ("7:00", "7:00"))
        spans = []
        for phrase, target in terms:
            start = source.index(phrase)
            spans.append((start, start + len(phrase), target))
        calls = []

        def decode(port, key, text, limit, **options):
            calls.append((text, options))
            if fail_full and limit == translation_token_budget(source):
                return {"text": "", "finish": "length", "wall_ms": 1}
            markers = re.findall(r"ZXQCODE\d+ZX|\[X\d+\]", text)
            output = "译文" + " ".join(markers)
            return {"text": output, "finish": "stop", "wall_ms": 1}

        reply = verified_translation(None, None, source, source, spans, policy=policy, decoder=decode)
        return reply, calls, split_source(source, spans, max_chunks=3)

    def test_quality_translates_compact_paragraph_in_one_call(self):
        reply, calls, chunks = self.translate()
        self.assertGreaterEqual(len(chunks), 2)
        self.assertEqual(reply["finish"], "stop")
        self.assertEqual(len(calls), 1)
        text, options = calls[0]
        expected = SOURCE.replace("Harbor Dome", "ZXQCODE0001ZX").replace("antenna", "ZXQCODE0002ZX")
        expected = expected.replace("7:00", "ZXQCODE0003ZX")
        self.assertEqual(text, expected)
        self.assertEqual(options, {"preserve_markers": False})

    def test_quality_splits_after_incomplete_whole_translation(self):
        reply, calls, chunks = self.translate(fail_full=True)
        self.assertEqual(reply["finish"], "stop")
        self.assertTrue(reply["verification"]["split_attempted"])
        self.assertFalse(reply["verification"]["split_first"])
        self.assertEqual(len(calls), 3 + len(chunks))
        self.assertNotIn("heading", calls[0][1])
        for _, options in calls[-len(chunks):]:
            self.assertEqual(options, {"heading": None, "preserve_markers": False})

    def test_quality_keeps_a_wrapped_ocr_paragraph_together(self):
        source = SOURCE.replace("will carry", "will\ncarry")
        reply, calls, chunks = self.translate(source)
        self.assertGreaterEqual(len(chunks), 2)
        self.assertEqual(reply["finish"], "stop")
        self.assertEqual(len(calls), 1)
        self.assertIn("will\ncarry", calls[0][0])

    def test_quality_splits_after_incomplete_wrapped_translation(self):
        source = SOURCE.replace("will carry", "will\ncarry")
        reply, calls, chunks = self.translate(source, fail_full=True)
        self.assertGreaterEqual(len(chunks), 2)
        self.assertEqual(reply["finish"], "stop")
        self.assertTrue(reply["verification"]["split_attempted"])
        self.assertFalse(reply["verification"]["split_first"])
        self.assertEqual(len(calls), 3 + len(chunks))

    def test_fast_split_recovery_uses_existing_decoder_arguments(self):
        reply, calls, chunks = self.translate(policy="fast", fail_full=True)
        self.assertEqual(reply["finish"], "stop")
        self.assertTrue(reply["verification"]["split_attempted"])
        self.assertEqual(len(calls), 3 + len(chunks))
        for _, options in calls[-len(chunks):]:
            self.assertEqual(options, {"heading": None, "preserve_markers": False})

    def test_long_fast_translation_keeps_verified_first_paragraph_and_rejects_wrong_units(self):
        first = ("The archive contains background reading for the workshop. " * 7).strip()
        second = ("Participants should keep the browser open during the check. " * 6).strip()
        second += " The measured success rate is 98%."
        source = first + "\n\n" + second
        def decode(port, key, chunk, limit, **options):
            if chunk == first:
                return {"text": "归档中有研讨会的背景阅读资料。", "finish": "stop", "wall_ms": 500.0}
            return {"text": "测试期间请保持浏览器开启，成功率为 89%。", "finish": "stop", "wall_ms": 500.0}

        decoder = Mock(side_effect=decode)
        reply = verified_translation(None, None, source, source, (), policy="fast", decoder=decoder,
                                     keep_partial=True, include_alignment=True)
        self.assertEqual((reply["finish"], reply["text"]),
                         ("partial", "归档中有研讨会的背景阅读资料。\n\n" + second))
        self.assertEqual(reply["aligned"], {first: "归档中有研讨会的背景阅读资料。"})
        self.assertEqual(reply["verified_text"], "归档中有研讨会的背景阅读资料。")
        self.assertEqual(reply["verified_blocks"], [{"source": first, "text": "归档中有研讨会的背景阅读资料。"}])
        self.assertEqual((reply["preserved_blocks"], reply["failed_blocks"]), (0, 1))
        self.assertEqual([call.args[2] for call in decoder.call_args_list[:2]], [first, second])

    def test_long_document_keeps_translated_paragraph_when_later_paragraphs_time_out(self):
        first = "The museum has arranged a private viewing for visitors interested in the history of the local railway."
        later = ["Visitors should read the accompanying curator's notes about the collection of historical maps. " *
                 n for n in (2, 3, 4, 5, 6)]
        source = "\n\n".join([first, *(item.strip() for item in later)])
        def decode(port, key, chunk, limit, **options):
            if chunk == first:
                return {"text": "博物馆为想了解当地铁路历史的访客安排了专场参观。", "finish": "stop", "wall_ms": 100}
            return {"text": "", "finish": "timeout", "wall_ms": 0}
        decoder = Mock(side_effect=decode)
        reply = verified_translation(None, None, source, source, (), policy="fast", decoder=decoder,
                                     keep_partial=True, include_alignment=True)
        self.assertEqual((reply["finish"], reply["failed_blocks"]), ("partial", 5))
        self.assertEqual(reply["verified_blocks"][0]["source"], first)
        self.assertTrue(all(call.args[2] != source for call in decoder.call_args_list))

    def test_long_fast_translation_keeps_quoted_language_examples_in_context(self):
        first = ("The archive contains background reading for the workshop. " * 7).strip()
        second = ('The phrase "once upon a time" introduces the examples. ' * 6).strip()
        source = first + "\n\n" + second
        decoder = Mock(return_value={"text": "起始语是 once upon a time。", "finish": "stop", "wall_ms": 500.0})
        reply = verified_translation(None, None, source, source, (), policy="fast", decoder=decoder,
                                     keep_partial=True)
        self.assertEqual(reply["finish"], "stop")
        self.assertEqual(decoder.call_args.args[2], source)
        decoder.assert_called_once()

    def test_quality_keeps_split_first_for_multiple_paragraphs(self):
        source = SOURCE.replace("Dome. Mei", "Dome.\r\n\r\nMei")
        reply, calls, chunks = self.translate(source)
        self.assertTrue(reply["verification"]["split_first"])
        self.assertEqual(len(calls), len(chunks))
        self.assertIn("\r\n\r\n", reply["text"])

    def test_document_retries_missing_literals_only_after_the_first_pass(self):
        first = ("The archive contains background reading for the workshop. " * 7).strip() + " [23]"
        second = ("Please leave the session open while participants review the notes. " * 7).strip()
        third = ("Audience members can request a written transcript after the session. " * 6).strip()
        source = "\n\n".join((first, second, third))
        spans = literal_spans(source)
        complete = "资料库包含研讨会的背景读物。"
        translations = (
            complete,
            "参与者核对自己的笔记期间，请保持会议开启。",
            "听众可在会议结束后申请书面记录。",
            complete + " ZXQCODE0001ZX",
        )

        decoder = Mock(side_effect=[{"text": text, "finish": "stop", "wall_ms": 25} for text in translations])
        reply = verified_translation(None, None, source, source, spans, policy="fast", decoder=decoder,
                                     keep_partial=True)
        self.assertEqual([call.args[2] for call in decoder.call_args_list], [
            first, second, third, first.replace("[23]", "ZXQCODE0001ZX"),
        ])
        self.assertEqual(reply["text"], "\n\n".join([complete + " [23]", *translations[1:3]]))
        self.assertEqual((reply["finish"], reply["wall_ms"]), ("stop", 100))

    def test_document_preserves_the_original_for_an_incomplete_block(self):
        first = ("The archivist catalogued the materials by country, language and year, while researchers added "
                 "summaries for references with unusual provenance and copied additional notes before filing. "
                 "Several contributors travelled across the region to verify descriptions and gather accounts "
                 "from local communities. The resulting catalogue is freely downloadable from the library website.")
        second = ("The museum has arranged a private viewing for visitors interested in the railway. " * 5).strip()
        third = ("Printed handouts will be available at the entrance before the lecture. " * 6).strip()
        source = "\n\n".join((first, second, third))
        complete = "博物馆为想了解铁路历史的访客安排了专场参观。"
        decoder = Mock(side_effect=[
            {"text": "已有目录。", "finish": "stop", "wall_ms": 25},
            {"text": complete, "finish": "stop", "wall_ms": 25},
            {"text": "", "finish": "timeout", "wall_ms": 100},
        ])
        reply = verified_translation(None, None, source, source, (), policy="fast", decoder=decoder,
                                     keep_partial=True, include_alignment=True)
        self.assertEqual((reply["finish"], reply["failed_blocks"]), ("partial", 2))
        self.assertEqual(reply["text"], "\n\n".join((first, complete, third)))
        self.assertEqual(reply["verified_blocks"], [{"source": second, "text": complete}])
        self.assertEqual(decoder.call_count, 3)

    def test_semantic_retry_reuses_the_marker_variant_that_survived(self):
        source = "The report from the public archive states that 98% of samples passed."
        name = "public archive"
        spans = [(source.index(name), source.index(name) + len(name), "公共档案馆")]
        decoder = Mock(side_effect=[
            {"text": "该报告指出，通过率为 98%。", "finish": "stop", "wall_ms": 10},
            {"text": "[X1] 的报告指出，89% 的样本通过了测试。", "finish": "stop", "wall_ms": 10},
            {"text": "[X1] 的报告指出，98% 的样本通过了测试。", "finish": "stop", "wall_ms": 10},
        ])
        reply = verified_translation(None, None, source, source, spans, policy="fast", decoder=decoder)
        self.assertEqual(reply["text"], "公共档案馆 的报告指出，98% 的样本通过了测试。")
        self.assertIn("ZXQCODE0001ZX", decoder.call_args_list[0].args[2])
        self.assertEqual(decoder.call_args_list[1].args[2], decoder.call_args_list[2].args[2])
        self.assertTrue(decoder.call_args_list[2].kwargs["instructions"])
        self.assertEqual(reply["verification"]["remaining"], [])

    def test_prose_em_dash_does_not_turn_a_conjunction_into_a_literal_flag(self):
        source = "We reached a conclusion.--Which of these proposals is feasible?"
        text = "我们得出了结论。——这些提案中哪一个可行？"
        decoder = Mock(return_value={"text": text, "finish": "stop", "wall_ms": 10})
        reply = candidate_translation(None, None, source, "fast", decoder)
        decoder.assert_called_once()
        self.assertEqual(decoder.call_args.args[2], source)
        self.assertEqual((reply["finish"], reply["text"]), ("stop", text))

        source = "Select the tool by passing --Which before the input path."
        text = "在输入路径前加上 --Which 来选择工具。"
        decoder = Mock(side_effect=[
            {"text": "输入路径来选择工具。", "finish": "stop", "wall_ms": 10},
            {"text": text.replace("--Which", "ZXQCODE0001ZX"), "finish": "stop", "wall_ms": 10},
        ])
        reply = candidate_translation(None, None, source, "fast", decoder)
        self.assertIn("ZXQCODE0001ZX", decoder.call_args.args[2])
        self.assertEqual((reply["finish"], reply["text"]), ("stop", text))


class ScaledCurrencyTests(unittest.TestCase):
    def test_both_tiers_keep_the_total_and_allocated_amount_roles(self):
        cases = (
            ("The proposal sets aside $2.4 million for repairs from a total budget of $8 million.",
             "该提案从 800 万美元的总预算中拨出 240 万美元用于维修。"),
            ("This plan allocates USD 1.2 billion for training from a total budget of US$5 billion.",
             "这项计划从 50 亿美元的总预算中拨出 12 亿美元用于培训。"),
        )
        decoder = Mock(side_effect=AssertionError("Source-derived allocation should not require a decoder."))
        for tier in ("fast", "quality"):
            for source, expected in cases:
                with self.subTest(tier=tier, source=source):
                    reply = candidate_translation(None, None, source, tier, decoder)
                    self.assertEqual((reply["finish"], reply["text"]), ("stop", expected))
        decoder.assert_not_called()

    def test_partial_amounts_do_not_override_numeric_bounds_or_become_versions(self):
        source = "With v2.4, revenue was strictly above $1.45 billion and profit was $4.2 million."
        self.assertEqual([value for _, _, value in literal_spans(source)], ["v2.4"])
        self.assertEqual([value for _, _, value in protected_spans(source)], ["严格高于 14.5 亿美元", "420 万美元"])

    def test_allocation_rule_requires_an_asserted_allocation(self):
        budget = "the proposal sets aside $2.4 million for repairs from a total budget of $8 million"
        self.assertIsNone(source_fact_translation("if " + budget))
        self.assertIsNone(source_fact_translation(budget + " as long as the board approves"))
        self.assertIsNone(source_fact_translation(budget.replace("sets aside", "does not set aside")))


if __name__ == "__main__":
    unittest.main()
