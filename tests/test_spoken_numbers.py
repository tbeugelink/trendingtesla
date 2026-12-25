import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "video"))
from spoken_numbers import number_words, speak  # noqa: E402


class SpokenNumbers(unittest.TestCase):
    def test_cases(self):
        cases = {
            "600,000": "six hundred thousand",
            "600,000-parameter": "six hundred thousand parameter",
            "1,500,000": "one million five hundred thousand",
            "25,000": "twenty-five thousand",
            "$600,000": "six hundred thousand dollars",
            "$10,000": "ten thousand dollars",
            "1,000": "one thousand",
            "$600,000.": "six hundred thousand dollars.",
            "25,000,": "twenty-five thousand,",
            "2026": "2026",
            "3.5 million": "three point five million",
            "3.7": "three point seven",
            "3.7 kilowatts": "three point seven kilowatts",
            "3.7.": "three point seven.",
            "14.2": "fourteen point two",
            "24": "24",
            "115": "115",
            "EIM1": "EIM1",
            "Model 3": "Model 3",
            "FSD 14.2": "FSD fourteen point two",
            "v15.2": "v15.2",
            "2026.42.3": "2026.42.3",
        }
        for src, want in cases.items():
            self.assertEqual(speak(src), want, src)

    def test_number_words(self):
        self.assertEqual(number_words(1001), "one thousand one")
        self.assertEqual(number_words(2_000_000_000), "two billion")
        self.assertEqual(number_words(110), "one hundred ten")


if __name__ == "__main__":
    unittest.main()
