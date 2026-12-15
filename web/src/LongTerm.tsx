import { useEffect, useRef, useState } from 'react'
import {
  ArrowUpRight,
  CalendarDays,
  Check,
  ChevronDown,
  ChevronRight,
  FolderOpen,
  Layers3,
  Pause,
  Pin,
  Play,
  ScanSearch,
  Search,
  SlidersHorizontal,
  X,
} from 'lucide-react'
import { api, err, Dot, type Workspace, type Open, type Note } from './shared'
import { Evaluate, locationOf } from './Passages'
import type { Anchor, ReferenceCheck } from './shared'
import './longterm.css'

const states = {
  ready: '可召回',
  due: '待复核',
  muted: '已暂停',
  conflict: '有冲突',
  future: '未生效',
}
const actions = {
  pin: '已置顶',
  unpin: '已取消置顶',
  mute: '已暂停召回',
  resume: '已恢复参与筛选',
  verify: '已核实仍有效',
  schedule: '已更新复核日期',
}
type State = keyof typeof states
type Action = keyof typeof actions
type Entry = {
  reference_check?: ReferenceCheck
  id: string
  sha256: string
  mode: 'normal' | 'pinned' | 'muted'
  state: State
  reason: string
  review_after: string
  checked_at: string
}
type Match = Anchor & { id: string; reasons: string[]; match: string }
type Practice = {
  text: string
  scope: string
  count: number
  days: number
  examples: { id: string; quote: string; date: string }[]
}
type Report = {
  date: string
  scope: string
  scopes: { scope: string; count: number; due: number }[]
  items: Match[]
  practices: Practice[]
  records: Entry[]
  warning: string
}
type Change = (entry: Entry, action: Action, day?: string) => void
type Props = { db: Workspace; open: Open; refresh: () => Promise<void> }
type View = 'recall' | 'due' | 'manage' | 'test'
const scopeName = (s: string) => (s === 'global' ? '全局' : s)

function MemoryRow({
  entry,
  note,
  hit,
  open,
  tomorrow,
  change,
  busy,
}: {
  entry: Entry
  note: Note
  hit?: Match
  open: Open
  tomorrow: string
  change?: Change
  busy: boolean
}) {
  const [expanded, expand] = useState(false)
  const [day, schedule] = useState('')
  const pinned = entry.mode === 'pinned'
  const ready = entry.state === 'ready'
  const paused = entry.state === 'muted'
  const pinLabel = pinned ? '取消置顶' : '置顶'
  return (
    <section className="lt-row">
      <header>
        <h3>
          <button onClick={() => open(note.id, hit)} title="打开原文">
            <Dot id={note.category} />
            <span>{note.title}</span>
            <ArrowUpRight size={15} />
          </button>
        </h3>
        {pinned && !change && <Pin size={16} className="lt-pinned" aria-label="已置顶" />}
        {change && (
          <>
            {(ready || pinned) && (
              <button
                className={'icon' + (pinned ? ' lt-pinned' : '')}
                title={pinLabel}
                aria-label={pinLabel + '「' + note.title + '」'}
                disabled={busy}
                onClick={() => change(entry, pinned ? 'unpin' : 'pin')}
              >
                <Pin size={16} />
              </button>
            )}
            <button
              className="icon"
              title="管理记忆"
              aria-label={'管理记忆「' + note.title + '」'}
              aria-expanded={expanded}
              onClick={() => expand(!expanded)}
            >
              <SlidersHorizontal size={16} />
            </button>
          </>
        )}
      </header>
      <div className="lt-meta">
        {pinned && <b>已置顶</b>}
        {hit ? (
          hit.reasons
            .filter((reason) => reason !== '已置顶')
            .map((reason) => <span key={reason}>{reason}</span>)
        ) : (
          <span className={'lt-' + entry.state}>{states[entry.state]}</span>
        )}
        {note.as_of ? (
          <span>截至 {note.as_of}</span>
        ) : (
          <span>更新于 {note.modified.slice(0, 10)}</span>
        )}
        {!hit && entry.review_after && <span>复核日 {entry.review_after}</span>}
      </div>
      <p className="lt-excerpt">{hit?.excerpt || note.excerpt}</p>
      {hit?.location && <small>{locationOf(hit.location)}</small>}
      {!ready && entry.reason && <p className="lt-reason">{entry.reason}</p>}
      {change && expanded && (
        <div className="lt-edit">
          {(entry.checked_at || (hit && entry.review_after)) && (
            <small>
              {entry.checked_at && '上次核实 ' + entry.checked_at}
              {hit && entry.review_after && '　复核日 ' + entry.review_after}
            </small>
          )}
          <div>
            {entry.reference_check?.blocked || entry.reference_check?.changed.length ? (
              <button className="btn" onClick={() => open(note.id)}>
                核对引用原文
              </button>
            ) : (
              (ready || entry.state === 'due') && (
                <button
                  className="btn"
                  disabled={busy}
                  onClick={() => change(entry, 'verify')}
                  title="按今天重新计算默认复核期限"
                >
                  <Check size={15} />
                  核实仍有效
                </button>
              )
            )}
            <button
              className="btn"
              disabled={busy}
              onClick={() => change(entry, paused ? 'resume' : 'mute')}
            >
              {paused ? (
                <>
                  <Play size={14} />
                  恢复召回
                </>
              ) : (
                <>
                  <Pause size={14} />
                  暂停召回
                </>
              )}
            </button>
          </div>
          {ready && (
            <form
              onSubmit={(e) => {
                e.preventDefault()
                change(entry, 'schedule', day)
              }}
            >
              <label>
                <CalendarDays size={15} />
                复核日期
                <input
                  type="date"
                  required
                  min={tomorrow}
                  value={day}
                  onChange={(e) => schedule(e.target.value)}
                />
              </label>
              <button className="btn" disabled={busy || !day || day < tomorrow}>
                设定
              </button>
            </form>
          )}
          <small>
            {ready || entry.state === 'due' ? '核实后按默认期限重新计算复核日。' : ''}
            {paused ? '恢复后仍会检查有效期和冲突。' : '暂停召回会保留原文。'}
          </small>
        </div>
      )}
    </section>
  )
}

function Practices({
  practices,
  notes,
  open,
}: {
  practices: Practice[]
  notes: Map<string, Note>
  open: Open
}) {
  return (
    <section className="lt-practices">
      <h2>
        <Layers3 />
        常见做法
      </h2>
      {!practices.length && (
        <p>同一范围内，有做法在不同日期的多篇笔记里反复出现时，会在这里列出原文。</p>
      )}
      {practices.map((p) => (
        <details key={p.text}>
          <summary>
            {p.text}
            <small>
              {p.days} 天 · {p.count} 篇笔记{' '}
              <span>
                查看依据 <ChevronDown size={14} />
              </span>
            </small>
          </summary>
          {p.examples.map((ex) => (
            <button key={ex.id} onClick={() => open(ex.id)}>
              <time>{ex.date}</time>
              <strong>
                {notes.get(ex.id)?.title}
                <ArrowUpRight size={13} />
              </strong>
              <span>{ex.quote}</span>
            </button>
          ))}
        </details>
      ))}
      {!!practices.length && <p>仅列出原文中反复出现的做法，不会自动写成个人偏好。</p>}
    </section>
  )
}

export function LongTerm({ db, open, refresh }: Props) {
  const [request, search] = useState({ scope: 'global', query: '' })
  const [response, setResponse] = useState<{ request: typeof request; data: Report }>()
  const [error, fail] = useState('')
  const [notice, tell] = useState('')
  const [busy, save] = useState(false)
  const [view, select] = useState<View>('recall')
  const [input, setInput] = useState('')
  const [filter, show] = useState('')
  const [keyword, narrow] = useState('')
  const [limit, more] = useState(30)
  const scroller = useRef<HTMLDivElement>(null)

  useEffect(() => {
    let ignore = false
    fail('')
    api<Report>('memory', { ...request, limit: 6 })
      .then((data) => {
        if (!ignore) setResponse({ request, data })
      })
      .catch((e) => {
        if (!ignore) fail(err(e))
      })
    return () => {
      ignore = true
    }
  }, [request, db])
  useEffect(() => {
    if (!notice) return
    const timer = window.setTimeout(() => tell(''), 3500)
    return () => clearTimeout(timer)
  }, [notice])
  useEffect(() => more(30), [request, view, filter, keyword])
  const report = response?.request === request ? response.data : undefined
  // A continuously open client must recompute deadlines when the vault day changes.
  const midnight = report && Date.parse(report.date + 'T00:00:00+08:00') + 86400000
  useEffect(() => {
    if (!midnight) return
    const timer = window.setTimeout(
      () => search((r) => ({ ...r })),
      Math.max(1000, midnight - Date.now()),
    )
    return () => clearTimeout(timer)
  }, [midnight])

  async function change(entry: Entry, action: Action, day?: string) {
    save(true)
    try {
      await api(
        'notes/' + entry.id + '/memory',
        { expected: entry.sha256, action, review_after: day },
        'PATCH',
      )
      tell(actions[action])
    } catch (e) {
      tell(err(e))
    } finally {
      await refresh()
      save(false)
    }
  }

  if (error)
    return (
      <div className="warn" role="alert">
        {error} <button onClick={() => search({ ...request })}>重试</button>
      </div>
    )
  if (!report)
    return (
      <div className="empty" role="status">
        正在整理记忆…
      </div>
    )

  const tomorrow = new Date(Date.parse(report.date) + 86400000).toISOString().slice(0, 10)
  const notes = new Map(db.notes.map((n) => [n.id, n]))
  const records = report.records.filter((r) => r.sha256 === notes.get(r.id)?.sha256)
  const byId = new Map(records.map((r) => [r.id, r]))
  const items = report.items.filter((i) => byId.has(i.id))
  const practices = report.practices.filter((p) => p.examples.every((ex) => byId.has(ex.id)))
  const due = records
    .filter((r) => r.state === 'due')
    .sort((a, b) => a.review_after.localeCompare(b.review_after))
  const otherDue = report.scopes.filter((s) => s.scope !== request.scope && s.due > 0)
  const term = keyword.trim().toLowerCase()
  const managed = records.filter((r) => {
    if (filter && (filter === 'pinned' ? r.mode !== 'pinned' : r.state !== filter)) return false
    const n = notes.get(r.id)!
    return [n.title, n.excerpt, ...n.tags].some((s) => s.toLowerCase().includes(term))
  })
  function navigate(next: View, state = '') {
    scroller.current?.scrollTo(0, 0)
    select(next)
    show(state)
    narrow('')
  }
  function row(entry: Entry, hit?: Match) {
    return (
      <MemoryRow
        key={entry.sha256}
        entry={entry}
        note={notes.get(entry.id)!}
        open={open}
        tomorrow={tomorrow}
        hit={hit}
        change={db.readOnly ? undefined : change}
        busy={busy}
      />
    )
  }
  const summary = (Object.keys(states) as State[]).map((state) => ({
    state,
    count: records.filter((r) => r.state === state).length,
  }))
  const recall = view === 'recall'
  const listing = view === 'due' ? due : managed
  return (
    <div className="scroll" ref={scroller}>
      <div className="longterm">
        <header className="lt-head">
          <div className="switch">
            {(
              [
                ['recall', '任务召回'],
                ['due', '待复核'],
                ['manage', '管理记忆'],
                ['test', '评测'],
              ] as const
            ).map(([key, label]) => (
              <button
                key={key}
                className={view === key ? 'on' : ''}
                aria-pressed={view === key}
                onClick={() => navigate(key)}
              >
                {label}
                {key === 'due' && !!due.length && <b>{due.length}</b>}
              </button>
            ))}
          </div>
          <label>
            <FolderOpen size={16} />
            范围
            <select
              aria-label="记忆范围"
              value={request.scope}
              onChange={(e) => {
                setInput('')
                navigate(view)
                search({ scope: e.target.value, query: '' })
              }}
            >
              {!report.scopes.some((s) => s.scope === request.scope) && (
                <option value={request.scope}>{scopeName(request.scope)} · 0</option>
              )}
              {report.scopes.map((s) => (
                <option key={s.scope} value={s.scope}>
                  {scopeName(s.scope)} · {s.count}
                  {s.due > 0 ? ' · 待复核 ' + s.due : ''}
                </option>
              ))}
            </select>
          </label>
        </header>
        {records.length !== report.records.length && (
          <div className="warn">部分笔记已变更，等待同步后显示。</div>
        )}
        {report.warning && <div className="warn">{report.warning}</div>}
        <div className="lt-grid">
          <div>
            {view === 'test' ? (
              <Evaluate
                key={request.scope}
                scope={request.scope}
                notes={records.filter((r) => r.state === 'ready').map((r) => notes.get(r.id)!)}
                open={open}
              />
            ) : recall ? (
              <>
                <section className="lt-task">
                  <h2>这次要接着做什么？</h2>
                  <p>从当前范围找回相关的决定、方法和偏好。</p>
                  <form
                    onSubmit={(e) => {
                      e.preventDefault()
                      search({ ...request, query: input.trim() })
                    }}
                  >
                    <Search size={18} />
                    <input
                      maxLength={500}
                      value={input}
                      onChange={(e) => setInput(e.target.value)}
                      aria-label="当前任务"
                      placeholder="例如，用户访谈怎么招募？"
                    />
                    {(input || request.query) && (
                      <button
                        type="button"
                        aria-label="清除任务"
                        onClick={() => {
                          setInput('')
                          search({ ...request, query: '' })
                        }}
                      >
                        <X size={16} />
                      </button>
                    )}
                    <button className="btn primary">召回</button>
                  </form>
                </section>
                <div className="lt-heading">
                  <h2>{request.query ? '与「' + request.query + '」相关' : '接续上次工作'}</h2>
                  <small role="status">{items.length} 条原文</small>
                </div>
                {items.map((i) => row(byId.get(i.id)!, i))}
                {!items.length && (
                  <div className="empty">
                    <ScanSearch size={27} />
                    {!records.length
                      ? '当前范围还没有记忆，可切换其他范围。'
                      : request.query
                        ? '没有匹配的记忆，试试其他关键词。'
                        : '当前没有可召回的记忆。'}
                    {!!records.length && (
                      <button className="btn" onClick={() => navigate('manage')}>
                        管理记忆
                      </button>
                    )}
                  </div>
                )}
              </>
            ) : (
              <>
                <div className="lt-heading">
                  <h2>{view === 'due' ? '请核实这些记忆是否仍然有效' : '当前范围的记忆'}</h2>
                  <small role="status">{listing.length} 条</small>
                </div>
                {view === 'due' ? (
                  <p className="lt-help">
                    到期后暂不用于任务召回。
                    {!db.readOnly && '打开原文核对，再通过右侧设置确认或暂停。'}
                  </p>
                ) : (
                  <div className="lt-filters">
                    <label>
                      <Search size={16} />
                      <input
                        type="search"
                        value={keyword}
                        aria-label="筛选记忆"
                        placeholder="筛选标题、标签或摘录"
                        onChange={(e) => narrow(e.target.value)}
                      />
                    </label>
                    <select
                      aria-label="记忆状态"
                      value={filter}
                      onChange={(e) => show(e.target.value)}
                    >
                      <option value="">全部状态</option>
                      <option value="pinned">已置顶</option>
                      {summary.map((s) => (
                        <option key={s.state} value={s.state}>
                          {states[s.state]} · {s.count}
                        </option>
                      ))}
                    </select>
                  </div>
                )}
                {listing.slice(0, limit).map((r) => row(r))}
                {!listing.length && (
                  <div className="empty">
                    {view === 'due' ? '目前没有到期的记忆' : '没有符合条件的记忆'}
                  </div>
                )}
                {listing.length > limit && (
                  <button className="btn" onClick={() => more(limit + 30)}>
                    查看更多
                  </button>
                )}
              </>
            )}
          </div>
          <div className="lt-side">
            <section className="lt-summary">
              <h2>
                记忆状态 <small>{records.length} 条</small>
              </h2>
              <div className="lt-bar" aria-hidden="true">
                {summary.map(
                  (s) =>
                    s.count > 0 && (
                      <span className={'lt-' + s.state} key={s.state} style={{ flex: s.count }} />
                    ),
                )}
              </div>
              {summary.map(
                ({ state, count }) =>
                  (count > 0 || state === 'ready' || state === 'due' || state === 'muted') && (
                    <button
                      key={state}
                      className={'lt-' + state}
                      onClick={() =>
                        state === 'due' ? navigate('due') : navigate('manage', state)
                      }
                    >
                      <i />
                      {states[state]}
                      <span className="push">{count}</span>
                      <ChevronRight size={14} />
                    </button>
                  ),
              )}
              {!!otherDue.length && (
                <button
                  className="lt-next"
                  onClick={() => {
                    setInput('')
                    navigate('due')
                    search({ scope: otherDue[0].scope, query: '' })
                  }}
                >
                  其他范围有 {otherDue.reduce((sum, s) => sum + s.due, 0)} 条到期
                  <span className="push">去复核</span>
                  <ChevronRight size={14} />
                </button>
              )}
            </section>
            <Practices practices={practices} notes={notes} open={open} />
          </div>
        </div>
        {notice && (
          <div className="toast" role="status">
            {notice}
          </div>
        )}
      </div>
    </div>
  )
}
