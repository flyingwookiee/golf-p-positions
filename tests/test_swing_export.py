"""Characterization tests for swing.py selection checks and export geometry."""

import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SWING_PATH = ROOT / "skills" / "golf-p-positions" / "scripts" / "swing.py"


def load_swing():
    spec = importlib.util.spec_from_file_location("swing_script", SWING_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


swing = load_swing()

KEY_ERROR = "Selections must contain exactly P1 through P10."
INDEX_ERROR = "Frame indices must be valid integers in strictly increasing order."
CROP_ERROR = "Crop outside source image or empty."
SCALE_ERROR = "Scale must be >=1 and tile width >=100."
SIZE_ERROR = "Video has changing frame sizes; normalize source first."


def selections(indices):
    payload = {}
    for number, frame in reversed(list(enumerate(indices, start=1))):
        payload[f"P{number}"] = frame
    return payload


def image_size(path):
    with Image.open(path) as image:
        return image.size


class ExportCharacterizationTests(unittest.TestCase):
    def export_case(self, payload, size=(8, 4), count=10, timestamps=None, crop=None,
                    scale=2, tile_width=100, square=False, mismatch=False, prefill=False):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        work = Path(tmp.name) / "work"
        out = Path(tmp.name) / "out"
        frames = work / "frames"
        frames.mkdir(parents=True)
        width, height = size
        rows = []
        for index in range(1, count + 1):
            relative = Path("frames") / f"frame_{index:06d}.png"
            Image.new("RGB", size, ((index * 30) % 256, 20, 90)).save(work / relative)
            stamp = None if timestamps is None else timestamps[index - 1]
            rows.append({"index": index, "file": relative.as_posix(), "timestamp_seconds": stamp})
        if mismatch:
            Image.new("RGB", (width + 3, height), "red").save(frames / "frame_000001.png")
        manifest = {
            "source": str((work / "source.mp4").resolve()),
            "stream": {},
            "duration_seconds": None,
            "decoded_size": [width, height],
            "frame_count": count,
            "frames": rows,
        }
        (work / "manifest.json").write_text(json.dumps(manifest))
        selection = work / "selections.json"
        selection.write_text(json.dumps(payload))
        if prefill:
            out.mkdir()
            (out / "existing.txt").write_text("x", encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            swing.export(work, selection, out, crop, scale, tile_width, square)
        return out

    def read_manifest(self, out):
        return json.loads((out / "selection_manifest.json").read_text(encoding="utf-8"))

    def assert_exit(self, payload, message, **kwargs):
        with self.assertRaises(SystemExit) as caught:
            self.export_case(payload, **kwargs)
        self.assertEqual(str(caught.exception), message)

    def test_export_geometry_manifest_and_gaps(self):
        indices = [1, 2, 3, 4, 5, 6, 7, 8, 9, 11]
        stamps = [index * 0.5 for index in range(12)]
        out = self.export_case(selections(indices), size=(20, 10), count=12, timestamps=stamps, scale=2, tile_width=100)
        self.assertEqual([image_size(out / f"P{number:02d}.jpg") for number in range(1, 11)], [(40, 20)] * 10)
        self.assertEqual(image_size(out / "P1-P10.jpg"), (206, 274))
        manifest = self.read_manifest(out)
        self.assertEqual(manifest["scale"], 2)
        self.assertIsNone(manifest["crop"])
        self.assertEqual(manifest["source_size"], [20, 10])
        self.assertEqual(manifest["image_size"], [40, 20])
        self.assertEqual(manifest["collage_size"], [206, 274])
        self.assertEqual([row["frame"] for row in manifest["positions"]], indices)
        self.assertEqual([row["position"] for row in manifest["positions"]], [f"P{n}" for n in range(1, 11)])
        self.assertEqual(manifest["positions"][0]["file"], "P01.jpg")
        self.assertEqual(manifest["positions"][9]["timestamp_seconds"], stamps[10])

    def test_crop_square_grid_and_rounded_tile_height(self):
        cropped = self.export_case(selections(range(1, 11)), size=(40, 20), crop=(4, 2, 24, 12), scale=2, tile_width=100)
        self.assertEqual(image_size(cropped / "P01.jpg"), (40, 20))
        self.assertEqual(self.read_manifest(cropped)["crop"], [4, 2, 24, 12])
        square = self.export_case(selections(range(1, 11)), size=(30, 10), scale=2, tile_width=100, square=True)
        self.assertEqual(image_size(square / "P01.jpg"), (60, 20))
        self.assertEqual(image_size(square / "P1-P10.jpg"), (206, 524))
        # 100 * 103 / 200 = 51.5, and Python round() yields 52. Collage is 2*100+6 by 5*52+24.
        rounded = self.export_case(selections(range(1, 11)), size=(200, 103), scale=1, tile_width=100)
        self.assertEqual(image_size(rounded / "P1-P10.jpg"), (206, 284))

    def test_cli_export_defaults(self):
        captured = {}

        def fake_export(work, selection, out, crop, scale, tile_width, square):
            captured["value"] = (crop, scale, tile_width, square)

        original = swing.export
        argv = sys.argv
        swing.export = fake_export
        sys.argv = ["swing.py", "export", "work", "selections.json", "output"]
        try:
            swing.main()
        finally:
            swing.export = original
            sys.argv = argv
        self.assertEqual(captured["value"], (None, 3, 816, False))

    def test_rejects_invalid_selections_crop_and_scale(self):
        valid = selections(range(1, 11))
        cases = [
            ("missing-key", {key: valid[key] for key in list(valid)[:-1]}, KEY_ERROR, {}),
            ("extra-key", {**valid, "extra": 1}, KEY_ERROR, {}),
            ("bool", {**valid, "P1": True}, INDEX_ERROR, {}),
            ("float", {**valid, "P2": 2.5}, INDEX_ERROR, {}),
            ("zero", {**valid, "P1": 0}, INDEX_ERROR, {}),
            ("too-high", {**valid, "P10": 11}, INDEX_ERROR, {}),
            ("unsorted", selections([1, 2, 3, 4, 5, 6, 7, 8, 10, 9]), INDEX_ERROR, {}),
            ("duplicate", selections([1, 2, 3, 4, 5, 6, 7, 8, 9, 9]), INDEX_ERROR, {}),
            ("empty-crop", valid, CROP_ERROR, {"crop": (0, 0, 0, 4)}),
            ("crop-outside", valid, CROP_ERROR, {"crop": (0, 0, 9, 4), "size": (8, 4)}),
            ("scale", valid, SCALE_ERROR, {"scale": 0}),
            ("tile", valid, SCALE_ERROR, {"tile_width": 99}),
        ]
        for name, payload, message, kwargs in cases:
            with self.subTest(name=name):
                self.assert_exit(payload, message, **kwargs)

    def test_rejects_changing_frame_size_and_nonempty_output(self):
        valid = selections(range(1, 11))
        self.assert_exit(valid, SIZE_ERROR, mismatch=True)
        with self.assertRaises(SystemExit) as caught:
            self.export_case(valid, prefill=True)
        self.assertTrue(str(caught.exception).startswith("Use an empty output directory:"))
