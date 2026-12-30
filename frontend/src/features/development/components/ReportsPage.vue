<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useDevelopmentStore } from '../store'
import { developmentApi } from '../api'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import { useIcons } from '../../../shared/composables/useIcons'

/** 日报 / 周报: pick a range, generate from real records, edit, save a draft, copy (Markdown / Feishu),
 * export .md. Nothing is sent anywhere. Draft history is listed and deletable. */
const store = useDevelopmentStore()
const icons = useIcons()
const kind = ref<'daily' | 'weekly'>('daily')
const start = ref('')
const end = ref('')
const title = ref('')
const editing = ref<Record<string, string>>({})
const copied = ref('')
const el = ref<HTMLElement | null>(null)

onMounted(() => {
  const today = new Date()
  end.value = today.toISOString().slice(0, 10)
  start.value = end.value
  void store.loadDrafts()
})

const sections = computed(() => Object.entries(store.report?.sections || {}))
const drafts = computed(() => store.drafts)

function textOf(name: string, fallback: string) { return editing.value[name] ?? fallback }

async function generate() {
  editing.value = {}
  await store.loadReport(kind.value, start.value, end.value)
}

function markdown(): string {
  const head = `# ${title.value || (kind.value === 'weekly' ? '周报' : '日报')} ${start.value}${start.value !== end.value ? ' ~ ' + end.value : ''}`
  const body = sections.value.map(([name, s]) => `## ${name}\n${textOf(name, s.text) || '暂无记录'}`).join('\n\n')
  return [head, body, store.report?.warnings.length ? '> ' + store.report.warnings.join('；') : ''].filter(Boolean).join('\n\n')
}

async function copy(format: 'markdown' | 'feishu') {
  const text = format === 'feishu' ? markdown().replace(/## /g, '').replace(/# .*\n/, '').replace(/^- /gm, '• ') : markdown()
  try { await navigator.clipboard.writeText(text); copied.value = format === 'feishu' ? '已复制（飞书粘贴格式）' : '已复制 Markdown' }
  catch { copied.value = '复制失败，请手动选择文本。' }
  setTimeout(() => (copied.value = ''), 2500)
}

function download() {
  const blob = new Blob([markdown()], { type: 'text/markdown;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `${kind.value === 'weekly' ? '周报' : '日报'}-${start.value}.md`
  a.click()
  URL.revokeObjectURL(url)
}

async function save() {
  await store.saveDraft({ id: '', kind: kind.value, start: start.value, end: end.value, title: title.value,
    sections: Object.fromEntries(sections.value.map(([n, s]) => [n, textOf(n, s.text)])), markdown: markdown(), updated: '' })
}

async function openDraft(id: string) {
  const draft = drafts.value.find(d => d.id === id)
  if (!draft) return
  kind.value = draft.kind
  start.value = draft.start
  end.value = draft.end
  title.value = draft.title
  // A saved draft is shown as the current report so it can be edited further.
  store.report = { kind: draft.kind, start: draft.start, end: draft.end, hours: { written: 0, draft: 0 },
    counts: { commits: 0, merge_requests: 0, merged: 0, tasks: 0 }, warnings: [],
    sections: Object.fromEntries(Object.entries(draft.sections || {}).map(([n, t]) => [n, { text: t, sources: [], state: 'ok' }])) }
  editing.value = {}
}
</script>
<template>
  <div class="reports-page" ref="el">
    <header class="between page-head">
      <div><div class="byline">工作台</div><h2>日报与周报</h2><p class="hint">从研发记录生成，区分已提交与未提交工时；编辑后可保存草稿、复制或导出，不会自动发送。</p></div>
      <button type="button" class="mini" data-action="nav" data-id="dashboard">返回工作台</button>
    </header>
    <section class="card reports-form">
      <div class="reports-range">
        <select v-model="kind" aria-label="报告类型" @change="kind === 'weekly' && (start = end.slice(0, 8) + '01')"><option value="daily">日报</option><option value="weekly">周报</option></select>
        <label>开始 <input v-model="start" type="date" /></label>
        <label>结束 <input v-model="end" type="date" /></label>
        <input v-model="title" placeholder="标题（可选）" maxlength="120" />
        <button type="button" class="primary" :disabled="store.reportLoading" @click="generate"><BaseIcon :path="icons.sparkle || icons.check || ''" />生成</button>
      </div>
      <p v-if="store.reportError" class="warning">{{ store.reportError }}</p>
      <p v-if="store.reportLoading" class="hint">正在汇总研发记录…</p>
    </section>
    <section v-if="store.report" class="card report-body">
      <div class="dev-rollup">
        <span class="chip">{{ store.report.counts.tasks }} 项任务</span>
        <span class="chip">{{ store.report.counts.commits }} 条提交</span>
        <span class="chip">{{ store.report.counts.merge_requests }} 个合并请求（已合并 {{ store.report.counts.merged }}）</span>
        <span class="chip">已提交 {{ store.report.hours.written }} 小时 · 草稿 {{ store.report.hours.draft }} 小时</span>
      </div>
      <p v-for="w in store.report.warnings" :key="w" class="warning">{{ w }}</p>
      <div v-for="[name, section] in sections" :key="name" class="report-section">
        <div class="between"><strong>{{ name }}</strong><span v-if="section.sources.length" class="hint">{{ section.sources.length }} 条来源</span></div>
        <textarea :value="textOf(name, section.text)" rows="3" @input="editing[name] = ($event.target as HTMLTextAreaElement).value" />
      </div>
      <footer class="between">
        <span class="hint">{{ copied || '工时来自禅道写入记录；未提交的草稿单独统计。' }}</span>
        <div class="actions">
          <button type="button" @click="copy('markdown')">复制 Markdown</button>
          <button type="button" @click="copy('feishu')">复制（飞书）</button>
          <button type="button" @click="download">导出 .md</button>
          <button type="button" class="primary" @click="save">保存草稿</button>
        </div>
      </footer>
    </section>
    <section v-else-if="!store.reportLoading" class="card empty"><p>选择日期范围后点击「生成」。</p></section>
    <section v-if="drafts.length" class="card report-drafts">
      <div class="byline">历史草稿</div>
      <div v-for="d in drafts" :key="d.id" class="report-draft-row">
        <button type="button" class="text" @click="openDraft(d.id)">{{ d.title || (d.kind === 'weekly' ? '周报' : '日报') }} {{ d.start }}{{ d.start !== d.end ? ' ~ ' + d.end : '' }}</button>
        <span class="hint">{{ (d.updated || '').slice(0, 16) }}</span>
        <button type="button" class="mini quiet" @click="store.deleteDraft(d.id)">删除</button>
      </div>
    </section>
    <p v-if="store.error" class="warning">{{ store.error }}</p>
  </div>
</template>
