import { useState, useEffect, useRef, type FormEvent } from 'react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import {
  Archive,
  ArchiveRestore,
  ArrowUp,
  ArrowUpRight,
  Check,
  ChevronRight,
  Download,
  FileText,
  History,
  Link2,
  Network,
  Pencil,
  Search,
  Sparkles,
  Star,
} from 'lucide-react'
import {
  Dialog,
  agentName,
  Dot,
  api,
  active,
  request,
  err,
  date,
  label,
  categories,
  cats,
  type Cat,
  type Full,
  type Issue,
  type Note,
  type Workspace,
  type Open,
  type Result,
} from './shared'

const evidence = (n: Note) =>
  (
    ({
      'user-stated': '个人陈述',
      'user-reviewed': '已核实',
      'conversation-derived': '对话提炼',
      'source-derived': '资料提炼',
      inferred: '推断',
      'memory-derived': '历史记忆',
      'document-snapshot': '原文快照',
      'unclassified-file': '外部文件',
    }) as Record<string, string>
  )[n.evidence] || n.evidence
type Panel = { db: Workspace; close: () => void; open: Open }
type After = (message: string, id?: string) => void
type Matches = {
  exact: string[]
  related: { id: string; title: string; excerpt: string }[]
  warning: string
}
export function Lookup({ db, close, open, ask }: Panel & { ask: (draft: string) => void }) {
  const [q, type] = useState('')
  const [matches, found] = useState<Matches & { key: string }>()
  const current = matches?.key === q.trim() ? matches : undefined
  const related = current?.related || []
  const [error, fail] = useState('')
  const req = useRef(0)
  const index = new Map(db.notes.map((n) => [n.id, n]))
  const hits = q.trim()
    ? (current?.exact || []).map((id) => index.get(id)).filter((n): n is Note => !!n)
    : db.notes.filter(active).slice(0, 6)
  useEffect(() => {
    const token = ++req.current
    fail('')
    if (!q.trim()) return
    const timeout = setTimeout(
      () => {
        api<Matches>('find', { query: q.trim() })
          .then((matches) => {
            if (req.current === token) found({ ...matches, key: q.trim() })
          })
          .catch((e) => {
            if (req.current === token) fail(err(e))
          })
      },
      db.semantic ? 260 : 120,
    )
    return () => clearTimeout(timeout)
  }, [q, db])
  return (
    <Dialog title="搜索知识库" close={close} classes="lookup">
      <form
        className="query"
        onSubmit={(e) => {
          e.preventDefault()
          if (hits[0]) open(hits[0].id)
          else if (related[0]) open(related[0].id)
        }}
      >
        <Search />
        <input
          data-focus
          placeholder="输入标题、正文或 #标签"
          maxLength={500}
          value={q}
          onChange={(e) => type(e.target.value)}
        />
        <button
          className="icon action"
          aria-label="打开第一项"
          disabled={!hits.length && !related.length}
        >
          <ArrowUp />
        </button>
      </form>
      <div className="lookup-body">
        {error && <p className="bad">{error}</p>}
        {db.semanticWarning && <p className="warn">{db.semanticWarning}，仅使用关键词。</p>}
        {current?.warning && <p className="warn">{current.warning}</p>}
        <small role="status">
          {q.trim()
            ? current
              ? '关键词匹配 · ' + hits.length
              : error
                ? ''
                : '正在检索本地笔记…'
            : db.semantic
              ? '近期笔记 · 可用自然语言搜索'
              : '近期笔记'}
        </small>
        {hits.map((n) => (
          <button key={n.id} className="result" onClick={() => open(n.id)}>
            <Dot id={n.category} />
            <strong>{n.title}</strong>
            <small>{label(n)}</small>
          </button>
        ))}
        {!!related.length && (
          <div className="semantic-list">
            <small>语义相近 · {related.length}</small>
            {related.map(({ id, title, excerpt }) => (
              <button key={id} className="reference" onClick={() => open(id)}>
                <Sparkles />
                <div>
                  {title}
                  <small>{excerpt}</small>
                </div>
                <ArrowUpRight />
              </button>
            ))}
          </div>
        )}
        {current && !hits.length && !related.length && (
          <p>没有找到匹配的内容，试试更短的关键词或 #标签。</p>
        )}
      </div>
      <footer>
        <button className="textbtn" onClick={() => ask(q)}>
          <Sparkles />
          问问 Jarvis
        </button>
      </footer>
    </Dialog>
  )
}

type Draft = { body: string; tags: string[]; excerpts: string[]; warning: string; mode: string }
type EditorProps = {
  newFact?: boolean
  notes: Note[]
  note?: Full
  source?: Full
  category?: Cat
  close: () => void
  after: After
}

export function Editor(props: EditorProps) {
  const { source, close } = props
  const [draft, prepare] = useState<Draft>()
  useEffect(() => {
    if (!source) return
    let ignore = false
    api<Draft>('notes/' + source.id + '/propose', { expected: source.sha256 })
      .then((result) => {
        if (!ignore) prepare(result)
      })
      .catch((error) => {
        if (!ignore)
          prepare({ body: '', tags: source.tags, mode: 'extract', excerpts: [], warning: err(error) })
      })
    return () => {
      ignore = true
    }
  }, [source])
  if (source && !draft)
    return (
      <Dialog title="提炼笔记" close={close}>
        <p role="status">正在从原文中整理要点和适用条件…</p>
      </Dialog>
    )
  return <EditorForm {...props} draft={draft} />
}

function EditorForm({
  newFact,
  notes,
  note,
  source,
  category,
  close,
  after,
  draft,
}: EditorProps & { draft?: Draft }) {
  const base = note || source
  const initial = note?.body ?? draft?.body ?? ''
  const initialTags = (draft?.tags || base?.tags || []).join(', ')
  const [title, name] = useState(base?.title || ''),
    [body, write] = useState(initial)
  const [tags, tag] = useState(initialTags)
  const initialCat = base ? (base.automatic ? '' : base.category) : category || ''
  const [cat, pick] = useState(initialCat)
  const [scope, limit] = useState(note?.scope || 'global')
  const initialKind = newFact || note?.fact_key ? 'fact' : 'note'
  const [kind, remember] = useState<string>(initialKind)
  const fact = kind === 'fact'
  const [error, fail] = useState(''),
    [saving, wait] = useState(false)
  const [discard, warn] = useState(false)
  const area = useRef<HTMLTextAreaElement>(null)
  const [baseline] = useState(() => notes.filter((n) => n.fact_key))
  const old =
    !note && fact
      ? baseline.find((n) => active(n) && n.fact_key === title.trim() && n.scope === scope.trim())
      : null
  const changed =
    scope !== (note?.scope || 'global') ||
    cat !== initialCat ||
    kind !== initialKind ||
    body !== initial ||
    title !== (base?.title || '') ||
    tags !== initialTags
  useEffect(() => {
    if (!changed) return
    function remind(e: BeforeUnloadEvent) {
      e.preventDefault()
      e.returnValue = true
    }
    window.addEventListener('beforeunload', remind)
    return () => window.removeEventListener('beforeunload', remind)
  }, [changed])
  function cancel() {
    if (saving) return
    if (changed) warn(true)
    else close()
  }
  function insert(id: string) {
    const target = notes.find((n) => n.id === id)
    if (!area.current || !target) return
    const start = area.current.selectionStart,
      end = area.current.selectionEnd
    const link = '[[' + target.path.split('/').pop()!.replace(/\.md$/, '') + '|' + target.title + ']]'
    write(body.slice(0, start) + link + body.slice(end))
    requestAnimationFrame(() => {
      area.current?.focus()
      area.current?.setSelectionRange(start + link.length, start + link.length)
    })
  }
  async function save(e?: FormEvent) {
    e?.preventDefault()
    if (saving || !title.trim() || !body.trim()) return
    wait(true)
    fail('')
    try {
      const entry = {
        title,
        body,
        tags: tags
          .split(/[,，]/)
          .map((s) => s.trim())
          .filter(Boolean),
      }
      if (note) {
        await api(
          'notes/' + note.id,
          { ...entry, expected: note.sha256, category: cat || null },
          'PATCH',
        )
        after('笔记已更新', note.id)
      } else {
        const { action, note: created } = await api<Result>('notes', {
          ...entry,
          scope,
          category_id: cat || null,
          fact,
          personal: kind === 'preference' || kind === 'profile' ? kind : undefined,
          source_ref: source?.id,
          expected: source?.sha256 || old?.sha256,
        })
        if (action === 'duplicate') after('已有相同笔记，已复用')
        else after(action === 'corrected' ? '已更正，旧值保留在历史版本' : '笔记已保存', created.id)
      }
    } catch (e) {
      fail(err(e))
    } finally {
      wait(false)
    }
  }
  return (
    <Dialog title={note ? '编辑笔记' : source ? '提炼笔记' : '新建笔记'} close={cancel} classes="editor">
      <form
        onSubmit={save}
        onKeyDown={(e) => {
          if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') save(e)
        }}
      >
        <fieldset disabled={saving}>
          {!base && (
            <div className="switch">
              {Object.entries({
                note: '笔记',
                fact: '个人事实',
                preference: '习惯偏好',
                profile: '个人背景',
              }).map(([id, label]) => (
                <button
                  key={id}
                  type="button"
                  aria-pressed={kind === id}
                  className={kind === id ? 'on' : ''}
                  onClick={() => remember(id)}
                >
                  {label}
                </button>
              ))}
            </div>
          )}
          {(kind === 'preference' || kind === 'profile') && (
            <p>保存后会显示在「个人画像」中。只记录你明确确认的内容。</p>
          )}
          {fact && !note && <p>同一范围内只保留一个当前值。再次记录同名事实会自动修正并保留历史。</p>}
          {source && draft && (
            <>
              <details className="draft">
                <summary>
                  {draft.mode === 'model' ? '本机模型提炼' : '离线提炼'} · 引用 {draft.excerpts.length}{' '}
                  句　核对原文
                </summary>
                <small>保存后将关联到「{source.title}」。</small>
                <pre className="plain">{source.body}</pre>
              </details>
              {draft.warning && <p className="warn">{draft.warning}</p>}
            </>
          )}
          <input
            className="title"
            required
            data-focus
            aria-label="标题"
            placeholder={fact ? '事实名称，例如「默认编辑器」' : '笔记标题'}
            value={title}
            readOnly={!!note?.fact_key}
            maxLength={180}
            onChange={(e) => name(e.target.value)}
          />
          <div className="meta-form">
            {!old && (
              <select value={cat} aria-label="分类" onChange={(e) => pick(e.target.value)}>
                <option value="">自动分类</option>
                {cats.map((c) => (
                  <option key={c} value={c}>
                    {categories[c].label}
                  </option>
                ))}
              </select>
            )}
            {!note && (
              <label>
                范围
                <input
                  value={scope}
                  onChange={(e) => limit(e.target.value)}
                  required
                  maxLength={120}
                  aria-label="适用范围"
                />
              </label>
            )}
            {!old && (
              <input
                value={tags}
                onChange={(e) => tag(e.target.value)}
                placeholder="标签，用逗号分隔"
                aria-label="标签"
              />
            )}
          </div>
          {old && <p className="warn">将更新同名事实，沿用其标签和分类。当前值为「{old.excerpt}」</p>}
          <textarea
            ref={area}
            required
            maxLength={1000000}
            placeholder={fact ? '输入当前值…' : '写下你的想法，支持 Markdown 与 [[笔记链接]]…'}
            aria-label="正文"
            value={body}
            onChange={(e) => write(e.target.value)}
          />
          {error && (
            <div className="warn" role="alert">
              {error}
            </div>
          )}
          <footer>
            {discard ? (
              <>
                <strong>放弃未保存的修改？</strong>
                <button className="btn push" type="button" onClick={() => warn(false)}>
                  继续编辑
                </button>
                <button type="button" className="btn" onClick={close}>
                  放弃
                </button>
              </>
            ) : (
              <>
                <label className="insert">
                  <Link2 />
                  插入链接
                  <select aria-label="插入链接" value="" onChange={(e) => insert(e.target.value)}>
                    <option disabled value="">
                      选择笔记
                    </option>
                    {notes
                      .filter((n) => active(n) && n.id !== note?.id)
                      .map((n) => (
                        <option key={n.id} value={n.id}>
                          {n.title}
                        </option>
                      ))}
                  </select>
                </label>
                <small>{body.length} 字</small>
                <button type="button" className="btn push" onClick={cancel}>
                  取消
                </button>
                <button className="btn primary" disabled={saving || !body.trim() || !title.trim()}>
                  {saving ? '保存中…' : old ? '确认更正' : '保存笔记'}
                </button>
              </>
            )}
          </footer>
        </fieldset>
      </form>
    </Dialog>
  )
}

export function Body({ note, db, open }: { note: Full; db: Workspace; open: Open }) {
  if (note.type === 'source' || note.body.length > 80000) return <pre className="plain">{note.body}</pre>
  const normalize = (s: string) => s.normalize().trim().toLowerCase()
  const targets = new Map<string, Note | null>()
  for (const n of db.notes.filter(active)) {
    const parts = n.path.replace(/\.md$/i, '').split('/')
    const paths = parts.map((_, i) => parts.slice(i).join('/'))
    for (const name of [n.title, n.id, n.permalink, ...(n.aliases || []), ...paths]) {
      if (!name) continue
      const key = normalize(name)
      targets.set(key, targets.has(key) && targets.get(key)?.id !== n.id ? null : n)
    }
  }
  const body = note.body.replace(
    /^```[\s\S]*?^```.*$|^~~~[\s\S]*?^~~~.*$|`+[^`\n]*`+|(?<!\\)\[\[([^\[\]\n]{1,500})\]\]/gm,
    (raw, link?: string) => {
      if (!link) return raw
      const [target, title] = link.replace('\\|', '|').split('|')
      const key = normalize(target.split('#')[0])
        .replace(/^\.\//, '')
        .replace(/^\/+/, '')
        .replace(/\.md$/, '')
      const match = targets.get(key)
      if (!match) return raw
      return '[' + (title || match.title).replace(/[\[\]]/g, '') + '](#note-' + match.id + ')'
    },
  )
  return (
    <Markdown
      remarkPlugins={[remarkGfm]}
      skipHtml
      components={{
        img: ({ alt }) => <span>{alt ? '[图片 · ' + alt + ']' : '[图片]'}</span>,
        a: ({ href, children }) =>
          href?.startsWith('#note-') ? (
            <button className="inline" onClick={() => open(href.slice(6))}>
              {children}
            </button>
          ) : href && /^https?:\/\//.test(href) ? (
            <a href={href} target="_blank" rel="noopener noreferrer">
              {children}
            </a>
          ) : (
            <span>{children}</span>
          ),
      }}
    >
      {body}
    </Markdown>
  )
}

export function Reader({
  graph,
  id,
  db,
  open,
  close,
  after,
  edit,
  derive,
}: Panel & {
  graph: Open
  id: string
  after: After
  edit: (n: Full) => void
  derive: (n: Full) => void
}) {
  const [note, set] = useState<Full>()
  const [message, fail] = useState('')
  const [history, versions] = useState<Full[]>()
  const [pending, wait] = useState(false)
  const [restore, choose] = useState<string>()
  const endpoint = 'notes/' + id
  useEffect(() => {
    api<Full>(endpoint)
      .then(set)
      .catch((e) => fail(err(e)))
  }, [endpoint])
  const source = note?.type === 'source',
    archived = note?.status === 'archived'
  const related = db.edges.filter((e) => e.source === id || e.target === id)
  const index = new Map(db.notes.map((n) => [n.id, n]))
  const references = (note?.sources || []).flatMap((ref) => {
    const match = /^note:([a-z0-9-]+)@([a-f0-9]{64})$/.exec(ref)
    return match ? [{ id: match[1], version: match[2] }] : []
  })
  const stale = note && index.has(id) && index.get(id)?.sha256 !== note.sha256
  async function act(fn: () => Promise<void>) {
    if (pending) return
    wait(true)
    fail('')
    try {
      await fn()
    } catch (e) {
      fail(err(e))
    } finally {
      wait(false)
    }
  }
  function patch(data: unknown, message: string) {
    act(async () => {
      await api(endpoint, { expected: note!.sha256, ...(data as object) }, 'PATCH')
      after(message)
    })
  }
  function download() {
    act(async () => {
      const response = await request(endpoint + '/original')
      const href = URL.createObjectURL(await response.blob())
      const a = document.createElement('a')
      a.href = href
      a.download = note!.filename || note!.sources[0].split('/').pop() || 'original'
      a.click()
      setTimeout(() => URL.revokeObjectURL(href), 5000)
    })
  }
  return (
    <Dialog
      title={history ? '版本历史' : source ? '来源资料' : '笔记详情'}
      close={close}
      classes="reader"
    >
      {message && <div className="warn">{message}</div>}
      {stale && (
        <div className="warn">
          笔记已在其他地方更新。
          <button
            onClick={() =>
              act(async () => {
                set(await api<Full>(endpoint))
                versions(undefined)
                fail('')
              })
            }
          >
            重新加载
          </button>
        </div>
      )}
      {!note && !message && <p>正在加载…</p>}
      {note && (
        <>
          <section className="read-scroll">
            <div className="meta">
              <Dot id={note.category} />
              {label(note)}{' '}
              {note.agent && (
                <span>
                  {agentName(note.agent)} ·{' '}
                  {note.reviewed_at
                    ? '已核实'
                    : note.capture_mode === 'suggested'
                      ? '助手建议'
                      : '主动记录'}
                </span>
              )}{' '}
              <time>{date(note.modified)}</time>
              {note.last_editor === 'jarvis' && <span>已在 Jarvis 编辑</span>}
              {note.as_of && <span>资料截至 {note.as_of}</span>}
            </div>
            <h1>{note.title}</h1>
            {note.agent && note.status === 'needs-review' && (
              <div className="warn">
                助手提炼的候选内容，确认后才会进入问答
                {['preference', 'profile'].includes(note.type) ? '和个人画像' : ''}
                。可先编辑，或归档不需要的建议。
              </div>
            )}
            {history ? (
              <>
                {history.length === 0 && <p>还没有历史版本。</p>}
                {history.map((n) => (
                  <details key={n.id}>
                    <summary>
                      {date(n.recorded_at || n.modified)} · {n.title}
                    </summary>
                    <pre className="plain">{n.body}</pre>
                    {!db.readOnly && (
                      <button
                        className="btn"
                        disabled={pending}
                        onClick={() =>
                          restore === n.id
                            ? act(async () => {
                                await api(endpoint + '/restore', {
                                  expected: note.sha256,
                                  revision_id: n.id,
                                })
                                after('已恢复，替换前的内容也已保留')
                              })
                            : choose(n.id)
                        }
                      >
                        {restore === n.id ? '确认恢复此版本' : '恢复此版本'}
                      </button>
                    )}
                  </details>
                ))}
              </>
            ) : (
              <>
                <div className="tags">
                  {note.tags.map((t) => (
                    <span key={t}>#{t}</span>
                  ))}
                </div>
                {note.summary && <blockquote>{note.summary}</blockquote>}
                <article>
                  <Body note={note} db={db} open={open} />
                </article>
                {!!references.length && (
                  <details open>
                    <summary>核对原文 · {references.length}</summary>
                    {references.map(({ id, version }) => {
                      const original = index.get(id)
                      return (
                        <button
                          key={id}
                          className="result"
                          disabled={!original}
                          onClick={() => open(id)}
                        >
                          <FileText />
                          <strong>{original?.title || id}</strong>
                          <small>
                            {!original
                              ? '原文不可用'
                              : original.sha256 === version
                                ? '引用版本一致'
                                : '原文已变化，请复核'}
                          </small>
                          <ArrowUpRight />
                        </button>
                      )
                    })}
                  </details>
                )}
                {note.source_ref && (
                  <button className="textbtn" onClick={() => open(note.source_ref!)}>
                    <FileText />
                    打开来源资料
                  </button>
                )}
                <details>
                  <summary>文件与来源</summary>
                  <p>
                    {note.path}
                    <br />
                    {note.scope === 'global' ? '全局' : note.scope} · {evidence(note)}
                    <br />
                    {note.sources.join(' · ')}
                  </p>
                </details>
                {!!related.length && (
                  <details open>
                    <summary>关联笔记 · {related.length}</summary>
                    {related.map(({ source, target, label }, i) => {
                      const n = index.get(source === id ? target : source)!
                      return (
                        <button key={i} className="result" onClick={() => open(n.id)}>
                          <Dot id={n.category} />
                          <strong>{n.title}</strong>
                          <small>
                            {source === id ? '→' : '←'} {label}
                          </small>
                          <ChevronRight />
                        </button>
                      )
                    })}
                  </details>
                )}
              </>
            )}
          </section>
          <footer>
            {history ? (
              <button className="btn" onClick={() => versions(undefined)}>
                返回笔记
              </button>
            ) : (
              <>
                {!db.readOnly && !archived && (
                  <button
                    className="icon"
                    title={note.starred ? '取消收藏' : '收藏'}
                    onClick={() =>
                      patch({ starred: !note.starred }, note.starred ? '已取消收藏' : '已收藏')
                    }
                  >
                    <Star fill={note.starred ? '#f5b44b' : 'none'} />
                  </button>
                )}
                {active(note) && (
                  <button className="icon" title="查看局部图谱" onClick={() => graph(note.id)}>
                    <Network />
                  </button>
                )}
                <button
                  className="icon"
                  title="历史版本"
                  onClick={() => act(async () => versions(await api<Full[]>(endpoint + '/history')))}
                >
                  <History />
                </button>
                {!db.readOnly && (
                  <button
                    className="icon"
                    title={archived ? '恢复归档' : '归档'}
                    onClick={() =>
                      patch(
                        { status: archived ? 'active' : 'archived' },
                        archived ? '已从归档恢复' : '已归档，可随时恢复',
                      )
                    }
                  >
                    {archived ? <ArchiveRestore /> : <Archive />}
                  </button>
                )}
                <span className="push" />
                {note.attachment && (
                  <button className="btn" onClick={download}>
                    <Download />
                    原件
                  </button>
                )}
                {!db.readOnly && !archived && (
                  <>
                    {note.status === 'needs-review' && (
                      <button
                        className="btn"
                        disabled={!!stale || pending}
                        onClick={() => patch({ status: 'active' }, '笔记已确认')}
                      >
                        <Check />
                        确认笔记
                      </button>
                    )}
                    <button
                      className="btn primary"
                      disabled={!!stale || pending}
                      onClick={() => (source ? derive(note) : edit(note))}
                    >
                      {source ? (
                        <>
                          <Sparkles />
                          提炼笔记
                        </>
                      ) : (
                        <>
                          <Pencil />
                          编辑
                        </>
                      )}
                    </button>
                  </>
                )}
              </>
            )}
          </footer>
        </>
      )}
    </Dialog>
  )
}

export function Compare({ db, issue, after, close, open }: Panel & { issue: Issue; after: After }) {
  const [items, load] = useState<Full[]>()
  const [versions] = useState(() =>
    [issue.left, issue.right].map((id) => db.notes.find((n) => n.id === id)?.sha256),
  )
  const stale =
    !db.issues.some(
      (p) =>
        p.left === issue.left &&
        p.right === issue.right &&
        p.reason === issue.reason &&
        p.left_quote === issue.left_quote &&
        p.right_quote === issue.right_quote,
    ) ||
    items?.some(
      (n, i) =>
        n.sha256 !== versions[i] ||
        db.notes.find((latest) => latest.id === n.id)?.sha256 !== versions[i],
    )
  const [error, fail] = useState('')
  const [pending, wait] = useState(false)
  useEffect(() => {
    Promise.all([issue.left, issue.right].map((id) => api<Full>('notes/' + id)))
      .then(load)
      .catch((e) => fail(err(e)))
  }, [issue])
  async function decide(keep: string) {
    if (!items || pending || stale) return
    wait(true)
    try {
      await api('resolve', {
        left: issue.left,
        right: issue.right,
        keep,
        expected_left: items[0].sha256,
        expected_right: items[1].sha256,
      })
      after(keep === 'both' ? '已保留两条，内容变化后会再次核对' : '已归档另一条笔记，支持恢复')
    } catch (e) {
      fail(err(e))
    } finally {
      wait(false)
    }
  }
  if (stale)
    return (
      <Dialog title="核对笔记" close={close}>
        <p role="alert">笔记或核对建议已变更，请重新打开最新版本。</p>
        <footer>
          <button className="btn" onClick={() => after('已刷新核对建议')}>
            返回并刷新
          </button>
        </footer>
      </Dialog>
    )
  return (
    <Dialog title="核对笔记" classes="compare" close={close}>
      <p>
        {issue.reason}。{db.readOnly ? '只读模式下可查看两份原文。' : '只保留一条时，另一条会被归档。'}
      </p>
      {error && <div className="warn">{error}</div>}
      <div className="columns">
        {items?.map((n, i) => (
          <div key={n.id}>
            <button className="textbtn" onClick={() => open(n.id)}>
              {n.title}
              <ArrowUpRight />
            </button>
            <small>
              {date(n.modified)} · {evidence(n)} · {n.scope === 'global' ? '全局' : n.scope}
            </small>
            <small>{n.sources.join(' · ')}</small>
            {issue.left_quote && <div className="warn">{i ? issue.right_quote : issue.left_quote}</div>}
            <pre className="plain">{n.body}</pre>
            {!db.readOnly && (
              <button
                className="btn"
                disabled={pending || !active(n)}
                onClick={() => decide(i ? 'right' : 'left')}
              >
                只保留这条
              </button>
            )}
          </div>
        ))}
      </div>
      <footer>
        {!db.readOnly && (
          <button className="btn" disabled={pending || !items} onClick={() => decide('both')}>
            两条都保留
          </button>
        )}
      </footer>
    </Dialog>
  )
}
