<script setup lang="ts">
import type { SubProjectView } from '../types'
import BaseIcon from '../../../shared/components/BaseIcon.vue'

defineProps<{ sub: SubProjectView; icons: Record<string, string> }>()
const period = (s: SubProjectView) => [s.profile.start || '未定', s.profile.end || '未定'].join(' 至 ')
</script>
<template>
  <!-- Same markup as timelineMarkup(): data-action keeps the legacy dispatcher handling
       open / settings / finish, so those dialogs are reused unchanged. -->
  <div class="sub-project" :class="{ done: sub.done }" data-action="project-open" :data-id="sub.profile.id" role="button" tabindex="0">
    <i><BaseIcon :path="icons[sub.done ? 'check' : 'branch'] || ''" /></i>
    <span class="sub-body">
      <strong>{{ sub.profile.project }}</strong>
      <small>{{ sub.profile.release || '未设版本' }}{{ sub.profile.zentao_id ? ' · 节点 #' + sub.profile.zentao_id + (sub.profile.auto ? ' · 自动' : '') : '' }} · {{ sub.taskCount }} 项任务{{ sub.profile.start || sub.profile.end ? ' · ' + period(sub) : ' · 未设周期' }}</small>
    </span>
    <span class="tl-track"><span class="tl-bar" :class="{ unset: !(sub.profile.start || sub.profile.end) }" :style="{ left: sub.left!.toFixed(1) + '%', width: Math.max(sub.width!, 3).toFixed(1) + '%' }"></span></span>
    <span class="actions">
      <span class="dot-host" :data-tip="(sub.profile.missing?.length ?? 0) ? '待完善：' + sub.profile.missing!.join('、') : undefined">
        <button type="button" class="mini" data-action="profile" :data-id="sub.profile.id" data-tip="节点设置" aria-label="节点设置"><BaseIcon :path="icons.settings || ''" /></button>
        <i v-if="sub.profile.missing?.length" class="dot"></i>
      </span>
      <button v-if="sub.done" type="button" class="mini" data-action="profile-reopen" :data-id="sub.profile.id" data-tip="重新开启" aria-label="重新开启"><BaseIcon :path="icons.back || ''" /></button>
      <button v-else type="button" class="mini" data-action="profile-finish" :data-id="sub.profile.id" data-tip="完结节点" aria-label="完结节点"><BaseIcon :path="icons.check || ''" /></button>
    </span>
  </div>
</template>
