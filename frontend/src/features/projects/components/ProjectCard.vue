<script setup lang="ts">
import type { ProjectCardView } from '../types'
import SubProjectRow from './SubProjectRow.vue'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import { useProjectsStore } from '../store'

/* Compact list row for a main project (禅道产品) with its sub projects (禅道项目) nested below.
 * Class names stay compatible with workspace.css; buttons keep data-action / data-id so the legacy
 * dispatcher still owns the edit / archive / finish dialogs. Maintenance actions (settings, archive,
 * new node, finish) are admin-only — developers get the read-only tree plus「新增任务」. */
const props = defineProps<{ card: ProjectCardView; open: boolean; icons: Record<string, string>; tools: Record<string, string> }>()
const emit = defineEmits<{ (e: 'toggle', id: string): void }>()
const store = useProjectsStore()
const toolName = (id: string) => props.tools[id] || id
const zentaoId = (c: ProjectCardView) => c.profile.parent_id ? c.profile.zentao_id : c.profile.product_id
const zentaoLabel = (c: ProjectCardView) => (c.profile.parent_id ? '禅道项目 #' : '禅道产品 #') + zentaoId(c)
</script>
<template>
  <div class="project-group" :data-project="card.profile.id">
    <article class="project-row" :class="{ archived: card.archived }" :data-project="card.profile.id">
      <div class="project-row-main">
        <span class="project-row-title">
          <BaseIcon :path="icons[card.archived ? 'archive' : 'folder'] || ''" class="project-row-icon" />
          <strong>{{ card.profile.project }}</strong>
          <small v-if="zentaoId(card)" class="zentao-badge" :class="{ auto: !!card.profile.auto }">
            <BaseIcon :path="icons.link || ''" />
            <a v-if="card.profile.zentao_url" :href="card.profile.zentao_url" target="_blank" rel="noopener" @click.stop>{{ zentaoLabel(card) }}</a>
            <template v-else>{{ zentaoLabel(card) }}</template>
            <i v-if="card.profile.auto">自动</i>
          </small>
          <b class="tool-chip" title="默认使用的 AI 工具">{{ toolName(card.config.tool) }}</b>
        </span>
        <span class="project-row-meta">
          <span class="repo-chips">
            <span v-for="s in card.sideNames" :key="s" class="side-chip" :class="s">{{ s }}</span>
            <span v-for="r in card.repos" :key="r.name" class="repo-chip" :class="[r.side, { incomplete: r.incomplete }]" :data-tip="r.tip">{{ r.name }}<i v-if="r.incomplete" class="dot"></i></span>
          </span>
          <small v-if="card.profile.start || card.profile.end" class="project-period">{{ card.period }}</small>
        </span>
      </div>
      <div class="project-row-side">
        <small v-if="store.personal" class="project-count"><b>{{ card.taskCount }}</b> 项{{ store.scopeName }}任务</small>
        <small v-else class="project-count" :title="'共 ' + card.taskCount + ' 项任务 · 我的未完成 ' + card.myOpen + ' 项 · 本周进行中 ' + card.weekOpen + ' 项'">
          <b>{{ card.myOpen }}</b> 未完成<span v-if="card.taskCount !== card.myOpen"> / {{ card.taskCount }}</span>
        </small>
        <span class="actions">
          <template v-if="store.isAdmin">
            <button v-if="card.archived" type="button" data-action="profile-reopen" :data-id="card.profile.id"><BaseIcon :path="icons.back || ''" />恢复项目</button>
            <template v-else>
              <span class="dot-host" :data-tip="card.missing.length ? '待完善：' + card.missing.join('、') : undefined">
                <button type="button" class="mini" data-action="profile" :data-id="card.profile.id" data-tip="项目设置" aria-label="项目设置"><BaseIcon :path="icons.settings || ''" /></button>
                <i v-if="card.missing.length" class="dot"></i>
              </span>
              <button type="button" class="quiet" data-action="profile-archive" :data-id="card.profile.id"><BaseIcon :path="icons.archive || ''" />归档</button>
            </template>
          </template>
          <button type="button" class="quiet" data-action="task-new-in" :data-id="card.profile.id"><BaseIcon :path="icons.plus || ''" />新增任务</button>
          <button type="button" class="text" data-action="project-open" :data-id="card.profile.id" :data-scope="store.personal ? store.scope : undefined">进入项目<BaseIcon :path="icons.chevron || ''" /></button>
          <button v-if="card.subProjects.length || (store.isAdmin && card.allSubCount)" type="button" class="mini project-toggle" :class="{ closed: !open }" @click="emit('toggle', card.profile.id)"
            :aria-label="open ? '收起子项目' : '展开子项目'" :aria-expanded="open"><BaseIcon :path="icons.chevron || ''" /></button>
        </span>
      </div>
    </article>
    <div v-if="open && (card.subProjects.length || (store.isAdmin && card.allSubCount))" class="sub-projects">
      <SubProjectRow v-for="sub in card.subProjects" :key="sub.profile.id" :sub="sub" :icons="icons" />
      <div v-if="store.isAdmin" class="between sub-foot">
        <button type="button" class="text" data-action="profile-sub" :data-id="card.profile.id">＋ 新建子项目</button>
        <small>{{ card.allSubCount }} 个子项目{{ card.doneSubCount ? ' · 已完结 ' + card.doneSubCount : '' }}</small>
      </div>
      <p v-else-if="!card.subProjects.length" class="hint sub-foot">该产品下的子项目还没有与您相关的未完成任务。</p>
    </div>
  </div>
</template>
