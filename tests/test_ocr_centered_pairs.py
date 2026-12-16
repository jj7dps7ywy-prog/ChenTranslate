"""Regression controls for OCR ordering of adjacent centered labels."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from english_ocr import TextBox, combine_rows


PAUSE_ROWS = (
    [(17, 61, 98, 77, "Advancements"), (135, 60, 193, 78, "Statistics")],
    [(17, 84, 100, 102, "Give Feedback"), (127, 84, 200, 103, "Rieport Bugs")],
    [(16, 109, 97, 127, "Mod Settings..."), (144, 107, 183, 128, "Mods")],
    [(30, 132, 85, 151, "Options.."), (128, 132, 200, 150, "Open to LAN")],
)


def lines(rows):
    return [line.text for line in combine_rows([[TextBox(*box) for box in row] for row in rows])]


class CenteredPairs(unittest.TestCase):
    def test_pause_rows_keep_both_cells_at_small_scale(self):
        self.assertEqual(lines(PAUSE_ROWS), [
            "Advancements\tStatistics", "Give Feedback\tRieport Bugs", "Mod Settings...\tMods",
            "Options..\tOpen to LAN",
        ])

    def test_single_close_pair_does_not_change_existing_threshold(self):
        self.assertEqual(lines(PAUSE_ROWS[:1]), ["Advancements Statistics"])
        self.assertEqual(lines(PAUSE_ROWS[2:3]), ["Mod Settings...\tMods"])

    def test_dense_prose_wrap_is_not_treated_as_a_menu(self):
        # Keep the original centered geometry so only the sentence evidence differs.
        prose = (("This profile", "continues below"), ("The settings", "only affect display"),
                 ("These values", "are stored locally"))
        rows = [[(*box[:4], fragment) for box, fragment in zip(row, text)]
                for row, text in zip(PAUSE_ROWS, prose)]
        self.assertEqual(lines(rows), [
            "This profile continues below", "The settings only affect display", "These values\tare stored locally",
        ])

    def test_sparse_captions_do_not_establish_a_control_group(self):
        rows = [[(left, top + 62 * index, right, bottom + 62 * index, text)
                 for left, top, right, bottom, text in row] for index, row in enumerate(PAUSE_ROWS)]
        self.assertEqual(lines(rows), [
            "Advancements Statistics", "Give Feedback Rieport Bugs", "Mod Settings...\tMods",
            "Options.. Open to LAN",
        ])


if __name__ == "__main__":
    unittest.main()
