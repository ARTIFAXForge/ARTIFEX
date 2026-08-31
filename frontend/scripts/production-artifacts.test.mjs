import assert from 'node:assert/strict'
import { mkdtempSync, mkdirSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import test from 'node:test'

import { inspectProductionArtifacts } from './check-production-artifacts.mjs'

function withFixture(callback) {
  const root = mkdtempSync(join(tmpdir(), 'artifex-artifacts-'))
  try {
    mkdirSync(join(root, 'assets'))
    writeFileSync(
      join(root, 'index.html'),
      '<!doctype html><script type="module" src="/assets/index.js"></script>',
    )
    writeFileSync(join(root, 'assets', 'index.js'), 'console.log("production")')
    return callback(root)
  } finally {
    rmSync(root, { recursive: true, force: true })
  }
}

test('接受不含远程依赖、测试代码和秘密的生产构建', () => {
  withFixture((root) => assert.deepEqual(inspectProductionArtifacts(root), []))
})

test('拒绝 source map、开发入口和高置信度秘密', () => {
  withFixture((root) => {
    const fakeAwsAccessKey = `AKIA${'1234567890ABCDEF'}`
    writeFileSync(join(root, 'assets', 'app.js.map'), '{}')
    writeFileSync(
      join(root, 'assets', 'AgentTest-debug.js'),
      `const key = "${fakeAwsAccessKey}"; //# sourceMappingURL=app.js.map`,
    )
    const findings = inspectProductionArtifacts(root).join('\n')
    assert.match(findings, /禁止发布 \.map 文件/)
    assert.match(findings, /疑似测试或开发态产物/)
    assert.match(findings, /AWS access key/)
    assert.match(findings, /source map 引用/)
  })
})

test('拒绝环境文件、嵌套测试产物和现代临时凭据', () => {
  withFixture((root) => {
    const fakeAwsSessionKey = `ASIA${'1234567890ABCDEF'}`
    const fakeFineGrainedPat = `github_pat_${'A'.repeat(32)}`
    writeFileSync(join(root, '.env.production'), 'SECRET=preview-only')
    writeFileSync(join(root, 'assets', 'test.js'), 'console.log("must not ship")')
    writeFileSync(
      join(root, 'assets', 'config.mjs'),
      `const keys = ["${fakeAwsSessionKey}", "${fakeFineGrainedPat}", import.meta.env.VITE_SECRET_API_KEY]`,
    )
    writeFileSync(
      join(root, 'assets', 'private.txt'),
      '-----BEGIN ENCRYPTED PRIVATE KEY-----',
    )
    const findings = inspectProductionArtifacts(root).join('\n')
    assert.match(findings, /\.env\.production: 疑似测试或开发态产物/)
    assert.match(findings, /assets[\\/]test\.js: 疑似测试或开发态产物/)
    assert.match(findings, /AWS access key/)
    assert.match(findings, /GitHub fine-grained token/)
    assert.match(findings, /未替换的 VITE_ 环境变量/)
    assert.match(findings, /私钥/)
  })
})

test('扫描所有文本 HTML 的远程可执行资源但允许 canonical 链接', () => {
  withFixture((root) => {
    writeFileSync(
      join(root, 'canonical.html'),
      '<link rel="canonical" href="https://example.com/app">',
    )
    assert.deepEqual(inspectProductionArtifacts(root), [])

    writeFileSync(
      join(root, 'nested.html'),
      '<script src="https://cdn.example.com/app.js"></script>',
    )
    assert.match(inspectProductionArtifacts(root).join('\n'), /nested\.html: 加载了远程脚本或样式/)
  })
})
