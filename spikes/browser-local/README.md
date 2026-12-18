# Spike: Finnicky's Python logic in the browser (Pyodide)

Throwaway feasibility code for `docs/feasibility-browser-local.md`. **Synthetic data only**:
the only input is `backend/tests/fixtures/synthetic/layout-exercise.pdf`. Nothing here reads
`data/`, `~/.finnicky-local`, or the private fixture bundle. The server uses port 8765, never 8000.
This is not application code and has no tests of its own; its package manifest covers only
this folder.

## What it does

| File | Purpose |
| --- | --- |
| `reference.py` | Native CPython: parses the fixture with the real backend and writes `build/reference.json` |
| `prepare.mjs` | Copies the needed backend sources, the fixture, the pure-Python wheels pinned in `backend/uv.lock`, and the Pyodide packages (SHA-256 checked against the Pyodide lock file) into `build/` |
| `crypto_stub.py` | Stand-in for `cryptography`: importing its AES module aborts Pyodide under Node (see below) |
| `boot.py` | Python run inside Pyodide: `parse_fixture()`, `migrate_and_touch()` (all Alembic migrations through `app.storage.database.make_engine`, then one marker row) |
| `node-parse.mjs` | Node runner: parse, canonical JSON comparison with the native draft, migrations, timings, sizes |
| `crypto-probe.mjs` | Node: does `from cryptography.hazmat.primitives.ciphers import …` work in Pyodide? |
| `browser/` + `browser-run.mjs` | Serves everything from loopback and drives headless Chromium with a persistent profile: first load → reload → full browser restart → clear site data, for IDBFS and OPFS; plus a cryptography probe, a parse with the real `cryptography`, a 4× CPU-throttled cold load and a strict-CSP load |
| `measured/` | The result files quoted in the feasibility doc |

## Reproduce

Needs Node 24+, Python 3.12+ with the backend dependencies (`uv sync` in `backend`, or a venv
with `pdfplumber==0.11.11 pydantic sqlalchemy alembic`), and network access for the first
`prepare` (PyPI and the Pyodide CDN).

```sh
cd spikes/browser-local
npm install                                    # pyodide 314.0.8, playwright 1.65.2
npx playwright install chromium                # once, if not cached
node prepare.mjs                               # PYTHON=/path/to/python if `python` is not right
python reference.py                            # with the backend environment
node node-parse.mjs                            # exit 0 and "identical_to_native": true
node crypto-probe.mjs
node browser-run.mjs                           # SPIKE_PORT=8765 by default; SPIKE_VERBOSE=1 for page logs
```

Results go to `results/` (ignored), the parsed draft to `build/pyodide-draft.json`.
