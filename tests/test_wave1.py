#!/usr/bin/env python3
"""Wave 1: hashed CSS, calculators, guide markup, MailerLite, briefing 2, navigation."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import build  # noqa: E402

PUBLIC = ROOT / "public"
EN_FORM = "204278464923042953"
NL_FORM = "204278465066697878"
OLD_ASINS = ("B0FJM6K3JP", "B078C74CDY", "B0C6QLT3XP")
NEW_ASINS = ("B0FN42ZK3Z", "B0HC5N1WJ3", "B0FWBHBRD4")
CALC_PAIRS = (
    ("tools/charging-cost-calculator/", "nl/tools/laadkosten-calculator/"),
    ("tools/ev-vs-petrol-calculator/", "nl/tools/elektrisch-vs-benzine-calculator/"),
    ("tools/winter-range-calculator/", "nl/tools/winterbereik-calculator/"),
)


def _read(path):
    file = PUBLIC / path
    if not file.is_file():
        raise AssertionError(f"missing generated page {file}")
    return file.read_text(encoding="utf-8")


class WaveLogicTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        build.load_affiliate()
        build.GUIDE_DOCS = build.load_guides()

    def test_mailerlite_ids_differ_by_language(self):
        self.assertEqual(build.ml_form("en")["id"], EN_FORM)
        self.assertEqual(build.ml_form("nl")["id"], NL_FORM)
        self.assertIn(EN_FORM, build.ml_endpoint("en"))
        self.assertIn(NL_FORM, build.ml_endpoint("nl"))
        self.assertNotIn(NL_FORM, build.ml_endpoint("en"))

    def test_nav_links_guides_and_tools(self):
        en = build.primary_nav("en")
        nl = build.primary_nav("nl")
        self.assertIn('href="/guides/"', en)
        self.assertIn(">Guides<", en)
        self.assertIn('href="/tools/"', en)
        self.assertIn(">Tools<", en)
        self.assertIn('href="/nl/gidsen/"', nl)
        self.assertIn(">Gidsen<", nl)
        self.assertIn('href="/nl/tools/"', nl)
        drawer = build.drawer_links("nl", None)
        self.assertIn('href="/nl/gidsen/"', drawer)
        self.assertIn('href="/nl/tools/"', drawer)

    def test_space_and_price_stories_stay_clear(self):
        for slug in (
            "starlink-brings-about-1000-satellites-down-on-purpose",
            "tesla-raises-the-cyberbeast-price-to-114990",
        ):
            article = next(a for a in build.load_articles() if a["slug"] == slug)
            self.assertEqual(build.handy_box(article, "en"), "", slug)
            self.assertEqual(build.guide_context_block(article, "en"), "", slug)

    def test_charging_and_winter_get_a_guide_block(self):
        charging = next(a for a in build.load_articles()
                        if a["slug"] == "tesla-home-charging-guide-11-kw-wall-connector")
        winter = next(a for a in build.load_articles()
                      if a["slug"] == "tesla-winter-range-tips-cold-weather")
        charge_html = build.guide_context_block(charging, "en")
        winter_html = build.guide_context_block(winter, "nl")
        self.assertIn("/guides/europe-home-chargers/", charge_html)
        self.assertIn("/nl/gidsen/winter-mats-model-3-y/", winter_html)

    def test_replaced_asins_are_gone_from_guides_and_picks(self):
        picks = (ROOT / "content" / "picks.json").read_text(encoding="utf-8")
        guides = "\n".join(path.read_text(encoding="utf-8") for path in (ROOT / "content" / "guides").glob("*.md"))
        blob = picks + guides
        for asin in OLD_ASINS:
            self.assertNotIn(asin, blob)
        for asin in NEW_ASINS:
            self.assertIn(asin, blob)


class WavePageTests(unittest.TestCase):
    def test_hashed_css_and_cache_headers(self):
        home = _read("index.html")
        head = home.split("</head>", 1)[0]
        self.assertIn('rel="stylesheet" href="/static/site.', head)
        self.assertNotIn("<style>", head)
        href = head.split('href="/static/', 1)[1].split('"', 1)[0]
        css = PUBLIC / "static" / href
        self.assertTrue(css.is_file(), href)
        self.assertGreater(css.stat().st_size, 20000)
        self.assertIn(".qpicks", css.read_text(encoding="utf-8"))
        headers = (PUBLIC / "_headers").read_text(encoding="utf-8")
        self.assertIn("/static/*", headers)
        self.assertIn("Cache-Control: public, max-age=31536000, immutable", headers)
        self.assertIn("/img/*", headers)
        self.assertIn("/fonts/*", headers)
        self.assertIn("/feed.xml", headers)

    def test_calculators_pages_sitemap_and_jsonld(self):
        sitemap = (PUBLIC / "sitemap.xml").read_text(encoding="utf-8")
        for en_path, nl_path in CALC_PAIRS:
            en = _read(en_path + "index.html")
            nl = _read(nl_path + "index.html")
            for html, path in ((en, en_path), (nl, nl_path)):
                self.assertIn('data-calc=', html, path)
                self.assertIn("WebApplication", html, path)
                self.assertIn("BreadcrumbList", html, path)
                self.assertIn("addEventListener('input'", html, path)
                self.assertNotIn("cdn.jsdelivr", html, path)
                self.assertNotIn("cdnjs.cloudflare", html, path)
                self.assertNotIn("unpkg.com", html, path)
            self.assertIn("https://trendingtesla.com/" + en_path, sitemap)
            self.assertIn("https://trendingtesla.com/" + nl_path, sitemap)
            self.assertIn(f'hreflang="nl" href="https://trendingtesla.com/{nl_path}"', sitemap)
        en_charge = _read("tools/charging-cost-calculator/index.html")
        nl_charge = _read("nl/tools/laadkosten-calculator/index.html")
        self.assertIn("/guides/europe-home-chargers/", en_charge)
        self.assertIn("/guides/type-2-cables/", en_charge)
        self.assertIn("/nl/gidsen/europe-home-chargers/", nl_charge)
        self.assertIn("How the numbers are made", en_charge)
        self.assertIn("Hoe de getallen ontstaan", nl_charge)
        winter = _read("tools/winter-range-calculator/index.html")
        self.assertIn("/guides/winter-mats-model-3-y/", winter)
        self.assertIn("/tesla-winter-range-tips-cold-weather/", winter)
        hub = _read("tools/index.html")
        nl_hub = _read("nl/tools/index.html")
        self.assertIn("/tools/ev-vs-petrol-calculator/", hub)
        self.assertIn("/nl/tools/elektrisch-vs-benzine-calculator/", nl_hub)
        self.assertIn("WebApplication", hub)

    def test_guide_jsonld_and_quick_picks(self):
        html = _read("guides/type-2-cables/index.html")
        nl = _read("nl/gidsen/type-2-cables/index.html")
        self.assertLess(html.find('class="qpicks"'), html.find('class="gbox"'))
        self.assertIn("Check price on Amazon.nl", html)
        self.assertIn("Bekijk prijs op Amazon.nl", nl)
        self.assertIn("Quick picks", html)
        self.assertIn("Snel kiezen", nl)
        self.assertIn('"@type": "Article"', html)
        self.assertIn('"@type": "ItemList"', html)
        self.assertIn('"@type": "Product"', html)
        self.assertIn("BreadcrumbList", html)
        self.assertIn("tag=trendingtesla-21", html)
        self.assertIn('rel="sponsored nofollow noopener noreferrer"', html)
        block = html.split('"@type": "ItemList"', 1)[1].split("</script>", 1)[0]
        self.assertNotIn("aggregateRating", block)
        self.assertNotIn('"price"', block)
        mats = _read("guides/winter-mats-model-3-y/index.html")
        self.assertIn("B0FN42ZK3Z", mats)
        self.assertNotIn("B0FJM6K3JP", mats)

    def test_homepage_feed_lazy_images_and_search_action(self):
        html = _read("index.html")
        nl = _read("nl/index.html")
        self.assertLessEqual(html.split('class="homenews"', 1)[1].split("</section>", 1)[0].count('class="lcard"'), 24)
        feed = html.split('class="hfeed"', 1)[1].split('class="morelink"', 1)[0]
        self.assertLess(feed.count('class="pv-row"'), 40)
        self.assertIn('>More news</a>', html)
        self.assertIn('href="/archive/"', html)
        self.assertIn('>Meer nieuws</a>', nl)
        self.assertIn('href="/nl/archive/"', nl)
        self.assertIn("SearchAction", html)
        self.assertIn("?q={search_term_string}", html)
        self.assertIn('rel="alternate" type="application/rss+xml"', nl)
        self.assertIn('href="/nl/feed.xml"', nl.split("</head>", 1)[0])
        cards = html.split('class="homenews"', 1)[1].split("</section>", 1)[0]
        self.assertIn('fetchpriority="high"', cards)
        self.assertIn('loading="lazy"', cards)

    def test_issue_two_and_dutch_form(self):
        page = _read("briefing/2026-12-03-issue-2/index.html")
        nl = _read("nl/briefing/2026-12-03-issue-2/index.html")
        slugs = [
            "tesla-sets-december-10-for-cybercab-in-miami",
            "tesla-talks-with-intel-about-a-terafab-backup",
            "model-y-was-frances-best-selling-car-in-november",
            "wsj-says-spacex-and-tesla-near-a-merger",
            "nvidia-and-spacex-will-orbit-ai-computers",
            "starlink-brings-about-1000-satellites-down-on-purpose",
            "air-new-zealand-gets-free-starlink-wifi-in-2027",
        ]
        articles = {path.stem.split("-", 3)[-1] if False else json.loads(path.read_text(encoding="utf-8"))["slug"]
                    for path in (ROOT / "content" / "articles").glob("*.json")}
        for slug in slugs:
            self.assertIn(slug, articles, slug)
            self.assertIn(f"/{slug}/", page)
            self.assertIn(f"/nl/{slug}/", nl)
        self.assertIn("/guides/winter-mats-model-3-y/", page)
        self.assertIn("/nl/gidsen/winter-mats-model-3-y/", nl)
        self.assertNotIn("tbeugelink", (page + nl).lower())
        home_nl = _read("nl/index.html")
        home_en = _read("index.html")
        self.assertIn(NL_FORM, home_nl)
        self.assertIn(EN_FORM, home_nl)
        self.assertIn(EN_FORM, home_en)
        self.assertIn(NL_FORM, home_en)
        self.assertIn(f"/forms/{NL_FORM}/subscribe\"", home_nl)
        self.assertIn(f"/forms/{EN_FORM}/subscribe\"", home_en)
        money = json.loads((ROOT / "content" / "monetization.json").read_text(encoding="utf-8"))
        self.assertNotIn("amazon", money)
        self.assertNotIn("newsletter", money)


if __name__ == "__main__":
    unittest.main()
