import { useEffect, useRef, useState } from 'react'
import {
  BookOpen,
  Check,
  Database,
  Download,
  FileText,
  ImageIcon,
  LoaderCircle,
  Paperclip,
  RefreshCw,
  ScanText,
  Search,
  ShieldCheck,
  X,
  ZoomIn,
  ZoomOut,
} from 'lucide-react'
import { Dialog, api, err, request, type Result, type Workspace } from './shared'
import { modelName, names, type Chat, type Citation } from './useChat'
import { fileSize, isImage, type ChatFile } from './useChatFiles'
import { DocumentPreview, previewName } from './DocumentPreview'
import { excerptStart } from './answerMarkup'

const path = (file: ChatFile) => 'chat/files/' + file.id
const methodNames = {
  caption: '手写图注',
  image: '仅图片',
  ocr: '已识别文字',
  'pdf-ocr': '扫描件已识别',
  voice: '已转写',
  text: '已提取文字',
  pdf: 'PDF',
}

export function Thumbnail({
  src,
  name,
  large = false,
}: {
  src: string
  name: string
  large?: boolean
}) {
  const [url, set] = useState('')
  const [error, fail] = useState('')
  const ref = useRef<HTMLSpanElement>(null)
  useEffect(() => {
    const controller = new AbortController()
    let blob = ''
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (!entry.isIntersecting) return
        observer.disconnect()
        request(src, undefined, 'GET', controller.signal)
          .then((r) => r.blob())
          .then((b) => {
            if (controller.signal.aborted) return
            blob = URL.createObjectURL(b)
            set(blob)
          })
          .catch(() => {
            if (!controller.signal.aborted) fail('图片不可用')
          })
      },
      { rootMargin: '200px' },
    )
    observer.observe(ref.current!)
    return () => {
      controller.abort()
      observer.disconnect()
      if (blob) URL.revokeObjectURL(blob)
    }
  }, [src])
  return (
    <span ref={ref} className={large ? 'photo' : 'thumb'} title={error || name}>
      {url ? (
        <img src={url} alt={name} />
      ) : error ? (
        <ImageIcon />
      ) : (
        <LoaderCircle className="picker-spin" size={15} />
      )}
      {large && error}
    </span>
  )
}

export function FileButton({
  file,
  preview,
  picture = false,
}: {
  file: ChatFile
  preview: (file: ChatFile) => void
  picture?: boolean
}) {
  return (
    <button
      type="button"
      className={'file-open' + (picture && isImage(file) ? ' with-picture' : '')}
      aria-label={'预览 ' + file.name}
      title={file.name}
      onClick={() => preview(file)}
    >
      {isImage(file) ? (
        <Thumbnail
          key={file.id}
          src={path(file) + '?part=preview'}
          name={file.name}
          large={picture}
        />
      ) : (
        <span className="doc-icon">
          <FileText size={18} />
        </span>
      )}
      <span className="file-info">
        <strong>{file.name}</strong>
        <small>
          {fileSize(file.size)} · {methodNames[file.method]}
        </small>
      </span>
    </button>
  )
}

export function ImageAnswer({
  file,
  preview,
  caption,
}: {
  file: ChatFile
  preview: (file: ChatFile) => void
  caption: string
}) {
  return (
    <button type="button" className="answer-image" onClick={() => preview(file)}>
      <Thumbnail key={file.id} src={path(file) + '?part=preview'} name={file.name} large />
      <span>
        {caption || file.name}
        <ZoomIn size={14} />
      </span>
    </button>
  )
}

export type FileView = { file: ChatFile; citation?: Citation }

export function FilePreview({
  view,
  close,
  save,
}: {
  view: FileView
  close: () => void
  save?: (result: Result) => void
}) {
  const { file, citation } = view
  const [text, set] = useState('')
  const [error, fail] = useState('')
  const [busy, wait] = useState(false)
  const [zoom, magnify] = useState(false)
  const [original, picture] = useState(isImage(file))
  const label = previewName(file)
  const [formatted, format] = useState(!!label && !citation)
  const mark = useRef<HTMLElement>(null)
  useEffect(() => {
    if (original || text) return
    const controller = new AbortController()
    request(path(file) + '?part=text', undefined, 'GET', controller.signal)
      .then((res) => res.text())
      .then(set)
      .catch((e) => {
        if (!controller.signal.aborted) fail(err(e))
      })
    return () => controller.abort()
  }, [file, original, text])
  useEffect(() => {
    mark.current?.scrollIntoView({ block: 'center' })
  }, [text, original, formatted])
  async function act(store: boolean) {
    wait(true)
    fail('')
    try {
      if (store && save) {
        const result = await api<Result>(path(file) + '/import', {})
        close()
        save(result)
      } else {
        const response = await request(path(file))
        const a = document.createElement('a')
        a.href = URL.createObjectURL(await response.blob())
        a.download = file.name
        a.click()
        setTimeout(() => URL.revokeObjectURL(a.href), 5000)
      }
    } catch (e) {
      fail(err(e))
    } finally {
      wait(false)
    }
  }
  const start = excerptStart(text, citation?.offset || 0)
  const end = start + (citation?.excerpt.length || 0)
  return (
    <Dialog
      title={file.name}
      classes="attachment-view"
      close={() => {
        if (!busy) close()
      }}
    >
      <div className="attachment-meta">
        <small>
          {fileSize(file.size)} · {methodNames[file.method]}
          {file.chars > 0 && ' · ' + file.chars.toLocaleString() + ' 字符'}
        </small>
        {label && (
          <button type="button" className="textbtn" onClick={() => format(!formatted)}>
            {formatted ? '查看原文' : label}
          </button>
        )}
        {isImage(file) && file.chars > 0 && (
          <button className="textbtn" onClick={() => picture(!original)}>
            {original ? <ScanText size={15} /> : <ImageIcon size={15} />}
            {original ? '识别文字' : '查看图片'}
          </button>
        )}
      </div>
      {original ? (
        <div className={'attachment-canvas' + (zoom ? ' zoomed' : '')}>
          <button aria-label={zoom ? '缩小' : '放大'} onClick={() => magnify(!zoom)}>
            <Thumbnail src={path(file) + '?part=preview'} name={file.name} large />
            {zoom ? <ZoomOut /> : <ZoomIn />}
          </button>
        </div>
      ) : formatted && text ? (
        <div className="response doc-preview">
          <DocumentPreview file={file} text={text} />
        </div>
      ) : (
        <pre className="attachment-text">
          {text ? (
            end > start && text.slice(start, end) === citation?.excerpt ? (
              <>
                {text.slice(0, start)}
                <mark ref={mark}>{text.slice(start, end)}</mark>
                {text.slice(end)}
              </>
            ) : (
              text
            )
          ) : (
            !error && '正在读取本机副本…'
          )}
        </pre>
      )}
      {error && (
        <div className="warn" role="alert">
          {error}
        </div>
      )}
      <footer>
        <small>{file.source ? '来自资料库 · 会话快照' : '会话附件 · 保存在本机'}</small>
        <button type="button" className="btn" disabled={busy} onClick={() => act(false)}>
          <Download />
          下载原件
        </button>
        {save && !file.source && (
          <button type="button" className="btn primary" disabled={busy} onClick={() => act(true)}>
            <Database />
            存到资料库
          </button>
        )}
      </footer>
    </Dialog>
  )
}

export function AttachmentTools({
  chat,
  db,
  pick,
}: {
  chat: Chat
  db: Workspace
  pick: () => void
}) {
  const [library, show] = useState(false)
  const [query, search] = useState('')
  const sources = db.notes.filter((n) => n.status === 'source' && n.attachment && n.filename)
  const disabled = chat.busy || chat.loading
  const matches = sources.filter((n) =>
    (n.title + ' ' + n.filename).toLowerCase().includes(query.trim().toLowerCase()),
  )
  return (
    <>
      <button
        type="button"
        className="icon"
        aria-label="添加文件或图片"
        title="添加文件或图片 · 也可拖放或粘贴"
        onClick={pick}
        disabled={disabled}
      >
        <Paperclip size={17} />
      </button>
      {!!sources.length && (
        <button
          type="button"
          className="icon"
          aria-label="从资料库选取"
          title="从资料库选取"
          disabled={disabled}
          onClick={() => {
            search('')
            show(true)
          }}
        >
          <BookOpen size={17} />
        </button>
      )}
      {library && (
        <Dialog title="从资料库选取" close={() => show(false)} classes="attach-picker">
          <label>
            <Search size={16} />
            <input
              data-focus
              placeholder="搜索标题或文件名"
              aria-label="查找资料"
              value={query}
              onChange={(e) => search(e.target.value)}
            />
          </label>
          <div>
            {matches.map((n) => {
              const added = chat.files.ready.some((f) => f.source === n.id)
              return (
                <button
                  type="button"
                  disabled={added}
                  key={n.id}
                  onClick={() => {
                    chat.files.add([n])
                    show(false)
                  }}
                >
                  <FileText size={18} />
                  <span>
                    <strong>{n.title}</strong>
                    <small>{n.filename}</small>
                  </span>
                  {added && <Check size={15} />}
                </button>
              )
            })}
            {!matches.length && <p>没有匹配的资料</p>}
          </div>
          <small>选取后会在本机复制该版本的原件，本轮不会修改原资料。</small>
        </Dialog>
      )}
    </>
  )
}

export function DraftFiles({ chat, preview }: { chat: Chat; preview: (file: ChatFile) => void }) {
  const { files, choice } = chat
  if (chat.busy) return null
  return (
    <>
      {!!files.items.length && (
        <>
          <div className="draft-files" aria-label="本轮附件">
            {files.items.map((item) => (
              <div className={'file-chip' + (item.error ? ' failed' : '')} key={item.key}>
                {item.ready ? (
                  <FileButton file={item.ready} preview={preview} />
                ) : (
                  <div className="file-open">
                    {item.error ? (
                      <button
                        type="button"
                        className="icon"
                        aria-label={'重试 ' + item.name}
                        onClick={() => files.retry(item)}
                      >
                        <RefreshCw size={15} />
                      </button>
                    ) : (
                      <LoaderCircle className="picker-spin" size={16} />
                    )}
                    <span className="file-info">
                      <strong>{item.name}</strong>
                      <small role={item.error ? 'alert' : 'status'} title={item.error}>
                        {item.error || '本机解析中…'}
                      </small>
                    </span>
                  </div>
                )}
                <button
                  type="button"
                  className="remove-file"
                  aria-label={'移除 ' + item.name}
                  onClick={() => files.remove(item)}
                >
                  <X size={13} />
                </button>
              </div>
            ))}
          </div>
          <div className="file-settings">
            <span>本轮 {files.items.length} 份 · 仅会话</span>
            {files.items.some((item) => item.error) && (
              <button
                type="button"
                className="bad"
                onClick={() =>
                  document
                    .querySelector('.file-chip.failed')
                    ?.scrollIntoView({ inline: 'center', block: 'nearest' })
                }
              >
                有附件失败，点此处理
              </button>
            )}
            <label>
              <input
                type="checkbox"
                checked={files.combine}
                onChange={(e) => files.include(e.target.checked)}
              />
              结合知识库
            </label>
            {files.hasImages &&
              (chat.canVision ? (
                <label>
                  <input
                    type="checkbox"
                    checked={chat.vision}
                    onChange={(e) => chat.setVision(e.target.checked)}
                  />
                  {choice.provider === 'local' ? '本机模型看图' : '发送图片'}
                </label>
              ) : (
                <span>{choice.provider === 'extract' ? '本机识别' : '仅用识别文字'}</span>
              ))}
          </div>
        </>
      )}
      {files.warning && (
        <div className="file-warning" role="alert">
          {files.warning}
          <button type="button" aria-label="关闭附件提示" onClick={() => files.warn('')}>
            <X size={14} />
          </button>
        </div>
      )}
    </>
  )
}

type Preview = { token: string; citations: Citation[] }
export function SendConsent({
  chat,
  delivery,
  close,
  confirm,
}: {
  chat: Chat
  delivery: string
  close: () => void
  confirm: (token: string) => void
}) {
  const { choice, clients, files, vision } = chat
  const [plan, review] = useState<Preview>()
  const [error, fail] = useState('')
  useEffect(() => {
    let ignored = false
    api<Preview>('chat/preview', JSON.parse(delivery))
      .then((value) => {
        if (!ignored) review(value)
      })
      .catch((e) => {
        if (!ignored) fail(err(e))
      })
    return () => {
      ignored = true
    }
  }, [delivery])
  return (
    <Dialog title={'发送给 ' + names[choice.provider] + '？'} close={close} classes="file-consent">
      <p>
        将本次问题和以下内容发给 {modelName(choice.provider, choice.model, clients)}
        ，可能产生费用。展开可核对原文。
      </p>
      {!plan &&
        (error ? (
          <div className="warn" role="alert">
            {error}
          </div>
        ) : (
          <p role="status">正在本机准备预览…</p>
        ))}
      {plan && (
        <div className="delivery-list">
          <details>
            <summary>本次问题</summary>
            <pre>{chat.outgoing.query}</pre>
          </details>
          {plan.citations.map((ref) => {
            const file = files.ready.find((f) => f.id === ref.id)
            const photo = file && vision && isImage(file)
            return (
              <details key={ref.id}>
                <summary>
                  <strong>{ref.title}</strong>
                  <small>
                    {!file
                      ? '笔记摘录'
                      : photo
                        ? '压缩图片' + (file.chars ? '与文字' : '')
                        : file.chars
                          ? ref.truncated
                            ? '文字节选'
                            : '提取文字'
                          : '仅图片尺寸'}
                  </small>
                </summary>
                {photo && <Thumbnail src={path(file) + '?part=preview'} name={file.name} large />}
                <pre>{ref.excerpt}</pre>
              </details>
            )
          })}
        </div>
      )}
      {files.combine && plan && (
        <p>含 {plan.citations.filter((c) => !c.file).length} 段知识库摘录。</p>
      )}
      <small>
        <ShieldCheck size={15} />
        {vision
          ? '图片已移除元数据，画面中可见的信息仍会发送。'
          : '只发送文字，图片和文件原件保留在本机。'}
        请先检查敏感内容。
      </small>
      <footer>
        <button type="button" className="btn" onClick={close} data-focus>
          取消
        </button>
        <button
          type="button"
          className="btn primary"
          disabled={!plan}
          onClick={() => {
            if (plan) confirm(plan.token)
          }}
        >
          仅发送本轮
        </button>
      </footer>
    </Dialog>
  )
}
