import { useState, useEffect, useRef, type FormEvent } from 'react'
import { SourceImage } from './SourceImage'
import { MaterialLinks } from './MaterialLinks'
import { CodeBlock } from './CodeBlock'
import { staticLanguage } from './answerMarkup'
import { Evidence } from './Passages'
import Markdown from './Markdown'
import {
  Archive,
  ArchiveRestore,
  ArrowUpRight,
  Check,
  ChevronRight,
  Download,
  FileText,
  History,
  Link2,
  Network,
  Pencil,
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
  type InspectionPair,
  type Issue,
  type Note,
  type Workspace,
  type Open,
  type Anchor,
  type Result,
} from './shared'

const evidence = (n: Pick<Note, 'evidence'>) =>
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
          prepare({
            body: '',
            tags: source.tags,
            mode: 'extract',
            excerpts: [],
            warning: err(error),
          })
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
    const link =
      '[[' + target.path.split('/').pop()!.replace(/\.md$/, '') + '|' + target.title + ']]'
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
    <Dialog
      title={note ? '编辑笔记' : source ? '提炼笔记' : '新建笔记'}
      close={cancel}
      classes="editor"
    >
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
          {fact && !note && (
            <p>同一范围内只保留一个当前值。再次记录同名事实会自动修正并保留历史。</p>
          )}
          {source && draft && (
            <>
              <details className="draft">
                <summary>
                  {draft.mode === 'model' ? '本机模型提炼' : '离线提炼'} · 引用{' '}
                  {draft.excerpts.length} 句　核对原文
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
          {old && (
            <p className="warn">将更新同名事实，沿用其标签和分类。当前值为「{old.excerpt}」</p>
          )}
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

function sourcePreview(note?: Full) {
  if (note?.type === 'source' && note.filename && !note.recognition)
    return staticLanguage(note.filename, note.body.length)
}

export function Body({ note, db, open }: { note: Full; db: Workspace; open: Open }) {
  const language = sourcePreview(note)
  if (language) return <CodeBlock key={note.sha256} code={note.body} language={language} />
  if (note.type === 'source' || note.body.length > 80000)
    return <pre className="plain">{note.body}</pre>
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

const organizationActions = {
  summary: '知识小结',
  guide: '知识导航',
  merge: '归并笔记',
  classify: '分类调整',
  revise: '正文修订',
}
const organizationModes = { incremental: '增量整理', initialize: '初始化建库', rebuild: '全量重构' }

type SourceVersion = Pick<
  Full,
  'sha256' | 'title' | 'body' | 'evidence' | 'type' | 'as_of' | 'sources'
>
type SourceComparison = { previous: SourceVersion | null; current: SourceVersion }

function Changes({ previous, current }: SourceComparison) {
  if (!previous)
    return (
      <>
        <small>没有可验证的旧版。请将最新原文与整理结论逐条对照。</small>
        <pre className="plain">{current.body}</pre>
      </>
    )
  const before = Array.from(previous.body)
  const after = Array.from(current.body)
  let start = 0,
    end = 0
  const shorter = Math.min(before.length, after.length)
  while (start < shorter && before[start] === after[start]) start++
  while (end < shorter - start && before.at(-1 - end) === after.at(-1 - end)) end++
  const same = current.body === previous.body
  return (
    <>
      <small>
        {same
          ? '正文一致，其他信息有变化。请核对标题、时点与来源。'
          : '高亮从第一处到最后一处变化，前后相同的长段已省略。'}
      </small>
      {[previous, current].map((n, i) => {
        const text = i ? after : before
        const stop = text.length - end
        return (
          <div key={n.sha256} className={'source-change ' + (i ? 'latest' : '')}>
            <strong>
              {i ? '现在' : '引用时'} · {n.title}
            </strong>
            <small>
              {evidence(n)} {n.as_of && ' · ' + n.as_of} · {n.sha256.slice(0, 8)}
            </small>
            {JSON.stringify(current.sources) !== JSON.stringify(previous.sources) && (
              <small>来源 · {n.sources.join(' / ') || '未提供'}</small>
            )}
            {!same && (
              <pre className="plain">
                {start > 50 && '…'}
                {text.slice(Math.max(0, start - 50), start).join('')}
                <mark>
                  {text.slice(start, stop).join('') || (i ? '（已删去）' : '（原无此段）')}
                </mark>
                {text.slice(stop, stop + 50).join('')}
                {end > 50 && '…'}
              </pre>
            )}
          </div>
        )
      })}
      <details open={same}>
        <summary>最新原文全文</summary>
        <pre className="plain">{current.body}</pre>
      </details>
    </>
  )
}

export function Reader({
  anchor,
  graph,
  id,
  db,
  open,
  close,
  after,
  edit,
  derive,
  askSource,
}: Panel & {
  askSource?: (source: Full) => void
  anchor?: Anchor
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
  const [confirmation, confirmProposal] = useState<string>()
  const [original, loadOriginal] = useState<Full>()
  const [compared, loadCompared] = useState<Record<string, SourceComparison>>({})
  const [sourceError, report] = useState('')
  const endpoint = 'notes/' + id
  useEffect(() => {
    api<Full>(endpoint)
      .then(set)
      .catch((e) => fail(err(e)))
  }, [endpoint])
  const source = note?.type === 'source',
    archived = note?.status === 'archived'
  const preview = sourcePreview(note)
  const related = db.edges.filter((e) => e.source === id || e.target === id)
  const index = new Map(db.notes.map((n) => [n.id, n]))
  const references = (note?.sources || []).flatMap((ref) => {
    const match = /^note:([a-z0-9-]+)@([a-f0-9]{64})$/.exec(ref)
    return match ? [{ id: match[1], version: match[2] }] : []
  })
  const stale = note && index.has(id) && index.get(id)?.sha256 !== note.sha256
  const proposal = note?.status === 'needs-review' ? note.organize_action : undefined
  const inPlace = proposal === 'classify' || proposal === 'revise'
  const target = inPlace && references.length === 1 ? index.get(references[0].id) : undefined
  const originalId = proposal === 'revise' ? target?.id : undefined
  const nextCategory = note?.organize_category && categories[note.organize_category]?.label
  const applied = note?.reviewed_at && ['classify', 'revise'].includes(note.organize_action || '')
  useEffect(() => {
    if (!originalId) return
    let ignore = false
    report('')
    loadOriginal(undefined)
    api<Full>('notes/' + originalId)
      .then((n) => !ignore && loadOriginal(n))
      .catch((e) => !ignore && report(err(e)))
    return () => {
      ignore = true
    }
  }, [originalId, note?.sha256])
  const outdated =
    !references.length ||
    references.some((r) => index.get(r.id)?.sha256 !== r.version) ||
    (inPlace && !target) ||
    (proposal === 'classify' && !nextCategory) ||
    (proposal === 'revise' && original && original.sha256 !== references[0].version)
  const blocked = !!(stale || pending || outdated || (proposal === 'revise' && !original))
  function applyProposal(draft: Full) {
    act(async () => {
      const updated = await api<Full>(endpoint + '/apply-organization', { expected: draft.sha256 })
      if (updated.id === id) set(updated)
      after(inPlace ? '原笔记已更新，旧版本已保留' : '已确认，原笔记保持不变', updated.id)
    })
  }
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
      title={history ? '版本历史' : proposal ? '整理建议' : source ? '来源资料' : '笔记详情'}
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
                  {note.filed
                    ? '已收纳'
                    : note.reviewed_at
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
            {anchor && !history && <Evidence note={note} anchor={anchor} />}
            {note.web_url && /^https?:\/\/[^/\s]+/i.test(note.web_url) && (
              <div className="ip-source">
                来源网页{' '}
                <a href={note.web_url} target="_blank" rel="noopener noreferrer">
                  {note.web_url} <ArrowUpRight size={14} />
                </a>
              </div>
            )}
            {note.recognition && (
              <div className="ip-source">
                {
                  {
                    image: '已选择仅保留原图 · 可随时补写图注或识别文字',
                    caption: '手写图注 · 请对照原图核实',
                    voice: '本机语音转写 · 时间为近似位置，请核对录音',
                    ocr: '本机 OCR · 请对照原图核实',
                    'pdf-ocr': 'PDF 含本机 OCR 文字 · 请核对扫描页',
                    pdf: 'PDF · 保留原始页码',
                    html: '离线网页正文 · 保留 HTML 原件',
                  }[note.recognition]
                }
              </div>
            )}
            {source && !history && !archived && note.attachment && note.filename && (
              <>
                {/\.(png|jpe?g|webp|gif|tiff?)$/i.test(note.filename) && (
                  <SourceImage
                    key={note.sha256}
                    note={note}
                    ocr={db.media.ocr}
                    editable={!db.readOnly && !pending && !stale}
                    saved={(result) => {
                      set(result.note)
                      after(result.warning || '已保存图片资料并保留原件', id)
                    }}
                  />
                )}
                <button
                  className="textbtn"
                  disabled={pending || stale || !askSource}
                  onClick={() => askSource?.(note)}
                >
                  <Sparkles size={15} />
                  用这份资料提问
                  <ArrowUpRight size={14} />
                </button>
              </>
            )}
            {note.duplicate_of && (
              <button className="textbtn" onClick={() => open(note.duplicate_of!)}>
                已折叠的副本 · 查看保留项 <ArrowUpRight />
              </button>
            )}
            {note.organized && <small>治理中心已按建议调整展示分类，文件仍保留在原处。</small>}
            {note.redundant ? (
              <p>与手工分类或原文完全一致。建议已收纳，原笔记保持不变。</p>
            ) : (
              note.filed && <p>治理中心已收纳此参考。未经核实，不参与个人记忆与问答。</p>
            )}
            {!!note.extracts?.length && !history && (
              <details className="organization-card" open={!preview}>
                <summary>本机提取 · {note.extracts.length} 条原句</summary>
                <ul>
                  {note.extracts.map((text, i) => (
                    <li key={i}>{text}</li>
                  ))}
                </ul>
                <small>仅作资料索引。核对并提炼后才会成为正式笔记。</small>
              </details>
            )}
            {note.agent && note.status === 'needs-review' && !proposal && (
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
                {proposal && (
                  <div className="organization-card">
                    <strong>
                      {note.organize_mode && organizationModes[note.organize_mode] + ' · '}
                      {organizationActions[proposal]} ·{' '}
                      {note.scope === 'global' ? '全局' : note.scope}
                    </strong>
                    <small>
                      {note.organize_from ? date(note.organize_from) + ' 至 ' : '全部时段，截至 '}
                      {date(note.organize_until || '')}（北京时间）
                    </small>
                    {outdated ? (
                      <p role="alert" className="bad">
                        原文已变化或资料不完整，请让助手重新整理后再审核。
                      </p>
                    ) : proposal === 'classify' && target ? (
                      <p>
                        将《{target.title}》从「{categories[target.category].label}」调整为「
                        {nextCategory}」。 正文保持不变。下方是调整理由。
                      </p>
                    ) : proposal === 'revise' ? (
                      <p>将替换《{target?.title}》的完整正文，原文可在版本历史中恢复。</p>
                    ) : (
                      <p>确认后新增一篇{organizationActions[proposal]}，保留所有原笔记。</p>
                    )}
                  </div>
                )}
                <div className="tags">
                  {note.tags.map((t) => (
                    <span key={t}>#{t}</span>
                  ))}
                </div>
                <MaterialLinks
                  db={db}
                  note={note}
                  open={open}
                  act={act}
                  blocked={!!stale || pending}
                  changed={(value, message) => {
                    if (value.id === id) set(value)
                    after(message, id)
                  }}
                />
                {note.summary && !preview && <blockquote>{note.summary}</blockquote>}
                {proposal === 'revise' ? (
                  <div className="columns revision-preview">
                    <div>
                      <strong>当前正文</strong>
                      <pre className="plain">
                        {original?.body ??
                          (sourceError || (target ? '正在加载原文…' : '原文不可用'))}
                      </pre>
                    </div>
                    <div>
                      <strong>替换后的完整正文</strong>
                      <pre className="plain">{note.body}</pre>
                    </div>
                  </div>
                ) : (
                  <article>
                    <Body note={note} db={db} open={open} />
                  </article>
                )}
                {note.reference_check?.blocked ? (
                  <p className="warn">
                    部分原文已暂停、过期、冲突或缺失。此篇也已暂停用于问答，原文恢复可用后会重新检查。
                  </p>
                ) : (
                  !!note.reference_check?.changed.length && (
                    <div className="organization-card">
                      <strong>引用有变化 · 已暂停用于问答</strong>
                      <p>
                        请对照下方最新原文。若当前结论仍然准确，可更新引用并恢复检查。旧引用保留在版本历史中。
                      </p>
                      {note.reference_check.changed.map((uid) => {
                        const source = index.get(uid)
                        const current = compared[uid]
                        if (!source) return null
                        return current?.current.sha256 === source.sha256 ? (
                          <details key={uid} open>
                            <summary>{source.title} · 版本对照</summary>
                            <Changes {...current} />
                          </details>
                        ) : (
                          <button
                            key={uid}
                            disabled={pending}
                            className="textbtn"
                            onClick={() =>
                              act(async () => {
                                const latest = await api<SourceComparison>(
                                  endpoint + '/references/' + uid,
                                )
                                if (latest.current.sha256 !== source.sha256)
                                  throw Error('原文又有变化，请刷新后重试。')
                                loadCompared((others) => ({ ...others, [uid]: latest }))
                              })
                            }
                          >
                            对照《{source.title}》改动 <ArrowUpRight size={14} />
                          </button>
                        )
                      })}
                      {!db.readOnly && (
                        <button
                          className="btn primary"
                          disabled={
                            stale ||
                            pending ||
                            note.reference_check.changed.some(
                              (uid) =>
                                !compared[uid] ||
                                compared[uid].current.sha256 !== index.get(uid)?.sha256,
                            ) ||
                            references.some((r) => !index.has(r.id))
                          }
                          onClick={() =>
                            act(async () => {
                              await api(endpoint + '/recheck', {
                                expected: note.sha256,
                                references: references.map((r) => ({
                                  id: r.id,
                                  sha256: index.get(r.id)!.sha256,
                                })),
                              })
                              set(await api<Full>(endpoint))
                              after('引用版本已更新，旧版本已保留', id)
                            })
                          }
                        >
                          已核实结论，更新引用
                        </button>
                      )}
                    </div>
                  )
                )}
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
                                : note.reference_check?.carried.includes(id)
                                  ? '已核对，正文与依据未变'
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
            ) : inPlace && confirmation === note.sha256 ? (
              <>
                <small>确认修改原笔记？旧版本将保留在版本历史中。</small>
                <button
                  className="btn primary"
                  disabled={blocked}
                  onClick={() => applyProposal(note)}
                >
                  {proposal === 'revise' ? '确认替换正文' : '确认修改分类'}
                </button>
                <button
                  className="btn"
                  disabled={pending}
                  onClick={() => confirmProposal(undefined)}
                >
                  取消
                </button>
              </>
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
                {(active(note) || db.materialEdges.some((edge) => edge.target === id)) && (
                  <button className="icon" title="查看局部图谱" onClick={() => graph(note.id)}>
                    <Network />
                  </button>
                )}
                <button
                  className="icon"
                  title="历史版本"
                  onClick={() =>
                    act(async () => versions(await api<Full[]>(endpoint + '/history')))
                  }
                >
                  <History />
                </button>
                {!db.readOnly && !applied && (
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
                {!db.readOnly && proposal && !note.redundant && (
                  <button
                    className="btn primary"
                    disabled={blocked}
                    onClick={() => (inPlace ? confirmProposal(note.sha256) : applyProposal(note))}
                  >
                    <Check />
                    {inPlace ? '应用到原笔记' : note.filed ? '核实并转为笔记' : '确认新增笔记'}
                  </button>
                )}
                {!db.readOnly && !archived && !proposal && (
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

function ComparedText({ body, quote }: { body: string; quote?: string }) {
  const mark = useRef<HTMLElement>(null)
  const start = quote ? body.indexOf(quote) : -1
  useEffect(() => {
    const el = mark.current
    if (el?.parentElement) el.parentElement.scrollTop = Math.max(0, el.offsetTop - 24)
  }, [quote])
  if (!quote || start < 0)
    return (
      <>
        {quote && <div className="warn">{quote}</div>}
        <pre className="plain">{body}</pre>
      </>
    )
  return (
    <pre className="plain">
      {body.slice(0, start)}
      <mark ref={mark}>{quote}</mark>
      {body.slice(start + quote.length)}
    </pre>
  )
}

export function Compare({ db, issue, after, close, open }: Panel & { issue: Issue; after: After }) {
  const [items, load] = useState<Full[]>()
  const [pair, review] = useState<InspectionPair | undefined>(issue.inspection)
  const [draft, edit] = useState<{ main: number; title: string; body: string }>()
  const [retain, confirm] = useState<number>()
  const [discard, askDiscard] = useState(false)
  const [versions] = useState(() =>
    [issue.left, issue.right].map((id) => db.notes.find((n) => n.id === id)?.sha256),
  )
  const stale =
    (!issue.inspection &&
      !db.issues.some(
        (p) =>
          p.left === issue.left &&
          p.right === issue.right &&
          p.reason === issue.reason &&
          p.left_quote === issue.left_quote &&
          p.right_quote === issue.right_quote,
      )) ||
    (pair && (pair.expected_left !== versions[0] || pair.expected_right !== versions[1])) ||
    items?.some(
      (n, i) =>
        n.sha256 !== versions[i] ||
        db.notes.find((latest) => latest.id === n.id)?.sha256 !== versions[i],
    )
  const [error, fail] = useState('')
  const [pending, wait] = useState(false)
  useEffect(() => {
    let current = true
    const params = new URLSearchParams({ left: issue.left, right: issue.right })
    Promise.all([
      Promise.all([issue.left, issue.right].map((id) => api<Full>('notes/' + id))),
      issue.inspection || api<InspectionPair | null>('governance/pair?' + params),
    ])
      .then(([notes, match]) => {
        if (!current) return
        review(match || undefined)
        load(notes)
      })
      .catch((e) => current && fail(err(e)))
    return () => {
      current = false
    }
  }, [issue])
  function merge(main: number) {
    if (!items) return
    const a = items[main],
      b = items[1 - main]
    const body =
      issue.kind === 'conflict' ? '' : a.body === b.body ? a.body : a.body + '\n\n' + b.body
    edit({ main, title: a.title, body })
  }
  async function decide(keep: string) {
    if (!items || pending || stale) return
    wait(true)
    try {
      const [a, b] = draft?.main === 1 ? [items[1], items[0]] : items
      await api(pair ? 'governance/reconcile' : 'resolve', {
        left: a.id,
        right: b.id,
        keep,
        expected_left: a.sha256,
        expected_right: b.sha256,
        ...(draft ? { title: draft.title, body: draft.body } : {}),
      })
      const result =
        keep === 'both'
          ? '已保留两条，内容变化后会再次核对'
          : keep === 'merge'
            ? '已合并，保留两份原文历史'
            : '已归档另一条笔记'
      after(result + (pair ? ' · 可在治理操作记录中撤销' : ''))
    } catch (e) {
      fail(err(e))
    } finally {
      wait(false)
    }
  }
  if (stale && !draft)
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
    <Dialog
      title={draft ? '编辑合并稿' : '核对笔记'}
      classes={'compare' + (draft ? ' merging' : '')}
      close={() => {
        if (!pending) draft ? askDiscard(true) : close()
      }}
    >
      <p>
        {issue.reason}。
        {db.readOnly ? '只读模式下可查看两份原文。' : '只保留一条时，另一条会被归档。'}
      </p>
      {error && (
        <div className="warn" role="alert">
          {error}
        </div>
      )}
      {discard && (
        <Dialog title="放弃合并稿？" close={() => askDiscard(false)}>
          <p>关闭后将丢失这份草稿，两篇原文保持不变。</p>
          <footer>
            <button className="btn" onClick={() => askDiscard(false)}>
              继续编辑
            </button>
            <button className="btn primary" onClick={close}>
              放弃并关闭
            </button>
          </footer>
        </Dialog>
      )}
      <div className="columns">
        {items?.map((n, i) => (
          <div key={n.id}>
            <button className="textbtn" disabled={!!draft || pending} onClick={() => open(n.id)}>
              {n.title}
              {!draft && <ArrowUpRight />}
            </button>
            <small>
              {n.as_of ? '适用日 ' + n.as_of : '更新于 ' + date(n.modified)} · {evidence(n)} ·{' '}
              {n.scope === 'global' ? '全局' : n.scope}
            </small>
            <small>{n.sources.join(' · ')}</small>
            <ComparedText
              body={n.body}
              quote={
                i ? issue.right_quote || pair?.right_quote : issue.left_quote || pair?.left_quote
              }
            />
            {!db.readOnly && !draft && retain === undefined && (
              <button
                className="btn"
                disabled={
                  pending || !active(n) || (i ? pair?.protected_left : pair?.protected_right)
                }
                onClick={() => confirm(i)}
              >
                只保留这条
              </button>
            )}
          </div>
        ))}
      </div>
      {draft && items && (
        <div className="merge-draft">
          {stale && (
            <p role="alert" className="warn">
              原文已变化，已暂停提交。可复制保留草稿，重新核对两篇笔记。
            </p>
          )}
          <label>
            保留笔记
            <select
              aria-label="保留笔记"
              value={draft.main}
              onChange={(e) => edit({ ...draft, main: Number(e.target.value) })}
            >
              {items.map((n, i) => (
                <option
                  key={n.id}
                  value={i}
                  disabled={!!(i ? pair?.merge_right : pair?.merge_left)}
                >
                  {i ? '右' : '左'} · {n.title}
                </option>
              ))}
            </select>
          </label>
          <small>
            沿用所选笔记的路径与分类，归档另一篇。标签、别名和来源会保留，引用此笔记的整理成果可能需要复核。
          </small>
          <input
            aria-label="合并标题"
            maxLength={180}
            value={draft.title}
            onChange={(e) => edit({ ...draft, title: e.target.value })}
          />
          <textarea
            aria-label="合并正文"
            autoFocus
            rows={6}
            maxLength={1000000}
            placeholder="两篇说法不同，请写出核实后的结论及适用条件。"
            value={draft.body}
            onChange={(e) => edit({ ...draft, body: e.target.value })}
          />
        </div>
      )}
      {!db.readOnly && pair?.merge_left && pair.merge_right && (
        <small className="merge-limit">暂不可合并 · {pair.merge_left}</small>
      )}
      <footer>
        {!db.readOnly &&
          items &&
          (draft ? (
            <>
              <button className="btn" disabled={pending} onClick={() => edit(undefined)}>
                放弃合并稿
              </button>
              <button
                className="btn primary"
                disabled={pending || !!stale || !draft.title.trim() || !draft.body.trim()}
                onClick={() => decide('merge')}
              >
                确认合并并归档
              </button>
            </>
          ) : retain !== undefined ? (
            <>
              <small>
                归档《{items[1 - retain].title}》，仅保留{retain ? '右' : '左'}侧笔记。
              </small>
              <button className="btn" disabled={pending} onClick={() => confirm(undefined)}>
                取消
              </button>
              <button
                className="btn primary"
                disabled={pending}
                onClick={() => decide(retain ? 'right' : 'left')}
              >
                确认归档
              </button>
            </>
          ) : (
            <>
              <button className="btn" disabled={pending} onClick={() => decide('both')}>
                两条都保留
              </button>
              {pair && (!pair.merge_left || !pair.merge_right) && (
                <button
                  className="btn primary"
                  disabled={pending}
                  onClick={() => merge(pair.merge_left ? 1 : 0)}
                >
                  编辑合并稿
                </button>
              )}
            </>
          ))}
      </footer>
    </Dialog>
  )
}
