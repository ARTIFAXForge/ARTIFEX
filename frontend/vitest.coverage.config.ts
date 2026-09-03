import { fileURLToPath } from 'node:url'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

const nodeTestCompatibilityModule = fileURLToPath(
  new URL('./src/test/nodeTestCompat.ts', import.meta.url),
)

export default defineConfig({
  plugins: [react()],
  test: {
    coverage: {
      provider: 'v8',
      include: ['src/**/*.ts', 'src/**/*.tsx'],
      exclude: [
        'src/**/*.test.ts',
        'src/**/*.test.tsx',
        'src/**/*.d.ts',
        'src/test/**',
      ],
      reporter: ['text-summary', 'json-summary', 'lcov'],
      reportsDirectory: 'coverage',
      reportOnFailure: true,
      thresholds: {
        lines: 60,
        branches: 60,
        functions: 60,
        statements: 60,
      },
    },
    projects: [
      {
        resolve: {
          alias: {
            'node:test': nodeTestCompatibilityModule,
          },
        },
        test: {
          name: 'unit',
          include: ['src/**/*.test.ts'],
          // These two files are still executed by test:coverage:node. The mock
          // contract exercises mocks/server.mjs rather than production src;
          // appSurface intentionally observes Node's non-DEV import.meta env.
          exclude: [
            'src/api/mockContract.test.ts',
            'src/components/navigation/appSurface.test.ts',
          ],
          environment: 'node',
          setupFiles: ['./src/test/timezone.ts'],
          testTimeout: 15_000,
        },
      },
      {
        test: {
          name: 'components',
          include: ['src/**/*.test.tsx'],
          environment: 'jsdom',
          setupFiles: ['./src/test/timezone.ts', './src/test/setup.ts'],
          clearMocks: true,
          restoreMocks: true,
        },
      },
    ],
  },
})
