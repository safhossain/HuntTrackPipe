// Runs independent checks side by side: one line per check when it ends, the full output only of those that failed.
import { spawn } from 'node:child_process'
import { availableParallelism } from 'node:os'

/** Half the CPUs, so the machine stays usable and timing-sensitive tests stay reliable. HTP_JOBS overrides it. */
export const defaultJobs = () => Number(process.env.HTP_JOBS) || Math.max(2, Math.floor(availableParallelism() / 2))

const plain = (text) => text.replace(/\x1b\[[0-9;]*m/g, '')

function run({ name, command, args, cwd, summary }) {
  return new Promise((done) => {
    const started = Date.now()
    let output = ''
    const finish = (code) => {
      const ok = code === 0
      const seconds = ((Date.now() - started) / 1000).toFixed(1)
      const note = plain(output).match(summary)?.[0].trim() ?? ''
      console.log(`${ok ? 'ok  ' : 'FAIL'}  ${name.padEnd(28)} ${seconds.padStart(5)}s  ${note}`)
      done({ name, ok, output, note })
    }
    const child = spawn(command, args, { cwd, stdio: ['ignore', 'pipe', 'pipe'] })
    child.stdout.setEncoding('utf8').on('data', (d) => (output += d))
    child.stderr.setEncoding('utf8').on('data', (d) => (output += d))
    child.on('error', (e) => {
      output += `Could not start ${command}: ${e.message}\n`
    })
    child.on('close', (code) => finish(code ?? 1))
  })
}

/**
 * @param {{name: string, command: string, args: string[], cwd: string, summary: RegExp}[]} checks started in this
 *   order, so put the longest first; `summary` finds the line worth showing
 * @returns {Promise<number>} the exit code
 */
export async function runAll(checks, jobs = defaultJobs()) {
  const started = Date.now()
  const queue = [...checks]
  const results = []
  await Promise.all(Array.from({ length: jobs }, async () => {
    for (let check = queue.shift(); check; check = queue.shift()) results.push(await run(check))
  }))
  const failed = results.filter((r) => !r.ok)
  for (const r of failed) console.log(`\n===== ${r.name} =====\n${r.output.trimEnd()}`)
  const passed = results.reduce((n, r) => n + Number(r.note.match(/(\d+) passed|pass (\d+)/)?.slice(1).find(Boolean) ?? 0), 0)
  console.log(`\n${failed.length ? `FAILED: ${failed.map((r) => r.name).join(', ')}` : 'All checks passed'}`
    + ` (${passed} tests passed, ${((Date.now() - started) / 1000).toFixed(0)}s)`)
  return failed.length ? 1 : 0
}
