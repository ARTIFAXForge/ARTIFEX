/** 简历解析模块的展示格式化。数值/日期展示统一走这里，便于对齐设计稿文案。 */

/** 0.968 → 「96.8%」；整数比率去掉小数（0.9 → 「90%」）。 */
export function formatPercent(ratio: number, digits = 1): string {
  const value = ratio * 100
  const rounded = Number(value.toFixed(digits))
  return `${Number.isInteger(rounded) ? rounded.toFixed(0) : rounded}%`
}

/** 后端说「没有这个数」时统一显示的占位符。 */
export const unknownValueText = '—'

/**
 * 置信度展示。后端在没有算出置信度时回传 null（不是 0），这里必须原样降级：
 * 把 null 当成 0 渲染出「0.0%」，等于替后端编了一个它从未给过的结论。
 */
export function formatConfidence(ratio: number | null | undefined): string {
  if (typeof ratio !== 'number' || !Number.isFinite(ratio)) {
    return unknownValueText
  }
  return `${(ratio * 100).toFixed(1)}%`
}

/**
 * 秒数展示。平均耗时是浮点数（8.333333333 秒），直接插值会把分数秒原样甩到
 * 界面上；这里统一保留一位小数并去掉尾零。
 */
export function formatSeconds(seconds: number | null | undefined): string {
  if (typeof seconds !== 'number' || !Number.isFinite(seconds)) {
    return unknownValueText
  }
  return `${Number(seconds.toFixed(1))}s`
}

/** 1887436 → 「1.8 MB」；设计稿最小到「0.9 MB」，0.1MB 以下才用 KB。 */
export function formatFileSize(bytes: number): string {
  const mb = bytes / (1024 * 1024)
  if (mb >= 0.1) return `${mb.toFixed(1)} MB`
  const kb = bytes / 1024
  return `${Math.max(1, Math.round(kb))} KB`
}

/**
 * 浏览器所在的 IANA 时区名，读不出来时返回 null。
 *
 * 「今日概览」在服务端按时区切自然日（`/resume-workbench/stats/today` 的
 * `timezone` 参数，默认 Asia/Shanghai），而队列时间是用浏览器本地时区渲染的
 * （下面的 formatTimeHM / formatDateMD 都走 Date 的本地方法）。前端从不传
 * timezone 时，非 UTC+8 的机器上两者互相矛盾：界面显示的时刻属于今天，
 * 「今日解析量」却按另一个自然日统计。把浏览器时区送上去，两边就对齐了。
 *
 * 拿不到（或拿到空串）时返回 null，让请求省掉这个参数、退回服务端默认值，
 * 而不是编一个时区名去换一个 400。
 */
export function resolveBrowserTimeZone(): string | null {
  try {
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone
    return typeof zone === 'string' && zone.trim() ? zone.trim() : null
  } catch {
    return null
  }
}

/** ISO 时间 → 「10:24」。解析失败原样返回。 */
export function formatTimeHM(iso: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  const hours = String(date.getHours()).padStart(2, '0')
  const minutes = String(date.getMinutes()).padStart(2, '0')
  return `${hours}:${minutes}`
}

/** ISO 日期 → 「08-27」。解析失败原样返回。 */
export function formatDateMD(iso: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${month}-${day}`
}

/**
 * ISO 时间 → 「2026-08-27 10:24」。版本行等位置此前直接插值原始 ISO 串
 * （含 T、时区偏移和小数秒），这里统一成人读格式；解析失败原样返回。
 */
export function formatDateTimeMinute(iso: string): string {
  if (!iso) return unknownValueText
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  const hours = String(date.getHours()).padStart(2, '0')
  const minutes = String(date.getMinutes()).padStart(2, '0')
  return `${year}-${month}-${day} ${hours}:${minutes}`
}

/**
 * 后端 queue_position 是 1 起的排队名次（队首那份就是 1），不是「前方还有几份」。
 * 语义固化在这里，避免各页面各自解释一遍又差 1；设计稿 W2 等待中行的文案
 * 同样是「排队第 N 位」。
 */
export function formatQueuePosition(position: number): string {
  return `排队第 ${position} 位`
}

/**
 * 匹配诊断记录的截断提示。数字一律取自后端真实字段，前端不写死。
 * TalentProfile 现在回传 history_limit，因此正常路径能说出真实条数；
 * 拿不到上限时传 null，退回不带数字的诚实说法，而不是编一个数字出来。
 */
export function formatTruncationNotice(limit: number | null): string {
  if (limit === null || !Number.isFinite(limit)) {
    return '诊断记录过多，仅展示最近部分。'
  }
  return `仅展示最近 ${limit} 条诊断记录。`
}

/**
 * 展示层去尾零。后端已改为按 :g 拼装 years_label，本函数对新响应是恒等变换，
 * 保留下来只为兜住历史数据里遗留的「3.0 年经验」。
 */
export function formatYearsLabel(label: string): string {
  return label.replace(/\d+(?:\.\d+)?/g, (value) => String(Number(value)))
}

/**
 * 局部快照提示。工作台的队列 / 今日统计只覆盖最近 limit 份记录，被截断时必须
 * 说清楚统计是局部的，不能让用户把它当成全量总数。
 */
export function formatSnapshotNotice(limit: number, subject: string): string {
  return `${subject}仅覆盖最近 ${limit} 条记录，不是全量统计。`
}

/**
 * W4 技能画像的等级说明。后端 _talent_skill_level 只做等级字符串的枚举匹配，
 * 既不看证据条数也不看置信度，未标注的一律落到最低档，所以不能说「由证据推断」。
 */
export const talentSkillLevelNotice = '等级来自简历自述，未标注按「了解」计'

/** 文件名 → 大写格式徽标文本（「张三.pdf」→「PDF」）。 */
export function fileTypeBadge(fileName: string): string {
  const extension = fileName.split('.').pop()?.toUpperCase() ?? ''
  return extension || 'FILE'
}

const imageExtensions = new Set(['jpg', 'jpeg', 'png', 'tif', 'tiff', 'webp'])

/** 图片格式走 OCR 通道（W1 文件行的琥珀徽标）。 */
export function isOcrFile(fileName: string): boolean {
  const extension = fileName.split('.').pop()?.toLowerCase() ?? ''
  return imageExtensions.has(extension)
}

const acceptedExtensions = new Set([
  'pdf',
  'docx',
  'txt',
  'md',
  'jpg',
  'jpeg',
  'png',
  'tif',
  'tiff',
  'webp',
])

/** 与后端默认 MAX_RESUME_FILE_SIZE_BYTES 保持一致。 */
export const maxUploadFileBytes = 10 * 1024 * 1024
export const maxUploadBatchCount = 50

/**
 * 文件选择器的 accept 值。与 acceptedExtensions 同源，避免各页面各写一份后
 * 与后端真实支持的格式漂移（曾出现移动端放行 .doc 但后端拒收）。
 */
export const uploadAcceptAttribute = [...acceptedExtensions]
  .map((extension) => `.${extension}`)
  .join(',')

/** 上限文案里的兆字节数，随 maxUploadFileBytes 变化。 */
export const maxUploadFileMegabytes = Math.round(
  maxUploadFileBytes / (1024 * 1024),
)

/** 拖入即校验（README：格式/大小，失败行内红色提示）。通过返回 null。 */
export function validateUploadFile(file: {
  name: string
  size: number
}): string | null {
  const extension = file.name.split('.').pop()?.toLowerCase() ?? ''
  if (!acceptedExtensions.has(extension)) {
    return '不支持的格式，仅支持 PDF · DOCX · TXT · MD · JPEG · PNG · TIF · TIFF · WebP'
  }
  if (file.size > maxUploadFileBytes) {
    return '超过单文件 10MB 上限'
  }
  return null
}
