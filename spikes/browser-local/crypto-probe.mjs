// Checks whether Pyodide's cryptography wheel can import the AES cipher module that
// pdfminer.six imports at module load. Runs in a child process because the failure seen in
// the spike is a fatal runtime abort, not a Python exception.
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { join } from "node:path";

const here = fileURLToPath(new URL(".", import.meta.url));
if (process.argv[2] === "child") {
  const { loadPyodide } = await import("pyodide");
  const py = await loadPyodide({ packageCacheDir: join(here, "build", "pyodide-cache") });
  await py.loadPackage(["cryptography"], { messageCallback: () => {} });
  py.runPython("import cryptography; print('cryptography', cryptography.__version__)");
  py.runPython("from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes");
  console.log("IMPORT_OK");
} else {
  const r = spawnSync(process.execPath, [fileURLToPath(import.meta.url), "child"], { encoding: "utf8" });
  const text = r.stdout + r.stderr;
  const verdict = text.includes("IMPORT_OK") ? "ok"
    : text.includes("panicked") ? "fatal Rust panic (runtime aborted)" : "failed";
  console.log(JSON.stringify({
    node: process.version, exit_code: r.status, verdict,
    detail: text.split("\n").filter((l) => /cryptography |panicked|panic in|Error/.test(l)).slice(0, 4),
  }, null, 2));
}
