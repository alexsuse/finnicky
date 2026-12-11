import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: './e2e',
  use: { baseURL: 'http://127.0.0.1:8765' },
  webServer: {
    command: 'python -m uv run python -m tests.serve_synthetic_e2e',
    cwd: '../backend',
    url: 'http://127.0.0.1:8765/api/health',
    reuseExistingServer: false,
    timeout: 120_000,
  },
});
