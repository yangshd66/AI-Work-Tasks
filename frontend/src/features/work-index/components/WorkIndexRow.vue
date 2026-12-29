<script setup lang="ts">
import ActionButton from '../../../shared/components/ActionButton.vue'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import type { WorkItem } from '../types'
import { statusLabel } from '../selectors'
defineProps<{ row: WorkItem; icons: Record<string, string> }>()
// The backend constructs these URLs from the configured ZenTao origin; reject
// other schemes in the UI too rather than interpolating a URL with v-html.
function safeUrl(value?: string) {
  try {
    if (!value) return ''
    const url = new URL(value)
    return ['http:', 'https:'].includes(url.protocol) && !url.username && !url.password ? value : ''
  } catch { return '' }
}
</script>
<template>
  <article class="work-index-row">
    <div><div class="meta"><span class="tag">{{ row.kind === 'bug' ? 'Bug' : '任务' }} #{{ row.id }}</span><span class="status" :class="row.status">{{ statusLabel(row) }}</span><span v-if="row.relationship === 'conflict'" class="warning">归属待确认</span></div>
      <strong>{{ row.title || '未命名' }}</strong></div>
    <div class="actions"><ActionButton v-if="row.kind === 'task'" action="work-index-open" label="进入任务" variant="quiet" :action-id="row.id" :icon-path="icons.arrow" /><ActionButton v-else action="bug-detail-open" label="查看 Bug" variant="quiet" :action-id="row.id" :icon-path="icons.notes" /><a v-if="safeUrl(row.url)" class="button text" :href="safeUrl(row.url)" target="_blank" rel="noopener"><BaseIcon :path="icons.external || ''" />禅道</a></div>
  </article>
</template>
