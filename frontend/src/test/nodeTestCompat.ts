import {
  afterEach,
  describe,
  it,
  test as vitestTest,
  type TestContext,
} from 'vitest'

type Cleanup = () => unknown | Promise<unknown>
type NodeTestContext = TestContext & { after: (cleanup: Cleanup) => void }
type NodeTestBody = (context: NodeTestContext) => unknown | Promise<unknown>

function test(name: string, body: NodeTestBody): ReturnType<typeof vitestTest> {
  return vitestTest(name, async (context) => {
    const cleanups: Cleanup[] = []
    try {
      return await body({
        ...context,
        after: (cleanup) => cleanups.push(cleanup),
      })
    } finally {
      for (const cleanup of cleanups.reverse()) await cleanup()
    }
  })
}

export { afterEach, describe, it, test }
export default test
