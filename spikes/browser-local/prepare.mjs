// Prepares build/: the backend sources the spike needs, the synthetic PDF, and pure-Python
// wheels that Pyodide does not ship. Synthetic data only; nothing under data/ is read.
import { fileURLToPath } from "node:url";
import { execFileSync } from "node:child_process";
import { loadPyodide } from "pyodide";
import { cpSync, mkdirSync, readdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { join, relative } from "node:path";

const here = fileURLToPath(new URL(".", import.meta.url));
const root = join(here, "..", "..");
const build = join(here, "build");
mkdirSync(join(build, "wheels"), { recursive: true });

// Pure-Python wheels at the versions in backend/uv.lock (not in the Pyodide distribution).
const python = process.env.PYTHON || "python";
const wheels = [
  "pdfplumber==0.11.11",
  "pdfminer.six==20260107",
  "alembic==1.20.1",
  "mako==1.4.3",
];
execFileSync(
  python,
  ["-m", "pip", "download", "--no-deps", "--only-binary=:all:", "-d", join(build, "wheels"), ...wheels],
  { stdio: "inherit" },
);

// Backend sources copied verbatim into the Pyodide file system.
const include = [
  "backend/app/__init__.py",
  "backend/app/imports/__init__.py",
  "backend/app/imports/contracts.py",
  "backend/app/imports/adapters/itau",
  "backend/app/storage",
  "backend/migrations",
  "backend/alembic.ini",
];
const files = {};
function add(path) {
  const abs = join(root, path);
  if (statSync(abs).isDirectory()) {
    for (const name of readdirSync(abs)) if (name !== "__pycache__") add(join(path, name));
  } else {
    files[relative(join(root, "backend"), abs).replaceAll("\\", "/")] = readFileSync(abs, "utf8");
  }
}
include.forEach(add);
writeFileSync(join(build, "app-files.json"), JSON.stringify(files));
cpSync(join(root, "backend/tests/fixtures/synthetic/layout-exercise.pdf"), join(build, "layout-exercise.pdf"));
writeFileSync(
  join(build, "wheels.json"),
  JSON.stringify(readdirSync(join(build, "wheels")).filter((n) => n.endsWith(".whl"))),
);
console.log(`prepared ${Object.keys(files).length} backend files and wheels:`, readdirSync(join(build, "wheels")));

// Fetch the Pyodide packages once (checked against the lock file's SHA-256) into
// build/pyodide-cache, which browser-run.mjs serves next to the core files so the page
// loads nothing from a CDN. cryptography is cached only for crypto-probe.mjs.
const pyodide = await loadPyodide({ packageCacheDir: join(build, "pyodide-cache") });
await pyodide.loadPackage(
  ["micropip", "pydantic", "sqlalchemy", "charset-normalizer", "markupsafe", "cryptography"],
  { messageCallback: () => {} },
);
console.log("cached Pyodide packages:", readdirSync(join(build, "pyodide-cache")));
