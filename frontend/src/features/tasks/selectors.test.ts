import { describe, expect, it } from 'vitest'
import { mondayOf, shiftDay, weekLabel, weekOptions } from './selectors'
import type { TaskRow } from './types'

/* Week helpers: the shell configures the store right after mounting, so the first frame renders
 * with an empty ``week``. That must never hang (regression: an empty week produced NaN dates and
 * an unbounded loop in ``weekOptions``). */

const task = (week: string): TaskRow => ({ key: 't', id: '1', name: 'x', stage: 'dev', status: 'doing', week })

describe('week helpers', () => {
  it('returns the Monday and shifts across month / year boundaries', () => {
    expect(mondayOf('2026-01-11')).toBe('2026-01-05')   // Sunday → previous Monday
    expect(mondayOf('2026-01-05')).toBe('2026-01-05')
    expect(shiftDay('2026-01-31', 1)).toBe('2026-02-01')
    expect(shiftDay('2026-03-01', -1)).toBe('2026-02-28')
    expect(weekLabel('2026-12-28')).toBe('12/28 – 1/3')
  })

  it('treats empty or malformed dates as unknown instead of NaN dates', () => {
    expect(shiftDay('', 7)).toBe('')
    expect(shiftDay('not-a-date', 0)).toBe('')
    expect(mondayOf('')).toBe('')
    expect(weekLabel('')).toBe('')
  })

  it('weekOptions: every week from the earliest task to next week, newest first', () => {
    // 2026-12-15 is a Tuesday → its Monday is 2026-12-14; 2026-12-29 → 2026-12-28.
    const weeks = weekOptions([task('2026-12-15'), task('2026-12-29'), task('')], '2026-12-28')
    expect(weeks).toEqual(['2027-01-04', '2026-12-28', '2026-12-21', '2026-12-14'])
  })

  it('weekOptions: empty / invalid current falls back to today and always terminates', () => {
    const fromEmpty = weekOptions([task('2026-12-15')], '')
    expect(fromEmpty.length).toBeGreaterThan(0)
    expect(fromEmpty.every(w => /^\d{4}-\d{2}-\d{2}$/.test(w))).toBe(true)
    // The fallback is "today"; the earliest task week (its Monday) is still reachable.
    expect(fromEmpty.at(-1)).toBe('2026-12-14')
    const fromBad = weekOptions([], 'garbage')
    // today's week + next week
    expect(fromBad).toHaveLength(2)
    expect(fromBad.every(w => /^\d{4}-\d{2}-\d{2}$/.test(w))).toBe(true)
  })

  it('weekOptions: a task with a malformed week does not poison the list', () => {
    const weeks = weekOptions([{ ...task(''), updated: 'oops' }], '2026-12-28')
    expect(weeks).toEqual(expect.arrayContaining(['2026-12-28', '2027-01-04']))
    expect(weeks.every(w => /^\d{4}-\d{2}-\d{2}$/.test(w))).toBe(true)
  })
})
