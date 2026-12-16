"""Exercise layout inference with synthetic boxes and visible row rules."""

from pathlib import Path
import sys
import unittest

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from english_ocr import TextBox, _EnglishOcr, reading_order


def label(left, top, width, text, height=16):
    return TextBox(left, top, left + width, top + height, text)


class OcrReadingOrder(unittest.TestCase):
    def test_table_keeps_naturally_lowercase_values_with_their_own_rows(self):
        values = ("0", "/usr/bin/merge", "sync", "/opt/local/notify")
        boxes = [
            box for index, value in enumerate(values)
            for box in (
                label(5, 12 + 14 * index, 41, f"job-{index}"),
                label(110, 12 + 14 * index, 17, "52"),
                label(180, 12 + 14 * index, 70, value),
            )
        ]
        boxes.append(label(6, 68, 41, "pending"))
        self.assertEqual(reading_order(boxes).splitlines(), [
            f"job-{index}\t52\t{value}" for index, value in enumerate(values)
        ] + ["pending"])

    def test_columns_begin_under_a_spanning_heading_and_keep_wrapped_labels(self):
        heading = label(5, 24, 510, "Service notifications")
        upper = label(10, 120, 102, "Annual rain")
        lower = label(10, 132, 45, "totals")
        boxes = [
            heading,
            label(10, 100, 82, "Coastal winds"), upper, lower,
            label(10, 152, 75, "Ice forecasts"), label(10, 172, 87, "Wave heights"),
            label(10, 192, 80, "River levels"),
            label(190, 100, 104, "Snow prospects"), label(190, 120, 70, "Cold fronts"),
            label(190, 140, 82, "Hail reports"), label(190, 160, 79, "Frost reports"),
            label(190, 180, 72, "Heating data"), label(190, 200, 74, "Field work"),
            label(370, 100, 101, "Fire outlook"), label(370, 120, 85, "Heat forecasts"),
            label(370, 140, 98, "Solar conditions"), label(370, 152, 60, "updates"),
            label(370, 172, 67, "Cold alerts"), label(370, 192, 76, "Emergency map"),
        ]
        layout = []
        blocks = reading_order(boxes, layout=layout).split("\n\n")
        self.assertEqual(blocks[0], "Service notifications")
        self.assertEqual(blocks[1].splitlines(), [
            "Coastal winds", "Annual rain totals", "Ice forecasts", "Wave heights", "River levels",
        ])
        self.assertTrue(blocks[2].startswith("Snow prospects\nCold fronts"))
        self.assertIn("Solar conditions updates", blocks[3])
        self.assertIn(("Annual rain totals", [upper, lower]), layout)

    def test_aligned_three_column_table_is_not_read_as_separate_lists(self):
        boxes = [label(3, 10, 490, "Current limits")]
        rows = [("Cloud", "Paused", "2.00"), ("Print", "Running", "30.50"),
                ("Proxy", "Stopped", "11.40"), ("Backup", "Paused", "21.00")]
        for index, row in enumerate(rows):
            boxes.extend(label(left, 65 + 20 * index, 70, text) for left, text in zip((4, 170, 334), row))
        self.assertEqual(reading_order(boxes).splitlines(), [
            "Current limits", *["\t".join(row) for row in rows],
        ])

    def test_sidebar_label_is_not_inserted_into_an_indented_field(self):
        boxes = [
            label(5, 10, 480, "Workspace options"),
            label(40, 47, 80, "Primary profile"), label(260, 47, 72, "Preview"),
            label(40, 68, 150, "Default storage: remote"),
            label(40, 90, 95, "Network options"),
            label(312, 107, 90, "Profile preview"),
            label(40, 112, 170, "Fallback: local storage,"),
            label(111, 125, 93, "remote backup"),
            label(40, 144, 130, "Restore defaults"),
            label(40, 183, 390, "Additional options apply to new profiles"),
        ]
        source = reading_order(boxes)
        self.assertIn("Fallback: local storage, remote backup\nRestore defaults", source)
        self.assertIn("\n\nPreview\nProfile preview\n\nAdditional options", source)

    def test_dividers_group_offset_cells_under_their_header(self):
        engine = _EnglishOcr.__new__(_EnglishOcr)
        engine.cv2, engine.np = cv2, np
        image = np.full((230, 372, 3), 255, np.uint8)
        for y in (40, 70, 112):
            image[y, 10:362] = 190
        columns = (12, 102, 182, 262)
        headers = [label(left, 48, 55, text)
                   for left, text in zip(columns, ("Name", "Input", "Format", "Enabled"))]
        records = [
            label(12, 77, 41, "Queue A"), label(102, 88, 58, "accept"), label(182, 87, 42, "JSON"),
            label(262, 88, 14, "☐", 12),
            label(12, 120, 41, "Queue B"), label(102, 130, 58, "reject"), label(182, 129, 42, "YAML"),
            label(262, 130, 14, "☑", 12),
        ]
        boxes = [label(12, 13, 290, "Review queues"), *headers, *records, label(12, 179, 48, "Add queue")]
        bands = engine.ruled_record_bands(image, boxes)
        self.assertEqual([(band.top, band.bottom) for band in bands], [(70, 112), (112, 154)])
        self.assertEqual(reading_order(boxes, ruled_bands=bands).splitlines(), [
            "Review queues", "Name\tInput\tFormat\tEnabled",
            "Queue A\taccept\tJSON\t☐", "Queue B\treject\tYAML\t☑", "Add queue",
        ])
        self.assertEqual(engine.ruled_record_bands(image, boxes[:5] + records[:4]), [])

    def test_recrop_requires_short_neighbor_ink_at_the_edges(self):
        engine = _EnglishOcr.__new__(_EnglishOcr)
        engine.np = np
        gray = np.full((26, 320), 255, np.uint8)
        gray[8:21, 30:116] = 50
        gray[:4, 10:38] = 60
        gray[-1, 10:35] = 60
        self.assertEqual(engine.trim_small_light_line(gray), slice(7, 22))
        gray[:4] = 255
        gray[2:6, 10:38] = 60
        self.assertIsNone(engine.trim_small_light_line(gray))


if __name__ == "__main__":
    unittest.main()
