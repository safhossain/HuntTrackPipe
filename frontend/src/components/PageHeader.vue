<script setup lang="ts">
import { useRouter } from 'vue-router'
import SyncDock from './SyncDock.vue'

defineProps<{ title?: string; back?: boolean }>()
const router = useRouter()

// vue-router records the previous in-app path in history.state.back; without one
// (fresh tab, pasted link) Back falls through to the dashboard instead of leaving the app.
function goBack() {
  if (window.history.state?.back) router.back()
  else void router.push({ name: 'dashboard' })
}
</script>

<template>
  <header class="flex flex-wrap items-start justify-between gap-2">
    <div class="flex min-w-0 flex-1 items-start gap-3">
      <button
        v-if="back"
        type="button"
        class="btn-secondary toolbar-control shrink-0 gap-1 pl-2"
        title="Go back"
        @click="goBack"
      >
        <svg class="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="M15 18l-6-6 6-6" />
        </svg>
        Back
      </button>
      <div class="min-w-0 flex-1 [overflow-wrap:anywhere]">
        <slot>
          <h1 class="text-xl font-semibold">{{ title }}</h1>
        </slot>
      </div>
    </div>
    <div class="ml-auto flex max-w-full flex-wrap items-start justify-end gap-2">
      <slot name="actions" />
      <SyncDock />
    </div>
  </header>
</template>
