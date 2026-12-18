"""Native CPython reference: parse the synthetic layout PDF and print the draft as JSON.

Run from the repository root with the backend environment:
    python spikes/browser-local/reference.py
It writes spikes/browser-local/build/reference.json.
Synthetic fixture only.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.imports.adapters.itau import parse_itau_pdf_bytes  # noqa: E402

pdf = ROOT / "backend/tests/fixtures/synthetic/layout-exercise.pdf"
draft = parse_itau_pdf_bytes(pdf.read_bytes(), source_key="layout-exercise.pdf")
out = Path(__file__).resolve().parent / "build" / "reference.json"
out.parent.mkdir(exist_ok=True)
out.write_text(draft.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="\n")
print(f"wrote {out} ({len(draft.transactions)} transactions)")
