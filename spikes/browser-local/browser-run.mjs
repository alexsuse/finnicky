// Serves the spike on loopback (never port 8000) and drives headless Chromium with a
// persistent profile: first load, reload, then a full browser restart, per storage mode.
import { fileURLToPath } from "node:url";
import { createServer } from "node:http";
import { createReadStream, existsSync, mkdirSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { extname, join, normalize } from "node:path";
import { brotliCompressSync, gzipSync } from "node:zlib";
import { chromium } from "playwright";

const here = fileURLToPath(new URL(".", import.meta.url));
const PORT = Number(process.env.SPIKE_PORT || 8765);
if (PORT === 8000) throw new Error("port 8000 is reserved for the owner's demo");
const types = { ".html": "text/html", ".js": "text/javascript", ".mjs": "text/javascript",
  ".json": "application/json", ".wasm": "application/wasm", ".py": "text/plain",
  ".zip": "application/zip", ".whl": "application/zip", ".pdf": "application/pdf" };

let served = { requests: 0, bytes: 0, files: [] };
// Strict policy tried in the last run: no inline script, no eval, only this origin.
const STRICT_CSP = "default-src 'none'; script-src 'self' 'wasm-unsafe-eval'; connect-src 'self'; " +
  "style-src 'self'; img-src 'self'; worker-src 'self'; base-uri 'none'; form-action 'none'; " +
  "frame-ancestors 'none'; require-trusted-types-for 'script'";
let csp = null;
const cspViolations = [];
function resolve(url) {
  const p = decodeURIComponent(new URL(url, "http://x").pathname);
  if (p === "/") return join(here, "browser/index.html");
  if (p === "/spike.js") return join(here, "browser/spike.js");
  if (p === "/boot.py" || p === "/crypto_stub.py") return join(here, p.slice(1));
  if (p.startsWith("/build/")) return join(here, normalize(p).replace(/^[\\/]+/, ""));
  if (p.startsWith("/pyodide/")) {
    const name = p.slice("/pyodide/".length);
    const core = join(here, "node_modules/pyodide", name);
    return existsSync(core) ? core : join(here, "build/pyodide-cache", name);
  }
  return null;
}
const server = createServer((req, res) => {
  const file = resolve(req.url);
  if (!file || !normalize(file).startsWith(normalize(here)) || !existsSync(file) || statSync(file).isDirectory()) {
    if (process.env.SPIKE_VERBOSE) console.error("[404]", req.url);
    res.writeHead(404).end();
    return;
  }
  const size = statSync(file).size;
  served.requests += 1;
  served.bytes += size;
  served.files.push(file);
  res.writeHead(200, { "content-type": types[extname(file)] || "application/octet-stream",
    "content-length": size, "cache-control": "public, max-age=86400",
    "cross-origin-opener-policy": "same-origin",
    ...(csp ? { "content-security-policy": csp } : {}) });
  createReadStream(file).pipe(res);
});
await new Promise((ok) => server.listen(PORT, "127.0.0.1", ok));
const origin = `http://127.0.0.1:${PORT}`;

async function load(context, query, cpuThrottle = 1) {
  served = { requests: 0, bytes: 0, files: [] };
  const page = context.pages()[0] || (await context.newPage());
  if (!page.__logging) {
    page.__logging = true;
    page.on("console", (m) => process.env.SPIKE_VERBOSE && console.error("[page]", m.text().slice(0, 300)));
    page.on("pageerror", (e) => console.error("[pageerror]", String(e).slice(0, 500)));
    page.on("console", (m) => /Content Security Policy|Trusted Type/i.test(m.text()) && cspViolations.push(m.text().slice(0, 300)));
  }
  if (cpuThrottle !== 1) {
    const cdp = await context.newCDPSession(page);
    await cdp.send("Emulation.setCPUThrottlingRate", { rate: cpuThrottle });
  }
  const wall = performance.now();
  await page.goto(`${origin}/?${query}`);
  await page.waitForFunction(() => window.__result, null, { timeout: Number(process.env.SPIKE_TIMEOUT_MS || 180000) });
  const result = await page.evaluate(() => window.__result);
  const { files, ...counts } = served;
  return { ...result, wall_ms: Math.round(performance.now() - wall), served: counts, files };
}

const report = { when: new Date().toISOString(), runs: {} };
for (const storage of ["idbfs", "opfs"]) {
  const profile = join(here, "profile", storage);
  rmSync(profile, { recursive: true, force: true });
  mkdirSync(profile, { recursive: true });
  let ctx = await chromium.launchPersistentContext(profile, { headless: true });
  const first = await load(ctx, `storage=${storage}`);
  const reload = await load(ctx, `storage=${storage}`);
  await ctx.close();
  ctx = await chromium.launchPersistentContext(profile, { headless: true });
  const restart = await load(ctx, `storage=${storage}`);
  // Clearing site data (what a user does in browser settings) must drop the database.
  const cdp = await ctx.newCDPSession(ctx.pages()[0]);
  await cdp.send("Storage.clearDataForOrigin", { origin, storageTypes: "all" });
  const afterClear = await load(ctx, `storage=${storage}`);
  await ctx.close();
  report.runs[storage] = { first, reload, restart, afterClear };
}
async function fresh(name, query, cpuThrottle = 1) {
  const profile = join(here, "profile", name);
  rmSync(profile, { recursive: true, force: true });
  const ctx = await chromium.launchPersistentContext(profile, { headless: true });
  const r = await load(ctx, query, cpuThrottle);
  await ctx.close();
  return r;
}
report.crypto_probe = await fresh("crypto", "probe=crypto");
report.real_crypto_parse = await fresh("real-crypto", "storage=none&crypto=real");
report.cold_cpu_4x = await fresh("cpu4x", "storage=idbfs", 4);
csp = STRICT_CSP;
report.strict_csp = { policy: STRICT_CSP, ...(await fresh("csp", "storage=opfs")) };
report.strict_csp.violations = cspViolations;
csp = null;
server.close();

// Wire-size estimate for everything the first parse+migrate load fetched.
const appFiles = report.runs.idbfs.first.files;
let raw = 0, gz = 0, br = 0;
for (const file of new Set(appFiles)) {
  const buf = readFileSync(file);
  raw += buf.length;
  gz += gzipSync(buf, { level: 9 }).length;
  br += brotliCompressSync(buf).length;
}
report.asset_sizes = { files: new Set(appFiles).size, raw_bytes: raw, gzip_bytes: gz, brotli_bytes: br,
  largest: [...new Set(appFiles)].map((f) => [f.slice(here.length).replaceAll("\\", "/"), statSync(f).size])
    .sort((a, b) => b[1] - a[1]).slice(0, 8) };
for (const runs of Object.values(report.runs)) for (const r of Object.values(runs)) delete r.files;
for (const k of ["crypto_probe", "real_crypto_parse", "cold_cpu_4x", "strict_csp"]) delete report[k].files;
mkdirSync(join(here, "results"), { recursive: true });
writeFileSync(join(here, "results", `browser-${Date.now()}.json`), JSON.stringify(report, null, 2));
console.log(JSON.stringify(report, null, 2));
