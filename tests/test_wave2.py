#!/usr/bin/env python3
"""Wave 2: snow chains, roof gear, Juniper and Highland guides, longer explainers."""
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import build  # noqa: E402

PUBLIC = ROOT / "public"
STALE = ("B0FJM6K3JP", "B0C6QLT3XP", "B078C74CDY")
WAVE_ASINS = (
    "B0HC5N1WJ3", "B0FN42ZK3Z", "B0FWBHBRD4",
    "B009E281B0", "B009NPLQCE", "B009NPLQCY", "B09H6RQG96",
    "B0DZG765RZ", "B0GHRJ99TY", "B0191XTFBG", "B018S8U0T6", "B0GJS7C2Z1",
    "B0D7N5CB6X", "B0GY6GB73J", "B0GFBG4VH2", "B0FZFDM4TJ",
)
GUIDES = (
    "snow-chains-model-3-y",
    "roof-racks-boxes-model-3-y",
    "juniper-highland-essentials",
)
EVERGREEN = (
    "tesla-winter-range-tips-cold-weather",
    "tesla-home-charging-guide-11-kw-wall-connector",
    "how-to-use-tesla-superchargers-non-tesla-netherlands-belgium",
    "how-tesla-software-updates-work-guide",
    "model-y-juniper-vs-old-model-y-differences-guide",
    "used-model-3-highland-vs-classic-hw3-hw4-buying-guide",
    "buying-used-tesla-model-s-model-x-guide",
    "starlink-mini-in-a-tesla-road-trip-guide",
)


def _read(path):
    file = PUBLIC / path
    if not file.is_file():
        raise AssertionError(f"missing generated page {file}")
    return file.read_text(encoding="utf-8")


def _words(html):
    text = re.sub(r"<[^>]+>", " ", html)
    return len(text.split())


class Wave2LogicTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        build.load_affiliate()
        build.GUIDE_DOCS = build.load_guides()

    def test_product_fits_have_no_stale_keys(self):
        for asin in STALE:
            self.assertNotIn(asin, build.PRODUCT_FITS)
        build.check_product_fits(build.GUIDE_DOCS)
        for asin in WAVE_ASINS:
            self.assertIn(asin, build.PRODUCT_FITS)
        build.PRODUCT_FITS["B0FJM6K3JP"] = ("model-3",)
        try:
            with self.assertRaises(SystemExit):
                build.check_product_fits(build.GUIDE_DOCS)
        finally:
            del build.PRODUCT_FITS["B0FJM6K3JP"]

    def test_new_guides_are_registered(self):
        cats = {row[0] for row in build.GUIDE_CATS}
        for slug in GUIDES:
            self.assertIn(slug, cats)
            self.assertIn(slug, build.STRIP_LABELS)
            doc = next(item for item in build.GUIDE_DOCS if item["slug"] == slug)
            self.assertFalse(doc.get("template"))
        build.check_guide_bullets(build.GUIDE_DOCS)

    def test_context_links_follow_the_story(self):
        articles = {item["slug"]: item for item in build.load_articles()}
        winter = build.guide_context_block(articles["tesla-winter-range-tips-cold-weather"], "nl")
        self.assertIn("/nl/gidsen/winter-mats-model-3-y/", winter)
        self.assertIn("/nl/gidsen/snow-chains-model-3-y/", winter)
        highland = build.guide_context_block(
            articles["used-model-3-highland-vs-classic-hw3-hw4-buying-guide"], "en")
        self.assertIn("/guides/juniper-highland-essentials/", highland)
        trip = build.guide_context_block(articles["starlink-mini-in-a-tesla-road-trip-guide"], "en")
        self.assertIn("/guides/roof-racks-boxes-model-3-y/", trip)
        space = build.guide_context_block(
            articles["starlink-brings-about-1000-satellites-down-on-purpose"], "en")
        self.assertEqual(space, "")

    def test_evergreen_articles_grew(self):
        articles = {item["slug"]: item for item in build.load_articles()}
        for slug in EVERGREEN:
            for lang in ("en", "nl"):
                body = articles[slug][lang]["body"]
                self.assertGreater(_words(body), 750, f"{slug} {lang}")
                self.assertLess(_words(body), 1200, f"{slug} {lang}")
                self.assertIn("<table", body, f"{slug} {lang}")

    def test_every_review_asin_has_a_gallery(self):
        reviews = json.loads((ROOT / "content" / "reviews.json").read_text(encoding="utf-8"))
        images = json.loads((ROOT / "content" / "amazon-images.json").read_text(encoding="utf-8"))
        gallery = images.get("images") or {}
        for row in reviews:
            asin = row["asin"]
            urls = gallery.get(asin) or []
            self.assertTrue(urls, asin)
            self.assertTrue(str(urls[0]).startswith("https://m.media-amazon.com/images/I/"), asin)
        for asin in WAVE_ASINS:
            urls = gallery.get(asin) or []
            self.assertTrue(urls, asin)
            self.assertTrue(str(urls[0]).startswith("https://m.media-amazon.com/images/I/"), asin)


class Wave2PageTests(unittest.TestCase):
    def test_new_guides_render_in_both_languages(self):
        sitemap = (PUBLIC / "sitemap.xml").read_text(encoding="utf-8")
        for slug in GUIDES:
            en = _read(f"guides/{slug}/index.html")
            nl = _read(f"nl/gidsen/{slug}/index.html")
            for html, path in ((en, f"guides/{slug}/"), (nl, f"nl/gidsen/{slug}/")):
                self.assertIn('"@type": "Article"', html, path)
                self.assertIn('"@type": "ItemList"', html, path)
                self.assertIn("BreadcrumbList", html, path)
                self.assertIn('class="qpicks"', html, path)
                self.assertIn("tag=trendingtesla-21", html, path)
                self.assertLess(html.find('class="qpicks"'), html.find('class="gbox"'), path)
            self.assertIn(f"https://trendingtesla.com/guides/{slug}/", sitemap)
            self.assertIn(f"https://trendingtesla.com/nl/gidsen/{slug}/", sitemap)
            self.assertIn(
                f'hreflang="nl" href="https://trendingtesla.com/nl/gidsen/{slug}/"',
                sitemap,
            )
            self.assertIn(
                f'hreflang="en" href="https://trendingtesla.com/guides/{slug}/"',
                sitemap,
            )


if __name__ == "__main__":
    unittest.main()
