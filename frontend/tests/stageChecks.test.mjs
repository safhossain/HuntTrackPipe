import assert from 'node:assert/strict'
import test from 'node:test'
import { stageStatusMismatch, stageWarnings } from '../src/stageChecks.ts'

test('empty stage history produces no warnings', () => {
  assert.equal(stageStatusMismatch([], 'Applied'), null)
  assert.deepEqual(stageWarnings([], 'Applied', '2026-11-01'), [])
  assert.deepEqual(stageWarnings(null, 'Not Applied'), [])
})

test('matching latest stage and monotonic dates produce no warnings', () => {
  const stages = [
    { stage: 'Recruiter-Screening', date: '2026-12-15' },
    { stage: 'Technical Interview', date: '2026-12-24' },
    { stage: 'Final Round', date: '2026-12-30' },
  ]
  assert.equal(stageStatusMismatch(stages, 'Final Round'), null)
  assert.deepEqual(stageWarnings(stages, 'Final Round', '2026-11-16'), [])
})

test('flags Application_Status mismatch against latest stage', () => {
  const stages = [{ stage: 'Recruiter-Screening', date: '2026-11-10' }]
  assert.match(stageStatusMismatch(stages, 'Applied'), /Application Status is "Applied"/)
  assert.match(stageStatusMismatch(stages, 'Not Applied'), /Application Status is "Not Applied"/)
  assert.match(stageStatusMismatch(stages, 'Technical Interview'), /does not match the latest stage/)
})

test('flags dates earlier than Applied_Date, backward dates, and backward stage tiers', () => {
  const stages = [
    { stage: 'Final Round', date: '2026-11-20' },
    { stage: 'Recruiter-Screening', date: '2026-11-10' },
  ]
  const warnings = stageWarnings(stages, 'Recruiter-Screening', '2026-11-15')
  const kinds = warnings.map((w) => w.kind)
  assert.deepEqual(kinds, ['before_applied', 'date_order', 'tier_order'])
})
