import { useEffect, useState } from 'react'
import {
  Archive,
  ArchiveRestore,
  ArrowUpRight,
  Check,
  ChevronDown,
  FilePlus2,
  History,
  PencilLine,
  Search,
  Settings2,
  X,
} from 'lucide-react'
import { api, date, err, type Workspace, type Open } from './shared'
import './timeline.css'

const actions = {
  created: ['新增', FilePlus2],
  updated: ['修改', PencilLine],
  corrected: ['更正事实', History],
  archived: ['归档', Archive],
  restored: ['恢复', ArchiveRestore],
  confirmed: ['确认', Check],
  metadata: ['调整信息', Settings2],
} as const
const agents = {
  codex: 'Codex',
  workbuddy: 'WorkBuddy',
  claude: 'Claude',
  jarvis: 'Jarvis',
  other: '其他助手',
  unknown: '未标注',
}
const views = { all: '全部记录', decision: '决策回顾', corrected: '事实更正' }
const labels = new Map([
  ['user-stated', '个人陈述'],
  ['user-reviewed', '人工确认'],
  ['conversation-derived', '对话提炼'],
  ['source-derived', '资料提炼'],
  ['inferred', '推断'],
])
type Evidence = {
  version: string | null
  at: string
  title: string
  status: string
  evidence: string
  as_of: string
  agent: keyof typeof agents
  sources: string[]
  excerpt: string
  truncated: boolean
}
type Entry = Evidence & {
  id: string
  sha256: string
  action: keyof typeof actions
  type: string
  scope: string
  tags: string[]
  before: Evidence | null
}
type Report = { events: Entry[]; warnings: string[] }
const scopeLabel = (scope: string) => (scope === 'global' ? '全局' : scope)
const pageSize = 50

function Proof({ item, label }: { item: Evidence; label: string }) {
  return (
    <div>
      <small>
        {label} · {date(item.at)}
        {item.status === 'archived' ? ' · 已归档' : ''}
      </small>
      <strong>{item.title}</strong>
      <p>{item.excerpt || '正文为空'}</p>
      {item.truncated && <small>仅展示部分原文</small>}
      <small>
        {agents[item.agent]} · {labels.get(item.evidence) || item.evidence}
        {item.as_of ? ' · 资料截至 ' + item.as_of : ''}
      </small>
      {item.sources.map((source, i) => (
        <small key={i}>{source}</small>
      ))}
    </div>
  )
}

function RecordRow({
  entry: e,
  open,
  count,
  track,
}: {
  entry: Entry
  open: Open
  count: number
  track: () => void
}) {
  const [action, Icon] = actions[e.action]
  const current = e.version === e.id
  const status = !e.version
    ? '仅有创建时间'
    : !current
      ? '历史版本'
      : e.status === 'archived'
        ? '已归档'
        : '当前版本'
  return (
    <li>
      <time dateTime={e.at}>{e.at.slice(11, 16)}</time>
      <span className={'tl-icon tl-' + e.action}>
        <Icon size={15} />
      </span>
      <div className="tl-record">
        <div className="tl-name">
          <button onClick={() => open(e.id)} title="打开笔记的最新版本">
            {e.title}
            <ArrowUpRight size={15} />
          </button>
          {e.type === 'decision' && <span>决策</span>}
        </div>
        <div className="tl-meta">
          <strong>{action}</strong>
          <span>{status}</span>
          {e.version && <span>{agents[e.agent]}</span>}
          <span>{scopeLabel(e.scope)}</span>
          {e.as_of && <span>资料截至 {e.as_of}</span>}
        </div>
        {e.excerpt && <p>{e.excerpt}</p>}
        <div className="tl-controls">
          {e.version && (
            <details>
              <summary>
                {e.before ? '对照变更' : '查看依据'}
                <ChevronDown size={14} />
              </summary>
              <div className="tl-compare">
                {e.before && <Proof item={e.before} label="变更前" />}
                <Proof item={e} label={status} />
              </div>
              <small>以上为已保存版本的原文摘录。打开笔记可查阅完整历史。</small>
            </details>
          )}
          {count > 1 && (
            <button onClick={track}>
              <History size={14} />
              追溯这篇 · {count}
            </button>
          )}
        </div>
      </div>
    </li>
  )
}

function matches(e: Entry, keyword: string) {
  if (!keyword) return true
  return [
    e.title,
    e.scope,
    e.excerpt,
    agents[e.agent],
    ...e.tags,
    ...e.sources,
    e.before?.title,
    e.before?.excerpt,
    ...(e.before?.sources || []),
  ].some((s) => s?.toLowerCase().includes(keyword))
}

export function Timeline({ db, open }: { db: Workspace; open: Open }) {
  const [report, setReport] = useState<Report>()
  const [error, fail] = useState('')
  const [request, retry] = useState(0)
  const [view, select] = useState<keyof typeof views>('all')
  const [query, search] = useState('')
  const [scope, limit] = useState('')
  const [agent, channel] = useState('')
  const [id, focus] = useState('')
  const [size, show] = useState(pageSize)

  useEffect(() => {
    let ignore = false
    fail('')
    api<Report>('timeline')
      .then((next) => {
        if (!ignore) setReport(next)
      })
      .catch((e) => {
        if (!ignore) fail(err(e))
      })
    return () => {
      ignore = true
    }
  }, [db, request])
  useEffect(() => show(pageSize), [view, query, scope, agent, id])

  if (error)
    return (
      <div className="warn" role="alert">
        {error} <button onClick={() => retry((r) => r + 1)}>重试</button>
      </div>
    )
  if (!report)
    return (
      <div className="empty" role="status">
        正在读取笔记和历史版本…
      </div>
    )

  const notes = new Map(db.notes.map((n) => [n.id, n]))
  const events = report.events.filter((e) => notes.get(e.id)?.sha256 === e.sha256)
  const keyword = query.toLowerCase().trim().replace(/^#/, '')
  const counts = new Map<string, number>()
  for (const item of events) counts.set(item.id, (counts.get(item.id) || 0) + 1)
  const scopes = [...new Set(events.map((e) => e.scope))].sort()
  const filtered = events.filter(
    (e) =>
      (!id || e.id === id) &&
      (view === 'all' || (view === 'decision' ? e.type === 'decision' : e.action === 'corrected')) &&
      (!scope || scope === e.scope) &&
      (!agent || agent === e.agent) &&
      matches(e, keyword),
  )
  const groups = new Map<string, Entry[]>()
  for (const event of filtered.slice(0, size)) {
    const day = event.at.slice(0, 10)
    if (!groups.has(day)) groups.set(day, [])
    groups.get(day)!.push(event)
  }
  function reset(to = '') {
    select('all')
    search('')
    limit('')
    channel('')
    focus(to)
  }
  return (
    <div className="scroll">
      <div className="timeline">
        <header>
          <div className="switch">
            {(Object.keys(views) as (keyof typeof views)[]).map((key) => (
              <button
                key={key}
                className={view === key ? 'on' : ''}
                aria-pressed={view === key}
                onClick={() => select(key)}
              >
                {views[key]}
              </button>
            ))}
          </div>
          <small role="status">{filtered.length} 条记录 · 北京时间</small>
        </header>
        <div className="tl-filters">
          <label>
            <Search size={16} />
            <input
              value={query}
              onChange={(e) => search(e.target.value)}
              aria-label="筛选时间线"
              placeholder="搜索标题、标签、来源或摘录"
            />
            {query && (
              <button aria-label="清除搜索" onClick={() => search('')}>
                <X size={15} />
              </button>
            )}
          </label>
          <select aria-label="适用范围" value={scope} onChange={(e) => limit(e.target.value)}>
            <option value="">全部范围</option>
            {scopes.map((s) => (
              <option value={s} key={s}>
                {scopeLabel(s)}
              </option>
            ))}
          </select>
          <select aria-label="记录来源" value={agent} onChange={(e) => channel(e.target.value)}>
            <option value="">全部来源</option>
            {Object.entries(agents).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </div>
        {id && (
          <button className="tl-tracking" onClick={() => focus('')}>
            仅看「{notes.get(id)?.title || '这篇笔记'}」<X size={14} />
          </button>
        )}
        {events.length !== report.events.length && (
          <div className="warn">部分笔记已变更。同步后会显示新版记录。</div>
        )}
        {!!report.warnings.length && (
          <details className="warn">
            <summary>有 {report.warnings.length} 项记录无法完整显示</summary>
            {report.warnings.map((warning, i) => (
              <p key={i}>{warning}</p>
            ))}
          </details>
        )}
        {[...groups].map(([day, items]) => (
          <section key={day}>
            <h2>{day.replace(/-/g, '.')}</h2>
            <ol>
              {items.map((e) => (
                <RecordRow
                  key={e.id + '-' + e.version + '-' + e.at + '-' + e.sha256}
                  entry={e}
                  open={open}
                  count={id ? 0 : counts.get(e.id)!}
                  track={() => reset(e.id)}
                />
              ))}
            </ol>
          </section>
        ))}
        {filtered.length > size && (
          <button className="btn" onClick={() => show(size + pageSize)}>
            查看更多
          </button>
        )}
        {!filtered.length && (
          <div className="empty">
            <History size={28} />
            {view === 'decision'
              ? '还没有符合条件的决策记录'
              : view === 'corrected'
                ? '还没有符合条件的事实更正'
                : '没有符合条件的记录'}
            {(query || id || agent || scope || view !== 'all') && (
              <button className="btn" onClick={() => reset()}>
                查看全部记录
              </button>
            )}
          </div>
        )}
      </div>
    </div>
  )
}
