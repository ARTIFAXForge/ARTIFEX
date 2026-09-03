import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import {
  fileTypeBadge,
  formatDateMD,
  formatFileSize,
  formatPercent,
  formatQueuePosition,
  formatTimeHM,
  formatTruncationNotice,
  formatYearsLabel,
  isOcrFile,
  resolveBrowserTimeZone,
  talentSkillLevelNotice,
  validateUploadFile,
} from './format.ts'

describe('resume-parse formatters', () => {
  it('formats ratios to the design copy', () => {
    assert.equal(formatPercent(0.968), '96.8%')
    assert.equal(formatPercent(0.881), '88.1%')
    assert.equal(formatPercent(0.9), '90%')
    assert.equal(formatPercent(1), '100%')
  })

  it('formats file sizes like the file list', () => {
    assert.equal(formatFileSize(1.8 * 1024 * 1024), '1.8 MB')
    assert.equal(formatFileSize(0.9 * 1024 * 1024), '0.9 MB')
    assert.equal(formatFileSize(500 * 1024), '0.5 MB')
    assert.equal(formatFileSize(200 * 1024), '0.2 MB')
    assert.equal(formatFileSize(10 * 1024), '10 KB')
  })

  it('formats times and dates for queue and library columns', () => {
    assert.equal(formatTimeHM('2026-08-27T10:24:00+08:00'), '10:24')
    assert.equal(formatDateMD('2026-08-27'), '08-27')
    assert.equal(formatTimeHM('not-a-date'), 'not-a-date')
  })

  it('reports the runtime time zone so the day boundary matches the rendered times', () => {
    // 「今日概览」在服务端按时区切自然日，队列时间却是浏览器本地时区渲染的。
    // 两者对齐的前提是前端真的把自己的时区送上去。
    assert.equal(resolveBrowserTimeZone(), Intl.DateTimeFormat().resolvedOptions().timeZone)
  })

  it('renders queue_position as the 1-based rank the backend means', () => {
    assert.equal(formatQueuePosition(1), '排队第 1 位')
    assert.equal(formatQueuePosition(4), '排队第 4 位')
  })

  it('takes the truncation threshold from the backend, never from a literal', () => {
    assert.equal(formatTruncationNotice(10000), '仅展示最近 10000 条诊断记录。')
    assert.equal(formatTruncationNotice(500), '仅展示最近 500 条诊断记录。')
    // 后端只回传布尔 history_truncated 时，不编造数字。
    assert.equal(formatTruncationNotice(null), '诊断记录过多，仅展示最近部分。')
    assert.equal(
      formatTruncationNotice(Number.NaN),
      '诊断记录过多，仅展示最近部分。',
    )
  })

  it('drops the float tail the backend leaves on years_label', () => {
    assert.equal(formatYearsLabel('3.0 年经验'), '3 年经验')
    assert.equal(formatYearsLabel('0.0 年经验'), '0 年经验')
    assert.equal(formatYearsLabel('3.5 年经验'), '3.5 年经验')
    assert.equal(formatYearsLabel('3 年经验'), '3 年经验')
    assert.equal(formatYearsLabel('年限未知'), '年限未知')
  })

  it('describes skill levels the way the backend actually derives them', () => {
    // 后端只做等级字符串枚举匹配，未标注一律落最低档，不能说「由证据推断」。
    assert.ok(!talentSkillLevelNotice.includes('证据'))
    assert.match(talentSkillLevelNotice, /简历自述/)
  })

  it('derives file badges and the OCR channel', () => {
    assert.equal(fileTypeBadge('张明_简历.pdf'), 'PDF')
    assert.equal(fileTypeBadge('王浩_算法实习_2026.docx'), 'DOCX')
    assert.equal(isOcrFile('scan_0827.jpg'), true)
    assert.equal(isOcrFile('scan_0827.tiff'), true)
    assert.equal(isOcrFile('scan_0827.webp'), true)
    assert.equal(isOcrFile('张明_简历.pdf'), false)
  })

  it('validates uploads against the real backend constraints', () => {
    for (const name of [
      'ok.pdf',
      'ok.docx',
      'ok.txt',
      'ok.md',
      'ok.jpg',
      'ok.jpeg',
      'ok.png',
      'ok.tif',
      'ok.tiff',
      'ok.webp',
    ]) {
      assert.equal(validateUploadFile({ name, size: 1024 }), null, name)
    }
    assert.match(
      validateUploadFile({ name: 'bad.exe', size: 1024 }) ?? '',
      /不支持的格式/,
    )
    assert.match(
      validateUploadFile({ name: 'legacy.doc', size: 1024 }) ?? '',
      /不支持的格式/,
    )
    assert.match(
      validateUploadFile({ name: 'big.pdf', size: 10 * 1024 * 1024 + 1 }) ?? '',
      /10MB/,
    )
  })
})
