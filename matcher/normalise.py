"""Shared normalisation for the matcher.

Every comparison in blocking, the baseline and the feature extractor goes
through these functions, so that a difference in results is never caused by
two modules normalising the same string differently.

Pure functions. No I/O.
"""

from __future__ import annotations

import re
import unicodedata

# Characters that carry no matching signal in a UK name or address.
_PUNCT = re.compile(r"[^a-z0-9 ]")
_SPACES = re.compile(r"\s+")

# Street-type abbreviations seen in UK address lines. Expanded rather than
# stripped: "26 Elm Rd" and "26 Elm Road" should look identical, but
# "26 Elm" and "26 Elm Road" should not.
_STREET_TYPES = {
    "rd": "road", "st": "street", "ave": "avenue", "av": "avenue",
    "cl": "close", "ct": "court", "cres": "crescent", "dr": "drive",
    "gdns": "gardens", "gr": "grove", "la": "lane", "ln": "lane",
    "pk": "park", "pl": "place", "sq": "square", "ter": "terrace",
    "wy": "way", "hse": "house", "flt": "flat", "apt": "flat",
}


def strip_accents(s: str) -> str:
    """Remove diacritics. Zoe and Zoë must compare equal.

    The generator strips accents from 35% of captured names, which is what
    a real CRM does when a form or an import cannot take them.
    """
    return "".join(
        c for c in unicodedata.normalize("NFKD", s)
        if not unicodedata.combining(c)
    )


def norm_name(s: str) -> str:
    """Lowercase, accent-free, letters only.

    Hyphens and apostrophes are removed rather than kept, so that
    O'Brien / OBrien and Smith-Jones / Smith Jones collapse together.
    """
    if not s:
        return ""
    s = strip_accents(s).lower()
    s = _PUNCT.sub("", s)
    return _SPACES.sub(" ", s).strip()


def norm_postcode(s: str) -> str:
    """Uppercase, no spaces. BD7 1DP and bd71dp become BD71DP."""
    if not s:
        return ""
    return re.sub(r"\s+", "", strip_accents(s)).upper()


def outward_code(s: str) -> str:
    """The first half of a UK postcode: BD71DP -> BD7.

    A UK inward code is always exactly three characters, so the outward code
    is everything before the last three. Splitting on whitespace instead
    would silently return the whole postcode when the space is missing,
    which is exactly the bug that put a false signal in the Phase 1 data.
    """
    pc = norm_postcode(s)
    return pc[:-3] if len(pc) > 3 else ""


def inward_code(s: str) -> str:
    """The second half: BD71DP -> 1DP."""
    pc = norm_postcode(s)
    return pc[-3:] if len(pc) > 3 else ""


def norm_address(s: str) -> str:
    """Lowercase, punctuation-free, street types expanded."""
    if not s:
        return ""
    s = strip_accents(s).lower()
    s = _PUNCT.sub(" ", s)
    words = [_STREET_TYPES.get(w, w) for w in s.split()]
    return " ".join(words)


def house_number(s: str) -> str:
    """The leading number of an address line, if there is one.

    Kept separate from the rest of the line because a different house number
    on the same street is strong evidence of a different household, while
    Levenshtein distance over the whole line barely notices it.
    """
    if not s:
        return ""
    m = re.match(r"\s*(\d+[a-zA-Z]?)\b", strip_accents(s))
    return m.group(1).lower() if m else ""


def email_domain(s: str) -> str:
    """Everything after the @, lowercased. Empty if there is no @."""
    if not s or "@" not in s:
        return ""
    return strip_accents(s).lower().rsplit("@", 1)[1].strip()


def email_local(s: str) -> str:
    """Everything before the @, lowercased."""
    if not s or "@" not in s:
        return ""
    return strip_accents(s).lower().rsplit("@", 1)[0].strip()
