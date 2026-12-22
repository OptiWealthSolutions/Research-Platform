"""Extract published FX *calls* from bank / fund research.

Honest scope: desks' structured trade tickets (entry / take-profit / stop) live
behind login walls and are a licensed data product — we do NOT fabricate price
levels. What IS public in the research we hold is the *directional stance*: which
currency/pair a note is about and whether the desk's tone is bullish / bearish.
This module turns each bank/fund note that names a currency into one or more
"calls" (institution · date · pair · bias · thesis) — the real, non-fabricated
half of a trade-ideas board.
"""
import re

# Tradable currencies we recognise, with a default counter for singles.
_CCY = ["EUR", "USD", "GBP", "JPY", "CHF", "AUD", "NZD", "CAD", "CNY", "CNH",
        "SEK", "NOK", "MXN", "INR"]
_CCY_SET = set(_CCY)
# currency words -> code (for titles that say "dollar" not "USD")
_WORDS = {
    "dollar": "USD", "greenback": "USD", "euro": "EUR", "sterling": "GBP",
    "pound": "GBP", "cable": "GBP", "yen": "JPY", "franc": "CHF",
    "aussie": "AUD", "kiwi": "NZD", "loonie": "CAD", "yuan": "CNY",
    "renminbi": "CNY", "krona": "SEK", "krone": "NOK", "rupee": "INR", "peso": "MXN",
}
# country / region words -> the currency a note about them bears on
_COUNTRY = {
    "united states": "USD", "u.s.": "USD", "america": "USD", "american": "USD",
    "fed": "USD", "treasury": "USD", "euro area": "EUR", "eurozone": "EUR",
    "europe": "EUR", "european": "EUR", "germany": "EUR", "german": "EUR",
    "france": "EUR", "french": "EUR", "italy": "EUR", "italian": "EUR",
    "spain": "EUR", "belgian": "EUR", "belgium": "EUR", "ecb": "EUR",
    "united kingdom": "GBP", "britain": "GBP", "british": "GBP", "boe": "GBP",
    "japan": "JPY", "japanese": "JPY", "boj": "JPY", "tokyo": "JPY",
    "switzerland": "CHF", "swiss": "CHF", "snb": "CHF",
    "canada": "CAD", "canadian": "CAD", "australia": "AUD", "australian": "AUD",
    "new zealand": "NZD", "china": "CNY", "chinese": "CNY", "pboc": "CNY",
    "norway": "NOK", "norwegian": "NOK", "sweden": "SEK", "swedish": "SEK",
    "india": "INR", "indian": "INR", "mexico": "MXN",
}
_PAIR_RE = re.compile(r"\b(" + "|".join(_CCY) + r")\s*[/\-]?\s*(" + "|".join(_CCY) + r")\b")
_SINGLE_RE = re.compile(r"\b(" + "|".join(_CCY) + r")\b")
_WORD_RE = re.compile(r"\b(" + "|".join(_WORDS) + r")\b", re.I)
_COUNTRY_RE = re.compile(r"\b(" + "|".join(re.escape(k) for k in _COUNTRY) + r")\b", re.I)
_DXY_RE = re.compile(r"\b(dxy|dollar index|broad dollar)\b", re.I)

# directional cues that override / sharpen the EmbeddingProp tone
_BULL = re.compile(r"\b(bullish|rally|rallies|surge|soar|stronger|strength|gains?|"
                   r"upside|appreciat\w+|firm\w*|outperform|overweight|buy|long\b|higher|hawkish)\b", re.I)
_BEAR = re.compile(r"\b(bearish|sell-?off|slump|plunge|weaker|weakness|fall\w*|drop\w*|"
                   r"downside|depreciat\w+|soft\w*|underperform|underweight|sell|short\b|lower|dovish)\b", re.I)


# currencies quoted USD/xxx by market convention (EUR, GBP, AUD, NZD are quoted xxx/USD)
_USD_BASE = {"JPY", "CHF", "CAD", "CNY", "CNH", "SEK", "NOK", "MXN", "INR"}


def _norm_pair(a, b):
    if a == b:
        return None
    return f"{a}/{b}"


def _title_bias(title):
    """Cue words of the headline; both sides or none = neutral. They describe the base of a pair written A/B."""
    up, down = bool(_BULL.search(title)), bool(_BEAR.search(title))
    return "neutral" if up == down else "bullish" if up else "bearish"


def extract_calls(paper, *, max_pairs=2):
    """Return a list of call dicts for one paper, or [] when its HEADLINE names no pair and no currency that moves.

    Each call: {pair, bias}. Caller adds institution/date/source/etc.

    Only the headline counts (2026-12-23): country tags and words of the abstract gave most calls to notes that were
    not about that currency, and one tone was given to every pair, so "dollar higher" read bullish EUR/USD and the side
    of USD/JPY was inverted. Direction = the one written for each currency (`newsengine.written_direction`); a pair
    written A/B without a verb falls back on the cue words of the headline, which bear on A.
    """
    from . import newsengine as ne
    title = paper.title or ""
    label = {1: "bullish", -1: "bearish", 0: "neutral"}
    known = [c for c in ne.CCY_NAME if c in _CCY_SET]

    pair = ne.title_pair(title)
    if pair and pair[0] in _CCY_SET and pair[1] in _CCY_SET:
        base, quote = pair
        side = (ne.written_direction(title, base) if base in known else 0) or \
            (-ne.written_direction(title, quote) if quote in known else 0)
        explicit = bool(ne._PAIR.search(ne.slashed(ne.clean(title))))
        return [{"pair": f"{base}/{quote}", "bias": label[side] if side or not explicit else _title_bias(title)}]

    out = []
    for c in known:                                   # one currency that the headline says rises or falls
        side = ne.written_direction(title, c)
        if not side:
            continue
        if c == "USD":
            out.append({"pair": "DXY", "bias": label[side]})
        elif c in _USD_BASE:                          # yen up = USD/JPY down
            out.append({"pair": f"USD/{c}", "bias": label[-side]})
        else:
            out.append({"pair": f"{c}/USD", "bias": label[side]})
    return out[:max_pairs]
