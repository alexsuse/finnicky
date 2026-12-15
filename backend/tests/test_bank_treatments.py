"""D17 default treatments for checking-account rows. Synthetic memos only."""

import pytest

from app.finance.merchants import merchant_key
from app.finance.treatments import default_bank_treatment


@pytest.mark.parametrize(
    ("memo", "amount", "expected"),
    [
        ("SINTETICO APLICACAO CDB", -100000, "transfer"),
        ("SINTETICO APLIC AUT MAIS", -5000, "transfer"),
        ("SINTETICO RESGATE CDB", 30000, "transfer"),
        ("SINTETICO REND PAGO APLIC AUT", 2550, "transfer"),
        ("Sintético Rendimento Poupança", 100, "transfer"),
        ("SINTETICO LCI EXEMPLO", -100, "transfer"),
        ("SINTETICO PIX MERCADO EXEMPLO", -15000, "expense"),
        ("SINTETICO SALARIO EMPRESA EXEMPLO", 500000, "income"),
        # Whole words only: these merchants are not investments.
        ("SINTETICO RENDA DECOR", -100, "expense"),
        ("SINTETICO APLICATIVO", -100, "expense"),
        ("SINTETICO CDBX LOJA", -100, "expense"),
    ],
)
def test_default_bank_treatment(memo, amount, expected):
    assert default_bank_treatment(merchant_key(memo), amount) == expected
