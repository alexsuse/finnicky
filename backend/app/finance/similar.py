"""Find merchants whose descriptions are variants of each other (D18).

Itaú prints one place in many ways: with or without spaces, with a "-CT" marker cut into
the name, behind processor prefixes (IFD*, MP *, PG *), and checking-account memos carry
dates or terminal numbers ("PIX TRANSF NAME03 11", "RSCSS SHOP 0611", "SAQUE BANCO24H
951786990"). The merchant key stays conservative (D12); this module only *proposes*
similar merchants and a category for the owner to confirm. Nothing is applied silently.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher

# Processor, channel and payment-form prefixes that do not identify the merchant.
_PREFIXES_RE = re.compile(
    r"^(?:(?:estorno|pix qrs|rscss|rsccs|pag boleto|pagamento tributo|deb autor|da|ifd|mp|pg|"
    r"dl|dm|hna|bpg|ig|sl|cappta|mep|jim\.com|zig|natura pay)\b[\s*]*)+"
)
_PIX_PERSON_RE = re.compile(r"^pix transf (.*?)\s*\d{2} \d{2}$")
_PIX_QR_DATE_RE = re.compile(r"^(pix qrs .*?)\s*\d{2} \d{2}$")
_DEBIT_DATE_RE = re.compile(r"^((?:rscss|rsccs) .*?)\s*\d{4}$")
_CASH_RE = re.compile(r"^saque banco24h\b")
_CT_MARKER_RE = re.compile(r"-ct")
_TRAILING_NUMBER_RE = re.compile(r"\d{5,}$")
_NON_ALNUM_RE = re.compile(r"[^0-9a-z]")

EXACT = 1.0
CONTAINED = 0.95
MIN_FUZZY = 0.85
MIN_CONTAINED_LENGTH = 6


@dataclass(frozen=True)
class Family:
    """A loose identity: `kind` separates people (PIX transfers) from merchants."""

    kind: str  # "person" or "merchant"
    text: str
    truncated: bool = False  # Itaú cut the printed name and inserted "-CT".


def merchant_family(key: str) -> Family:
    """Reduce a merchant key (already casefolded, accent-free) to its comparable core."""
    person = _PIX_PERSON_RE.match(key)
    if person:
        return Family("person", _NON_ALNUM_RE.sub("", person.group(1)))
    if _CASH_RE.match(key):
        return Family("merchant", "saquebanco24h")
    text = _PIX_QR_DATE_RE.sub(r"\1", key)
    text = _DEBIT_DATE_RE.sub(r"\1", text)
    text = _PREFIXES_RE.sub("", text)
    truncated = bool(_CT_MARKER_RE.search(text))
    text = _CT_MARKER_RE.sub("", text)
    text = _NON_ALNUM_RE.sub("", text)
    text = _TRAILING_NUMBER_RE.sub("", text)
    return Family("merchant", text, truncated)


def _is_subsequence(short: str, long_: str) -> bool:
    letters = iter(long_)
    return all(char in letters for char in short)


def similarity(a: Family, b: Family) -> float:
    """Score two families. People match only on the identical printed name (never fuzzy)."""
    if a.kind != b.kind or not a.text or not b.text:
        return 0.0
    if a.text == b.text:
        return EXACT
    if a.kind == "person":
        return 0.0
    short, long_ = sorted((a.text, b.text), key=len)
    if len(short) >= MIN_CONTAINED_LENGTH and long_.startswith(short):
        return CONTAINED
    # Fuzzy only where letters went missing: a "-CT" cut, or one name inside the other.
    # Two complete names that merely end differently are different places ("... Res" vs
    # "... Pis" at the same club).
    if not (a.truncated or b.truncated or _is_subsequence(short, long_)):
        return 0.0
    ratio = SequenceMatcher(None, a.text, b.text).ratio()
    return ratio if ratio >= MIN_FUZZY else 0.0


def preselect(score: float) -> bool:
    """Exact and contained variants are pre-checked; fuzzy ones need an explicit tick."""
    return score >= CONTAINED
