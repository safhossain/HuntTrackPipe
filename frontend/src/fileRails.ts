/**
 * Pure selection, provenance, and warning logic for the Files tab's vertical action rails
 * (Make finals, Combine -> PDF, Remove inputs).
 *
 * Kept dependency-free so Node runs frontend/tests/fileRails.test.mjs directly without Vite.
 */

export type RailKind = 'finals' | 'combine' | 'remove'

export interface RailInputLike {
  id: string
  index: number
  file: string
  doc_type: string | null
  source_id?: string | null
  converted_format?: string | null
}

export type RailOverrides = Record<RailKind, Record<string, boolean>>

export interface RailWarning {
  rail: 'finals' | 'combine'
  flaggedIds: string[]
  message: string
}

export function emptyRailOverrides(): RailOverrides {
  return { finals: {}, combine: {}, remove: {} }
}

export function fileExt(name: string): string {
  const dot = name.lastIndexOf('.')
  return dot > 0 ? name.slice(dot + 1).toLowerCase() : ''
}

export function liveSource<T extends RailInputLike>(item: T, inputs: readonly T[]): T | null {
  if (!item.source_id || item.source_id === item.id) return null
  return inputs.find((candidate) => candidate.id === item.source_id) ?? null
}

/** Map of converted_format -> derived child input(s) for ``source``. */
export function existingConversions<T extends RailInputLike>(
  source: T,
  inputs: readonly T[],
): Record<string, T[]> {
  const out: Record<string, T[]> = {}
  for (const inp of inputs) {
    if (inp.source_id !== source.id || inp.id === source.id) continue
    const fmt = (inp.converted_format || fileExt(inp.file)).toLowerCase()
    if (!fmt) continue
    ;(out[fmt] ??= []).push(inp)
  }
  return out
}

/** Number of original non-PDF inputs that do not already have a converted PDF copy. */
export function unconvertedNonPdfCount(inputs: readonly RailInputLike[]): number {
  const hasPdfChild = new Set<string>()
  for (const inp of inputs) {
    if (inp.source_id && (inp.converted_format === 'pdf' || fileExt(inp.file) === 'pdf')) {
      hasPdfChild.add(inp.source_id)
    }
  }
  let count = 0
  for (const inp of inputs) {
    if (fileExt(inp.file) === 'pdf') continue
    if (liveSource(inp, inputs) !== null) continue
    if (hasPdfChild.has(inp.id)) continue
    count += 1
  }
  return count
}

export function isEligible(rail: RailKind, item: RailInputLike): boolean {
  if (rail === 'finals') return Boolean(item.doc_type)
  return true
}

interface Family<T extends RailInputLike> {
  root: T
  children: T[]
}

function buildFamilies<T extends RailInputLike>(inputs: readonly T[]): Family<T>[] {
  const byId = new Map<string, T>()
  for (const inp of inputs) byId.set(inp.id, inp)

  const map = new Map<string, Family<T>>()
  for (const inp of inputs) {
    const src = inp.source_id && inp.source_id !== inp.id ? byId.get(inp.source_id) ?? null : null
    if (!src) {
      let fam = map.get(inp.id)
      if (!fam) {
        fam = { root: inp, children: [] }
        map.set(inp.id, fam)
      }
    }
  }
  for (const inp of inputs) {
    const src = inp.source_id && inp.source_id !== inp.id ? byId.get(inp.source_id) ?? null : null
    if (src) {
      let fam = map.get(src.id)
      if (!fam) {
        fam = { root: src, children: [] }
        map.set(src.id, fam)
      }
      fam.children.push(inp)
    }
  }
  return Array.from(map.values())
}

function derivedPdfChild<T extends RailInputLike>(children: readonly T[]): T | null {
  return children.find((c) => c.converted_format === 'pdf' || fileExt(c.file) === 'pdf') ?? null
}

/**
 * Smart default selections per rail:
 * - combine: one file per family, preferring PDF (original PDF or converted PDF over non-PDF source).
 * - finals: one typed file per family, preferring PDF (untyped inputs are ineligible).
 * - remove: every input checked by default.
 */
export function recommendedIds(inputs: readonly RailInputLike[]): Record<RailKind, Set<string>> {
  const finals = new Set<string>()
  const combine = new Set<string>()
  const remove = new Set<string>(inputs.map((i) => i.id))

  for (const { root, children } of buildFamilies(inputs)) {
    const rootIsPdf = fileExt(root.file) === 'pdf'
    const pdfChild = derivedPdfChild(children)

    // Combine -> PDF: prefer the PDF copy in the family, else the original file.
    if (rootIsPdf) {
      combine.add(root.id)
    } else if (pdfChild) {
      combine.add(pdfChild.id)
    } else {
      combine.add(root.id)
    }

    // Make finals: prefer a typed PDF copy in the family, else a typed original.
    if (rootIsPdf) {
      if (root.doc_type) finals.add(root.id)
      else {
        const firstTypedChild = children.find((c) => Boolean(c.doc_type))
        if (firstTypedChild) finals.add(firstTypedChild.id)
      }
    } else if (pdfChild && pdfChild.doc_type) {
      finals.add(pdfChild.id)
    } else if (root.doc_type) {
      finals.add(root.id)
    } else {
      const firstTypedChild = children.find((c) => Boolean(c.doc_type))
      if (firstTypedChild) finals.add(firstTypedChild.id)
    }
  }

  return { finals, combine, remove }
}

/** Effective checked IDs per rail after applying user overrides and eligibility rules. */
export function resolvedChecked(
  inputs: readonly RailInputLike[],
  overrides: RailOverrides,
): Record<RailKind, Set<string>> {
  const rec = recommendedIds(inputs)
  const out: Record<RailKind, Set<string>> = {
    finals: new Set<string>(),
    combine: new Set<string>(),
    remove: new Set<string>(),
  }
  const rails: RailKind[] = ['finals', 'combine', 'remove']
  for (const rail of rails) {
    for (const inp of inputs) {
      if (!isEligible(rail, inp)) continue
      const hasOverride = Object.prototype.hasOwnProperty.call(overrides[rail], inp.id)
      const checked = hasOverride ? Boolean(overrides[rail][inp.id]) : rec[rail].has(inp.id)
      if (checked) out[rail].add(inp.id)
    }
  }
  return out
}

/** Toggle a single checkbox on a rail; clears the override when toggled back to its smart default. */
export function toggleRailOverride(
  inputs: readonly RailInputLike[],
  overrides: RailOverrides,
  rail: RailKind,
  id: string,
): RailOverrides {
  const item = inputs.find((i) => i.id === id)
  if (!item || !isEligible(rail, item)) return overrides
  const rec = recommendedIds(inputs)[rail].has(id)
  const hasOverride = Object.prototype.hasOwnProperty.call(overrides[rail], id)
  const cur = hasOverride ? Boolean(overrides[rail][id]) : rec
  const next = !cur
  const nextRail = { ...overrides[rail] }
  if (next === rec) {
    delete nextRail[id]
  } else {
    nextRail[id] = next
  }
  return { ...overrides, [rail]: nextRail }
}

/** Drop overrides for removed/ineligible inputs or inputs whose override now matches the default. */
export function pruneRailOverrides(
  inputs: readonly RailInputLike[],
  overrides: RailOverrides,
): RailOverrides {
  const byId = new Map(inputs.map((i) => [i.id, i]))
  const rec = recommendedIds(inputs)
  const next = emptyRailOverrides()
  const rails: RailKind[] = ['finals', 'combine', 'remove']
  for (const rail of rails) {
    for (const [id, val] of Object.entries(overrides[rail])) {
      const item = byId.get(id)
      if (!item || !isEligible(rail, item)) continue
      if (Boolean(val) === rec[rail].has(id)) continue
      next[rail][id] = Boolean(val)
    }
  }
  return next
}

/** Warnings for discouraged manual checkbox overrides (e.g., selecting both source and derived copy). */
export function railWarnings(
  inputs: readonly RailInputLike[],
  checked: Record<RailKind, Set<string>>,
): RailWarning[] {
  const rec = recommendedIds(inputs)
  const warnings: RailWarning[] = []

  for (const { root, children } of buildFamilies(inputs)) {
    if (!children.length) continue
    const members = [root, ...children]

    // Combine -> PDF warnings
    const combSel = members.filter((m) => checked.combine.has(m.id))
    if (combSel.length >= 2) {
      const nonRec = combSel.filter((m) => !rec.combine.has(m.id))
      const flaggedIds = (nonRec.length ? nonRec : combSel.slice(1)).map((m) => m.id)
      const rootSel = checked.combine.has(root.id)
      const derivedSel = children.filter((c) => checked.combine.has(c.id))
      let message: string
      if (rootSel && derivedSel.length === 1) {
        message = `Combine → PDF includes both ${root.file} and its converted copy ${derivedSel[0]!.file} — pages will be duplicated.`
      } else if (rootSel && derivedSel.length > 1) {
        message = `Combine → PDF includes ${root.file} alongside its converted copies (${derivedSel.map((d) => d.file).join(', ')}) — pages will be duplicated.`
      } else {
        message = `Combine → PDF includes multiple converted copies of ${root.file} (${combSel.map((s) => s.file).join(', ')}) — pages will be duplicated.`
      }
      warnings.push({ rail: 'combine', flaggedIds, message })
    } else if (combSel.length === 1) {
      const only = combSel[0]!
      if (!rec.combine.has(only.id)) {
        const preferred = members.find((m) => rec.combine.has(m.id))
        if (preferred) {
          const message =
            only.id === root.id
              ? `${root.file} already has a converted PDF (${preferred.file}); Combine → PDF will convert ${root.file} instead.`
              : `Combine → PDF uses converted copy ${only.file} instead of ${preferred.file}.`
          warnings.push({ rail: 'combine', flaggedIds: [only.id], message })
        }
      }
    }

    // Make finals warnings (only when 2+ members of the same family are both checked;
    // intentionally picking just the .docx instead of the .pdf is valid and silent).
    const finSel = members.filter((m) => checked.finals.has(m.id))
    if (finSel.length >= 2) {
      const nonRec = finSel.filter((m) => !rec.finals.has(m.id))
      const flaggedIds = (nonRec.length ? nonRec : finSel.slice(1)).map((m) => m.id)
      const rootSel = checked.finals.has(root.id)
      const derivedSel = children.filter((c) => checked.finals.has(c.id))
      let message: string
      if (rootSel && derivedSel.length === 1) {
        message = `Make finals includes both ${root.file} and its converted copy ${derivedSel[0]!.file} — both will be exported as separate final files.`
      } else if (rootSel && derivedSel.length > 1) {
        message = `Make finals includes ${root.file} alongside its converted copies (${derivedSel.map((d) => d.file).join(', ')}) — separate final files will be created for each.`
      } else {
        message = `Make finals includes multiple converted copies of ${root.file} (${finSel.map((s) => s.file).join(', ')}) — separate final files will be created for each.`
      }
      warnings.push({ rail: 'finals', flaggedIds, message })
    }
  }

  return warnings
}

export function warningForCheckbox(
  warnings: readonly RailWarning[],
  rail: RailKind,
  id: string,
): string | null {
  if (rail === 'remove') return null
  for (const w of warnings) {
    if (w.rail === rail && w.flaggedIds.includes(id)) return w.message
  }
  return null
}
