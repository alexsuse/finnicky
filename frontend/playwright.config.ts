import { defineConfig } from '@playwright/test';

// Both specs share one synthetic server and database, so they run one at a time:
// the card-bill flow expects a fresh database, and the bank flow runs after it
// (it accepts the bill already imported as a duplicate).
export default defineConfig({
  testDir: './e2e',
  workers: 1,
  use: { baseURL: 'http://127.0.0.1:8765' },
  projects: [
    { name: 'bills', testMatch: 'synthetic.spec.ts' },
    { name: 'bank', testMatch: 'bank.spec.ts', dependencies: ['bills'] },
  ],
  webServer: {
    command: 'python -m uv run python -m tests.serve_synthetic_e2e',
    cwd: '../backend',
    url: 'http://127.0.0.1:8765/api/health',
    reuseExistingServer: false,
    timeout: 120_000,
  },
});
