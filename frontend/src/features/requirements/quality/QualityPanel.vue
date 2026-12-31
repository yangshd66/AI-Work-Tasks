<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import type { WorkspaceTransport } from '../../../api/workspaceClient'
import FilterSelect from '../../../shared/components/FilterSelect.vue'
import Pagination from '../../../shared/components/Pagination.vue'
import StatusTag from '../../../shared/components/StatusTag.vue'
import { readCase, readOptions, readQuality, type Quality, type Run } from './api'

const props = defineProps<{
  transport: WorkspaceTransport
  role: 'dev' | 'qa' | 'product'
  requirementId?: string
  importCase?: (body: Record<string, unknown>) => Promise<boolean>
  importedCases?: readonly { remoteCaseId?: string; remoteCaseVersion?: string }[]
}>()
const projectView = computed(() => !props.requirementId && props.role === 'qa')
const expanded = ref(false)
const loading = ref(false)
const error = ref('')
const options = shallowRef<Awaited<ReturnType<typeof readOptions>>>([])
const selected = ref('')
const projectOptions = computed<[string, string][]>(() => [
  ['', '选择项目…'],
  ...options.value.map(p => [p.product + '/' + p.project,
    (p.product_name || '产品 #' + p.product) + ' / ' + p.name + ' #' + p.project] as [string, string])
])
const data = shallowRef<Quality>()
const view = ref<'runs' | 'bugs' | 'unlinked'>('runs')
const query = ref('')
const testId = ref('')
const result = ref('')
const limit = ref(10)
const opened = ref('')
const detail = shallowRef<Awaited<ReturnType<typeof readCase>>>()
const caseError = ref(false)
const adding = ref(false)
const importError = ref(false)
const added = ref(new Set<string>())
const sourceKey = (run: Run) => run.case_id + '/' + run.version
const imported = (run: Run) => added.value.has(sourceKey(run)) || props.importedCases?.some(c =>
  c.remoteCaseId === run.case_id && c.remoteCaseVersion === run.version)
const canAdd = (run: Run) => props.role === 'qa' && !!props.requirementId && !!props.importCase &&
  !!run.story_id && !!run.version
let generation = 0
let caseGeneration = 0
let importGeneration = 0

const labels: Record<string, string> = {
  pass: '通过', fail: '失败', blocked: '阻塞', skip: '跳过', none: '未执行', n_a: '不适用',
  wait: '未开始', doing: '进行中', done: '已完成', active: '激活', resolved: '已解决', closed: '已关闭'
}
const label = (status: string) => labels[status] || status || '未填写'
const tone = (status: string) => {
  if (['pass', 'done', 'closed', 'resolved'].includes(status)) return 'done'
  if (['blocked', 'fail', 'active'].includes(status)) return 'cancel'
  return 'wait'
}
const matches = (...fields: string[]) => fields.join(' ').toLowerCase().includes(query.value.trim().toLowerCase())
const testOptions = computed<[string, string][]>(() => [
  ['', '全部测试单'],
  ...(data.value?.test_tasks ?? []).map(t => [t.id, '#' + t.id + ' ' + t.name + ' · ' + label(t.status)] as [string, string])
])
const test = computed(() => data.value?.test_tasks.find(t => t.id === testId.value))
const resultOptions = computed<[string, string][]>(() => {
  const results = new Set(data.value?.runs.map(r => r.result || 'none'))
  return [['', '全部结果'], ...Array.from(results, v => [v, label(v)] as [string, string])]
})
const runs = computed(() => (data.value?.runs ?? []).filter(r =>
  (!testId.value || testId.value === r.test_task_id) && (!result.value || result.value === (r.result || 'none')) &&
  matches(r.title, r.id, r.case_id, r.test_task_id, r.story_id)))
const unlinked = computed(() => (data.value?.bugs ?? []).filter(b =>
  !b.story_id && !b.task_id && !b.case_id && !b.test_task_id))
const bugs = computed(() => (view.value === 'unlinked' ? unlinked.value : data.value?.bugs ?? [])
  .filter(b => matches(b.title, b.id, b.owner, b.story_id, b.task_id, b.case_id, b.test_task_id, label(b.status))))

function closeCase() {
  caseGeneration++
  importError.value = false
  opened.value = ''
  detail.value = undefined
  caseError.value = false
}
function resetFilters() {
  query.value = result.value = testId.value = ''
  limit.value = 10
  closeCase()
}
watch(view, resetFilters)
watch([query, result, testId], () => { limit.value = 10; closeCase() })
watch([() => props.requirementId, () => props.role], () => {
  generation++
  importGeneration++
  added.value.clear()
  adding.value = false
  expanded.value = loading.value = false
  selected.value = error.value = ''
  options.value = []
  data.value = undefined
  resetFilters()
})
onBeforeUnmount(() => { generation++; caseGeneration++; importGeneration++ })

async function load() {
  const stamp = ++generation
  const selection = options.value.find(p => p.product + '/' + p.project === selected.value)
  data.value = undefined
  error.value = ''
  loading.value = true
  view.value = 'runs'
  resetFilters()
  try {
    if (projectView.value && !selection) {
      const rows = await readOptions(props.transport)
      if (stamp === generation) options.value = rows
    } else {
      const target = props.requirementId ? { id: props.requirementId }
        : selection && { product: selection.product, project: selection.project }
      if (!target) return
      const response = await readQuality(props.transport, target)
      if (stamp === generation) data.value = response
    }
  } catch {
    if (stamp === generation) error.value = '无法读取禅道数据，请核对项目关联、连接与访问权限后重试。'
  } finally {
    if (stamp === generation) loading.value = false
  }
}
function toggle() {
  expanded.value = !expanded.value
  if (expanded.value) void load()
  else { generation++; closeCase() }
}

async function showCase(run: Run) {
  if (!data.value || !run.version) return
  const same = opened.value === run.id
  closeCase()
  if (same) return
  opened.value = run.id
  const stamp = caseGeneration
  try {
    const value = await readCase(props.transport, data.value, props.requirementId || '', run)
    if (stamp === caseGeneration) detail.value = value
  } catch {
    if (stamp === caseGeneration) caseError.value = true
  }
}

async function addCase(run: Run) {
  if (!data.value || !props.importCase || !canAdd(run) || imported(run) || adding.value) return
  const request = ++importGeneration
  const stamp = caseGeneration
  adding.value = true
  importError.value = false
  try {
    const ok = await props.importCase({
      product: data.value.product, project: data.value.project, test_task_id: run.test_task_id,
      case_id: run.case_id, version: run.version, run_id: run.id
    })
    if (ok && request === importGeneration) added.value.add(sourceKey(run))
    if (stamp === caseGeneration) importError.value = !ok
  } catch {
    if (stamp === caseGeneration) importError.value = true
  } finally {
    if (request === importGeneration) adding.value = false
  }
}
</script>

<template>
  <section v-if="projectView || requirementId" class="req-sync" aria-label="禅道测试与缺陷" data-vue="1">
    <div class="between requirement-scope muted">
      <button type="button" class="link" :aria-expanded="expanded" @click="toggle">
        {{ expanded ? '收起' : '查看' }}{{ projectView ? '项目' : '需求' }}测试与 Bug
      </button>
      <span>禅道 · 只读</span>
    </div>
    <div v-if="expanded" class="req-sync-body">
      <div class="req-sync-row">
        <FilterSelect v-if="projectView" v-model="selected" class="grow" label="禅道项目" :options="projectOptions"
          :disabled="!options.length" @update:model-value="load" />
        <span v-else class="grow muted">仅显示与此需求有明确关联的记录</span>
        <button type="button" class="quiet" :disabled="loading" @click="load">{{ error ? '重试' : '刷新' }}</button>
      </div>
      <p v-if="loading" role="status">正在读取禅道数据…</p>
      <p v-else-if="error" class="notice error" role="alert">{{ error }}</p>
      <p v-else-if="!data && !options.length" class="hint">尚无可选项目，请先同步禅道需求或核对项目绑定。</p>
      <template v-else-if="data">
        <p v-for="(warning, index) in data.warnings" :key="index" class="warning" role="status">{{ warning }}</p>
        <div class="req-sync-row" role="group" aria-label="测试与缺陷分类">
          <button type="button" :aria-pressed="view === 'runs'" :class="view === 'runs' ? 'primary' : 'quiet'"
            @click="view = 'runs'">执行记录 {{ data.runs.length }}</button>
          <button type="button" :aria-pressed="view === 'bugs'" :class="view === 'bugs' ? 'primary' : 'quiet'"
            @click="view = 'bugs'">{{ projectView ? 'Bug' : '关联 Bug' }} {{ data.bugs.length }}</button>
          <button v-if="projectView" type="button" :aria-pressed="view === 'unlinked'"
            :class="view === 'unlinked' ? 'primary' : 'quiet'" @click="view = 'unlinked'">未关联 {{ unlinked.length }}</button>
          <input v-model="query" class="grow" type="search" aria-label="搜索测试与缺陷" placeholder="搜索标题或编号">
        </div>

        <template v-if="view === 'runs'">
          <div class="req-sync-row">
            <FilterSelect v-model="testId" class="grow" :options="testOptions" label="测试单" />
            <FilterSelect v-model="result" :options="resultOptions" label="执行结果" />
            <span class="muted">{{ data.test_tasks.length }} 个测试单 · {{ runs.length }} 条记录</span>
          </div>
          <div v-if="test" class="req-sync-row muted">
            <span>负责人 {{ test.owner || '未填写' }}</span>
            <span>{{ test.begin || '未定' }} 至 {{ test.end || '未定' }}</span>
          </div>
          <p v-if="!runs.length" class="hint">{{ data.runs.length ? '未找到匹配的执行记录。' : '暂无可显示的执行记录。' }}</p>
          <article v-for="run in runs.slice(0, limit)" :key="run.id" class="req-sync-tasks">
            <div class="req-sync-row">
              <StatusTag :label="label(run.result || 'none')" :tone="tone(run.result)" />
              <strong class="grow">{{ run.title || '禅道未填写用例标题' }}</strong>
              <button v-if="run.version" type="button" class="link" :aria-expanded="opened === run.id"
                @click="showCase(run)">{{ opened === run.id ? '收起步骤' : '查看步骤' }}</button>
              <span v-else>缺少用例版本</span>
            </div>
            <p class="muted">测试单 #{{ run.test_task_id }} · 执行 #{{ run.id }} · 用例 #{{ run.case_id }}
              <template v-if="run.version">v{{ run.version }}</template>
              · {{ run.story_id ? '需求 #' + run.story_id : '未关联需求' }}
              <template v-if="run.last_run"> · {{ run.last_run }}</template>
            </p>
            <section v-if="opened === run.id" class="req-sync-preview">
              <p v-if="caseError" role="alert">无法读取用例步骤，请核对权限与用例版本后重试。</p>
              <p v-else-if="!detail" role="status">正在读取用例…</p>
              <template v-else>
                <strong>{{ detail.title || '用例 #' + run.case_id }}</strong>
                <p v-if="detail.result && detail.result !== run.result">本次读取的结果为{{ label(detail.result) }}，请刷新执行记录。</p>
                <p class="req-sync-text">前置条件　{{ detail.precondition || '禅道未填写' }}</p>
                <p v-if="!detail.steps.length" class="hint">禅道未填写步骤。</p>
                <ol v-else>
                  <li v-for="(step, index) in detail.steps" :key="index">
                    <p class="req-sync-text">{{ step.desc || '禅道未填写' }}</p>
                    <p class="req-sync-text muted">预期　{{ step.expect || '禅道未填写' }}</p>
                  </li>
                </ol>
                <div v-if="canAdd(run)" class="req-sync-row">
                  <p v-if="imported(run)" class="muted" role="status">该版本已加入回归用例，可在「测试验收」中查看。</p>
                  <template v-else>
                    <span class="grow muted">复制到本轮测试，需重新执行。禅道记录保持不变。</span>
                    <button type="button" class="primary" :disabled="adding" @click="addCase(run)">
                      {{ adding ? '正在加入…' : '加入回归用例' }}
                    </button>
                    <p v-if="importError" role="alert">未能加入回归用例，请核对需求与用例版本后重试。</p>
                  </template>
                </div>
              </template>
            </section>
          </article>
          <Pagination :total="runs.length" :shown="limit" @more="limit += 10" />
        </template>

        <template v-else>
          <p v-if="view === 'unlinked'" class="hint">这些 Bug 已归入项目，尚未关联需求、任务、用例或测试单。</p>
          <p v-if="!bugs.length" class="hint">{{ !projectView && !query ? '未查到明确关联的 Bug，项目仍可能有未关联的缺陷。' : '未找到匹配的 Bug。' }}</p>
          <article v-for="bug in bugs.slice(0, limit)" :key="bug.id" class="req-sync-tasks">
            <div class="req-sync-row">
              <StatusTag :label="label(bug.status)" :tone="tone(bug.status)" />
              <strong class="grow">#{{ bug.id }} {{ bug.title || '禅道未填写标题' }}</strong>
              <span v-if="bug.severity">严重程度 {{ bug.severity }}</span>
              <span>负责人 {{ bug.owner || '未指派' }}</span>
            </div>
            <p class="muted">
              {{ [bug.story_id && '需求 #' + bug.story_id, bug.task_id && '任务 #' + bug.task_id,
                bug.case_id && '用例 #' + bug.case_id, bug.test_task_id && '测试单 #' + bug.test_task_id]
                .filter(Boolean).join(' · ') || '未关联' }}
            </p>
          </article>
          <Pagination :total="bugs.length" :shown="limit" @more="limit += 10" />
        </template>
      </template>
    </div>
  </section>
</template>
