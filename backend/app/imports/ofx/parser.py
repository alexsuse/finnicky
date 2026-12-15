"""Tolerant OFX 1.02 (SGML) and OFX 2.x (XML) bank-statement parser.

Pure: bytes in, a parsed statement with warnings out. Monetary values become integer
centavos via ``Decimal``; raw date text is kept. Warning messages never contain amounts,
memos or account numbers.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation


class OfxParseError(ValueError):
    """The bytes are not a readable OFX bank statement."""


@dataclass
class OfxWarning:
    code: str
    message: str

    def as_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "source_page": None}


@dataclass
class OfxTransaction:
    index: int  # 1-based position in the file
    trntype: str
    raw_posted: str
    posted_date: date | None
    amount_centavos: int | None
    fitid: str
    memo: str


@dataclass
class OfxStatement:
    currency: str | None
    bank_id: str | None
    account_id: str | None
    account_type: str | None
    raw_period_start: str | None
    raw_period_end: str | None
    period_start: date | None
    period_end: date | None
    ledger_balance_centavos: int | None
    raw_balance_as_of: str | None
    balance_as_of: date | None
    transactions: list[OfxTransaction] = field(default_factory=list)
    warnings: list[OfxWarning] = field(default_factory=list)


@dataclass
class _Node:
    name: str
    value: str | None = None  # leaf text; None for aggregates
    children: list[_Node] = field(default_factory=list)

    def find(self, name: str) -> _Node | None:
        for child in self.children:
            if child.name == name:
                return child
        return None

    def find_all(self, name: str) -> list[_Node]:
        """All descendants named ``name`` (not descending into matches)."""
        found: list[_Node] = []
        for child in self.children:
            if child.name == name:
                found.append(child)
            else:
                found.extend(child.find_all(name))
        return found

    def text(self, name: str) -> str | None:
        child = self.find(name)
        if child is None:
            return None
        value = (child.value or "").strip()
        return value or None


_TAG_RE = re.compile(r"<(/?)([A-Za-z0-9._]+)\s*>([^<]*)")
_PI_RE = re.compile(r"<\?.*?\?>", re.DOTALL)
_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_XML_ENCODING_RE = re.compile(rb"""<\?xml[^>]*encoding\s*=\s*["']([A-Za-z0-9._-]+)["']""")
_DATE_RE = re.compile(r"^\s*(\d{8})")
_AMOUNT_RE = re.compile(r"^([+-]?)(\d*)(?:[.,](\d*))?$")
_ENTITIES = {"&lt;": "<", "&gt;": ">", "&quot;": '"', "&apos;": "'", "&nbsp;": " "}

_CHARSETS = {
    "1252": "cp1252",
    "WINDOWS-1252": "cp1252",
    "CP1252": "cp1252",
    "8859-1": "latin-1",
    "ISO-8859-1": "latin-1",
    "LATIN1": "latin-1",
    "UTF-8": "utf-8",
    "UTF8": "utf-8",
}


def _decode(data: bytes, declared: str | None) -> str:
    candidates: list[str] = []
    if declared:
        codec = _CHARSETS.get(declared.strip().upper())
        if codec:
            candidates.append(codec)
    for fallback in ("utf-8", "cp1252", "latin-1"):
        if fallback not in candidates:
            candidates.append(fallback)
    for codec in candidates:
        try:
            return data.decode(codec)
        except UnicodeDecodeError:
            continue
    raise OfxParseError("Undecodable OFX content")  # pragma: no cover - latin-1 never fails


def _unescape(text: str) -> str:
    for entity, char in _ENTITIES.items():
        text = text.replace(entity, char)
    return text.replace("&amp;", "&")


def _split_header(data: bytes) -> tuple[dict[str, str], bytes, str | None]:
    """Return (SGML header fields, body bytes, declared charset)."""
    data = data.removeprefix(b"\xef\xbb\xbf")
    stripped = data.lstrip(b" \t\r\n")
    if stripped.startswith(b"<?xml"):
        match = _XML_ENCODING_RE.match(stripped)
        return {}, stripped, match.group(1).decode("ascii") if match else "UTF-8"
    start = stripped.find(b"<")
    if not stripped.startswith(b"OFXHEADER") or start < 0:
        raise OfxParseError("Missing OFX header")
    header: dict[str, str] = {}
    for line in stripped[:start].decode("ascii", errors="replace").splitlines():
        key, sep, value = line.partition(":")
        if sep:
            header[key.strip().upper()] = value.strip()
    charset = header.get("CHARSET")
    if charset is None or charset.upper() == "NONE":
        encoding = header.get("ENCODING", "")
        charset = "UTF-8" if encoding.upper() == "UTF-8" else None
    return header, stripped[start:], charset


def _build_tree(body: str) -> _Node:
    body = _COMMENT_RE.sub("", _PI_RE.sub("", body))
    root = _Node("#root")
    stack = [root]
    last_leaf: _Node | None = None
    for closing, raw_name, raw_text in _TAG_RE.findall(body):
        name = raw_name.upper()
        if closing:
            if last_leaf is not None and last_leaf.name == name:
                # XML-style close of a leaf element (or an SGML file that closes leaves).
                last_leaf = None
                continue
            last_leaf = None
            if any(node.name == name for node in stack[1:]):
                while stack[-1].name != name:
                    stack.pop()
                stack.pop()
            continue
        text = raw_text.strip()
        parent = stack[-1]
        if text:
            leaf = _Node(name, value=_unescape(text))
            parent.children.append(leaf)
            last_leaf = leaf
        else:
            node = _Node(name)
            parent.children.append(node)
            stack.append(node)
            last_leaf = None
    return root


def parse_ofx_date(raw: str | None) -> date | None:
    """Parse the date from the first 8 digits of an OFX datetime; ignore time and zone."""
    if not raw:
        return None
    match = _DATE_RE.match(raw)
    if not match:
        return None
    try:
        return datetime.strptime(match.group(1), "%Y%m%d").date()
    except ValueError:
        return None


def parse_ofx_amount(raw: str | None) -> tuple[int | None, bool]:
    """Return (integer centavos or None if malformed, precision_lost)."""
    if raw is None:
        return None, False
    text = raw.strip().replace(" ", "")
    match = _AMOUNT_RE.match(text)
    if not match:
        return None, False
    sign, whole, frac = match.groups()
    frac = frac or ""
    if not whole and not frac:
        return None, False
    try:
        value = Decimal(f"{whole or '0'}.{frac or '0'}") * 100
    except InvalidOperation:
        return None, False
    integral = value.to_integral_value()
    centavos = int(integral)
    if sign == "-":
        centavos = -centavos
    return centavos, value != integral


def _row_warning(code: str, index: int, what: str) -> OfxWarning:
    return OfxWarning(code, f"Transaction {index}: {what}")


def parse_ofx_bytes(data: bytes) -> OfxStatement:
    """Parse one OFX bank statement. Raises OfxParseError if the file is unreadable."""
    _header, body_bytes, charset = _split_header(data)
    tree = _build_tree(_decode(body_bytes, charset))
    statements = tree.find_all("STMTRS")
    if not statements:
        raise OfxParseError("No bank statement in OFX file")
    stmt = statements[0]
    warnings: list[OfxWarning] = []
    if len(statements) > 1:
        warnings.append(OfxWarning(
            "multiple_statements",
            "The file has more than one bank statement; only one is supported",
        ))

    currency = stmt.text("CURDEF")
    if currency is None:
        warnings.append(OfxWarning("missing_currency", "The statement currency is missing"))
    elif currency.upper() != "BRL":
        warnings.append(OfxWarning("unsupported_currency", "Only BRL statements are supported"))

    acct = stmt.find("BANKACCTFROM") or _Node("BANKACCTFROM")
    bank_id = acct.text("BANKID")
    account_id = acct.text("ACCTID")
    account_type = acct.text("ACCTTYPE")
    for tag, value in (("BANKID", bank_id), ("ACCTID", account_id)):
        if value is None:
            warnings.append(OfxWarning("missing_field", f"Required field {tag} is missing"))
    if account_type is None or account_type.upper() != "CHECKING":
        warnings.append(OfxWarning(
            "unsupported_account_type", "Only checking-account statements are supported"
        ))

    tranlist = stmt.find("BANKTRANLIST") or _Node("BANKTRANLIST")
    raw_start = tranlist.text("DTSTART")
    raw_end = tranlist.text("DTEND")
    period_start = parse_ofx_date(raw_start)
    period_end = parse_ofx_date(raw_end)
    for tag, raw, parsed in (("DTSTART", raw_start, period_start), ("DTEND", raw_end, period_end)):
        if raw is None:
            warnings.append(OfxWarning("missing_field", f"Required field {tag} is missing"))
        elif parsed is None:
            warnings.append(OfxWarning("malformed_date", f"Field {tag} is not a valid date"))

    ledger = stmt.find("LEDGERBAL")
    ledger_centavos: int | None = None
    raw_as_of: str | None = None
    as_of: date | None = None
    if ledger is not None:
        raw_balance = ledger.text("BALAMT")
        if raw_balance is not None:
            ledger_centavos, lost = parse_ofx_amount(raw_balance)
            if ledger_centavos is None:
                warnings.append(OfxWarning("malformed_amount", "The ledger balance is malformed"))
            elif lost:
                warnings.append(OfxWarning(
                    "amount_precision", "The ledger balance has more than two decimal places"
                ))
        raw_as_of = ledger.text("DTASOF")
        as_of = parse_ofx_date(raw_as_of)
        if raw_as_of is not None and as_of is None:
            warnings.append(OfxWarning("malformed_date", "Field DTASOF is not a valid date"))

    transactions: list[OfxTransaction] = []
    seen_fitids: set[str] = set()
    for index, node in enumerate(tranlist.find_all("STMTTRN"), start=1):
        raw_posted = node.text("DTPOSTED") or ""
        posted = parse_ofx_date(raw_posted)
        if posted is None:
            warnings.append(
                _row_warning("malformed_date", index, "posting date is missing or invalid")
            )
        amount, lost = parse_ofx_amount(node.text("TRNAMT"))
        if amount is None:
            warnings.append(_row_warning("malformed_amount", index, "amount is missing or invalid"))
        elif lost:
            warnings.append(
                _row_warning("amount_precision", index, "amount has more than two decimal places")
            )
        fitid = node.text("FITID") or ""
        if not fitid:
            warnings.append(_row_warning("missing_fitid", index, "FITID is missing"))
        elif fitid in seen_fitids:
            warnings.append(_row_warning("duplicate_fitid", index, "FITID repeats in this file"))
        seen_fitids.add(fitid)
        memo = node.text("MEMO") or node.text("NAME") or ""
        transactions.append(
            OfxTransaction(
                index=index,
                trntype=(node.text("TRNTYPE") or "OTHER").upper(),
                raw_posted=raw_posted,
                posted_date=posted,
                amount_centavos=amount,
                fitid=fitid,
                memo=memo,
            )
        )

    return OfxStatement(
        currency=currency,
        bank_id=bank_id,
        account_id=account_id,
        account_type=account_type,
        raw_period_start=raw_start,
        raw_period_end=raw_end,
        period_start=period_start,
        period_end=period_end,
        ledger_balance_centavos=ledger_centavos,
        raw_balance_as_of=raw_as_of,
        balance_as_of=as_of,
        transactions=transactions,
        warnings=warnings,
    )
