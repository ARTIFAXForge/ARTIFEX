import { readFile } from 'node:fs/promises'
import { createServer } from 'node:http'

const host = '127.0.0.1'
const port = 4010

const dataSourceExampleUrl = new URL(
  '../../contracts/api/examples/data-source-list.json',
  import.meta.url,
)

const dataSourceExample = JSON.parse(
  await readFile(dataSourceExampleUrl, 'utf8'),
)

const dataSources = [...dataSourceExample.data.items]

function createMeta(requestId) {
  return {
    request_id: requestId,
    timestamp: new Date().toISOString(),
  }
}

function sendJson(response, statusCode, payload) {
  response.writeHead(statusCode, {
    'Content-Type': 'application/json; charset=utf-8',
    'Cache-Control': 'no-store',
  })
  response.end(JSON.stringify(payload))
}

const server = createServer(async (request, response) => {
  const requestUrl = new URL(
    request.url ?? '/',
    `http://${host}:${port}`,
  )

  if (
    request.method === 'GET' &&
    requestUrl.pathname === '/api/v1/data-sources'
  ) {
    const sourceType =
      requestUrl.searchParams.get('source_type')
    const page = Number(
      requestUrl.searchParams.get('page') ?? '1',
    )
    const pageSize = Number(
      requestUrl.searchParams.get('page_size') ?? '20',
    )

    const filteredItems = sourceType
      ? dataSources.filter(
          (source) => source.source_type === sourceType,
        )
      : dataSources

    const startIndex = (page - 1) * pageSize
    const items = filteredItems.slice(
      startIndex,
      startIndex + pageSize,
    )

    sendJson(response, 200, {
      ...dataSourceExample,
      data: {
        ...dataSourceExample.data,
        items,
        page,
        page_size: pageSize,
        total: filteredItems.length,
        has_next:
          startIndex + pageSize < filteredItems.length,
      },
      meta: createMeta('req_mock_sources'),
    })
    return
  }

  if (
    request.method === 'POST' &&
    requestUrl.pathname === '/api/v1/data-sources'
  ) {
    try {
      let requestBody = ''

      for await (const chunk of request) {
        requestBody += chunk
      }

      const input = JSON.parse(requestBody)

      if (
        !input.name ||
        !input.source_type ||
        !input.trust_level
      ) {
        throw new Error('Missing required fields')
      }

      const dataSource = {
        source_id: `src_mock_${Date.now()}`,
        name: input.name,
        source_type: input.source_type,
        base_url: input.base_url ?? null,
        license: input.license ?? null,
        trust_level: input.trust_level,
        description: input.description ?? null,
        status: 'active',
      }

      dataSources.unshift(dataSource)

      sendJson(response, 201, {
        success: true,
        data: dataSource,
        error: null,
        meta: createMeta('req_mock_source_created'),
      })
    } catch {
      sendJson(response, 400, {
        success: false,
        data: null,
        error: {
          code: 'VALIDATION_ERROR',
          message: '请求参数不合法',
        },
        meta: createMeta('req_mock_validation_error'),
      })
    }

    return
  }

  sendJson(response, 404, {
    success: false,
    data: null,
    error: {
      code: 'MOCK_ROUTE_NOT_FOUND',
      message: 'Mock 接口不存在',
    },
    meta: createMeta('req_mock_not_found'),
  })
})

server.listen(port, host, () => {
  console.log(
    `ARTIFEX Mock API running at http://${host}:${port}`,
  )
})
