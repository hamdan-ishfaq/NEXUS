import { defineConfig, devices } from '@playwright/test'

// Needs PostgreSQL and Redis (DATABASE_URL, REDIS_URL) and the backend installed
// for $PYTHON. The model is a stub, see e2e/serve.sh.
const web = `http://127.0.0.1:${process.env.E2E_WEB_PORT || 5173}`
const api = `http://127.0.0.1:${process.env.E2E_API_PORT || 8002}`
const server = (part, extra) => ({ command: `e2e/serve.sh ${part}`, reuseExistingServer: !process.env.CI, timeout: 120000, ...extra })

export default defineConfig({
  testDir: './e2e',
  timeout: 90000,
  expect: { timeout: 20000 },
  use: { baseURL: web, ...devices['Desktop Chrome'], trace: 'retain-on-failure' },
  webServer: [
    server('api', { url: `${api}/health` }),
    server('worker', { wait: { stderr: /ready/ } , gracefulShutdown: { signal: 'SIGTERM', timeout: 5000 } }),
    server('scheduler', { wait: { stderr: /beat/i } }),
    server('web', { url: web }),
  ],
})
