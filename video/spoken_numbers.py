"""Spoken English for numbers in the Kokoro narration only.

Kokoro read "600,000" as "six hundred zero zero zero" (owner, 21 Dec 2026). The text sent to
Kokoro gets those numbers written out; captions, overlays and articles keep the digits.
Comma-grouped integers are written out (600,000 / 1,500,000 / $10,000 / 600,000-parameter).
A simple decimal such as 3.7 is spoken "three point seven": Kokoro otherwise treats the point
as a sentence stop and pauses. The same pause happens on 3.7% and 3.7-kilowatt, so those
become "three point seven percent" and "three point seven kilowatt". A currency amount with
cents is spoken as money: $3.50 is "three dollars and fifty cents", £3.50 is "three pounds
fifty". When a rewritten currency amount is followed by thousand, million, billion or
trillion, the unit moves after the scale word: $2.4 billion is "two point four billion
dollars". A whole currency amount with a scale word, such as $5 billion, stays as written.
Version tokens that start with a letter (v15.2) and dotted software strings (2026.42.3) stay
as written. Years (2026), model names (EIM1, Model 3) and small integers stay as written,
because Kokoro already says those naturally.
"""
import re

_ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
         "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
_SCALES = ["", "thousand", "million", "billion", "trillion"]
_CURRENCY = {"$": "dollars", "€": "euros", "£": "pounds"}
_SINGULAR = {"dollars": "dollar", "euros": "euro", "pounds": "pound"}
_SCALE_WORD = re.compile(r"^(thousand|million|billion|trillion)([.,;:!?)\"']*)$", re.I)
# Optional currency, a comma-grouped integer, optional decimals, then whatever follows (suffix).
_GROUPED = re.compile(r"^([$€£]?)(\d{1,3}(?:,\d{3})+)(\.\d+)?(.*)$", re.S)
# A simple decimal token: 3.7 / 14.2 / 3.5, / $2.4 / $3.50 / 3.7% / 3.7-kilowatt.
# Not v15.2, not 2026.42.3.
_DECIMAL = re.compile(r"^([$€£]?)(\d+)\.(\d+)(%?)(-[A-Za-z0-9]+)?([.,;:!?)\"']*)$")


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


def _unit(cur, singular):
    unit = _CURRENCY[cur]
    return _SINGULAR[unit] if singular else unit


def _money_cents(cur, whole, frac, punct):
    """$3.50 -> 'three dollars and fifty cents'; £3.50 -> 'three pounds fifty'."""
    dollars = int(whole)
    cents = int(frac)
    unit = _unit(cur, dollars == 1)
    said = f"{number_words(dollars)} {unit}"
    if cents:
        if cur == "£":
            said += f" {number_words(cents)}"
        else:
            cent = "cent" if cents == 1 else "cents"
            said += f" and {number_words(cents)} {cent}"
    return said + punct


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
            unit = _unit(cur, n == 1 and not dec)
            # keep trailing punctuation after the unit: $10,000. -> ten thousand dollars.
            tail = re.match(r"^([.,;:!?)\"']*)(.*)$", rest, re.S)
            return f"{said} {unit}{tail.group(1)}{(' ' + tail.group(2).lstrip()) if tail.group(2).strip() else ''}"
        return said + rest
    m = _DECIMAL.match(token)
    if not m:
        return token
    cur, whole, frac, pct, suffix, punct = m.groups()
    if cur and len(frac) == 2 and not pct and not suffix:
        return _money_cents(cur, whole, frac, punct)
    said = number_words(int(whole)) + _point_digits(frac)
    if pct:
        said += " percent"
    if suffix:
        said += " " + suffix[1:]  # 3.7-kilowatt -> three point seven kilowatt
    if cur:
        unit = _unit(cur, int(whole) == 1 and set(frac) <= {"0"})
        return f"{said} {unit}{punct}"
    return said + punct


def _scale_token(token):
    """('billion', '.') for 'billion.', else None."""
    m = _SCALE_WORD.match(token or "")
    return m.groups() if m else None


def _currency_amount(token):
    return bool(token) and token[0] in _CURRENCY


def _without_unit(token, said):
    """Drop the trailing currency unit from a rewritten amount, keeping the number words."""
    m = _GROUPED.match(token) or _DECIMAL.match(token)
    if not m or not token or token[0] not in _CURRENCY:
        return said
    # The unit is the last word of the rewritten amount, before any punctuation that
    # speak_token kept. Scale merges only happen when the amount itself has no punctuation.
    parts = said.split()
    if parts and parts[-1] in set(_CURRENCY.values()) | set(_SINGULAR.values()):
        return " ".join(parts[:-1])
    return said


def spoken_groups(text):
    """Spoken words for each original script word. A scale word may take the currency unit.

    len(groups) equals the script word count, so caption timing can stay on the digits.
    """
    words = (text or "").split()
    groups = []
    i = 0
    while i < len(words):
        token = words[i]
        nxt = words[i + 1] if i + 1 < len(words) else None
        scale = _scale_token(nxt) if nxt else None
        said = speak_token(token)
        if scale and said != token and _currency_amount(token) and not re.search(r"[.,;:!?]$", token):
            scale_word, punct = scale
            number = _without_unit(token, said)
            unit = said.split()[-1]
            groups.append(number.split() or [token])
            groups.append(f"{scale_word} {unit}{punct}".split())
            i += 2
            continue
        groups.append(said.split() or [token])
        i += 1
    return groups


def speak(text):
    """Whole narration with grouped numbers and simple decimals written out. Word count may grow."""
    return " ".join(word for group in spoken_groups(text) for word in group)
