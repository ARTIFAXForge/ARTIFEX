const EXTERNAL_ID_PREFIX = 'jd_'
const RANDOM_SUFFIX_RANGE = 1_000_000

const generatedExternalIds = new Set<string>()
let fallbackSequence = 0

function getRandomInteger(): number {
  if (globalThis.crypto?.getRandomValues) {
    const values = new Uint32Array(1)
    globalThis.crypto.getRandomValues(values)
    return values[0] ?? 0
  }

  return Math.floor(Math.random() * 0x1_0000_0000)
}

export function createExternalId(): string {
  for (let attempt = 0; attempt < 12; attempt += 1) {
    const randomSuffix = (getRandomInteger() % RANDOM_SUFFIX_RANGE)
      .toString()
      .padStart(6, '0')
    const externalId = `${EXTERNAL_ID_PREFIX}${Date.now()}${randomSuffix}`

    if (!generatedExternalIds.has(externalId)) {
      generatedExternalIds.add(externalId)
      return externalId
    }
  }

  while (true) {
    fallbackSequence += 1
    const fallbackExternalId = `${EXTERNAL_ID_PREFIX}${Date.now()}${fallbackSequence}`

    if (!generatedExternalIds.has(fallbackExternalId)) {
      generatedExternalIds.add(fallbackExternalId)
      return fallbackExternalId
    }
  }
}
