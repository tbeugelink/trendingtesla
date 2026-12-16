#!/usr/bin/env python3
"""Amazon price parsing, a cut-off read, and a blocked run keeping stored prices."""
import http.client
import importlib.util
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location(
    "refresh_product_prices", ROOT / "tools" / "refresh-product-prices.py")
prices = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(prices)

MOBILE = (
    '{"mobile_buybox_group_1":[{"displayPrice":"€\u00a0620,00","priceAmount":620.00,'
    '"currencySymbol":"€"}]}'
)
DESKTOP = (
    '{"desktop_buybox_group_1":[{"displayPrice":"€179.00","priceAmount":179.00,'
    '"currencySymbol":"€"}]}'
)


class PriceTests(unittest.TestCase):
    def test_mobile_and_desktop_buybox_prices(self):
        self.assertEqual(prices.euro_price(MOBILE), 620.0)
        self.assertEqual(prices.euro_price(DESKTOP), 179.0)

    def test_a_captcha_page_has_no_price(self):
        self.assertIsNone(prices.euro_price("captcha please"))

    def test_a_thin_run_keeps_stored_amazon_prices(self):
        stored = {f"B00000000{i}": {"eur": 10 + i, "fetched": "2026-11-24T21:17:09+01:00"} for i in range(6)}
        found = {"B000000000": {"eur": 12.5, "fetched": "2026-12-16T12:00:00+01:00", "source": "amazon.nl"}}
        merged, kept = prices.keep_amazon_prices(found, stored)
        self.assertEqual(kept, 5)
        self.assertEqual(merged["B000000000"]["eur"], 12.5)
        self.assertEqual(merged["B000000001"]["fetched"], "2026-11-24T21:17:09+01:00")

    def test_a_full_run_drops_a_single_miss(self):
        stored = {f"B00000000{i}": {"eur": 10 + i, "fetched": "old"} for i in range(4)}
        found = {key: {"eur": row["eur"], "fetched": "new"} for key, row in list(stored.items())[:3]}
        merged, kept = prices.keep_amazon_prices(found, stored)
        self.assertEqual(kept, 0)
        self.assertNotIn("B000000003", merged)

    def test_ali_rows_are_not_treated_as_amazon(self):
        stored = {"ali:1005010376504158": {"eur": 9.5, "fetched": "old"}}
        merged, kept = prices.keep_amazon_prices({}, stored)
        self.assertEqual(kept, 0)
        self.assertEqual(merged, {})


class FetchTests(unittest.TestCase):
    def test_incomplete_read_is_retried(self):
        class Page:
            status = 200

            def read(self):
                return b"ok"

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        calls = {"n": 0}

        def urlopen(req, timeout=0):
            calls["n"] += 1
            if calls["n"] == 1:
                raise http.client.IncompleteRead(b"partial")
            return Page()

        with mock.patch.object(prices.urllib.request, "urlopen", urlopen), mock.patch.object(prices.time, "sleep"):
            status, text = prices.fetch_text("https://www.amazon.nl/gp/aw/d/B0BW16BBKQ", timeout=5)
        self.assertEqual((status, text), (200, "ok"))
        self.assertEqual(calls["n"], 2)


if __name__ == "__main__":
    unittest.main()
