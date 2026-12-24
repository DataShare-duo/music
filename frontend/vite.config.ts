import { execFileSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vitest/config'
import vue from '@vitejs/plugin-vue'
import { zipSync, type Zippable } from 'fflate'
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

const agentDownloads: Plugin = {
  name: 'tingjian-agent-downloads',
  apply: 'build',
  generateBundle() {
    const skill = 'skills/tingjian-music/SKILL.md'
    const paths = ['plugin.json', '.codex-plugin/plugin.json', 'mcp.json', skill]
    const files = Object.fromEntries(
      paths.map((path) => [
        path,
        readFileSync(fileURLToPath(new URL('./agent-plugin/' + path, import.meta.url))),
      ]),
    )
    this.emitFile({ type: 'asset', fileName: skill, source: files[skill]! })
    this.emitFile({ type: 'asset', fileName: 'SKILL.md', source: files[skill]! })
    const plugin: Zippable = {}
    for (const path of paths) {
      plugin['tingjian-music/plugins/tingjian-music/' + path] = [
        files[path]!,
        { mtime: new Date(2020, 0, 1) },
      ]
    }
    plugin['tingjian-music/.agents/plugins/marketplace.json'] = [
      readFileSync(fileURLToPath(new URL('./agent-plugin/marketplace.json', import.meta.url))),
      { mtime: new Date(2020, 0, 1) },
    ]
    this.emitFile({
      type: 'asset',
      fileName: 'agents/tingjian-music.zip',
      source: zipSync(plugin),
    })
  },
}

export default defineConfig(({ mode }) => ({
  plugins: mode === 'public' ? [vue(), browserExtension, agentDownloads] : [vue()],
  server: { proxy: { '/api': 'http://127.0.0.1:8000' } },
  test: { environment: 'jsdom', globals: true, include: ['src/**/*.test.ts'] },
}))
