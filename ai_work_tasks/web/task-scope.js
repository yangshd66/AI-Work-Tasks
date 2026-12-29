'use strict';
/* Shared task-scope rules for the workspace and the work-tasks (工时明细) page.
   Both pages render a "本周任务" badge; they must agree, so the rule lives here once.

   A task's week is its Monday (ZenTao tasks carry it; local tasks fall back to the last-updated
   day). The week is always Monday..Sunday.
     open    : unfinished — shown for the viewed week and carried over from earlier weeks
     done    : finished   — history up to and including the viewed week
     cancelled : cancelled separately from successful completion
     removed : locally archived                                      */
const TaskScope = (() => {
  const CANCELLED = ['cancel', 'cancelled', 'canceled'];
  const isCancelled = t => CANCELLED.includes(t.status)
    || (t.status === 'closed' && CANCELLED.includes(String(t.closed_reason || '').toLowerCase()));
  const isFinished = t => ['done', 'closed'].includes(t.status) || isCancelled(t);
  const shiftDay = (day, offset) => {
    const d = new Date(day + 'T00:00:00');
    d.setDate(d.getDate() + offset);
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  };
  const mondayOf = day => {
    if (!day) return '';
    const dow = (new Date(day + 'T00:00:00').getDay() + 6) % 7;
    return shiftDay(day, -dow);
  };
  const weekOf = (t, fallback) => mondayOf(t.task_week || t.week || (t.updated || '').slice(0, 10)) || fallback;
  const scopeOf = t => t.archived ? 'removed' : isCancelled(t) ? 'cancelled' : isFinished(t) ? 'done' : 'open';
  const inWeekView = (t, week) => {
    const s = scopeOf(t);
    if (s === 'removed') return false;
    return weekOf(t, week) <= week;                         // open or done: never a future week
  };
  /* Sidebar badge / "进行中" count for a week: open tasks of that week plus carried-over ones. */
  const openCount = (tasks, week) => tasks.filter(t => scopeOf(t) === 'open' && inWeekView(t, week)).length;
  const label = start => {
    if (!start) return '';
    const d = new Date(start + 'T00:00:00'), e = new Date(shiftDay(start, 6) + 'T00:00:00');
    const nth = Math.floor((d.getDate() - 1) / 7) + 1;        // nth Monday of the month
    return `${d.getFullYear()}年${d.getMonth() + 1}月第${nth}周 · ${d.getMonth() + 1}月${d.getDate()}日–${e.getMonth() + 1}月${e.getDate()}日`;
  };
  return {isFinished, shiftDay, mondayOf, weekOf, scopeOf, inWeekView, openCount, label};
})();
