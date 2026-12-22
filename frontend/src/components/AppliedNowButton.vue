<script setup lang="ts">
// "Applied Now" on the Application Details card: fills two form fields, like typing them. The parent still has to save.
import type { RowValue } from '../api/client'
import { todayIso } from '../utils'

/** `saveWith`: the page's own save button, named in the tooltip. */
defineProps<{ saveWith: string }>()
const emit = defineEmits<{ set: [column: string, value: RowValue] }>()

function appliedNow() {
  emit('set', 'Applied_Date', todayIso())
  emit('set', 'Application_Status', 'Applied')
}
</script>

<template>
  <button
    type="button"
    class="flex h-7 w-7 shrink-0 items-center justify-center rounded-md border border-indigo-200 bg-white text-indigo-600 hover:bg-indigo-50 focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-indigo-600"
    aria-label="Applied Now"
    :title="`Applied now: sets Applied Date to today and status to Applied. Not saved until you press ${saveWith}.`"
    @click="appliedNow"
  >
    <svg class="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <path d="M14.5 21.7a.5.5 0 0 0 .95 0l6.5-19a.5.5 0 0 0-.65-.65l-19 6.5a.5.5 0 0 0 0 .95l7.95 3.2a2 2 0 0 1 1.1 1.1Z" />
      <path d="m21.85 2.15-10.95 10.95" />
    </svg>
  </button>
</template>
