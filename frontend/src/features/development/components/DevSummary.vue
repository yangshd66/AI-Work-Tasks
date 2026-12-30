<script setup lang="ts">
import { computed, ref } from 'vue'
import { useDevelopmentStore } from '../store'
import { SUMMARY_HINTS } from '../selectors'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import { useIcons } from '../../../shared/composables/useIcons'

/** AI 整理工作成果: eight sections, each with its sources. Triggered by the user only; an
 * unchanged record reuses the earlier result. Text is editable before copying / saving. */
const store = useDevelopmentStore()
const icons = useIcons()
const editing = ref<Record<string, string>>({})
const engine = ref<'auto' | 'rules' | 'model'>('auto')

const sections = computed(() => Object.entries(store.summary?.sections || {}))
const showSources = ref('')

function textOf(name: string, current: string) { return editing.value[name] ?? current }
function edit(name: string, value: string) { editing.value[name] = value }
async function generate(force = false) {
  editing.value = {}
  await store.summarize(force, engine.value === 'auto' ? '' : engine.value)
}
function copy() {
  const text = sections.value.map(([name, s]) => `## ${name}\n${textOf(name, s.text) || '暂无记录'}`).join('\n\n')
  void navigator.clipboard?.writeText(text)
}
</script>
<template>
  <section class="card dev-summary" id="dev-summary">
    <header class="between">
      <div>
        <div class="byline">AI 整理工作成果</div>
        <h3>{{ store.record?.name }}</h3>
      </div>
      <div class="actions">
        <select v-model="engine" aria-label="整理方式">
          <option value="auto">模型 + 规则</option>
          <option value="rules">仅按规则</option>
        </select>
        <button type="button" class="primary" :disabled="store.summaryLoading" @click="generate(false)">
          <BaseIcon :path="icons.sparkle || icons.check || ''" />{{ store.summary ? '重新整理' : '整理成果' }}
        </button>
      </div>
    </header>
    <p v-if="store.summaryCached" class="hint">研发记录没有变化，显示的是上次的整理结果。</p>
    <p v-if="store.summaryLoading" class="hint">正在整理…</p>
    <template v-else-if="sections.length">
      <p v-for="w in store.summary?.warnings || []" :key="w" class="warning">{{ w }}</p>
      <div class="dev-summary-grid">
        <div v-for="[name, section] in sections" :key="name" class="dev-section" :class="section.state">
          <div class="between">
            <strong>{{ name }}</strong>
            <button type="button" class="text" :title="SUMMARY_HINTS[name] || ''" @click="showSources = showSources === name ? '' : name">{{ section.sources.length }} 条来源</button>
          </div>
          <textarea :value="textOf(name, section.text)" rows="2" :placeholder="section.state === 'empty' ? '暂无记录' : ''" @input="edit(name, ($event.target as HTMLTextAreaElement).value)" />
          <ul v-if="showSources === name" class="dev-sources">
            <li v-for="s in section.sources" :key="s.kind + s.id + s.at">{{ s.kind }} · {{ s.id }} · {{ s.at.slice(0, 16) }} {{ s.title }}</li>
          </ul>
        </div>
      </div>
      <footer class="between">
        <span class="hint">引擎：{{ store.summary?.engine === 'model' ? '模型改写' : '规则整理' }} · 每项均可查看来源</span>
        <div class="actions">
          <button type="button" @click="copy">复制</button>
          <button type="button" class="text" :disabled="store.summaryLoading" @click="generate(true)">强制重新整理</button>
        </div>
      </footer>
    </template>
    <p v-else class="hint">从提交、合并请求、会话和工时记录整理成果；不会添加没有记录的内容。</p>
  </section>
</template>
