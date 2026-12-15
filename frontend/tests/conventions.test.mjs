// Frontend rules that used to live only in prose (Cursor rules), now checked.
// Each failure message says what to do instead.
import assert from 'node:assert/strict'
import { readdirSync, readFileSync } from 'node:fs'
import test from 'node:test'

const root = new URL('../', import.meta.url)
const read = (path) => readFileSync(new URL(path, root), 'utf8')
const views = readdirSync(new URL('src/views/', root)).filter((f) => f.endsWith('.vue'))
const vueFiles = [
  ...views.map((f) => `src/views/${f}`),
  ...readdirSync(new URL('src/components/', root)).filter((f) => f.endsWith('.vue')).map((f) => `src/components/${f}`),
  'src/App.vue',
]
const stripComments = (src) => src.replace(/<!--[\s\S]*?-->/g, '').replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '')

test('no chart library: dashboard charts are SVG and CSS', () => {
  const pkg = JSON.parse(read('package.json'))
  const deps = Object.keys({ ...pkg.dependencies, ...pkg.devDependencies })
  const charts = deps.filter((d) => /chart|^d3|echarts|plotly|highcharts|apex|vega|recharts/i.test(d))
  assert.deepEqual(charts, [], 'Draw charts with SVG/CSS in DashboardMetrics.vue instead of adding a chart library')
})

test('every view renders PageHeader, and every view except the dashboard passes back', () => {
  for (const file of views) {
    const src = stripComments(read(`src/views/${file}`))
    const headers = src.match(/<PageHeader\b[^>]*>/g) ?? []
    assert.ok(headers.length, `${file}: render <PageHeader> (it owns the title row and the single SyncDock)`)
    if (file === 'DashboardView.vue') continue
    for (const tag of headers) assert.match(tag, /\sback[\s/>]/, `${file}: pass back to PageHeader: ${tag}`)
  }
})

test('only PageHeader mounts the SyncDock', () => {
  for (const file of vueFiles) {
    if (file.endsWith('PageHeader.vue') || file.endsWith('SyncDock.vue')) continue
    assert.doesNotMatch(stripComments(read(file)), /<SyncDock\b/, `${file}: SyncDock belongs to PageHeader only`)
  }
})

test('editable dropdown columns come from /meta, not a hard-coded list', () => {
  for (const file of ['src/components/FieldInput.vue', 'src/components/SyncDock.vue']) {
    const src = stripComments(read(file))
    assert.match(src, /editable_option_columns/, `${file}: read app.meta.editable_option_columns`)
    assert.doesNotMatch(src, /['"](Applied_Through|Found_From)['"]/, `${file}: do not hard-code editable columns`)
  }
})

test('cleaned posting text is display and Copy all only', () => {
  // Create, duplicate detection and re-extract must send the raw paste.
  const allowed = [
    /^import .*cleanPostingText.* from '..\/utils'$/,
    /^const cleanedPosting = computed\(\(\) => cleanPostingText\(/,
    /navigator\.clipboard\.writeText\(cleanedPosting\.value\)/,
    /\{\{\s*cleanedPosting\s*\}\}/,
  ]
  for (const file of vueFiles) {
    read(file).split('\n').forEach((line, i) => {
      if (!/cleanedPosting|cleanPostingText/.test(line)) return
      assert.ok(allowed.some((re) => re.test(line.trim())), `${file}:${i + 1}: cleaned text may only be shown or copied: ${line.trim()}`)
    })
  }
  assert.doesNotMatch(read('src/api/client.ts'), /cleanPostingText/, 'client.ts must send raw posting text')
})

test('dev UI keeps port 5180 with strictPort and the /api proxy', () => {
  const vite = read('vite.config.ts')
  assert.match(vite, /HTP_UI_PORT \|\| 5180/)
  assert.match(vite, /strictPort: true/)
  assert.match(vite, /'\/api'/)
})
