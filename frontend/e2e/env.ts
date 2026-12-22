// Where this test run lives. Every run gets its own free ports, sandbox data and results folder, so several
// can go at once (other agents, other worktrees, `npm run dev` and `npm run sandbox` too).
import { existsSync, readdirSync, rmSync } from 'node:fs'
import { createServer, type AddressInfo } from 'node:net'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

interface Run { pid: number; ui: number; api: number; fake: number }

const RESULTS = fileURLToPath(new URL('../test-results', import.meta.url))
const sandboxDir = (pid: number | string) => path.join(os.tmpdir(), `htp_e2e_${pid}`)

/** Free ports, all held open until every one is known so none is handed out twice. */
async function freePorts(count: number): Promise<number[]> {
  const servers = Array.from({ length: count }, () => createServer())
  await Promise.all(servers.map((s) => new Promise<void>((ok, fail) => s.once('error', fail).listen(0, 'localhost', ok))))
  const ports = servers.map((s) => (s.address() as AddressInfo).port)
  await Promise.all(servers.map((s) => new Promise((ok) => s.close(ok))))
  return ports
}

function alive(pid: number): boolean {
  try {
    process.kill(pid, 0) // signal 0 only asks whether the process exists
    return true
  } catch (e) {
    return (e as NodeJS.ErrnoException).code === 'EPERM'
  }
}

/** Runs are named after their process, so what finished runs left behind can be told apart from a live one's. */
function removeFinishedRuns() {
  const remove = (dir: string) => rmSync(dir, { recursive: true, force: true, maxRetries: 2 })
  const finished = (name: string, prefix: string) => {
    const pid = name.startsWith(prefix) ? name.slice(prefix.length) : ''
    return /^\d+$/.test(pid) && !alive(Number(pid))
  }
  for (const name of readdirSync(os.tmpdir())) {
    const dir = path.join(os.tmpdir(), name)
    // Only folders the sandbox marked as its own (scripts/dev/sandbox.py MARKER).
    if (finished(name, 'htp_e2e_') && existsSync(path.join(dir, '.htp-sandbox'))) remove(dir)
  }
  if (!existsSync(RESULTS)) return
  for (const name of readdirSync(RESULTS)) if (finished(name, 'run-')) remove(path.join(RESULTS, name))
}

async function newRun(): Promise<Run> {
  try {
    removeFinishedRuns()
  } catch {
    // A file still open somewhere: the next run gets it.
  }
  const [ui, api, fake] = await freePorts(3)
  return { pid: process.pid, ui, api, fake }
}

// Playwright's worker processes load this file too; they inherit the first process's choice.
process.env.HTP_E2E_RUN ??= JSON.stringify(await newRun())
export const RUN = JSON.parse(process.env.HTP_E2E_RUN) as Run

export const UI_URL = `http://localhost:${RUN.ui}`
export const SANDBOX_DIR = sandboxDir(RUN.pid)
/** Server output, instead of between the test results. */
export const SERVER_LOG = path.join(RESULTS, `run-${RUN.pid}`, 'server.log')
/** Traces and screenshots of failed tests; Playwright empties it when a run starts. */
export const ARTIFACTS_DIR = path.join(RESULTS, `run-${RUN.pid}`, 'failures')
/** Excel's owner file: its presence means "the tracker is open". */
export const LOCK_FILE = path.join(SANDBOX_DIR, 'Applications', '~$job_application_tracker.xlsx')
