import { describe, expect, it } from 'vitest'
import { AGENT_LABELS, AGENT_LOGOS, agentBrand, agentLogoSvg } from './agentLogos'

describe('agent logos', () => {
  it('covers every built-in agent with a mark and a label', () => {
    for (const id of ['codex', 'claude', 'cursor', 'dsh', 'codebuddy', 'workbuddy']) {
      expect(AGENT_LOGOS[id], id).toBeTruthy()
      expect(AGENT_LABELS[id], id).toBeTruthy()
    }
  })
  it('renders brand marks as a single currentColor path inside a 24×24 viewBox', () => {
    for (const id of ['codex', 'claude', 'cursor', 'dsh', 'codebuddy']) {
      const svg = agentLogoSvg(id)
      expect(svg).toContain('viewBox="0 0 24 24"')
      expect(svg).toContain('fill="currentColor"')
      expect(svg).toContain('class="icon agent-brand"')
      expect((svg.match(/<path/g) || []).length).toBe(1)
      expect(agentBrand(id)).toMatch(/^#[0-9a-f]{6}$/i)
    }
  })
  it('falls back to a shell line icon when there is no public brand mark', () => {
    expect(agentLogoSvg('workbuddy', { laptop: 'M1 1', ai: 'M2 2' })).toContain('d="M1 1"')
    expect(agentLogoSvg('unknown', { ai: 'M2 2' })).toContain('d="M2 2"')
    expect(agentLogoSvg('workbuddy')).toBe('')
    expect(agentBrand('workbuddy')).toBe('')
  })
})
