import { createHash } from 'node:crypto'
import { existsSync, readFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const FRONTEND_ROOT = resolve(fileURLToPath(new URL('..', import.meta.url)))
const MIB = 1024 * 1024
const MULTIPART_ENVELOPE_BYTES = 64 * 1024
const MAX_GATEWAY_HEADROOM_RATIO = 1.1
const DEFAULT_GATEWAY_LIMIT_BYTES = MIB
const REQUIRED_PROXY_CONNECT_TIMEOUT = '10s'
const REQUIRED_PROXY_IO_TIMEOUT = '600s'
const REQUIRED_PROXY_HOST_HEADER = '$http_host'

export function parseNginxSize(value) {
  const match = /^(\d+)([kmg])?$/i.exec(value.trim())
  if (!match) {
    throw new Error(`无法识别 nginx 大小：${value}`)
  }

  const units = { '': 1, k: 1024, m: MIB, g: 1024 * MIB }
  return Number(match[1]) * units[(match[2] ?? '').toLowerCase()]
}

function requiredMatch(contents, pattern, description) {
  const match = pattern.exec(contents)
  if (!match) {
    throw new Error(`找不到${description}`)
  }
  return match
}

function readFrontendUploadLimit(contents) {
  const match = requiredMatch(
    contents,
    /maxUploadFileBytes\s*=\s*(\d+)\s*\*\s*1024\s*\*\s*1024/,
    '前端简历文件大小契约',
  )
  return Number(match[1]) * MIB
}

function readFrontendBatchLimit(contents) {
  const match = requiredMatch(
    contents,
    /maxUploadBatchCount\s*=\s*(\d+)/,
    '前端简历批量数量契约',
  )
  return Number(match[1])
}

function readBackendUploadLimit(contents) {
  const match = requiredMatch(
    contents,
    /^ARTIFEX_RESUME_MAX_FILE_SIZE_BYTES=(\d+)\s*$/m,
    '后端示例环境中的简历文件大小契约',
  )
  return Number(match[1])
}

function readBackendBatchLimit(contents) {
  const match = requiredMatch(
    contents,
    /if\s+len\(uploads\)\s*>\s*(\d+)\s*:/,
    '后端简历批量数量契约',
  )
  return Number(match[1])
}

function readBackendSettingsUploadLimit(contents) {
  const match = requiredMatch(
    contents,
    /resume_max_file_size_bytes:\s*int\s*=\s*Field\(default=(\d+)\s*\*\s*1024\s*\*\s*1024/,
    '后端 Settings 默认简历文件大小契约',
  )
  return Number(match[1]) * MIB
}

function extractOpenApiPathBlock(contents, path) {
  const marker = `\n  ${path}:`
  const start = contents.indexOf(marker)
  if (start < 0) throw new Error(`找不到 OpenAPI ${path} 操作`)
  const bodyStart = start + marker.length
  const nextPath = /\n  \/[^\n]+:/.exec(contents.slice(bodyStart))
  return contents.slice(bodyStart, nextPath ? bodyStart + nextPath.index : undefined)
}

function readOpenApiBatchLimit(contents) {
  const operation = extractOpenApiPathBlock(contents, '/resumes/parse')
  const filesStart = operation.indexOf('\n                files:')
  if (filesStart < 0) throw new Error('找不到 OpenAPI 简历 files 字段')
  const followingField = /\n                [a-z_]+:/.exec(operation.slice(filesStart + 1))
  const filesBlock = operation.slice(
    filesStart,
    followingField ? filesStart + 1 + followingField.index : undefined,
  )
  return Number(requiredMatch(filesBlock, /maxItems:\s*(\d+)/, 'OpenAPI 简历批量上限')[1])
}

function extractNginxBlock(contents, marker, description) {
  const start = contents.indexOf(marker)
  if (start < 0) throw new Error(`找不到${description}`)
  const openingBrace = contents.indexOf('{', start)
  if (openingBrace < 0) throw new Error(`${description}缺少起始大括号`)
  let depth = 1
  for (let index = openingBrace + 1; index < contents.length; index += 1) {
    if (contents[index] === '{') depth += 1
    if (contents[index] === '}') depth -= 1
    if (depth === 0) return contents.slice(openingBrace + 1, index)
  }
  throw new Error(`${description}缺少结束大括号`)
}

function readNginxBodySize(contents, description) {
  const value = requiredMatch(
    contents,
    /^\s*client_max_body_size\s+([^;\s]+)\s*;/m,
    `${description} client_max_body_size`,
  )[1]
  return parseNginxSize(value)
}

function assertNginxDirective(contents, name, expected, description) {
  const escapedName = name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  const escapedExpected = expected.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  requiredMatch(
    contents,
    new RegExp(`^\\s*${escapedName}\\s+${escapedExpected}\\s*;`, 'm'),
    `${description} ${name}`,
  )
}

function assertProxyHostHeader(contents, description) {
  const declarations = [...contents.matchAll(
    /^\s*proxy_set_header\s+Host\s+([^;\s]+)\s*;/gm,
  )].map((match) => match[1])
  if (
    declarations.length !== 1
    || declarations[0] !== REQUIRED_PROXY_HOST_HEADER
  ) {
    throw new Error(
      `${description}必须且只能用 Host ${REQUIRED_PROXY_HOST_HEADER} 保留浏览器可见端口`,
    )
  }
}

function parseDirectiveMap(value, description, separator) {
  const directives = new Map()
  for (const rawDirective of value.split(separator)) {
    const tokens = rawDirective.trim().split(/\s+/).filter(Boolean)
    if (tokens.length === 0) continue
    const name = tokens.shift()
    if (directives.has(name)) throw new Error(`${description}重复声明 ${name}`)
    directives.set(name, new Set(tokens))
  }
  return directives
}

function assertExactTokens(directives, name, expected, description) {
  const actual = directives.get(name)
  if (!actual) throw new Error(`${description}缺少 ${name}`)
  const expectedSet = new Set(expected)
  const differs = actual.size !== expectedSet.size
    || [...actual].some((token) => !expectedSet.has(token))
  if (differs) {
    throw new Error(
      `${description} ${name} 必须精确为 ${[...expectedSet].join(' ')}，实际为 ${[...actual].join(' ')}`,
    )
  }
}

function assertHeader(nginx, name, expected) {
  const escapedName = name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  const directive = new RegExp(`add_header\\s+${escapedName}\\s+"([^"]+)"\\s+always;`, 'i')
  const match = requiredMatch(nginx, directive, `${name} 安全响应头`)
  if (expected && !expected.test(match[1])) {
    throw new Error(`${name} 没有包含预期策略：${expected}`)
  }
  return match[1]
}

export function validateDeploymentContracts(frontendRoot = FRONTEND_ROOT, options = {}) {
  const root = resolve(frontendRoot)
  const nginx = readFileSync(join(root, 'nginx.conf'), 'utf8')
  if (
    !/map\s+\$http_x_forwarded_proto\s+\$artifex_forwarded_proto\s*\{/.test(nginx)
    || !/''\s+\$scheme;/.test(nginx)
  ) {
    throw new Error('nginx 必须保留外层代理传入的 X-Forwarded-Proto')
  }
  const indexPath = options.requireDist
    ? join(root, 'dist/index.html')
    : join(root, 'index.html')
  if (!existsSync(indexPath)) {
    throw new Error(`找不到实际部署入口：${indexPath}`)
  }
  const indexHtml = readFileSync(indexPath, 'utf8')
  const frontendFormat = readFileSync(join(root, 'src/features/resume-parse/format.ts'), 'utf8')
  const backendExample = readFileSync(join(root, '../backend/.env.example'), 'utf8')
  const backendRouter = readFileSync(join(root, '../backend/src/artifex/api/routers/resumes.py'), 'utf8')
  const backendSettings = readFileSync(join(root, '../backend/src/artifex/core/settings.py'), 'utf8')
  const openApi = readFileSync(join(root, '../contracts/api/openapi.yaml'), 'utf8')

  const frontendLimit = readFrontendUploadLimit(frontendFormat)
  const backendLimit = readBackendUploadLimit(backendExample)
  const backendSettingsLimit = readBackendSettingsUploadLimit(backendSettings)
  if (frontendLimit !== backendLimit || frontendLimit !== backendSettingsLimit) {
    throw new Error(
      `简历上传契约不一致：frontend=${frontendLimit}, env=${backendLimit}, settings=${backendSettingsLimit} bytes`,
    )
  }
  const frontendBatchLimit = readFrontendBatchLimit(frontendFormat)
  const backendBatchLimit = readBackendBatchLimit(backendRouter)
  const openApiBatchLimit = readOpenApiBatchLimit(openApi)
  if (frontendBatchLimit !== backendBatchLimit || frontendBatchLimit !== openApiBatchLimit) {
    throw new Error(
      `简历批量数量契约不一致：frontend=${frontendBatchLimit}, backend=${backendBatchLimit}, OpenAPI=${openApiBatchLimit}`,
    )
  }

  const serverBlock = extractNginxBlock(nginx, 'server {', 'server 块')
  const serverPrefix = serverBlock.slice(0, serverBlock.indexOf('location '))
  assertNginxDirective(
    serverPrefix,
    'proxy_connect_timeout',
    REQUIRED_PROXY_CONNECT_TIMEOUT,
    'server 级 API 网关超时契约',
  )
  assertNginxDirective(
    serverPrefix,
    'proxy_send_timeout',
    REQUIRED_PROXY_IO_TIMEOUT,
    'server 级 API 网关超时契约',
  )
  assertNginxDirective(
    serverPrefix,
    'proxy_read_timeout',
    REQUIRED_PROXY_IO_TIMEOUT,
    'server 级 API 网关超时契约',
  )
  const defaultGatewayLimit = readNginxBodySize(serverPrefix, '默认网关')
  if (defaultGatewayLimit !== DEFAULT_GATEWAY_LIMIT_BYTES) {
    throw new Error(`普通请求体上限必须保持 1 MiB，实际为 ${defaultGatewayLimit} bytes`)
  }
  const parseLocation = extractNginxBlock(
    nginx,
    'location = /api/v1/resumes/parse',
    '批量简历上传 location',
  )
  const reparseLocation = extractNginxBlock(
    nginx,
    'location ~ ^/api/v1/resumes/.+/reparse$',
    '单份简历重解析 location',
  )
  const gatewayLimit = readNginxBodySize(parseLocation, '批量简历上传网关')
  const reparseGatewayLimit = readNginxBodySize(reparseLocation, '单份简历重解析网关')
  const maximumLegalBatchBytes = frontendLimit * frontendBatchLimit
    + MULTIPART_ENVELOPE_BYTES
  if (gatewayLimit < maximumLegalBatchBytes) {
    throw new Error(
      `nginx 请求体上限 ${gatewayLimit} bytes 无法容纳 ${frontendBatchLimit} 份合法文件及 multipart 信封`,
    )
  }
  if (gatewayLimit > maximumLegalBatchBytes * MAX_GATEWAY_HEADROOM_RATIO) {
    throw new Error(`nginx 请求体上限 ${gatewayLimit} bytes 过宽，超出合法批次所需余量`)
  }
  const maximumLegalReparseBytes = frontendLimit + MULTIPART_ENVELOPE_BYTES
  if (
    reparseGatewayLimit < maximumLegalReparseBytes
    || reparseGatewayLimit > maximumLegalReparseBytes * MAX_GATEWAY_HEADROOM_RATIO
  ) {
    throw new Error(`单份重解析请求体上限 ${reparseGatewayLimit} bytes 未保持最小安全余量`)
  }

  assertHeader(nginx, 'X-Content-Type-Options', /^nosniff$/)
  assertHeader(nginx, 'X-Frame-Options', /^DENY$/)
  assertHeader(nginx, 'Referrer-Policy', /^no-referrer$/)
  const permissionsPolicy = assertHeader(nginx, 'Permissions-Policy')
  const permissions = parseDirectiveMap(permissionsPolicy, 'Permissions-Policy', ',')
  for (const name of ['camera=()', 'geolocation=()', 'microphone=()', 'payment=()', 'usb=()']) {
    assertExactTokens(permissions, name, [], 'Permissions-Policy')
  }
  if (permissions.size !== 5) throw new Error('Permissions-Policy 只能声明已审计的五项能力')

  const csp = assertHeader(nginx, 'Content-Security-Policy')

  const inlineScripts = [...indexHtml.matchAll(/<script(?![^>]*\bsrc=)[^>]*>([\s\S]*?)<\/script>/gi)]
  if (inlineScripts.length === 0) {
    throw new Error('index.html 没有找到需要首帧执行的内联脚本')
  }
  const expectedHashes = new Set()
  for (const [, contents] of inlineScripts) {
    // HTML 解析器在计算内联脚本 CSP hash 前把 CRLF 规范为 LF。
    const lfContents = contents.replace(/\r\n/g, '\n')
    expectedHashes.add(`sha256-${createHash('sha256').update(lfContents).digest('base64')}`)
  }
  const cspDirectives = parseDirectiveMap(csp, 'CSP', ';')
  const expectedCsp = new Map([
    ['default-src', ["'self'"]],
    ['script-src', ["'self'", ...[...expectedHashes].map((hash) => `'${hash}'`)]],
    ['style-src', ["'self'", "'unsafe-inline'"]],
    ['img-src', ["'self'", 'data:', 'blob:']],
    ['font-src', ["'self'", 'data:']],
    ['connect-src', ["'self'"]],
    ['object-src', ["'none'"]],
    ['frame-ancestors', ["'none'"]],
    ['base-uri', ["'self'"]],
    ['form-action', ["'self'"]],
  ])
  for (const [name, tokens] of expectedCsp) {
    assertExactTokens(cspDirectives, name, tokens, 'CSP')
  }
  if (cspDirectives.size !== expectedCsp.size) {
    throw new Error('CSP 含有未经审计的额外指令')
  }

  const apiLocation = extractNginxBlock(nginx, 'location /api/', '通用 API location')
  for (const [description, block] of [
    ['批量简历上传', parseLocation],
    ['单份简历重解析', reparseLocation],
    ['通用 API', apiLocation],
  ]) {
    if (!/proxy_pass\s+http:\/\/backend:8000;/.test(block)) {
      throw new Error(`${description}代理必须保留路径前缀并转发到 backend:8000`)
    }
    if (!/proxy_set_header\s+X-Forwarded-Proto\s+\$artifex_forwarded_proto;/.test(block)) {
      throw new Error(`${description}代理必须透传外层 X-Forwarded-Proto`)
    }
    assertProxyHostHeader(block, `${description}代理`)
  }

  return {
    backendLimit,
    backendSettingsLimit,
    frontendLimit,
    backendBatchLimit,
    frontendBatchLimit,
    openApiBatchLimit,
    defaultGatewayLimit,
    gatewayLimit,
    reparseGatewayLimit,
    proxyConnectTimeout: REQUIRED_PROXY_CONNECT_TIMEOUT,
    proxyHostHeader: REQUIRED_PROXY_HOST_HEADER,
    proxySendTimeout: REQUIRED_PROXY_IO_TIMEOUT,
    proxyReadTimeout: REQUIRED_PROXY_IO_TIMEOUT,
  }
}

function isMainModule() {
  return process.argv[1] && fileURLToPath(import.meta.url) === resolve(process.argv[1])
}

if (isMainModule()) {
  try {
    const report = validateDeploymentContracts(FRONTEND_ROOT, { requireDist: true })
    console.log(
      `deployment-contracts: OK (files=${report.frontendBatchLimit}, file=${report.frontendLimit} bytes, nginx=${report.gatewayLimit} bytes)`,
    )
  } catch (error) {
    console.error(`deployment-contracts: FAILED\n${error instanceof Error ? error.message : error}`)
    process.exitCode = 1
  }
}
