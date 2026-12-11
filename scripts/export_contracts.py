"""Run with the backend environment from the repository root."""
import json
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "backend"))
from app.imports.contracts import BillImportDraft  # noqa: E402
from app.main import app  # noqa: E402

destination = root / "contracts"
destination.mkdir(exist_ok=True)
for name, value in [("openapi.json", app.openapi()),
                    ("bill-import.schema.json", BillImportDraft.model_json_schema())]:
    (destination / name).write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
