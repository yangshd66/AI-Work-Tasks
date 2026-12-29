<script setup lang="ts">
import { computed } from 'vue'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import AccountRow from './AccountRow.vue'
import { useAccountsStore } from '../store'
import type { AccountGroup } from '../types'

/* Settings → 账号, rendered by Vue. Same sections and copy as the legacy accountsSection(): the
 * auto-switch row, the「已绑定账号」summary, one card per built-in agent (with a synthetic
 * 「当前 · 已登录」row for a tool that is signed in but has nothing bound) and the custom-model card.
 * Buttons keep data-action so the legacy dispatcher still owns every dialog and write request. */
const props = defineProps<{ icons: Record<string, string> }>()
const store = useAccountsStore()
const builtin = computed(() => store.groups.filter(g => g.id !== 'custom'))
const custom = computed(() => store.groups.find(g => g.id === 'custom'))
const bound = computed(() => store.accounts.filter(a => a.id).length)
const signedIn = computed(() => store.accounts.filter(a => a.virtual).length)
const tooledGroups = computed(() => store.groups.filter(g => (g.accounts || []).length).length)
const standalone = computed(() => (store.state?.standalone || []).map(s => s.name).join('、'))
const busyAll = computed(() => store.refreshing === 'all')
const iconOf = (id: string) => props.icons[id] || props.icons[id === 'custom' ? 'key' : 'ai'] || ''
const agentIcon = (id: string) => (id === 'codex' ? props.icons.ai : id === 'claude' ? props.icons.terminal : id === 'cursor' ? props.icons.code : props.icons.ai) || ''

const hint = (g: AccountGroup) => g.login === 'in'
  ? `已在本机登录${g.login_account ? ' · ' + g.login_account : ''}，可直接在会话里使用；有多个账号时再在这里登记。`
  : ''
</script>
<template>
  <header class="settings-section-header"><h2>账号</h2>
    <p v-if="store.loading">正在读取已绑定的账号…</p>
    <p v-else>已登录的工具可以直接在会话里使用，不需要先绑定账号。这里用于补充：自定义模型（OpenAI 兼容接口）与同一工具下的多账号/额度记录。</p></header>
  <div v-if="store.loading" class="settings-card pad"><div class="agent-loading"><span class="spinner"></span><span>正在读取已绑定的账号…</span></div></div>
  <div v-else-if="store.error && !store.groups.length" class="settings-card pad">
    <p class="warning">{{ store.error }}</p>
    <button type="button" class="primary" data-action="accounts-refresh"><BaseIcon :path="icons.sync || ''" />重新读取</button>
  </div>
  <template v-else>
    <p v-if="standalone" class="settings-note">{{ standalone }} 已在本机登录，可直接在会话里选用（见下方各自的账号卡片）。</p>
    <section class="settings-subsection"><h3 class="settings-subsection-title">已绑定账号</h3><div class="settings-card">
      <div class="settings-row"><div class="settings-row-text"><div class="settings-row-label">自动切换账号</div>
        <p class="settings-row-description">当前账号的已用额度达到 100% 时，自动切到同一工具下的下一个账号（需要至少两个账号，且用量是手动记录或已统计的）。</p></div>
        <div class="settings-row-control"><button type="button" class="switch" role="switch" :aria-checked="store.state?.autoSwitch ? 'true' : 'false'"
          aria-label="自动切换账号" data-action="accounts-autoswitch"><span class="switch-track"></span></button></div></div>
      <div class="settings-row"><div class="settings-row-text"><div class="settings-row-label">已绑定账号</div>
        <p class="settings-row-description">已绑定 {{ bound }} 个，分布在 {{ tooledGroups }} 个工具下{{ signedIn ? `；另有 ${signedIn} 个工具已在本机登录，可直接使用` : '' }}。底部状态栏显示每个已登录工具的额度，鼠标移上去可看明细。</p></div>
        <div class="settings-row-control"><button type="button" class="quiet" data-action="accounts-refresh" :disabled="busyAll"><BaseIcon :path="icons.sync || ''" />重新读取</button></div></div>
    </div></section>
    <section v-if="builtin.length" class="settings-subsection"><h3 class="settings-subsection-title">内置智能体账号</h3>
      <div class="stack">
        <section v-for="g in builtin" :key="g.id" class="settings-card pad account-group">
          <div class="between"><div>
            <h2><span class="agent-row-icon"><BaseIcon :path="agentIcon(g.id)" /></span>{{ g.name }}<span v-if="store.rowsOf(g.id).length" class="account-count">{{ store.rowsOf(g.id).length }} 个账号</span></h2>
            <p class="settings-row-description">这里只记录同一工具下的多个账号与各自额度；账号的登录由工具自身完成。</p>
          </div>
          <span class="actions">
            <a v-if="g.docs" class="button text" :href="g.docs" target="_blank" rel="noopener"><BaseIcon :path="icons.external || ''" />官方文档</a>
            <button type="button" data-action="account-add" :data-agent="g.id"><BaseIcon :path="icons.plus || ''" />添加 {{ g.name }} 账号</button>
          </span></div>
          <p v-if="hint(g)" class="account-login-cmd"><BaseIcon :path="icons.check || ''" />{{ hint(g) }}</p>
          <div v-else class="account-login-cmd">
            <button v-if="g.login_exec" type="button" class="primary" data-action="agent-login-start" :data-agent="g.id"><BaseIcon :path="icons.key || ''" />登录</button>
            <template v-if="g.login_cmd"><span>登录命令：<code>{{ g.login_cmd }}</code></span><button type="button" class="quiet" data-action="agent-copy" :data-copy="g.login_cmd"><BaseIcon :path="icons.copy || ''" />复制</button></template>
            <span v-else>{{ g.login_hint }}</span>
          </div>
          <div v-if="store.rowsOf(g.id).length" class="account-list"><AccountRow v-for="a in store.rowsOf(g.id)" :key="a.id || g.id" :row="a" :icons="icons" /></div>
          <p v-else class="hint" style="margin:0">这个工具还没有在本机登录，也没有绑定账号。先登录，或点右上角「添加账号」手动登记。</p>
        </section>
      </div>
    </section>
    <section v-if="custom" class="settings-subsection"><h3 class="settings-subsection-title">自定义模型</h3>
      <section class="settings-card pad account-group">
        <div class="between"><div>
          <h2><span class="agent-row-icon"><BaseIcon :path="icons.key || ''" /></span>{{ custom.name }}<span v-if="store.rowsOf('custom').length" class="account-count">{{ store.rowsOf('custom').length }} 个账号</span></h2>
          <p class="settings-row-description">自定义 OpenAI 兼容接口：登记地址、模型与 API Key，Key 只保存到系统凭据库，不会回显。保存后可在会话的模型列表里选用。</p>
        </div>
        <span class="actions"><button type="button" class="primary" data-action="account-add" data-agent="custom"><BaseIcon :path="icons.plus || ''" />添加模型</button></span></div>
        <div v-if="store.rowsOf('custom').length" class="account-list"><AccountRow v-for="a in store.rowsOf('custom')" :key="a.id" :row="a" :icons="icons" /></div>
        <p v-else class="hint" style="margin:0">还没有自定义模型。点击「添加模型」登记接口地址、模型和 API Key。</p>
      </section>
    </section>
    <p class="settings-note">Codex / Claude 的额度由本机工具登录读取，其他工具按实际支持的周期显示；不伪造额度。当前账号显示在底部状态栏与这里的「当前」标记。模型名称可在编辑账号时修改。</p>
  </template>
</template>
