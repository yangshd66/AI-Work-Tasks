import { describe, expect, it } from 'vitest'
import { createMemoryHistory } from 'vue-router'
import { createAppRouter, locationFor, pageOf, routeTarget, WORK_PAGES } from './router'
import { PAGE_NAMES } from './shellStore'

/* The 能力评分 card is reached from the dashboard; ``#score`` must be a first-class route so the
 * card click lands on the detail page, a refresh on ``#score`` re-opens it, and Back returns to the
 * dashboard — instead of the catch-all redirect sending every visit back to 工作台. */
describe('score route', () => {
  it('preserves the management delivery board deep link', async () => {
    const router = createAppRouter(createMemoryHistory())
    await router.push('/delivery')
    expect(routeTarget(router.currentRoute.value)).toEqual({ page: 'delivery', key: '' })
    expect(PAGE_NAMES.delivery).toBe('交付看板')
  })
  it('is a registered page with a title, not a catch-all redirect', async () => {
    const router = createAppRouter(createMemoryHistory())
    await router.push('/score')
    expect(router.currentRoute.value.name).toBe('score')
    expect(pageOf(router.currentRoute.value.name)).toBe('score')
    expect(PAGE_NAMES.score).toBe('能力评分')
    expect(WORK_PAGES.find(p => p.name === 'score')?.path).toBe('/score')
  })
  it('round-trips through locationFor / routeTarget like the other pages', () => {
    const loc = locationFor('score')
    expect(loc).toEqual({ name: 'score' })
    expect(routeTarget({ name: loc.name, params: {} })).toEqual({ page: 'score', key: '' })
  })
  it('keeps the other deep links unchanged', () => {
    expect(locationFor('sessions', 'abc')).toEqual({ name: 'session', params: { id: 'abc' } })
    expect(routeTarget({ name: 'session', params: { id: 'abc' } })).toEqual({ page: 'sessions', key: 'abc' })
    expect(pageOf('settings-section')).toBe('settings')
  })
})
