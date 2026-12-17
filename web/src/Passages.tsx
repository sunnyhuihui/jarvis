import { useState, useEffect } from 'react'
import { ArrowUp, ArrowUpRight, Search, Sparkles, Plus, X, ScanSearch } from 'lucide-react'
import {
  Dialog,
  Dot,
  api,
  active,
  err,
  label,
  type Open,
  type Anchor,
  type Full,
  type Workspace,
  type Note,
} from './shared'
import './passages.css'

type Hit = Anchor & { id: string; match: string; reasons: string[] }
type Matches = { items: Hit[]; warning: string }
type Case = { scope: string; query: string; expected: string }
type Benchmark = {
  results: { rank: number | null; hits: Hit[]; warning: string }[]
  count: number
  skipped: number
  hit1: number | null
  hit3: number | null
  mrr: number | null
}

export function locationOf(loc: Anchor['location']) {
  if (!loc) return ''
  const page = loc.page ? '第 ' + loc.page + ' 页' : ''
  const span = loc.line === loc.end_line ? loc.line : loc.line + '–' + loc.end_line
  return [
    page,
    loc.heading !== page && loc.heading,
    '第 ' + span + ' 行',
    loc.repeated && '首次出现',
  ]
    .filter(Boolean)
    .join(' · ')
}

export function Evidence({ note, anchor }: { note: Full; anchor: Anchor }) {
  if (anchor.sha256 && anchor.sha256 !== note.sha256)
    return <p className="warn">引用时的版本已变化。请核对最新正文或查看版本历史。</p>
  const quote = anchor.excerpt
  const first = note.body.indexOf(quote)
  if (first < 0 || !quote.trim()) return <p className="warn">这段摘录无法逐字定位，请核对原文。</p>
  const before = note.body.slice(0, first)
  const after = note.body.slice(first + quote.length)
  const line = before.split('\n').length
  const heading = Array.from(before.matchAll(/^#{1,6}\s+(.+)$/gm)).at(-1)?.[1] || ''
  const loc = anchor.location || {
    line,
    end_line: line + quote.split('\n').length - 1,
    heading,
    page: null,
    repeated: after.includes(quote),
  }
  return (
    <aside className="pg-evidence">
      <small>原文定位 · {locationOf(loc)}</small>
      <div>
        {before.length > 130 ? '…' : ''}
        {before.slice(-130)}
        <mark>{quote}</mark>
        {after.slice(0, 130)}
        {after.length > 130 ? '…' : ''}
      </div>
    </aside>
  )
}

export function Lookup({
  db,
  close,
  open,
  ask,
  library,
}: {
  db: Workspace
  close: () => void
  open: Open
  ask: (draft: string) => void
  library?: (query: string) => void
}) {
  const [q, type] = useState('')
  const [scope, filter] = useState('')
  const [ready, check] = useState(false)
  const [response, found] = useState<Matches & { key: string }>()
  const [error, fail] = useState('')
  const query = q.trim()
  const key = JSON.stringify({ query, scope: scope || null, ready })
  const current = response?.key === key ? response : undefined
  const notes = new Map(db.notes.map((n) => [n.id, n]))
  const recent =
    query || ready
      ? []
      : db.notes.filter((n) => active(n) && (!scope || scope === n.scope)).slice(0, 6)
  const hits = (current?.items || []).filter((h) => notes.get(h.id)?.sha256 === h.sha256)
  const direct = hits.filter((h) => h.match !== 'related')
  const related = hits.filter((h) => h.match === 'related')
  useEffect(() => {
    fail('')
    if (!query) return
    let ignore = false
    const timer = setTimeout(
      () =>
        api<Matches>('passages', { query, scope: scope || null, ready })
          .then((result) => {
            if (!ignore) found({ ...result, key })
          })
          .catch((e) => {
            if (!ignore) fail(err(e))
          }),
      db.semantic ? 260 : 120,
    )
    return () => {
      ignore = true
      clearTimeout(timer)
    }
  }, [key, db, query, scope, ready])
  function row(hit: Hit) {
    const n = notes.get(hit.id)!
    return (
      <button key={n.id} className="reference pg-result" onClick={() => open(n.id, hit)}>
        <Dot id={n.category} />
        <div>
          <strong>{n.title}</strong>
          <small>
            {[n.scope !== 'global' && n.scope, label(n), ...hit.reasons, locationOf(hit.location)]
              .filter(Boolean)
              .join(' · ')}
          </small>
          <span>{hit.excerpt}</span>
        </div>
        <ArrowUpRight />
      </button>
    )
  }
  return (
    <Dialog title="搜索知识库" close={close} classes="lookup">
      <form
        className="query"
        onSubmit={(e) => {
          e.preventDefault()
          if (hits[0]) open(hits[0].id, hits[0])
          else if (recent[0]) open(recent[0].id)
        }}
      >
        <Search />
        <input
          data-focus
          placeholder="输入关键词、自然语言、“短语”或 #标签"
          maxLength={500}
          value={q}
          onChange={(e) => type(e.target.value)}
        />
        <button
          className="icon action"
          aria-label="打开第一项"
          disabled={!hits.length && !recent.length}
        >
          <ArrowUp />
        </button>
      </form>
      <div className="pg-filters">
        <select aria-label="搜索范围" value={scope} onChange={(e) => filter(e.target.value)}>
          <option value="">全部范围</option>
          {Array.from(new Set(db.notes.map((n) => n.scope)))
            .sort()
            .map((s) => (
              <option key={s} value={s}>
                {s === 'global' ? '全局' : s}
              </option>
            ))}
        </select>
        <label>
          <input type="checkbox" checked={ready} onChange={(e) => check(e.target.checked)} />
          仅可召回记忆
        </label>
      </div>
      <div className="lookup-body">
        {error && <p className="bad">{error}</p>}
        {db.semanticWarning && <p className="warn">{db.semanticWarning}，仅使用关键词。</p>}
        {current?.warning && <p className="warn">{current.warning}</p>}
        <small role="status">
          {query
            ? current
              ? '关键词匹配 · ' + direct.length
              : error
                ? ''
                : '正在检索本地笔记…'
            : ready
              ? '输入关键词查找当前有效的记忆'
              : '近期笔记'}
        </small>
        {recent.map((n) => (
          <button key={n.id} className="result" onClick={() => open(n.id)}>
            <Dot id={n.category} />
            <strong>{n.title}</strong>
            <small>{label(n)}</small>
          </button>
        ))}
        {direct.map(row)}
        {!!related.length && (
          <>
            <small>语义相近 · {related.length}</small>
            {related.map(row)}
          </>
        )}
        {current && !hits.length && <p>没有找到匹配的内容，试试更短的关键词或 #标签。</p>}
        {hits.length === 100 && <small>已展示前 100 条，可按范围缩小结果。</small>}
      </div>
      <footer>
        {library && !scope && !ready && query && query.length <= 300 && (
          <button className="textbtn" onClick={() => library(query)}>
            <ScanSearch />
            查找资料与图片
          </button>
        )}
        <button className="textbtn" onClick={() => ask(q)}>
          <Sparkles />
          问问 Jarvis
        </button>
      </footer>
    </Dialog>
  )
}

export function Evaluate({ scope, notes, open }: { scope: string; notes: Note[]; open: Open }) {
  const empty = { scope, query: '', expected: '' }
  const [cases, set] = useState<Case[]>([empty])
  const [result, show] = useState<Benchmark>()
  const [busy, wait] = useState(false)
  const [error, fail] = useState('')
  const names = new Map(notes.map((n) => [n.id, n.title]))
  const invalid = cases.some((c) => !c.query.trim() || !names.has(c.expected))
  function change(items: Case[]) {
    set(items)
    show(undefined)
    fail('')
  }
  function update(i: number, value: Partial<Case>) {
    change(cases.map((c, j) => (i === j ? { ...c, ...value } : c)))
  }
  const pct = (n: number | null) => (n == null ? '—' : Math.round(n * 100) + '%')
  return (
    <section className="pg-test">
      <h2>这次能找对吗？</h2>
      <p>
        输入你真正会问的问题，选出希望召回的笔记。只评测当前范围的前三条结果，不调用对话模型，也不保存问题。
      </p>
      {!notes.length ? (
        <p>当前范围暂无可评测的记忆。</p>
      ) : (
        <>
          <form
            onSubmit={async (e) => {
              e.preventDefault()
              if (busy || invalid) return
              wait(true)
              fail('')
              try {
                show(await api<Benchmark>('recall/evaluate', { cases }))
              } catch (e) {
                fail(err(e))
              } finally {
                wait(false)
              }
            }}
          >
            {cases.map((c, i) => (
              <fieldset key={i} disabled={busy}>
                <legend>问题 {i + 1}</legend>
                <input
                  aria-label={'问题 ' + (i + 1)}
                  required
                  value={c.query}
                  maxLength={500}
                  placeholder="例如，如何验收一次发布？"
                  onChange={(e) => update(i, { query: e.target.value })}
                />
                <select
                  aria-label={'预期笔记 ' + (i + 1)}
                  required
                  value={c.expected}
                  onChange={(e) => update(i, { expected: e.target.value })}
                >
                  <option value="">选择预期笔记</option>
                  {notes.map((n) => (
                    <option key={n.id} value={n.id}>
                      {n.title} · {n.as_of || n.modified.slice(0, 10)}
                    </option>
                  ))}
                </select>
                {cases.length > 1 && (
                  <button
                    type="button"
                    className="icon"
                    aria-label={'移除问题 ' + (i + 1)}
                    onClick={() => change(cases.filter((_, j) => j !== i))}
                  >
                    <X size={16} />
                  </button>
                )}
              </fieldset>
            ))}
            <div className="pg-actions">
              <button
                type="button"
                className="textbtn"
                disabled={busy || cases.length >= 20}
                onClick={() => change([...cases, empty])}
              >
                <Plus size={16} />
                增加问题
              </button>
              <button className="btn primary" disabled={busy || invalid}>
                {busy ? '评测中…' : '开始评测'}
              </button>
            </div>
          </form>
          {error && <p className="bad">{error}</p>}
          {result && (
            <div role="status">
              <div className="pg-scores">
                <span>
                  首条命中<strong>{pct(result.hit1)}</strong>
                </span>
                <span>
                  前三命中<strong>{pct(result.hit3)}</strong>
                </span>
                <span title="预期笔记在前三位的排名倒数均值，未找到按零计算">
                  MRR@3<strong>{result.mrr?.toFixed(2) ?? '—'}</strong>
                </span>
              </div>
              <small>
                有效 {result.count} 题 · 跳过 {result.skipped} 题 · 仅说明本次样本的检索表现
              </small>
              {result.results.map((r, i) => (
                <div className="pg-ranks" key={i}>
                  <strong>
                    {i + 1}. {cases[i].query} ·{' '}
                    {r.rank == null ? '已跳过' : r.rank ? '排在第 ' + r.rank + ' 位' : '前三未命中'}
                  </strong>
                  {r.warning && <p className="warn">{r.warning}</p>}
                  {r.hits.map((h, j) => (
                    <button className="textbtn" key={h.id} onClick={() => open(h.id, h)}>
                      {j + 1} · {names.get(h.id)} {h.id === cases[i].expected ? '✓' : ''}
                      <ArrowUpRight size={14} />
                    </button>
                  ))}
                </div>
              ))}
            </div>
          )}
        </>
      )}
    </section>
  )
}
