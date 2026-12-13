import { Children, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import {
  ArrowUp,
  ArrowUpRight,
  Check,
  Copy,
  History,
  Link2,
  MessageCircle,
  Network,
  Pencil,
  Search,
  SlidersHorizontal,
  Sparkles,
  Square,
  Trash2,
  X,
} from 'lucide-react'
import {
  active,
  api,
  categories,
  Dialog,
  err,
  type Issue,
  type Open,
  type Workspace,
} from './shared'
import { ModelPicker } from './ModelPicker'
import { names, modelName, effortName, type Chat, type Summary, type Answer } from './useChat'
import { layout } from './layout'
import './chat.css'

export function Composer({
  chat,
  settings,
  submit,
  graph = false,
  history,
}: {
  chat: Chat
  settings: () => void
  submit: () => void
  graph?: boolean
  history?: () => void
}) {
  const { choice, draft, busy, remote } = chat
  const area = useRef<HTMLTextAreaElement>(null)
  useEffect(() => {
    const field = area.current!
    field.style.height = 'auto'
    field.style.height = Math.min(field.scrollHeight, graph ? 76 : 145) + 'px'
  }, [draft, graph])
  useEffect(() => {
    if (!graph && !busy && !chat.loading) area.current?.focus()
  }, [graph, busy, chat.loading])
  return (
    <form
      className={'composer' + (graph ? ' graph-composer' : '')}
      onSubmit={(e) => {
        e.preventDefault()
        if (draft.trim() && !busy && !chat.loading && !chat.checking) submit()
      }}
    >
      <div className="compose-input">
        <Sparkles size={19} />
        <textarea
          ref={area}
          rows={1}
          maxLength={500}
          aria-label="问问 Jarvis"
          readOnly={busy || chat.loading}
          value={draft}
          onChange={(e) => chat.write(e.target.value)}
          placeholder={graph || !chat.turns.length ? '问问 Jarvis，关于你的知识…' : '继续追问…'}
          onKeyDown={(e) => {
            if (
              e.key === 'Enter' &&
              !e.shiftKey &&
              !e.nativeEvent.isComposing &&
              e.keyCode !== 229
            ) {
              e.preventDefault()
              e.currentTarget.form?.requestSubmit()
            }
          }}
        />
      </div>
      <div className="compose-tools">
        <ModelPicker chat={chat} settings={settings} />
        {chat.persistent && (
          <button
            type="button"
            className="icon"
            aria-label="配置模型"
            title="配置模型与授权"
            disabled={!!chat.checking}
            onClick={settings}
          >
            <SlidersHorizontal size={16} />
          </button>
        )}
        {history && (
          <button
            type="button"
            className="icon"
            aria-label="历史会话"
            title="历史会话"
            onClick={history}
          >
            <History size={17} />
          </button>
        )}
        {draft.length > 440 && <small>{draft.length}/500</small>}
        <div className="push" />
        {busy ? (
          <button
            type="button"
            key="stop"
            className="compose-send"
            aria-label="停止回答"
            onClick={chat.stop}
          >
            <Square size={13} fill="currentColor" />
          </button>
        ) : (
          <button
            type="submit"
            key="send"
            className="compose-send"
            aria-label="提问"
            disabled={!draft.trim() || chat.loading || !!chat.checking}
          >
            <ArrowUp size={19} />
          </button>
        )}
      </div>
      {remote && !chat.checking && (
        <small className="send-notice">
          {names[choice.provider]} 将收到问题和最多 3 段摘录，可能计费
          {chat.strict ? ' · 仅依据笔记回答' : ''}
        </small>
      )}
      {chat.configWarning && <small className="send-notice">{chat.configWarning}</small>}
    </form>
  )
}

function EvidenceGraph({
  db,
  used,
  open,
}: {
  db: Workspace
  used: Map<string, number>
  open: Open
}) {
  const { points, lines } = useMemo(() => {
    const notes = db.notes.filter(active)
    if (notes.length > 300) notes.sort((a, b) => Number(used.has(b.id)) - Number(used.has(a.id)))
    return layout(notes.slice(0, 300), db.edges, 300, 155)
  }, [db, used])
  return (
    <svg className="evidence-map" viewBox="-14 -12 328 179" aria-label="本轮引用关系图">
      {lines.map(({ a, b }, i) => {
        const highlight = used.has(a.n.id) && used.has(b.n.id)
        return (
          <line
            key={i}
            x1={a.x}
            x2={b.x}
            y1={a.y}
            y2={b.y}
            stroke={highlight ? categories[a.n.category].color : '#e3e5e7'}
            strokeWidth={highlight ? 1.6 : 0.7}
          />
        )
      })}
      {points
        .slice()
        .sort((a, b) => Number(used.has(a.n.id)) - Number(used.has(b.n.id)))
        .map(({ n, x, y, r }) => {
          const num = used.get(n.id)
          const color = categories[n.category].color
          return (
            <g
              key={n.id}
              transform={'translate(' + x + ' ' + y + ')'}
              onClick={() => open(n.id)}
              role="button"
              aria-label={n.title + (num ? '，引用 ' + num : '，未引用')}
              tabIndex={num ? 0 : -1}
              onKeyDown={(e) => {
                if (e.key === 'Enter') open(n.id)
              }}
            >
              <title>{n.title}</title>
              {num && <circle fill={color} r={15} opacity=".17" />}
              <circle
                fill={num ? color : '#c8cdd2'}
                r={num ? 11 : Math.max(2, r * 0.59)}
                stroke="white"
                strokeWidth="1.2"
              />
              {num && (
                <text y={4} fill="white" fontSize={11} fontWeight={650} textAnchor="middle">
                  {num}
                </text>
              )}
            </g>
          )
        })}
    </svg>
  )
}

function usedNumbers(answer?: Answer, pending = false) {
  const used = new Set<number>()
  if (!answer || ['related', 'empty', 'general'].includes(answer.mode)) return used
  if (pending || answer.mode !== 'model') answer.citations.forEach((_, i) => used.add(i + 1))
  else for (const match of answer.answer.matchAll(/\[(\d+)\]/g)) used.add(Number(match[1]))
  return used
}

function References({
  answer,
  pending,
  db,
  open,
  close,
}: {
  answer?: Answer
  pending: boolean
  db: Workspace
  open: Open
  close: () => void
}) {
  const refs = answer?.citations || []
  const numbers = usedNumbers(answer, pending)
  const key = refs.map((ref, i) => (numbers.has(i + 1) ? ref.id : '')).join(',')
  const used = useMemo(
    () => new Map(key.split(',').flatMap((id, i) => (id ? [[id, i + 1] as const] : []))),
    [key],
  )
  const index = new Map(db.notes.map((n) => [n.id, n]))
  return (
    <section className="references" aria-label="回答依据">
      <header>
        <Network size={17} />
        <h2>{pending ? '本轮检索' : answer?.mode === 'overview' ? '代表笔记' : '回答依据'}</h2>
        <small className="push">{used.size} 篇</small>
        <button className="icon ref-close" aria-label="收起依据" onClick={close}>
          <X />
        </button>
      </header>
      <div className="map-box">
        <EvidenceGraph db={db} used={used} open={open} />
        <div className="map-key">
          <i />
          {pending ? '已检索' : answer?.mode === 'overview' ? '示例' : '已引用'}
          <i />
          未引用
        </div>
      </div>
      {!refs.length && (
        <p>
          {!answer
            ? '提问后，在这里查看笔记原文。'
            : pending
              ? answer.mode === 'candidate'
                ? '没有匹配的笔记，仅向模型发送本次问题。'
                : '正在检索知识库…'
              : answer.mode === 'general'
                ? '本轮为模型通用回答，未引用个人笔记。'
                : '本轮没有匹配的直接依据。'}
        </p>
      )}
      {refs
        .slice()
        .sort((a, b) => Number(used.has(b.id)) - Number(used.has(a.id)))
        .map((c) => {
          const note = index.get(c.id)
          const number = used.get(c.id)
          const color = number && note ? categories[note.category].color : '#999fa5'
          const outdated = c.sha256 && c.sha256 !== note?.sha256
          return (
            <button key={c.id} className="source-item" onClick={() => open(c.id)} disabled={!note}>
              <span style={{ color }}>
                {number && <b style={{ background: color }}>{number}</b>}
                {number
                  ? note && categories[note.category].label
                  : answer?.mode === 'related'
                    ? '语义相近'
                    : '检索命中 · 未引用'}
                <ArrowUpRight className="push" size={15} />
              </span>
              <strong>{c.title}</strong>
              <p>{c.excerpt}</p>
              {outdated && (
                <small className="bad">
                  {note ? '原文已更新，以上为当时摘录' : '原笔记已移除'}
                </small>
              )}
            </button>
          )
        })}
      {!!answer?.related?.length && <h3>延伸阅读</h3>}
      {answer?.related?.map((c) => (
        <button
          key={c.id}
          className="source-item"
          disabled={!index.has(c.id)}
          onClick={() => open(c.id)}
        >
          <span>
            <Link2 size={14} />
            {c.reason}
          </span>
          <strong>{c.title}</strong>
          <p>{c.excerpt}</p>
        </button>
      ))}
    </section>
  )
}

function AnswerText({ answer, open }: { answer: Answer; open: Open }) {
  const references = (children: ReactNode) =>
    Children.map(children, (child) => (typeof child === 'string' ? link(child) : child))
  if (answer.mode === 'extract') return <div className="extract-text">{link(answer.answer)}</div>
  return (
    <Markdown
      remarkPlugins={[remarkGfm]}
      skipHtml
      components={{
        img: () => null,
        a: ({ children }) => <>{children}</>,
        p: ({ children }) => <p>{references(children)}</p>,
        li: ({ children }) => <li>{references(children)}</li>,
        td: ({ children }) => <td>{references(children)}</td>,
      }}
    >
      {answer.answer}
    </Markdown>
  )
  function link(text: string) {
    return text.split(/(\[\d+\])/g).map((part, i) => {
      const citation = /^\[(\d+)\]$/.exec(part)
      const ref = citation && answer.citations[Number(citation[1]) - 1]
      return ref ? (
        <button className="cite-link" key={i} title={ref.title} onClick={() => open(ref.id)}>
          {part}
        </button>
      ) : (
        part
      )
    })
  }
}

function CopyAnswer({ text }: { text: string }) {
  const [copied, set] = useState('')
  return (
    <button
      className="icon"
      title={copied || '复制回答'}
      aria-label={copied || '复制回答'}
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text)
          set('已复制')
        } catch {
          set('请手动复制')
        }
        setTimeout(() => set(''), 1800)
      }}
    >
      {copied === '已复制' ? <Check size={14} /> : <Copy size={14} />}
    </button>
  )
}

export function ChatPage({
  chat,
  db,
  open,
  compare,
  settings,
}: {
  chat: Chat
  db: Workspace
  open: Open
  compare: (issue: Issue) => void
  settings: () => void
}) {
  const [showRefs, show] = useState(false)
  const log = useRef<HTMLDivElement>(null)
  const pinned = useRef(true)
  const last = chat.turns.length - 1
  const answer = chat.turns[chat.active]?.result
  const references = (index: number) => {
    chat.focus(index)
    show(true)
  }
  useEffect(() => {
    pinned.current = true
  }, [chat.turns.length, chat.id])
  useEffect(() => {
    if (log.current && pinned.current) log.current.scrollTop = log.current.scrollHeight
  }, [chat.turns, chat.busy])
  const notes = new Map(db.notes.map((n) => [n.id, n]))
  const conflicts = db.issues.filter((issue) => issue.kind === 'conflict')
  return (
    <div className={'chat-page' + (showRefs ? ' show-references' : '')}>
      <section className="dialogue">
        <div
          className="chat-log"
          ref={log}
          onScroll={(e) => {
            const { scrollTop, scrollHeight, clientHeight } = e.currentTarget
            pinned.current = scrollHeight - scrollTop - clientHeight < 72
          }}
        >
          <div className="turns">
            {!chat.turns.length && (
              <div className="chat-start">
                <img src="/jarvis.svg" alt="" width="46" />
                <h2>{chat.loading ? '正在加载会话…' : '想从知识库里了解什么？'}</h2>
                {!chat.loading && (
                  <button className="btn" onClick={() => chat.write('我的知识库里有哪些知识？')}>
                    我的知识库里有哪些知识？
                    <ArrowUpRight />
                  </button>
                )}
              </div>
            )}
            {chat.turns.map(({ question, result }, i) => {
              const pending = chat.busy && last === i
              const used = usedNumbers(result, pending)
              const stale = [...result.citations, ...(result.related || [])].some(
                (c) => c.sha256 && c.sha256 !== notes.get(c.id)?.sha256,
              )
              const source =
                result.provider && result.model
                  ? [
                      names[result.provider],
                      modelName(result.provider, result.model, chat.clients),
                      result.effort && effortName(result.effort),
                    ]
                      .filter(Boolean)
                      .join(' · ')
                  : ''
              const label = pending
                ? source
                  ? source + (result.answer ? ' · 正在生成…' : ' · 正在请求模型…')
                  : '正在检索知识库…'
                : result.mode === 'general'
                  ? source + ' · 通用回答，未引用笔记'
                  : result.mode === 'model'
                    ? source
                    : result.mode === 'overview'
                      ? '本地统计 · 未调用模型'
                      : result.mode === 'related'
                        ? '本地检索 · 仅供参考'
                        : result.mode === 'empty'
                          ? '本地检索'
                          : '本地摘录'
              return (
                <article className="chat-turn" key={i} onClick={() => chat.focus(i)}>
                  <div className="question">{question}</div>
                  <div className="speaker">
                    <img alt="" width="24" src="/jarvis.svg" />
                    Jarvis<small role={pending ? 'status' : undefined}>{label}</small>
                  </div>
                  {result.warning && (
                    <div className="warn">
                      {result.warning}
                      {chat.persistent && /授权|登录|模型设置|密钥不可用/.test(result.warning) && (
                        <button className="textbtn" type="button" onClick={settings}>
                          模型与授权
                        </button>
                      )}
                    </div>
                  )}
                  {stale && <div className="warn">有引用笔记已更改或移除，当前显示历史回答。</div>}
                  <div className={'response' + (pending ? ' generating' : '')}>
                    {pending ? result.answer : <AnswerText answer={result} open={open} />}
                  </div>
                  {!pending && i === last && result.mode === 'empty' && !!conflicts.length && (
                    <div className="warn">
                      全库有 {conflicts.length} 组冲突待核对，未必与本次提问有关。{' '}
                      {conflicts.length === 1 ? (
                        <button onClick={() => compare(conflicts[0])}>对比原文</button>
                      ) : (
                        <a href="#review">查看智能整理</a>
                      )}
                    </div>
                  )}
                  <div className="turn-actions">
                    {!pending && <CopyAnswer text={result.answer} />}
                    <button
                      className="textbtn"
                      aria-pressed={chat.active === i}
                      onClick={() => references(i)}
                    >
                      <Network size={14} />
                      {result.mode === 'overview'
                        ? '代表笔记'
                        : used.size
                          ? used.size + (pending ? ' 篇匹配' : ' 篇引用')
                          : '检索结果'}
                    </button>
                    {!pending && i === last && (
                      <button className="textbtn" onClick={() => chat.write(question)}>
                        再次提问
                      </button>
                    )}
                  </div>
                </article>
              )
            })}
          </div>
        </div>
        <div className="chat-bottom">
          {chat.notice && (
            <div role="alert" className="warn">
              {chat.notice}
            </div>
          )}
          <Composer chat={chat} settings={settings} submit={() => chat.send(false)} />
          {!chat.persistent && <small>临时会话 · 仅在当前页面保留</small>}
        </div>
      </section>
      {showRefs && (
        <button className="ref-backdrop" aria-label="返回会话" onClick={() => show(false)} />
      )}
      <References
        answer={answer}
        pending={chat.busy && chat.active === last}
        db={db}
        open={open}
        close={() => show(false)}
      />
    </div>
  )
}

export function HistoryPage({ resume, chat }: { resume: (id: string) => void; chat: Chat }) {
  const [rows, list] = useState<Summary[]>()
  const [query, search] = useState('')
  const [edit, choose] = useState<{ row: Summary; remove: boolean }>()
  const [title, change] = useState('')
  const [error, fail] = useState('')
  const [busy, wait] = useState(false)
  const [retry, refresh] = useState(0)
  useEffect(() => {
    let ignore = false
    if (chat.busy) return
    api<Summary[]>('conversations')
      .then((data) => {
        if (!ignore) list(data)
      })
      .catch((e) => {
        if (!ignore) fail(err(e))
      })
    return () => {
      ignore = true
    }
  }, [retry, chat.busy])
  async function save() {
    if (!edit || busy) return
    const { row, remove } = edit
    wait(true)
    fail('')
    try {
      const path = 'conversations/' + row.id
      if (remove) {
        await api(path + '?count=' + row.count, {}, 'DELETE')
        if (row.id === chat.id) chat.reset()
      } else {
        await api(path, { title: title.trim() }, 'PATCH')
        if (row.id === chat.id) chat.rename(title.trim())
      }
      choose(undefined)
      refresh((r) => r + 1)
    } catch (e) {
      fail(err(e))
    } finally {
      wait(false)
    }
  }
  const filtered = rows?.filter((row) =>
    row.title.toLowerCase().includes(query.toLowerCase().trim()),
  )
  const close = () => {
    if (!busy) {
      choose(undefined)
      fail('')
    }
  }
  return (
    <div className="scroll">
      <div className="sheet histories">
        <div className="list-tools">
          <label>
            <Search />
            <input
              aria-label="筛选会话"
              placeholder="搜索会话标题"
              value={query}
              onChange={(e) => search(e.target.value)}
            />
          </label>
        </div>
        {!edit && error && (
          <div role="alert" className="warn">
            {error}
            <button
              onClick={() => {
                fail('')
                refresh((r) => r + 1)
              }}
            >
              重试
            </button>
          </div>
        )}
        {!error && !filtered?.length && (
          <div className="empty">
            <MessageCircle />
            {chat.busy
              ? '正在回答…'
              : !rows
                ? '正在打开会话…'
                : rows.length
                  ? '没有匹配的会话'
                  : '暂无历史会话'}
          </div>
        )}
        {filtered?.map((row) => (
          <div key={row.id} className="history-entry">
            <button onClick={() => resume(row.id)} disabled={chat.busy}>
              <MessageCircle />
              <strong>{row.title}</strong>
              <small>{row.count} 轮</small>
              <time>
                {new Date(row.updated).toLocaleString('zh-CN', {
                  dateStyle: 'short',
                  timeStyle: 'short',
                })}
              </time>
            </button>
            <button
              className="icon"
              title="重命名"
              aria-label={'重命名 ' + row.title}
              onClick={() => {
                change(row.title)
                choose({ row, remove: false })
              }}
            >
              <Pencil size={15} />
            </button>
            <button
              className="icon"
              title="删除会话"
              aria-label={'删除 ' + row.title}
              onClick={() => choose({ row, remove: true })}
            >
              <Trash2 size={15} />
            </button>
          </div>
        ))}
        {edit && (
          <Dialog title={edit.remove ? '删除会话' : '重命名会话'} close={close}>
            <form
              onSubmit={(e) => {
                e.preventDefault()
                save()
              }}
            >
              {edit.remove ? (
                <p>
                  确定删除「{edit.row.title}」的全部 {edit.row.count} 轮问答？删除后无法恢复。
                </p>
              ) : (
                <input
                  data-focus
                  aria-label="会话标题"
                  className="chat-title-input"
                  value={title}
                  maxLength={100}
                  onChange={(e) => change(e.target.value)}
                />
              )}
              {error && (
                <div role="alert" className="warn">
                  {error}
                </div>
              )}
              <footer>
                <button className="btn" type="button" onClick={close}>
                  取消
                </button>
                <button className="btn primary" disabled={busy || (!edit.remove && !title.trim())}>
                  {edit.remove ? '确认删除' : '保存'}
                </button>
              </footer>
            </form>
          </Dialog>
        )}
      </div>
    </div>
  )
}
