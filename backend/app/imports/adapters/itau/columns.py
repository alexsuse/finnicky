"""Two-column reading-order extraction for Itaú PDF statements."""

import re
from dataclasses import dataclass
from typing import Any

_SIGN_WORDS = frozenset("-−–")
_AMOUNT_WORD_RE = re.compile(r"^\d[\d.]*,\d{2}$")


def _join_words(line_words: list[dict[str, Any]]) -> str:
    """Join words with spaces, attaching a minus sign printed right next to an amount.

    A sign separated from its amount by at most about one space is part of the
    number ("- 5,00" -> "-5,00"). A dash followed by a wider gap stays text.
    """
    parts: list[str] = []
    attach_next = False
    for index, word in enumerate(line_words):
        text = str(word["text"]).strip()
        if not text:
            continue
        if attach_next:
            parts[-1] += text
            attach_next = False
            continue
        parts.append(text)
        if text in _SIGN_WORDS and index + 1 < len(line_words):
            nxt = line_words[index + 1]
            gap = float(nxt["x0"]) - float(word["x1"])
            height = float(word["bottom"]) - float(word["top"])
            if _AMOUNT_WORD_RE.match(str(nxt["text"]).strip()) and gap <= 0.5 * height:
                attach_next = True
    return " ".join(parts)


@dataclass(frozen=True)
class PageLine:
    page_number: int
    column: int
    top: float
    text: str


def _group_words_into_lines(
    words: list[dict[str, Any]],
    *,
    page_number: int,
    column: int,
    y_tolerance: float = 3.0,
) -> list[PageLine]:
    if not words:
        return []
    sorted_words = sorted(words, key=lambda w: (float(w["top"]), float(w["x0"])))
    lines: list[list[dict[str, Any]]] = []
    current_line: list[dict[str, Any]] = [sorted_words[0]]
    current_top = float(sorted_words[0]["top"])

    for word in sorted_words[1:]:
        top = float(word["top"])
        if abs(top - current_top) <= y_tolerance:
            current_line.append(word)
        else:
            lines.append(current_line)
            current_line = [word]
            current_top = top
    lines.append(current_line)

    result: list[PageLine] = []
    for line_words in lines:
        line_words.sort(key=lambda w: float(w["x0"]))
        text = _join_words(line_words)
        if text:
            result.append(
                PageLine(
                    page_number=page_number,
                    column=column,
                    top=float(line_words[0]["top"]),
                    text=text,
                )
            )
    return result


def extract_reading_order_lines(
    page: Any, page_number: int, *, split_fraction: float = 0.5
) -> list[PageLine]:
    """Extract lines from a pdfplumber page in two-column reading order."""
    words = page.extract_words(keep_blank_chars=False, use_text_flow=False) or []
    if not words:
        return []

    split_x = float(page.width) * split_fraction
    left_words = [w for w in words if float(w["x0"]) < split_x]
    right_words = [w for w in words if float(w["x0"]) >= split_x]

    left_lines = _group_words_into_lines(left_words, page_number=page_number, column=0)
    right_lines = _group_words_into_lines(right_words, page_number=page_number, column=1)
    return left_lines + right_lines
