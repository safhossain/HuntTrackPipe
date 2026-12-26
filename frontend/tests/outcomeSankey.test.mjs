import assert from 'node:assert/strict'
import test from 'node:test'
import { buildOutcomeSankey, classifyStage, layoutOutcomeSankey } from '../src/outcomeSankey.ts'

const app = (status, outcome, stages = []) => ({
  row: { Application_Status: status, Outcome: outcome },
  stages,
})

test('empty input produces an empty graph and layout', () => {
  const g = buildOutcomeSankey([])
  assert.equal(g.total, 0)
  assert.deepEqual(g.nodes, [])
  assert.deepEqual(g.links, [])
  const l = layoutOutcomeSankey(g)
  assert.deepEqual(l.nodes, [])
  assert.deepEqual(l.links, [])
})

test('cold applications stop at Col 1 and conserve total count', () => {
  const g = buildOutcomeSankey([
    app('Applied', 'Ghosted'),
    app('Applied', 'Ghosted'),
    app('Applied', 'Rejected'),
    app('Applied', 'Pending'),
    app('Applied', 'Withdrawn'),
    app('Applied', 'Role Closed'),
    app('Not Applied', 'Pending'),
  ])
  assert.equal(g.total, 7)
  const byId = Object.fromEntries(g.nodes.map((n) => [n.id, n]))
  assert.equal(byId.applications.count, 7)
  assert.equal(byId.ghosted.count, 2)
  assert.equal(byId.rejected_early.count, 1)
  assert.equal(byId.pending_early.count, 1)
  assert.equal(byId.withdrawn_early.count, 2)
  assert.equal(byId.not_applied.count, 1)
  assert.equal(byId.traction, undefined)
})

test('progressed applications travel further right by depth with skip-column links', () => {
  const g = buildOutcomeSankey([
    app('Applied', 'Ghosted'),
    app('Video Upload Request', 'Rejected'),
    app('Recruiter-Screening', 'Rejected'),
    app('Technical Interview', 'Rejected'),
    app('Final Round', 'Pending'),
  ])
  const byId = Object.fromEntries(g.nodes.map((n) => [n.id, n]))
  assert.equal(byId.traction.count, 4)
  assert.ok(byId.async_screen.col < byId.recruiter.col)
  assert.ok(byId.recruiter.col < byId.technical.col)
  assert.ok(byId.technical.col < byId.final_round.col)

  // Each rejection sits one column right of the stage it exited from (not lumped with cold Rejected).
  assert.equal(byId.rejected_early, undefined)
  assert.equal(byId[`no_offer_c${byId.async_screen.col + 1}`].count, 1)
  assert.equal(byId[`no_offer_c${byId.recruiter.col + 1}`].count, 1)
  assert.equal(byId[`no_offer_c${byId.technical.col + 1}`].count, 1)
  assert.equal(byId[`active_c${byId.final_round.col + 1}`].count, 1)
})

test('recorded stage history traces multi-step paths across columns', () => {
  const g = buildOutcomeSankey([
    app('Final Round', 'Pending', [
      { stage: 'Video Upload Request', date: '2026-11-18' },
      { stage: 'Recruiter-Screening', date: '2026-11-22' },
      { stage: 'Technical Interview', date: '2026-12-01' },
      { stage: 'Final Round', date: '2026-12-10' },
    ]),
    app('Final Round', 'Accepted', [
      { stage: 'Recruiter-Screening' },
      { stage: 'Final Round' },
    ]),
  ])
  const linkIds = new Set(g.links.map((l) => l.id))
  assert.ok(linkIds.has('traction->async_screen'))
  assert.ok(linkIds.has('async_screen->recruiter'))
  assert.ok(linkIds.has('recruiter->technical'))
  assert.ok(linkIds.has('technical->final_round'))
  // Second app skipped Technical and went straight to Final Round -> Offer -> Accepted
  assert.ok(linkIds.has('traction->recruiter'))
  assert.ok(linkIds.has('recruiter->final_round'))
  assert.ok(linkIds.has('final_round->offer'))
  assert.ok(linkIds.has('offer->accepted'))
})

test('Initial Contact and legacy Early interest route through Got Traction', () => {
  const g = buildOutcomeSankey([
    app('Initial Contact', 'Pending'),
    app('Applied', 'Early interest'),
  ])
  const byId = Object.fromEntries(g.nodes.map((n) => [n.id, n]))
  assert.equal(byId.traction.count, 2)
  assert.equal(byId.initial_contact.count, 2)
  assert.equal(byId[`active_c${byId.initial_contact.col + 1}`].count, 2)
})

test('layout keeps every node within bounds and gives small branches readable height', () => {
  const rows = [
    ...Array.from({ length: 80 }, () => app('Applied', 'Ghosted')),
    ...Array.from({ length: 40 }, () => app('Applied', 'Rejected')),
    app('Technical Interview', 'Rejected'),
    app('Final Round', 'Pending'),
  ]
  const layout = layoutOutcomeSankey(buildOutcomeSankey(rows), { width: 960, height: 320 })
  assert.equal(layout.total, 122)
  for (const n of layout.nodes) {
    assert.ok(n.x >= 0 && n.x + n.w <= layout.width, `${n.id} x out of bounds`)
    assert.ok(n.y >= 0 && n.y + n.h <= layout.height, `${n.id} y out of bounds`)
    assert.ok(n.h >= 3, `${n.id} too thin: ${n.h}`)
  }
  for (const l of layout.links) {
    assert.ok(l.d.startsWith('M ') && l.d.endsWith(' Z'))
  }
})

test('classifyStage buckets async, live, and unknown stages cleanly', () => {
  assert.equal(classifyStage('AI Interview'), 'async_screen')
  assert.equal(classifyStage('Audio Upload Request'), 'async_screen')
  assert.equal(classifyStage('Recruiter-Screening'), 'recruiter')
  assert.equal(classifyStage('Technical Interview'), 'technical')
  assert.equal(classifyStage('Final Round'), 'final_round')
  assert.equal(classifyStage('Initial Contact'), 'initial_contact')
  assert.equal(classifyStage('Applied'), null)
  assert.equal(classifyStage('Mystery Stage'), 'other_stage')
})
