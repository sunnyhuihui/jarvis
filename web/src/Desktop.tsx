import { useEffect, useRef, useState } from 'react'
import {
  AppWindow,
  ArrowUp,
  ArrowDown,
  Image as ImageIcon,
  ScanText,
  ListChecks,
  ShieldCheck,
  X,
  Plus,
  ArrowRight,
  Check,
  FolderOpen,
  SunMoon,
  Moon,
  Search,
  Sun,
  Columns2,
} from 'lucide-react'
import {
  apps,
  folders,
  macPayload,
  maxSteps,
  readingDraft,
  pictureDraft,
  type MacIntent,
  type MacCommand,
} from './intent'
import { Dialog } from './shared'

const options = {
  system: ['跟随系统', SunMoon],
  light: ['浅色', Sun],
  dark: ['夜间', Moon],
} as const
type Theme = keyof typeof options
const pref = 'jarvis.theme'

function preference(): Theme {
  let value = document.documentElement.dataset.appearance
  try {
    value ||= localStorage.getItem(pref) || undefined
  } catch {
    /* optional */
  }
  return value === 'light' || value === 'dark' ? value : 'system'
}

function apply(theme: Theme) {
  const root = document.documentElement
  root.dataset.appearance = theme
  root.dataset.theme =
    theme === 'system'
      ? matchMedia('(prefers-color-scheme: dark)').matches
        ? 'dark'
        : 'light'
      : theme
  document
    .querySelector('meta[name="theme-color"]')
    ?.setAttribute('content', root.dataset.theme === 'dark' ? '#191b20' : '#fafaf8')
}
apply(preference())

export function ThemeButton() {
  const [theme, setTheme] = useState(preference)
  const [menu, show] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!menu) return
    const outside = (e: PointerEvent) => {
      if (!ref.current?.contains(e.target as Node)) show(false)
    }
    document.addEventListener('pointerdown', outside)
    return () => document.removeEventListener('pointerdown', outside)
  }, [menu])
  useEffect(() => {
    apply(theme)
    const media = matchMedia('(prefers-color-scheme: dark)')
    const refresh = () => apply(theme)
    media.addEventListener('change', refresh)
    return () => media.removeEventListener('change', refresh)
  }, [theme])
  const [label, Icon] = options[theme]
  return (
    <div
      ref={ref}
      className="appearance"
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget)) show(false)
      }}
      onKeyDown={(e) => {
        if (e.key === 'Escape') show(false)
      }}
    >
      <button
        type="button"
        className="icon"
        aria-label="外观"
        aria-expanded={menu}
        title={'外观 · ' + label}
        onClick={() => show(!menu)}
      >
        <Icon size={17} />
      </button>
      {menu && (
        <div className="popup">
          {(Object.keys(options) as Theme[]).map((key) => {
            const [name, Glyph] = options[key]
            return (
              <button
                key={key}
                aria-pressed={key === theme}
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => {
                  apply(key)
                  setTheme(key)
                  try {
                    localStorage.setItem(pref, key)
                  } catch {
                    /* private session */
                  }
                  window.dispatchEvent(new Event('jarvis-appearance'))
                  show(false)
                }}
              >
                <Glyph size={16} />
                {name}
                {key === theme && <Check size={14} />}
              </button>
            )
          })}
        </div>
      )}
    </div>
  )
}

export function isDesktop() {
  return document.documentElement.dataset.native === 'mac'
}

const actions = {
  open: ['打开应用', AppWindow],
  folder: ['打开文件夹', FolderOpen],
  tile: ['并排窗口', Columns2],
  find: ['查找文件', Search],
} as const
type Action = MacIntent['action']
const stopMac = () => window.dispatchEvent(new Event('jarvis-stop-mac'))
function stepName({ action, target }: MacIntent) {
  const options: Record<string, string> = action === 'folder' ? folders : apps
  if (action === 'find')
    return target.trim() ? '查找文件「' + target.trim() + '」' : '输入文件关键词'
  const name = options[target]
  if (!name) return action === 'folder' ? '选择文件夹' : '选择应用'
  if (action === 'folder' && target !== 'vault') return '打开' + name + '文件夹'
  return action === 'tile' ? '将 Jarvis 和 ' + name + ' 并排' : '打开' + name
}

export function MacPanel({
  intent,
  close,
  success,
  batch,
  ask,
}: {
  intent: MacCommand
  close: () => void
  success: (message: string) => void
  batch: (text: string) => void
  ask?: (draft: string, image?: File) => void
}) {
  const desktop = isDesktop()
  const picker = document.documentElement.dataset.windowPicker === 'yes'
  const [reading, read] = useState(!Array.isArray(intent))
  const [picture, attach] = useState(intent === 'picture')
  const [steps, setSteps] = useState<MacIntent[]>(
    Array.isArray(intent) ? intent : [{ action: 'open', target: '' }],
  )
  const [index, select] = useState(0)
  const [busy, wait] = useState(false)
  const [message, tell] = useState('')
  const [pending, defer] = useState<{ draft: string; image?: File }>()
  const active = useRef<HTMLLIElement>(null)
  const { action, target } = steps[index]
  const options: Record<string, string> = action === 'folder' ? folders : apps
  const payload = macPayload(steps)
  const start = () => {
    wait(true)
    tell('')
  }
  function update(next: MacIntent) {
    setSteps(steps.map((step, i) => (i === index ? next : step)))
    tell('')
  }
  function move(from: number, to: number) {
    const copy = steps.slice()
    copy.splice(to, 0, ...copy.splice(from, 1))
    setSteps(copy)
    select(to)
    tell('')
  }
  useEffect(() => {
    active.current?.scrollIntoView({ block: 'nearest' })
  }, [index, steps.length, reading])
  useEffect(
    () => () => {
      stopMac()
    },
    [],
  )
  useEffect(() => {
    if (!busy) return
    function done(e: Event) {
      const result = (e as CustomEvent<{ ok: boolean; message: string }>).detail
      wait(false)
      if (result.ok) success(result.message)
      else tell(result.message)
    }
    function draft(e: Event) {
      const { destination, text } = (e as CustomEvent<{ destination: string; text: string }>).detail
      wait(false)
      if (!destination) return tell(text)
      if (!picture && destination === 'batch') return batch(text)
      const value =
        picture && destination === 'picture'
          ? pictureDraft(text)
          : !picture && destination === 'chat'
            ? { draft: readingDraft(text), image: undefined }
            : null
      if (!value) return tell('无法读取所选内容，请重新选择。')
      if (ask) ask(value.draft, value.image)
      else defer(value)
    }
    const name = reading ? 'jarvis-reading' : 'jarvis-mac-result'
    const handler = reading ? draft : done
    window.addEventListener(name, handler)
    return () => window.removeEventListener(name, handler)
  }, [success, busy, reading, ask, batch, picture])
  function dismiss() {
    if (busy) stopMac()
    else close()
  }
  return (
    <Dialog title="操作 Mac" close={dismiss} classes="mac-panel">
      <div className="mac-modes">
        <button
          disabled={busy || !!pending}
          aria-pressed={!reading}
          onClick={() => {
            read(false)
            tell('')
          }}
        >
          <ListChecks size={16} />
          动作组合
        </button>
        <button
          disabled={busy}
          aria-pressed={reading}
          onClick={() => {
            read(true)
            tell('')
          }}
        >
          <ScanText size={16} />
          窗口与截图
        </button>
      </div>
      {reading ? (
        <div className="mac-read">
          <div className="mac-intake">
            <strong>取用方式</strong>
            <div>
              <button
                disabled={busy || !!pending}
                aria-pressed={!picture}
                onClick={() => {
                  attach(false)
                  tell('')
                }}
              >
                只取文字
              </button>
              <button
                disabled={busy || !!pending}
                aria-pressed={picture}
                onClick={() => {
                  attach(true)
                  tell('')
                }}
              >
                带图提问
              </button>
            </div>
          </div>
          <p>
            {picture
              ? '先在 Mac 上预览整个画面。确认后将它作为一张图片附在问答草稿里。'
              : '在这台 Mac 上识别一次。你可以先编辑全文，也可以只选中其中几行。'}
          </p>
          <div className="mac-sources">
            <button
              data-host="read-window"
              aria-label="选择一个窗口"
              aria-describedby="window-support"
              data-target={picture ? 'picture' : ''}
              disabled={!desktop || !picker || busy || !!pending}
              onClick={start}
            >
              <AppWindow size={23} />
              <strong>选择一个窗口</strong>
              <span id="window-support">
                {picker ? '通过系统选择，只取一帧' : '需要 macOS 14 或更高版本'}
              </span>
            </button>
            <button
              data-host="read-image"
              data-target={picture ? 'picture' : ''}
              aria-label="选择一张截图"
              aria-describedby="image-support"
              disabled={!desktop || busy || !!pending}
              onClick={start}
            >
              <ImageIcon size={23} />
              <strong>选择一张截图</strong>
              <span id="image-support">PNG、JPEG、HEIC 等 · 20 MB 以内</span>
            </button>
          </div>
          <div className="mac-preview">
            <strong>
              <ShieldCheck size={16} />
              {picture ? '先检查画面中的隐私信息' : '由你决定哪些文字可以带回'}
            </strong>
            <p>
              {picture
                ? '图像会在本机暂存。支持视觉的模型才能看图，发送前请核对图片选项和接收方。发送后，图片可能保存在会话历史中。'
                : '在核对窗口选择「提取为待办」或「放入问答框」。只会生成草稿，原图不会入库。发给外部模型前请检查隐私信息。'}
            </p>
          </div>
          {busy && <p role="status">正在等待选择、识别或核对文字…</p>}
          {pending && (
            <p role="status">
              {ask ? '问答已就绪，可以放入草稿。' : '问答正在运行，稍后可接着填写草稿。'}
            </p>
          )}
        </div>
      ) : (
        <>
          <div className="mac-layout">
            <div className="mac-overview">
              <div className="mac-order">
                <strong>
                  执行顺序{' '}
                  <small>
                    {steps.length} / {maxSteps}
                  </small>
                </strong>
                <button
                  className="textbtn"
                  disabled={busy || !payload || steps.length >= maxSteps}
                  onClick={() => {
                    select(steps.length)
                    setSteps([...steps, { action: 'open', target: '' }])
                    tell('')
                  }}
                >
                  <Plus size={15} />
                  添加一步
                </button>
              </div>
              <ol className="mac-steps">
                {steps.map((step, i) => (
                  <li
                    key={i}
                    ref={index === i ? active : undefined}
                    className={i === index ? 'selected' : ''}
                  >
                    <button
                      disabled={busy}
                      className="mac-step"
                      aria-pressed={index === i}
                      onClick={() => select(i)}
                      title={stepName(step)}
                    >
                      <span>{i + 1}</span>
                      <bdi>{stepName(step)}</bdi>
                    </button>
                    {steps.length > 1 && (
                      <>
                        <button
                          className="icon"
                          disabled={!i || busy}
                          aria-label={`上移第 ${i + 1} 步`}
                          onClick={() => move(i, i - 1)}
                        >
                          <ArrowUp size={15} />
                        </button>
                        <button
                          className="icon"
                          disabled={i === steps.length - 1 || busy}
                          aria-label={`下移第 ${i + 1} 步`}
                          onClick={() => move(i, i + 1)}
                        >
                          <ArrowDown size={15} />
                        </button>
                        <button
                          className="icon"
                          disabled={busy}
                          aria-label={`删除第 ${i + 1} 步`}
                          onClick={() => {
                            setSteps(steps.filter((_, n) => i !== n))
                            select(i < index ? index - 1 : Math.min(index, steps.length - 2))
                            tell('')
                          }}
                        >
                          <X size={15} />
                        </button>
                      </>
                    )}
                  </li>
                ))}
              </ol>
              {steps.length === 1 && (
                <small>可以在个人助理或问答里直接说「打开日历，然后打开下载文件夹」。</small>
              )}
            </div>
            <fieldset className="mac-editor" disabled={busy}>
              <legend>编辑第 {index + 1} 步</legend>
              <div className="mac-kinds">
                {(Object.keys(actions) as Action[]).map((key) => {
                  const [label, Icon] = actions[key]
                  return (
                    <button
                      key={key}
                      aria-pressed={action === key}
                      onClick={() => {
                        if (action !== key) update({ action: key, target: '' })
                      }}
                    >
                      <Icon size={17} />
                      {label}
                    </button>
                  )
                })}
              </div>
              {action === 'find' ? (
                <input
                  aria-label="文件关键词"
                  autoFocus
                  value={target}
                  maxLength={80}
                  placeholder="交给系统搜索的文件名或关键词"
                  onChange={(e) => update({ action, target: e.target.value })}
                />
              ) : (
                <div className="mac-targets">
                  {Object.entries(options).map(([id, name]) => (
                    <button
                      key={id}
                      aria-pressed={id === target}
                      onClick={() => update({ action, target: id })}
                    >
                      {name}
                      {id === target && <Check size={14} />}
                    </button>
                  ))}
                </div>
              )}
            </fieldset>
          </div>
          {steps.some((step) => step.action === 'tile') && (
            <p>并排窗口需要开启辅助功能，左侧为 Jarvis，右侧为所选应用。</p>
          )}
          {desktop && (
            <p>
              {steps.length > 1
                ? '确认后按顺序执行。在浮窗点「停止」可取消后续步骤，已请求的操作无法撤销。'
                : '点击确认后，macOS 会再次列出本次操作。'}
            </p>
          )}
        </>
      )}
      {!desktop && <p>网页仅供预览。请在 Jarvis 的 Mac 桌面版执行操作。</p>}
      {message && <p role="alert">{message}</p>}
      <footer>
        <button className="btn" onClick={dismiss}>
          {busy ? '停止' : '取消'}
        </button>
        {reading ? (
          pending && (
            <button
              className="btn primary"
              disabled={!ask}
              onClick={() => ask?.(pending.draft, pending.image)}
            >
              放入问答草稿
            </button>
          )
        ) : (
          <button
            type="button"
            className="btn primary"
            disabled={busy || !desktop || !payload}
            data-host="sequence"
            data-target={payload}
            onClick={start}
          >
            {busy
              ? '等待确认或执行…'
              : steps.length > 1
                ? '在 Mac 上确认 ' + steps.length + ' 步'
                : '在 Mac 上确认'}{' '}
            <ArrowRight size={15} />
          </button>
        )}
      </footer>
    </Dialog>
  )
}
