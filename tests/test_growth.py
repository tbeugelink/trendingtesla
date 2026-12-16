#!/usr/bin/env python3
"""Discover image, news sitemap, and the in-article newsletter form."""
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import build  # noqa: E402

PUBLIC = ROOT / "public"
WIDE = "tesla-builds-the-netherlands-biggest-grid-battery"
NARROW = "tesla-fsd-v15-gets-tap-to-drive"
PHOTO = "/img/lib/megapack-row-sunset.jpg"


def _read(path):
    file = PUBLIC / path
    if not file.is_file():
        raise AssertionError(f"missing generated page {file}")
    return file.read_text(encoding="utf-8")


def _meta(html, key):
    needle = f'{key}" content="'
    start = html.find(needle)
    if start < 0:
        raise AssertionError(key)
    start += len(needle)
    return html[start:html.find('"', start)]


def _news_image(html):
    for raw in re.findall(r'<script type="application/ld\+json">(.*?)</script>', html):
        data = json.loads(raw)
        kind = data.get("@type")
        kinds = kind if isinstance(kind, list) else [kind]
        if "NewsArticle" in kinds:
            return data["image"]
    raise AssertionError("NewsArticle")


class DiscoverImageTests(unittest.TestCase):
    def test_wide_photo_is_used_and_a_narrow_one_falls_back(self):
        build.CHOSEN["wide"] = PHOTO
        hero = build.discover_hero({"slug": "wide"})
        self.assertEqual(hero[0], PHOTO)
        self.assertGreaterEqual(hero[1], 1200)
        self.assertEqual(hero[1:], (1536, 1024))
        build.CHOSEN["narrow"] = "/img/topics/fsd.jpg"
        self.assertIsNone(build.discover_hero({"slug": "narrow"}))
        build.CHOSEN["visual"] = "/img/v/visual.jpg"
        self.assertIsNone(build.discover_hero({"slug": "visual"}))

    def test_published_pages_point_og_and_jsonld_at_the_photo(self):
        for path, card in (
            (f"{WIDE}/index.html", f"https://trendingtesla.com/img/{WIDE}-en.jpg"),
            (f"nl/{WIDE}/index.html", f"https://trendingtesla.com/img/{WIDE}-nl.jpg"),
        ):
            html = _read(path)
            photo = "https://trendingtesla.com" + PHOTO
            self.assertEqual(_meta(html, "og:image"), photo, path)
            self.assertEqual(_meta(html, "og:image:width"), "1536", path)
            self.assertEqual(_meta(html, "og:image:height"), "1024", path)
            self.assertEqual(_meta(html, "twitter:image"), card, path)
            # A Short at the top uses the wide photo as its poster. The still with
            # class="hero-img" is only there when the page has no Short.
            if 'class="avid short"' in html:
                self.assertRegex(html, rf'<figure class="avid short">.*?src="{re.escape(PHOTO)}"')
                self.assertNotIn('class="hero-img"', html)
            else:
                self.assertIn(f'class="hero-img" src="{PHOTO}"', html)
            image = _news_image(html)
            images = image if isinstance(image, list) else [image]
            self.assertGreaterEqual(len(images), 1, path)
            self.assertEqual(images[0]["url"], photo, path)
            for item in images:
                self.assertGreaterEqual(item["width"], 1200, path)
                self.assertNotIn(card, item["url"])

    def test_published_page_without_a_wide_photo_keeps_the_card(self):
        html = _read(f"{NARROW}/index.html")
        card = f"https://trendingtesla.com/img/{NARROW}-en.jpg"
        self.assertEqual(_meta(html, "og:image"), card)
        self.assertEqual(_meta(html, "twitter:image"), card)
        self.assertEqual(_meta(html, "og:image:width"), "1200")
        image = _news_image(html)
        self.assertEqual(image["url"], card)
        self.assertGreaterEqual(image["width"], 1200)


class NewsSitemapTests(unittest.TestCase):
    def test_worker_noindex_keeps_the_feeds_and_drops_the_news_sitemap(self):
        text = (ROOT / "worker" / "index.js").read_text(encoding="utf-8")
        self.assertIn('"/feed.xml"', text)
        self.assertIn('"/nl/feed.xml"', text)
        self.assertNotIn('"/news-sitemap.xml"', text)
        headers = (PUBLIC / "_headers").read_text(encoding="utf-8")
        self.assertIn("/feed.xml", headers)
        self.assertIn("/nl/feed.xml", headers)
        self.assertNotIn("/news-sitemap.xml", headers)


class InlineSignupTests(unittest.TestCase):
    def test_inline_form_follows_the_third_paragraph_and_stays_visible(self):
        css = build.page_css()
        self.assertIn(".nlin{display:block}", css)
        self.assertNotIn(".nlin{display:none}", css)
        build.load_shorts()
        article = next(item for item in build.load_articles()
                       if item["slug"] == "tesla-warranty-explained-us-uk-europe-battery-basic-used")
        for lang in ("en", "nl"):
            html = build.pv_article("b", article, [article], lang, live=True)
            prose = html.split('class="prose"', 1)[1].split('class="nlbar"', 1)[0]
            self.assertIn('class="nlin"', prose, lang)
            before = prose.split('class="nlin"', 1)[0]
            self.assertEqual(before.lower().count("</p>"), 3, lang)
            block = prose.split('class="nlin"', 1)[1].split("</aside>", 1)[0]
            self.assertNotIn("nlnote", block, lang)
            self.assertNotIn("<script", block, lang)
            self.assertIn("nllang", block, lang)
            self.assertRegex(block, rf'value="{lang}"[^>]*\schecked')


if __name__ == "__main__":
    unittest.main()
