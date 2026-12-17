import { useEffect, useRef, useState } from 'react'
import { api, err, request } from './shared'
import type { ModelStatus, Clients } from './ModelSettings'
import { useChatFiles, type ChatFile } from './useChatFiles'

export type Citation = {
  id: string
  title: string
  excerpt: string
  sha256?: string
  reason?: string
  via?: string
  file?: boolean
  file_number?: number
  file_location?: string
  picture?: { id: string; sha256: string }
  pictures?: { id: string; sha256: string }[]
  truncated?: boolean
  offset?: number
}
export type Answer = {
  mode: string
  answer: string
  provider?: string
  model?: string
  effort?: string
  warning?: string
  citations: Citation[]
  cited?: number[]
  related?: Citation[]
  files?: ChatFile[]
  comparison?: {
    name: string
    different: boolean
    items: { ref: number; value: string; quote: string; offset: number; location: string }[]
  }[]
  vision?: boolean
  vision_attempted?: boolean
}
type Turn = { question: string; result: Answer }
export type Summary = {
  id: string
  title: string
  count: number
  updated: string
  attachments?: { name: string; size: number }[]
}
type Conversation = Summary & { turns: Turn[] }
type StreamEvent =
  | ({ type: 'sources' } & Omit<Answer, 'answer'>)
  | { type: 'delta'; text: string }
  | { type: 'error'; message: string }
  | { type: 'done'; conversation?: string; notice?: string; result: Answer }

export const names: Record<string, string> = {
  extract: '本地摘录',
  local: '本机',
  codex: 'Codex',
  workbuddy: 'WorkBuddy',
  deepseek: 'DeepSeek',
}
const extract = { provider: 'extract', model: '' }
type Choice = typeof extract
type Preference = { selected?: Choice; levels: Record<string, string>; strict: boolean }
const initial: Preference = { levels: {}, strict: false }
const keyFor = (id: string) => 'jarvis.chat.' + id
function preferences(id?: string): Preference {
  if (id)
    try {
      const saved = JSON.parse(localStorage.getItem(keyFor(id)) || 'null')
      if (
        saved &&
        typeof saved.strict === 'boolean' &&
        saved.levels &&
        typeof saved.levels === 'object'
      )
        return saved
    } catch {
      /* Private browser storage is optional. */
    }
  return initial
}

export function modelName(provider: string, model: string, clients: Clients) {
  if (!model) return names[provider]
  if (provider === 'deepseek')
    return model
      .replace(/^deepseek-/, 'DeepSeek ')
      .replace('v4-pro', 'V4 Pro')
      .replace('flash', 'Flash')
  const label = clients[provider as keyof Clients]?.labels?.[model] || model
  return provider === 'codex' ? label.replace(/^(GPT-[\d.]+)-/i, '$1 ') : label
}
export const effortName = (value: string) =>
  (
    ({
      none: '关闭',
      minimal: '极低',
      low: '低',
      medium: '中',
      high: '高',
      xhigh: '极高',
      max: 'Max',
      ultra: 'Ultra',
      persistent: 'Persistent',
    }) as Record<string, string>
  )[value] || value

async function* events(response: Response): AsyncGenerator<StreamEvent> {
  if (!response.body) throw Error('未收到回答')
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  try {
    while (true) {
      const { value, done } = await reader.read()
      if (done) throw Error('回答中断，请重试')
      const lines = (buffer + value).split('\n')
      buffer = lines.pop()!
      for (const line of lines) if (line) yield JSON.parse(line)
    }
  } finally {
    await reader.cancel().catch(() => {})
  }
}

export function useChat(persistent: boolean, configuring: boolean) {
  const [settings, configure] = useState<ModelStatus>()
  const [clients, connect] = useState<Clients>({})
  const [checking, check] = useState('')
  const [checkError, setCheckError] = useState('')
  const [prefs, select] = useState<Preference>(initial)
  const { selected } = prefs
  const [draft, write] = useState('')
  const [turns, show] = useState<Turn[]>([])
  const [id, identify] = useState<string>()
  const [savedCount, setCount] = useState(0)
  const [title, rename] = useState('')
  const [busy, wait] = useState(false)
  const [loading, load] = useState(false)
  const [notice, warn] = useState('')
  const [active, focus] = useState(-1)
  const files = useChatFiles()
  const dirty = !busy && !!(draft.trim() || files.items.length)
  useEffect(() => {
    if (!dirty) return
    const remind = (event: BeforeUnloadEvent) => {
      event.preventDefault()
      event.returnValue = true
    }
    window.addEventListener('beforeunload', remind)
    return () => window.removeEventListener('beforeunload', remind)
  }, [dirty])
  const [refs, showRefs] = useState<boolean>()
  const [wide, resize] = useState(() => matchMedia('(min-width: 1001px)').matches)
  useEffect(() => {
    const media = matchMedia('(min-width: 1001px)')
    const change = () => {
      resize(media.matches)
      showRefs(undefined)
    }
    media.addEventListener('change', change)
    return () => media.removeEventListener('change', change)
  }, [])
  const [visionChoice, setVision] = useState<boolean>()
  const running = useRef<AbortController | null>(null)
  const revision = useRef(0)
  useEffect(() => {
    if (configuring) return
    setCheckError('')
    let ignore = false
    api<ModelStatus>('models')
      .then((s) => {
        if (!ignore) {
          configure(s)
          if (s.vault_id) select(preferences(s.vault_id))
        }
      })
      .catch(() => {
        if (!ignore) configure(undefined)
      })
    let timer: ReturnType<typeof setTimeout>
    async function refreshClients() {
      try {
        const next = await api<Clients>('models/clients')
        if (ignore) return
        connect(next)
        if (Object.values(next).some((client) => client.pending))
          timer = setTimeout(refreshClients, 2000)
      } catch {
        if (!ignore) connect({})
      }
    }
    if (persistent) refreshClients()
    return () => {
      ignore = true
      clearTimeout(timer)
    }
  }, [configuring, persistent])

  const options = [extract]
  if (settings?.local_model) options.push({ provider: 'local', model: settings.local_model })
  if (settings?.cloud_enabled)
    for (const model of settings.cloud_models) options.push({ provider: 'deepseek', model })
  for (const [provider, client] of Object.entries(clients))
    if (client.authorized && client.can_prompt !== false)
      for (const model of client.models) options.push({ provider, model })
  const preferred = settings?.cloud_enabled
    ? { provider: 'deepseek', model: settings.cloud_model }
    : { provider: 'local', model: settings?.local_model }
  const choice = selected
    ? options.find((o) => o.model === selected.model && o.provider === selected.provider) || extract
    : options.find((o) => o.provider === preferred.provider && o.model === preferred.model) ||
      extract
  const remote = !['extract', 'local'].includes(choice.provider)
  const client = clients[choice.provider as keyof Clients]
  const canVision = choice.provider === 'local' || !!client?.vision?.includes(choice.model)
  const vision = files.hasImages && canVision && (visionChoice ?? choice.provider === 'codex')
  const levels =
    choice.provider === 'deepseek'
      ? ['none', 'low', 'high', 'max']
      : client?.efforts?.[choice.model] || []
  const defaultLevel = client?.defaults?.[choice.model] || levels[0] || ''
  const key = choice.provider + ':' + choice.model
  const effort = levels.includes(prefs.levels[key]) ? prefs.levels[key] : defaultLevel

  function remember(next: Preference) {
    select(next)
    if (settings?.vault_id)
      try {
        localStorage.setItem(keyFor(settings.vault_id), JSON.stringify(next))
      } catch {
        /* Use session state. */
      }
  }

  function choose(option: Choice) {
    setVision(undefined)
    remember({ ...prefs, selected: option })
    setCheckError('')
  }

  async function detect(provider: keyof Clients) {
    check(provider)
    setCheckError('')
    try {
      const row = await api<NonNullable<Clients[typeof provider]>>('models/clients', {
        provider,
        action: 'check',
      })
      connect((current) => ({ ...current, [provider]: row }))
      if (row.authorized && row.models.length) {
        choose({
          provider,
          model:
            selected?.provider === provider && row.models.includes(selected.model)
              ? selected.model
              : row.models[0],
        })
        return true
      }
      setCheckError(names[provider] + ' · ' + row.message)
    } catch (e) {
      setCheckError(err(e))
    } finally {
      check('')
    }
    return false
  }

  function reset(text = '') {
    revision.current++
    running.current?.abort()
    running.current = null
    wait(false)
    load(false)
    show([])
    files.clear(true)
    showRefs(undefined)
    setVision(undefined)
    focus(-1)
    identify(undefined)
    setCount(0)
    rename('')
    warn('')
    write(text)
  }

  async function restore(uid: string) {
    reset()
    const ticket = revision.current
    load(true)
    try {
      const chat = await api<Conversation>('conversations/' + uid)
      if (ticket !== revision.current) return
      identify(chat.id)
      setCount(chat.count)
      rename(chat.title)
      show(chat.turns)
      focus(chat.turns.length - 1)
    } catch {
      if (ticket === revision.current) warn('无法打开该会话，请在历史会话中检查。')
    } finally {
      if (ticket === revision.current) load(false)
    }
  }

  const outgoing = {
    query: draft.trim() || (files.ready.length ? '请提炼这些附件的主要内容。' : ''),
    ...choice,
    effort,
    files: files.ready.map((file) => file.id),
    include_notes: !!files.ready.length && files.combine,
    vision,
    conversation: id,
  }
  async function send(start: boolean, token?: string) {
    const attached = files.ready
    const question = outgoing.query
    if (running.current || loading || checking || !question || files.blocked) return
    if (remote && attached.length && !token) return
    const controller = new AbortController()
    running.current = controller
    const prior = start ? [] : turns
    const conversation = start ? undefined : id
    const ticket = ++revision.current
    if (!prior.length) {
      identify(undefined)
      setCount(0)
      rename(question.slice(0, 64))
    }
    write('')
    warn('')
    if (refs) showRefs(undefined)
    wait(true)
    focus(prior.length)
    let result: Answer = { mode: 'search', answer: '', citations: [], files: attached, vision }
    const render = () => show([...prior, { question, result }])
    render()
    try {
      const response = await request(
        'ask/stream',
        {
          ...outgoing,
          allow_general: choice.provider !== 'extract' && !prefs.strict,
          allow_cloud: remote,
          allow_files: !!token,
          preview_token: token,
          save: persistent,
          conversation,
          count: start ? 0 : savedCount,
          previous_question: persistent ? '' : prior.at(-1)?.question || '',
        },
        'POST',
        controller.signal,
      )
      for await (const event of events(response)) {
        if (ticket !== revision.current) return
        controller.signal.throwIfAborted()
        if (event.type === 'error') throw Error(event.message)
        if (event.type === 'sources') result = { ...result, ...event }
        if (event.type === 'delta') result = { ...result, answer: result.answer + event.text }
        if (event.type === 'done') {
          result = event.result
          files.sent(attached, !!event.conversation)
          setVision(undefined)
          render()
          if (choice.provider === 'workbuddy' || choice.provider === 'codex') {
            api<Clients>('models/clients')
              .then((next) => {
                if (ticket === revision.current) connect(next)
              })
              .catch(() => {})
          }
          if (event.notice) warn(event.notice)
          if (event.conversation) {
            identify(event.conversation)
            setCount((count) => count + 1)
            if (location.hash === '#chat')
              history.replaceState(null, '', '#chat/' + event.conversation)
          }
          return
        }
        render()
      }
    } catch (error) {
      if (ticket !== revision.current) return
      show(prior)
      if (!prior.length) rename('')
      focus(prior.length - 1)
      write(question)
      warn(controller.signal.aborted ? '已停止回答' : err(error))
    } finally {
      if (ticket === revision.current) {
        running.current = null
        wait(false)
      }
    }
  }

  return {
    options,
    clients,
    checking,
    detect,
    choice,
    choose,
    levels,
    effort,
    defaultLevel,
    strict: prefs.strict,
    setEffort: (level: string) => remember({ ...prefs, levels: { ...prefs.levels, [key]: level } }),
    setStrict: (strict: boolean) => remember({ ...prefs, strict }),
    remote,
    dirty,
    draft,
    write,
    turns,
    id,
    title,
    rename,
    busy,
    loading,
    notice,
    active,
    focus,
    files,
    outgoing,
    refs: refs ?? (wide && !!turns[active]?.result.citations.length),
    showRefs,
    vision,
    canVision,
    setVision,
    reset,
    restore,
    send,
    stop: () => running.current?.abort(),
    persistent,
    configWarning:
      checkError ||
      settings?.warning ||
      (selected && choice === extract && selected.provider !== 'extract'
        ? '上次选择的模型暂不可用，当前仅显示本地摘录。请重新选择模型或检测授权。'
        : ''),
  }
}
export type Chat = ReturnType<typeof useChat>
