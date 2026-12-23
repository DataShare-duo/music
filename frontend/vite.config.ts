import { execFileSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vitest/config'
import vue from '@vitejs/plugin-vue'
import type { Plugin } from 'vite'

const browserExtension: Plugin = {
  name: 'tingjian-browser-extension',
  apply: 'build',
  generateBundle() {
    const directory = fileURLToPath(new URL('./browser-extension', import.meta.url))
    const source = execFileSync('tar', ['-czf', '-', '-C', directory, 'manifest.json', 'search.js'])
    this.emitFile({ type: 'asset', fileName: 'local-search/extension.tar.gz', source })
  },
}

export default defineConfig(({ mode }) => ({
  plugins: mode === 'public' ? [vue(), browserExtension] : [vue()],
  server: { proxy: { '/api': 'http://127.0.0.1:8000' } },
  test: { environment: 'jsdom', globals: true, include: ['src/**/*.test.ts'] },
}))
