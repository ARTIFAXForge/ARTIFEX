import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

export default defineConfig({
  plugins: [react()],
  test: {
    environment: 'jsdom',
    include: ['src/**/*.test.tsx'],
    setupFiles: ['./src/test/timezone.ts', './src/test/setup.ts'],
    clearMocks: true,
    restoreMocks: true,
  },
})
