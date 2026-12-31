// @vitest-environment jsdom
import { createPinia } from 'pinia'
import { createApp, nextTick } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import ChatComposer from './components/ChatComposer.vue'
import { useChatStore } from './store'
import type { ChatProvider } from './types'

let unmount: () => void
afterEach(() => unmount())

async function mountComposer(accounts: ChatProvider['accounts'] = []) {
  const providers: ChatProvider[] = [
    { id: 'codex', name: 'Codex', usable: true, models: [{ id: 'shared', name: 'Codex model' }] },
    { id: 'cursor', name: 'Cursor', usable: true, models: [{ id: 'shared', name: 'Cursor model' }, { id: '', name: 'Auto' }] },
    { id: 'claude', name: 'Claude', usable: true, models: [{ id: 'sonnet', name: 'Sonnet' }] },
    { id: 'dsh', name: 'DSH', usable: true, models: [] },
    { id: 'hidden', name: 'Hidden', usable: false, models: [] },
    { id: 'custom', name: 'Custom', usable: true, accounts, models: [
      { id: 'shared', name: 'First model', account: 'a' },
      { id: 'shared', name: 'Second model', account: 'b' }
    ] }
  ]
  const session = { id: 'test', agent: 'codex', model: 'shared', messages: [], status: 'idle' }
  const transport = vi.fn(async (action: string, _body?: Record<string, unknown>) => {
    if (action === 'chat-state') return { providers, sessions: [session], brief: { running: 0, count: 1 } }
    if (action === 'chat-open') return { session }
    throw new Error('Stop at the transport boundary')
  })
  const pinia = createPinia()
  const store = useChatStore(pinia)
  store.configure({
    transport, stream: { token: '', url: path => path }, notify: vi.fn(),
    openTask: async () => {}, openContext: async () => null, openSettings: vi.fn()
  })
  await store.load()
  const root = document.createElement('div')
  const app = createApp(ChatComposer, { icons: {} })
  app.use(pinia).mount(root)
  unmount = () => app.unmount()
  async function click(selector: string) {
    const button = root.querySelector<HTMLButtonElement>(selector)
    if (!button) throw new Error('Missing button ' + selector)
    button.click()
    await nextTick()
  }
  await click('.agent-chip')
  return { store, root, click, transport }
}

describe('chat composer · model picker', () => {
  it.each([
    ['Cursor', 'shared', 'Cursor model'], ['Claude', 'sonnet', 'Sonnet']
  ])('sends the selected %s agent with its model even when model IDs overlap', async (name, model, label) => {
    const { root, store, click, transport } = await mountComposer()
    expect(root.querySelector('[aria-label="Hidden"]')).toBeNull()
    await click('[aria-label="' + name + '"]')
    expect(store.draft.agent).toBe('codex')
    expect(root.querySelector('.chat-pop-row.current')).toBeNull()
    await click('.chat-pop-row')
    const expected = { agent: name.toLowerCase(), model, account: '' }
    expect(store.draft).toMatchObject(expected)
    expect(root.querySelector('.agent-chip')?.getAttribute('aria-label')).toBe('智能体：' + name)
    expect(root.querySelector('.composer-chip.model')?.textContent).toBe(label)
    store.draft.text = 'test'
    await nextTick()
    await click('.chat-send')
    expect(transport).toHaveBeenCalledWith('chat-send', expect.objectContaining({ ...expected, id: 'test' }))
  })

  it('shows both custom accounts with the same model ID, then clears the account for Cursor Auto', async () => {
    const { store, root, click } = await mountComposer()
    store.startNew()
    await nextTick()
    expect(store.popover).toBe('')
    await click('.agent-chip')
    await click('[aria-label="Custom"]')
    await click('.chat-pop-row:nth-child(2)')
    expect(store.draft).toMatchObject({ agent: 'custom', model: 'shared', account: 'b' })
    expect(root.querySelector('.composer-chip.model')?.textContent).toBe('Second model')
    await click('.composer-chip.model')
    expect(root.querySelectorAll('.chat-pop-row')).toHaveLength(2)
    expect(root.querySelectorAll('.chat-pop-row.current')).toHaveLength(1)
    expect(root.querySelector('.chat-pop-row.current strong')?.textContent).toBe('Second model')
    await click('.chat-pop-row')
    expect(store.draft.account).toBe('a')
    await click('.agent-chip')
    await click('[aria-label="Cursor"]')
    expect(root.querySelectorAll('.chat-pop-row')).toHaveLength(2)
    await click('.chat-pop-row:nth-child(2)')
    expect(store.draft).toMatchObject({ agent: 'cursor', model: '', account: '' })
  })

  it('offers Auto only for an empty CLI catalog, never for an empty search result', async () => {
    const { store, root, click } = await mountComposer()
    const search = root.querySelector<HTMLInputElement>('[aria-label="搜索模型"]')!
    search.value = 'unavailable'
    search.dispatchEvent(new Event('input'))
    await nextTick()
    expect(root.querySelector('.chat-pop-row')).toBeNull()
    await click('[aria-label="DSH"]')
    expect(root.querySelectorAll('.chat-pop-row')).toHaveLength(1)
    expect(root.querySelector('.chat-pop-row strong')?.textContent).toBe('Auto')
    await click('.chat-pop-row')
    expect(store.draft).toMatchObject({ agent: 'dsh', model: '', account: '' })
  })

  it('stages an explicit account filter until a model is confirmed and discards it on close', async () => {
    const { store, click } = await mountComposer([{ id: 'a', label: 'First' }, { id: 'b', label: 'Second' }])
    await click('[aria-label="Custom"]')
    await click('.chat-pop-sub + .chat-pop-list button:nth-child(2)')
    await click('.agent-chip')
    expect(store.draft).toMatchObject({ agent: 'codex', model: 'shared', account: '' })
    await click('.agent-chip')
    await click('[aria-label="Custom"]')
    await click('.chat-pop-row')
    expect(store.draft).toMatchObject({ agent: 'custom', model: 'shared', account: 'a' })
  })

  it('blocks a pending selection during send and keeps both controls locked for a running turn', async () => {
    const { store, root, click } = await mountComposer()
    await click('[aria-label="Claude"]')
    store.sending = true
    await click('.chat-pop-row')
    expect(store.draft.agent).toBe('codex')
    expect(store.popover).toBe('')
    store.sending = false
    store.current = { ...store.current!, status: 'running' }
    await nextTick()
    expect(root.querySelectorAll('.composer-chip:disabled')).toHaveLength(2)
    await click('.agent-chip')
    expect(store.popover).toBe('')
  })
})
