import assert from 'node:assert/strict'
import test from 'node:test'

import { parseNginxSize, validateDeploymentContracts } from './check-deployment-contracts.mjs'

test('nginx 大小单位使用 1024 进制', () => {
  assert.equal(parseNginxSize('12m'), 12 * 1024 * 1024)
  assert.equal(parseNginxSize('64k'), 64 * 1024)
  assert.throws(() => parseNginxSize('10mb'), /无法识别/)
})

test('生产网关容纳 50 份 10 MiB 简历和 multipart 信封并保留安全头', () => {
  const report = validateDeploymentContracts()
  assert.equal(report.frontendLimit, 10 * 1024 * 1024)
  assert.equal(report.backendLimit, report.frontendLimit)
  assert.equal(report.backendSettingsLimit, report.frontendLimit)
  assert.equal(report.frontendBatchLimit, 50)
  assert.equal(report.backendBatchLimit, report.frontendBatchLimit)
  assert.equal(report.openApiBatchLimit, report.frontendBatchLimit)
  assert.equal(report.defaultGatewayLimit, 1024 * 1024)
  assert.ok(report.gatewayLimit > report.frontendLimit * report.frontendBatchLimit)
  assert.ok(report.reparseGatewayLimit > report.frontendLimit)
  assert.ok(report.reparseGatewayLimit < report.gatewayLimit)
  assert.equal(report.proxyConnectTimeout, '10s')
  assert.equal(report.proxyHostHeader, '$http_host')
  assert.equal(report.proxySendTimeout, '600s')
  assert.equal(report.proxyReadTimeout, '600s')
})
