import { spawn } from 'node:child_process'
import { createServer } from 'node:net'
import { fileURLToPath } from 'node:url'

const frontendRoot = fileURLToPath(new URL('..', import.meta.url))

/**
 * 让系统分配一个空闲端口。并行 worktree 或多个会话同时预览时，固定端口会
 * 直接撞车，而预览服务没有 OAuth 回调、webhook 之类必须固定端口的依赖。
 */
function findFreePort() {
  return new Promise((resolve, reject) => {
    const probe = createServer()
    probe.unref()
    probe.once('error', reject)
    probe.listen(0, '127.0.0.1', () => {
      const { port } = probe.address()
      probe.close(() => resolve(String(port)))
    })
  })
}

// 显式配置优先；PORT 由启动预览的工具分配；都没有时再自动挑一个空闲端口。
const mockPort = process.env.ARTIFEX_PREVIEW_PORT ?? await findFreePort()
const vitePort = process.env.ARTIFEX_FRONTEND_PORT
  ?? process.env.PORT
  ?? await findFreePort()
const sharedEnvironment = {
  ...process.env,
  ARTIFEX_PREVIEW_PORT: mockPort,
  ARTIFEX_API_PROXY_TARGET: `http://127.0.0.1:${mockPort}`,
  // 只在 dev:mock 中下发，用于让界面显式标明密集样本不是正式后端数据。
  VITE_ARTIFEX_PREVIEW_MODE: process.env.VITE_ARTIFEX_PREVIEW_MODE ?? 'mock',
  // 人工预览需要看到 Agent 从排队走到结构化追问；契约测试不开这个开关，
  // 以免 Run 状态在断言之间被定时器推着走。
  ARTIFEX_PREVIEW_AGENT_AUTOPLAY: process.env.ARTIFEX_PREVIEW_AGENT_AUTOPLAY ?? '1',
  // 本地交付验收要能走完「追问 -> 审批 -> 完成」整条人工介入链路。
  ARTIFEX_PREVIEW_AGENT_ACTIONS: process.env.ARTIFEX_PREVIEW_AGENT_ACTIONS ?? '1',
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
