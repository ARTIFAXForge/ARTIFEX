import { execFileSync } from 'node:child_process'
import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

type VersionTimestamp = {
  source: 'build' | 'commit'
  value: string
}

function resolveVersionTimestamp(
  configuredCommitTime: string | undefined,
): VersionTimestamp {
  const configuredValue = configuredCommitTime?.trim()

  if (configuredValue) {
    return { source: 'commit', value: configuredValue }
  }

  try {
    const commitTime = execFileSync(
      'git',
      ['log', '-1', '--format=%cI'],
      {
        cwd: process.cwd(),
        encoding: 'utf8',
        stdio: ['ignore', 'pipe', 'ignore'],
      },
    ).trim()

    if (commitTime) {
      return { source: 'commit', value: commitTime }
    }
  } catch {
    // Source archives and some deployment images do not include Git metadata.
  }

  return { source: 'build', value: new Date().toISOString() }
}

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const versionTimestamp = resolveVersionTimestamp(
    env.ARTIFEX_COMMIT_TIME,
  )
  const securityHeaders = {
    'Referrer-Policy': 'no-referrer',
  }

  return {
    define: {
      'import.meta.env.VITE_ARTIFEX_VERSION_TIME': JSON.stringify(
        versionTimestamp.value,
      ),
      'import.meta.env.VITE_ARTIFEX_VERSION_TIME_SOURCE': JSON.stringify(
        versionTimestamp.source,
      ),
    },
    plugins: [react(), tailwindcss()],
    server: {
      headers: securityHeaders,
      proxy: {
        '/api': {
          target:
            env.ARTIFEX_API_PROXY_TARGET ??
            'http://127.0.0.1:8000',
          changeOrigin: true,
          // The Agent event stream is a WebSocket on the same prefix. Keep the
          // browser-facing Host on WS upgrades because the API validates that
          // Origin and Host belong to the same origin.
          ws: true,
          configure: (proxy) => {
            proxy.on('proxyReqWs', (proxyReq, request) => {
              const host = request.headers.host
              if (host) proxyReq.setHeader('Host', host)
            })
          },
        },
      },
    },
    preview: {
      headers: securityHeaders,
    },
  }
})
