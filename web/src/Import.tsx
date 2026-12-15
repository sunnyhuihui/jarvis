import { useState, type ReactNode } from 'react'
import { Clipboard, FileUp, Globe2, ScanText } from 'lucide-react'
import { api, err, type Workspace, type Result } from './shared'
import './import.css'

// This bookmark copies a selection and has no access to Jarvis or its vault.
const bookmark =
  "javascript:(()=>{const text=String(window.getSelection()).trim();if(!text)return alert('请先选中要保存的正文');navigator.clipboard.writeText(JSON.stringify({jarvis:1,title:document.title,url:location.href,text})).then(()=>alert('请回到 Jarvis 网页剪藏粘贴'),()=>alert('请手动复制所选内容'))})()"

export const importDefaults = { ocr: true, article: false, indexed: true }
type Options = typeof importDefaults

export function ImportPanel({
  db,
  options,
  change,
  after,
  children,
  footer,
  busy,
}: {
  db: Workspace
  options: Options
  change: (o: Options) => void
  after: (message: string, id?: string) => void
  children: ReactNode
  footer: ReactNode
  busy: boolean
}) {
  const [web, clip] = useState(false)
  const [running, wait] = useState(false)
  const [url, address] = useState('')
  const [title, name] = useState('')
  const [text, edit] = useState('')
  const [error, fail] = useState('')
  const [copied, tell] = useState('')
  const webpage = web && !busy
  function toggle(key: keyof Options, label: string, available = true) {
    return (
      <label className="ip-check">
        <input
          type="checkbox"
          checked={available && options[key]}
          disabled={!available || busy || running}
          onChange={(e) => change({ ...options, [key]: e.target.checked })}
        />
        {label}
      </label>
    )
  }
  return (
    <section className="ip">
      <div className="switch">
        <button
          className={!webpage ? 'on' : ''}
          aria-pressed={!webpage}
          disabled={busy || running}
          onClick={() => clip(false)}
        >
          <FileUp size={16} />
          本地文件
        </button>
        <button
          className={webpage ? 'on' : ''}
          aria-pressed={webpage}
          disabled={busy || running}
          onClick={() => clip(true)}
        >
          <Globe2 size={16} />
          网页剪藏
        </button>
      </div>
      {webpage ? (
        <form
          onSubmit={async (e) => {
            e.preventDefault()
            if (running || !text.trim()) return
            wait(true)
            fail('')
            try {
              const result = await api<Result>('clips?indexed=' + options.indexed, {
                title,
                url,
                text,
              })
              after(
                result.warning ||
                  (result.action === 'duplicate' ? '这份摘录已保存' : '网页摘录已保存'),
                result.note.id,
              )
            } catch (e) {
              fail(err(e))
            } finally {
              wait(false)
            }
          }}
          onPaste={(e) => {
            const value = e.clipboardData.getData('text/plain')
            if (!value.startsWith('{"jarvis":1,')) return
            try {
              const item = JSON.parse(value)
              if (
                typeof item.title === 'string' &&
                typeof item.url === 'string' &&
                typeof item.text === 'string'
              ) {
                e.preventDefault()
                address(item.url)
                name(item.title.slice(0, 140))
                edit(item.text)
              }
            } catch {
              /* Ordinary pasted text is left unchanged. */
            }
          }}
        >
          <p>
            粘贴网址与选中的正文，或直接粘贴书签复制的内容。只保存所选文字和来源，不会请求网页。链接只保留常用内容标识。
          </p>
          <label>
            来源网址
            <input
              type="url"
              value={url}
              maxLength={2048}
              required
              placeholder="https://…"
              onChange={(e) => address(e.target.value)}
            />
          </label>
          <label>
            标题
            <input
              value={title}
              maxLength={140}
              placeholder="可选，留空时使用网站域名"
              onChange={(e) => name(e.target.value)}
            />
          </label>
          <label>
            正文
            <textarea
              rows={5}
              maxLength={1000000}
              required
              value={text}
              placeholder="在这里粘贴选中的段落"
              onChange={(e) => edit(e.target.value)}
            />
          </label>
          <details>
            <summary>用浏览器书签快速剪藏</summary>
            <p>
              将下方代码保存为浏览器书签的网址。打开文章并选中文字，点击书签，再回到这里粘贴。请先核对剪贴板内容。
            </p>
            <textarea
              readOnly
              value={bookmark}
              aria-label="剪藏书签代码"
              onFocus={(e) => e.target.select()}
            />
            <button
              className="textbtn"
              type="button"
              onClick={async () => {
                try {
                  await navigator.clipboard.writeText(bookmark)
                  tell('已复制')
                } catch {
                  tell('请选中代码手动复制')
                }
              }}
            >
              <Clipboard size={14} />
              {copied || '复制书签代码'}
            </button>
          </details>
          {toggle('indexed', '提取原句到整理成果')}
          {error && (
            <p className="warn" role="alert">
              {error}
            </p>
          )}
          <footer>
            <button className="btn primary" disabled={running || !url.trim() || !text.trim()}>
              <Globe2 size={16} />
              {running ? '正在保存…' : '保存网页摘录'}
            </button>
          </footer>
        </form>
      ) : (
        <>
          {children}
          <div className="ip-settings">
            <strong>
              <ScanText size={16} />
              本机处理
            </strong>
            {toggle('indexed', '自动提取原句，可在治理中心撤销')}
            {toggle(
              'ocr',
              db.media.ocr ? '识别图片与 PDF 扫描页中的文字' : '图片仅存原件 · 本机未启用 OCR',
              db.media.ocr,
            )}
            {toggle('article', '导入 HTML 时只提取网页正文')}
            <small>
              {db.media.voice
                ? '已支持本机录音转写 · 单条不超过 30 分钟'
                : '录音转写需要 voice 扩展及本机 Whisper 模型'}
            </small>
          </div>
          {footer}
        </>
      )}
    </section>
  )
}
