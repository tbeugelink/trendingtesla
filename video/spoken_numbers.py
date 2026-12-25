"""Spoken English for numbers in the Kokoro narration only.

Kokoro read "600,000" as "six hundred zero zero zero" (owner, 21 Dec 2026). The text sent to
Kokoro gets those numbers written out; captions, overlays and articles keep the digits.
Comma-grouped integers are written out (600,000 / 1,500,000 / $10,000 / 600,000-parameter).
A simple decimal such as 3.7 is spoken "three point seven": Kokoro otherwise treats the point
as a sentence stop and pauses. Version tokens that start with a letter (v15.2) and dotted
software strings (2026.42.3) stay as written. Years (2026), model names (EIM1, Model 3) and
small integers stay as written, because Kokoro already says those naturally.
"""
import re

_ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
         "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
_SCALES = ["", "thousand", "million", "billion", "trillion"]
_CURRENCY = {"$": "dollars", "€": "euros", "£": "pounds"}
_SINGULAR = {"dollars": "dollar", "euros": "euro", "pounds": "pound"}
# Optional currency, a comma-grouped integer, optional decimals, then whatever follows (suffix).
_GROUPED = re.compile(r"^([$€£]?)(\d{1,3}(?:,\d{3})+)(\.\d+)?(.*)$", re.S)
# A simple decimal token: 3.7 / 14.2 / 3.5, / $2.4. Not v15.2, not 2026.42.3.
_DECIMAL = re.compile(r"^([$€£]?)(\d+)\.(\d+)([.,;:!?)\"']*)$")


def _below_1000(n):
    words = []
    if n >= 100:
        words += [_ONES[n // 100], "hundred"]
        n %= 100
    if n >= 20:
        words.append(_TENS[n // 10] + ("-" + _ONES[n % 10] if n % 10 else ""))
    elif n or not words:
        words.append(_ONES[n])
    return " ".join(words)


def number_words(n):
    """1500000 -> 'one million five hundred thousand'."""
    n = int(n)
    if n == 0:
        return "zero"
    parts, scale = [], 0
    while n:
        n, chunk = divmod(n, 1000)
        if chunk:
            if scale >= len(_SCALES):
                raise ValueError("number too large")
            parts.insert(0, (_below_1000(chunk) + " " + _SCALES[scale]).strip())
        scale += 1
    return " ".join(parts)


def _point_digits(frac):
    """'7' -> ' point seven'; '25' -> ' point two five'."""
    return " point " + " ".join(_ONES[int(d)] for d in frac)


def speak_token(token):
    """One whitespace token as Kokoro should hear it. Unchanged unless it holds a grouped number or a simple decimal."""
    m = _GROUPED.match(token)
    if m:
        cur, digits, dec, rest = m.groups()
        n = int(digits.replace(",", ""))
        said = number_words(n)
        if dec:
            said += _point_digits(dec[1:])
        if rest.startswith("-"):
            rest = " " + rest[1:]  # 600,000-parameter -> six hundred thousand parameter
        if cur:
            unit = _CURRENCY[cur]
            if n == 1 and not dec:
                unit = _SINGULAR[unit]
            # keep trailing punctuation after the unit: $10,000. -> ten thousand dollars.
            tail = re.match(r"^([.,;:!?)\"']*)(.*)$", rest, re.S)
            return f"{said} {unit}{tail.group(1)}{(' ' + tail.group(2).lstrip()) if tail.group(2).strip() else ''}"
        return said + rest
    m = _DECIMAL.match(token)
    if not m:
        return token
    cur, whole, frac, punct = m.groups()
    said = number_words(int(whole)) + _point_digits(frac)
    if cur:
        unit = _CURRENCY[cur]
        if int(whole) == 1 and frac == "0":
            unit = _SINGULAR[unit]
        return f"{said} {unit}{punct}"
    return said + punct


def speak(text):
    """Whole narration with grouped numbers and simple decimals written out. Word count may grow."""
    return " ".join(speak_token(w) for w in (text or "").split())
