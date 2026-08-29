import js from '@eslint/js'
import globals from 'globals'
import reactHooks from 'eslint-plugin-react-hooks'
import reactRefresh from 'eslint-plugin-react-refresh'
import tseslint from 'typescript-eslint'
import { defineConfig, globalIgnores } from 'eslint/config'

export default defineConfig([
  globalIgnores(['dist', 'coverage']),
  {
    files: ['**/*.{ts,tsx}'],
    extends: [
      js.configs.recommended,
      tseslint.configs.recommended,
      reactHooks.configs.flat.recommended,
      reactRefresh.configs.vite,
    ],
    languageOptions: {
      globals: globals.browser,
    },
  },
  /*
   * 图谱重构期的体量 ratchet 基线：只作用于图谱表层，全部是 warn 而非 error。
   * 目的是让拆分过程中的规模回退可见，而不是立刻把 CI 卡死；
   * 重构收尾时把这些阈值提到 error。
   */
  {
    files: ['src/components/graph/**/*.{ts,tsx}', 'src/features/graphs/**/*.{ts,tsx}'],
    rules: {
      'max-lines': ['warn', { max: 400, skipBlankLines: true, skipComments: true }],
      'max-lines-per-function': [
        'warn',
        { max: 120, skipBlankLines: true, skipComments: true },
      ],
      complexity: ['warn', 15],
      'max-depth': ['warn', 4],
    },
  },
])
