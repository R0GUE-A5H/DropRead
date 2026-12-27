"""High-precision English cues. An unrecognized construction is not entailment."""

import re

_AMOUNT = r"(?:[$£€₹]|\b(?:usd|gbp|eur|inr|rs)\.?)\s*\d[\d,.]*|\d[\d,.]*\s*(?:(?:million|billion|thousand|trillion|crore|lakh)\s+)?(?:usd|gbp|eur|inr|dollars?|pounds?|euros?|rupees?)\b"
_DATE = r"\b(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|today|yesterday|tomorrow|january|february|march|april|may|june|july|august|september|october|november|december)\b|\b(?:19|20)\d\d-\d\d-\d\d\b|\b(?:in|during|since|by|from|until|of)\s+(?:19|20)\d\d\b|\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b"
_CAUSE = r"\b(?:because|due to|caused by|caused|owing to|as a result of|attributed to|led to)\b"
_UNCERTAIN = r"\b(?:may(?!\s+\d)|might|could|would|will|reportedly|allegedly|plans?|planned|pending|proposed|predicted|projected|forecast|expected|intends?|uncertain|unconfirmed|possible|possibly|likely)\b"
_NEGATIVE = r"\b(?:never|not|no|denied|without)\b|n['’]t\b"
_ORDERED = r"\b(acquired|bought|purchased|sold|defeated|sued|hired|owns|acquires|acquire|buy|purchases|sells|supplied)\b"
_UNITS = {
    "$": "usd",
    "dollar": "usd",
    "dollars": "usd",
    "£": "gbp",
    "pound": "gbp",
    "pounds": "gbp",
    "€": "eur",
    "euro": "eur",
    "euros": "eur",
    "₹": "inr",
    "rs": "inr",
    "rupees": "inr",
    "rupee": "inr",
}


def detail(topic, sentence):
    q, s = topic.casefold(), sentence.casefold()
    if re.search(
        r"\b(did|was|were|has|received|approved|completed)\b", q
    ) and re.search(_UNCERTAIN + "|" + _NEGATIVE, s):
        return False
    if re.search(r"\bwhen\b|\bwhat date\b", q) and not re.search(_DATE, s):
        return False
    if re.search(r"\bwhy\b|\bcause\b", q) and not re.search(_CAUSE + r"\s+\w+", s):
        return False
    if re.search(r"\b(?:percentage|percent|per cent)\b", q):
        return bool(re.search(r"\d\s*(?:%|per\s*cent\b)", s))
    if m := re.search(r"\bhow many\s+(\w+)", q):
        return bool(re.search(r"\b\d[\d,]*\s+" + re.escape(m[1]) + r"\b", s))
    if re.search(r"\b(how much|price|prices|pricing|cost)\b", q):
        return bool(re.search(_AMOUNT, s))
    return True


def relation(text):
    match = re.search(_ORDERED, text)
    if not match:
        return None
    verb = match[1]
    before = text[: match.start()].strip()
    after = text[match.end() :].strip(" .!?")
    if after.startswith("by "):
        before, after = after[3:], re.sub(r"\s+(was|is|were|been)$", "", before)
    before = re.sub(r"^(?:the )?", "", before)
    after = re.split(r"\s+(?:in|on|for|during|yesterday|last)\b", after)[0]
    if verb in (
        "acquired",
        "acquire",
        "acquires",
        "bought",
        "buy",
        "purchased",
        "purchases",
    ):
        verb = "buy"
    return verb, before, after


def compatible(claim, source):
    """Match modality, direction and typed quantities within a cited statement."""
    if bool(re.search(_UNCERTAIN, claim)) != bool(re.search(_UNCERTAIN, source)):
        return False
    if bool(re.search(_NEGATIVE, claim)) != bool(re.search(_NEGATIVE, source)):
        return False
    if re.search(_CAUSE, claim) and not re.search(_CAUSE, source):
        return False
    if (roles := relation(claim)) and roles != relation(source):
        return False
    for text in (claim, source):
        if not text.strip():
            return False

    def units(text):
        tokens = re.findall(
            r"[$£€₹]|\b(?:million|billion|thousand|trillion|lakh|crore|dollars?|pounds?|euros?|rupees?|usd|eur|inr|gbp|rs)\b",
            text,
        )
        return {_UNITS.get(t, t) for t in tokens}

    if not units(claim) <= units(source):
        return False
    for n, unit in re.findall(r"\b(\d+)\s+([a-z]{3,})\b", claim):
        if unit not in {
            "and",
            "the",
            "was",
            "per",
            "percent",
            "for",
            "from",
            "with",
            "during",
        } and not re.search(r"\b" + n + r"\s+" + unit + r"\b", source):
            return False
    return True
