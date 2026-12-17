import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Cloud, Laptop, RefreshCw, Save, Trash2 } from 'lucide-react'
import { api, err, type Workspace } from './shared'
import { ModelLogo } from './ModelLogo'
import './models.css'

type Provider = 'deepseek' | 'local'
type Notice = { ok: boolean; message: string }
export type ModelStatus = {
  vault_id?: string
  cloud_enabled: boolean
  cloud_model: string
  cloud_models: string[]
  local_model: string
  local_port: number
  has_key: boolean
  key_storage: 'none' | 'keychain' | 'session'
  warning: string
}

export function ModelSettings({ db }: { db: Workspace }) {
  const [status, set] = useState<ModelStatus>()
  const [error, fail] = useState('')
  const [retry, reload] = useState(0)
  useEffect(() => {
    let ignore = false
    api<ModelStatus>('models')
      .then((data) => {
        if (!ignore) set(data)
      })
      .catch((e) => {
        if (!ignore) fail(err(e))
      })
    return () => {
      ignore = true
    }
  }, [retry])
  if (!status)
    return error ? (
      <div className="warn" role="alert">
        {error}{' '}
        <button
          onClick={() => {
            fail('')
            reload(retry + 1)
          }}
        >
          <RefreshCw size={14} />
          重试
        </button>
      </div>
    ) : (
      <div className="empty">正在读取问答设置…</div>
    )
  return <ModelForm settings={status} saved={set} readOnly={db.readOnly || db.demo} />
}

function ModelForm({
  settings,
  saved,
  readOnly,
}: {
  settings: ModelStatus
  saved: (status: ModelStatus) => void
  readOnly: boolean
}) {
  const [cloud, enable] = useState(settings.cloud_enabled)
  const [model, select] = useState(settings.cloud_model)
  const [local, setLocal] = useState(settings.local_model)
  const [port, setPort] = useState(String(settings.local_port))
  const [clear, remove] = useState(false)
  const keyField = useRef<HTMLInputElement>(null)
  const [hasInput, entered] = useState(false)
  const [busy, wait] = useState<Provider | 'save'>()
  const [notice, show] = useState<Notice>()
  const enabled = cloud && !clear
  const dirty =
    clear ||
    hasInput ||
    cloud !== settings.cloud_enabled ||
    model !== settings.cloud_model ||
    local.trim() !== settings.local_model ||
    Number(port) !== settings.local_port
  const enabling = enabled && !settings.cloud_enabled
  const needsKey = enabled && !settings.has_key && !hasInput
  const storage = {
    keychain: '已存入 macOS 钥匙串',
    session: '仅当前进程可用，重启后需重新填写',
    none: 'macOS 使用钥匙串，其他系统仅在当前进程保留密钥',
  }

  async function save(event: FormEvent) {
    event.preventDefault()
    if (busy || readOnly || !dirty || needsKey) return
    wait('save')
    show(undefined)
    const key = keyField.current?.value.trim() || ''
    try {
      const data = await api<ModelStatus>('models', {
        cloud_enabled: enabled,
        cloud_model: model,
        local_model: local.trim(),
        local_port: Number(port),
        api_key: clear ? '' : key,
        clear_key: clear,
      })
      saved(data)
      enable(data.cloud_enabled)
      setLocal(data.local_model)
      setPort(String(data.local_port))
      remove(false)
      show({ ok: true, message: clear ? '已清除密钥并关闭云端问答' : '问答设置已保存' })
    } catch (e) {
      const message = err(e)
      show({ ok: false, message: key && message.includes(key) ? '保存失败，请检查密钥' : message })
    } finally {
      if (keyField.current) keyField.current.value = ''
      entered(false)
      wait(undefined)
    }
  }

  async function test(provider: Provider) {
    if (busy || readOnly || dirty) return
    wait(provider)
    show(undefined)
    try {
      const result = await api<Notice>('models/test', { provider })
      show({
        ...result,
        message: result.ok
          ? (provider === 'deepseek' ? 'DeepSeek' : '本机') + ' · ' + result.message
          : result.message,
      })
    } catch (e) {
      show({ ok: false, message: err(e) })
    } finally {
      wait(undefined)
    }
  }

  return (
    <form
      className="gd-panel ms-form"
      onSubmit={save}
      onChange={() => show(undefined)}
      autoComplete="off"
    >
      <h2>问答模型</h2>
      <p>
        普通提问先检索当前知识库。没有直接依据时，可由模型通用回答，也可在模型菜单开启「仅依据笔记回答」。
        添加附件后默认只使用本轮附件，勾选「结合知识库」才会增加笔记摘录。发给外部模型前可逐项预览。
      </p>
      {readOnly && (
        <div className="gd-hint">当前仅可查看。请在可写的个人知识库中配置和测试模型。</div>
      )}
      {settings.warning && (
        <div className="warn" role="alert">
          {settings.warning}
        </div>
      )}
      <fieldset disabled={readOnly || !!busy}>
        <div className="gd-line">
          <h3>
            <Cloud /> DeepSeek
          </h3>
          {!readOnly && (
            <button
              type="button"
              className="textbtn"
              disabled={dirty || !settings.has_key}
              onClick={() => test('deepseek')}
            >
              {busy === 'deepseek' ? '正在测试…' : '测试 DeepSeek'}
            </button>
          )}
        </div>
        <div className="ms-fields">
          <label>
            云端模型
            <select value={model} onChange={(e) => select(e.target.value)}>
              {settings.cloud_models.map((id) => (
                <option key={id} value={id}>
                  {id}
                </option>
              ))}
            </select>
          </label>
          <label>
            API Key
            <input
              type="password"
              ref={keyField}
              spellCheck={false}
              autoComplete="off"
              maxLength={512}
              placeholder={
                clear
                  ? '保存后清除'
                  : settings.has_key
                    ? '已保存，留空保留原密钥'
                    : '填写 DeepSeek API Key'
              }
              disabled={clear}
              onChange={(e) => entered(!!e.target.value.trim())}
            />
          </label>
        </div>
        <div className="gd-line ms-storage">
          <small>
            {clear ? '保存后将清除密钥并关闭云端问答。' : storage[settings.key_storage]}
          </small>
          {!readOnly && settings.has_key && (
            <button
              type="button"
              className="textbtn bad"
              onClick={() => {
                remove(!clear)
                if (keyField.current) keyField.current.value = ''
                entered(false)
                show(undefined)
              }}
            >
              {!clear && <Trash2 size={14} />}
              {clear ? '撤销清除' : '清除密钥'}
            </button>
          )}
        </div>
        <label className="ms-consent">
          <input
            type="checkbox"
            checked={enabled}
            disabled={clear}
            onChange={(e) => enable(e.target.checked)}
          />
          <span>
            启用云端问答，允许将问题和最多 3 段笔记摘录（每段最多 280 字）发送给
            DeepSeek。另行确认的附件只发送文字。按 API 用量计费。
          </span>
        </label>
      </fieldset>
      <fieldset disabled={readOnly || !!busy}>
        <div className="gd-line">
          <h3>
            <Laptop /> 本机模型
          </h3>
          {!readOnly && (
            <button
              type="button"
              className="textbtn"
              disabled={dirty || !settings.local_model}
              onClick={() => test('local')}
            >
              {busy === 'local' ? '正在测试…' : '测试本机'}
            </button>
          )}
        </div>
        <div className="ms-fields ms-local">
          <label>
            模型 ID
            <input
              value={local}
              onChange={(e) => setLocal(e.target.value)}
              placeholder="例如 local-qwen，留空跳过"
              maxLength={160}
              spellCheck={false}
            />
          </label>
          <label>
            端口
            <input
              type="number"
              min={1}
              max={65535}
              value={port}
              required
              onChange={(e) => setPort(e.target.value)}
            />
          </label>
        </div>
        <small>请先启动兼容 OpenAI 的本机服务。Jarvis 仅连接 127.0.0.1。</small>
      </fieldset>
      {!readOnly && <ClientSettings />}
      {!readOnly && (
        <div className="ms-actions gd-line">
          <div role="status" aria-live="polite">
            {notice ? (
              <span className={notice.ok ? 'gd-ok' : 'bad'}>{notice.message}</span>
            ) : needsKey ? (
              '请填写 API Key 后再启用云端问答。'
            ) : (
              '测试使用已保存的设置，不发送笔记。'
            )}
          </div>
          <button type="submit" className="btn primary" disabled={!!busy || !dirty || needsKey}>
            <Save />
            {busy === 'save'
              ? '正在保存…'
              : clear
                ? '确认清除并保存'
                : enabling
                  ? '确认启用并保存'
                  : '保存设置'}
          </button>
        </div>
      )}
    </form>
  )
}

type ClientId = 'codex' | 'workbuddy'
type Client = {
  installed: boolean
  checked: boolean
  authorized: boolean
  can_prompt?: boolean | null
  independent?: boolean
  models: string[]
  vision?: string[]
  labels?: Record<string, string>
  efforts?: Record<string, string[]>
  defaults?: Record<string, string>
  message: string
  pending: boolean
  url: string
  code: string
}
export type Clients = Partial<Record<ClientId, Client>>

function ClientSettings() {
  const [clients, set] = useState<Clients>({})
  const [busy, wait] = useState<ClientId>()
  const [operation, current] = useState('')
  const [method, select] = useState('internal')
  const [error, fail] = useState('')
  const [copy, copied] = useState('')
  const [pollError, setPollError] = useState('')
  const section = useRef<HTMLDivElement>(null)
  const target =
    Object.entries(clients).find(([, c]) => c.pending) ||
    Object.entries(clients).find(([, c]) => c.checked && !c.authorized)
  const targetId = target?.[0]
  const hasUrl = !!target?.[1].url
  useEffect(() => {
    if (targetId)
      section.current
        ?.querySelector('[data-client="' + targetId + '"]')
        ?.scrollIntoView({ block: 'center' })
  }, [targetId, hasUrl])
  const pending = Object.values(clients).some((c) => c.pending)
  useEffect(() => {
    if (busy) return
    let stopped = false
    let timer: ReturnType<typeof setTimeout>
    async function poll() {
      try {
        const next = await api<Clients>('models/clients')
        if (stopped) return
        set(next)
        setPollError('')
        if (Object.values(next).some((c) => c.pending)) timer = setTimeout(poll, 1800)
      } catch (e) {
        if (!stopped) {
          setPollError('暂时无法读取授权进度，正在重试。' + err(e))
          timer = setTimeout(poll, 3500)
        }
      }
    }
    poll()
    return () => {
      stopped = true
      clearTimeout(timer)
    }
  }, [busy])

  async function act(provider: ClientId, action: 'login' | 'check' | 'cancel') {
    wait(provider)
    current(action)
    copied('')
    fail('')
    try {
      const client = await api<Client>('models/clients', { provider, action, method })
      set((current) => ({ ...current, [provider]: client }))
    } catch (e) {
      fail(err(e))
    } finally {
      wait(undefined)
    }
  }

  return (
    <div className="ms-clients" ref={section}>
      <h3>使用本机客户端账号</h3>
      <p>
        先检测登录状态，授权后可在提问框旁选模型。所选客户端会收到本次问题和最多 3
        段笔记摘录，使用对应账号的额度。支持图片输入时可选择发送压缩图片。WorkBuddy
        标注「可传图」时，识别能力取决于具体模型。
      </p>
      {(['codex', 'workbuddy'] as const).map((id) => {
        const client = clients[id]
        const name = id === 'codex' ? 'Codex' : 'WorkBuddy'
        return (
          <div key={id} className="ms-client" data-client={id}>
            <div className="gd-line">
              <strong>
                <ModelLogo provider={id} />
                {name}
              </strong>
              {client?.authorized && (
                <small className="gd-ok">
                  {id === 'workbuddy' && client.can_prompt !== true ? '已读取目录' : '已授权'} ·{' '}
                  {client.models.length} 个模型
                </small>
              )}
              {client?.installed && (
                <>
                  {!client.pending && (
                    <button
                      className="btn"
                      type="button"
                      disabled={!!busy || pending}
                      onClick={() => act(id, 'check')}
                    >
                      {busy === id && operation === 'check'
                        ? '检测中…'
                        : client.authorized
                          ? '刷新模型'
                          : client.checked
                            ? '重新检测'
                            : '检测授权'}
                    </button>
                  )}
                  {client.checked &&
                    (!client.authorized ||
                      (id === 'workbuddy' && !client.independent && client.can_prompt === null)) &&
                    !client.pending && (
                      <>
                        {id === 'workbuddy' && (
                          <select
                            aria-label="WorkBuddy 登录方式"
                            value={method}
                            onChange={(e) => select(e.target.value)}
                          >
                            <option value="internal">微信</option>
                            <option value="external">Google / GitHub</option>
                            <option value="iOA">iOA（企业）</option>
                          </select>
                        )}
                        <button
                          type="button"
                          disabled={!!busy || pending}
                          className="btn primary"
                          onClick={() => act(id, 'login')}
                        >
                          {busy === id && operation === 'login'
                            ? '正在发起…'
                            : id === 'workbuddy'
                              ? '为 Jarvis 授权'
                              : '开始授权'}
                        </button>
                      </>
                    )}
                  {client.pending && (
                    <button
                      className="btn"
                      type="button"
                      onClick={() => act(id, 'cancel')}
                      disabled={!!busy}
                    >
                      取消授权
                    </button>
                  )}
                </>
              )}
            </div>
            <small
              role="status"
              className={
                client?.checked && !client.authorized && !client.pending && busy !== id ? 'bad' : ''
              }
            >
              {busy === id
                ? operation === 'check'
                  ? '正在连接 ' + name + '，检查登录和可用模型…'
                  : operation === 'login'
                    ? '正在向客户端请求授权…'
                    : '正在取消授权…'
                : client
                  ? client.message
                  : '正在检测客户端…'}
            </small>
            {id === 'workbuddy' && client?.checked && !client.authorized && !client.pending && (
              <p className="ms-login-help">
                选择登录方式，点击「为 Jarvis 授权」，在浏览器或客户端确认。Jarvis 单独保存
                WorkBuddy 的登录状态，完成后这里会自动更新。
              </p>
            )}
            {client?.pending && (client.url || client.code) && (
              <div className="gd-hint">
                {client.code && (
                  <div className="gd-line">
                    <strong>设备授权码</strong>
                    <code>{client.code}</code>
                    <button
                      type="button"
                      className="textbtn"
                      onClick={async () => {
                        try {
                          await navigator.clipboard.writeText(client.code)
                          copied('已复制')
                        } catch {
                          copied('请手动复制')
                        }
                      }}
                    >
                      {copy || '复制'}
                    </button>
                  </div>
                )}
                {client.url && (
                  <a className="btn" href={client.url} target="_blank" rel="noopener noreferrer">
                    打开 {name} 授权页面 ↗
                  </a>
                )}
              </div>
            )}
            {client?.authorized && (
              <details>
                <summary>可用模型</summary>
                <small>{client.models.map((m) => client.labels?.[m] || m).join('、')}</small>
              </details>
            )}
          </div>
        )
      })}
      {(error || pollError) && (
        <div className="warn" role="alert">
          {error || pollError}
        </div>
      )}
    </div>
  )
}
