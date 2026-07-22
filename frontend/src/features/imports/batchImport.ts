import type { RawJobPostingInput } from './api'
import { createExternalId } from './externalId.ts'

export type BatchImportParseResult = {
  items: RawJobPostingInput[]
  issues: string[]
}

type JsonRecord = Record<string, unknown>

function isRecord(value: unknown): value is JsonRecord {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function readRequiredString(
  record: JsonRecord,
  key: string,
  label: string,
  rowNumber: number,
  issues: string[],
  maxLength?: number,
): string | null {
  const value = record[key]

  if (typeof value !== 'string' || value.trim().length === 0) {
    issues.push(`第 ${rowNumber} 条：${label} 必须是非空字符串`)
    return null
  }

  const normalizedValue = value.trim()

  if (maxLength && normalizedValue.length > maxLength) {
    issues.push(`第 ${rowNumber} 条：${label} 不能超过 ${maxLength} 个字符`)
    return null
  }

  return normalizedValue
}

function readOptionalString(
  record: JsonRecord,
  key: string,
  label: string,
  rowNumber: number,
  issues: string[],
  maxLength?: number,
): string | undefined {
  const value = record[key]

  if (value === undefined || value === null || value === '') {
    return undefined
  }

  if (typeof value !== 'string') {
    issues.push(`第 ${rowNumber} 条：${label} 必须是字符串`)
    return undefined
  }

  const normalizedValue = value.trim()

  if (!normalizedValue) {
    return undefined
  }

  if (maxLength && normalizedValue.length > maxLength) {
    issues.push(`第 ${rowNumber} 条：${label} 不能超过 ${maxLength} 个字符`)
    return undefined
  }

  return normalizedValue
}

function normalizeUrl(
  value: string | undefined,
  rowNumber: number,
  issues: string[],
): string | undefined {
  if (!value) {
    return undefined
  }

  try {
    const parsedUrl = new URL(value)

    if (!['http:', 'https:'].includes(parsedUrl.protocol)) {
      throw new Error('unsupported protocol')
    }

    return parsedUrl.toString()
  } catch {
    issues.push(`第 ${rowNumber} 条：来源 URL 必须是有效的 HTTP(S) 地址`)
    return undefined
  }
}

function normalizePublishedAt(
  value: string | undefined,
  rowNumber: number,
  issues: string[],
): string | undefined {
  if (!value) {
    return undefined
  }

  const timestamp = Date.parse(value)

  if (Number.isNaN(timestamp)) {
    issues.push(`第 ${rowNumber} 条：发布时间必须是有效的日期时间`)
    return undefined
  }

  return new Date(timestamp).toISOString()
}

export function parseJobPostingsBatch(
  rawValue: string,
): BatchImportParseResult {
  const trimmedValue = rawValue.trim()

  if (!trimmedValue) {
    return {
      items: [],
      issues: ['请粘贴 JSON 数组或选择 JSON 文件'],
    }
  }

  let parsedValue: unknown

  try {
    parsedValue = JSON.parse(trimmedValue)
  } catch {
    return {
      items: [],
      issues: ['JSON 格式错误，请检查引号、逗号和括号'],
    }
  }

  const rows = Array.isArray(parsedValue)
    ? parsedValue
    : isRecord(parsedValue) && Array.isArray(parsedValue.items)
      ? parsedValue.items
      : null

  if (!rows) {
    return {
      items: [],
      issues: ['批量内容必须是 JSON 数组，或包含 items 数组的对象'],
    }
  }

  if (rows.length === 0) {
    return {
      items: [],
      issues: ['批量内容至少需要包含一条岗位 JD'],
    }
  }

  const items: RawJobPostingInput[] = []
  const issues: string[] = []
  const externalIds = new Set<string>()

  function createUniqueExternalId(): string {
    let externalId = createExternalId()

    while (externalIds.has(externalId)) {
      externalId = createExternalId()
    }

    return externalId
  }

  rows.forEach((row, index) => {
    const rowNumber = index + 1

    if (!isRecord(row)) {
      issues.push(`第 ${rowNumber} 条：岗位数据必须是 JSON 对象`)
      return
    }

    const issueCountBeforeRow = issues.length
    const suppliedExternalId = readOptionalString(
      row,
      'external_id',
      'external_id',
      rowNumber,
      issues,
    )
    const title = readRequiredString(
      row,
      'title',
      'title',
      rowNumber,
      issues,
      300,
    )
    const rawText = readRequiredString(
      row,
      'raw_text',
      'raw_text',
      rowNumber,
      issues,
    )
    const company = readOptionalString(
      row,
      'company',
      'company',
      rowNumber,
      issues,
      300,
    )
    const location = readOptionalString(
      row,
      'location',
      'location',
      rowNumber,
      issues,
      200,
    )
    const url = normalizeUrl(
      readOptionalString(row, 'url', 'url', rowNumber, issues),
      rowNumber,
      issues,
    )
    const publishedAt = normalizePublishedAt(
      readOptionalString(
        row,
        'published_at',
        'published_at',
        rowNumber,
        issues,
      ),
      rowNumber,
      issues,
    )
    const externalId = suppliedExternalId ?? createUniqueExternalId()

    if (externalId && externalIds.has(externalId)) {
      issues.push(`第 ${rowNumber} 条：external_id“${externalId}”在本批次中重复`)
    }

    if (
      issues.length !== issueCountBeforeRow ||
      !title ||
      !rawText
    ) {
      return
    }

    externalIds.add(externalId)
    items.push({
      external_id: externalId,
      title,
      raw_text: rawText,
      ...(company ? { company } : {}),
      ...(location ? { location } : {}),
      ...(url ? { url } : {}),
      ...(publishedAt ? { published_at: publishedAt } : {}),
    })
  })

  return { items, issues }
}
