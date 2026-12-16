"""Check conservative source segmentation without loading a translation model."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from translation_structure import Chunk, split_at_known_clauses, split_source, stitch_translations


class TranslationStructureTests(unittest.TestCase):
    def test_sentences_do_not_break_names_decimals_or_embedded_text(self):
        examples = (
            ("Meet Dr. Smith. Open the dialog.", ("Meet Dr. Smith.", "Open the dialog.")),
            ("Set precision to 3.14. Keep at least 80%.", ("Set precision to 3.14.", "Keep at least 80%.")),
            ("Use the U.S. address. Open the next dialog.", ("Use the U.S. address.", "Open the next dialog.")),
            ("Review the docs.[21] Apply the update.", ("Review the docs.[21]", "Apply the update.")),
            ("Check (Advanced (Folder), Disabled. Continue when ready). Apply the change.",
             ("Check (Advanced (Folder), Disabled. Continue when ready).", "Apply the change.")),
        )
        for text, expected in examples:
            with self.subTest(text=text):
                chunks = split_source(text)
                sections = tuple(text[chunk.start:chunk.end] for chunk in chunks)
                self.assertEqual(sections, expected)
                self.assertEqual(stitch_translations(text, chunks, sections), text)

    def test_numbered_menu_preserves_heading_prefixes_and_windows_newlines(self):
        text = "Graphic Settings:\r\n\r\n  (i) Open the window.\r\n  (ii) Select the display.\r\n"
        chunks = split_source(text)
        self.assertEqual([chunk.heading for chunk in chunks], [None, "Graphic Settings:", "Graphic Settings:"])
        self.assertEqual(
            stitch_translations(text, chunks, ("图形设置：", "打开窗口。", "选择显示器。")),
            "图形设置：\r\n\r\n  (i) 打开窗口。\r\n  (ii) 选择显示器。\r\n",
        )
        for first, second in (("0.", "1."), ("1)", "2)"), ("-", "-")):
            text = f"{first} Open the app.\n\n{second} Close the window."
            chunks = split_source(text)
            self.assertEqual(stitch_translations(text, chunks, ("打开应用。", "关闭窗口。")),
                             f"{first} 打开应用。\n\n{second} 关闭窗口。")

    def test_paragraphs_keep_actual_separator(self):
        source = "Press Enter.\r\n  \r\nLeave the dialog open."
        chunks = split_source(source)
        self.assertEqual(stitch_translations(source, chunks, ("按回车键。", "让对话框保持打开。")),
                         "按回车键。\r\n  \r\n让对话框保持打开。")
        source = "Go first. Run second. Jump third. Climb fourth. Select fifth."
        self.assertEqual(len(split_source(source, max_chunks=2)), 2)

    def test_document_splits_an_oversized_paragraph_without_breaking_protected_text(self):
        first = "The preliminary notes are ready."
        sentences = [
            "Researchers inspected the paintings and recorded the condition in the catalogue.",
            "The curator photographed the surfaces in a private studio.",
            "The conservator compared the new photographs to the original collection records.",
            "The workshop printed a summary for members of the public.",
        ]
        source = first + "\r\n\r\n" + " ".join(sentences)
        start = source.index("private studio")
        end = source.index("compared")
        chunks = split_source(source, [(start, end, source[start:end])], max_chunks=4, target_chars=155)
        texts = [source[chunk.start:chunk.end] for chunk in chunks]
        self.assertEqual(texts, [first, sentences[0], " ".join(sentences[1:3]), sentences[3]])
        self.assertEqual(stitch_translations(source, chunks, texts), source)

    def test_uncertain_or_protected_spans_stay_together(self):
        sources = (
            "Do not remove the device. Unless the light is green.",
            "Do not remove the device. Select its replacement.",
            "Install from https://example.com. Open the next dialog.",
            "1. Open the app.\n\n   2. Close the window.",
            "1. Open the app.\n\n1. Close the window.",
            "Press Enter...\n\nLeave the dialog open.",
            "Do not replace:\n\nThe red handle.",
            "Set the value to `x +\n\nf(y). Wrap()`.",
            "Open the log (This is important. Record whatever is needed.",
        )
        for text in sources:
            with self.subTest(text=text):
                self.assertEqual(split_source(text), ())
        self.assertEqual(split_source("Open the app. Close the window.", [(8, 18, "protected")]), ())
        self.assertEqual(split_source("1. Open the app.\n2. Close the window.", [(0, 2, "guard")]), ())

    def test_stitch_requires_complete_ordered_translation(self):
        source = "Press Enter. Leave the dialog open."
        chunks = split_source(source)
        with self.assertRaises(ValueError):
            stitch_translations(source, chunks, ("按回车。",))
        with self.assertRaises(ValueError):
            stitch_translations(source, chunks, ("按回车。", "  "))
        with self.assertRaises(ValueError):
            stitch_translations(source, (chunks[0], Chunk(3, 8)), ("按回车。", "保持打开。"))

    def test_grounded_steps_keep_sequence_without_decoding_the_actions(self):
        source = "The panel is ready. Then Press the blue button. Do not reset the counter. The indicator flashes."
        fixed = ("Press the blue button", "Do not reset the counter")
        spans = [(source.index(key), source.index(key) + len(key), target)
                 for key, target in zip(fixed, ("按下蓝色按钮", "请勿重置计数器"))]
        plan = split_at_known_clauses(source, spans)
        self.assertEqual([source[chunk.start:chunk.end] for chunk, _ in plan], [
            "The panel is ready.", "Then Press the blue button", "Do not reset the counter", "The indicator flashes.",
        ])
        self.assertEqual([target for _, target in plan], [None, "接着按下蓝色按钮", "请勿重置计数器", None])

        dependent = source.replace("The indicator flashes.", "It then flashes.")
        self.assertEqual(split_at_known_clauses(dependent, spans), ())


if __name__ == "__main__":
    unittest.main()
