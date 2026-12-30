<script setup lang="ts">
import { computed } from 'vue'
import type { IconTable } from '../shared/composables/useIcons'
import { useShellStore } from '../app/shellStore'
import UsageStrip from '../features/accounts/components/UsageStrip.vue'
import SyncStatus from '../shared/components/SyncStatus.vue'

/* The one bottom status bar (Antumi's bottom strip). Everything here reads shared stores: the shell
 * snapshot (hours, update state, sync meta), the accounts store (per-agent quota, the same data the
 * Settings → 账号 page shows) and the sync store (the same run the dashboard / task / Bug pages
 * show). Switching pages never re-requests any of it. Compact by default; the hover cards carry the
 * details; secondary items collapse under ``.statusbar.narrow`` at small widths. */
const props = defineProps<{ icons: IconTable }>()
const shell = useShellStore()
const usage = computed(() => shell.usage)
const fmt = (n: number) => (Number.isInteger(n) ? String(n) : n.toFixed(1))
const monthPct = computed(() => {
  const today = shell.snapshot.today || ''
  const month = new Date(today + 'T00:00:00')
  if (Number.isNaN(month.getTime()) || !usage.value.month) return 0
  // Workdays elapsed in the month (Mon–Fri), the same basis the dashboard uses.
  const now = new Date(today + 'T00:00:00')
  let days = 0
  for (let d = 1; d <= now.getDate(); d++) { const dow = new Date(now.getFullYear(), now.getMonth(), d).getDay(); if (dow !== 0 && dow !== 6) days++ }
  return days ? Math.min(100, Math.round(usage.value.month / (days * 8) * 100)) : 0
})
const monthTip = computed(() => [`本月工时占 8h × 当月已过工作日的比例`, `已记录 ${fmt(usage.value.month)}h · ${monthPct.value}%`, '点击查看今日工时'].join('|'))
const updates = computed(() => Number(shell.snapshot.agents_brief?.updates) || 0)
const appUpdate = computed(() => shell.snapshot.app_update || {})
const updateAvailable = computed(() => !!appUpdate.value.available)
const syncMeta = computed(() => shell.snapshot.sync || null)
const todayTip = computed(() => `今日已记 ${fmt(usage.value.today)}h · 点击打开今日工时`)
const weekTip = computed(() => `本周累计 ${fmt(usage.value.week)}h · 点击打开我的任务`)
const p = (n: string) => props.icons[n] || ''
</script>
<template>
  <footer class="statusbar" role="status" aria-label="状态栏">
    <button type="button" class="sb-brand" data-action="nav" data-id="settings" data-section="agents"
      :data-tip="updates ? `发现 ${updates} 项外部智能体更新 · 点击打开外部智能体设置` : '外部智能体均为最新 · 点击打开外部智能体设置'">
      <svg class="art" aria-hidden="true"><use href="#mark" /></svg><span>{{ updates ? `智能体 ${updates} 项更新` : '智能体' }}</span></button>
    <button type="button" id="app-update-indicator" class="sb-item" data-action="nav" data-id="settings" data-section="about" data-tip="检查 AI Work 软件更新">
      <svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path :d="p('arrow-up')" /></svg><template v-if="updateAvailable"><i class="dot" aria-hidden="true"></i>软件有新版</template><template v-else>软件更新</template></button>
    <span class="sb-sep" aria-hidden="true"></span>
    <div class="sb-items">
      <button type="button" class="sb-item" data-action="day-open" :data-id="shell.snapshot.today || ''" :data-tip="todayTip">
        <i class="sb-dot" :class="{ warn: !usage.today }"></i>今日 <b>{{ fmt(usage.today) }}h</b></button>
      <button type="button" class="sb-item" data-action="nav" data-id="tasks" :data-tip="weekTip">本周 <b>{{ fmt(usage.week) }}h</b></button>
      <span class="sb-item sb-month" :data-tip="monthTip"><span class="sb-meter" aria-hidden="true"><i :style="{ width: monthPct + '%' }"></i></span>本月 <b>{{ monthPct }}%</b><small>（{{ fmt(usage.month) }}h）</small></span>
      <span class="sb-sep sb-month" aria-hidden="true"></span>
      <UsageStrip :icons="icons" />
    </div>
    <span class="sb-spacer"></span>
    <SyncStatus :syncing="shell.syncing" :updated-at="syncMeta?.at ? new Date(syncMeta.at).getTime() : 0" :error="syncMeta && syncMeta.ok === false ? '同步部分失败，显示上次数据' : ''" compact />
    <div class="sb-actions">
      <button type="button" class="mini" data-action="day-open" :data-id="shell.snapshot.today || ''" data-tip="今日工时" aria-label="今日工时"><svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path :d="p('clock')" /></svg></button>
      <button type="button" class="mini" data-action="new" data-tip="新建任务" aria-label="新建任务"><svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path :d="p('plus')" /></svg></button>
      <button type="button" class="mini sb-sync" data-action="sync" :aria-label="shell.syncing ? '同步中…' : '同步禅道'" :data-tip="shell.syncing ? '正在同步禅道…' : '同步禅道任务'" :disabled="shell.syncing">
        <svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path :d="p('sync')" /></svg></button>
      <button type="button" class="mini" data-action="nav" data-id="settings" data-tip="设置" aria-label="设置"><svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path :d="p('settings')" /></svg></button>
    </div>
  </footer>
</template>
