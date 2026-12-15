"""Default treatment of checking-account rows when the owner has no rule (D17)."""

import re

# Investment movements between the checking account and the owner's own investments:
# applications (APLIC...), redemptions (RESGATE...), yields (REND / RENDIMENTO) and
# product names. Matched as whole words on the merchant key (casefolded, no accents).
_OWN_INVESTMENT_RE = re.compile(
    r"\b(aplic|aplicac\w*|resgate\w*|rend|rendimentos?|cdb|lci|lca|poupanca)\b"
)


def default_bank_treatment(key: str, amount_centavos: int) -> str:
    """Investment movements are transfers; otherwise debits are expenses, credits income."""
    if _OWN_INVESTMENT_RE.search(key):
        return "transfer"
    return "expense" if amount_centavos < 0 else "income"
