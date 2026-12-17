import { useEffect, useRef, useState } from 'react'
import { Check, Code2, Copy, Download, Expand, Eye } from 'lucide-react'
import { Dialog, request } from './shared'
import { isImage, type ChatFile } from './useChatFiles'

export function CopyText({ text, label }: { text: string; label: string }) {
  const [copied, set] = useState('')
  return (
    <button
      type="button"
      className="icon"
      title={copied || label}
      aria-label={copied || label}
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

function inlineImage(file: ChatFile, signal: AbortSignal) {
  return request('chat/files/' + file.id + '?part=preview', undefined, 'GET', signal)
    .then((r) => r.blob())
    .then(
      (blob) =>
        new Promise<string>((resolve, reject) => {
          const reader = new FileReader()
          reader.onerror = reject
          reader.onload = () => resolve(String(reader.result))
          reader.readAsDataURL(blob)
        }),
    )
}

export function CodeBlock({
  code,
  language,
  files,
}: {
  code: string
  language: string
  files?: ChatFile[]
}) {
  const html = /^(?:html?|svg)$/i.test(language)
  const [source, show] = useState(!html)
  const [large, expand] = useState(false)
  const [result, set] = useState<{ doc: string; removed: boolean }>()
  const [error, fail] = useState('')
  const card = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!html) return
    const controller = new AbortController()
    const { signal } = controller
    async function prepare() {
      const { staticHtml } = await import('./staticHtml')
      const pictures = new Map<number, string>()
      for (const [i, file] of (files || []).entries()) {
        if (isImage(file) && code.includes('attachment:' + (i + 1))) {
          const url = await inlineImage(file, signal).catch(() => '')
          if (signal.aborted) return
          pictures.set(i + 1, url)
        }
      }
      if (!signal.aborted) set(staticHtml(code, pictures))
    }
    // Old turns can contain large embedded pictures. Only open previews near the reader.
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (!entry.isIntersecting) return
        observer.disconnect()
        prepare().catch(() => {
          if (!signal.aborted) {
            show(true)
            fail('无法安全预览，已显示源码')
          }
        })
      },
      { rootMargin: '300px' },
    )
    observer.observe(card.current!)
    return () => {
      observer.disconnect()
      controller.abort()
    }
  }, [code, html, files])
  const frame = result && (
    <iframe title="HTML 静态预览" sandbox="" referrerPolicy="no-referrer" srcDoc={result.doc} />
  )
  return (
    <div className="code-card" ref={card}>
      <div className="code-toolbar">
        <strong>{language || '纯文本'}</strong>
        {html && (
          <>
            <button
              type="button"
              disabled={!result}
              onClick={() => show(false)}
              aria-pressed={!source}
            >
              <Eye size={14} />
              预览
            </button>
            <button type="button" onClick={() => show(true)} aria-pressed={source}>
              <Code2 size={14} />
              源码
            </button>
          </>
        )}
        <i className="push" />
        {html && result && (
          <>
            <button
              type="button"
              className="icon"
              aria-label="下载静态 HTML"
              title="下载静态 HTML"
              onClick={() => {
                const link = document.createElement('a')
                link.href = URL.createObjectURL(
                  new Blob([result.doc], { type: 'text/html;charset=utf-8' }),
                )
                link.download = 'Jarvis-preview.html'
                link.click()
                setTimeout(() => URL.revokeObjectURL(link.href), 5000)
              }}
            >
              <Download size={14} />
            </button>
            <button
              type="button"
              className="icon"
              onClick={() => expand(true)}
              title="放大预览"
              aria-label="放大预览"
            >
              <Expand size={14} />
            </button>
          </>
        )}
        <CopyText label="复制源码" text={code} />
      </div>
      {source ? (
        <pre>
          <code>{code}</code>
        </pre>
      ) : (
        frame || <small>正在准备静态预览…</small>
      )}
      {html && (
        <small>
          {error ||
            (result?.removed ? '已过滤脚本、链接或不支持的内容' : '静态预览 · 脚本与网络已禁用')}
        </small>
      )}
      {large && (
        <Dialog classes="html-expanded" title="HTML 静态预览" close={() => expand(false)}>
          {frame}
        </Dialog>
      )}
    </div>
  )
}
