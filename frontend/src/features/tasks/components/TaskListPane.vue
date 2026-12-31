<script setup lang="ts">
import { computed } from 'vue'
import { useTasksStore } from '../store'
import SearchBox from '../../../shared/components/SearchBox.vue'
import FilterSelect from '../../../shared/components/FilterSelect.vue'
import Pagination from '../../../shared/components/Pagination.vue'
import { LABEL_NAMES } from '../types'
import { statusLabel, weekLabel } from '../selectors'
import { taskNumber } from '../../projects/personal'
import { PERSONAL_SCOPES } from '../../projects/types'
import PersonalScopes from '../../projects/components/PersonalScopes.vue'

/** Left pane: search, week navigation, project + scope filters and the task rows. */
const store = useTasksStore()
const weekChoices = computed(() => {
  const options = store.weeks.map((w): [string, string] => [w, weekLabel(w)])
  if (store.personal) options.unshift(['', '全部周次'])
  return options
})
const scopes = computed(() => [
  ['open', `未完成 ${store.counts.open}`], ['done', `已完成 ${store.counts.done}`], ['cancelled', `已取消 ${store.counts.cancelled}`], ['', `全部 ${store.counts.all}`]
] as [string, string][])
</script>
<template>
  <section class="list">
    <div class="filters">
      <SearchBox :model-value="store.filters.query" placeholder="搜索任务、项目或编号" icon="search" @update:model-value="store.setFilter('query', $event)" />
      <div class="inline">
        <div class="week-nav">
          <button type="button" class="mini" aria-label="上一周" @click="store.shiftWeek(-1)">‹</button>
          <FilterSelect :model-value="store.filters.week" :options="weekChoices" label="按周查看" @update:model-value="store.setWeek($event)" />
          <button type="button" class="mini" aria-label="下一周" :disabled="!store.filters.week || store.filters.week >= store.seed.week" @click="store.shiftWeek(1)">›</button>
        </div>
        <FilterSelect :model-value="store.filters.project" :options="store.projects" label="按项目筛选" @update:model-value="store.setFilter('project', $event)" />
        <FilterSelect :model-value="store.filters.sort" :options="[['updated', '最近更新'], ['deadline', '截止日期'], ['name', '名称']]" label="排序" @update:model-value="store.setFilter('sort', $event as 'updated')" />
      </div>
      <PersonalScopes v-if="store.personal" :groups="store.groups" :current="store.scope" @change="store.setScope" />
      <div v-else class="scopes">
        <button v-for="[id, label] in scopes" :key="id" type="button" :class="{ current: store.filters.scope === id }" @click="store.setFilter('scope', id as '' | 'open' | 'done' | 'cancelled')">{{ label }}</button>
      </div>
    </div>
    <div id="rows" class="rows">
      <button v-for="item in store.shown" :key="item.task.key" type="button" class="row" :class="{ selected: item.task.key === store.selected, finished: item.finished, incomplete: item.task.missing?.length }"
        :data-action="'detail'" :data-id="item.task.key" :title="item.task.missing?.length ? '待完善：' + item.task.missing.join('、') : ''">
        <div class="meta">
          <span class="clip">{{ store.personal ? taskNumber(item.task) : item.task.week ? '#' + item.task.id : '本机任务' }}</span>
          <span class="status" :class="item.task.status">{{ statusLabel(item.task) }}</span>
          <span v-for="id in item.task.labels || []" :key="id" class="tag task-label" :class="'label-' + id">{{ LABEL_NAMES[id] || id }}</span>
          <span v-if="item.task.bug" class="tag bug-tag">Bug #{{ item.task.bug }}</span>
          <i v-if="item.task.missing?.length" class="dot" aria-label="有必填项未填写"></i>
        </div>
        <strong>{{ item.task.name }}</strong>
        <span class="hours-bar" :title="`预计 ${item.hours.estimate}h · 已消耗 ${item.hours.consumed}h · 剩余 ${item.hours.remaining}h`"><i :style="{ width: item.hours.percent + '%' }"></i><b>{{ item.hours.consumed }}<small>/{{ item.hours.estimate }}h</small></b></span>
        <span v-if="item.task.today && (item.task.today.written || item.task.today.draft)" class="day-hours" :class="{ 'has-draft': item.task.today.draft }"
          :title="`今天：已写入 ${item.task.today.written}h${item.task.today.draft ? ` · 草稿 ${item.task.today.draft}h` : ''}`">{{ item.task.today.written ? item.task.today.written + 'h' : '' }}<b v-if="item.task.today.draft">+{{ item.task.today.draft }}h</b></span>
        <div class="meta">
          <span class="clip">{{ item.task.project || '未分配项目' }}</span>
          <span v-if="item.task.deadline && !item.task.deadline.startsWith('0000')" :class="{ late: item.late }">{{ item.task.deadline.slice(5) }} 截止</span>
        </div>
      </button>
      <div v-if="!store.shown.length" class="nothing">
        <template v-if="store.personal && store.hasAny">
          {{ store.groups[store.scope].length ? '没有匹配的任务，请调整搜索、周次或项目筛选。' : '暂无' + PERSONAL_SCOPES[store.scope] + '任务。' }}
        </template>
        <template v-else>{{ store.hasAny ? '没有符合条件的任务，试试清空搜索或项目筛选。' : (store.seed.zentaoReady ? '本周还没有任务。可以同步禅道、导入任务或新建本机任务。' : '连接禅道，获取指派给你的任务。也可以先建一项本机任务。') }}</template>
        <div v-if="!store.hasAny" class="actions">
          <button v-if="store.seed.zentaoReady" type="button" class="primary" data-action="sync">同步禅道</button>
          <button v-else type="button" class="primary" data-action="nav" data-id="settings" data-section="connections">连接禅道</button>
          <button type="button" data-action="new">新建本机任务</button>
        </div>
      </div>
      <Pagination v-if="store.filtered.length > store.shown.length" :total="store.filtered.length" :shown="store.shown.length" label="项" @more="store.more()" />
    </div>
  </section>
</template>
