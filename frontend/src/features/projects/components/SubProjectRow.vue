<script setup lang="ts">
import type { SubProjectView } from '../types'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import { useProjectsStore } from '../store'

/* One sub project (禅道项目 / 执行) as a compact row under its product. The whole row opens the
 * project; the settings / finish controls stay admin-only. data-action keeps the legacy dispatcher
 * in charge of the dialogs. */
defineProps<{ sub: SubProjectView; icons: Record<string, string> }>()
const store = useProjectsStore()
const period = (s: SubProjectView) => [s.profile.start || '未定', s.profile.end || '未定'].join(' 至 ')
</script>
<template>
  <div class="sub-project" :class="{ done: sub.done }" data-action="project-open" :data-id="sub.profile.id" :data-scope="store.personal ? store.scope : undefined" role="button" tabindex="0">
    <span class="sub-body">
      <strong>{{ sub.profile.project }}</strong>
      <small>
        <template v-if="sub.profile.release">{{ sub.profile.release }} · </template>
        <template v-if="sub.profile.zentao_id">禅道项目 #{{ sub.profile.zentao_id }}{{ sub.profile.auto ? ' · 自动' : '' }} · </template>
        <template v-if="store.personal"><b>{{ sub.taskCount }}</b> 项{{ store.scopeName }}任务</template>
        <template v-else><b>{{ sub.myOpen }}</b> 未完成<span v-if="sub.taskCount !== sub.myOpen"> / {{ sub.taskCount }}</span></template>
        <template v-if="sub.profile.start || sub.profile.end"> · {{ period(sub) }}</template>
      </small>
    </span>
    <!-- No ``@click.stop`` here: the legacy dispatcher listens on ``document`` and resolves the nearest
         ``data-action`` ancestor, so every button below is dispatched on its own. Stopping propagation
         used to swallow the「新增任务」click entirely (regression). -->
    <span class="actions">
      <button type="button" class="quiet" data-action="task-new-in" :data-id="sub.profile.id"><BaseIcon :path="icons.plus || ''" />新增任务</button>
      <template v-if="store.isAdmin">
        <span class="dot-host" :data-tip="(sub.profile.missing?.length ?? 0) ? '待完善：' + sub.profile.missing!.join('、') : undefined">
          <button type="button" class="mini" data-action="profile" :data-id="sub.profile.id" data-tip="子项目设置" aria-label="子项目设置"><BaseIcon :path="icons.settings || ''" /></button>
          <i v-if="sub.profile.missing?.length" class="dot"></i>
        </span>
        <button v-if="sub.done" type="button" class="mini" data-action="profile-reopen" :data-id="sub.profile.id" data-tip="重新开启" aria-label="重新开启"><BaseIcon :path="icons.back || ''" /></button>
        <button v-else type="button" class="mini" data-action="profile-finish" :data-id="sub.profile.id" data-tip="完结子项目" aria-label="完结子项目"><BaseIcon :path="icons.check || ''" /></button>
      </template>
    </span>
  </div>
</template>
