import { useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import {
  Check,
  ChevronDown,
  Search,
  Settings2,
  LoaderCircle,
  LogIn,
  Zap,
  BookOpenCheck,
} from 'lucide-react'
import { ModelLogo } from './ModelLogo'
import { names, modelName, effortName, type Chat } from './useChat'
import './model-picker.css'

const providers = ['codex', 'workbuddy', 'deepseek', 'local', 'extract'] as const
export function ModelPicker({ chat, settings }: { chat: Chat; settings: () => void }) {
  const [tab, show] = useState<'models' | 'levels'>()
  const [filter, search] = useState('')
  const [group, groupBy] = useState('')
  const root = useRef<HTMLDivElement>(null)
  const menu = useRef<HTMLDivElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const levelButton = useRef<HTMLButtonElement>(null)
  const { choice, clients, levels, effort, busy, checking } = chat
  const title = modelName(choice.provider, choice.model, clients)
  const modelTitle = (o: typeof choice) => modelName(o.provider, o.model, clients)
  const matches = (s: string) => s.toLowerCase().includes(filter.trim().toLowerCase())
  const options = chat.options.filter(
    (o) =>
      (!group || o.provider === group || (group === 'local' && o.provider === 'extract')) &&
      matches(names[o.provider] + ' ' + modelTitle(o) + ' ' + o.model),
  )
  const disabled = busy || !!checking
  function dismiss(restore = true) {
    if (restore) (tab === 'levels' ? levelButton : trigger).current?.focus()
    show(undefined)
    search('')
  }
  useLayoutEffect(() => {
    if (!tab) return
    const panel = menu.current!
    const position = () => {
      const box = root.current!.getBoundingClientRect()
      const margin = document.documentElement.dataset.native ? 60 : 12
      const bottom = Math.max(
        12,
        Math.min(window.innerHeight - box.top + 10, window.innerHeight - margin - 355),
      )
      panel.style.left =
        Math.max(12, Math.min(window.innerWidth - 12 - panel.offsetWidth, box.left)) + 'px'
      panel.style.bottom = bottom + 'px'
      panel.style.maxHeight = Math.min(482, window.innerHeight - bottom - margin) + 'px'
    }
    const outside = (e: Event) => {
      if (!root.current?.contains(e.target as Node) && !panel.contains(e.target as Node)) {
        show(undefined)
        search('')
      }
    }
    position()
    const active = panel.querySelector<HTMLElement>('[role="radio"][aria-checked="true"]')
    active?.scrollIntoView({ block: 'nearest' })
    if (tab === 'levels') active?.focus({ preventScroll: true })
    else if (!window.matchMedia('(pointer:coarse)').matches)
      panel.querySelector('input')?.focus({ preventScroll: true })
    document.addEventListener('pointerdown', outside)
    document.addEventListener('focusin', outside)
    window.addEventListener('resize', position)
    return () => {
      document.removeEventListener('pointerdown', outside)
      document.removeEventListener('focusin', outside)
      window.removeEventListener('resize', position)
    }
  }, [tab])
  function switchTo(view: 'models' | 'levels') {
    if (tab === view) dismiss()
    else {
      groupBy('')
      search('')
      show(view)
    }
  }
  const index = levels.indexOf(effort)
  return (
    <div
      className="model-picker"
      ref={root}
      onKeyDown={(e) => {
        if (!tab) return
        if (e.key === 'Escape') {
          e.stopPropagation()
          e.preventDefault()
          dismiss()
        }
        if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
          const rows = Array.from(
            menu.current!.querySelectorAll<HTMLButtonElement>(
              'button:not(:disabled):not([data-filter])',
            ),
          )
          if (!rows.length) return
          e.stopPropagation()
          e.preventDefault()
          const current = rows.indexOf(document.activeElement as HTMLButtonElement)
          rows[
            current < 0
              ? e.key === 'ArrowDown'
                ? 0
                : rows.length - 1
              : (current + (e.key === 'ArrowDown' ? 1 : -1) + rows.length) % rows.length
          ].focus()
        }
      }}
    >
      <button
        type="button"
        ref={trigger}
        className="pick-trigger"
        aria-label="选择问答模型"
        title={names[choice.provider] + ' · ' + title}
        aria-haspopup="dialog"
        aria-expanded={tab === 'models'}
        disabled={disabled}
        onClick={() => switchTo('models')}
      >
        {checking ? (
          <LoaderCircle size={16} className="picker-spin" />
        ) : (
          <ModelLogo {...choice} model={title} size={17} />
        )}
        <span>{checking ? '检测 ' + names[checking] + '…' : title}</span>
        <ChevronDown size={13} />
      </button>
      {levels.length > 0 && !checking && (
        <button
          type="button"
          ref={levelButton}
          className="level-trigger"
          disabled={disabled}
          aria-label={'思考等级 · ' + effortName(effort)}
          aria-haspopup="dialog"
          aria-expanded={tab === 'levels'}
          title="调整思考等级"
          onClick={() => switchTo('levels')}
        >
          <i aria-hidden>
            {[0, 1, 2, 3].map((n) => (
              <b
                key={n}
                style={{
                  height: 5 + n * 2,
                  opacity: n <= Math.round((index * 3) / Math.max(1, levels.length - 1)) ? 1 : 0.26,
                }}
              />
            ))}
          </i>
          {effort === 'none' ? '不思考' : effortName(effort)}
        </button>
      )}
      {tab &&
        createPortal(
          <div
            ref={menu}
            className={'model-menu ' + tab}
            role="dialog"
            aria-label={tab === 'models' ? '切换模型' : '调整思考等级'}
            onKeyDown={(e) => {
              if (
                e.key === 'Enter' &&
                !e.nativeEvent.isComposing &&
                e.keyCode !== 229 &&
                e.target instanceof HTMLInputElement
              ) {
                e.preventDefault()
                menu.current?.querySelector<HTMLButtonElement>('.model-row:not(:disabled)')?.click()
              }
            }}
          >
            {tab === 'models' ? (
              <>
                <label className="model-search">
                  <Search size={16} />
                  <input
                    aria-label="搜索模型"
                    placeholder="搜索模型或厂商"
                    value={filter}
                    onChange={(e) => {
                      groupBy('')
                      search(e.target.value)
                    }}
                  />
                </label>
                {chat.persistent && (
                  <div className="model-filters">
                    {['', 'codex', 'workbuddy', 'deepseek', 'local'].map((id) => {
                      if (id === 'deepseek' && !chat.options.some((o) => o.provider === id))
                        return null
                      if ((id === 'codex' || id === 'workbuddy') && !clients[id]?.installed)
                        return null
                      return (
                        <button
                          type="button"
                          data-filter
                          key={id}
                          aria-pressed={group === id}
                          onClick={() => {
                            groupBy(id)
                            search('')
                          }}
                        >
                          {id === '' ? '全部' : id === 'local' ? '本地' : names[id]}
                        </button>
                      )
                    })}
                  </div>
                )}
                <div className="model-rows" key={group}>
                  {providers.map((provider) => {
                    const client =
                      provider === 'codex' || provider === 'workbuddy'
                        ? clients[provider]
                        : undefined
                    const rows = options.filter((o) => o.provider === provider)
                    const connect =
                      client?.installed &&
                      (!client.authorized || !client.models.length) &&
                      (!group || group === provider) &&
                      matches(names[provider])
                    if (!rows.length && !connect) return null
                    return (
                      <div key={provider} role="radiogroup" aria-label={names[provider]}>
                        {provider !== 'extract' && (
                          <div className="model-group">
                            {provider === 'workbuddy' && (
                              <ModelLogo provider={provider} size={14} />
                            )}
                            {names[provider]}
                            {client?.authorized && <small>{client.models.length}</small>}
                          </div>
                        )}
                        {rows.map((o) => (
                          <button
                            key={o.model}
                            type="button"
                            role="radio"
                            aria-checked={choice === o}
                            className="model-row"
                            title={o.model || names[provider]}
                            onClick={() => {
                              chat.choose(o)
                              dismiss()
                            }}
                          >
                            <ModelLogo provider={provider} model={modelTitle(o)} />
                            <span>{modelTitle(o)}</span>
                            {client?.vision?.includes(o.model) && (
                              <small
                                className="vision-badge"
                                title={
                                  provider === 'workbuddy'
                                    ? '客户端支持发送图片，能否读图取决于模型'
                                    : '支持发送图片'
                                }
                              >
                                {provider === 'workbuddy' ? '可传图' : '看图'}
                              </small>
                            )}
                            {choice === o ? (
                              <Check className="picked" size={15} />
                            ) : (
                              o.provider === 'extract' && <small>不调用模型</small>
                            )}
                          </button>
                        ))}
                        {connect && (provider === 'codex' || provider === 'workbuddy') && (
                          <button
                            type="button"
                            className="model-row"
                            onClick={async () => {
                              dismiss()
                              if (
                                client.pending ||
                                client.can_prompt === false ||
                                !(await chat.detect(provider))
                              )
                                settings()
                            }}
                          >
                            <ModelLogo provider={provider} />
                            <span>
                              {client.pending
                                ? '查看授权进度'
                                : client.can_prompt === false
                                  ? '授权 ' + names[provider]
                                  : '连接 ' + names[provider]}
                            </span>
                            <LogIn size={15} />
                          </button>
                        )}
                      </div>
                    )
                  })}
                  {!options.length &&
                    !Object.entries(clients).some(
                      ([p, c]) =>
                        c.installed &&
                        (!c.authorized || !c.models.length) &&
                        (!group || group === p) &&
                        matches(names[p]),
                    ) && <p>没有匹配的模型</p>}
                </div>
                <footer>
                  {choice.provider !== 'extract' && (
                    <button
                      type="button"
                      role="switch"
                      aria-checked={chat.strict}
                      onClick={() => chat.setStrict(!chat.strict)}
                      title="开启后，缺少直接依据时只显示检索结果"
                    >
                      <BookOpenCheck size={16} />
                      仅依据笔记回答
                      <i />
                    </button>
                  )}
                  {chat.persistent && (
                    <button
                      type="button"
                      onClick={() => {
                        dismiss(false)
                        settings()
                      }}
                    >
                      <Settings2 size={16} />
                      模型与授权
                    </button>
                  )}
                </footer>
              </>
            ) : (
              <>
                <div className="level-head">
                  <Zap size={16} />
                  <strong>思考等级</strong>
                  <span>{title}</span>
                </div>
                <div className="level-scale" aria-hidden>
                  <div style={{ width: ((index + 1) * 100) / levels.length + '%' }} />
                </div>
                <div className="level-steps" role="radiogroup" aria-label="思考等级">
                  {levels.map((level, i) => (
                    <button
                      type="button"
                      key={level}
                      role="radio"
                      aria-checked={effort === level}
                      onClick={() => {
                        chat.setEffort(level)
                        dismiss()
                      }}
                    >
                      <i className="step-bars">
                        {levels.map((_, j) => (
                          <b key={j} style={{ height: 4 + j * 1.6, opacity: j <= i ? 1 : 0.22 }} />
                        ))}
                      </i>
                      {effortName(level)}
                      {level === chat.defaultLevel && <small>默认</small>}
                      {effort === level && <Check className="picked" size={15} />}
                    </button>
                  ))}
                </div>
                <p>更高等级可能需要更多时间和额度。</p>
              </>
            )}
          </div>,
          document.body,
        )}
    </div>
  )
}
