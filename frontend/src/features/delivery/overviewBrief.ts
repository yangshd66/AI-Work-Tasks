import { RECEIPT_LABEL, STAGE_LABEL } from '../requirements/domain'
import { signalLabels, type Requirement, type SignalKind } from './api'
import { briefProgress, byReceipt, metrics, openBugs, priorityRows, productLabel, projectLabel, signalOwner, signalsFor, trace } from './selectors'

/** Keep the AI payload separate from the local brief. Count a requirement once per kind,
 * even when several people or roles have different actions for the same risk. */
export function overviewMetrics(rows: Requirement[]) {
  const legacy = rows.filter(r => !r.attention && r.stage !== 'done')
  const risks = rows.map(r => signalsFor(r)).filter(signals => signals.length)
  const count = (kind: SignalKind) => risks.filter(signals => signals.some(s => s.kind === kind)).length
  return {
    ...metrics(rows),
    待接手需求: count('pending') + byReceipt(legacy, 'pending').length,
    未明确负责人需求: count('unassigned') + byReceipt(legacy, 'unassigned').length,
    // Older snapshots cannot establish whether a requirement has an unresolved dependency.
    ...(!legacy.length && {
      需跟进需求: risks.length,
      前置阻塞需求: count('dependency'), 质量风险需求: count('quality')
    })
  }
}

function entry(r: Requirement) {
  const title = [productLabel(r) + ' / ' + projectLabel(r), trace(r), r.title, STAGE_LABEL[r.stage]]
  if (!r.attention) {
    return [...title, r.overdue && '已延期', r.soon && '三日内到期', r.rejected && '已退回',
      openBugs(r) && openBugs(r) + ' 个未关闭 Bug', r.receipt && RECEIPT_LABEL[r.receipt.status]]
      .filter(Boolean).join(' · ')
  }
  const follow = signalsFor(r).map(s =>
    '  · ' + signalLabels[s.kind] + ' · ' + s.detail + ' → ' + signalOwner(s) + ' · ' + s.action)
  return [title.filter(Boolean).join(' · '), ...follow].join('\n')
}

export function overviewBrief(rows: Requirement[], today: string) {
  const n = overviewMetrics(rows)
  const [heading, stages, ...progress] = briefProgress(rows, today, n)
  const handoff = '待接手 ' + n.待接手需求 + ' 项（含部分接手），未明确负责人 ' + n.未明确负责人需求 + ' 项'
  const summary = n.需跟进需求 == null ? handoff + '。部分需求缺少风险明细，暂不汇总风险。'
    : '需跟进 ' + n.需跟进需求 + ' 项，' + handoff + '，前置阻塞 ' + n.前置阻塞需求 + ' 项，质量风险 ' +
      n.质量风险需求 + ' 项。同一需求可有多类风险。'
  const legacy = rows.filter(r => !r.attention && r.stage !== 'done' && (r.overdue || r.soon || r.rejected || openBugs(r) ||
    r.stage === 'acceptance' || (r.receipt && r.receipt.status !== 'accepted')))
  const priority = [...priorityRows(rows), ...legacy]
  const source = priority.length ? priority : rows
  return [
    heading, stages, summary,
    priority.length ? '优先跟进' : '需求索引',
    ...source.slice(0, 10).map(entry),
    source.length > 10 ? '另有 ' + (source.length - 10) + ' 项可在看板查看。' : '',
    ...progress
  ].filter(Boolean).join('\n')
}
