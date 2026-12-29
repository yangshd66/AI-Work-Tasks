/** Accounts + usage as the shell's ``accounts-state`` / ``state.accounts`` payload carries it.
 *  Only the fields the page and the status bar render are typed; the legacy dialogs keep
 *  reading the rest from the same object. */
export type AgentId = 'codex' | 'claude' | 'cursor' | 'custom' | string
export type LoginState = 'in' | 'out' | 'unknown'
/** Why a live reading is (not) shown — mirrors ``workspace_usage.STATUS_LABEL``. */
export type UsageStatus = 'ok' | 'signed-out' | 'never' | 'unsupported' | 'no-quota' | 'error' | 'unknown'
export type WindowKind = 'session' | 'daily' | 'weekly' | 'monthly' | string

export interface UsageWindow {
  kind: WindowKind
  used_percent: number
  /** ISO-ish local timestamp; empty when the vendor gives none. */
  reset_at?: string
  [key: string]: unknown
}

export interface LiveUsage {
  agent: AgentId
  windows: UsageWindow[]
  plan?: string
  reason?: string
  status: UsageStatus
  status_label?: string
  /** Unix seconds; 0 when never fetched. */
  fetched_at?: number
  stale?: boolean
  [key: string]: unknown
}

export interface AccountRow {
  /** '' for the synthetic「本机登录」card of a signed-in tool with nothing bound. */
  id: string
  agent: AgentId
  agent_name: string
  label: string
  email: string
  plan: string
  model: string
  base_url: string
  has_key: boolean
  active: boolean
  login: LoginState
  login_account: string
  /** The manual「本月」number the user typed; null = 未统计. */
  usage: { percent: number | null; reset_at: string; updated_at: string }
  live: LiveUsage | null
  note: string
  virtual?: boolean
  /** Which account the tool itself is signed in as ('' when signed out / unknown). */
  identity?: string
  /** Whether this row is the account the tool is signed in as: true / false / null = cannot verify. */
  identity_match?: boolean | null
  [key: string]: unknown
}

export interface AccountGroup {
  id: AgentId
  name: string
  login: LoginState
  login_account: string
  identity: string
  login_cmd: string
  login_hint: string
  login_exec: boolean
  docs: string
  active: string
  virtual: boolean
  /** Ids of the group's bound rows ('' when only the virtual card exists). */
  accounts: string[]
}

export interface AccountsState {
  accounts: AccountRow[]
  groups: AccountGroup[]
  standalone: { id: string; name: string; login_account: string }[]
  active: Record<string, string>
  autoSwitch: boolean
  agent_ids?: string[]
  agent_names?: Record<string, string>
  /** Set by the shell while a refresh request is in flight: '' | 'all' | agent id. */
  refreshing?: string
  error?: string
  [key: string]: unknown
}

/** What the status bar shows for one agent: a label, zero or more windows, and a tone. */
export interface StripSegment {
  agent: AgentId
  name: string
  /** Current account label ('' when only the tool's own login is shown). */
  account: string
  /** Live windows that have not been reset yet, shortest period first. */
  windows: UsageWindow[]
  /** Manual month number, only when no live window exists. */
  monthPercent: number | null
  status: UsageStatus
  statusLabel: string
  stale: boolean
  /** Signed-in tool whose reading exists but is older than the stale threshold. */
  refreshing: boolean
  /** Hover card lines (title first). */
  tip: string[]
}
