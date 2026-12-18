"""Synthetic PDF tests for the Itaú layout parser."""

import io
from datetime import date
from pathlib import Path

import pytest
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas

from app.imports.adapters.itau import parse_itau_pdf, parse_itau_pdf_bytes

FIXTURE_PDF = Path(__file__).parent / "fixtures" / "synthetic" / "layout-exercise.pdf"


def _build_synthetic_pdf(pages: list[list[tuple[int, int, list[str]]]]) -> bytes:
    buf = io.BytesIO()
    pdf = Canvas(buf, pagesize=A4, invariant=1)
    for page_blocks in pages:
        for x, y, lines in page_blocks:
            text = pdf.beginText(x, y)
            text.setFont("Helvetica", 9)
            text.setLeading(16)
            for line in lines:
                text.textLine(line)
            pdf.drawText(text)
        pdf.showPage()
    pdf.save()
    return buf.getvalue()


def test_parse_layout_exercise_pdf() -> None:
    draft = parse_itau_pdf(FIXTURE_PDF)

    assert draft.source == "itau"
    assert draft.source_key == "layout-exercise.pdf"
    assert draft.due_date == date(2026, 12, 5)
    assert draft.previous_balance_centavos == 10000
    assert draft.payments_centavos == 8000
    assert draft.amount_due_centavos == 43200
    assert draft.warnings == []

    assert len(draft.cards) == 2
    ana, bruno = draft.cards
    assert ana.last4 == "1001"
    assert ana.printed_holder == "Ana Exemplo"
    assert ana.domestic_subtotal_centavos == 20000
    assert bruno.last4 == "2002"
    assert bruno.printed_holder == "Bruno Exemplo"

    assert len(draft.transactions) == 8
    assert sum(t.amount_centavos for t in draft.transactions) == 41200

    # Cross-page card context for Ana (1001)
    ana_txs = [t for t in draft.transactions if t.card_source_key == ana.source_key]
    assert len(ana_txs) == 5
    assert sum(t.amount_centavos for t in ana_txs) == 20000
    assert any(
        t.kind == "refund" and t.amount_centavos == -2000 and t.source_page == 2
        for t in ana_txs
    )

    # Legitimate duplicate installment rows preserved with raw_date and no invented year
    installments = [t for t in ana_txs if t.installment_current == 2 and t.installment_total == 3]
    assert len(installments) == 2
    assert all(t.raw_date == "01/10" and t.purchase_date is None for t in installments)

    # International transaction + IOF for Bruno (2002)
    bruno_txs = [t for t in draft.transactions if t.card_source_key == bruno.source_key]
    assert len(bruno_txs) == 2
    intl_tx = bruno_txs[0]
    assert intl_tx.amount_centavos == 20000
    assert intl_tx.original_currency == "USD"
    assert intl_tx.original_amount_text == "40,00"
    assert intl_tx.conversion_rate_text == "R$ 5,00"
    assert bruno_txs[1].kind == "iof"
    assert bruno_txs[1].amount_centavos == 700

    # Unassigned account fee
    unassigned = [t for t in draft.transactions if t.card_source_key is None]
    assert len(unassigned) == 1
    assert unassigned[0].kind == "fee"
    assert unassigned[0].amount_centavos == 500


def test_unsupported_row_and_reconciliation_warnings() -> None:
    pdf_bytes = _build_synthetic_pdf(
        [
            [
                (
                    35,
                    800,
                    [
                        "SYNTHETIC TEST DATA - EDGE CASE",
                        "Vencimento: 10/01/2027",
                        "Total da fatura: 150,00",
                    ],
                ),
                (
                    35,
                    680,
                    [
                        "Carla Teste (final 3003)",
                        "05/12 Compra Valida 100,00",
                        "06/12 Linha Sem Valor Reconhecivel",
                    ],
                ),
            ]
        ]
    )

    draft = parse_itau_pdf_bytes(pdf_bytes, source_key="edge-case.pdf")

    assert len(draft.transactions) == 1
    assert draft.transactions[0].amount_centavos == 10000
    codes = {w.code for w in draft.warnings}
    assert "unsupported_row" in codes
    assert "reconciliation_mismatch" in codes


def test_alternate_compact_summary() -> None:
    pdf = _build_synthetic_pdf(
        [
            [
                (35, 800, ["SYNTHETIC TEST DATA", "Vencimento:10/01/2027"]),
                (315, 800, [
                    "Totaldafaturaanterior 50,00",
                    "Pagamentoefetuado 05/01/2027 -40,00",
                    "lLancamentosatuais 110,00",
                    "=Totaldestafatura 120,00",
                ]),
                (35, 650, ["Parcelamentodefatura"]),
            ],
            [
                (120, 760, [
                    "Lancamentos:Comprasesaques",
                    "Carla Teste(final3003)",
                    "05/12 Compra Sintetica",
                    "06/12 Estorno Nacional",
                    "Lancamentosnocartao(final3003)",
                ]),
                (320, 728, ["100,00", "- 5,00", "95,00"]),
                (370, 760, [
                    "Lancamentosinternacionais",
                    "Carla Teste(final3003)",
                    "06/12 Compra Internacional",
                    "07/12 Estorno Internacional",
                ]),
                (540, 728, ["20,00", "- 10,00"]),
            ],
            [
                (120, 760, [
                    "Lancamentosinternacionais",
                    "RepassedeIOFemR$ 5,00",
                    "Comprasparceladas-Proximasfaturas",
                    "Carla Teste(final3003)",
                    "07/12 Parcela Futura 2/3 50,00",
                ]),
            ],
        ]
    )
    draft = parse_itau_pdf_bytes(pdf, source_key="synthetic-compact.pdf")
    assert draft.previous_balance_centavos == 5000
    assert draft.payments_centavos == 4000
    assert draft.amount_due_centavos == 12000
    assert [row.amount_centavos for row in draft.transactions] == [10000, -500, 2000, -1000, 500]
    assert [row.kind for row in draft.transactions] == [
        "purchase", "refund", "purchase", "refund", "iof",
    ]
    assert len(draft.cards) == 1
    assert draft.cards[0].domestic_subtotal_centavos == 9500
    assert draft.transactions[-1].kind == "iof"
    assert draft.transactions[-1].card_source_key == draft.cards[0].source_key
    assert draft.transactions[-1].raw_date == ""
    assert draft.warnings == []


@pytest.mark.parametrize(("subtotal", "warning_count"), [("100,00", 0), ("90,00", 1)])
def test_reconcile_only_domestic_card_rows(subtotal: str, warning_count: int) -> None:
    pdf_bytes = _build_synthetic_pdf(
        [[(35, 800, [
            "SYNTHETIC TEST DATA - CARD SUBTOTAL",
            "Vencimento: 10/01/2027",
            "Total da fatura: 125,00",
            "Carla Teste (final 3003)",
            "05/12 Compra Nacional 100,00",
            f"Lancamentos no cartao (final 3003): {subtotal}",
            "Lancamentos internacionais",
            "06/12 Compra Internacional 25,00",
            "Compras parceladas - proximas faturas",
            "Carla Teste (final 3003)",
            "07/12 Parcela Futura 2/3 50,00",
        ])]]
    )

    draft = parse_itau_pdf_bytes(pdf_bytes, source_key="synthetic-card-subtotal.pdf")

    assert [row.amount_centavos for row in draft.transactions] == [10000, 2500]
    assert [warning.code for warning in draft.warnings] == [
        "reconciliation_mismatch"
    ] * warning_count


def test_signs_merchant_dashes_and_iof_words() -> None:
    pdf_bytes = _build_synthetic_pdf(
        [[(35, 800, [
            "SYNTHETIC TEST DATA - SIGNS",
            "Vencimento: 10/01/2027",
            "Total da fatura: 17,00",
            "Carla Teste (final 3003)",
            # A dash in the merchant name, then a wide gap before the amount: not a sign.
            "05/12 Loja Sintetica -          12,00",
            # A minus printed one space before the amount: a refund.
            "06/12 Estorno Sintetico - 2,00",
            "07/12 BIOFARMA SINTETICA 10,00",
            "Lancamentos internacionais",
            "08/12 BIOFARMA SINTETICA - 3,00",
            "Valor original: - 0,60 USD",
            "Dolar de conversao: 5,00",
        ])]]
    )

    draft = parse_itau_pdf_bytes(pdf_bytes, source_key="synthetic-signs.pdf")

    rows = [(t.description, t.amount_centavos, t.kind) for t in draft.transactions]
    assert rows == [
        ("Loja Sintetica -", 1200, "purchase"),
        ("Estorno Sintetico", -200, "refund"),
        ("BIOFARMA SINTETICA", 1000, "purchase"),
        ("BIOFARMA SINTETICA", -300, "refund"),
    ]
    international = draft.transactions[-1]
    assert international.original_amount_text == "-0,60"
    assert international.original_currency == "USD"
    assert international.conversion_rate_text == "5,00"
    assert draft.warnings == []


def test_unlabelled_original_amount_lines_and_iof_reversal() -> None:
    pdf_bytes = _build_synthetic_pdf(
        [[(35, 800, [
            "SYNTHETIC TEST DATA - INTERNATIONAL",
            "Vencimento: 10/01/2027",
            "Total da fatura: 54,00",
            "Carla Teste (final 3003)",
            "Lancamentos internacionais",
            "DATA ESTABELECIMENTO US$ R$",
            "08/12 LOJA SINTETICA 60,00",
            "CIDADE SINTETICA 10,00 EUR 11,00",
            "Dolar de conversao R$ 5,45",
            "09/12 ESTORNO SINTETICO DE IOF -6,00",
            "1,10 -1,10",
            "DolardeconversaoR$5,45",
        ])]]
    )

    draft = parse_itau_pdf_bytes(pdf_bytes, source_key="synthetic-international.pdf")

    purchase, reversal = draft.transactions
    assert (purchase.original_amount_text, purchase.original_currency) == ("10,00", "EUR")
    assert purchase.conversion_rate_text == "R$ 5,45"
    assert (reversal.kind, reversal.amount_centavos) == ("refund", -600)
    assert reversal.original_amount_text is None
    assert reversal.conversion_rate_text == "R$5,45"
    assert draft.warnings == []


def _synthetic_image_only_pdf() -> bytes:
    """SYNTHETIC: two pages of drawn shapes and no text, like a scan or image print."""
    buffer = io.BytesIO()
    pdf = Canvas(buffer, pagesize=A4)
    for _ in range(2):
        pdf.rect(72, 600, 300, 120, fill=1)
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def test_pdf_without_text_layer_is_reported_as_such() -> None:
    from app.imports.adapters.itau.parser import NoTextLayerError

    with pytest.raises(NoTextLayerError):
        parse_itau_pdf_bytes(_synthetic_image_only_pdf(), source_key="synthetic-image.pdf")
