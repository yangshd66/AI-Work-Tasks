<script setup lang="ts">
/* Fenced code block: highlighted tokens (no innerHTML), language label, copy button. The copy
 * state is local so a long thread with many blocks keeps re-renders cheap. */
import { computed, ref } from 'vue'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import { highlight } from '../highlight'
import { langLabel } from '../markdown'

const props = defineProps<{ code: string; lang: string; copyIcon: string; checkIcon: string }>()
const tokens = computed(() => highlight(props.code, props.lang))
const label = computed(() => langLabel(props.lang))
const copied = ref(false)
const lines = computed(() => props.code.split('\n').length)

async function copy() {
  try {
    await navigator.clipboard.writeText(props.code)
  } catch {
    // Clipboard API may be denied in a WebView: fall back to a transient selection.
    const area = document.createElement('textarea')
    area.value = props.code
    area.setAttribute('readonly', '')
    area.style.position = 'fixed'
    area.style.opacity = '0'
    document.body.appendChild(area)
    area.select()
    try { document.execCommand('copy') } catch { /* ignore */ }
    area.remove()
  }
  copied.value = true
  setTimeout(() => { copied.value = false }, 1500)
}
</script>

<template>
  <div class="md-code">
    <div class="md-code-head">
      <span class="md-code-lang">{{ label }}</span>
      <span v-if="lines > 1" class="md-code-lines">{{ lines }} 行</span>
      <button type="button" class="md-copy" :aria-label="copied ? '已复制' : '复制代码'" @click="copy">
        <BaseIcon :path="copied ? checkIcon : copyIcon" />{{ copied ? '已复制' : '复制' }}</button>
    </div>
    <pre class="md-pre"><code><span v-for="(tok, i) in tokens" :key="i" :class="'tok-' + tok.kind">{{ tok.text }}</span></code></pre>
  </div>
</template>
