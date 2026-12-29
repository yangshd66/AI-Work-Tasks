<script setup lang="ts">
import type { ProjectCardView } from '../types'
import SubProjectRow from './SubProjectRow.vue'
import BaseIcon from '../../../shared/components/BaseIcon.vue'

const props = defineProps<{ card: ProjectCardView; open: boolean; icons: Record<string, string>; tools: Record<string, string> }>()
const emit = defineEmits<{ (e: 'toggle', id: string): void }>()
const toolName = (id: string) => props.tools[id] || id
const zentaoId = (c: ProjectCardView) => c.profile.parent_id ? c.profile.zentao_id : c.profile.product_id
const zentaoLabel = (c: ProjectCardView) => (c.profile.parent_id ? '禅道节点 #' : '禅道产品 #') + zentaoId(c)
</script>
<template>
  <!-- Same class names as the legacy projectCard() so workspace.css applies unchanged. Buttons keep
       data-action / data-id: the legacy dispatcher still opens the edit, archive and finish dialogs. -->
  <div class="project-group" :data-project="card.profile.id">
    <article class="tile dev project-tile" :class="{ archived: card.archived }" :data-project="card.profile.id">
      <div class="between project-head">
        <i><BaseIcon :path="icons[card.archived ? 'archive' : 'folder'] || ''" /></i>
        <span class="project-meta">
          {{ card.profile.release }}{{ card.archived ? ' · 已归档' : '' }}
          <b class="tool-chip" title="默认使用的 AI 工具">{{ toolName(card.config.tool) }}</b>
          <span v-if="!card.archived" class="dot-host" :data-tip="card.missing.length ? '待完善：' + card.missing.join('、') : undefined">
            <button type="button" class="mini" data-action="profile" :data-id="card.profile.id" data-tip="项目设置" aria-label="项目设置"><BaseIcon :path="icons.settings || ''" /></button>
            <i v-if="card.missing.length" class="dot"></i>
          </span>
        </span>
      </div>
      <h3>{{ card.profile.project }}</h3>
      <small v-if="zentaoId(card)" class="zentao-badge" :class="{ auto: !!card.profile.auto }">
        <BaseIcon :path="icons.link || ''" />
        <a v-if="card.profile.zentao_url" :href="card.profile.zentao_url" target="_blank" rel="noopener">{{ zentaoLabel(card) }}</a>
        <template v-else>{{ zentaoLabel(card) }}</template>
        <i v-if="card.profile.auto">自动</i>
      </small>
      <p>{{ card.profile.start || card.profile.end ? card.period : '未设置周期' }}</p>
      <div class="repo-chips">
        <span v-for="s in card.sideNames" :key="s" class="side-chip" :class="s">{{ s }}</span>
        <span v-for="r in card.repos" :key="r.name" class="repo-chip" :class="[r.side, { incomplete: r.incomplete }]" :data-tip="r.tip">
          {{ r.name }}<i v-if="r.incomplete" class="dot"></i>
        </span>
      </div>
      <div class="between">
        <small>{{ card.taskCount }} 项任务 · 本周进行中 {{ card.weekOpen }} 项</small>
        <span class="actions">
          <button v-if="card.archived" type="button" data-action="profile-reopen" :data-id="card.profile.id"><BaseIcon :path="icons.back || ''" />恢复项目</button>
          <template v-else>
            <button type="button" class="quiet" data-action="profile-archive" :data-id="card.profile.id"><BaseIcon :path="icons.archive || ''" />归档</button>
            <button type="button" class="text" data-action="project-open" :data-id="card.profile.id">进入项目<BaseIcon :path="icons.chevron || ''" /></button>
          </template>
        </span>
      </div>
    </article>
    <template v-if="card.allSubCount">
      <div class="sub-projects" :hidden="!open">
        <div class="tl-axis"><span>{{ card.axis[0] }}</span><span>{{ card.axis[1] }}</span></div>
        <SubProjectRow v-for="sub in card.subProjects" :key="sub.profile.id" :sub="sub" :icons="icons" />
        <div class="between sub-foot">
          <button type="button" class="text" data-action="profile-sub" :data-id="card.profile.id">＋ 新建节点</button>
          <small>{{ card.allSubCount }} 个节点{{ card.subProjects.length !== card.allSubCount ? ' · 显示 ' + card.subProjects.length : '' }}{{ card.doneSubCount ? ' · 已完结 ' + card.doneSubCount : '' }}</small>
        </div>
      </div>
      <button type="button" class="text toggle" :class="{ closed: !open }" @click="emit('toggle', card.profile.id)">
        <BaseIcon :path="icons.chevron || ''" />{{ open ? '收起节点' : '展开节点 · ' + card.allSubCount }}
      </button>
    </template>
  </div>
</template>
