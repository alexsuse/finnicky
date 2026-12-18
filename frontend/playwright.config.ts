import { defineConfig } from '@playwright/test';

// FINNICKY_E2E_PORT lets parallel checkouts run e2e without colliding (default 8765).
const port = process.env.FINNICKY_E2E_PORT ?? '8765';

// Both specs share one synthetic server and database, so they run one at a time:
// the card-bill flow expects a fresh database, and the bank flow runs after it
// (it accepts the bill already imported as a duplicate).
export default defineConfig({
  testDir: './e2e',
  workers: 1,
  use: { baseURL: `http://127.0.0.1:${port}` },
  projects: [
    { name: 'bills', testMatch: 'synthetic.spec.ts' },
    { name: 'bank', testMatch: 'bank.spec.ts', dependencies: ['bills'] },
    { name: 'period', testMatch: 'period.spec.ts', dependencies: ['bank'] },
  ],
  webServer: {
    command: 'python -m uv run python -m tests.serve_synthetic_e2e',
    cwd: '../backend',
    url: `http://127.0.0.1:${port}/api/health`,
    env: { FINNICKY_E2E_PORT: port },
    reuseExistingServer: false,
    timeout: 120_000,
  },
});
