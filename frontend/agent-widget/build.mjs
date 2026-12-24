import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { build } from 'esbuild'

const here = dirname(fileURLToPath(import.meta.url))
const output = resolve(process.argv[2] || 'dist-mcp/player.html')
const template = await readFile(resolve(here, 'player.html'), 'utf8')
const { outputFiles } = await build({
  entryPoints: [resolve(here, 'player.ts')],
  bundle: true,
  minify: true,
  format: 'iife',
  target: 'es2022',
  write: false,
  legalComments: 'inline',
})
const script = outputFiles[0].text.replace(/<\/script/gi, '<\\/script')
await mkdir(dirname(output), { recursive: true })
await writeFile(
  output,
  template.replace('<!-- PLAYER_SCRIPT -->', () => `<script>${script}</script>`),
)
