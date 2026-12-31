<script setup lang="ts">
/* Tool steps of a turn, folded under a single「N 个步骤」line by default; expand to see each step's
 * title, status dot and output. Steps stream in while the turn runs (``running`` ones animate). */
import { computed, ref, watch } from 'vue'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import type { ChatStep } from '../types'
import { fmtSeconds } from '../selectors'

const props = defineProps<{ steps: ChatStep[]; chevron: string; folder: string; terminal: string; edit: string; search: string; brain: string; live?: boolean }>()
const open = ref(false)
const running = computed(() => props.steps.filter(s => s.status === 'running').length)
const failed = computed(() => props.steps.filter(s => s.status === 'error').length)
// While the turn runs the step list stays open so the user sees "思考中 / 命令 …" tick by;
// once the turn ends it folds back to the single summary line. A manual toggle during the turn wins.
const userToggled = ref(false)
watch(() => props.live, (live, was) => { if (live && !was) { userToggled.value = false; open.value = true } if (!live && was && !userToggled.value) open.value = false }, { immediate: true })
// Auto-fold again when a *new* turn starts (steps reset to empty then grow).
watch(() => props.steps.length, (now, before) => { if (now === 0 && before > 0) open.value = false })
function toggle() { userToggled.value = true; open.value = !open.value }
const iconOf = (kind?: string) => (kind === 'fileChange' || kind === 'file_change' ? props.folder : kind === 'webSearch' || kind === 'web_search' ? props.search
  : kind === 'reasoning' ? props.brain : kind === 'mcpToolCall' || kind === 'mcp_tool_call' ? props.terminal : props.terminal)
const statusText = (s: ChatStep) => (s.status === 'running' ? '执行中' : s.status === 'error' ? '失败' : s.duration_ms ? fmtSeconds(s.duration_ms) : '完成')
</script>

<template>
  <div v-if="steps.length" class="chat-steps" :class="{ open }">
    <button type="button" class="chat-steps-head" @click="toggle" :aria-expanded="open">
      <BaseIcon :path="chevron" class="chat-steps-caret" />
      <span>{{ running ? `${running} 个步骤执行中` : `${steps.length} 个步骤` }}<template v-if="failed"> · {{ failed }} 个失败</template></span>
      <small v-if="steps.some(s => s.duration_ms)">共 {{ fmtSeconds(steps.reduce((n, s) => n + (s.duration_ms || 0), 0)) }}</small>
    </button>
    <ol v-if="open" class="chat-step-list">
      <li v-for="(step, i) in steps" :key="step.id || i" class="chat-step" :class="'is-' + (step.status || 'done')">
        <span class="chat-step-dot" aria-hidden="true"></span>
        <BaseIcon :path="iconOf(step.kind)" class="chat-step-icon" />
        <div class="chat-step-main">
          <div class="chat-step-row"><span class="chat-step-title">{{ step.title }}</span><small>{{ statusText(step) }}</small></div>
          <pre v-if="step.output && step.output !== step.title" class="chat-step-out">{{ step.output.length > 2000 ? step.output.slice(0, 2000) + '\n…' : step.output }}</pre>
        </div>
      </li>
    </ol>
  </div>
</template>
