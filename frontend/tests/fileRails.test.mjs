import assert from 'node:assert/strict'
import test from 'node:test'
import {
  emptyRailOverrides,
  existingConversions,
  liveSource,
  pruneRailOverrides,
  railWarnings,
  recommendedIds,
  resolvedChecked,
  toggleRailOverride,
  unconvertedNonPdfCount,
  warningForCheckbox,
} from '../src/fileRails.ts'

const inp = (id, index, file, doc_type = 'Resume', extra = {}) => ({
  id,
  index,
  file,
  doc_type,
  source_id: null,
  converted_format: null,
  ...extra,
})

test('standalone inputs default checked across all three rails (except untyped in finals)', () => {
  const inputs = [
    inp('a', 0, '0_resume.docx', 'Resume'),
    inp('b', 1, '1_notes.txt', null),
    inp('c', 2, '2_transcript.pdf', 'Transcript'),
  ]
  const checked = resolvedChecked(inputs, emptyRailOverrides())
  assert.deepEqual([...checked.finals], ['a', 'c'])
  assert.deepEqual([...checked.combine], ['a', 'b', 'c'])
  assert.deepEqual([...checked.remove], ['a', 'b', 'c'])
  assert.deepEqual(railWarnings(inputs, checked), [])
})

test('converted PDF replaces its non-PDF source in finals and combine recommendations', () => {
  const inputs = [
    inp('a', 0, '0_resume.docx', 'Resume'),
    inp('a_pdf', 1, '1_resume.pdf', 'Resume', { source_id: 'a', converted_format: 'pdf' }),
    inp('b', 2, '2_transcript.pdf', 'Transcript'),
  ]
  const checked = resolvedChecked(inputs, emptyRailOverrides())
  assert.deepEqual([...checked.finals], ['a_pdf', 'b'])
  assert.deepEqual([...checked.combine], ['a_pdf', 'b'])
  assert.deepEqual([...checked.remove], ['a', 'a_pdf', 'b'])
  assert.equal(unconvertedNonPdfCount(inputs), 0)
  assert.deepEqual(railWarnings(inputs, checked), [])
})

test('derived non-PDF from a PDF source stays unchecked in finals and combine', () => {
  const inputs = [
    inp('p', 0, '0_doc.pdf', 'Resume'),
    inp('p1', 1, '1_doc_p1.png', 'Resume', { source_id: 'p', converted_format: 'png' }),
    inp('p2', 2, '2_doc_p2.png', 'Resume', { source_id: 'p', converted_format: 'png' }),
  ]
  const checked = resolvedChecked(inputs, emptyRailOverrides())
  assert.deepEqual([...checked.finals], ['p'])
  assert.deepEqual([...checked.combine], ['p'])
  assert.deepEqual([...checked.remove], ['p', 'p1', 'p2'])
  assert.equal(unconvertedNonPdfCount(inputs), 0)
  assert.deepEqual(Object.keys(existingConversions(inputs[0], inputs)), ['png'])
  assert.equal(liveSource(inputs[1], inputs)?.id, 'p')
})

test('unrelated files sharing a doc_type both stay checked without warnings', () => {
  const inputs = [
    inp('t1', 0, '0_TMU_Transcript.pdf', 'Transcript'),
    inp('t2', 1, '1_GBC_Transcript.pdf', 'Transcript'),
  ]
  const checked = resolvedChecked(inputs, emptyRailOverrides())
  assert.deepEqual([...checked.finals], ['t1', 't2'])
  assert.deepEqual([...checked.combine], ['t1', 't2'])
  assert.deepEqual(railWarnings(inputs, checked), [])
})

test('manually checking both source and derived copy triggers amber warnings and allows override', () => {
  const inputs = [
    inp('a', 0, '0_resume.docx', 'Resume'),
    inp('a_pdf', 1, '1_resume.pdf', 'Resume', { source_id: 'a', converted_format: 'pdf' }),
  ]
  let overrides = emptyRailOverrides()
  overrides = toggleRailOverride(inputs, overrides, 'combine', 'a')
  overrides = toggleRailOverride(inputs, overrides, 'finals', 'a')
  const checked = resolvedChecked(inputs, overrides)
  assert.deepEqual([...checked.combine], ['a', 'a_pdf'])
  assert.deepEqual([...checked.finals], ['a', 'a_pdf'])

  const warnings = railWarnings(inputs, checked)
  assert.equal(warnings.length, 2)
  assert.match(warningForCheckbox(warnings, 'combine', 'a') ?? '', /pages will be duplicated/)
  assert.equal(warningForCheckbox(warnings, 'combine', 'a_pdf'), null)
  assert.match(warningForCheckbox(warnings, 'finals', 'a') ?? '', /separate final files/)

  // Toggling back clears the override cleanly.
  overrides = toggleRailOverride(inputs, overrides, 'combine', 'a')
  assert.deepEqual(overrides.combine, {})
})

test('swapping finals from derived PDF to source DOCX produces no warning, while combine warns gently', () => {
  const inputs = [
    inp('a', 0, '0_resume.docx', 'Resume'),
    inp('a_pdf', 1, '1_resume.pdf', 'Resume', { source_id: 'a', converted_format: 'pdf' }),
  ]
  let overrides = emptyRailOverrides()
  overrides = toggleRailOverride(inputs, overrides, 'finals', 'a_pdf')
  overrides = toggleRailOverride(inputs, overrides, 'finals', 'a')
  overrides = toggleRailOverride(inputs, overrides, 'combine', 'a_pdf')
  overrides = toggleRailOverride(inputs, overrides, 'combine', 'a')
  const checked = resolvedChecked(inputs, overrides)
  assert.deepEqual([...checked.finals], ['a'])
  assert.deepEqual([...checked.combine], ['a'])

  const warnings = railWarnings(inputs, checked)
  assert.equal(warnings.filter((w) => w.rail === 'finals').length, 0)
  assert.equal(warnings.filter((w) => w.rail === 'combine').length, 1)
  assert.match(warnings[0].message, /already has a converted PDF/)
})

test('pruning overrides drops deleted IDs and overrides that match new recommendations', () => {
  const before = [
    inp('a', 0, '0_resume.docx', 'Resume'),
    inp('a_pdf', 1, '1_resume.pdf', 'Resume', { source_id: 'a', converted_format: 'pdf' }),
  ]
  let overrides = toggleRailOverride(before, emptyRailOverrides(), 'combine', 'a')
  assert.deepEqual(overrides.combine, { a: true })

  // After deleting a_pdf, 'a' is recommended again -> its override should be pruned cleanly.
  const after = [inp('a', 0, '0_resume.docx', 'Resume')]
  overrides = pruneRailOverrides(after, overrides)
  assert.deepEqual(overrides.combine, {})
  assert.deepEqual([...recommendedIds(after).combine], ['a'])
})
