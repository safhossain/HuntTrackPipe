<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { SessionSummary } from '../api/client'
import { buildOutcomeSankey, layoutOutcomeSankey, type LayoutLink, type LayoutNode } from '../outcomeSankey'

const props = defineProps<{ sessions: SessionSummary[] }>()

const container = ref<HTMLElement | null>(null)
const containerWidth = ref(1360)

watch(container, (el, _, onCleanup) => {
  if (!el) return
  const update = () => {
    if (el.clientWidth > 0) containerWidth.value = Math.round(el.clientWidth)
  }
  update()
  if (typeof ResizeObserver !== 'undefined') {
    const ro = new ResizeObserver(update)
    ro.observe(el)
    onCleanup(() => ro.disconnect())
  }
}, { immediate: true })

const svgWidth = computed(() => Math.max(820, Math.round(containerWidth.value * 0.92)))
const graph = computed(() => buildOutcomeSankey(props.sessions))
const layout = computed(() => layoutOutcomeSankey(graph.value, { width: svgWidth.value, height: 450 }))

const hoveredNodeId = ref<string | null>(null)
const hoveredLinkId = ref<string | null>(null)

interface Tip {
  title: string
  count: number
  sub: string
  x: number
  y: number
}
const tip = ref<Tip | null>(null)

function pct(n: number, denom: number): string {
  if (!denom) return '0%'
  const v = (n / denom) * 100
  return v < 1 ? `${v.toFixed(1)}%` : `${Math.round(v)}%`
}

function nodeIsHighlighted(id: string): boolean {
  if (hoveredNodeId.value) {
    if (id === hoveredNodeId.value) return true
    return layout.value.links.some(
      (l) => (l.source === hoveredNodeId.value && l.target === id) || (l.target === hoveredNodeId.value && l.source === id),
    )
  }
  if (hoveredLinkId.value) {
    const l = layout.value.links.find((x) => x.id === hoveredLinkId.value)
    return Boolean(l && (l.source === id || l.target === id))
  }
  return true
}

function linkIsHighlighted(l: LayoutLink): boolean {
  if (hoveredLinkId.value) return l.id === hoveredLinkId.value
  if (hoveredNodeId.value) return l.source === hoveredNodeId.value || l.target === hoveredNodeId.value
  return true
}

function onNodeEnter(ev: MouseEvent, n: LayoutNode) {
  hoveredNodeId.value = n.id
  hoveredLinkId.value = null
  tip.value = {
    title: n.label,
    count: n.count,
    sub: `${pct(n.count, layout.value.total)} of all applications`,
    x: ev.clientX,
    y: ev.clientY,
  }
}

function onLinkEnter(ev: MouseEvent, l: LayoutLink) {
  hoveredLinkId.value = l.id
  hoveredNodeId.value = null
  tip.value = {
    title: `${l.sourceLabel} → ${l.targetLabel}`,
    count: l.count,
    sub: `${pct(l.count, l.sourceCount)} of ${l.sourceLabel} · ${pct(l.count, layout.value.total)} of all`,
    x: ev.clientX,
    y: ev.clientY,
  }
}

function onMove(ev: MouseEvent) {
  if (!tip.value) return
  tip.value = { ...tip.value, x: ev.clientX, y: ev.clientY }
}

function onLeave() {
  hoveredNodeId.value = null
  hoveredLinkId.value = null
  tip.value = null
}

function labelPos(n: LayoutNode): { x: number; y: number; anchor: 'start' | 'middle' | 'end'; baseline: 'central' | 'auto' } {
  // Root and Col 1 hub sit on the left of their bar.
  if (n.colIndex === 0 || (!n.terminal && n.colIndex === 1)) {
    return { x: n.x - 8, y: n.y + n.h / 2, anchor: 'end', baseline: 'central' }
  }
  // Terminal exits sit on the right of their bar.
  if (n.terminal) {
    return { x: n.x + n.w + 8, y: n.y + n.h / 2, anchor: 'start', baseline: 'central' }
  }
  // Intermediate pipeline stages sit centered above their bar so they never collide
  // with a previous column's right-side terminal label (e.g. "No Offer" + "Final Round").
  return { x: n.x + n.w / 2, y: n.y - 8, anchor: 'middle', baseline: 'auto' }
}
</script>

<template>
  <p v-if="!layout.nodes.length" class="text-sm text-slate-500">No applications yet.</p>
  <div v-else ref="container" class="w-full overflow-x-auto">
    <svg
      :viewBox="`0 0 ${layout.width} ${layout.height}`"
      :style="{ width: `${layout.width}px` }"
      class="mx-auto block h-[28rem] select-none"
      role="img"
      aria-label="Application outcome funnel"
      @mouseleave="onLeave"
    >
      <!-- Ribbons -->
      <g>
        <path
          v-for="l in layout.links"
          :key="l.id"
          :d="l.d"
          :fill="l.color"
          :fill-opacity="linkIsHighlighted(l) ? (hoveredLinkId === l.id ? 0.62 : 0.36) : 0.1"
          class="transition-opacity duration-150"
          data-sankey-link
          @mouseenter="onLinkEnter($event, l)"
          @mousemove="onMove"
          @mouseleave="onLeave"
        >
          <title>{{ l.sourceLabel }} → {{ l.targetLabel }}: {{ l.count }}</title>
        </path>
      </g>

      <!-- Nodes -->
      <g>
        <g
          v-for="n in layout.nodes"
          :key="n.id"
          :opacity="nodeIsHighlighted(n.id) ? 1 : 0.3"
          class="transition-opacity duration-150"
          data-sankey-node
          :data-sankey-id="n.id"
          @mouseenter="onNodeEnter($event, n)"
          @mousemove="onMove"
          @mouseleave="onLeave"
        >
          <rect
            :x="n.x"
            :y="n.y"
            :width="n.w"
            :height="n.h"
            rx="2"
            :fill="n.color"
          >
            <title>{{ n.label }}: {{ n.count }}</title>
          </rect>
          <text
            :x="labelPos(n).x"
            :y="labelPos(n).y"
            :text-anchor="labelPos(n).anchor"
            :dominant-baseline="labelPos(n).baseline"
            class="fill-slate-800 text-[12px] font-medium"
            style="paint-order: stroke; stroke: rgba(255, 255, 255, 0.92); stroke-width: 4px; stroke-linejoin: round;"
          >
            {{ n.label }}: {{ n.count }}
          </text>
        </g>
      </g>
    </svg>

    <Teleport to="body">
      <div
        v-if="tip"
        class="pointer-events-none fixed z-50 -translate-x-1/2 -translate-y-full rounded-md border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-700 shadow-lg"
        :style="{ left: `${tip.x}px`, top: `${tip.y - 10}px` }"
        role="tooltip"
      >
        <p class="font-semibold text-slate-900">{{ tip.title }}</p>
        <p class="mt-0.5 tabular-nums text-indigo-700">
          {{ tip.count }} application{{ tip.count === 1 ? '' : 's' }}
        </p>
        <p class="mt-0.5 text-[11px] text-slate-500">{{ tip.sub }}</p>
      </div>
    </Teleport>
  </div>
</template>
