#!/usr/bin/env python3
"""Named photos on a beat stay on screen even when the spoken anchors sit close together."""
import random
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "video"))
import story  # noqa: E402


def _beat(t0, dur, words, imgs):
    return {
        "text": "That runs a grinder, lights and a fridge at once.",
        "part": "tension",
        "_t0": t0,
        "_dur": dur,
        "_words": words,
        "_imgs": [Path(name) for name in imgs],
        "_img": Path(imgs[0]),
    }


class NamedPhotoCuts(unittest.TestCase):
    def setUp(self):
        story.LIBDESC.clear()
        story.LIBDESC.update({
            "v2l-grinder.jpg": "a corded angle grinder cutting a paving stone, power cord on the ground",
            "v2l-bulb.jpg": "a lit hanging light bulb, warm filament glowing, other lights blurred behind",
            "v2l-fridge.jpg": "a whole steel fridge standing in a kitchen beside grey cabinets",
        })

    def test_close_anchors_keep_the_bulb(self):
        # v4: "lights" and "fridge" landed close, the bulb span fell under 0.4s and was dropped.
        beat = _beat(
            7.5, 3.0,
            [("That", 7.50), ("runs", 7.70), ("a", 7.90), ("grinder,", 8.05),
             ("lights", 8.55), ("and", 8.78), ("a", 8.88), ("fridge", 8.95),
             ("at", 9.20), ("once.", 9.40)],
            ["v2l-grinder.jpg", "v2l-bulb.jpg", "v2l-fridge.jpg"],
        )
        shots = story.make_shots([beat], [], random.Random(0))
        names = [Path(s["img"]).name for s in shots]
        self.assertEqual(names, ["v2l-grinder.jpg", "v2l-bulb.jpg", "v2l-fridge.jpg"])
        self.assertEqual(len(shots), 3)
        for shot in shots:
            self.assertGreater(shot["dur"], 0.0)
            self.assertGreaterEqual(shot["t0"], beat["_t0"] - 1e-9)
            self.assertLessEqual(shot["t0"] + shot["dur"], beat["_t0"] + beat["_dur"] + 1e-9)
        covered = sum(s["dur"] for s in shots)
        self.assertAlmostEqual(covered, beat["_dur"], places=6)
        # Equal shares: the close anchors would have given the bulb under 0.5s.
        for shot in shots:
            self.assertAlmostEqual(shot["dur"], beat["_dur"] / 3, places=6)

    def test_short_beat_still_shows_every_named_photo(self):
        beat = _beat(
            0.0, 1.0,
            [("grinder,", 0.10), ("lights", 0.40), ("fridge", 0.55)],
            ["v2l-grinder.jpg", "v2l-bulb.jpg", "v2l-fridge.jpg"],
        )
        shots = story.make_shots([beat], [], random.Random(1))
        names = [Path(s["img"]).name for s in shots]
        self.assertEqual(names, ["v2l-grinder.jpg", "v2l-bulb.jpg", "v2l-fridge.jpg"])
        floor = beat["_dur"] / 3
        for shot in shots:
            self.assertAlmostEqual(shot["dur"], floor, places=6)
            self.assertGreater(shot["dur"], 0.0)

    def test_spaced_anchors_keep_their_cut_times(self):
        beat = _beat(
            0.0, 6.0,
            [("grinder,", 0.40), ("lights", 2.20), ("fridge", 4.20)],
            ["v2l-grinder.jpg", "v2l-bulb.jpg", "v2l-fridge.jpg"],
        )
        shots = story.make_shots([beat], [], random.Random(2))
        names = [Path(s["img"]).name for s in shots]
        self.assertEqual(names, ["v2l-grinder.jpg", "v2l-bulb.jpg", "v2l-fridge.jpg"])
        # First photo holds until 0.2s before "lights" (and at least 0.6s into the beat).
        self.assertAlmostEqual(shots[0]["t0"], 0.0, places=6)
        self.assertAlmostEqual(shots[1]["t0"], 2.00, places=6)
        self.assertAlmostEqual(shots[2]["t0"], 4.00, places=6)
        self.assertAlmostEqual(shots[2]["t0"] + shots[2]["dur"], 6.0, places=6)
        for shot in shots:
            self.assertGreaterEqual(shot["dur"], 0.5)


if __name__ == "__main__":
    unittest.main()
