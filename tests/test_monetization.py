#!/usr/bin/env python3
"""Checks for the Amazon sidebar, accessory box, disclosures, sponsor pages and article signup."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import build  # noqa: E402

PUBLIC = ROOT / "public"
ML_ACTION = {
    "en": "https://assets.mailerlite.com/jsonp/2799453/forms/204278464923042953/subscribe",
    "nl": "https://assets.mailerlite.com/jsonp/2799453/forms/204278465066697878/subscribe",
}
HOME_REL = 'rel="sponsored noopener noreferrer"'


def _article(slug):
    for article in build.load_articles():
        if article["slug"] == slug:
            return article
    raise AssertionError(slug)


def _read(path):
    file = PUBLIC / path
    if not file.is_file():
        raise AssertionError(f"missing generated page {file}")
    return file.read_text(encoding="utf-8")


class AffiliateLogicTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        build.load_affiliate()
        build.load_amazon_images()

    def test_homepage_sidebar_links_to_amazon_products_and_the_guides(self):
        for lang, guides in (("en", "/guides/"), ("nl", "/nl/gidsen/")):
            html = build.recommend_block(lang, "home", None)
            self.assertIn("trendingtesla-21", html)
            self.assertIn("https://www.amazon.nl/", html)
            self.assertIn(HOME_REL, html)
            self.assertIn(f'href="{guides}"', html)
            self.assertNotIn("guide:", html)
            self.assertGreaterEqual(html.count("tag=trendingtesla-21"), 3)
            self.assertNotIn("AliExpress", html)

    def test_buying_guides_and_ev_explainers_show_the_handy_box(self):
        slugs = [
            "tesla-warranty-explained-us-uk-europe-battery-basic-used",
            "ev-incentives-2026-tesla-buyers-us-uk-germany-netherlands-guide",
            "insuring-a-tesla-guide-why-premiums-are-high-how-to-pay-less",
            "tesla-battery-health-test-how-to-check-degradation-guide",
            "uk-car-tax-april-2026-expensive-car-supplement-50000-which-teslas",
            "can-you-buy-tesla-cybertruck-in-europe",
            "tesla-premium-connectivity-vs-standard-price-features-worth-it-guide",
            "how-tesla-software-updates-work-guide",
            "tesla-emergency-drive-away-supercharger-cable-explained",
            "tesla-home-charging-guide-11-kw-wall-connector",
            "tesla-tyres-guide-t-marking-foam-rotation-winter-rules",
        ]
        for slug in slugs:
            for lang, heading in (("en", "Handy for your Tesla"), ("nl", "Handig voor je Tesla")):
                html = build.handy_box(_article(slug), lang)
                self.assertIn(heading, html, slug)
                self.assertIn("tag=trendingtesla-21", html, slug)
                self.assertIn("https://www.amazon.nl/", html, slug)

    def test_space_news_and_a_sales_figure_stay_without_the_box(self):
        for slug in (
            "starlink-brings-about-1000-satellites-down-on-purpose",
            "tesla-raises-the-cyberbeast-price-to-114990",
        ):
            self.assertEqual(build.handy_box(_article(slug), "en"), "", slug)

    def test_amazon_button_copy(self):
        html_en = build._guide_product({"name_en": "Cable", "url": "https://www.amazon.nl/dp/B0DTGPFNFK"}, "en")
        html_nl = build._guide_product({"name_nl": "Kabel", "url": "https://www.amazon.nl/dp/B0DTGPFNFK"}, "nl")
        self.assertIn("Check price on Amazon.nl", html_en)
        self.assertIn("Bekijk prijs op Amazon.nl", html_nl)
        self.assertNotIn("Check out Amazon", html_en + html_nl)
        self.assertIn("tag=trendingtesla-21", html_en)

    def test_disclosure_names_amazon_only(self):
        for lang in ("en", "nl"):
            html, _title, _desc = build.disclosure_body(lang)
            line = build.disclosure_line(lang)
            self.assertNotIn("AliExpress", html)
            self.assertNotIn("AliExpress", line)
            self.assertIn("Amazon.nl", html)
            self.assertNotIn("Check out Amazon", html)

    def test_advertise_pages_list_packages_without_invented_reach(self):
        for lang, example in (
            ("en", "/briefing/2026-11-18-issue-1/"),
            ("nl", "/nl/briefing/2026-11-18-issue-1/"),
        ):
            html, _title, _desc = build.advertise_body(lang)
            self.assertIn(example, html)
            self.assertIn("€490", html)
            self.assertIn("€790", html)
            self.assertIn('class="cform"', html)
            self.assertIn('name="email"', html)
            self.assertIn('name="message"', html)
            self.assertNotIn("tbeugelink", html.lower())
            for banned in ("subscriber", "open rate", "pageview", "abonnees", "openingspercentage"):
                self.assertNotIn(banned, html.lower())
        en, _, _ = build.advertise_body("en")
        nl, _, _ = build.advertise_body("nl")
        self.assertIn("Weekly Briefing", en)
        self.assertIn("Buying guide", en)
        self.assertIn("€1,590", en)
        self.assertIn("weekbriefing", nl.lower())
        self.assertIn("Koopgids", nl)
        self.assertIn("€1.590", nl)

    def test_article_signup_uses_the_sidebar_endpoint(self):
        build.load_shorts()
        article = _article("tesla-warranty-explained-us-uk-europe-battery-basic-used")
        arts = [article]
        for lang in ("en", "nl"):
            html = build.pv_article("b", article, arts, lang, live=True)
            side = build.rail_signup(lang)
            other = "nl" if lang == "en" else "en"
            self.assertIn(f'action="{ML_ACTION[lang]}"', html)
            self.assertIn(f'action="{ML_ACTION[lang]}"', side)
            self.assertIn(ML_ACTION[other], html)
            self.assertIn('class="nllang"', html)
            self.assertIn('class="nlbar"', html)
            start = html.find("<article")
            end = html.find("</article>")
            self.assertIn('class="nlbar"', html[start:end])
            self.assertIn('class="nlbar-form"', html[start:end])


class GeneratedPageTests(unittest.TestCase):
    def test_homepage_sidebar(self):
        for path, guides in (("index.html", 'href="/guides/"'), ("nl/index.html", 'href="/nl/gidsen/"')):
            html = _read(path)
            rec = html.split('class="rec"', 1)[1].split("</section>", 1)[0]
            self.assertIn("tag=trendingtesla-21", rec)
            self.assertIn("www.amazon.nl", rec)
            self.assertIn(HOME_REL, rec)
            self.assertIn(guides, rec)
            self.assertNotIn("AliExpress", rec)

    def test_relevant_tesla_articles_render_the_handy_block(self):
        pages = {
            "tesla-warranty-explained-us-uk-europe-battery-basic-used/index.html": "Handy for your Tesla",
            "nl/tesla-warranty-explained-us-uk-europe-battery-basic-used/index.html": "Handig voor je Tesla",
            "ev-incentives-2026-tesla-buyers-us-uk-germany-netherlands-guide/index.html": "Handy for your Tesla",
            "how-tesla-software-updates-work-guide/index.html": "Handy for your Tesla",
            "tesla-emergency-drive-away-supercharger-cable-explained/index.html": "Handy for your Tesla",
        }
        for path, heading in pages.items():
            self.assertIn(heading, _read(path), path)

    def test_button_copy_and_disclosure(self):
        disclosure = _read("affiliate-disclosure/index.html") + _read("nl/affiliate-disclosure/index.html")
        guide = _read("guides/type-2-cables/index.html") + _read("nl/gidsen/type-2-cables/index.html")
        self.assertIn("Check price on Amazon.nl", guide)
        self.assertIn("Bekijk prijs op Amazon.nl", guide)
        self.assertNotIn("Check out Amazon", guide)
        self.assertNotIn("AliExpress", disclosure)
        self.assertIn("Amazon.nl", disclosure)

    def test_no_flat_amazon_button_or_aliexpress_disclosure_on_the_site(self):
        offenders = []
        for path in PUBLIC.rglob("*.html"):
            text = path.read_text(encoding="utf-8", errors="ignore")
            if "Check out Amazon" in text or ">Bekijk op Amazon<" in text:
                offenders.append(str(path.relative_to(PUBLIC)))
            if path.name == "index.html" and path.parent.name in ("affiliate-disclosure",):
                pass
        self.assertEqual(offenders, [])
        for path in (PUBLIC / "affiliate-disclosure" / "index.html", PUBLIC / "nl" / "affiliate-disclosure" / "index.html"):
            self.assertNotIn("AliExpress", path.read_text(encoding="utf-8"))

    def test_advertise_pages(self):
        en = _read("advertise/index.html")
        nl = _read("nl/adverteren/index.html")
        self.assertIn("/briefing/2026-11-18-issue-1/", en)
        self.assertIn("/nl/briefing/2026-11-18-issue-1/", nl)
        for html in (en, nl):
            self.assertIn("€490", html)
            self.assertIn("€790", html)
            self.assertIn('class="cform"', html)
            self.assertIn('name="email"', html)
            self.assertNotIn("tbeugelink", html.lower())
        self.assertIn("€1,590", en)
        self.assertIn("€1.590", nl)
        self.assertIn("Weekly Briefing", en)
        self.assertIn("weekbriefing", nl.lower())

    def test_article_pages_include_the_newsletter_cta(self):
        pages = {
            "tesla-warranty-explained-us-uk-europe-battery-basic-used/index.html": "en",
            "nl/how-tesla-software-updates-work-guide/index.html": "nl",
            "starlink-brings-about-1000-satellites-down-on-purpose/index.html": "en",
        }
        for path, lang in pages.items():
            html = _read(path)
            start = html.find("<article")
            end = html.find("</article>")
            body = html[start:end]
            self.assertIn(f'action="{ML_ACTION[lang]}"', body, path)
            self.assertIn('class="nlbar-form"', body, path)
            self.assertIn(f'action="{ML_ACTION[lang]}"', html[html.find('class="nlside"'):], path)


if __name__ == "__main__":
    unittest.main()
