// Browser half of the spike. ?storage=idbfs|opfs|none  ?probe=crypto  ?crypto=real
import { loadPyodide } from "/pyodide/pyodide.mjs";

const params = new URLSearchParams(location.search);
const storage = params.get("storage") || "none";
const t = () => Math.round(performance.now()); // ms since navigation start
const marks = {};
const out = document.getElementById("out");

async function run() {
  const pyodide = await loadPyodide({ indexURL: "/pyodide/" });
  marks.pyodide_ready_ms = t();

  if (params.get("probe") === "crypto") {
    await pyodide.loadPackage(["cryptography"]);
    try {
      pyodide.runPython("from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes");
      return { crypto_import: "ok" };
    } catch (e) {
      return { crypto_import: "failed", error: String(e).slice(0, 400) };
    }
  }

  const realCrypto = params.get("crypto") === "real";
  await pyodide.loadPackage(["micropip", "pydantic", "sqlalchemy", "charset-normalizer", "markupsafe",
    ...(realCrypto ? ["cryptography"] : [])]);
  const micropip = pyodide.pyimport("micropip");
  const wheels = await (await fetch("/build/wheels.json")).json();
  for (const w of wheels) await micropip.install.callKwargs(`${location.origin}/build/wheels/${w}`, { deps: false });
  const files = await (await fetch("/build/app-files.json")).json();
  for (const [path, text] of Object.entries(files)) {
    const full = `/home/pyodide/backend/${path}`;
    pyodide.FS.mkdirTree(full.slice(0, full.lastIndexOf("/")));
    pyodide.FS.writeFile(full, text);
  }
  if (!realCrypto) pyodide.runPython((await (await fetch("/crypto_stub.py")).text()) + "\ninstall_stub()\n");
  pyodide.runPython(await (await fetch("/boot.py")).text());
  marks.packages_ready_ms = t();

  const pdf = new Uint8Array(await (await fetch("/build/layout-exercise.pdf")).arrayBuffer());
  pyodide.globals.set("pdf_bytes", pyodide.toPy(pdf));
  const parsed = pyodide.runPython("parse_fixture(pdf_bytes.tobytes())").toJs({ dict_converter: Object.fromEntries });
  marks.parsed_ms = t();
  const canon = (v) => JSON.stringify(v, (_k, x) =>
    x && typeof x === "object" && !Array.isArray(x) ? Object.fromEntries(Object.entries(x).sort()) : x);
  const reference = await (await fetch("/build/reference.json")).json();
  const identical = canon(JSON.parse(parsed.draft_json)) === canon(reference);

  let db = null;
  if (storage !== "none") {
    pyodide.FS.mkdirTree("/data");
    let flush;
    if (storage === "idbfs") {
      pyodide.FS.mount(pyodide.FS.filesystems.IDBFS, {}, "/data");
      await new Promise((ok, ko) => pyodide.FS.syncfs(true, (e) => (e ? ko(e) : ok())));
      flush = () => new Promise((ok, ko) => pyodide.FS.syncfs(false, (e) => (e ? ko(e) : ok())));
    } else if (storage === "opfs") {
      const dir = await navigator.storage.getDirectory();
      const nativefs = await pyodide.mountNativeFS("/data", dir);
      flush = () => nativefs.syncfs();
    }
    const existed = pyodide.FS.analyzePath("/data/finnicky.sqlite3").exists;
    db = JSON.parse(pyodide.runPython("import json; json.dumps(migrate_and_touch('/data/finnicky.sqlite3'))"));
    await flush();
    db.db_file_existed_before = existed;
    db.files_after = pyodide.FS.readdir("/data").filter((n) => !n.startsWith("."));
    db.db_bytes = pyodide.FS.stat("/data/finnicky.sqlite3").size;
    marks.db_done_ms = t();
  }

  const est = await navigator.storage.estimate();
  return {
    storage, crypto: realCrypto ? "real" : "stub",
    cryptography_version: pyodide.runPython("import cryptography; cryptography.__version__"),
    identical_to_native: identical, marks,
    parse_ms: parsed.parse_ms, import_parser_ms: parsed.import_ms, db,
    storage_estimate: { usage: est.usage, quota: est.quota },
    persisted: await navigator.storage.persisted(),
    persist_request: await navigator.storage.persist(),
    user_agent: navigator.userAgent,
  };
}

run().then(
  (r) => { window.__result = r; out.textContent = JSON.stringify(r, null, 2); },
  (e) => { window.__result = { error: String(e && e.stack || e) }; out.textContent = String(e); },
);
