// Node runner: parse the synthetic PDF under Pyodide, compare with the native CPython
// draft (build/reference.json), run all Alembic migrations, and record timings.
import { fileURLToPath } from "node:url";
import { loadPyodide } from "pyodide";
import { mkdirSync, readFileSync, readdirSync, statSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const here = fileURLToPath(new URL(".", import.meta.url));
const build = join(here, "build");
const cacheDir = join(build, "pyodide-cache");
mkdirSync(cacheDir, { recursive: true });
mkdirSync(join(here, "results"), { recursive: true });

// cryptography is deliberately absent: see crypto_stub.py.
const PACKAGES = ["micropip", "pydantic", "sqlalchemy", "charset-normalizer", "markupsafe"];
const ms = (t) => Math.round(performance.now() - t);
const timings = {};

let t = performance.now();
const pyodide = await loadPyodide({ packageCacheDir: cacheDir, stdout: () => {}, stderr: (s) => process.stderr.write(s + "\n") });
timings.load_pyodide_ms = ms(t);

t = performance.now();
await pyodide.loadPackage(PACKAGES, { messageCallback: () => {} });
timings.load_packages_ms = ms(t);

t = performance.now();
pyodide.FS.mkdirTree("/tmp/wheels");
const wheels = JSON.parse(readFileSync(join(build, "wheels.json"), "utf8"));
for (const w of wheels) pyodide.FS.writeFile(`/tmp/wheels/${w}`, readFileSync(join(build, "wheels", w)));
const micropip = pyodide.pyimport("micropip");
for (const w of wheels) await micropip.install.callKwargs(`emfs:/tmp/wheels/${w}`, { deps: false });
timings.install_wheels_ms = ms(t);

const files = JSON.parse(readFileSync(join(build, "app-files.json"), "utf8"));
for (const [path, text] of Object.entries(files)) {
  const full = `/home/pyodide/backend/${path}`;
  pyodide.FS.mkdirTree(full.slice(0, full.lastIndexOf("/")));
  pyodide.FS.writeFile(full, text);
}
pyodide.runPython(readFileSync(join(here, "crypto_stub.py"), "utf8") + "\ninstall_stub()\n");
pyodide.runPython(readFileSync(join(here, "boot.py"), "utf8"));

const pdf = readFileSync(join(build, "layout-exercise.pdf"));
pyodide.globals.set("pdf_bytes", pyodide.toPy(new Uint8Array(pdf)));
const parsed = pyodide.runPython("parse_fixture(pdf_bytes.tobytes())").toJs({ dict_converter: Object.fromEntries });
timings.import_parser_ms = parsed.import_ms;
timings.parse_ms = parsed.parse_ms;

// Second parse in the same process, to separate first-call costs.
const again = pyodide.runPython("parse_fixture(pdf_bytes.tobytes())").toJs({ dict_converter: Object.fromEntries });
timings.parse_warm_ms = again.parse_ms;

// Canonical comparison: parse both and re-serialize with sorted keys, so line endings and
// whitespace cannot hide or fake a difference.
const canon = (v) => JSON.stringify(v, (_k, x) =>
  x && typeof x === "object" && !Array.isArray(x) ? Object.fromEntries(Object.entries(x).sort()) : x);
const reference = JSON.parse(readFileSync(join(build, "reference.json"), "utf8"));
const identical = canon(JSON.parse(parsed.draft_json)) === canon(reference);

const migration = JSON.parse(pyodide.runPython("import json; json.dumps(migrate_and_touch('/tmp/db/finnicky.sqlite3'))"));
const versions = JSON.parse(pyodide.runPython("versions()"));

// Only the packages this run loaded (the cache also holds cryptography for the probe).
const lock = JSON.parse(readFileSync(join(here, "node_modules/pyodide/pyodide-lock.json"), "utf8"));
const loadedFiles = Object.keys(pyodide.loadedPackages)
  .map((name) => lock.packages[name.toLowerCase().replaceAll("_", "-")]?.file_name)
  .filter((n) => n && readdirSync(cacheDir).includes(n));
const cached = loadedFiles.map((n) => ({ n, size: statSync(join(cacheDir, n)).size }));
const sizes = {
  pyodide_core_bytes: ["pyodide.asm.wasm", "pyodide.asm.mjs", "python_stdlib.zip", "pyodide.mjs", "pyodide-lock.json"]
    .reduce((s, f) => s + statSync(join(here, "node_modules/pyodide", f)).size, 0),
  pyodide_packages_bytes: cached.reduce((s, f) => s + f.size, 0),
  pyodide_packages: Object.fromEntries(cached.map((f) => [f.n, f.size])),
  extra_wheels_bytes: wheels.reduce((s, w) => s + statSync(join(build, "wheels", w)).size, 0),
  backend_sources_bytes: Object.values(files).reduce((s, x) => s + Buffer.byteLength(x), 0),
};

const result = { identical_to_native: identical, timings, migration, versions, sizes };
writeFileSync(join(build, "pyodide-draft.json"), parsed.draft_json);
writeFileSync(join(here, "results", `node-${Date.now()}.json`), JSON.stringify(result, null, 2));
console.log(JSON.stringify(result, null, 2));
if (!identical) {
  console.error("MISMATCH: compare build/reference.json and build/pyodide-draft.json");
  process.exitCode = 1;
}
