<script setup lang="ts">
import { computed, ref } from 'vue'
import ProjectCard from './ProjectCard.vue'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import { useProjectsStore } from '../store'

const props = defineProps<{ icons: Record<string, string> }>()
const store = useProjectsStore()
// The search box keeps id="search" so the existing CSS applies; the legacy input listener
// must leave it alone (data-vue="1"), the store drives filtering here.
const query = computed({ get: () => store.query, set: v => store.setQuery(v) })
const isAdmin = computed(() => store.snapshot.role === 'admin')
</script>
<template>
  <div class="page">
    <div class="between">
      <label class="search">
        <BaseIcon :path="icons.search || ''" />
        <input type="search" id="search" data-vue="1" v-model="query" aria-label="搜索产品、节点、版本或技术栈" placeholder="搜索产品、节点、版本或技术栈" />
      </label>
      <span v-if="isAdmin" class="hint">这里是本工作台绑定过的产品和节点。禅道的完整产品树在「项目总览」。</span>
      <span v-else class="actions">
        <button type="button" class="quiet" data-action="nav" data-id="settings" data-section="workspace"><BaseIcon :path="icons.code || ''" />本机工作区</button>
        <button type="button" class="quiet" data-action="nav" data-id="settings" data-section="skills"><BaseIcon :path="icons.books || ''" />Skills 仓库</button>
      </span>
    </div>
    <div class="stack" id="project-list">
      <div v-if="store.view.active.length" class="cards">
        <ProjectCard v-for="card in store.view.active" :key="card.profile.id" :card="card" :icons="icons"
          :tools="store.snapshot.tools" :open="!store.collapsed.has(card.profile.id)" @toggle="store.toggle(card.profile.id)" />
      </div>
      <section v-if="store.view.unbound.length" class="settings stack">
        <h2>待关联项目</h2>
        <div v-for="t in store.view.unbound" :key="t.key" class="between">
          <span>{{ t.project }} {{ t.projectId ? ' · 禅道 #' + t.projectId : '' }}</span>
          <button type="button" data-action="project-bind" :data-id="t.key"><BaseIcon :path="icons.plus || ''" />建立项目</button>
        </div>
      </section>
      <details v-if="store.view.archived.length" class="settings stack archived-projects">
        <summary>已归档 · {{ store.view.archived.length }}</summary>
        <p class="hint">一段时间没有相关任务的主项目可以归档，不再占用项目列表；恢复后立即可用。</p>
        <div class="cards">
          <ProjectCard v-for="card in store.view.archived" :key="card.profile.id" :card="card" :icons="icons"
            :tools="store.snapshot.tools" :open="!store.collapsed.has(card.profile.id)" @toggle="store.toggle(card.profile.id)" />
        </div>
      </details>
      <div v-if="store.isEmpty" class="blank">
        <h2>{{ store.query ? '未找到产品' : '绑定第一个产品' }}</h2>
        <p>产品对应禅道的产品（如 Gridview、SACP、Fabricview）。在这里绑定一次仓库和技术栈，下面的节点和任务全部继承。</p>
        <button type="button" class="primary" data-action="profile"><BaseIcon :path="icons.plus || ''" />新建产品</button>
      </div>
    </div>
  </div>
</template>
