import { useEffect, useRef, useState } from 'react'
import {
  ArrowRight,
  ArrowUpRight,
  BookOpen,
  Bot,
  BrainCircuit,
  Cable,
  CalendarClock,
  CalendarDays,
  Check,
  CircleCheck,
  Copy,
  RefreshCw,
  SlidersHorizontal,
} from 'lucide-react'
import { api, Dialog, err, type Workspace } from './shared'
import { ModelSettings } from './ModelSettings'
import './guide.css'

const pages = [
  ['intro', '使用指南', BookOpen],
  ['connect', '连接助手', Cable],
  ['daily', '每日整理', CalendarClock],
  ['model', '问答模型', SlidersHorizontal],
] as const
type Page = (typeof pages)[number][0]
const shortcuts = [
  ['memory', '长期记忆', '按项目找回决定与方法', BrainCircuit],
  ['agents', '助手记录', '核对助手提交的建议', Bot],
  ['daily', '每日回顾', '查看最近的变化和复习卡片', CalendarDays],
] as const

const clients = {
  codex: '在终端运行 codex mcp get jarvis 查看配置。在 Codex 中新开对话，若工具未加载请重启客户端。',
  workbuddy: '在 WorkBuddy 的「插件 → MCP 服务器」中检查 jarvis 的连接状态，然后新开对话。',
  'claude-code': '在终端运行 claude mcp get jarvis，重新打开 Claude Code 后输入 /mcp 查看工具状态。',
  'claude-desktop':
    '完全退出并重新打开 Claude Desktop，在「设置 → 开发者」中检查 jarvis，然后新开对话。',
}
const levels = {
  read: ['只读', '可检索、阅读已确认笔记，生成摘要后只在助手里回报。'],
  suggest: ['可提交建议', '可读取笔记，提交待确认的知识建议和每日总结。'],
  capture: ['可直接写入', '可读取、提交建议、直接保存和更正助手笔记。仅授权给信任的助手。'],
}
const labels = {
  configured: '已配置',
  missing: '未连接',
  different: '配置不同',
  invalid: '需检查配置',
}
type Level = keyof typeof levels
type Client = {
  id: keyof typeof clients
  name: string
  installed: boolean
  state: keyof typeof labels
  access: Level | 'unknown'
  snippet: string
  config_path: string
  detail: string
}
type Info = { clients: Client[]; vault: string; dailyPrompt: string }

function CopyBlock({ value, label, rows = 2 }: { value: string; label: string; rows?: number }) {
  const input = useRef<HTMLTextAreaElement>(null)
  const [notice, set] = useState('')
  async function copy() {
    try {
      await navigator.clipboard.writeText(value)
      set('已复制')
    } catch {
      input.current?.focus()
      input.current?.select()
      set('请手动复制')
    }
  }
  return (
    <div className="gd-copy">
      <div className="gd-line">
        <strong>{label}</strong>
        <button className="textbtn" onClick={copy} disabled={!value} aria-label={'复制' + label}>
          {notice === '已复制' ? <Check size={14} /> : <Copy size={14} />}
          <span aria-live="polite">{notice || '复制'}</span>
        </button>
      </div>
      <textarea readOnly aria-label={label} ref={input} value={value} rows={rows} spellCheck={false} />
    </div>
  )
}

function Intro({
  version,
  go,
  close,
}: {
  version: string
  go: (page: Page) => void
  close: () => void
}) {
  return (
    <div className="gd-panel">
      <div className="gd-intro">
        <small>Jarvis · v{version}</small>
        <h2>与 AI 助手共用的个人知识库</h2>
        <p>笔记以 Markdown 保存在本机。让助手接着上次的决定工作，把验证过的方法留给下一次对话。</p>
        <button className="btn primary" onClick={() => go('connect')}>
          连接我的助手 <ArrowRight />
        </button>
      </div>
      <h3>开始使用</h3>
      <ol className="gd-steps">
        <li>
          <strong>收集资料</strong>拖入文件保留原件，或按 ⌘ / Ctrl + J 新建一条笔记。
        </li>
        <li>
          <strong>检索与问答</strong>按 ⌘ / Ctrl + K 搜索，提问后可对照原文核实答案。
        </li>
        <li>
          <strong>每天回顾</strong>在 Codex 或 WorkBuddy 中选定模型，定时归纳最近的知识。
        </li>
      </ol>
      <div className="gd-shortcuts">
        {shortcuts.map(([id, label, desc, Icon]) => (
          <a key={id} href={'#' + id} onClick={close}>
            <Icon />
            <strong>{label}</strong>
            <ArrowUpRight size={14} />
            <span>{desc}</span>
          </a>
        ))}
      </div>
    </div>
  )
}

function Daily({ info, connect }: { info: Info; connect: () => void }) {
  return (
    <div className="gd-panel">
      <h2>让常用助手每天整理一次</h2>
      <p>
        每日回顾用本地规则统计变化、安排复习。定时总结由助手端选定的模型生成，与 Jarvis
        问答模型分开设置。
      </p>
      <div className="gd-line">
        <h3>选择一个客户端，避免重复运行</h3>
        <button className="textbtn" onClick={connect}>
          检查连接 <ArrowRight size={15} />
        </button>
      </div>
      <div className="gd-routes">
        <div>
          <strong>Codex</strong>
          <p>桌面端打开「定时任务 / Scheduled」，选择本地项目，添加每日任务并选择模型和推理强度。</p>
        </div>
        <div>
          <strong>WorkBuddy</strong>
          <p>
            打开「定时任务 → 新建」，使用本地任务。在提示词下方选择模型，设置工作空间和每日执行时间。
          </p>
        </div>
      </div>
      <CopyBlock label="定时任务提示词" value={info.dailyPrompt} rows={6} />
      <p>
        粘贴提示词，先手动试跑一次。定时执行时请保持电脑与客户端运行。模板读取最近 24
        小时已确认的变更，最多 30 条。助手可能将摘录发送给所选模型服务商。
      </p>
      <div className="gd-hint">
        只读权限下，结果留在助手中。要在「助手记录」中审核每日总结，连接时请选择「可提交建议」或「可直接写入」。复制模板不会创建任务。
      </div>
    </div>
  )
}

function Setup({ db, daily, connect }: { db: Workspace; daily: boolean; connect: () => void }) {
  const enabled = db.connectionsEnabled && !db.readOnly && !db.demo
  const [id, choose] = useState<Client['id']>('codex')
  const [level, access] = useState<Level>('read')
  const [info, set] = useState<Info>()
  const [retry, reload] = useState(0)
  const [error, fail] = useState('')
  const [confirm, review] = useState(false)
  const [busy, wait] = useState(false)
  const [loading, load] = useState(true)
  useEffect(() => {
    let ignore = false
    load(true)
    fail('')
    api<Info>('connections?access=' + level)
      .then((data) => {
        if (!ignore) set(data)
      })
      .catch((e) => {
        if (!ignore) {
          set(undefined)
          fail(err(e))
        }
      })
      .finally(() => {
        if (!ignore) load(false)
      })
    return () => {
      ignore = true
    }
  }, [level, retry])

  function refresh() {
    review(false)
    load(true)
    reload((n) => n + 1)
  }
  const retryButton = (
    <button className="textbtn" onClick={refresh} disabled={busy || loading}>
      <RefreshCw size={14} />
      刷新状态
    </button>
  )
  if (!info)
    return error ? (
      <div className="warn" role="alert">
        {error} {retryButton}
      </div>
    ) : (
      <div className="empty">正在读取助手配置…</div>
    )
  if (daily) return <Daily info={info} connect={connect} />
  const selected = info.clients.find((c) => c.id === id)
  if (!selected) return <div className="warn">未找到助手配置。{retryButton}</div>
  const registered = selected.state === 'configured'
  const permission = registered ? selected.access : level
  const canAdd = enabled && selected.installed && selected.state === 'missing'
  const cli = id === 'codex' || id === 'claude-code'
  async function install() {
    if (!confirm || !canAdd || busy || loading) return
    wait(true)
    fail('')
    try {
      const data = await api<Info>('connections', { client: id, access: level })
      set(data)
      if (!data.clients.some((c) => c.id === id && c.state === 'configured' && c.access === level))
        fail('未能确认配置，请刷新状态后核对。')
    } catch (e) {
      fail(err(e))
    } finally {
      review(false)
      wait(false)
    }
  }
  return (
    <div className="gd-panel">
      <div className="gd-line">
        <h2>连接你的助手</h2>
        {retryButton}
      </div>
      <p>
        通过 MCP 让助手读写本机知识库。模型在各助手里选择，Jarvis
        无需保持打开。助手可能将读到的内容发送给模型服务商。
      </p>
      <div className="gd-clients">
        {info.clients.map((c) => (
          <button
            key={c.id}
            aria-pressed={id === c.id}
            disabled={busy || loading}
            onClick={() => {
              if (id === c.id) return
              choose(c.id)
              review(false)
              if (level !== 'read') load(true)
              access('read')
              fail('')
            }}
          >
            <strong>{c.name}</strong>
            <small className={c.state === 'configured' ? 'gd-ok' : ''}>
              {c.state === 'configured' && <CircleCheck size={13} />}
              {!enabled
                ? '配置示例'
                : c.state === 'missing' && !c.installed
                  ? '未检测到安装'
                  : labels[c.state]}
            </small>
          </button>
        ))}
      </div>
      {!enabled && (
        <div className="gd-hint">
          {db.demo ? (
            <>
              演示库退出后会清空。要连接助手，请先停止演示，再用装有 MCP 扩展的 Jarvis 运行{' '}
              <code>jarvis --vault "$HOME/Jarvis" serve --open</code>，打开自己的知识库。
            </>
          ) : db.readOnly ? (
            '只读模式仅展示示例。自动配置需在可写库中进行，连接时仍可为助手选择只读权限。'
          ) : (
            '当前无法自动配置。请在启动服务的环境中确认已安装 jarvis 命令和 MCP 扩展，然后重启服务。'
          )}
          <div>下方仅为示例。手动配置时请替换可执行文件和知识库的绝对路径。</div>
        </div>
      )}
      {error && (
        <div role="alert" className="warn">
          {error}
        </div>
      )}
      {registered && enabled ? (
        <div role="status" className="gd-hint gd-ok">
          <strong>
            {selected.name} 已配置
            {selected.access !== 'unknown' ? ' · ' + levels[selected.access][0] : ''}
          </strong>
          <div>已匹配本机配置，连接状态请在助手中验证。更改权限请在客户端调整后刷新状态。</div>
        </div>
      ) : (
        <>
          {enabled && !canAdd && (
            <div className="warn">{selected.detail || '请检查已有配置和客户端安装。'}</div>
          )}
          <div className="gd-line gd-permission">
            <label>
              访问权限
              <select
                aria-label="访问权限"
                disabled={busy || loading || confirm}
                value={level}
                onChange={(e) => {
                  load(true)
                  access(e.target.value as Level)
                }}
              >
                {(['read', 'suggest', 'capture'] as const).map((key) => (
                  <option key={key} value={key}>
                    {levels[key][0]}
                  </option>
                ))}
              </select>
            </label>
            {canAdd && !confirm && (
              <button
                className="btn primary"
                disabled={busy || loading || !!error}
                onClick={() => review(true)}
              >
                <Cable />
                连接 {selected.name}
              </button>
            )}
          </div>
          <p>{levels[level][1]}</p>
          {confirm && canAdd && (
            <div className="gd-confirm">
              <h3>为 {selected.name} 写入用户级 MCP 配置？</h3>
              <dl>
                <dt>知识库</dt>
                <dd>{info.vault}</dd>
                <dt>配置位置</dt>
                <dd>{selected.config_path}</dd>
                <dt>权限</dt>
                <dd>{levels[level][0]}</dd>
              </dl>
              <p>
                此用户的其他项目也可访问该库，助手可能把检索结果发给其模型提供方。仅新增
                jarvis，保留已有服务。
              </p>
              <div className="gd-line">
                <button className="btn" autoFocus disabled={busy} onClick={() => review(false)}>
                  取消
                </button>
                <button className="btn primary" disabled={busy} onClick={install}>
                  {busy ? '正在写入…' : '确认写入配置'}
                </button>
              </div>
            </div>
          )}
        </>
      )}
      {!confirm && !loading && !error && (
        <details key={id} className="gd-manual" open={!canAdd && !registered}>
          <summary>手动配置示例 · {levels[level][0]}</summary>
          <p>
            {cli ? '在本机终端运行命令。' : '请仅将 jarvis 项合并到现有 JSON 的 mcpServers 中。'}{' '}
            同名配置请先核对，勿重复添加。
          </p>
          {selected.config_path && <code>{selected.config_path}</code>}
          <CopyBlock
            key={selected.snippet}
            label={cli ? '连接命令' : '配置片段'}
            value={selected.snippet}
            rows={cli ? 3 : 5}
          />
        </details>
      )}
      {!confirm && (
        <>
          <h3>在 {selected.name} 中验证</h3>
          <p>{clients[id]}</p>
          <CopyBlock
            label="试用提示词"
            value="请调用 Jarvis 的 recall_context 查看全局范围的长期记忆，列出已有决定和原文依据。没有记录就告诉我，不要写入。"
          />
          {permission === 'suggest' && (
            <p>需要沉淀时可以说「把刚验证的方法提交给 Jarvis，等我确认」。在「助手记录」中审核。</p>
          )}
          {permission === 'capture' && (
            <p>需要直接保存时可以说「把刚验证的方法记到 Jarvis，附上依据，告诉我笔记编号」。</p>
          )}
        </>
      )}
    </div>
  )
}

export function Guide({
  db,
  close,
  initial = 'intro',
}: {
  db: Workspace
  close: () => void
  initial?: Page
}) {
  const [page, go] = useState<Page>(initial)
  return (
    <Dialog title="Jarvis" classes="guide" close={close}>
      <div className="gd-tabs" role="group" aria-label="Jarvis 指南">
        {pages.map(([key, label, Icon]) => (
          <button
            key={key}
            data-focus={key === initial ? '' : undefined}
            aria-pressed={page === key}
            onClick={() => go(key)}
          >
            <Icon />
            {label}
          </button>
        ))}
      </div>
      <div className="gd-body" key={page}>
        {page === 'intro' ? (
          <Intro version={db.version} go={go} close={close} />
        ) : page === 'model' ? (
          <ModelSettings db={db} />
        ) : (
          <Setup db={db} daily={page === 'daily'} connect={() => go('connect')} />
        )}
      </div>
    </Dialog>
  )
}
