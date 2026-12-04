"""F2 vision-import tests. These use a fake provider, so no model is required."""
from __future__ import annotations

import io
import sys
import unittest
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.app import vision  # noqa: E402
from backend.app.packing import normalise_program, pack_rooms_from_bboxes  # noqa: E402


READING = {
    "title": "Test plan",
    "plot_aspect": 1.2,
    "plot_width_m": 12.0,
    "rooms": [
        {"name": "Living room", "type": "living_room", "bbox": [0.0, 0.0, 0.5, 0.5], "windows": 2, "doors": 1},
        {"name": "Kitchen", "type": "kitchen", "bbox": [0.5, 0.0, 1.0, 0.5], "windows": 1, "doors": 1},
        {"name": "Bedroom", "type": "bedroom", "bbox": [0.0, 0.5, 1.0, 1.0], "windows": 1, "doors": 1},
    ],
    "entrance": "Living room",
    "notes": "three rooms",
}


def make_png(width: int = 800, height: int = 600) -> bytes:
    image = Image.new("RGB", (width, height), "white")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


class FakeProvider:
    name = "fake"
    vision_model = "fake-vl"

    def __init__(self, reading):
        self.reading = reading
        self.calls = 0

    def available(self) -> bool:
        return True

    def vision_json(self, system, user, image_b64, **kwargs):
        self.calls += 1
        if self.reading is None:
            raise vision.GenAIError("no reading")
        return self.reading


class FlakyProvider(FakeProvider):
    def vision_json(self, system, user, image_b64, **kwargs):
        self.calls += 1
        if self.calls == 1:
            return {"rooms": []}
        return self.reading


class VisionTests(unittest.TestCase):
    def test_norm_bbox_accepts_normalized_xyxy(self):
        self.assertEqual(
            vision._norm_bbox([0.1, 0.2, 0.5, 0.6], 1000, 1000),
            (0.1, 0.2, 0.5, 0.6),
        )

    def test_norm_bbox_normalizes_pixels(self):
        self.assertEqual(
            vision._norm_bbox([100, 200, 500, 600], 1000, 1000),
            (0.1, 0.2, 0.5, 0.6),
        )

    def test_norm_bbox_swaps_reversed_edges(self):
        self.assertEqual(
            vision._norm_bbox([0.5, 0.6, 0.1, 0.2], 1000, 1000),
            (0.1, 0.2, 0.5, 0.6),
        )

    def test_norm_bbox_rejects_degenerate(self):
        self.assertIsNone(vision._norm_bbox([0.1, 0.2, 0.11, 0.3], 1000, 1000))

    def test_image_to_png_resizes_large_image(self):
        png, width, height = vision.image_to_png(make_png(2000, 1000), "large.png")
        self.assertLessEqual(max(width, height), 1024)
        self.assertGreater(len(png), 0)

    def test_program_keeps_bboxes(self):
        program = vision.program_from_reading(READING, 1000, 800, 12)
        self.assertEqual([room["name"] for room in program["rooms"]], ["Living room", "Kitchen", "Bedroom"])
        self.assertEqual(program["rooms"][0]["bbox"], [0.0, 0.0, 0.5, 0.5])

    def test_bbox_packing_follows_image_order(self):
        program = vision.program_from_reading(READING, 1000, 800, 12)
        program = normalise_program(program, "", 0)
        rects = pack_rooms_from_bboxes(program)
        self.assertIsNotNone(rects)
        centers = [(r["x"] + r["w"] / 2, r["y"] + r["h"] / 2) for r in rects]
        self.assertLess(centers[0][0], centers[1][0])
        self.assertLess(centers[0][1], centers[2][1])
        self.assertLess(centers[1][1], centers[2][1])

    def test_plan_from_image_with_fake_provider(self):
        provider = FakeProvider(READING)
        result = vision.plan_from_image(make_png(), "test.png", width_m=12, provider=provider)
        plan = result["plan"]
        self.assertEqual(len(plan["rooms"]), 3)
        self.assertTrue(plan["source"].startswith("vlm:fake"))
        self.assertIn("validation", plan)
        self.assertEqual(provider.calls, 1)

    def test_plan_from_image_retries_empty_reading(self):
        provider = FlakyProvider(READING)
        result = vision.plan_from_image(make_png(), "test.png", width_m=12, provider=provider)
        self.assertEqual(len(result["plan"]["rooms"]), 3)
        self.assertEqual(provider.calls, 2)


if __name__ == "__main__":
    unittest.main()
