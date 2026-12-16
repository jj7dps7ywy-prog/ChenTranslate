import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fidelity_checks import check_fidelity, counted_year_offsets


class CountedYearsTests(unittest.TestCase):
    def test_group_sizes_and_direction(self):
        for source, target in (
            ("Three score and eight years later, the archive reopened.", "六十八年后，档案馆重新开放。"),
            ("The mill closed two dozen years ago.", "这座磨坊于二十四年前关闭。"),
            ("It was rebuilt fivescore years earlier.", "早在一百年前就重建了。"),
            ("One score and two years ago.", "二十二年以前。"),
        ):
            with self.subTest(source=source):
                self.assertTrue(list(counted_year_offsets(source)))
                self.assertFalse(check_fidelity(source, target))

    def test_incorrect_number_missing_duration_and_direction(self):
        source = "Three-score and six years later, the bridge reopened."
        for target in ("六年后重新开放。", "桥梁重新开放了。", "66 年前重新开放。"):
            with self.subTest(target=target):
                self.assertIn("counted_years", [issue.code for issue in check_fidelity(source, target)])

    def test_score_in_a_label_and_literal_is_untouched(self):
        self.assertFalse(list(counted_year_offsets("The score was four years ago.")))
        self.assertFalse(list(counted_year_offsets("Keep `three score years ago` exactly.")))
