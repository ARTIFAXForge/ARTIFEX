/*
 * 图谱路由的产物体积门禁。
 *
 * PERFORMANCE_BUDGET.md 自称「bench 脚本读这一段」，但仓库里一直没有对应的前端脚本，
 * 于是那份契约里唯一**能静态验证**的一条（routeChunkGzipBytes）从来没人在验。
 * 分档规则由 src/components/graph/renderer/perfBudget.test.ts 覆盖；这里只做需要
 * 构建产物的那一半。帧率、首帧、堆内存必须真实浏览器记录，不在这里假装验过。
 *
 * 用法（cwd 任意）：
 *   node scripts/check-perf-budget.mjs           # 人类可读
 *   node scripts/check-perf-budget.mjs --json    # 机器可读
 *
 * 需要先 `vite build`。dist 不存在时按跳过退出（退出码 0），不冒充通过。
 */
import { existsSync, readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { gzipSync } from 'node:zlib'

const ROOT = fileURLToPath(new URL('..', import.meta.url))
process.chdir(ROOT)

const asJson = process.argv.includes('--json')

function readBudget() {
  const markdown = readFileSync('PERFORMANCE_BUDGET.md', 'utf8')
  const block = /```json\r?\n([\s\S]*?)\r?\n```/.exec(markdown)
  if (!block) {
    console.error('PERFORMANCE_BUDGET.md 里找不到机器可读的 json 代码块')
    process.exit(1)
  }
  return JSON.parse(block[1])
}

/*
 * 图谱路由的懒加载产物。名字由 Vite 按入口模块名生成，所以按前缀认。
 * 认漏了会让门禁偏松，因此这里也把命中的文件名打出来，方便人工核对。
 */
const GRAPH_CHUNK_PREFIXES = ['GraphWorkbench', 'GraphCanvas', 'graphAxis']

function isGraphChunk(name) {
  return GRAPH_CHUNK_PREFIXES.some((prefix) => name.startsWith(prefix))
}

const assetsDir = join('dist', 'assets')
if (!existsSync(assetsDir)) {
  const message = '跳过：没有 dist/assets，先跑一次 `vite build` 再验体积预算。'
  if (asJson) console.log(JSON.stringify({ skipped: true, reason: message }))
  else console.log(message)
  process.exit(0)
}

const budget = readBudget()
const limit = budget.budgets.routeChunkGzipBytes

const chunks = readdirSync(assetsDir)
  .filter((name) => isGraphChunk(name) && name.endsWith('.js'))
  .map((name) => ({
    name,
    gzipBytes: gzipSync(readFileSync(join(assetsDir, name))).length,
  }))
  .sort((left, right) => right.gzipBytes - left.gzipBytes)

const total = chunks.reduce((sum, chunk) => sum + chunk.gzipBytes, 0)
const withinBudget = total <= limit

if (asJson) {
  console.log(JSON.stringify({ limit, total, withinBudget, chunks }, null, 2))
} else {
  const kb = (bytes) => `${(bytes / 1024).toFixed(1)} KB`
  console.log('图谱路由 gzip 体积')
  for (const chunk of chunks) {
    console.log(`  ${chunk.name.padEnd(40)} ${kb(chunk.gzipBytes)}`)
  }
  if (chunks.length === 0) {
    console.log('  （没有匹配到任何图谱分片——前缀可能已经过期）')
  }
  console.log(`  ${'合计'.padEnd(38)} ${kb(total)} / 预算 ${kb(limit)}`)
  console.log(withinBudget ? 'check-perf-budget: OK' : 'check-perf-budget: 超预算')
}

// 一个分片都没认出来同样是失败：那说明前缀表已经和构建产物脱节，门禁形同虚设。
process.exit(withinBudget && chunks.length > 0 ? 0 : 1)
