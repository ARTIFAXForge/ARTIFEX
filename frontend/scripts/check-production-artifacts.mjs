import { existsSync, readFileSync, readdirSync, statSync } from 'node:fs'
import { basename, extname, join, relative, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const FRONTEND_ROOT = fileURLToPath(new URL('..', import.meta.url))
const KNOWN_BINARY_EXTENSIONS = new Set([
  '.avif', '.eot', '.gif', '.ico', '.jpeg', '.jpg', '.pdf', '.png', '.tif', '.tiff',
  '.ttf', '.wasm', '.webp', '.woff', '.woff2', '.zip',
])
const FORBIDDEN_EXTENSIONS = new Set(['.key', '.map', '.pem', '.ts', '.tsx'])
const FORBIDDEN_PATH_PATTERNS = [
  /(^|[\\/])\.env(?:[.-][^\\/]*)?$/i,
  /(^|[\\/])__layout-spec-preview\.html$/i,
  /(^|[\\/])AgentTest[^\\/]*\.(?:css|js)$/i,
  /(?:^|[\\/_.-])(?:test|spec)(?:[\\/_.-]|$)/i,
]
const CONTENT_PATTERNS = [
  { name: 'source map 引用', pattern: /sourceMappingURL\s*=/ },
  { name: 'Vite 开发客户端', pattern: /\/@vite\/client|__vite_plugin_react_preamble_installed__/ },
  {
    name: '未替换的 VITE_ 环境变量',
    pattern: /import\.meta\.env\.VITE_[A-Z0-9_]+|%VITE_[A-Z0-9_]+%|\$\{VITE_[A-Z0-9_]+\}/,
  },
  { name: '开发态 Agent 验证页', pattern: /agent-test-page/ },
  { name: '私钥', pattern: /-----BEGIN (?:EC |OPENSSH |RSA |ENCRYPTED )?PRIVATE KEY-----/ },
  { name: 'AWS access key', pattern: /(?:AKIA|ASIA)[0-9A-Z]{16}/ },
  { name: 'GitHub token', pattern: /gh[pousr]_[A-Za-z0-9]{30,}/ },
  { name: 'GitHub fine-grained token', pattern: /github_pat_[A-Za-z0-9_]{20,}/ },
  {
    name: 'OpenAI API key',
    pattern: /(?:^|[^A-Za-z0-9_-])sk-(?:proj-)?[A-Za-z0-9_-]{20,}/,
  },
]

function htmlAttribute(tag, name) {
  const escapedName = name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  const match = new RegExp(
    `\\b${escapedName}\\s*=\\s*(?:"([^"]*)"|'([^']*)'|([^\\s>]+))`,
    'i',
  ).exec(tag)
  return match ? (match[1] ?? match[2] ?? match[3] ?? '') : null
}

function hasRemoteExecutableReference(contents) {
  for (const match of contents.matchAll(/<(script|link)\b[^>]*>/gi)) {
    const tagName = match[1].toLowerCase()
    const tag = match[0]
    if (tagName === 'script') {
      const source = htmlAttribute(tag, 'src')
      if (source && /^https?:\/\//i.test(source)) return true
      continue
    }

    const href = htmlAttribute(tag, 'href')
    if (!href || !/^https?:\/\//i.test(href)) continue
    const rel = new Set((htmlAttribute(tag, 'rel') ?? '').toLowerCase().split(/\s+/).filter(Boolean))
    const as = (htmlAttribute(tag, 'as') ?? '').toLowerCase()
    if (
      rel.has('stylesheet')
      || rel.has('modulepreload')
      || (rel.has('preload') && (as === 'script' || as === 'style'))
    ) return true
  }
  return false
}

function readLikelyText(path, extension) {
  if (KNOWN_BINARY_EXTENSIONS.has(extension)) return null
  const contents = readFileSync(path)
  if (contents.includes(0)) return null
  const text = contents.toString('utf8')
  const replacementCount = [...text].filter((character) => character === '\uFFFD').length
  if (replacementCount > Math.max(2, text.length * 0.001)) return null
  return text
}

function walkFiles(directory) {
  const files = []
  for (const name of readdirSync(directory)) {
    const path = join(directory, name)
    if (statSync(path).isDirectory()) files.push(...walkFiles(path))
    else files.push(path)
  }
  return files
}

export function inspectProductionArtifacts(distDirectory) {
  if (!existsSync(distDirectory)) {
    return [`生产构建目录不存在：${distDirectory}`]
  }

  const findings = []
  const files = walkFiles(distDirectory)
  if (files.length === 0) findings.push('生产构建目录为空')

  for (const path of files) {
    const relativePath = relative(distDirectory, path)
    const extension = extname(path).toLowerCase()
    if (FORBIDDEN_EXTENSIONS.has(extension)) {
      findings.push(`${relativePath}: 禁止发布 ${extension} 文件`)
    }
    for (const pattern of FORBIDDEN_PATH_PATTERNS) {
      if (pattern.test(relativePath)) findings.push(`${relativePath}: 疑似测试或开发态产物`)
    }

    const contents = readLikelyText(path, extension)
    if (contents === null) continue
    for (const rule of CONTENT_PATTERNS) {
      if (rule.pattern.test(contents)) findings.push(`${relativePath}: 包含${rule.name}`)
    }
    if (hasRemoteExecutableReference(contents)) {
      findings.push(`${relativePath}: 加载了远程脚本或样式`)
    }
  }

  const indexPath = join(distDirectory, 'index.html')
  if (!existsSync(indexPath)) {
    findings.push('缺少 dist/index.html')
  } else {
    const html = readFileSync(indexPath, 'utf8')
    if (hasRemoteExecutableReference(html)) findings.push('index.html: 加载了远程脚本或样式')
  }

  return [...new Set(findings)].sort()
}

function isMainModule() {
  return process.argv[1] && fileURLToPath(import.meta.url) === resolve(process.argv[1])
}

if (isMainModule()) {
  const distDirectory = join(FRONTEND_ROOT, 'dist')
  const findings = inspectProductionArtifacts(distDirectory)
  if (findings.length > 0) {
    console.error('production-artifacts: FAILED')
    for (const finding of findings) console.error(`  - ${finding}`)
    process.exitCode = 1
  } else {
    console.log(`production-artifacts: OK (${basename(distDirectory)})`)
  }
}
