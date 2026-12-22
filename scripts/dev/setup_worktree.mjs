// npm run setup:worktree, in a fresh `git worktree`: adds what git does not carry, so the checks run there.
//   .python-path, CLAUDE.local.md   copied from the main checkout
//   frontend/node_modules           npm ci
// Never copied: .env, htp.config.json and JobHunting/. A worktree has no keys and no real applications.
import { execFileSync, spawnSync } from 'node:child_process'
import { copyFileSync, existsSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = fileURLToPath(new URL('../..', import.meta.url))
const git = (...args) => execFileSync('git', args, { cwd: here, encoding: 'utf8' }).trim()
const main = dirname(resolve(here, git('rev-parse', '--git-common-dir')))

if (resolve(main) === resolve(here)) {
  console.log('This is the main checkout, not a worktree: nothing to set up.')
  process.exit(0)
}

for (const name of ['.python-path', 'CLAUDE.local.md']) {
  const from = join(main, name)
  const to = join(here, name)
  if (existsSync(to)) console.log(`kept     ${name}`)
  else if (existsSync(from)) {
    copyFileSync(from, to)
    console.log(`copied   ${name}`)
  } else console.log(`missing  ${name} (not in the main checkout either)`)
}

if (existsSync(join(here, 'frontend', 'node_modules'))) console.log('kept     frontend/node_modules')
else {
  console.log('installing frontend/node_modules...')
  // A copy of its own, not a link to the main one: removing a worktree must never reach into the main checkout.
  const npm = spawnSync('npm ci --prefer-offline --no-audit --no-fund', { cwd: join(here, 'frontend'), stdio: 'inherit', shell: true })
  if (npm.status !== 0) process.exit(npm.status ?? 1)
}
console.log('Ready: npm run check, npm --prefix frontend run test:e2e')
