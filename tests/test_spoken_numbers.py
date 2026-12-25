import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "video"))
from spoken_numbers import number_words, speak, spoken_groups  # noqa: E402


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
            "It raised $2.4 billion today": "It raised two point four billion dollars today",
            "€1.5 million": "one point five million euros",
            "€1.5 million,": "one point five million euros,",
            "$2.4 billion.": "two point four billion dollars.",
            "$250,000 billion": "two hundred fifty thousand billion dollars",
            "$250,000 billion.": "two hundred fifty thousand billion dollars.",
            "$3.50": "three dollars and fifty cents",
            "$3.50.": "three dollars and fifty cents.",
            "€3.50": "three euros and fifty cents",
            "£3.50": "three pounds fifty",
            "$1.50": "one dollar and fifty cents",
            "$1.01": "one dollar and one cent",
            "3.7%": "three point seven percent",
            "3.7%.": "three point seven percent.",
            "3.7-kilowatt": "three point seven kilowatt",
            "3.7-kilowatt.": "three point seven kilowatt.",
            "$5 billion": "$5 billion",
            "$5 billion.": "$5 billion.",
        }
        for src, want in cases.items():
            self.assertEqual(speak(src), want, src)

    def test_caption_groups_follow_the_script_words(self):
        # Captions keep the digits. Each script word still owns a time span after
        # speak() moves the currency unit onto the scale word.
        text = "It raised $2.4 billion today"
        words = text.split()
        groups = spoken_groups(text)
        self.assertEqual(len(groups), len(words))
        self.assertEqual(groups[2], ["two", "point", "four"])
        self.assertEqual(groups[3], ["billion", "dollars"])
        self.assertEqual(" ".join(w for g in groups for w in g), speak(text))
        grouped = "$250,000 billion."
        groups = spoken_groups(grouped)
        self.assertEqual(len(groups), 2)
        self.assertEqual(groups[0], ["two", "hundred", "fifty", "thousand"])
        self.assertEqual(groups[1], ["billion", "dollars."])
        kept = spoken_groups("$5 billion")
        self.assertEqual(kept, [["$5"], ["billion"]])

    def test_number_words(self):
        self.assertEqual(number_words(1001), "one thousand one")
        self.assertEqual(number_words(2_000_000_000), "two billion")
        self.assertEqual(number_words(110), "one hundred ten")


if __name__ == "__main__":
    unittest.main()
