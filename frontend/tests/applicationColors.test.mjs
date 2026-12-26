import assert from 'node:assert/strict'
import test from 'node:test'
import colors from 'tailwindcss/colors'
import {
  blankStatusNonblankOutcome,
  outcomeColorBuckets,
  outcomeIllogicalNotApplied,
  resolveRowColors,
  rowColorStyle,
} from '../src/applicationColors.ts'

const row = (Outcome, Application_Status) => ({ Outcome, Application_Status })
const statuses = [
  'Applied', 'Not Applied', 'Initial Contact', 'AI Interview', 'Video Upload Request',
  'Recruiter-Screening', 'Technical Interview', 'Final Round', '', 'Custom status',
]

test('AI Interview or Video Upload Request is yellow for Pending, blank, or Early interest', () => {
  for (const status of ['AI Interview', 'Video Upload Request']) {
    for (const outcome of ['Pending', '', 'Early interest']) {
      const colorsFor = resolveRowColors(row(outcome, status))
      assert.equal(colorsFor.background, colors.yellow[100])
      assert.equal(colorsFor.hover, colors.yellow[200])
    }
  }
})

test('Initial Contact (Pending/blank) and legacy Early interest + Applied/blank stay blue-grey', () => {
  for (const outcome of ['Pending', '']) {
    const colorsFor = resolveRowColors(row(outcome, 'Initial Contact'))
    assert.equal(colorsFor.background, '#E8EEF6')
    assert.equal(colorsFor.hover, '#D8E2EF')
    assert.equal(colorsFor.foreground, '#52647A')
  }
  for (const status of ['Applied', '']) {
    const colorsFor = resolveRowColors(row('Early interest', status))
    assert.equal(colorsFor.background, '#E8EEF6')
    assert.equal(colorsFor.hover, '#D8E2EF')
    assert.equal(colorsFor.foreground, '#52647A')
  }
})

test('Not Applied never sets row color; other Early interest statuses keep theirs', () => {
  assert.equal(resolveRowColors(row('Early interest', 'Not Applied')).background, colors.white)
  assert.equal(resolveRowColors(row('Pending', 'Not Applied')).background, colors.white)
  for (const [status, expected] of [
    ['Recruiter-Screening', colors.sky[100]],
    ['Technical Interview', colors.orange[100]],
    ['Final Round', colors.violet[100]],
    ['Custom status', colors.white],
  ]) {
    assert.equal(resolveRowColors(row('Early interest', status)).background, expected)
  }
})

test('final outcomes continue to override every status, including light links on Withdrawn', () => {
  for (const status of statuses) {
    assert.equal(resolveRowColors(row('Withdrawn', status)).background, colors.slate[600])
    assert.equal(rowColorStyle(row('Withdrawn', status))['--application-row-link'], colors.indigo[100])
    assert.deepEqual(resolveRowColors(row('Role Closed', status)), resolveRowColors(row('Withdrawn', status)))
    assert.equal(resolveRowColors(row('Rejected', status)).background, colors.red[100])
    assert.equal(resolveRowColors(row('Ghosted', status)).background, colors.stone[300])
    assert.equal(resolveRowColors(row('Ghosted', status)).hover, colors.stone[400])
    for (const outcome of ['Offer', 'Accepted']) {
      assert.equal(resolveRowColors(row(outcome, status)).background, colors.emerald[100])
    }
  }
})

test('mixed outcomes split into the correct colors and keep all application counts', () => {
  const rows = [
    row('Early interest', 'Applied'), row('Early interest', 'Applied'),
    row('Early interest', 'Technical Interview'),
    row('Early interest', 'AI Interview'),
    row('Pending', 'AI Interview'),
    row('Pending', 'Not Applied'), row('Pending', 'Applied'),
  ]
  const buckets = outcomeColorBuckets(rows)
  assert.equal(buckets.reduce((sum, bucket) => sum + bucket.n, 0), rows.length)
  assert.deepEqual(buckets.map(({ label, n, color }) => ({ label, n, color })), [
    { label: 'Early interest — Applied', n: 2, color: '#E8EEF6' },
    { label: 'Pending — Applied / Not Applied', n: 2, color: colors.white },
    { label: 'Early interest — AI Interview', n: 1, color: colors.yellow[100] },
    { label: 'Early interest — Technical Interview', n: 1, color: colors.orange[100] },
    { label: 'Pending — AI Interview', n: 1, color: colors.yellow[100] },
  ])
})

test('Rejected is plain for Applied and split by status for all other rejections', () => {
  const rejected = ['Applied', 'Applied', 'AI Interview', 'AI Interview', 'Final Round', '']
  const buckets = outcomeColorBuckets(rejected.map(status => row('Rejected', status)))
  assert.deepEqual(Object.fromEntries(buckets.map(({ label, n }) => [label, n])), {
    Rejected: 2, 'Rejected — AI Interview': 2, 'Rejected — Final Round': 1, 'Rejected — No status': 1,
  })
  assert.equal(outcomeColorBuckets([row('Rejected', 'Custom status')])[0].label, 'Rejected — Custom status')
})

test('row backgrounds and aggregated chart fills agree for every supported combination', () => {
  const outcomes = ['Pending', '', 'Early interest', 'Some interest', 'Ghosted', 'Withdrawn', 'Role Closed', 'Rejected', 'Offer', 'Accepted', 'Custom outcome']
  const rows = outcomes.flatMap((outcome) => statuses.map((status) => row(outcome, status)))
  rows.push(null, undefined, {})
  const rowCounts = new Map()
  for (const application of rows) {
    const color = rowColorStyle(application)['--application-row-bg']
    rowCounts.set(color, (rowCounts.get(color) ?? 0) + 1)
  }
  const buckets = outcomeColorBuckets(rows)
  const chartCounts = new Map()
  for (const bucket of buckets) chartCounts.set(bucket.color, (chartCounts.get(bucket.color) ?? 0) + bucket.n)
  assert.deepEqual(chartCounts, rowCounts)
  assert.equal(new Set(buckets.map((bucket) => bucket.key)).size, buckets.length)
  assert.equal(buckets.reduce((sum, bucket) => sum + bucket.n, 0), rows.length)
  assert.equal(resolveRowColors(row('Custom outcome', 'Technical Interview')).background, colors.white)
})

test('legacy outcomes merge, but Offer and Accepted remain distinct outcomes with the same color', () => {
  const buckets = outcomeColorBuckets([
    row('Some interest', 'Applied'), row('Early interest', 'Applied'),
    row('Offer', 'Applied'), row('Offer', 'Final Round'), row('Accepted', 'Final Round'),
  ])
  assert.equal(buckets.find((bucket) => bucket.label === 'Early interest').n, 2)
  assert.equal(buckets.find((bucket) => bucket.label === 'Offer').n, 2)
  assert.equal(buckets.find((bucket) => bucket.label === 'Accepted').n, 1)
  assert.equal(buckets.length, 3)
  assert.deepEqual(outcomeColorBuckets([]), [])
})

test('changing a status updates both the row background and chart fill', () => {
  const application = row('Early interest', 'Applied')
  const initial = outcomeColorBuckets([application])[0].color
  application.Application_Status = 'Technical Interview'
  const updated = outcomeColorBuckets([application])[0].color
  assert.notEqual(updated, initial)
  assert.equal(updated, rowColorStyle(application)['--application-row-bg'])
  assert.equal(updated, colors.orange[100])
})

test('outcomeIllogicalNotApplied flags Not Applied with non-Pending non-Withdrawn outcomes', () => {
  assert.equal(outcomeIllogicalNotApplied(row('Early interest', 'Not Applied')), true)
  assert.equal(outcomeIllogicalNotApplied(row('Rejected', 'Not Applied')), true)
  assert.equal(outcomeIllogicalNotApplied(row('Offer', 'Not Applied')), true)
  assert.equal(outcomeIllogicalNotApplied(row('Pending', 'Not Applied')), false)
  assert.equal(outcomeIllogicalNotApplied(row('Withdrawn', 'Not Applied')), false)
  assert.equal(outcomeIllogicalNotApplied(row('Role Closed', 'Not Applied')), false)
  assert.equal(outcomeIllogicalNotApplied(row('', 'Not Applied')), false)
  assert.equal(outcomeIllogicalNotApplied(row('Early interest', 'Applied')), false)
})

test('blankStatusNonblankOutcome flags blank status with a set outcome', () => {
  assert.equal(blankStatusNonblankOutcome(row('Pending', '')), true)
  assert.equal(blankStatusNonblankOutcome(row('Early interest', null)), true)
  assert.equal(blankStatusNonblankOutcome(row('', '')), false)
  assert.equal(blankStatusNonblankOutcome(row('', 'Applied')), false)
  assert.equal(blankStatusNonblankOutcome(row('Pending', 'Applied')), false)
})
