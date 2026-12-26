function outcomeLabel(value: unknown): string {
  const label = value == null ? '' : String(value)
  return label === 'Some interest' ? 'Early interest' : label
}

export interface SankeyStageEntry {
  stage: string
  date?: string | null
}

export interface SankeySessionInput {
  row?: {
    Application_Status?: unknown
    Outcome?: unknown
  } | null
  stages?: readonly SankeyStageEntry[] | null
}

export interface SankeyNode {
  id: string
  label: string
  col: number
  count: number
  color: string
  /** Whether this node is a terminal stop (no outgoing progress). */
  terminal: boolean
}

export interface SankeyLink {
  id: string
  source: string
  target: string
  count: number
  color: string
}

export interface SankeyGraph {
  total: number
  nodes: SankeyNode[]
  links: SankeyLink[]
}

export interface LayoutNode extends SankeyNode {
  x: number
  y: number
  w: number
  h: number
  /** Visual column index (0..colCount-1) after collapsing empty columns. */
  colIndex: number
}

export interface LayoutLink extends SankeyLink {
  sourceLabel: string
  targetLabel: string
  sourceCount: number
  d: string
  thickness: number
  sx: number
  sy: number
  tx: number
  ty: number
}

export interface SankeyLayout {
  width: number
  height: number
  total: number
  nodes: LayoutNode[]
  links: LayoutLink[]
}

interface NodeDef {
  id: string
  label: string
  col: number
  color: string
  terminal: boolean
  /** Tie-breaker order within a column (smaller = higher up). */
  order: number
}

const NODE_DEFS: Record<string, NodeDef> = {
  applications: { id: 'applications', label: 'Applications', col: 0, color: '#475569', terminal: false, order: 0 },

  // Col 1: First screen exits + Got Traction hub
  not_applied: { id: 'not_applied', label: 'Not Applied', col: 1, color: '#94a3b8', terminal: true, order: 0 },
  ghosted: { id: 'ghosted', label: 'Ghosted', col: 1, color: '#a8a29e', terminal: true, order: 1 },
  rejected_early: { id: 'rejected_early', label: 'Rejected', col: 1, color: '#f87171', terminal: true, order: 2 },
  pending_early: { id: 'pending_early', label: 'Pending', col: 1, color: '#60a5fa', terminal: true, order: 3 },
  withdrawn_early: { id: 'withdrawn_early', label: 'Withdrawn / Closed', col: 1, color: '#64748b', terminal: true, order: 4 },
  traction: { id: 'traction', label: 'Got Traction', col: 1, color: '#0d9488', terminal: false, order: 5 },

  // Col 2..5: Progressed pipeline tiers (ordered left-to-right by depth)
  initial_contact: { id: 'initial_contact', label: 'Initial Contact', col: 2, color: '#38bdf8', terminal: false, order: 0 },
  async_screen: { id: 'async_screen', label: 'Async Screen', col: 2, color: '#f59e0b', terminal: false, order: 1 },
  recruiter: { id: 'recruiter', label: 'Recruiter Screen', col: 3, color: '#3b82f6', terminal: false, order: 1 },
  other_stage: { id: 'other_stage', label: 'Other Stage', col: 3, color: '#06b6d4', terminal: false, order: 2 },
  technical: { id: 'technical', label: 'Technical Interview', col: 4, color: '#6366f1', terminal: false, order: 1 },
  final_round: { id: 'final_round', label: 'Final Round', col: 5, color: '#8b5cf6', terminal: false, order: 1 },

  // Col 6..7: Offer & Offer resolution
  offer: { id: 'offer', label: 'Offer', col: 6, color: '#10b981', terminal: false, order: 1 },
  accepted: { id: 'accepted', label: 'Accepted', col: 7, color: '#059669', terminal: true, order: 0 },
  offer_pending: { id: 'offer_pending', label: 'Pending Offer', col: 7, color: '#34d399', terminal: true, order: 1 },
  offer_declined: { id: 'offer_declined', label: 'Declined', col: 7, color: '#64748b', terminal: true, order: 2 },
}

function exitNodeDef(kind: 'active' | 'no_offer' | 'withdrawn', col: number): NodeDef {
  if (kind === 'active') {
    return { id: `active_c${col}`, label: 'Active', col, color: '#14b8a6', terminal: true, order: 0 }
  }
  if (kind === 'withdrawn') {
    return { id: `withdrawn_c${col}`, label: 'Withdrawn / Closed', col, color: '#64748b', terminal: true, order: 3 }
  }
  return { id: `no_offer_c${col}`, label: 'No Offer', col, color: '#fb7185', terminal: true, order: 2 }
}

/** Map a raw Application_Status or recorded stage name to its canonical funnel tier ID. */
export function classifyStage(raw: unknown): string | null {
  const text = raw == null ? '' : String(raw).trim()
  if (!text || text === 'Applied' || text === 'Not Applied') return null
  const lower = text.toLowerCase()
  if (lower === 'initial contact' || lower === 'early interest' || lower === 'some interest') return 'initial_contact'
  if (
    lower.includes('ai interview')
    || lower.includes('video')
    || lower.includes('audio')
    || lower.includes('async')
    || lower.includes('take-home')
    || lower.includes('take home')
    || lower.includes('assessment')
  ) {
    return 'async_screen'
  }
  if (lower.includes('recruiter') || lower.includes('phone') || lower.includes('screen')) return 'recruiter'
  if (lower.includes('technical') || lower.includes('coding') || lower.includes('system')) return 'technical'
  if (lower.includes('final') || lower.includes('onsite') || lower.includes('panel')) return 'final_round'
  if (lower.includes('offer')) return 'offer'
  return 'other_stage'
}

function normalizeStatus(row: SankeySessionInput['row']): string {
  return row?.Application_Status == null ? '' : String(row.Application_Status).trim()
}

function normalizeOutcome(row: SankeySessionInput['row']): string {
  return outcomeLabel(row?.Outcome).trim()
}

/**
 * Compute the ordered sequence of node definitions one application traverses.
 * Uses recorded ``session.stages`` when present; otherwise falls back to
 * ``(Application_Status, Outcome)`` without inventing skipped intermediate rounds.
 */
function traceApplication(item: SankeySessionInput): NodeDef[] {
  const status = normalizeStatus(item.row)
  const outcome = normalizeOutcome(item.row)

  // Collect progressed stage tiers in strictly increasing column order so the graph stays a DAG.
  const stageIds: string[] = []
  const recorded = item.stages ?? []
  if (recorded.length > 0) {
    for (const entry of recorded) {
      const id = classifyStage(entry.stage)
      if (!id) continue
      const def = NODE_DEFS[id]
      if (!def) continue
      const prev = stageIds.length ? NODE_DEFS[stageIds[stageIds.length - 1]!] : null
      if (!prev) {
        stageIds.push(id)
      } else if (def.col > prev.col) {
        stageIds.push(id)
      } else if (def.col === prev.col && id !== prev.id) {
        // Two stages in the same column (e.g. Initial Contact -> Async Screen): keep the more concrete one.
        stageIds[stageIds.length - 1] = id
      }
    }
  } else {
    const fromStatus = classifyStage(status)
    if (fromStatus) stageIds.push(fromStatus)
    else if (outcome === 'Early interest') stageIds.push('initial_contact')
  }

  const hasOffer = outcome === 'Offer' || outcome === 'Accepted'
  if (!stageIds.length && !hasOffer) {
    // Stopped before any traction.
    if (status === 'Not Applied') return [NODE_DEFS.applications!, NODE_DEFS.not_applied!]
    if (outcome === 'Ghosted') return [NODE_DEFS.applications!, NODE_DEFS.ghosted!]
    if (outcome === 'Rejected') return [NODE_DEFS.applications!, NODE_DEFS.rejected_early!]
    if (outcome === 'Withdrawn' || outcome === 'Role Closed') {
      return [NODE_DEFS.applications!, NODE_DEFS.withdrawn_early!]
    }
    return [NODE_DEFS.applications!, NODE_DEFS.pending_early!]
  }

  const path: NodeDef[] = [NODE_DEFS.applications!, NODE_DEFS.traction!]
  for (const id of stageIds) {
    if (id !== 'offer') path.push(NODE_DEFS[id]!)
  }

  if (hasOffer) {
    path.push(NODE_DEFS.offer!)
    if (outcome === 'Accepted') path.push(NODE_DEFS.accepted!)
    else path.push(NODE_DEFS.offer_pending!)
    return path
  }

  if (stageIds.includes('offer')) {
    path.push(NODE_DEFS.offer!)
    if (outcome === 'Withdrawn') path.push(NODE_DEFS.offer_declined!)
    else path.push(NODE_DEFS.offer_pending!)
    return path
  }

  const last = path[path.length - 1]!
  const exitCol = last.col + 1
  if (outcome === 'Rejected' || outcome === 'Ghosted') {
    path.push(exitNodeDef('no_offer', exitCol))
  } else if (outcome === 'Withdrawn' || outcome === 'Role Closed') {
    path.push(exitNodeDef('withdrawn', exitCol))
  } else {
    path.push(exitNodeDef('active', exitCol))
  }
  return path
}

export function buildOutcomeSankey(sessions: readonly SankeySessionInput[]): SankeyGraph {
  const nodeDefs = new Map<string, NodeDef>()
  const nodeCounts = new Map<string, number>()
  const linkCounts = new Map<string, { source: string; target: string; count: number; color: string }>()

  for (const item of sessions) {
    const path = traceApplication(item)
    for (const def of path) {
      nodeDefs.set(def.id, def)
      nodeCounts.set(def.id, (nodeCounts.get(def.id) ?? 0) + 1)
    }
    for (let i = 0; i < path.length - 1; i++) {
      const a = path[i]!
      const b = path[i + 1]!
      const key = `${a.id}->${b.id}`
      const cur = linkCounts.get(key)
      if (cur) cur.count += 1
      else linkCounts.set(key, { source: a.id, target: b.id, count: 1, color: b.color })
    }
  }

  const nodes: SankeyNode[] = [...nodeDefs.values()]
    .sort((a, b) => a.col - b.col || a.order - b.order || a.label.localeCompare(b.label))
    .map((d) => ({
      id: d.id,
      label: d.label,
      col: d.col,
      count: nodeCounts.get(d.id) ?? 0,
      color: d.color,
      terminal: d.terminal,
    }))

  const links: SankeyLink[] = [...linkCounts.entries()].map(([id, l]) => ({
    id,
    source: l.source,
    target: l.target,
    count: l.count,
    color: l.color,
  }))

  return { total: sessions.length, nodes, links }
}

/**
 * Compute SVG geometry for the Sankey graph.
 * Enforces a minimum visual node height so single-application progressed branches
 * stay clearly readable and hoverable without distorting the big early-stage proportions.
 */
export function layoutOutcomeSankey(
  graph: SankeyGraph,
  opts: { width?: number; height?: number } = {},
): SankeyLayout {
  const width = opts.width ?? 960
  const height = opts.height ?? 450
  if (!graph.nodes.length) {
    return { width, height, total: graph.total, nodes: [], links: [] }
  }

  const padLeft = 118
  const padRight = 100
  const padTop = 24
  const padBottom = 24
  const nodeW = 10
  const nodeGap = 14
  const minNodeH = 3.5
  const usableH = Math.max(80, height - padTop - padBottom)

  // Collapse completely empty columns so the diagram fills the width cleanly.
  const cols = [...new Set(graph.nodes.map((n) => n.col))].sort((a, b) => a - b)
  const colIndexOf = new Map(cols.map((c, idx) => [c, idx]))
  const colSpan = Math.max(1, cols.length - 1)
  const usableW = Math.max(200, width - padLeft - padRight - nodeW)
  const colX = (col: number) => {
    const idx = colIndexOf.get(col) ?? 0
    return padLeft + (cols.length === 1 ? 0 : (idx / colSpan) * usableW)
  }

  // Group nodes by column and allocate heights.
  const byCol = new Map<number, SankeyNode[]>()
  for (const n of graph.nodes) {
    const list = byCol.get(n.col) ?? []
    list.push(n)
    byCol.set(n.col, list)
  }

  // Global scale derived from the tallest column (usually Col 0/1), with a floor of minNodeH.
  const col1Nodes = byCol.get(cols[Math.min(1, cols.length - 1)]!) ?? graph.nodes
  const col1GapTotal = Math.max(0, col1Nodes.length - 1) * nodeGap
  const baseScale = Math.max(0.5, (usableH - col1GapTotal) / Math.max(1, graph.total))

  const layoutNodes: LayoutNode[] = []
  const nodeMap = new Map<string, LayoutNode>()

  for (const col of cols) {
    const list = byCol.get(col) ?? []
    // Give sparser right-hand columns extra vertical breathing room between nodes & labels.
    const colGap = list.length <= 3 ? 36 : nodeGap
    const gapTotal = Math.max(0, list.length - 1) * colGap
    const rawHeights = list.map((n) => Math.max(minNodeH, n.count * baseScale))
    const rawTotal = rawHeights.reduce((s, h) => s + h, 0) + gapTotal
    const shrink = rawTotal > usableH ? (usableH - gapTotal) / Math.max(1, rawTotal - gapTotal) : 1
    const heights = rawHeights.map((h) => Math.max(3, h * shrink))
    const blockH = heights.reduce((s, h) => s + h, 0) + gapTotal
    let y = padTop + (usableH - blockH) / 2
    const x = colX(col)
    const colIndex = colIndexOf.get(col) ?? 0

    for (let i = 0; i < list.length; i++) {
      const n = list[i]!
      const h = heights[i]!
      const ln: LayoutNode = { ...n, x, y, w: nodeW, h, colIndex }
      layoutNodes.push(ln)
      nodeMap.set(n.id, ln)
      y += h + colGap
    }
  }

  // Stack outgoing links on each source and incoming links on each target by vertical order.
  const outBySource = new Map<string, SankeyLink[]>()
  const inByTarget = new Map<string, SankeyLink[]>()
  for (const l of graph.links) {
    const o = outBySource.get(l.source) ?? []
    o.push(l)
    outBySource.set(l.source, o)
    const inp = inByTarget.get(l.target) ?? []
    inp.push(l)
    inByTarget.set(l.target, inp)
  }

  for (const list of outBySource.values()) {
    list.sort((a, b) => (nodeMap.get(a.target)?.y ?? 0) - (nodeMap.get(b.target)?.y ?? 0))
  }
  for (const list of inByTarget.values()) {
    list.sort((a, b) => (nodeMap.get(a.source)?.y ?? 0) - (nodeMap.get(b.source)?.y ?? 0))
  }

  const outOffset = new Map<string, { y: number; h: number }>()
  for (const [srcId, list] of outBySource) {
    const src = nodeMap.get(srcId)
    if (!src) continue
    const totalOut = list.reduce((s, l) => s + l.count, 0)
    const rawH = list.map((l) => Math.max(2, (l.count / Math.max(1, totalOut)) * src.h))
    const scale = src.h / Math.max(1, rawH.reduce((s, h) => s + h, 0))
    let cursor = src.y
    for (let i = 0; i < list.length; i++) {
      const h = rawH[i]! * scale
      outOffset.set(list[i]!.id, { y: cursor + h / 2, h })
      cursor += h
    }
  }

  const inOffset = new Map<string, { y: number; h: number }>()
  for (const [tgtId, list] of inByTarget) {
    const tgt = nodeMap.get(tgtId)
    if (!tgt) continue
    const totalIn = list.reduce((s, l) => s + l.count, 0)
    const rawH = list.map((l) => Math.max(2, (l.count / Math.max(1, totalIn)) * tgt.h))
    const scale = tgt.h / Math.max(1, rawH.reduce((s, h) => s + h, 0))
    let cursor = tgt.y
    for (let i = 0; i < list.length; i++) {
      const h = rawH[i]! * scale
      inOffset.set(list[i]!.id, { y: cursor + h / 2, h })
      cursor += h
    }
  }

  const layoutLinks: LayoutLink[] = graph.links.map((l) => {
    const src = nodeMap.get(l.source)!
    const tgt = nodeMap.get(l.target)!
    const so = outOffset.get(l.id)!
    const to = inOffset.get(l.id)!
    const sx = src.x + src.w
    const tx = tgt.x
    const mx = (sx + tx) / 2
    const syTop = so.y - so.h / 2
    const syBot = so.y + so.h / 2
    const tyTop = to.y - to.h / 2
    const tyBot = to.y + to.h / 2
    // Filled ribbon polygon with smooth cubic Bezier top and bottom curves (handles differing end heights cleanly).
    const d = [
      `M ${sx.toFixed(1)} ${syTop.toFixed(1)}`,
      `C ${mx.toFixed(1)} ${syTop.toFixed(1)}, ${mx.toFixed(1)} ${tyTop.toFixed(1)}, ${tx.toFixed(1)} ${tyTop.toFixed(1)}`,
      `L ${tx.toFixed(1)} ${tyBot.toFixed(1)}`,
      `C ${mx.toFixed(1)} ${tyBot.toFixed(1)}, ${mx.toFixed(1)} ${syBot.toFixed(1)}, ${sx.toFixed(1)} ${syBot.toFixed(1)}`,
      'Z',
    ].join(' ')
    return {
      ...l,
      sourceLabel: src.label,
      targetLabel: tgt.label,
      sourceCount: src.count,
      d,
      thickness: Math.max(so.h, to.h),
      sx,
      sy: so.y,
      tx,
      ty: to.y,
    }
  })

  return { width, height, total: graph.total, nodes: layoutNodes, links: layoutLinks }
}
