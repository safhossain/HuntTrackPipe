// Run this machine's Python without putting its path in git.
// Order: HTP_PYTHON env var, then the first line of .python-path (gitignored), then repo .venv/, then `python` on PATH.
//   node scripts/py.mjs -m pytest   (package.json: npm run py -- -m pytest)
// The repo root goes first on PYTHONPATH, so a script saved anywhere (a temp dir too) can `import backend`.
// Piped or redirected output is UTF-8 (folder names like "Développeur" stay readable in logs and agent
// shells); a real console is unaffected, since Python writes to it through the console API.
import { spawn } from 'node:child_process'
import { existsSync, readFileSync } from 'node:fs'
import { delimiter, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const repo = fileURLToPath(new URL('..', import.meta.url))
const PYTHONPATH = [repo, process.env.PYTHONPATH].filter(Boolean).join(delimiter)

const pathFile = fileURLToPath(new URL('../.python-path', import.meta.url))
const fromFile = existsSync(pathFile) ? readFileSync(pathFile, 'utf8').split(/\r?\n/)[0].trim() : ''
const localVenv = [join(repo, '.venv', 'Scripts', 'python.exe'), join(repo, '.venv', 'bin', 'python')].find(existsSync) || ''
const python = process.env.HTP_PYTHON || fromFile || localVenv || 'python'

const child = spawn(python, process.argv.slice(2), { stdio: 'inherit', env: { ...process.env, PYTHONPATH, PYTHONIOENCODING: process.env.PYTHONIOENCODING || 'utf-8' } })
// Ctrl+C reaches the child directly (same console); just wait for it to exit.
for (const signal of ['SIGINT', 'SIGTERM', 'SIGBREAK']) process.on(signal, () => {})
child.on('error', (err) => {
  console.error(`Could not start Python (${python}): ${err.message}. Set HTP_PYTHON or write its path to .python-path.`)
  process.exit(1)
})
child.on('exit', (code, signal) => process.exit(code ?? (signal ? 1 : 0)))
