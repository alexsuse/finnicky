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
| D13 | Checking accounts via Itaú OFX; bank rows report by posting date | Structured export with FITIDs; card bills keep the due month |
| D14 | Card-bill payments and transfers are neither spending nor income | Card purchases already count via the bill; avoid double counting |
| D15 | Card payment linked only on a unique exact amount within 5 days of due date | Memo text does not name the bill; ambiguity goes to review |
| D16 | Bank treatment (expense, income, transfer) is merchant-wide like categories | Same rule model as D12; PIX memos with distinct names stay separate |
| D17 | Investment movements default to transfer (APLIC, APLICACAO, RESGATE, REND, RENDIMENTO, CDB, LCI, LCA, POUPANCA as whole words) | Own money moving to and from investments; owner rules still win; card payments win over both |
| D18 | Similar merchants are proposed, never merged: variants (spacing, "-CT" cuts, processor prefixes, refunds, dates and terminal numbers in bank memos) are compared pairwise; exact or contained variants start ticked, fuzzy ones need a tick; PIX recipients match only on the identical printed name | The merchant key stays conservative (D12) and nothing reaches another merchant without the owner seeing it |
| D19 | Bank rows are deduplicated by content, not FITID: (account, posting date, signed amount, memo ignoring case/accents/spacing), as counted occurrences; FITID kept as provenance and no longer unique; a FITID reused for another row is not a review reason | The owner's Itaú OFX numbers FITIDs as YYYYMMDD + per-day sequence in file order, so a partial-day or reordered export shifts them and would duplicate rows or block the file |
| D20 | Approved by the owner 2026-12-17. Real statements may enter the repository only as one encrypted file, `backend/tests/fixtures/private/bundle.fpf` (AES-256-GCM, random 32-byte key kept outside the repo at `~/.finnicky-local/private-fixtures.key`), holding the documents and a reviewed expectations baseline. The private test runs only with `FINNICKY_PRIVATE_TESTS=1` and reports mismatched paths, never values or file names | Private validation was manual and unrepeatable, so parser and reporting regressions on real layouts went unnoticed between sessions. A random key (not a passphrase) resists offline guessing; the opt-in keeps workers and default runs from decrypting it; synthetic fixtures stay the acceptance standard. Cost: ciphertext stays in history forever, so a leaked key exposes every committed version, and the key must be backed up separately |
| D21 | A browser-only edition (static site, data kept in the browser) is not pursued; the local server stays the only deployment. The feasibility study and Pyodide spike are archived on branch `spike-browser-local` (commit `532a092`, tag `archive/browser-local-feasibility`), not merged | The spike showed it is feasible (identical parser output under Pyodide, migrations and persistence work) but costs 4–6 weeks and gives up multi-device access, the folder scan and server backups; it would also make the hosting supply chain able to read all data, and browser storage can be evicted. Revisit only if a no-server deployment becomes a requirement |
| D22 | Published as the public GitHub repository `alexsuse/finnicky` (branches `master` and `spike-browser-local`, tag `archive/browser-local-feasibility`). The owner chose to publish the encrypted private fixture bundle (D20) as is. Author and committer emails were rewritten to the GitHub no-reply address first, so commit IDs changed; `docs/commit-id-map.md` maps the old IDs cited in earlier docs | Sharing the code publicly. The bundle is AES-256-GCM with a random key kept only on the owner's machine, but its ciphertext is now public permanently: a leaked key would expose those statements with no way to retract them, so the key must stay off every repository, chat and backup that is not the owner's |

Working choices to revisit before relevant issue: host machine/private-network setup,
backup encryption/key recovery, revised-bill UX, and initial category taxonomy.
