export interface StageLike {
  stage: string
  date?: string | null
}

export interface StageWarning {
  kind: 'status_mismatch' | 'before_applied' | 'date_order' | 'tier_order'
  message: string
}

/** Funnel depth tier (matches outcomeSankey.ts columns) for detecting backward stage order. */
export function stageTier(raw: unknown): number | null {
  const text = raw == null ? '' : String(raw).trim()
  if (!text || text === 'Applied' || text === 'Not Applied') return null
  const lower = text.toLowerCase()
  if (lower === 'initial contact' || lower === 'early interest' || lower === 'some interest') return 2
  if (
    lower.includes('ai interview')
    || lower.includes('video')
    || lower.includes('audio')
    || lower.includes('async')
    || lower.includes('take-home')
    || lower.includes('take home')
    || lower.includes('assessment')
  ) {
    return 2
  }
  if (lower.includes('recruiter') || lower.includes('phone') || lower.includes('screen')) return 3
  if (lower.includes('technical') || lower.includes('coding') || lower.includes('system')) return 4
  if (lower.includes('final') || lower.includes('onsite') || lower.includes('panel')) return 5
  if (lower.includes('offer')) return 6
  return 3
}

function isoDate(v: unknown): string | null {
  if (v == null) return null
  const s = String(v).trim().slice(0, 10)
  return /^\d{4}-\d{2}-\d{2}$/.test(s) ? s : null
}

/**
 * Non-null warning message when ``stages`` disagrees with ``Application_Status``.
 * Empty ``stages`` never triggers a mismatch (the funnel falls back to Application_Status).
 */
export function stageStatusMismatch(
  stages: readonly StageLike[] | null | undefined,
  status: unknown,
): string | null {
  const list = (stages ?? []).filter((s) => s.stage && s.stage.trim())
  if (!list.length) return null
  const last = list[list.length - 1]!.stage.trim()
  const cur = status == null ? '' : String(status).trim()
  if (cur === last) return null
  if (!cur || cur === 'Applied' || cur === 'Not Applied') {
    const label = cur || 'blank'
    return `Application Status is "${label}", but Stage history has ${list.length} stage${list.length === 1 ? '' : 's'} (latest: ${last}).`
  }
  return `Application Status ("${cur}") does not match the latest stage in Stage history ("${last}").`
}

/** Collect all non-blocking consistency warnings for an application's stage history. */
export function stageWarnings(
  stages: readonly StageLike[] | null | undefined,
  status: unknown,
  appliedDate?: unknown,
): StageWarning[] {
  const list = (stages ?? []).filter((s) => s.stage && s.stage.trim())
  if (!list.length) return []
  const warnings: StageWarning[] = []

  const mismatch = stageStatusMismatch(list, status)
  if (mismatch) warnings.push({ kind: 'status_mismatch', message: mismatch })

  const applied = isoDate(appliedDate)
  let prevDated: { stage: string; date: string } | null = null
  let prevTiered: { stage: string; tier: number } | null = null

  for (const entry of list) {
    const name = entry.stage.trim()
    const d = isoDate(entry.date)
    if (d && applied && d < applied) {
      warnings.push({
        kind: 'before_applied',
        message: `Stage "${name}" (${d}) is earlier than Applied Date (${applied}).`,
      })
    }
    if (d) {
      if (prevDated && d < prevDated.date) {
        warnings.push({
          kind: 'date_order',
          message: `Stage dates go backward: "${prevDated.stage}" (${prevDated.date}) → "${name}" (${d}).`,
        })
      }
      prevDated = { stage: name, date: d }
    }
    const tier = stageTier(name)
    if (tier !== null) {
      if (prevTiered && tier < prevTiered.tier) {
        warnings.push({
          kind: 'tier_order',
          message: `Stage order moves backward ("${prevTiered.stage}" → "${name}"); the Outcome funnel skips backward steps.`,
        })
      }
      prevTiered = { stage: name, tier }
    }
  }
  return warnings
}
