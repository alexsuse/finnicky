"""Two-column reading-order extraction for Itaú PDF statements."""

from dataclasses import dataclass
from typing import Any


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
        text = " ".join(str(w["text"]).strip() for w in line_words if str(w["text"]).strip())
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
