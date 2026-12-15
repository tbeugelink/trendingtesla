#!/usr/bin/env python3
"""A bad article is skipped with a warning. A valid article still builds."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import build  # noqa: E402


def article(**over):
    base = {
        "slug": "zz-skip-ok",
        "date": "2026-01-01",
        "category": "news",
        "en": {"title": "English title", "description": "English description", "body": "<p>English</p>"},
        "nl": {"title": "Nederlandse titel", "description": "Nederlandse beschrijving", "body": "<p>Nederlands</p>"},
    }
    for key, value in over.items():
        if key in ("en", "nl") and isinstance(value, dict):
            base[key] = {**base[key], **value}
        else:
            base[key] = value
    return base


class LoadArticlesSkipTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.real_content = build.CONTENT
        build.CONTENT = self.folder

    def tearDown(self):
        build.CONTENT = self.real_content
        self.tmp.cleanup()

    def write(self, name, data):
        (self.folder / name).write_text(json.dumps(data), encoding="utf-8")

    def load(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            arts = build.load_articles()
        return arts, err.getvalue()

    def test_valid_articles_load_without_a_warning(self):
        self.write("2026-01-01-one.json", article(slug="zz-skip-one", date="2026-01-01"))
        self.write("2026-01-02-two.json", article(slug="zz-skip-two", date="2026-01-02", category="starlink"))
        arts, err = self.load()
        self.assertEqual(err, "")
        self.assertEqual([a["slug"] for a in arts], ["zz-skip-two", "zz-skip-one"])
        self.assertEqual(arts[0]["category"], "starlink")
        self.assertEqual(arts[1]["en"]["title"], "English title")
        self.assertEqual(arts[1]["nl"]["body"], "<p>Nederlands</p>")

    def test_unknown_category_is_skipped(self):
        self.write("2026-01-01-ok.json", article())
        self.write("2026-01-02-cars.json", article(slug="zz-skip-cars", category="cars"))
        arts, err = self.load()
        self.assertEqual([a["slug"] for a in arts], ["zz-skip-ok"])
        self.assertIn("WARNING: 2026-01-02-cars.json: unknown category 'cars'; skipping", err)

    def test_missing_required_fields_are_skipped(self):
        self.write("2026-01-01-ok.json", article())
        broken = article(slug="zz-skip-missing")
        del broken["nl"]
        del broken["date"]
        self.write("2026-01-02-missing.json", broken)
        thin = article(slug="zz-skip-nobody")
        del thin["en"]["body"]
        self.write("2026-01-03-nobody.json", thin)
        self.write("2026-01-04-text.json", article(slug="zz-skip-text", nl="not an object"))
        arts, err = self.load()
        self.assertEqual([a["slug"] for a in arts], ["zz-skip-ok"])
        self.assertIn("WARNING: 2026-01-02-missing.json: missing 'date', 'nl'; skipping", err)
        self.assertIn("WARNING: 2026-01-03-nobody.json: missing 'en.body'; skipping", err)
        self.assertIn("WARNING: 2026-01-04-text.json: 'nl' must be an object with title, description and body; skipping", err)

    def test_duplicate_slug_keeps_the_first_file(self):
        self.write("2026-01-01-first.json", article(slug="zz-skip-dup", date="2026-01-01", en={"title": "First"}))
        self.write("2026-01-02-second.json", article(slug="zz-skip-dup", date="2026-06-01", en={"title": "Second"}))
        arts, err = self.load()
        self.assertEqual([(a["slug"], a["date"], a["en"]["title"]) for a in arts], [("zz-skip-dup", "2026-01-01", "First")])
        self.assertIn(
            "WARNING: 2026-01-02-second.json: duplicate slug 'zz-skip-dup' "
            "(already loaded from 2026-01-01-first.json); skipping",
            err,
        )

    def test_a_skipped_file_does_not_block_the_same_slug_later(self):
        self.write("2026-01-01-cars.json", article(slug="zz-skip-later", category="cars"))
        self.write("2026-01-02-ok.json", article(slug="zz-skip-later", date="2026-01-02", en={"title": "Kept"}))
        arts, err = self.load()
        self.assertEqual([(a["slug"], a["en"]["title"]) for a in arts], [("zz-skip-later", "Kept")])
        self.assertIn("unknown category 'cars'", err)
        self.assertNotIn("duplicate slug", err)

    def test_non_object_is_skipped(self):
        self.write("2026-01-01-ok.json", article())
        self.write("2026-01-02-list.json", ["nope"])
        arts, err = self.load()
        self.assertEqual([a["slug"] for a in arts], ["zz-skip-ok"])
        self.assertIn("WARNING: 2026-01-02-list.json: article JSON must be an object; skipping", err)

    def test_unknown_model_still_stops_the_build(self):
        self.write("2026-01-01-model.json", article(models=["not-a-tesla"]))
        with self.assertRaises(SystemExit) as caught:
            build.load_articles()
        self.assertIn("unknown model 'not-a-tesla'", str(caught.exception))

    def test_published_articles_still_load(self):
        build.CONTENT = self.real_content
        arts, err = self.load()
        slugs = {a["slug"] for a in arts}
        self.assertIn("eu-approves-tesla-assisted-driving-for-all-members", slugs)
        self.assertNotIn("syria-grants-spacex-starlink-licence", slugs)
        self.assertNotIn("tesla-assisted-driving-eu-approval", slugs)
        self.assertNotIn("tesla-holiday-update-seat-steering-mirror-controls", slugs)
        self.assertNotIn("tesla-adds-on-screen-seat-steering-mirror-controls", slugs)
        self.assertEqual(err, "")
        eu = next(a for a in arts if a["slug"] == "eu-approves-tesla-assisted-driving-for-all-members")
        self.assertEqual(eu["date"], "2026-12-15")
        self.assertIn("EU", eu["en"]["title"])


if __name__ == "__main__":
    unittest.main()
