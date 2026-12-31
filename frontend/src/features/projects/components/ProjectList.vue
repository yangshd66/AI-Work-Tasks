<script setup lang="ts">
import { computed } from 'vue'
import ProjectCard from './ProjectCard.vue'
import PersonalScopes from './PersonalScopes.vue'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import { useProjectsStore } from '../store'

const props = defineProps<{ icons: Record<string, string> }>()
const store = useProjectsStore()
// The search box keeps id="search" so the existing CSS applies; the legacy input listener
// must leave it alone (data-vue="1"), the store drives filtering here.
const query = computed({ get: () => store.query, set: v => store.setQuery(v) })
const isAdmin = computed(() => store.isAdmin)
const totalOpen = computed(() => store.view.active.reduce((n, c) => n + c.myOpen, 0))
void props
</script>
<template>
  <div class="page">
    <div class="between">
      <label class="search">
        <BaseIcon :path="icons.search || ''" />
        <input type="search" id="search" data-vue="1" v-model="query" aria-label="搜索产品、子项目、版本或技术栈" placeholder="搜索产品、子项目、版本或技术栈" />
      </label>
      <span v-if="isAdmin" class="hint">这里是本工作台绑定过的禅道产品和子项目。禅道的完整产品树在「项目总览」。</span>
      <span v-else-if="store.personal" class="hint">按我的任务显示产品与子项目</span>
      <span v-else class="hint">{{ totalOpen ? '只显示与您的未完成任务相关的产品与子项目 · 共 ' + totalOpen + ' 项未完成' : '只显示与您的未完成任务相关的产品与子项目' }}</span>
      <span class="actions">
        <button type="button" class="primary" data-action="task-new"><BaseIcon :path="icons.plus || ''" />新增任务</button>
        <template v-if="isAdmin">
          <button type="button" class="quiet" data-action="nav" data-id="settings" data-section="workspace"><BaseIcon :path="icons.code || ''" />本机工作区</button>
          <button type="button" class="quiet" data-action="nav" data-id="settings" data-section="skills"><BaseIcon :path="icons.books || ''" />Skills 仓库</button>
        </template>
      </span>
    </div>
    <div class="stack" id="project-list">
      <PersonalScopes v-if="store.personal" :groups="store.groups" :current="store.scope" @change="store.scope = $event" />
      <div v-if="store.view.active.length" class="project-list">
        <ProjectCard v-for="card in store.view.active" :key="card.profile.id" :card="card" :icons="icons"
          :tools="store.snapshot.tools" :open="!store.collapsed.has(card.profile.id)" @toggle="store.toggle(card.profile.id)" />
      </div>
      <section v-if="store.view.unbound.length" class="settings stack">
        <h2 v-if="store.personal">{{ store.scope === 'pending' ? '任务归属待确认' : '暂无可用项目的任务' }}</h2>
        <h2 v-else>待关联{{ isAdmin ? '项目' : '任务' }}</h2>
        <div v-for="t in store.view.unbound" :key="t.key" class="between">
          <template v-if="store.personal">
            <span class="clip" :title="t.title">{{ t.title }}</span>
            <button type="button" data-action="project-detail" :data-id="t.key" :data-scope="store.scope">查看任务</button>
          </template>
          <template v-else>
            <span>{{ t.project }} {{ t.projectId ? ' · 禅道 #' + t.projectId : '' }}</span>
            <button type="button" data-action="project-bind" :data-id="t.key"><BaseIcon :path="icons.plus || ''" />建立项目</button>
          </template>
        </div>
      </section>
      <details v-if="isAdmin && store.view.archived.length" class="settings stack archived-projects">
        <summary>已归档 · {{ store.view.archived.length }}</summary>
        <p class="hint">一段时间没有相关任务的主项目可以归档，不再占用项目列表；恢复后立即可用。</p>
        <div class="project-list">
          <ProjectCard v-for="card in store.view.archived" :key="card.profile.id" :card="card" :icons="icons"
            :tools="store.snapshot.tools" :open="!store.collapsed.has(card.profile.id)" @toggle="store.toggle(card.profile.id)" />
        </div>
      </details>
      <div v-if="store.isEmpty" class="blank">
        <template v-if="isAdmin">
          <h2>{{ store.query ? '未找到产品' : '绑定第一个产品' }}</h2>
          <p>产品对应禅道的产品（如 Gridview、SACP、Fabricview）。在这里绑定一次仓库和技术栈，下面的子项目和任务全部继承。</p>
          <button type="button" class="primary" data-action="profile"><BaseIcon :path="icons.plus || ''" />新建产品</button>
        </template>
        <template v-else-if="store.personal">
          <h2>{{ store.query ? '没有匹配的项目或任务' : '暂无' + store.scopeName + '任务' }}</h2>
          <p>{{ store.query ? '试试其他关键词或切换任务范围。' : '同步后，任务所属的产品和子项目会自动显示。' }}</p>
        </template>
        <template v-else>
          <h2>{{ store.query ? '没有匹配的产品' : '还没有与您相关的项目' }}</h2>
          <p>这里只显示您有未完成任务的产品和子项目。禅道指派给您的任务同步后会自动归到对应产品下；也可以直接「新增任务」。</p>
          <button type="button" class="primary" data-action="task-new"><BaseIcon :path="icons.plus || ''" />新增任务</button>
        </template>
      </div>
    </div>
  </div>
</template>
