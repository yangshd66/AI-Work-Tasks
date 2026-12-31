<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import ConfirmDialog from '../../shared/components/ConfirmDialog.vue'
import EmptyState from '../../shared/components/EmptyState.vue'
import FilterSelect from '../../shared/components/FilterSelect.vue'
import Pagination from '../../shared/components/Pagination.vue'
import { useConfirm } from '../../shared/composables/useConfirm'
import { REQ_STAGES } from '../requirements/domain'
import { EMPLOYEE_ROLES, ROLE_META } from '../roles'
import ProjectOverview from './ProjectOverview.vue'
import { connectTeam, loadBoard, signalLabels, type DeliveryBoard, type DeliveryRuntime } from './api'
import {
  byFollowUp, byReceipt, cards, catalog, initial, metrics, pairKey, productLabel,
  projectLabel, projectProgress, receiptCounts, scope, selectRows
} from './selectors'
import RequirementRow from './RequirementRow.vue'
import SummaryPanel from './SummaryPanel.vue'

const props = defineProps<{ runtime: DeliveryRuntime }>()
const confirm = useConfirm()
const data = shallowRef<DeliveryBoard>()
const request = ref(''), error = ref(''), directory = ref('')
const showTeam = ref(false), showBrief = ref(false)
const filters = ref(initial()), expanded = ref(''), limit = ref(30)
const projects = computed(() => data.value ? catalog(data.value) : [])
const nameWithId = (name: string, id: string) => !id || name.endsWith('#' + id) ? name : name + ' #' + id
const productOptions = computed<[string,string][]>(() => [
  ['', '全部产品'],
  ...new Map(projects.value.filter(p => p.product).map(p => [p.product, nameWithId(productLabel(p), p.product)])).entries()
])
const projectOptions = computed<[string,string][]>(() => [
  ['', '全部项目'],
  ...projects.value.filter(p => !filters.value.product || filters.value.product === p.product)
    .map((p): [string,string] => [pairKey(p), (filters.value.product ? '' : productLabel(p) + ' / ') +
      nameWithId(projectLabel(p), p.project)])
])
const stages: [string, string][] = [['','全部阶段'], ...REQ_STAGES.map((s): [string, string] => [s.key, s.label])]
const selected = computed(() => projects.value.find(p => pairKey(p) === filters.value.project))
const readable = computed(() => selected.value?.project && data.value?.projects.some(p => pairKey(p) === filters.value.project))
const remote = computed(() => data.value?.remote && pairKey(data.value.remote) === filters.value.project ? data.value.remote : null)
const reasons: [string, string][] = [['', '跟进原因不限'], ['any', '仅需跟进'], ...Object.entries(signalLabels)]
const hasAttention = computed(() => data.value?.requirements.some(r => r.attention))
const base = computed(() => scope(data.value?.requirements || [], filters.value))
const scoped = computed(() => byFollowUp(base.value, filters.value))
// Role counts keep the other filters but do not exclude the unselected roles.
const followCounts = computed(() => {
  const eligible = selectRows(byReceipt(base.value, filters.value.receipt), filters.value.filter)
  return EMPLOYEE_ROLES.map(role => ({
    role, name: ROLE_META[role].short, count: byFollowUp(eligible, { reason: filters.value.reason, role }).length
  }))
})
const hasReceipts = computed(() => data.value?.requirements.some(r => r.receipt))
const countsByReceipt = computed(() => receiptCounts(selectRows(scoped.value, filters.value.filter)))
const filtered = computed(() => byReceipt(scoped.value, filters.value.receipt))
const rows = computed(() => selectRows(filtered.value, filters.value.filter))
const numbers = computed(() => metrics(rows.value))
const progress = computed(() => projectProgress(rows.value, filters.value))
const list = ref<HTMLElement>()
async function locate(id: string) {
  const index = rows.value.findIndex(r => r.id === id)
  if (index < 0) return
  limit.value = Math.max(limit.value, Math.ceil((index + 1) / 30) * 30)
  expanded.value = id
  await nextTick()
  const row = list.value?.querySelector<HTMLElement>('.dv-row[aria-expanded="true"]')
  row?.focus({ preventScroll: true })
  row?.scrollIntoView?.({ block: 'start' })
}
const busy = computed(() => !!request.value)
const team = computed(() => data.value?.team)
const online = computed(() => team.value?.enabled && team.value?.online)

watch(() => filters.value.product, () => { filters.value.project = '' }, { flush:'sync' })
watch(filters, () => { limit.value = 30; expanded.value = '' }, { deep:true })
let disposed = false
onBeforeUnmount(() => { disposed = true; confirm.settle(false) })
onMounted(() => { void refresh() })

async function refresh(action: 'load' | 'remote' | 'connect' | 'disconnect' = 'load') {
  if (busy.value) return
  const binding = action === 'connect' || action === 'disconnect'
  const path = action === 'disconnect' ? '' : directory.value.trim()
  if (action === 'connect' && !path) return
  if (action === 'remote' && !readable.value) return
  error.value = ''
  request.value = action
  try {
    if (binding && !await confirm.ask(path
      ? { title:'连接团队目录', message:'将只读查看此目录的共享需求。请确认这是可信的团队共享目录。\n' + path, okLabel:'确认连接' }
      : { title:'断开团队目录', message:'仅移除本机管理端连接，保留共享目录中的所有记录。', okLabel:'确认断开' })) return
    const next = binding
      ? await connectTeam(props.runtime.transport, path)
      : await loadBoard(props.runtime.transport, action === 'remote' ? selected.value : undefined)
    if (disposed) return
    data.value = next
    if (binding) {
      filters.value = initial()
      showTeam.value = showBrief.value = false
    }
    if (binding || !showTeam.value) directory.value = next.team.directory
    if (!hasAttention.value) {
      filters.value.role = ''
      filters.value.reason = ''
    }
    if (!hasReceipts.value) filters.value.receipt = 'all'
    if (filters.value.product && !productOptions.value.some(p => p[0] === filters.value.product)) filters.value.product = ''
    if (!selected.value) filters.value.project = ''
  } catch (e) {
    if (!disposed) error.value = e instanceof Error && e.message ? e.message : '读取失败，请稍后重试。'
  } finally {
    request.value = ''
  }
}

async function pick() {
  if (busy.value) return
  request.value = 'pick'
  error.value = ''
  try {
    const value = await props.runtime.pickDirectory()
    if (value && !disposed) directory.value = value
  } catch { error.value = '无法打开目录选择器，请手动填写路径。' }
  finally { request.value = '' }
}
</script>

<template>
  <div class="page delivery-view" data-vue="1">
    <div class="dv-line">
      <strong>{{ !team ? '交付数据' : !team.enabled ? '未连接团队目录' : online ? '团队共享 · 只读' : '团队目录离线' }}</strong>
      <small v-if="data?.updated">读取于 {{ data.updated.slice(0, 16).replace('T',' ') }}</small>
      <span class="dv-flex"></span>
      <button type="button" class="quiet" :disabled="busy" :aria-expanded="showTeam" @click="showTeam = !showTeam">团队目录</button>
      <button type="button" :disabled="busy" @click="refresh()">刷新看板</button>
      <button type="button" class="primary" :disabled="!rows.length || busy || !!error" :aria-expanded="showBrief"
        @click="showBrief = !showBrief">{{ showBrief ? '收起简报' : '交付简报与 AI 汇总' }}</button>
    </div>
    <div v-if="request && request !== 'pick' && !confirm.pending.current" role="status">
      {{ request === 'remote' ? '正在读取所选项目的禅道任务和 Bug…' : '正在读取交付数据…' }}
    </div>
    <p v-if="error" role="alert">{{ error }}{{ data ? ' 仍显示上次读取的数据。' : '' }}</p>
    <form v-if="showTeam" class="dv-box dv-stack" @submit.prevent="refresh('connect')">
      <p>选择员工端已启用的团队共享目录。仅查看团队已共享、未归档的需求。断开连接不会删除任何记录。</p>
      <div class="dv-line">
        <input v-model="directory" data-vue="1" class="dv-flex" aria-label="团队共享目录" placeholder="输入已挂载的团队目录路径" :disabled="busy" />
        <button type="button" :disabled="busy" @click="pick">选择目录</button>
        <button type="submit" :disabled="busy || !directory.trim() || directory.trim() === team?.directory" class="primary">{{ team?.enabled ? '切换目录' : '连接目录' }}</button>
        <button v-if="team?.enabled" type="button" class="quiet" :disabled="busy" @click="refresh('disconnect')">断开连接</button>
      </div>
    </form>
    <template v-if="data">
      <p v-for="(message,i) in data.warnings" :key="i" role="alert">{{ message }}</p>
      <div class="dv-filters">
        <FilterSelect v-model="filters.product" label="产品" :options="productOptions" :disabled="busy" />
        <FilterSelect v-model="filters.project" label="项目" :options="projectOptions" :disabled="busy" />
        <FilterSelect v-model="filters.stage" label="阶段" :options="stages" />
        <input v-model="filters.keyword" type="search" data-vue="1" aria-label="搜索交付记录" placeholder="搜需求、任务、负责人或 Bug" />
        <button type="button" class="quiet" :disabled="busy" @click="filters = initial()">重置</button>
      </div>
      <div v-if="projects.some(p => p.project)" class="dv-line">
        <button v-if="readable" type="button" :disabled="busy" @click="refresh('remote')">读取禅道项目</button>
        <small v-if="!selected?.project">选择具体项目后可读取禅道任务与 Bug。</small>
        <small v-else-if="!readable">该项目关联待核对，暂时无法读取禅道数据。</small>
        <small v-else>禅道按整个项目单独统计，不计入共享需求或简报。</small>
      </div>
      <div v-if="remote" class="dv-box dv-line">
        <strong>禅道 · {{ selected?.projectName }}</strong>
        <span v-if="remote.tasks">已确认归属的任务 {{ remote.tasks.total }} 项，完成 {{ remote.tasks.done }}，延期 {{ remote.tasks.overdue }}（不含已取消）</span>
        <span v-else>未获取任务数据</span>
        <span v-if="remote.bugs">Bug {{ remote.bugs.total }} 个，待修复 {{ remote.bugs.active }}，待回归 {{ remote.bugs.resolved }}，已关闭 {{ remote.bugs.closed }}，未关联 {{ remote.bugs.unlinked }}</span>
        <span v-else>未获取 Bug 数据</span>
      </div>
      <EmptyState v-if="!online" :title="team?.enabled ? '暂时无法读取共享需求' : '连接团队目录，查看各角色的交付进度'"
        text="请确认管理端与员工端挂载同一共享目录，并由产品经理共享需求。">
        <button v-if="!showTeam" type="button" @click="showTeam = true">{{ team?.enabled ? '检查目录' : '连接团队目录' }}</button>
      </EmptyState>
      <template v-else>
        <div class="dv-cards" aria-label="快速筛选">
          <button v-for="[key,label] in cards" :key="key" type="button" :aria-pressed="filters.filter === key"
            @click="filters.filter = filters.filter === key ? 'all' : key">
            <span>{{ label }}</span>
            <strong :class="{ 'dv-late': key === 'late' && selectRows(filtered,key).length }">{{ selectRows(filtered, key).length }}</strong>
          </button>
        </div>
        <small v-if="filters.filter === 'soon'">需求或未完成的任务在今天及随后两天内到期，已延期和已发布的需求不重复计入。</small>
        <div v-if="hasReceipts" class="dv-line" role="group" aria-label="本轮交接">
          <strong>本轮交接</strong>
          <button v-for="{ key, label, count } in countsByReceipt" :key="key" type="button"
            :aria-pressed="filters.receipt === key" :class="filters.receipt === key ? 'primary' : 'quiet'"
            @click="filters.receipt = key">{{ label }} {{ count }}</button>
          <small v-if="filters.receipt === 'pending'">含部分接手，按交接时间从早到晚排列。</small>
          <small v-else-if="filters.receipt === 'unassigned'">按交接时间从早到晚排列。</small>
        </div>
        <div v-if="hasAttention" class="dv-line dv-follow-filter" role="group" aria-label="跟进筛选">
          <FilterSelect v-model="filters.reason" label="跟进原因" :options="reasons" />
          <strong>需跟进的角色</strong>
          <button v-for="{ role, name, count } in followCounts" :key="role" type="button"
            :aria-pressed="filters.role === role" :class="filters.role === role ? 'primary' : 'quiet'"
            @click="filters.role = filters.role === role ? '' : role">{{ name }} {{ count }}</button>
          <small>按需求计数，可涉及多个角色。</small>
        </div>
        <ProjectOverview v-if="progress.length && (hasAttention || progress.length > 1)"
          :groups="progress" :project="filters.project" :busy="busy"
          @select="filters.project = $event" @locate="locate" />
        <SummaryPanel v-if="showBrief && rows.length && !busy && !error" :rows="rows" :today="data.today" :summarize="runtime.summarize" :transport="runtime.transport" />
        <div class="dv-line">
          <h3>交付明细 · {{ rows.length }} 项</h3>
          <small>任务完成 {{ numbers.任务完成 }} / {{ numbers.任务总数 }}</small>
          <small>协作 Bug　待修复 {{ numbers.待修复缺陷 }}　待回归 {{ numbers.待回归缺陷 }}　已关闭 {{ numbers.已关闭缺陷 }}</small>
        </div>
        <div v-if="rows.length" ref="list" class="dv-list">
          <RequirementRow v-for="r in rows.slice(0, limit)" :key="r.id" :req="r" :follow-up="filters" :expanded="expanded === r.id"
            @toggle="expanded = expanded === r.id ? '' : r.id" />
          <Pagination :shown="limit" :total="rows.length" label="需求" @more="limit += 30" />
        </div>
        <EmptyState v-else :title="!data.requirements.length ? '团队目录暂未读取到共享需求' : '没有符合条件的需求'"
          :text="!data.requirements.length ? '请核对目录和读取权限，或请产品经理从需求详情共享。' : '清除搜索内容或切换筛选条件。'" />
      </template>
    </template>
    <ConfirmDialog :store="confirm" />
  </div>
</template>
