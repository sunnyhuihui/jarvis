import { useEffect, useRef, useState, type ReactNode } from 'react'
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
  LibraryBig,
  Orbit,
  RefreshCw,
  SlidersHorizontal,
  ShieldCheck,
  ChartNoAxesCombined,
  Workflow,
} from 'lucide-react'
import { api, date, Dialog, err, request, type Workspace } from './shared'
import { ModelSettings } from './ModelSettings'
import './guide.css'

const pages = [
  ['intro', '使用指南', BookOpen],
  ['connect', '连接助手', Cable],
  ['daily', '知识整理', CalendarClock],
  ['model', '问答模型', SlidersHorizontal],
] as const
type Page = (typeof pages)[number][0]
const shortcuts = [
  ['assistant', '个人助理', '记待办、设提醒，交接项目', Orbit],
  ['review', '智能整理', '看健康度，一键治理或撤销', ShieldCheck],
  ['tasks', '整理任务', '让 Agent 归纳，跟踪进度', CalendarClock],
  ['profile', '个人画像', '从原文回看近期知识变化', ChartNoAxesCombined],
  ['memory', '长期记忆', '按项目找回决定与方法', BrainCircuit],
  ['agents', '助手记录', '核对助手提交的建议', Bot],
  ['daily', '每日回顾', '查看最近的变化和复习卡片', CalendarDays],
] as const

const clients = {
  codex:
    '在终端运行 codex mcp get jarvis 查看配置。在 Codex 中新开对话，若工具未加载请重启客户端。',
  workbuddy: '在 WorkBuddy 的「插件 → MCP 服务器」中检查 jarvis 的连接状态，然后新开对话。',
  'claude-code':
    '在终端运行 claude mcp get jarvis，重新打开 Claude Code 后输入 /mcp 查看工具状态。',
  'claude-desktop':
    '完全退出并重新打开 Claude Desktop，在「设置 → 开发者」中检查 jarvis，然后新开对话。',
}
const levels = {
  read: ['只读', '可读取已确认笔记和明确共享的待办。整理结果仅在助手中展示。'],
  suggest: ['可提交建议', '可读取已确认笔记和共享待办，提交待确认的笔记和整理建议。'],
  capture: [
    '可直接写入',
    '可直接保存、更正助手笔记，执行可撤销治理，也能添加或完成共享待办。仅授权给信任的助手。',
  ],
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
type Info = { clients: Client[]; vault: string }

function CopyBlock({
  value,
  label,
  rows = 2,
  primary = false,
}: {
  value: string
  label: string
  rows?: number
  primary?: boolean
}) {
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
        <button
          className={primary ? 'btn primary' : 'textbtn'}
          onClick={copy}
          disabled={!value}
          aria-label={'复制' + label}
        >
          {notice === '已复制' ? <Check size={14} /> : <Copy size={14} />}
          <span aria-live="polite">{notice || '复制'}</span>
        </button>
      </div>
      <textarea
        readOnly
        aria-label={label}
        ref={input}
        value={value}
        rows={rows}
        spellCheck={false}
      />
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
        <div className="gd-version">
          <small>Jarvis · v{version}</small>
          {document.documentElement.dataset.native === 'mac' ? (
            <button className="textbtn" data-host="check-update">
              <RefreshCw size={13} /> 检查更新
            </button>
          ) : (
            <a
              href="https://github.com/sunnyhuihui/jarvis/releases/latest"
              target="_blank"
              rel="noopener noreferrer"
            >
              查看新版 <ArrowUpRight size={13} />
            </a>
          )}
        </div>
        <h2>让助理接着你的进度工作</h2>
        <p>
          Markdown 笔记与待办保存在本机。Jarvis
          自带本地服务和数据库，连接助手后也能在不同对话里接续同一个项目。
        </p>
        <button className="btn primary" onClick={() => go('connect')}>
          连接我的助手 <ArrowRight />
        </button>
      </div>
      <h3>开始使用</h3>
      <ol className="gd-steps">
        <li>
          <strong>说出安排</strong>按 ⇧⌘T
          添加待办，或点发送键前的麦克风，说「明天下午三点提醒我评审」。听写只填草稿，按回车预览，再确认保存。Mac
          版可在右上角铃铛开启系统通知。
        </li>
        <li>
          <strong>定时检查</strong>
          点「晨晚报」查看各项目的安排，订阅后可修改时间。也可以单独安排项目简报或知识健康检查。所有时间均为北京时间。
        </li>
        <li>
          <strong>智能排期</strong>
          一次输入「明天九点做原型，下午三点开会」，也可粘贴多行待办。点「智能排期」为未定时间的项目找空档，核对后再保存。
        </li>
        <li>
          <strong>浏览知识</strong>
          「知识库」里可以切换笔记、资料库、图谱和分类。「智能整理」下有整理任务和助手记录。「长期记忆」下有每日回顾、时间线和个人画像。
        </li>
        <li>
          <strong>操作 Mac</strong>试试「打开日历，然后打开下载文件夹，最后让 Safari 和 Jarvis
          分屏」。在 Mac 确认执行顺序，点浮窗的「停止」可取消后续步骤。
        </li>
        <li>
          <strong>窗口与截图</strong>点「操作 Mac →
          窗口与截图」选取一份画面。在本机核对后，可以摘录文字做待办，也可以选择「带图提问」。
        </li>
        <li>
          <strong>收集资料</strong>拖到侧栏的导入区保存原件，或按 ⌘ / Ctrl + J 新建笔记。
        </li>
        <li>
          <strong>查找与对比</strong>
          在资料库按图注查找、找相似图或启用本机画面检索。勾选多份资料对比提问，点表格里的取值看原文。打开资料可关联已有笔记，在图谱设置里选择「资料关联」。
        </li>
        <li>
          <strong>检索与问答</strong>按 ⌘ / Ctrl + K
          搜索。聊天框里可以粘贴截图、拖入文件，或从资料库选取。附件默认只用于本轮，勾选「结合知识库」可一起查笔记。
        </li>
        <li>
          <strong>图片与 HTML</strong>
          使用本地摘录预览截图、表格、SVG 和 HTML。选支持看图的模型，试试「用 HTML
          做一张行程卡」。发送前可核对外发内容，回答可查看源码或下载静态网页。
        </li>
        <li>
          <strong>整理知识</strong>
          有用的回答可先「存为建议」。在「智能整理」里批量识别图片，用「深度检查」找重复、冲突和过期提醒，再让
          Codex 或 WorkBuddy 建立导航或按时段总结。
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

const modes = [
  ['incremental', '增量整理', CalendarClock],
  ['initialize', '初始化建库', LibraryBig],
  ['rebuild', '全量重构', Workflow],
] as const
const descriptions = {
  incremental: '提炼这段时间内新增或修改的笔记。没有值得沉淀的变化时，助手会跳过写入。',
  initialize: '首次整理已有知识库时使用。遍历全部可用笔记，按范围建立知识导航草案。',
  rebuild:
    '重新梳理全部可用笔记，提出归并、分类和修订建议。导航和归并可收纳为参考，修订正文需要你确认。',
}
function beijingDay(daysAgo = 0) {
  return new Date(Date.now() + (8 - daysAgo * 24) * 3600000).toISOString().slice(0, 10)
}
export function initialPlan() {
  return {
    mode: 'incremental' as (typeof modes)[number][0],
    period: '7',
    amount: '7',
    unit: 'days',
    start: beijingDay(6),
    end: beijingDay(),
    scope: '',
    focus: '',
    autoFile: true,
    since: '',
  }
}
export type Plan = ReturnType<typeof initialPlan>
type Preview = {
  prompt: string
  eligible: number
  excluded: number
  pages: number
  scopes: number
  from: string | null
  until: string
  breakdown: Record<string, number>
}

export function validatePlan({ mode, period, amount, unit, start, end }: Plan) {
  if (mode !== 'incremental') return
  if (period === 'dates') {
    if (!start || !end) return '请选择起止日期。'
    if (start > end) return '结束日期不能早于开始日期。'
    if (end > beijingDay()) return '结束日期不能晚于北京时间今天。'
  }
  if (period === 'custom') {
    const limit = unit === 'days' ? 3650 : 87600
    if (!/^\d+$/.test(amount) || Number(amount) < 1 || Number(amount) > limit)
      return '请输入 1 至 ' + limit + ' 之间的整数。'
  }
}

export function windowFor(plan: Plan) {
  const { mode, period, start, end, amount, unit } = plan
  const hours =
    period === 'custom' ? Number(amount) * (unit === 'days' ? 24 : 1) : Number(period) * 24
  const interval =
    mode !== 'incremental'
      ? {}
      : period === 'dates'
        ? { start, end }
        : period === 'since'
          ? { since: plan.since }
          : { hours }
  return { mode, ...interval, scope: plan.scope.trim() || undefined }
}

function OrganizePreview({ plan }: { plan: Plan }) {
  const { mode, period, start, end } = plan
  const [result, show] = useState<Preview>()
  const [error, fail] = useState('')
  const [retry, reload] = useState(0)
  const fixed = period === 'dates'
  const invalid = validatePlan(plan)

  useEffect(() => {
    if (invalid) return
    const controller = new AbortController()
    const timer = setTimeout(async () => {
      try {
        const response = await request(
          'organize/preview',
          {
            ...windowFor(plan),
            auto_file: plan.autoFile,
            focus: plan.focus.trim() || undefined,
          },
          'POST',
          controller.signal,
        )
        const data: Preview = await response.json()
        if (!controller.signal.aborted) show(data)
      } catch (e) {
        if (!controller.signal.aborted) fail(err(e))
      }
    }, 220)
    return () => {
      clearTimeout(timer)
      controller.abort()
    }
  }, [plan, retry])

  if (invalid || error)
    return (
      <div className="warn" role="alert">
        {invalid || error}
        {error && (
          <button
            className="textbtn"
            onClick={() => {
              fail('')
              reload(retry + 1)
            }}
          >
            <RefreshCw size={14} /> 重试
          </button>
        )}
      </div>
    )

  return (
    <div className="gd-preview">
      <div role="status">
        {!result ? (
          '正在本机预览…'
        ) : (
          <>
            <strong>{result.eligible} 篇可整理</strong>
            {result.eligible > 0 && (
              <span>
                {result.scopes} 个范围 · 分 {result.pages} 批
              </span>
            )}
            {result.excluded > 0 && (
              <details>
                <summary>排除 {result.excluded} 篇</summary>
                {Object.entries(result.breakdown)
                  .filter(([, count]) => count)
                  .map(([why, count]) => (
                    <span key={why}>
                      {why} {count} 篇
                    </span>
                  ))}
              </details>
            )}
          </>
        )}
      </div>
      {result && (
        <small>
          {mode !== 'incremental'
            ? '不限制时间'
            : fixed
              ? start + ' 至 ' + end + '（含首尾两天）'
              : date(result.from || '') + ' 至 ' + date(result.until)}{' '}
          · 北京时间
          {result.eligible === 0 && ' · 暂无匹配笔记，仍可复制提示词'}
        </small>
      )}
      <CopyBlock primary label="整理提示词" value={result?.prompt || ''} rows={4} />
    </div>
  )
}

export function Organize({
  db,
  plan,
  change,
  connect,
  children,
  checkpoint,
}: {
  children?: ReactNode
  checkpoint?: string
  db: Workspace
  plan: Plan
  change: (fields: Partial<Plan>) => void
  connect: () => void
}) {
  const { mode, period } = plan
  const incremental = mode === 'incremental'
  const scopes = Array.from(new Set(db.notes.map((n) => n.scope))).sort()
  return (
    <div className="gd-panel gd-organize">
      <div className="gd-line">
        <h2>{children ? '整理范围与方式' : '让助手整理知识库'}</h2>
        <button className="textbtn" onClick={connect}>
          {children ? '模型设置' : '检查连接'} <ArrowRight size={15} />
        </button>
      </div>
      <div className="gd-modes" role="group" aria-label="整理方式">
        {modes.map(([id, label, Icon]) => (
          <button key={id} aria-pressed={id === mode} onClick={() => change({ mode: id })}>
            <Icon />
            {label}
          </button>
        ))}
      </div>
      <p>{descriptions[mode]}</p>
      <div className="gd-fields">
        {incremental && (
          <label>
            整理时段
            <select value={period} onChange={(e) => change({ period: e.target.value })}>
              {checkpoint && <option value="since">从上次完成处补漏</option>}
              <option value="1">近 1 天</option>
              <option value="7">近 7 天</option>
              <option value="30">近 30 天</option>
              <option value="custom">自定义时长</option>
              <option value="dates">指定日期</option>
            </select>
          </label>
        )}
        <label>
          整理范围
          <input
            list={children ? 'task-scopes' : 'gd-scopes'}
            placeholder="留空为全部范围"
            value={plan.scope}
            maxLength={120}
            onChange={(e) => change({ scope: e.target.value })}
          />
          <datalist id={children ? 'task-scopes' : 'gd-scopes'}>
            {scopes.map((scope) => (
              <option key={scope} value={scope} />
            ))}
          </datalist>
        </label>
      </div>
      {incremental && period === 'custom' && (
        <div className="gd-fields">
          <label>
            最近
            <input
              type="number"
              aria-label="自定义时长"
              min={1}
              max={plan.unit === 'days' ? 3650 : 87600}
              step={1}
              value={plan.amount}
              onChange={(e) => change({ amount: e.target.value })}
            />
          </label>
          <label>
            时长单位
            <select value={plan.unit} onChange={(e) => change({ unit: e.target.value })}>
              <option value="days">天</option>
              <option value="hours">小时</option>
            </select>
          </label>
        </div>
      )}
      {incremental && period === 'dates' && (
        <div className="gd-fields">
          <label>
            开始日期
            <input
              type="date"
              max={beijingDay()}
              value={plan.start}
              onChange={(e) => change({ start: e.target.value })}
            />
          </label>
          <label>
            结束日期
            <input
              type="date"
              max={beijingDay()}
              value={plan.end}
              onChange={(e) => change({ end: e.target.value })}
            />
          </label>
        </div>
      )}
      <label>
        整理要求 <small>可选</small>
        <textarea
          rows={2}
          value={plan.focus}
          maxLength={600}
          placeholder="例如，优先整理代码排障经验，保留根因、修复方法和测试依据。"
          onChange={(e) => change({ focus: e.target.value })}
        />
      </label>
      {children || (
        <>
          <label className="gd-file">
            <input
              type="checkbox"
              checked={plan.autoFile}
              onChange={(e) => change({ autoFile: e.target.checked })}
            />
            允许助手自动收纳本次新建议（需可直接写入权限）
          </label>
          <OrganizePreview key={JSON.stringify(plan)} plan={plan} />
          <p>
            {incremental && period !== 'dates'
              ? '每次运行时重新计算最近时段。复制后，在 Codex 或 WorkBuddy 单独设置执行频率和模型。'
              : '复制到已连接的助手中执行一次即可。复制提示词不会创建定时任务。'}
          </p>
          <small>
            {db.demo && '此处预览的是演示库。'}
            助手会读取它所连接的知识库，笔记摘录可能发送给所选模型服务商。只读助手仅展示结果。
          </small>
          <details className="gd-manual">
            <summary>如何在 Codex 或 WorkBuddy 中执行？</summary>
            <div className="gd-routes">
              <div>
                <strong>Codex</strong>
                <p>
                  直接粘贴到对话试跑。定期整理时，在桌面端「定时任务 /
                  Scheduled」选择本地项目、执行时间和模型。
                </p>
              </div>
              <div>
                <strong>WorkBuddy</strong>
                <p>
                  可直接发给助手，或打开「定时任务 →
                  新建」，选择本地任务，设置工作空间、时间和模型。
                </p>
              </div>
            </div>
            <p>
              例如每周五执行一次，整理最近 7 天。只在一个客户端排期，运行时保持电脑与客户端开启。
            </p>
            <p>连接权限选择「可提交建议」或「可直接写入」后，可在「助手记录」逐项审核。</p>
          </details>
        </>
      )}
    </div>
  )
}

function Setup({ db }: { db: Workspace }) {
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
          <div>
            已匹配本机配置。新开对话后可用 project_brief
            查看项目记忆与共享待办。更改权限请在客户端调整后刷新状态。
          </div>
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
  const [plan, edit] = useState(initialPlan)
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
        ) : page === 'daily' ? (
          <Organize
            db={db}
            plan={plan}
            change={(fields) => edit({ ...plan, ...fields })}
            connect={() => go('connect')}
          />
        ) : (
          <Setup db={db} />
        )}
      </div>
    </Dialog>
  )
}
