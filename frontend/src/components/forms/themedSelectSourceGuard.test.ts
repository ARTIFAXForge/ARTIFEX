import assert from 'node:assert/strict'
import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import test from 'node:test'

function productionTsxFiles(directory: string): string[] {
  return readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    const path = join(directory, entry.name)
    if (entry.isDirectory()) return productionTsxFiles(path)
    if (!entry.name.endsWith('.tsx') || entry.name.endsWith('.test.tsx')) return []
    return [path]
  })
}

test('production UI never renders a browser-native select', () => {
  const offenders = productionTsxFiles(join(process.cwd(), 'src'))
    .filter((file) => /<select\b/i.test(readFileSync(file, 'utf8')))
    .map((file) => file.replace(`${process.cwd()}\\`, ''))

  assert.deepEqual(
    offenders,
    [],
    `Use ThemedSelect instead of a browser-native <select>: ${offenders.join(', ')}`,
  )
})
