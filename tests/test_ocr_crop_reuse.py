"""Cover exact recognizer reuse and request validation for changed screen crops."""

from pathlib import Path
import mmap
import struct
import sys
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from english_ocr import MAX_IMAGE_SIDE, PNG_HEADER, OcrError, TextBox, _EnglishOcr, read_english
from translate import TranslationError, ocr_request


class OcrCropReuse(unittest.TestCase):
    def setUp(self):
        detector, recognizer = Mock(), Mock()
        detector.get_inputs.return_value = [Mock()]
        recognizer.get_inputs.return_value = [Mock()]
        recognizer.get_modelmeta.return_value.custom_metadata_map = {"character": "A\nB"}
        self.engine = _EnglishOcr(cv2, np, detector, recognizer, None)

    def test_exact_crop_hits_but_low_contrast_change_and_shape_miss(self):
        frame = np.full((20, 36, 3), 108, dtype=np.uint8)
        crop = frame[:, 2:34]
        crop[4:16, 12] = 106
        copy = crop.copy()
        changed = copy.copy()
        changed[9, 12, 1] += 1

        with patch.object(self.engine, "_recognize_uncached", side_effect=[
            ("A", 0.93), ("B", 0.92), ("A", 0.83),
        ]) as infer:
            self.assertEqual(self.engine.recognize(crop), ("A", 0.93))
            self.assertEqual(self.engine.recognize(copy), ("A", 0.93))
            self.assertEqual(self.engine.recognize(changed), ("B", 0.92))
            self.assertEqual(self.engine.recognize(copy.reshape(16, 40, 3)), ("A", 0.83))
            self.assertEqual(infer.call_count, 3)

    def test_bounded_reuse_does_not_hold_failed_inference(self):
        crops = [np.full((20, 32, 3), value, dtype=np.uint8) for value in (100, 101, 102)]
        with patch("english_ocr.RECOGNITION_CACHE_SIZE", 2), patch.object(
            self.engine, "_recognize_uncached", side_effect=[
                OcrError("Recognition failed"), ("", 0.0), ("A", 0.9), ("B", 0.9), ("A", 0.9),
            ],
        ) as infer:
            with self.assertRaises(OcrError):
                self.engine.recognize(crops[0])
            self.assertEqual(self.engine.recognize(crops[0]), ("", 0.0))
            self.engine.recognize(crops[1])
            self.assertEqual(self.engine.recognize(crops[0]), ("", 0.0))
            self.engine.recognize(crops[2])
            self.assertEqual(self.engine.recognize(crops[0]), ("", 0.0))
            self.engine.recognize(crops[1])
            self.assertEqual(infer.call_count, 5)
            self.assertEqual(len(self.engine.recent_recognitions), 2)

    def test_fixed_batch_prefetch_keeps_original_shapes_pixels_and_cache_order(self):
        frame = np.random.default_rng(9).integers(0, 256, (40, 170, 3), dtype=np.uint8)
        boxes = [
            TextBox(0, 0, 32, 16), TextBox(0, 0, 170, 16), TextBox(35, 0, 80, 16),
            TextBox(0, 0, 12, 40), TextBox(0, 17, 38, 37),
            TextBox(47, 17, 99, 37), TextBox(99, 17, 150, 37),
        ]
        probabilities = np.zeros((4, 2, 4), dtype=np.float32)
        for scores, symbol in zip(probabilities, (1, 2, 1, 2)):
            scores[:, symbol] = 0.95
        session = Mock()
        session.run.return_value = [probabilities]
        self.engine.short_recognizer = session
        self.engine.short_batch_size = 4
        prefetched, end = self.engine._prefetch_short_boxes(frame, boxes, 0, {boxes[4]}, [])
        self.assertEqual(end, 6)
        self.assertEqual(list(prefetched), [0, 2, 5, 6])
        self.assertFalse(self.engine.recent_recognitions)
        tensor = session.run.call_args.args[1][self.engine.recognizer_input]
        self.assertEqual(tensor.shape, (4, 3, 48, 320))
        for plane, index in zip(tensor, prefetched):
            box = boxes[index]
            crop = frame[box.top:box.bottom, box.left:box.right]
            self.engine.recognizer.run.return_value = [probabilities[:1]]
            self.engine._recognize_uncached(crop)
            single = self.engine.recognizer.run.call_args.args[1][self.engine.recognizer_input]
            np.testing.assert_array_equal(plane, single[0])
        crop = frame[boxes[2].top:boxes[2].bottom, boxes[2].left:boxes[2].right]
        self.assertEqual(self.engine.recognize(crop, prefetched[2])[0], "B")
        self.assertEqual(list(self.engine.recent_recognitions), [prefetched[2][0]])
        with patch.object(self.engine, "_recognize_uncached", return_value=("A", 0.9)) as recognize:
            crop = crop.copy()
            crop[0, 0, 0] ^= 1
            self.assertEqual(self.engine.recognize(crop, prefetched[2]), ("A", 0.9))
            recognize.assert_called_once()
        self.assertEqual(self.engine.short_recognitions, 4)
        self.assertEqual(self.engine.short_batch_runs, 1)

    def test_invalid_batch_result_disables_only_the_experimental_recognizer(self):
        frame = np.random.default_rng(15).integers(0, 256, (16, 128, 3), dtype=np.uint8)
        boxes = [TextBox(x, 0, x + 32, 16) for x in range(0, 128, 32)]
        bad_session = Mock()
        bad_session.run.return_value = [np.zeros((1, 40, 4), dtype=np.float32)]
        self.engine.short_recognizer = bad_session
        self.engine.short_batch_size = 4
        self.assertEqual(self.engine._prefetch_short_boxes(frame, boxes, 0, set(), []), ({}, 3))
        self.assertIsNone(self.engine.short_recognizer)
        self.assertTrue(self.engine.short_batch_failed)
        self.assertEqual(self.engine.short_recognitions, 0)
        self.assertFalse(self.engine.recent_recognitions)
        self.engine.recognizer.run.return_value = [np.array([[[0., 1., 0., 0.]]])]
        self.assertEqual(self.engine.recognize(frame[:, :32]), ("A", 1.0))

    def test_narrow_line_crop_keeps_the_bounds_that_produced_text(self):
        frame = np.full((300, 1200, 3), 255, dtype=np.uint8)
        boxes = [(0, 12, 120, 22), (150, 11, 850, 33), (0, 28, 120, 38)]
        bands = [(12, 22), (28, 38)]
        for fallback in (False, True):
            with self.subTest(fallback=fallback):
                recognized = ["Upper row label", "Wide field", "Lower row label"]
                if fallback:
                    recognized.insert(1, "")
                layout = []
                with patch("english_ocr.light_text_bands", return_value=bands), \
                        patch.object(self.engine, "boxes", return_value=boxes), \
                        patch.object(self.engine, "read_line", side_effect=recognized):
                    text = self.engine.read_text(frame, layout=layout)
                separator = "\n" if fallback else "\t"
                self.assertEqual(text, f"Upper row label{separator}Wide field\nLower row label")
                top, bottom = (11, 33) if fallback else (9, 25)
                self.assertIn(("Wide field", [TextBox(150, top, 850, bottom, "Wide field")]), layout)

    def test_malformed_or_oversized_png_is_rejected_before_engine_access(self):
        with patch("english_ocr._engine") as engine:
            for image in (
                b"non-PNG data",
                PNG_HEADER + struct.pack(">II", 0, 1) + bytes(9),
                PNG_HEADER + struct.pack(">II", MAX_IMAGE_SIDE + 1, 1) + bytes(9),
                PNG_HEADER + struct.pack(">II", 1, MAX_IMAGE_SIDE + 1) + bytes(9),
            ):
                with self.subTest(image=image), self.assertRaises(OcrError):
                    read_english(image)
            engine.assert_not_called()

    def test_worker_rejects_bad_image_payloads_before_recognition(self):
        with patch("translate.MAX_SCREENSHOT_BASE64_LENGTH", 8), patch("english_ocr.read_english") as read:
            for payload in (None, "", 1, "bad!", "AAAAAAAAAAAA"):
                with self.subTest(payload=payload), self.assertRaises(TranslationError):
                    ocr_request({"image": payload}, "ocr")
            read.assert_not_called()

    @unittest.skipUnless(sys.platform == "win32", "Named screenshot mappings use Windows.")
    def test_mapped_worker_frame_is_read_in_bgr_order(self):
        pixels = np.arange(18, dtype=np.uint8).reshape((2, 3, 3))
        name = "Local\\ChenTranslate.Frame." + uuid4().hex
        request = {"name": name, "width": 3, "height": 2}

        def read_pixels(frame):
            np.testing.assert_array_equal(frame, pixels)
            self.assertFalse(frame.flags.writeable)
            return "Open Settings"

        with mmap.mmap(-1, 4 + pixels.nbytes, tagname=name) as mapping:
            with patch("english_ocr._engine", return_value=self.engine), \
                    patch.object(self.engine, "read_pixels", side_effect=read_pixels):
                with self.assertRaises(TranslationError):
                    ocr_request(request, "ocr_map")
                mapping[:] = b"CTB1" + pixels.tobytes()
                self.assertEqual(ocr_request(request, "ocr_map"), {"text": "Open Settings"})


if __name__ == "__main__":
    unittest.main()
