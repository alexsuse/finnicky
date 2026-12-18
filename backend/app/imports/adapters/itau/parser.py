"""Deterministic Itaú PDF statement parser producing BillImportDraft."""

from __future__ import annotations

import hashlib
import io
import re
import unicodedata
from datetime import date, datetime
from pathlib import Path

import pdfplumber

from app.imports.adapters.itau.columns import PageLine, extract_reading_order_lines
from app.imports.contracts import (
    BillImportDraft,
    DraftCard,
    DraftTransaction,
    DraftWarning,
)


class NoTextLayerError(ValueError):
    """The PDF has no extractable text: a scan or an image print. OCR is not supported."""


_DUE_DATE_RE = re.compile(r"vencimento\s*:\s*(\d{2}/\d{2}/\d{4})", re.IGNORECASE)
_PREV_BALANCE_RE = re.compile(r"saldo\s+anterior\s*:\s*(-?\d[\d.]*,\d{2})", re.IGNORECASE)
_PAYMENTS_RE = re.compile(r"pagamentos?\s*:\s*(-?\d[\d.]*,\d{2})", re.IGNORECASE)
_AMOUNT_DUE_RE = re.compile(r"total\s+da\s+fatura\s*:\s*(-?\d[\d.]*,\d{2})", re.IGNORECASE)
_CURRENT_TOTAL_RE = re.compile(
    r"total\s+lancamentos\s+atuais\s*:\s*(-?\d[\d.]*,\d{2})", re.IGNORECASE
)
_COMPACT_AMOUNT_RE = re.compile(r"([-−–]?\d[\d.]*,\d{2})$")
_COMPACT_SUMMARY_LABELS = (
    "totaldafaturaanterior",
    "pagamentoefetuado",
    "lancamentosatuais",
    "totaldestafatura",
)

_CARD_HEADER_RE = re.compile(r"^(.+?)\s*\(\s*final\s*(\d{4})\s*\)$", re.IGNORECASE)
_CARD_SUBTOTAL_RE = re.compile(
    r"lancamentos\s*no\s*cartao\s*\(\s*final\s*(\d{4})\s*\)\s*:?\s*([-−–]?\d[\d.]*,\d{2})",
    re.IGNORECASE,
)

_ORIG_AMOUNT_RE = re.compile(
    r"valor\s+original\s*:\s*([-−–]?\d[\d.]*,\d{2})\s+([A-Z]{3})", re.IGNORECASE
)
# Itaú prints the original amount under an international row as
# "<place> <amount> <CUR> <US$ amount>", without a label.
_ORIG_AMOUNT_LINE_RE = re.compile(
    r"^(?:.*?\s)?(?P<amount>[-−–]?\d[\d.]*,\d{2})\s+(?P<currency>[A-Za-z]{3})"
    r"(?:\s+[-−–]?\d[\d.]*,\d{2})?$"
)
# Matched against normalized text; the printed value is then taken from the raw line.
_CONV_RATE_RE = re.compile(r"^dolar\s*de\s*conversao\s*:?\s*(?:r\s*\$\s*)?\d")
_CONV_RATE_VALUE_RE = re.compile(r"(?:R\s*\$\s*)?\d[\d.]*(?:,\d+)?", re.IGNORECASE)
_IOF_WORD_RE = re.compile(r"\biof\b")
_IOF_RE = re.compile(
    r"^(?:repasse\s*de\s*iof|iof)\s*(?P<reais>em\s*r\$)?\s*:?\s*"
    r"(?P<amount>[-−–]?\d[\d.]*,\d{2})$",
    re.IGNORECASE,
)

_TX_ROW_RE = re.compile(
    r"^(\d{2}/\d{2}(?:/\d{4})?)\s+(.+?)\s+([-−–]?\d[\d.]*,\d{2})$"
)
_INSTALLMENT_SUFFIX_RE = re.compile(r"^(.+?)\s+(\d{2})/(\d{2})$")

_EXCLUDED_SECTION_MARKERS = (
    "comprasparceladas-proximasfaturas",
    "simulacaodefinanciamento",
    "parcelamentodefatura",
)

_CONTINUATION_MARKERS = (
    "lancamentos:continuacao",
    "lancamentos:comprasesaques",
    "lancamentosinternacionais",
)


def _normalize(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    ascii_text = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return " ".join(ascii_text.lower().split())


def _parse_brl_centavos(value_text: str) -> int:
    cleaned = "".join(value_text.split()).translate(str.maketrans("−–", "--"))
    cleaned = cleaned.replace(".", "").replace(",", "")
    return int(cleaned)


def _compact_summary(lines: list[PageLine]) -> dict[str, int]:
    """Read the alternate Itaú summary only when all four known labels appear together."""
    for column in (0, 1):
        amounts: dict[str, int] = {}
        for line in lines:
            if line.page_number != 1 or line.column != column:
                continue
            compact = _normalize(line.text).replace(" ", "").lstrip("+=•")
            if compact.startswith("llancamentosatuais"):
                compact = compact[1:]
            label = next((key for key in _COMPACT_SUMMARY_LABELS if compact.startswith(key)), None)
            amount = _COMPACT_AMOUNT_RE.search(compact)
            if label is not None and amount is not None:
                amounts[label] = _parse_brl_centavos(amount[1])
        if set(amounts) == set(_COMPACT_SUMMARY_LABELS):
            return amounts
    return {}


def _parse_optional_full_date(raw_date: str) -> date | None:
    if len(raw_date) == 10:
        return datetime.strptime(raw_date, "%d/%m/%Y").date()
    return None


def _classify_kind(description: str, amount_centavos: int) -> str:
    if amount_centavos < 0:
        return "refund"
    norm = _normalize(description)
    if _IOF_WORD_RE.search(norm):
        return "iof"
    if any(kw in norm for kw in ("tarifa", "anuidade", "juros", "multa", "encargo")):
        return "fee"
    return "purchase"


def _is_account_level_fee(description: str) -> bool:
    norm = _normalize(description)
    return "tarifa da conta" in norm or "anuidade" in norm


def parse_itau_pdf_bytes(
    data: bytes,
    *,
    source_key: str,
    account_source_key: str = "itau",
) -> BillImportDraft:
    """Parse Itaú PDF bytes into a validated BillImportDraft."""
    content_sha256 = hashlib.sha256(data).hexdigest()
    lines: list[PageLine] = []
    compact_summary: dict[str, int] = {}
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for idx, page in enumerate(pdf.pages, start=1):
            # In the compact-summary layout, the later pages have a wide left margin.
            split_fraction = 0.60 if compact_summary else 0.5
            page_lines = extract_reading_order_lines(page, idx, split_fraction=split_fraction)
            if idx == 1:
                compact_summary = _compact_summary(page_lines)
            lines.extend(page_lines)
        if not any(page.chars for page in pdf.pages):
            raise NoTextLayerError("PDF has no text layer")

    due_date: date | None = None
    amount_due_centavos: int | None = None
    previous_balance_centavos = 0
    payments_centavos = 0
    reported_current_total_centavos: int | None = None
    if compact_summary:
        previous_balance_centavos = compact_summary["totaldafaturaanterior"]
        payments_centavos = abs(compact_summary["pagamentoefetuado"])
        reported_current_total_centavos = compact_summary["lancamentosatuais"]
        amount_due_centavos = compact_summary["totaldestafatura"]

    cards: list[DraftCard] = []
    card_index_by_identity: dict[tuple[str, str], int] = {}
    domestic_spending: dict[str, int] = {}
    subtotal_pages: dict[str, int] = {}
    current_card_key: str | None = None
    in_excluded_section = False
    in_international_section = False

    transactions: list[DraftTransaction] = []
    warnings: list[DraftWarning] = []
    last_intl_tx_index: int | None = None

    for row_idx, line in enumerate(lines):
        raw = line.text.strip()
        norm = _normalize(raw)
        compact = norm.replace(" ", "")

        if any(marker in compact for marker in _EXCLUDED_SECTION_MARKERS):
            in_excluded_section = True
            in_international_section = False
            continue

        if any(marker in compact for marker in _CONTINUATION_MARKERS):
            continues_internationally = "internacionais" in compact
            if not (in_international_section and continues_internationally):
                last_intl_tx_index = None
            in_excluded_section = False
            in_international_section = continues_internationally
            continue

        if in_excluded_section:
            continue

        if m := _DUE_DATE_RE.search(norm):
            due_date = datetime.strptime(m.group(1), "%d/%m/%Y").date()
        if m := _PREV_BALANCE_RE.search(norm):
            previous_balance_centavos = _parse_brl_centavos(m.group(1))
        if m := _PAYMENTS_RE.search(norm):
            payments_centavos = abs(_parse_brl_centavos(m.group(1)))
        if m := _AMOUNT_DUE_RE.search(norm):
            amount_due_centavos = _parse_brl_centavos(m.group(1))
        if m := _CURRENT_TOTAL_RE.search(norm):
            reported_current_total_centavos = _parse_brl_centavos(m.group(1))

        if m := _CARD_HEADER_RE.match(raw):
            holder = m.group(1).strip()
            last4 = m.group(2)
            identity = (last4, _normalize(holder))
            if identity not in card_index_by_identity:
                card_key = f"card-{last4}-{len(cards) + 1}"
                cards.append(
                    DraftCard(
                        source_key=card_key,
                        last4=last4,
                        printed_holder=holder,
                    )
                )
                card_index_by_identity[identity] = len(cards) - 1
            current_card_key = cards[card_index_by_identity[identity]].source_key
            last_intl_tx_index = None
            continue

        if m := _CARD_SUBTOTAL_RE.search(norm):
            card = next((card for card in cards if card.source_key == current_card_key), None)
            if card is None or card.last4 != m.group(1):
                warnings.append(
                    DraftWarning(
                        code="unmatched_card_subtotal",
                        message="Printed domestic subtotal has no matching card context",
                        source_page=line.page_number,
                    )
                )
            else:
                subtotal = _parse_brl_centavos(m.group(2))
                if (
                    card.domestic_subtotal_centavos is not None
                    and card.domestic_subtotal_centavos != subtotal
                ):
                    warnings.append(
                        DraftWarning(
                            code="reconciliation_mismatch",
                            message="Conflicting printed domestic card subtotals",
                            source_page=line.page_number,
                        )
                    )
                card.domestic_subtotal_centavos = subtotal
                subtotal_pages[card.source_key] = line.page_number
            continue

        if in_international_section:
            if m := _IOF_RE.search(norm):
                iof_amount = _parse_brl_centavos(m["amount"])
                parent_tx = (
                    transactions[last_intl_tx_index]
                    if last_intl_tx_index is not None and not m["reais"]
                    else None
                )
                if current_card_key is None:
                    warnings.append(
                        DraftWarning(
                            code="unmatched_international_iof",
                            message="Printed IOF has no matching international card context",
                            source_page=line.page_number,
                        )
                    )
                transactions.append(
                    DraftTransaction(
                        source_row_key=f"p{line.page_number}-c{line.column}-r{row_idx}-iof",
                        card_source_key=current_card_key,
                        raw_date=parent_tx.raw_date if parent_tx else "",
                        purchase_date=parent_tx.purchase_date if parent_tx else None,
                        description="Repasse de IOF",
                        amount_centavos=iof_amount,
                        kind="refund" if iof_amount < 0 else "iof",
                        source_page=line.page_number,
                    )
                )
                continue
            if last_intl_tx_index is not None:
                parent = transactions[last_intl_tx_index]
                if m := _ORIG_AMOUNT_RE.search(raw):
                    parent.original_amount_text = m.group(1)
                    parent.original_currency = m.group(2).upper()
                    continue
                if (
                    parent.original_amount_text is None
                    and not _TX_ROW_RE.match(raw)
                    and (m := _ORIG_AMOUNT_LINE_RE.match(raw))
                ):
                    parent.original_amount_text = m["amount"]
                    parent.original_currency = m["currency"].upper()
                    continue
                if _CONV_RATE_RE.search(norm):
                    after_label = raw.split(":", 1)[1] if ":" in raw else raw
                    if value := _CONV_RATE_VALUE_RE.search(after_label):
                        transactions[last_intl_tx_index].conversion_rate_text = (
                            after_label[value.start() :].strip()
                        )
                        continue
                    warnings.append(
                        DraftWarning(
                            code="unparsed_conversion_rate",
                            message="A printed conversion rate could not be read",
                            source_page=line.page_number,
                        )
                    )
                    continue

        if m := _TX_ROW_RE.match(raw):
            raw_date = m.group(1)
            desc = m.group(2).strip()
            amount_centavos = _parse_brl_centavos(m.group(3))

            inst_current: int | None = None
            inst_total: int | None = None
            if inst_m := _INSTALLMENT_SUFFIX_RE.match(desc):
                desc = inst_m.group(1).strip()
                inst_current = int(inst_m.group(2))
                inst_total = int(inst_m.group(3))

            kind = _classify_kind(desc, amount_centavos)
            card_key = None if _is_account_level_fee(desc) else current_card_key

            tx = DraftTransaction(
                source_row_key=f"p{line.page_number}-c{line.column}-r{row_idx}",
                card_source_key=card_key,
                raw_date=raw_date,
                purchase_date=_parse_optional_full_date(raw_date),
                description=desc,
                amount_centavos=amount_centavos,
                kind=kind,
                installment_current=inst_current,
                installment_total=inst_total,
                source_page=line.page_number,
            )
            transactions.append(tx)
            if card_key is not None and not in_international_section:
                domestic_spending[card_key] = domestic_spending.get(card_key, 0) + amount_centavos
            # Purchases and refunds, including IOF reversals, carry their own printed
            # original amount and conversion rate lines.
            if in_international_section and kind in {"purchase", "refund"}:
                last_intl_tx_index = len(transactions) - 1
            else:
                last_intl_tx_index = None
            continue

        if re.match(r"^\d{2}/\d{2}\b", raw):
            warnings.append(
                DraftWarning(
                    code="unsupported_row",
                    message="A dated row could not be parsed; compare with the original PDF",
                    source_page=line.page_number,
                )
            )

    if due_date is None:
        raise ValueError("Missing statement due date")
    if amount_due_centavos is None:
        raise ValueError("Missing statement amount due")

    for card in cards:
        reported = card.domestic_subtotal_centavos
        extracted = domestic_spending.get(card.source_key, 0)
        if reported is not None and extracted != reported:
            warnings.append(
                DraftWarning(
                    code="reconciliation_mismatch",
                    message=(
                        f"Extracted domestic card spending ({extracted}) differs from "
                        f"printed subtotal ({reported})"
                    ),
                    source_page=subtotal_pages[card.source_key],
                )
            )

    spending_total = sum(t.amount_centavos for t in transactions)
    if (
        reported_current_total_centavos is not None
        and spending_total != reported_current_total_centavos
    ):
        warnings.append(
            DraftWarning(
                code="reconciliation_mismatch",
                message=(
                    f"Extracted spending ({spending_total}) differs from reported "
                    f"current total ({reported_current_total_centavos})"
                ),
            )
        )

    expected_due = previous_balance_centavos - payments_centavos + spending_total
    if expected_due != amount_due_centavos:
        warnings.append(
            DraftWarning(
                code="reconciliation_mismatch",
                message=(
                    f"Computed amount due ({expected_due}) differs from reported "
                    f"amount due ({amount_due_centavos})"
                ),
            )
        )

    return BillImportDraft(
        source="itau",
        source_key=source_key,
        content_sha256=content_sha256,
        account_source_key=account_source_key,
        due_date=due_date,
        amount_due_centavos=amount_due_centavos,
        previous_balance_centavos=previous_balance_centavos,
        payments_centavos=payments_centavos,
        cards=cards,
        transactions=transactions,
        warnings=warnings,
    )


def parse_itau_pdf(
    pdf_path: Path | str,
    *,
    source_key: str | None = None,
    account_source_key: str = "itau",
) -> BillImportDraft:
    """Read an Itaú PDF file from disk and parse it into a BillImportDraft."""
    path = Path(pdf_path)
    return parse_itau_pdf_bytes(
        path.read_bytes(),
        source_key=source_key or path.name,
        account_source_key=account_source_key,
    )
