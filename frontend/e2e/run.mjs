// npm run test:e2e: every browser test in Edge and in Firefox, in three runs side by side, each with its own sandbox.
// Five were tried on a 12-thread laptop: not faster, and overloaded enough for tests to time out.
// With arguments it is a single plain Playwright run, e.g. `npm --prefix frontend run test:e2e -- -g calendar --project=firefox`.
import { spawnSync } from 'node:child_process'
import { existsSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { defaultJobs, runAll } from '../../scripts/parallel.mjs'

const frontend = fileURLToPath(new URL('..', import.meta.url))
const playwright = ['node_modules/@playwright/test/cli.js', 'test']
const args = process.argv.slice(2)

const firefoxInstalled = process.platform !== 'win32'
  || [process.env.ProgramFiles, process.env['ProgramFiles(x86)'], process.env.LOCALAPPDATA]
    .some((dir) => dir && existsSync(join(dir, 'Mozilla Firefox', 'firefox.exe')))

if (args.length) {
  process.exitCode = spawnSync(process.execPath, [...playwright, ...args], { cwd: frontend, stdio: 'inherit' }).status ?? 1
} else {
  const parts = (name, project, count) => Array.from({ length: count }, (_, i) => ({
    name: `${name} ${i + 1}/${count}`,
    command: process.execPath,
    args: [...playwright, `--project=${project}`, `--shard=${i + 1}/${count}`],
    cwd: frontend,
    summary: /^ +\d+ (failed|passed).*$/m,
  }))
  const runs = parts('Edge', 'edge', 1)
  if (firefoxInstalled) runs.push(...parts('Firefox', 'firefox', 2)) // Playwright drives it more slowly
  else console.log('SKIPPED: Firefox is not installed, so its tests did not run.')
  process.exitCode = await runAll(runs, Math.min(runs.length, defaultJobs()))
}
