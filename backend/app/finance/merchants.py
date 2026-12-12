"""Merchant identity used to apply one category to every transaction of a merchant."""

import unicodedata

# Bump only with a migration that recomputes transactions.merchant_key.
MERCHANT_KEY_VERSION = 1


def merchant_key(description: str) -> str:
    """Return a conservative merchant key: ignore case, accents and extra whitespace.

    Store numbers, processor prefixes and punctuation are kept on purpose: a merchant-wide
    category must never silently reach a different merchant.
    """
    decomposed = unicodedata.normalize("NFKD", description)
    without_accents = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(without_accents.casefold().split())
