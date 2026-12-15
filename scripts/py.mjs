// Run this machine's Python without putting its path in git.
// Order: HTP_PYTHON env var, then the first line of .python-path (gitignored), then `python` on PATH.
//   node scripts/py.mjs -m pytest   (package.json: npm run py -- -m pytest)
import { spawn } from 'node:child_process'
import { existsSync, readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

const pathFile = fileURLToPath(new URL('../.python-path', import.meta.url))
const fromFile = existsSync(pathFile) ? readFileSync(pathFile, 'utf8').split(/\r?\n/)[0].trim() : ''
const python = process.env.HTP_PYTHON || fromFile || 'python'

const child = spawn(python, process.argv.slice(2), { stdio: 'inherit' })
// Ctrl+C reaches the child directly (same console); just wait for it to exit.
for (const signal of ['SIGINT', 'SIGTERM', 'SIGBREAK']) process.on(signal, () => {})
child.on('error', (err) => {
  console.error(`Could not start Python (${python}): ${err.message}. Set HTP_PYTHON or write its path to .python-path.`)
  process.exit(1)
})
child.on('exit', (code, signal) => process.exit(code ?? (signal ? 1 : 0)))
