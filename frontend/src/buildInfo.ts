const unavailableVersionTime = '时间未知'

export function formatVersionTimestamp(value: string): string {
  if (Number.isNaN(Date.parse(value))) {
    return unavailableVersionTime
  }

  const parts = value.match(
    /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/,
  )

  if (!parts) {
    return unavailableVersionTime
  }

  const [, year, month, day, hour, minute] = parts

  return `${year}-${month}-${day} ${hour}:${minute}`
}
