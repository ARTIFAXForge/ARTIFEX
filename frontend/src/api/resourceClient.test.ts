import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import { ApiRequestError } from './client.ts'
import { ResourceClient, serializeResourceKey } from './resourceClient.ts'

type Clock = { value: number }

function makeClient(options: {
  clock?: Clock
  workspaceId?: string
  delays?: number[]
} = {}) {
  const clock = options.clock ?? { value: 1_000 }
  const delays = options.delays ?? []
  const client = new ResourceClient({
    now: () => clock.value,
    // 测试里不真的等：只记录退避时长，立刻放行。
    wait: async (ms) => {
      delays.push(ms)
    },
    getWorkspaceId: () => options.workspaceId ?? null,
  })
  return { client, clock, delays }
}

describe('resource key hashing', () => {
  it('scopes every key by workspace so switching workspaces cannot leak', () => {
    assert.notEqual(
      serializeResourceKey(['graph', 'job_1'], 'ws_a'),
      serializeResourceKey(['graph', 'job_1'], 'ws_b'),
    )
    assert.equal(
      serializeResourceKey(['graph', 'job_1'], 'ws_a'),
      serializeResourceKey(['graph', 'job_1'], 'ws_a'),
    )
  })
})

describe('in-flight deduplication', () => {
  it('collapses concurrent requests for the same key into one fetch', async () => {
    const { client } = makeClient()
    let calls = 0
    const fetcher = async () => {
      calls += 1
      return 'graph'
    }

    const [a, b, c] = await Promise.all([
      client.fetch(['graph', 'job_1'], fetcher),
      client.fetch(['graph', 'job_1'], fetcher),
      client.fetch(['graph', 'job_1'], fetcher),
    ])

    assert.equal(calls, 1)
    assert.deepEqual([a, b, c], ['graph', 'graph', 'graph'])
  })

  it('does not collapse different keys', async () => {
    const { client } = makeClient()
    let calls = 0
    const fetcher = async () => {
      calls += 1
      return calls
    }

    await Promise.all([
      client.fetch(['graph', 'job_1'], fetcher),
      client.fetch(['graph', 'job_2'], fetcher),
    ])

    assert.equal(calls, 2)
  })
})

describe('staleTime', () => {
  it('serves the cache while it is fresh and refetches once it is stale', async () => {
    const { client, clock } = makeClient()
    let calls = 0
    const fetcher = async () => {
      calls += 1
      return calls
    }

    await client.ensure(['graph'], fetcher, { staleTime: 30_000 })
    clock.value += 29_000
    await client.ensure(['graph'], fetcher, { staleTime: 30_000 })
    assert.equal(calls, 1)

    clock.value += 2_000
    await client.ensure(['graph'], fetcher, { staleTime: 30_000 })
    assert.equal(calls, 2)
  })

  it('lets setQueryData prefill the cache so the next read issues no request', async () => {
    const { client } = makeClient()
    let calls = 0
    const fetcher = async () => {
      calls += 1
      return 'from-network'
    }

    // 「创建快照 → 跳路由」的场景：创建返回的就是 export 本体。
    client.setQueryData(['snapshot', 's1'], 'from-mutation')
    const value = await client.ensure(['snapshot', 's1'], fetcher)

    assert.equal(value, 'from-mutation')
    assert.equal(calls, 0)
  })

  it('invalidate forces the next ensure back onto the network', async () => {
    const { client } = makeClient()
    let calls = 0
    const fetcher = async () => {
      calls += 1
      return calls
    }

    await client.ensure(['graph'], fetcher)
    client.invalidate(['graph'])
    await client.ensure(['graph'], fetcher)

    assert.equal(calls, 2)
  })
})

describe('workspace isolation', () => {
  it('keeps two workspaces on separate cache entries', async () => {
    const clock: Clock = { value: 1_000 }
    const a = makeClient({ clock, workspaceId: 'ws_a' }).client
    const b = makeClient({ clock, workspaceId: 'ws_b' }).client

    a.setQueryData(['graph'], 'a-data')
    b.setQueryData(['graph'], 'b-data')

    assert.equal(a.getState<string>(['graph']).data, 'a-data')
    assert.equal(b.getState<string>(['graph']).data, 'b-data')
  })
})

describe('abort lifecycle', () => {
  it('aborts the in-flight request once the last subscriber leaves', async () => {
    const { client } = makeClient()
    const captured: {
      signal: AbortSignal | null
      release: (() => void) | null
    } = { signal: null, release: null }

    const fetcher = ({ signal }: { signal: AbortSignal }) => {
      captured.signal = signal
      return new Promise<string>((resolve) => {
        captured.release = () => resolve('late')
      })
    }

    const unsubscribe = client.subscribe(['graph'], () => {})
    const pending = client.fetch(['graph'], fetcher)
    assert.equal(captured.signal?.aborted, false)

    unsubscribe()
    assert.equal(captured.signal?.aborted, true)

    captured.release?.()
    await pending
  })

  it('keeps an unsubscribed-but-unused entry alive for imperative fetches', async () => {
    const { client } = makeClient()
    const captured: { signal: AbortSignal | null } = { signal: null }

    await client.fetch(['graph'], ({ signal }) => {
      captured.signal = signal
      return Promise.resolve('ok')
    })

    // 没有订阅者时不存在「订阅归零」这件事，命令式取数不应被中止。
    assert.equal(captured.signal?.aborted, false)
  })
})

describe('retry with backoff', () => {
  it('retries a 5xx twice with exponential backoff, then gives up', async () => {
    const { client, delays } = makeClient()
    let calls = 0
    const fetcher = async () => {
      calls += 1
      throw new ApiRequestError(503, 'UNAVAILABLE', '服务暂时不可用')
    }

    await assert.rejects(client.fetch(['graph'], fetcher), /服务暂时不可用/)

    assert.equal(calls, 3)
    assert.deepEqual(delays, [300, 600])
    assert.equal(client.getState(['graph']).status, 'error')
  })

  it('stops retrying as soon as an attempt succeeds', async () => {
    const { client, delays } = makeClient()
    let calls = 0
    const fetcher = async () => {
      calls += 1
      if (calls === 1) {
        throw new ApiRequestError(0, 'NETWORK_ERROR', '无法连接服务')
      }
      return 'recovered'
    }

    assert.equal(await client.fetch(['graph'], fetcher), 'recovered')
    assert.equal(calls, 2)
    assert.deepEqual(delays, [300])
  })

  it('never retries a 4xx', async () => {
    const { client, delays } = makeClient()
    let calls = 0
    const fetcher = async () => {
      calls += 1
      throw new ApiRequestError(404, 'NOT_FOUND', '快照不存在')
    }

    await assert.rejects(client.fetch(['graph'], fetcher), /快照不存在/)

    assert.equal(calls, 1)
    assert.deepEqual(delays, [])
  })
})

describe('subscriber notifications', () => {
  it('notifies subscribers on every state transition', async () => {
    const { client } = makeClient()
    const seen: string[] = []
    const unsubscribe = client.subscribe(['graph'], () => {
      seen.push(client.getState(['graph']).status)
    })

    await client.fetch(['graph'], async () => 'ok')
    unsubscribe()

    assert.deepEqual(seen, ['pending', 'success'])
  })
})
