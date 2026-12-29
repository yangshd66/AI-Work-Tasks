<script setup lang="ts">
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import UsageWindows from './UsageWindows.vue'
import { useAccountsStore } from '../store'
import type { AccountRow } from '../types'

/* Antumi-style card: title line = name ·「当前」pill · green「已登录」pill; meta line; usage block;
 * right side = one「…」menu (重新登录 / 改名 / 记录用量 / 刷新用量 / 设为当前 / 删除). A *virtual*
 * card is the tool's own on-disk login (nothing bound yet): it can be re-logged-in, renamed (which
 * creates a bound row) and refreshed, but not edited or deleted. Every entry keeps data-action so
 * the legacy dispatcher keeps owning the dialogs and write requests.
 *
 * 「设为当前」is offered only for a row that is the account the tool is really signed in as
 * (identity_match === true), or for a custom provider: the workbench cannot sign a different
 * account into Codex / Claude Code / Cursor, so a row that names another account explains
 * that instead of pretending to switch. */
const props = defineProps<{ row: AccountRow; icons: Record<string, string> }>()
const store = useAccountsStore()
const LOGIN_AGENTS = ['codex', 'claude', 'cursor']
const canLogin = (a: AccountRow) => LOGIN_AGENTS.includes(a.agent) && a.agent !== 'custom'
const canUse = (a: AccountRow) => !a.active && !a.virtual && (a.agent === 'custom' || a.identity_match === true)
const otherAccount = (a: AccountRow) => !a.active && !a.virtual && a.agent !== 'custom' && a.identity_match === false
const meta = (a: AccountRow) => {
  const parts: string[] = []
  if (a.email && a.email !== a.label) parts.push(a.email)
  if (a.plan) parts.push(a.plan)
  if (a.model) parts.push('模型 ' + a.model)
  if (a.base_url) parts.push(a.base_url)
  if (a.has_key) parts.push('API Key 已保存在系统凭据库')
  if (a.login_account && a.agent !== 'custom' && a.login_account !== a.label) parts.push('本机登录 ' + a.login_account)
  if (otherAccount(a) && a.identity) parts.push(`工具当前登录 ${a.identity}，需先「重新登录」才能切换`)
  return parts.join(' · ')
}
const busy = (a: AccountRow) => a.agent !== 'custom' && (store.refreshing === 'all' || store.refreshing === a.agent)
</script>
<template>
  <div class="account-row" :class="{ active: row.active }" :data-account="row.id">
    <div class="account-main">
      <div class="account-title">
        <strong>{{ row.label || row.agent_name }}</strong>
        <span v-if="row.active" class="account-badge active">当前</span>
        <span v-if="row.login === 'in'" class="account-badge ok">已登录</span>
        <span v-else-if="row.login === 'out'" class="account-badge warn">未登录</span>
        <span v-if="row.agent === 'custom'" class="account-badge">自定义模型</span>
        <span v-if="row.virtual" class="account-badge" title="这是工具自身的登录记录，还没有在这里绑定账号">本机登录</span>
        <span v-if="busy(row)" class="account-badge refreshing"><span class="spinner"></span>读取中</span>
      </div>
      <p v-if="meta(row)" class="account-meta">{{ meta(row) }}</p>
      <UsageWindows :row="row" :now="store.now" />
    </div>
    <div class="account-actions">
      <sl-dropdown class="menu account-menu" placement="bottom-end" distance="6" hoist>
        <button type="button" slot="trigger" class="menu-trigger" aria-label="账号操作" title="更多操作"><BaseIcon :path="icons.more || ''" /></button>
        <sl-menu>
          <sl-menu-item v-if="row.agent !== 'custom' && (row.login === 'in' || row.virtual)" type="normal" data-action="account-usage-refresh" :data-agent="row.agent" :disabled="busy(row)">
            <BaseIcon :path="icons.sync || ''" />刷新用量</sl-menu-item>
          <sl-menu-item v-if="canLogin(row)" type="normal" data-action="agent-login-start"><BaseIcon :path="icons.key || ''" />重新登录</sl-menu-item>
          <sl-menu-item type="normal" data-action="account-rename" :data-id="row.id" :data-agent="row.virtual ? row.agent : undefined"><BaseIcon :path="icons.edit || ''" />改名</sl-menu-item>
          <sl-menu-item type="normal" data-action="account-usage-open" :data-id="row.id" :data-agent="row.virtual ? row.agent : undefined"><BaseIcon :path="icons.chart || ''" />记录用量</sl-menu-item>
          <sl-menu-item v-if="!row.virtual" type="normal" data-action="account-edit" :data-id="row.id" :data-agent="row.agent"><BaseIcon :path="icons.settings || ''" />编辑</sl-menu-item>
          <sl-menu-item v-if="canUse(row)" type="normal" data-action="account-use" :data-id="row.id"><BaseIcon :path="icons.check || ''" />设为当前</sl-menu-item>
          <sl-menu-item v-if="!row.virtual" type="normal" data-action="account-delete" :data-id="row.id" data-tone="danger"><BaseIcon :path="icons.trash || ''" />删除</sl-menu-item>
        </sl-menu>
      </sl-dropdown>
    </div>
  </div>
</template>
