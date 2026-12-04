#!/usr/bin/env python3
"""Newsletter language choice: default follows the page, and each option posts to its form."""
import sys
import unittest
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import build  # noqa: E402

PUBLIC = ROOT / "public"
GROUP = {
    "en": "204278461417653529",
    "nl": "204278461578085713",
}
FORM = {
    "en": "204278464923042953",
    "nl": "204278465066697878",
}
LEGEND = {
    "en": "Newsletter language:",
    "nl": "Taal van de nieuwsbrief:",
}
ORDER = {"en": ("en", "nl"), "nl": ("nl", "en")}
LABEL = {"en": "English", "nl": "Nederlands"}


class _Forms(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.forms = []
        self.ids = []
        self._form = None
        self._legend = False
        self._buf = []

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        if tag == "form" and "nlbar-form" in (attr.get("class") or "").split():
            self._form = {"action": attr.get("action") or "", "radios": [], "legend": "", "labels": []}
            self.forms.append(self._form)
        elif self._form is not None and tag == "input" and attr.get("name") == "nl-lang":
            self._form["radios"].append(attr)
        elif self._form is not None and tag == "span" and "nllang-l" in (attr.get("class") or "").split():
            self._legend = True
            self._buf = []
            if attr.get("id"):
                self.ids.append(attr["id"])

    def handle_endtag(self, tag):
        if tag == "span" and self._legend and self._form is not None:
            self._form["legend"] = "".join(self._buf).strip()
            self._legend = False
        elif tag == "form":
            self._form = None

    def handle_data(self, data):
        if self._legend:
            self._buf.append(data)
        elif self._form is not None and data.strip() in LABEL.values():
            self._form["labels"].append(data.strip())


def _check(testcase, html, lang):
    parser = _Forms()
    parser.feed(html)
    testcase.assertGreaterEqual(len(parser.forms), 1, lang)
    testcase.assertEqual(len(parser.ids), len(set(parser.ids)))
    other = "nl" if lang == "en" else "en"
    for form in parser.forms:
        testcase.assertEqual(form["legend"], LEGEND[lang])
        testcase.assertIn(f"/forms/{FORM[lang]}/subscribe", form["action"])
        testcase.assertNotIn(FORM[other], form["action"])
        testcase.assertEqual([radio["value"] for radio in form["radios"]], list(ORDER[lang]))
        testcase.assertEqual(form["labels"], [LABEL[code] for code in ORDER[lang]])
        checked = [radio for radio in form["radios"] if "checked" in radio]
        testcase.assertEqual(len(checked), 1)
        testcase.assertEqual(checked[0]["value"], lang if lang == "nl" else "en")
        by_value = {radio["value"]: radio for radio in form["radios"]}
        for code in ("en", "nl"):
            radio = by_value[code]
            testcase.assertEqual(radio["data-group"], GROUP[code])
            testcase.assertIn(f"/forms/{FORM[code]}/subscribe", radio["data-ml"])
            testcase.assertNotIn(FORM["nl" if code == "en" else "en"], radio["data-ml"])
    testcase.assertIn("data-ml", html)
    testcase.assertIn("body.delete('nl-lang')", html)
    testcase.assertNotIn("api_key", html.lower())
    testcase.assertNotIn("api-key", html.lower())


class NewsletterLanguageTests(unittest.TestCase):
    def test_group_ids_match_the_mailerlite_forms(self):
        self.assertEqual(build.ML_GROUPS["en"], GROUP["en"])
        self.assertEqual(build.ML_GROUPS["nl"], GROUP["nl"])
        self.assertIn(FORM["en"], build.ml_endpoint("en"))
        self.assertIn(FORM["nl"], build.ml_endpoint("nl"))

    def test_every_signup_renders_the_choice(self):
        pieces = {
            "bar": build.ml_bar,
            "rail": lambda lang: build.rail_signup(lang, script=True),
            "sticky": build.nl_sticky,
            "page": build.ml_signup,
        }
        for name, fn in pieces.items():
            for lang in ("en", "nl"):
                with self.subTest(piece=name, lang=lang):
                    _check(self, fn(lang), lang)

    def test_published_pages_default_to_the_page_language(self):
        pages = {
            "index.html": ("en", 1),
            "nl/index.html": ("nl", 1),
            "tesla-warranty-explained-us-uk-europe-battery-basic-used/index.html": ("en", 3),
            "nl/how-tesla-software-updates-work-guide/index.html": ("nl", 3),
            "briefing/index.html": ("en", 3),
            "nl/briefing/index.html": ("nl", 3),
            "newsletter/index.html": ("en", 1),
            "nl/nieuwsbrief/index.html": ("nl", 1),
        }
        for path, (lang, least) in pages.items():
            file = PUBLIC / path
            self.assertTrue(file.is_file(), path)
            html = file.read_text(encoding="utf-8")
            with self.subTest(path=path):
                _check(self, html, lang)
                self.assertGreaterEqual(html.count('class="nllang"'), least, path)


if __name__ == "__main__":
    unittest.main()
