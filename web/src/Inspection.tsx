import { useEffect, useState } from 'react'
import { ChevronDown, ChevronRight, Clock3, GitCompareArrows, ScanSearch } from 'lucide-react'
import {
  err,
  request,
  type InspectionPair,
  type Issue,
  type Note,
  type Open,
  type Workspace,
} from './shared'

type Pair = Issue & InspectionPair
type Age = {
  id: string
  sha256: string
  date: string
  state: 'due' | 'aging'
  reason: string
  review_after: string
  verify: boolean
}
type Report = {
  pairs: Pair[]
  aging: Age[]
  current: number
  semantic: boolean
  vectors: { checked: number; limited: boolean; limit: number; warning: string }
}
type Props = {
  db: Workspace
  scope: string
  index: Map<string, Note>
  open: Open
  compare: (issue: Issue) => void
  verify: (n: Note) => void
  locked: boolean
  retry: number
}
const sections = ['全部', '冲突', '查重', '时效'] as const
type Section = (typeof sections)[number]

export function Inspection({ db, scope, index, open, compare, verify, locked, retry }: Props) {
  const [days, windowDays] = useState(180)
  const [report, show] = useState<Report>()
  const [error, fail] = useState('')
  const [filter, choose] = useState<Section>('全部')
  const [limit, more] = useState(30)
  useEffect(() => {
    const controller = new AbortController()
    const params = new URLSearchParams({ days: String(days) })
    if (scope) params.set('scope', scope)
    fail('')
    show(undefined)
    request('governance/inspect?' + params, undefined, 'GET', controller.signal)
      .then((r) => r.json())
      .then((r: Report) => {
        if (!controller.signal.aborted) show(r)
      })
      .catch((e) => {
        if (!controller.signal.aborted) fail(err(e))
      })
    return () => controller.abort()
  }, [db, scope, days, retry])
  const pairs = report?.pairs || []
  const aging = report?.aging || []
  const conflicts = pairs.filter((p) => p.kind === 'conflict').length
  const counts = [pairs.length + aging.length, conflicts, pairs.length - conflicts, aging.length]
  const filtered = pairs.filter(
    (p) => filter === '全部' || filter === (p.kind === 'conflict' ? '冲突' : '查重'),
  )
  const timed = filter === '全部' || filter === '时效' ? aging : []
  return (
    <section className="inspect">
      <div className="inspect-head">
        <ScanSearch size={22} />
        <div className="gov-main">
          <strong>同范围查重与时效检查</strong>
          <small role="status">
            {error
              ? '本次检查未完成'
              : !report
                ? '正在本机核对，原文保持不变…'
                : '已对照 ' +
                  report.current +
                  ' 篇 · ' +
                  (report.semantic
                    ? '本机向量比对 ' + report.vectors.checked + ' 篇'
                    : '当前仅用文字规则，启动时可用 --embeddings 加载本机模型')}
          </small>
        </div>
        <label className="gov-select">
          <select
            aria-label="时效提醒"
            value={days}
            onChange={(e) => windowDays(Number(e.target.value))}
          >
            {[30, 90, 180, 365].map((n) => (
              <option key={n} value={n}>
                {n} 天未核实
              </option>
            ))}
          </select>
          <ChevronDown size={14} />
        </label>
      </div>
      {error && (
        <div className="warn" role="alert">
          {error}，请点右上角重新检查。
        </div>
      )}
      {report && (
        <>
          {report.vectors.warning && <div className="warn">{report.vectors.warning}</div>}
          {report.semantic && report.vectors.limited && (
            <div className="warn">
              向量检查只覆盖最近 {report.vectors.limit} 篇候选。可缩小治理范围再查。
            </div>
          )}
          <div className="gov-filter">
            {sections.map((name, i) => (
              <button
                key={name}
                aria-pressed={name === filter}
                onClick={() => {
                  choose(name)
                  more(30)
                }}
              >
                {name} {counts[i]}
              </button>
            ))}
          </div>
          {filtered.slice(0, limit).map((p) => {
            const a = index.get(p.left),
              b = index.get(p.right)
            const conflict = p.kind === 'conflict'
            return (
              <button
                className="gov-line inspect-row"
                key={p.left + '/' + p.right}
                onClick={() => compare({ ...p, inspection: p })}
              >
                <span className={'gov-label ' + (conflict ? 'review' : 'automatic')}>
                  <GitCompareArrows size={14} />
                  {conflict
                    ? '冲突'
                    : p.kind === 'duplicate'
                      ? '副本'
                      : p.mode === 'semantic'
                        ? '语义相近'
                        : '用词相近'}
                </span>
                <span className="gov-main">
                  <strong>
                    {a?.title} · {b?.title}
                  </strong>
                  <small>{p.reason}</small>
                </span>
                <span className="gov-scope">{a?.scope === 'global' ? '全局' : a?.scope}</span>
                <ChevronRight size={15} />
              </button>
            )
          })}
          {timed.slice(0, Math.max(0, limit - filtered.length)).map((row) => {
            const n = index.get(row.id)
            if (!n) return null
            return (
              <div key={row.id} className="gov-line">
                <button className="gov-open" onClick={() => open(n.id)}>
                  <span className={'gov-label ' + (row.state === 'due' ? 'review' : '')}>
                    <Clock3 size={14} />
                    {row.state === 'due' ? '需复核' : '时效提醒'}
                  </span>
                  <span className="gov-main">
                    <strong>{n.title}</strong>
                    <small>
                      {row.reason}{' '}
                      {row.state === 'due' && row.review_after
                        ? '· 复核日 ' + row.review_after
                        : row.date && '· 依据日期 ' + row.date}
                    </small>
                  </span>
                </button>
                {!db.readOnly && row.verify && (
                  <button
                    className="btn"
                    disabled={locked || n.sha256 !== row.sha256}
                    onClick={() => verify(n)}
                  >
                    仍有效
                  </button>
                )}
              </div>
            )
          })}
          {!filtered.length && !timed.length && (
            <p className="gov-empty">当前筛选下没有待核对项。</p>
          )}
          {filtered.length + timed.length > limit && (
            <button className="btn" onClick={() => more(limit + 30)}>
              继续查看
            </button>
          )}
          <small className="inspect-note">
            相似度只用于找候选。时效提醒按最近核实日、适用日或创建日计算，不会自动停用。已到复核日的内容单独列出。深度检查不改变健康分。
          </small>
        </>
      )}
    </section>
  )
}
