// npm run check: every pytest file, the type check and the frontend unit tests, side by side.
// A new tests/test_*.py or frontend/tests/*.test.mjs is picked up by itself.
import { readdirSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { runAll } from './parallel.mjs'

const repo = fileURLToPath(new URL('..', import.meta.url))
const frontend = join(repo, 'frontend')
const node = process.execPath
const size = (file) => statSync(join(repo, file)).size

// A bigger file usually takes longer. The cache plugin is off because the processes would overwrite its one file.
const pytest = readdirSync(join(repo, 'tests'), { recursive: true })
  .filter((f) => /(^|[\\/])test_\w+\.py$/.test(f))
  .map((f) => join('tests', f))
  .sort((a, b) => size(b) - size(a))
  .map((file) => ({
    name: file.replaceAll('\\', '/'),
    command: node,
    args: ['scripts/py.mjs', '-m', 'pytest', '-q', file, '-p', 'no:cacheprovider'],
    cwd: repo,
    summary: /^.*\b(passed|failed|error)\b.*in [\d.]+s.*$/m,
  }))

const units = readdirSync(join(frontend, 'tests')).filter((f) => f.endsWith('.test.mjs')).map((f) => `tests/${f}`)

process.exitCode = await runAll([
  { name: 'typecheck', command: node, args: ['node_modules/vue-tsc/bin/vue-tsc.js', '-b'], cwd: frontend, summary: /error TS.*/ },
  ...pytest,
  { name: 'frontend unit tests', command: node, args: ['--test', ...units], cwd: frontend, summary: /pass \d+/ },
])
