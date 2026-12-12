# Decision log

| ID | Decision | Rationale / revisit trigger |
| --- | --- | --- |
| D01 | Due month is reporting month | Matches bill-oriented MVP; purchase-date analytics deferred |
| D02 | Spending and amount due are separate | Payments and carried balances can make them differ |
| D03 | Deterministic Itaú parser; no OCR/LLM | Sample has extractable text; revisit for unsupported sources |
| D04 | One FastAPI process, React client, SQLite | Local single-owner scope; revisit only with measured concurrency needs |
| D05 | Opaque cookie sessions | Easy revocation and same-origin deployment; no JWT infrastructure |
| D06 | Synthetic-only unauthed foundation | Prove integration without exposing real data; auth gates real ingestion |
| D07 | Generated API types, one contract owner | Reduce divergence between parallel workers |
| D08 | Six isolated implementation workers maximum | Bound coordination overhead; review between integration increments (raised from three in `5efb715`) |
| D09 | Revised bills require review | Avoid destroying manual edits or conflating legitimate duplicates |
| D10 | Real statements stay outside Git | Financial privacy; synthetic fixtures are independently specified |
| D11 | Owner may upload chosen PDFs; inbox optional | Uploads send bytes, never server paths, through the scan's validation; revisit if multi-user |
| D12 | Categories are merchant-wide, no per-row exceptions | Owner choice; conservative key (case, accents, whitespace) so rules never reach other merchants |

Working choices to revisit before relevant issue: host machine/private-network setup,
backup encryption/key recovery, revised-bill UX, and initial category taxonomy.
