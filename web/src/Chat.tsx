import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { VoiceButton } from './Voice'
import { macCommand, macLabel, planFromText } from './intent'
import { AnswerText } from './AnswerText'
import { staticLanguage } from './answerMarkup'
import { AnswerDraft } from './AnswerDraft'
import { CopyText } from './CodeBlock'
import {
  ArrowUp,
  ArrowUpRight,
  BookmarkPlus,
  CornerDownLeft,
  RotateCcw,
  Paperclip,
  Images,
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
  type Result,
  type Workspace,
} from './shared'
import { ModelPicker } from './ModelPicker'
import {
  AttachmentTools,
  DraftFiles,
  FileButton,
  FilePreview,
  SendConsent,
  Thumbnail,
  type FileView,
} from './ChatFiles'
import { fileSize, isImage } from './useChatFiles'
import { names, modelName, effortName, type Chat, type Summary, type Answer } from './useChat'
import { layout } from './layout'
import './chat.css'
import './attachments.css'

type LocalAction = (text: string, after: () => void) => void

export function Composer({
  chat,
  db,
  save,
  settings,
  action,
  submit,
  graph = false,
  history,
}: {
  chat: Chat
  db: Workspace
  save: (result: Result) => void
  settings: () => void
  action?: LocalAction
  submit: (token?: string) => void
  graph?: boolean
  history?: () => void
}) {
  const { choice, draft, busy, remote } = chat
  const [listening, record] = useState(false)
  const [bypass, askInstead] = useState('')
  useEffect(() => {
    askInstead('')
  }, [draft, chat.id])
  const parsed = planFromText(draft)
  const mac = macCommand(draft)
  const local =
    action && draft.trim() && bypass !== draft && !busy && !chat.loading
      ? mac
        ? macLabel(mac)
        : parsed.command
          ? parsed.kind === 'todo'
            ? '待办'
            : '定时任务'
          : ''
      : ''
  const area = useRef<HTMLTextAreaElement>(null)
  const input = useRef<HTMLInputElement>(null)
  const [view, preview] = useState<FileView>()
  const [consent, confirm] = useState('')
  const { files } = chat
  const delivery = JSON.stringify(chat.outgoing)
  const disabled =
    listening ||
    draft.length > 4000 ||
    busy ||
    chat.loading ||
    (!local && (!!chat.checking || files.blocked)) ||
    (!draft.trim() && !files.ready.length)
  function pick() {
    input.current?.click()
  }
  useEffect(() => {
    const field = area.current!
    field.style.height = 'auto'
    field.style.height = Math.min(field.scrollHeight, graph ? 76 : 145) + 'px'
  }, [draft, graph])
  useEffect(() => {
    if (!graph && !busy && !chat.loading) area.current?.focus()
  }, [graph, busy, chat.loading])
  return (
    <>
      <form
        className={'composer' + (graph ? ' graph-composer' : '')}
        onSubmit={(e) => {
          e.preventDefault()
          if (disabled) return
          if (local && action) {
            action(draft, () => chat.write(''))
            return
          }
          if (files.ready.length && remote) confirm(delivery)
          else submit()
        }}
      >
        <input
          hidden
          ref={input}
          type="file"
          multiple
          accept={db.extensions.join(',')}
          onChange={(e) => {
            files.add(Array.from(e.target.files || []))
            e.target.value = ''
            area.current?.focus()
          }}
        />
        <DraftFiles chat={chat} preview={(file) => preview({ file })} />
        <div className="compose-input">
          <Sparkles size={19} />
          <textarea
            ref={area}
            rows={1}
            maxLength={4000}
            aria-label="问问 Jarvis"
            readOnly={busy || chat.loading || listening}
            value={draft}
            onChange={(e) => chat.write(e.target.value)}
            placeholder={
              files.items.length
                ? '想了解附件里的什么？直接发送可提炼要点'
                : graph || !chat.turns.length
                  ? '问问 Jarvis，或粘贴截图、拖入文件…'
                  : '继续追问，或添加图片和文件…'
            }
            onPaste={(e) => {
              if (busy || chat.loading || listening) return
              const pasted = Array.from(e.clipboardData.files)
              if (pasted.length) {
                e.preventDefault()
                e.stopPropagation()
                files.add(pasted)
                return
              }
              const text = e.clipboardData.getData('text/plain')
              const field = e.currentTarget
              if (text.length + draft.length - (field.selectionEnd - field.selectionStart) > 4000) {
                e.preventDefault()
                files.add([new File([text], '粘贴的文本.txt', { type: 'text/plain' })])
              }
            }}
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
          <AttachmentTools chat={chat} db={db} pick={pick} />
          <i className="tool-divider" />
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
          {draft.length > 3800 && (
            <small role="status">
              {draft.length > 4000 ? '请缩短文字 · ' : ''}
              {draft.length}/4000
            </small>
          )}
          <div className="push" />
          {!busy && (
            <VoiceButton
              key={chat.id || 'new'}
              whisper={db.media.voice}
              active={record}
              disabled={chat.loading}
              input={(v) => {
                const start = area.current?.selectionStart ?? draft.length
                const end = area.current?.selectionEnd ?? draft.length
                chat.write(draft.slice(0, start) + v + draft.slice(end))
                requestAnimationFrame(() => {
                  area.current?.focus()
                  area.current?.setSelectionRange(start + v.length, start + v.length)
                })
              }}
            />
          )}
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
              aria-label={local ? '预览' + local : '提问'}
              disabled={disabled}
            >
              <ArrowUp size={19} />
            </button>
          )}
        </div>
        {local && (
          <div className="local-intent">
            <span>
              回车预览{local} · 仅本机处理{files.items.length ? '，附件保留在草稿中' : ''}
            </span>
            <button type="button" onClick={() => askInstead(draft)}>
              改为提问
            </button>
          </div>
        )}
        {remote && !local && !chat.checking && (
          <small className="send-notice">
            {names[choice.provider]}
            {files.items.length
              ? ' · 外发附件前会再次确认'
              : ' 将收到问题和最多 3 段摘录，可能计费'}
            {chat.strict && !files.items.length ? ' · 仅依据笔记回答' : ''}
          </small>
        )}
        {chat.configWarning && <small className="send-notice">{chat.configWarning}</small>}
      </form>
      {view && (
        <FilePreview
          view={view}
          close={() => preview(undefined)}
          save={chat.persistent ? save : undefined}
        />
      )}
      {consent === delivery && (
        <SendConsent
          chat={chat}
          delivery={delivery}
          close={() => confirm('')}
          confirm={(token) => {
            confirm('')
            if (!disabled) submit(token)
          }}
        />
      )}
    </>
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
  else if (answer.cited) answer.cited.forEach((n) => used.add(n))
  else for (const match of answer.answer.matchAll(/\[(\d+)\]/g)) used.add(Number(match[1]))
  return used
}

function References({
  answer,
  pending,
  db,
  open,
  close,
  preview,
}: {
  preview: (view: FileView) => void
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
  const hasNotes = refs.some((ref) => !ref.file)
  const hasFiles = !!answer?.files?.length
  const index = new Map(db.notes.map((n) => [n.id, n]))
  return (
    <section className="references" aria-label="回答依据">
      <header>
        <Network size={17} />
        <h2>{pending ? '本轮检索' : answer?.mode === 'overview' ? '代表笔记' : '回答依据'}</h2>
        <small className="push">
          {numbers.size} {hasFiles ? '项' : '篇'}
        </small>
        <button className="icon ref-close" aria-label="收起依据" onClick={close}>
          <X />
        </button>
      </header>
      {hasNotes && refs.some((ref) => !ref.file && used.has(ref.id)) && (
        <div className="map-box">
          <EvidenceGraph db={db} used={used} open={open} />
          <div className="map-key">
            <i />
            {pending ? '已检索' : answer?.mode === 'overview' ? '示例' : '已引用'}
            <i />
            未引用
          </div>
        </div>
      )}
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
        .map((c, i) => ({ c, position: i + 1 }))
        .sort((a, b) => Number(numbers.has(b.position)) - Number(numbers.has(a.position)))
        .map(({ c, position }) => {
          const note = index.get(c.id)
          const file = answer?.files?.find((file) => file.id === c.id)
          const language = file && staticLanguage(file.name, file.chars)
          const number = numbers.has(position) ? position : undefined
          const color =
            file && number
              ? '#dd592b'
              : number && note
                ? categories[note.category].color
                : '#999fa5'
          const outdated = !file && c.sha256 && c.sha256 !== note?.sha256
          return (
            <button
              key={position}
              className="source-item"
              onClick={() => (file ? preview({ file, citation: c }) : open(c.id, c))}
              disabled={!note && !file}
            >
              <span style={{ color }}>
                {number && <b style={{ background: color }}>{number}</b>}
                {file
                  ? number
                    ? '会话附件'
                    : '附件 · 未引用'
                  : number
                    ? note && categories[note.category].label
                    : answer?.mode === 'related'
                      ? '语义相近'
                      : '检索命中 · 未引用'}
                <ArrowUpRight className="push" size={15} />
              </span>
              <strong>{c.title}</strong>
              {c.file_location && (
                <small>
                  {c.file_location} · 附件 {c.file_number}
                </small>
              )}
              {file && isImage(file) && (!c.file_number || c.file_number === position) && (
                <Thumbnail src={'chat/files/' + file.id + '?part=preview'} name={file.name} large />
              )}
              <p className={file ? 'file-excerpt' : ''}>
                {language
                  ? language.toUpperCase() + ' 源码 · ' + file.chars.toLocaleString() + ' 字符'
                  : file && isImage(file)
                    ? c.excerpt.replace(/\n+/g, ' · ')
                    : c.excerpt}
              </p>
              {file && (
                <small>
                  {fileSize(file.size)} · {c.truncated ? '已节选 · ' : ''}
                  {isImage(file) ? '查看图片' : '定位原文'}
                </small>
              )}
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
          onClick={() => open(c.id, c)}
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

export function ChatPage({
  chat,
  db,
  open,
  compare,
  settings,
  action,
  save,
  refresh,
}: {
  save: (r: Result) => void
  refresh: () => Promise<void>
  chat: Chat
  db: Workspace
  open: Open
  compare: (issue: Issue) => void
  settings: () => void
  action?: LocalAction
}) {
  const { refs: showRefs, showRefs: show } = chat
  const [fileView, preview] = useState<FileView>()
  const [draft, saveDraft] = useState<number>()
  const [jump, jumpButton] = useState(false)
  const log = useRef<HTMLDivElement>(null)
  const pinned = useRef<'turn' | 'end' | 'manual'>('turn')
  const last = chat.turns.length - 1
  const answer = chat.turns[chat.active]?.result
  const references = (index: number) => {
    chat.focus(index)
    show(true)
  }
  useLayoutEffect(() => {
    const container = log.current
    if (!container || !container.firstElementChild) return
    pinned.current = 'turn'
    function align() {
      if (!container || pinned.current === 'manual') return
      const latest = container.querySelector<HTMLElement>('.turns > .chat-turn:last-child')
      if (!latest) return jumpButton(false)
      const top =
        latest.getBoundingClientRect().top -
        container.getBoundingClientRect().top +
        container.scrollTop
      container.scrollTop = pinned.current === 'end' ? container.scrollHeight : top
      jumpButton(container.scrollHeight - container.scrollTop - container.clientHeight > 72)
    }
    const observer = new ResizeObserver(align)
    observer.observe(container.firstElementChild)
    observer.observe(container)
    align()
    return () => observer.disconnect()
  }, [chat.turns.length])
  // Image decoding and a changed references column can scroll the document too.
  // Only direct interaction should stop following the newest question.
  const readHistory = () => {
    pinned.current = 'manual'
  }
  const notes = new Map(db.notes.map((n) => [n.id, n]))
  const conflicts = db.issues.filter((issue) => issue.kind === 'conflict')
  return (
    <div className={'chat-page' + (showRefs ? ' show-references' : '')}>
      <section className={'dialogue' + (!chat.turns.length ? ' welcome' : '')}>
        <div
          className="chat-log"
          ref={log}
          aria-label="问答正文"
          tabIndex={chat.turns.length ? 0 : -1}
          onWheel={readHistory}
          onTouchMove={readHistory}
          onPointerDown={readHistory}
          onKeyDown={(e) => {
            if (['PageDown', 'PageUp', 'ArrowUp', 'ArrowDown', 'Home', 'End', ' '].includes(e.key))
              readHistory()
          }}
          onScroll={(e) => {
            const { scrollTop, scrollHeight, clientHeight } = e.currentTarget
            const bottom = scrollHeight - scrollTop - clientHeight < 72
            if (pinned.current === 'manual' && scrollHeight - scrollTop - clientHeight < 2)
              pinned.current = 'end'
            jumpButton(!bottom)
          }}
        >
          <div className="turns">
            {!chat.turns.length && (
              <div className="chat-start">
                <img src="/jarvis.png" alt="" width="46" />
                <h2>{chat.loading ? '正在加载会话…' : '想从知识库里了解什么？'}</h2>
                {!chat.loading && <p>从笔记找依据，或直接粘贴截图、拖入文件。</p>}
              </div>
            )}
            {chat.turns.map(({ question, result }, i) => {
              const pending = chat.busy && last === i
              const used = usedNumbers(result, pending)
              const stale = [...result.citations, ...(result.related || [])].some(
                (c) => !c.file && c.sha256 && c.sha256 !== notes.get(c.id)?.sha256,
              )
              const pictures = new Map(
                result.citations.flatMap((ref, index) => {
                  if (
                    pending ||
                    !used.has(index + 1) ||
                    (!ref.picture && !ref.pictures) ||
                    ref.sha256 !== notes.get(ref.id)?.sha256
                  )
                    return []
                  return (ref.pictures || (ref.picture ? [ref.picture] : [])).flatMap((link) => {
                    const picture = notes.get(link.id)
                    return picture?.status === 'source' && picture.sha256 === link.sha256
                      ? [[picture.id, picture] as const]
                      : []
                  })
                }),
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
                  {!!result.files?.length && (
                    <div className="sent-files">
                      {result.files.map((file) => (
                        <FileButton
                          key={file.id}
                          file={file}
                          picture={result.files!.length === 1 && result.mode !== 'extract'}
                          preview={(file) => preview({ file })}
                        />
                      ))}
                    </div>
                  )}
                  <div className="question">{question}</div>
                  <div className="speaker">
                    <img alt="" width="24" src="/jarvis.png" />
                    Jarvis
                    <small role={pending ? 'status' : undefined}>
                      {label}
                      {!pending &&
                        result.files?.some(isImage) &&
                        (result.vision_attempted
                          ? ' · 图片发送状态未确认'
                          : result.vision
                            ? ' · 已发送图片'
                            : ' · 未向模型发送图片')}
                    </small>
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
                    {pending ? (
                      result.answer
                    ) : (
                      <AnswerText answer={result} open={open} preview={preview} />
                    )}
                  </div>
                  {pictures.size > 0 && (
                    <div className="reference-photos">
                      {Array.from(pictures.values()).map((note) => (
                        <button key={note.id + note.sha256} onClick={() => open(note.id)}>
                          <Thumbnail
                            src={'notes/' + note.id + '/preview?expected=' + note.sha256}
                            name={note.title}
                          />
                          <span className="file-info">
                            <small>引用笔记的关联图片</small>
                            <strong>{note.title}</strong>
                          </span>
                          <ArrowUpRight size={14} />
                        </button>
                      ))}
                    </div>
                  )}
                  {!pending && result.citations.some((c) => c.truncated) && (
                    <small className="cut-note">长附件仅展示所选片段。点引用编号核对原文。</small>
                  )}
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
                    {!pending && <CopyText text={result.answer} label="复制回答" />}
                    <button
                      className="textbtn"
                      aria-pressed={showRefs && chat.active === i}
                      onClick={() => references(i)}
                    >
                      <Network size={14} />
                      {result.mode === 'overview'
                        ? '代表笔记'
                        : used.size
                          ? used.size +
                            (result.files?.length ? ' 项依据' : pending ? ' 篇匹配' : ' 篇引用')
                          : '检索结果'}
                    </button>
                    {!pending &&
                      chat.persistent &&
                      ['extract', 'model', 'general'].includes(result.mode) && (
                        <button className="textbtn" onClick={() => saveDraft(i)}>
                          <BookmarkPlus size={14} />
                          存为建议
                        </button>
                      )}
                    {!pending && !!result.files?.length && (
                      <button
                        className="textbtn"
                        disabled={chat.busy}
                        onClick={() => {
                          chat.files.add(result.files || [])
                          document.querySelector<HTMLTextAreaElement>('.composer textarea')?.focus()
                        }}
                      >
                        <CornerDownLeft size={14} />
                        用附件追问
                      </button>
                    )}
                    {!pending && i === last && !chat.draft && (
                      <button
                        className="textbtn"
                        onClick={() => {
                          chat.write(question)
                          if (result.files?.length) chat.files.add(result.files)
                        }}
                      >
                        <RotateCcw size={13} />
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
          {jump && (
            <button
              className="jump-end"
              aria-label="回到最新回答"
              onClick={() => {
                pinned.current = 'end'
                if (log.current) log.current.scrollTop = log.current.scrollHeight
              }}
            >
              <ArrowUp size={16} />
            </button>
          )}
          {chat.notice && (
            <div role="alert" className="warn">
              {chat.notice}
            </div>
          )}
          <Composer
            db={db}
            save={save}
            chat={chat}
            settings={settings}
            action={action}
            submit={(approved) => chat.send(false, approved)}
          />
          {!chat.turns.length && !chat.loading && !chat.files.items.length && (
            <div className="start-ideas">
              <button
                onClick={() => {
                  chat.write('我的知识库里有哪些知识？')
                  document.querySelector<HTMLTextAreaElement>('.composer textarea')?.focus()
                }}
              >
                <Network />
                梳理我的知识库
                <ArrowUpRight />
              </button>
              <button
                onClick={() => {
                  chat.write('请总结附件的要点，并列出需要核实的地方。')
                  document.querySelector<HTMLInputElement>('.composer input[type=file]')?.click()
                }}
              >
                <Paperclip />
                总结一份文件
                <ArrowUpRight />
              </button>
              <button
                onClick={() => {
                  chat.write('请把截图中的内容整理成表格。')
                  document.querySelector<HTMLTextAreaElement>('.composer textarea')?.focus()
                }}
              >
                <Images />
                从截图提取表格
                <ArrowUpRight />
              </button>
            </div>
          )}
          {!chat.persistent && <small>临时会话 · 仅在当前页面保留</small>}
        </div>
      </section>
      {showRefs && (
        <button className="ref-backdrop" aria-label="返回会话" onClick={() => show(false)} />
      )}
      {showRefs && (
        <References
          preview={preview}
          answer={answer}
          pending={chat.busy && chat.active === last}
          db={db}
          open={open}
          close={() => show(false)}
        />
      )}
      {fileView && (
        <FilePreview
          view={fileView}
          close={() => preview(undefined)}
          save={chat.persistent ? save : undefined}
        />
      )}
      {draft !== undefined && chat.turns[draft] && (
        <AnswerDraft
          {...chat.turns[draft]}
          close={() => saveDraft(undefined)}
          saved={async (id) => {
            saveDraft(undefined)
            await refresh()
            open(id)
          }}
        />
      )}
    </div>
  )
}

export function HistoryPage({ resume, chat }: { resume: (id: string) => void; chat: Chat }) {
  const [rows, list] = useState<Summary[]>()
  const [query, search] = useState('')
  const [attachedOnly, filterFiles] = useState(false)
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
  const needle = query.toLowerCase().trim()
  const filtered = rows?.filter(
    (row) =>
      (!attachedOnly || row.attachments?.length) &&
      (row.title.toLowerCase().includes(needle) ||
        row.attachments?.some((file) => file.name.toLowerCase().includes(needle))),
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
              placeholder="搜索会话标题或附件名"
              value={query}
              onChange={(e) => search(e.target.value)}
            />
          </label>
          <button
            className="btn quiet"
            aria-pressed={attachedOnly}
            onClick={() => filterFiles(!attachedOnly)}
          >
            <Paperclip size={15} />
            含附件
          </button>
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
              <span className="thread-summary">
                <strong>{row.title}</strong>
                {!!row.attachments?.length && (
                  <small title={row.attachments.map((file) => file.name).join('、')}>
                    <Paperclip size={12} />
                    {row.attachments.length} 份 ·{' '}
                    {fileSize(row.attachments.reduce((sum, file) => sum + file.size, 0))} ·{' '}
                    {row.attachments.map((file) => file.name).join('、')}
                  </small>
                )}
              </span>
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
                  确定删除「{edit.row.title}」的全部 {edit.row.count}{' '}
                  轮问答和会话附件？已另存到资料库的原件会保留。删除后无法恢复。
                  {chat.dirty && chat.id === edit.row.id && '当前未发送的内容也会丢失。'}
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
