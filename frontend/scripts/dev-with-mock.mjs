import { spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'

const frontendRoot = fileURLToPath(new URL('..', import.meta.url))
const mockPort = process.env.ARTIFEX_PREVIEW_PORT ?? '4010'
const vitePort = process.env.ARTIFEX_FRONTEND_PORT ?? '5173'
const sharedEnvironment = {
  ...process.env,
  ARTIFEX_PREVIEW_PORT: mockPort,
  ARTIFEX_API_PROXY_TARGET: `http://127.0.0.1:${mockPort}`,
  // 人工预览需要看到 Agent 从排队走到结构化追问；契约测试不开这个开关，
  // 以免 Run 状态在断言之间被定时器推着走。
  ARTIFEX_PREVIEW_AGENT_AUTOPLAY: process.env.ARTIFEX_PREVIEW_AGENT_AUTOPLAY ?? '1',
}

const mock = spawn(process.execPath, ['mocks/server.mjs', mockPort], {
  cwd: frontendRoot,
  env: sharedEnvironment,
  stdio: 'inherit',
})
const vite = spawn(
  process.execPath,
  [
    'node_modules/vite/bin/vite.js',
    '--host',
    '127.0.0.1',
    '--port',
    vitePort,
  ],
  {
    cwd: frontendRoot,
    env: sharedEnvironment,
    stdio: 'inherit',
  },
)

let isStopping = false

function stop(exitCode = 0) {
  if (isStopping) return
  isStopping = true
  mock.kill()
  vite.kill()
  process.exitCode = exitCode
}

mock.once('error', (error) => {
  console.error('Failed to start the mock API process:', error)
  stop(1)
})
vite.once('error', (error) => {
  console.error('Failed to start the Vite process:', error)
  stop(1)
})

mock.once('exit', (code) => {
  if (!isStopping) stop(code ?? 1)
})
vite.once('exit', (code) => {
  if (!isStopping) stop(code ?? 1)
})

process.once('SIGINT', () => stop())
process.once('SIGTERM', () => stop())
