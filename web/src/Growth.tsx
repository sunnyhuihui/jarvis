import { useEffect, useState } from 'react'
import {
  ArrowUpRight,
  CalendarRange,
  ChartNoAxesColumn,
  Compass,
  FileCheck2,
  Footprints,
} from 'lucide-react'
import { api, err, Dot, type Workspace, type Open } from './shared'
import './growth.css'

type Trend = { tag?: string; scope?: string; current: number; previous: number; ids: string[] }
type Gap = { kind: 'verify' | 'source' | 'method'; count: number; scope?: string; ids: string[] }
type Report = {
  date: string
  from: string
  previous_from: string
  days: number
  count: number
  previous: number
  active_days: number
  series: number[]
  by_day: Record<string, string[]>
  topics: Trend[]
  projects: Trend[]
  decisions: string[]
  methods: string[]
  gaps: Gap[]
  practices: {
    scope: string
    count: number
    days: number
    text: string
    examples: { id: string; date: string; quote: string; sha256: string }[]
  }[]
}
const scopeName = (s: string) => (s === 'global' ? '全局' : s)
const gapTitle = (g: Gap) =>
  ({
    verify: '检查到期或有冲突的笔记',
    source: '还有资料没有提炼成笔记',
    method: '为「' + g.scope + '」整理一份方法',
  })[g.kind]

export function Growth({ db, open }: { db: Workspace; open: Open }) {
  const [days, windowSize] = useState(30)
  const [scope, choose] = useState('')
  const [group, pick] = useState<'topics' | 'projects'>('topics')
  const [result, show] = useState<{ key: string; data: Report; db: Workspace }>()
  const [problem, fail] = useState('')
  const [retry, reload] = useState(0)
  const [day, inspect] = useState('')
  const key = 'growth?days=' + days + (scope ? '&scope=' + encodeURIComponent(scope) : '')
  const data = result?.key === key && result.db === db ? result.data : undefined
  useEffect(() => {
    let ignore = false
    fail('')
    inspect('')
    api<Report>(key)
      .then((data) => {
        if (!ignore) show({ key, data, db })
      })
      .catch((e) => {
        if (!ignore) fail(err(e))
      })
    return () => {
      ignore = true
    }
  }, [db, key, retry])

  const notes = new Map(db.notes.map((n) => [n.id, n]))
  const rows = data?.[group] || []
  const max = Math.max(1, ...rows.flatMap((r) => [r.current, r.previous]))
  const peak = Math.max(1, ...(data?.series || []))
  function evidence(ids: string[]) {
    return (
      <div className="growth-links">
        {ids.map((id) => {
          const note = notes.get(id)
          return note ? (
            <button key={id} onClick={() => open(id)}>
              <Dot id={note.category} />
              <span>{note.title}</span>
              <small>{note.as_of || note.created.slice(0, 10)}</small>
              <ArrowUpRight size={14} />
            </button>
          ) : null
        })}
      </div>
    )
  }
  return (
    <div className="growth">
      <div className="growth-head">
        <h2>知识变化</h2>
        <select aria-label="画像范围" value={scope} onChange={(e) => choose(e.target.value)}>
          <option value="">全部范围</option>
          {Array.from(new Set(db.notes.map((n) => n.scope)))
            .sort()
            .map((s) => (
              <option value={s} key={s}>
                {scopeName(s)}
              </option>
            ))}
        </select>
        <div className="switch">
          {[7, 30, 90].map((n) => (
            <button
              key={n}
              aria-pressed={days === n}
              className={days === n ? 'on' : ''}
              onClick={() => windowSize(n)}
            >
              {n} 天
            </button>
          ))}
        </div>
      </div>
      {problem ? (
        <p className="warn">
          {problem}
          <button onClick={() => reload(retry + 1)}>重试</button>
        </p>
      ) : !data ? (
        <p role="status">正在统计当前有效的记录…</p>
      ) : (
        <>
          <div className="growth-overview">
            <div className="growth-total">
              <span>
                <strong>{data.count}</strong> 篇记录
              </span>
              <span>
                <strong>{data.active_days}</strong> 天有记录
              </span>
              <span>
                <strong>{data.decisions.length}</strong> 个决定
              </span>
              <span>
                <strong>{data.methods.length}</strong> 篇方法
              </span>
            </div>
            <div className="growth-plot">
              <div className="growth-bars" aria-label="每天的记录数量">
                {data.series.map((count, i) => {
                  const when = new Date(Date.parse(data.from) + i * 86400000)
                    .toISOString()
                    .slice(0, 10)
                  return (
                    <button
                      key={when}
                      disabled={!count}
                      aria-pressed={day === when}
                      onClick={() => inspect(day === when ? '' : when)}
                      aria-label={when + ' · ' + count + ' 篇'}
                      title={when + ' · ' + count + ' 篇'}
                    >
                      <i style={{ height: Math.max(4, (100 * count) / peak) + '%' }} />
                    </button>
                  )
                })}
              </div>
              <small>
                <span>{data.from}</span>
                <span>{day ? day + ' · ' + data.by_day[day]?.length + ' 篇' : '按天查看原文'}</span>
                <span>{data.date}</span>
              </small>
            </div>
            {day && evidence(data.by_day[day] || [])}
            <small>
              <CalendarRange size={15} />
              上期自 {data.previous_from} 起，共 {data.previous} 篇 · 统计日按北京时间
            </small>
          </div>
          <div className="growth-columns">
            <div>
              <div className="growth-header">
                <h3>
                  <ChartNoAxesColumn />
                  记录分布
                </h3>
                <div className="switch">
                  {(['topics', 'projects'] as const).map((g) => (
                    <button
                      key={g}
                      className={group === g ? 'on' : ''}
                      aria-pressed={group === g}
                      onClick={() => pick(g)}
                    >
                      {g === 'topics' ? '主题' : '范围'}
                    </button>
                  ))}
                </div>
              </div>
              <div className="growth-label">
                <span>展开查看原文示例</span>
                <span>本期</span>
                <span>上期</span>
              </div>
              {rows.map((r) => (
                <details key={group + (r.tag || r.scope)} className="growth-trend">
                  <summary>
                    <span>{r.tag ? '#' + r.tag : scopeName(r.scope!)}</span>
                    <div>
                      <i style={{ width: (r.current * 100) / max + '%' }} />
                      <i style={{ width: (r.previous * 100) / max + '%' }} />
                    </div>
                    <b>{r.current}</b>
                    <small>{r.previous}</small>
                  </summary>
                  {evidence(r.ids)}
                </details>
              ))}
              {!rows.length && <p>这段时间没有足够的记录。可以切换范围或扩大时段。</p>}
              <h3>
                <Footprints />
                反复出现的做法
              </h3>
              {!data.practices.length && (
                <p>同一范围中至少两天都记录过相同做法时，才会在这里展示。</p>
              )}
              {data.practices.map((p) => (
                <details key={p.scope + p.text} className="growth-card">
                  <summary>
                    {p.text}
                    <small>
                      {scopeName(p.scope)} · {p.days} 天 · {p.count} 篇
                    </small>
                  </summary>
                  {p.examples.map((ex) => (
                    <button
                      className="textbtn"
                      key={ex.id}
                      onClick={() => open(ex.id, { excerpt: ex.quote, sha256: ex.sha256 })}
                    >
                      {ex.date} · {notes.get(ex.id)?.title}
                      <ArrowUpRight size={13} />
                    </button>
                  ))}
                </details>
              ))}
            </div>
            <div>
              <h3>
                <FileCheck2 />
                近期决定与方法
              </h3>
              {(
                [
                  ['决定', data.decisions],
                  ['方法', data.methods],
                ] as const
              ).map(([t, ids]) => (
                <details key={t} open={!!ids.length && ids.length < 5} className="growth-records">
                  <summary>
                    {t} · {ids.length}
                  </summary>
                  {ids.length ? evidence(ids) : <p>这段时间没有此类记录。</p>}
                </details>
              ))}
              <h3>
                <Compass />
                值得回看的地方
              </h3>
              {data.gaps.map((g) => (
                <details key={g.kind + g.scope} className="growth-card">
                  <summary>
                    {gapTitle(g)}
                    <small>
                      {g.kind === 'method' ? '本期跨多天记录，尚无方法笔记' : '当前范围全部时间'} ·{' '}
                      {g.count} 篇
                    </small>
                  </summary>
                  {evidence(g.ids)}
                </details>
              ))}
              {!data.gaps.length && <p>当前没有发现需要补充的地方。</p>}
              <a href="#review">
                去治理中心查看建议 <ArrowUpRight size={14} />
              </a>
            </div>
          </div>
          <details className="growth-help">
            <summary>这些数字怎样计算？</summary>
            <p>
              按资料适用日期统计，缺失时按创建日期。比较截至今天与紧邻的上一段等长时间，按范围、标题、相同正文去重。每篇的同一标签只算一次，展示记录数最多的
              8 项。
            </p>
            <p>
              只看当前有效的个人陈述、人工核实和已确认的对话提炼，排除原始资料、来源摘录、助手整理稿、个人档案和偏好。记录频次仅反映写下来的内容，不会改变个人事实。
            </p>
          </details>
        </>
      )}
    </div>
  )
}
