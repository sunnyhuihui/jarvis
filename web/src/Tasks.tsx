import { useEffect, useState } from 'react'
import {
  ArrowUpRight,
  Bot,
  Check,
  Copy,
  History,
  Pause,
  Play,
  RefreshCw,
  ShieldCheck,
  Trash2,
} from 'lucide-react'
import { Organize, initialPlan, validatePlan, windowFor, type Plan } from './Guide'
import { api, date, err, agentName, type Note, type Open, type Workspace } from './shared'
import type { Clients } from './ModelSettings'
import './tasks.css'

const modes = { incremental: '增量整理', initialize: '初始化建库', rebuild: '全量重构' }
const states = {
  running: '正在整理',
  pausing: '正在暂停',
  paused: '已暂停',
  failed: '待重试',
  changed: '材料已变更',
  done: '已完成',
}
type Provider = 'codex' | 'workbuddy'
type Snapshot = { until: string; fingerprint: string }
type Preview = {
  entries: { id: string; sha256: string; scope: string; chars: number; omit: boolean }[]
  eligible: number
  excluded: number
  calls: number
  breakdown: Record<string, number>
  from: string | null
  until: string
  token: string
  snapshot: Snapshot
}
type Job = {
  id: string
  plan: {
    window: { scope?: string; mode: keyof typeof modes }
    focus: string
    snapshot: Snapshot
    provider: Provider
    model: string
    effort: string
    auto_file: boolean
    omit: string[]
  }
  created: string
  updated: string
  state: keyof typeof states
  notice: string
  total: number
  calls: number
  progress: number
  read: number
  duplicates: number
  saved: Record<string, string>
  filed: number
  batch: string
}
type Props = {
  db: Workspace
  open: Open
  scope: string
  setScope: (scope: string) => void
  refresh: () => Promise<void>
  settings: () => void
  connect: () => void
  review: () => void
}
const active = (job: Job) => job.state === 'running' || job.state === 'pausing'

function Records({
  db,
  jobs,
  open,
  review,
  command,
  busy,
}: Pick<Props, 'open' | 'db' | 'review'> & {
  jobs: Job[]
  command: (j: Job, action: string) => void
  busy: boolean
}) {
  const [limit, more] = useState(6)
  const [confirm, ask] = useState('')
  const saved = new Set(jobs.flatMap((j) => Object.keys(j.saved)))
  const notes = new Map(db.notes.map((n) => [n.id, n]))
  const others = new Map<string, Note[]>()
  for (const n of db.notes) {
    if (!n.organize_mode || !n.organize_until || saved.has(n.id)) continue
    const key = n.agent + '|' + n.organize_mode + '|' + n.organize_until
    if (!others.has(key)) others.set(key, [])
    others.get(key)!.push(n)
  }
  const running = jobs.some(active)
  return (
    <div className="tk-history">
      <div className="tk-line">
        <h2>
          <History size={17} />
          执行记录
        </h2>
        <button className="textbtn" onClick={review}>
          治理中心 <ArrowUpRight size={15} />
        </button>
      </div>
      {!jobs.length && (
        <section className="tk-empty">
          <Bot />
          <strong>等待第一次整理</strong>
          <p>可随时离开页面。运行中的任务会在本机服务内继续，暂停后可从下一批接着处理。</p>
        </section>
      )}
      {jobs.slice(0, limit).map((j) => {
        const resume = j.state === 'failed' || j.state === 'paused'
        const count = Object.keys(j.saved).length
        return (
          <section key={j.id} className={'tk-record ' + j.state}>
            <div className="tk-line">
              <strong>
                {modes[j.plan.window.mode]} · {j.plan.window.scope || '全部范围'}
              </strong>
              <span role="status">{states[j.state]}</span>
            </div>
            <small>
              {agentName(j.plan.provider)} · {j.plan.model}
              {j.plan.effort ? ' · ' + j.plan.effort : ''}
            </small>
            <small>资料截至 {date(j.plan.snapshot.until)} · 北京时间</small>
            <progress value={j.progress} max={j.calls} aria-label="整理批次进度" />
            <div className="tk-line">
              <small>
                {j.progress} / {j.calls} 批 · 已读 {j.read} / {j.total} 篇
              </small>
              <small>
                新增 {count} · 已收纳 {j.filed}
              </small>
            </div>
            {!!j.duplicates && <small>跳过 {j.duplicates} 条已有建议</small>}
            {j.notice && <p>{j.notice}</p>}
            {!!count && (
              <details>
                <summary>查看整理结果 · {count}</summary>
                {Object.entries(j.saved).map(([id, sha]) => {
                  const n = notes.get(id)
                  return n ? (
                    <button className="tk-link" key={id} onClick={() => open(id)}>
                      {n.title} · {n.sha256 !== sha ? '已更新' : n.filed ? '已收纳' : '待核实'}
                      <ArrowUpRight size={14} />
                    </button>
                  ) : (
                    <small key={id}>原建议已移除</small>
                  )
                })}
              </details>
            )}
            {j.state === 'done' && !count && !j.duplicates && (
              <p>已读完选中资料，助手未提出新建议。</p>
            )}
            {confirm.startsWith(j.id) ? (
              <div className="tk-confirm">
                {confirm.endsWith('resume') ? (
                  <p>
                    继续将向同一模型发送剩余 {j.total - j.read} 篇资料。失败的批次可能再次产生费用。
                  </p>
                ) : (
                  <p>清除本机任务记录后无法继续该任务。已保存的建议和治理记录会保留。</p>
                )}
                <button className="btn" onClick={() => ask('')}>
                  取消
                </button>
                <button
                  className="btn primary"
                  disabled={busy}
                  onClick={() => {
                    command(j, confirm.slice(j.id.length))
                    ask('')
                  }}
                >
                  {confirm.endsWith('resume') ? '确认继续' : '清除记录'}
                </button>
              </div>
            ) : (
              <div className="tk-buttons">
                {j.state === 'running' && (
                  <button className="btn" disabled={busy} onClick={() => command(j, 'pause')}>
                    <Pause size={14} />
                    暂停
                  </button>
                )}
                {resume && (
                  <button
                    className="btn"
                    disabled={busy || running}
                    onClick={() => ask(j.id + 'resume')}
                  >
                    <Play size={14} />
                    {j.state === 'failed' ? '重试本批' : '继续整理'}
                  </button>
                )}
                {!running && (
                  <button
                    title="清除本机任务记录"
                    aria-label="清除本机任务记录"
                    className="icon"
                    disabled={busy}
                    onClick={() => ask(j.id + 'forget')}
                  >
                    <Trash2 size={15} />
                  </button>
                )}
              </div>
            )}
          </section>
        )
      })}
      {limit < jobs.length && (
        <button className="textbtn" onClick={() => more(limit + 6)}>
          显示更多
        </button>
      )}
      {!!others.size && (
        <details className="tk-other">
          <summary>其他整理回执 · {others.size} 组</summary>
          <p>按助手、方式和截止时间汇总保存的建议。外部任务的完整进度以执行端为准。</p>
          {Array.from(others, ([key, items]) => (
            <details key={key}>
              <summary>
                {agentName(items[0].agent)} · {modes[items[0].organize_mode!]} · {items.length} 条{' '}
                <small>{date(items[0].organize_until!)}</small>
              </summary>
              {items.map((n) => (
                <button key={n.id} className="tk-link" onClick={() => open(n.id)}>
                  {n.title} <ArrowUpRight size={14} />
                </button>
              ))}
            </details>
          ))}
        </details>
      )}
    </div>
  )
}

function usePreview(plan: Plan, omit: string[], db: Workspace, enabled: boolean) {
  const invalid = validatePlan(plan)
  const spec = { window: windowFor(plan), focus: plan.focus.trim(), omit }
  const key = JSON.stringify(spec)
  const [view, show] = useState<{ key: string; db: Workspace; result?: Preview; error?: string }>()
  const [retry, reload] = useState(0)
  useEffect(() => {
    if (invalid || !enabled) return
    let ignore = false
    const timer = setTimeout(
      () =>
        api<Preview>('tasks/preview', JSON.parse(key))
          .then((result) => {
            if (!ignore) show({ key, db, result })
          })
          .catch((e) => {
            if (!ignore) show({ key, db, error: err(e) })
          }),
      240,
    )
    return () => {
      ignore = true
      clearTimeout(timer)
    }
  }, [invalid, enabled, key, db, retry])
  const current = view?.key === key && view.db === db ? view : undefined
  return {
    spec,
    result: current?.result,
    error: invalid || current?.error,
    reload: () => {
      show(undefined)
      reload((n) => n + 1)
    },
  }
}

export function Tasks({ db, scope, setScope, open, settings, refresh, connect, review }: Props) {
  const local = !db.demo && !db.readOnly
  const [external, copy] = useState(!local)
  const [plan, set] = useState<Plan>(() => ({ ...initialPlan(), scope }))
  const [omit, skip] = useState<string[]>([])
  const [jobs, update] = useState<Job[]>([])
  const [error, fail] = useState('')
  const [historyError, report] = useState('')
  const [busy, block] = useState(false)
  const [retry, check] = useState(0)
  const [provider, pick] = useState<Provider>('codex')
  const [clients, status] = useState<Clients>({})
  const [model, select] = useState('')
  const [effort, reason] = useState('')
  const [approval, approve] = useState('')
  const [checking, wait] = useState(false)
  const [limit, more] = useState(20)
  const [expanded, expand] = useState(false)
  const running = jobs.some(active)
  const last = jobs
    .filter(
      (j) =>
        j.state === 'done' &&
        (j.plan.window.scope || '') === plan.scope.trim() &&
        !j.plan.omit.length,
    )
    .map((j) => j.plan.snapshot.until)
    .sort()
    .at(-1)
  const effective =
    plan.period === 'since'
      ? { ...plan, period: last && !external ? 'since' : '7', since: last || '' }
      : plan
  const preview = usePreview(effective, omit, db, !external)
  const view = preview.result
  const client = clients[provider]
  const choices = client?.authorized && client.can_prompt !== false ? client.models : []
  const efforts = client?.efforts?.[model] || []
  const allow = !!model && choices.includes(model)
  const notes = new Map(db.notes.map((n) => [n.id, n]))
  const outdated = view?.entries.some((n) => notes.get(n.id)?.sha256 !== n.sha256)
  const signature = JSON.stringify([view?.token, provider, model, effort, plan.autoFile])
  const approved = approval === signature

  useEffect(() => {
    if (!local) return
    let ignore = false
    let timer: number
    async function read() {
      try {
        const { jobs: found } = await api<{ jobs: Job[] }>('tasks')
        if (ignore) return
        update(found)
        report('')
        const next = found.some(active)
        if (running && !next) void refresh()
        timer = window.setTimeout(read, next ? 1400 : 10000)
      } catch (e) {
        if (!ignore) {
          report(err(e))
          timer = window.setTimeout(read, 5000)
        }
      }
    }
    void read()
    return () => {
      ignore = true
      clearTimeout(timer)
    }
  }, [retry, running, local, refresh])

  useEffect(() => {
    if (!local) return
    let ignore = false
    api<Clients>('models/clients')
      .then((next) => {
        if (!ignore) status(next)
      })
      .catch((e) => {
        if (!ignore) fail(err(e))
      })
    return () => {
      ignore = true
    }
  }, [local, db])

  function change(delta: Partial<Plan>) {
    set({ ...effective, ...delta })
    if (delta.scope !== undefined) setScope(delta.scope.trim())
    approve('')
    fail('')
    if (Object.keys(delta).some((k) => !['focus', 'autoFile'].includes(k))) {
      skip([])
      more(20)
    }
  }
  async function discover() {
    wait(true)
    fail('')
    select('')
    reason('')
    approve('')
    try {
      const row = await api<NonNullable<Clients[Provider]>>('models/clients', {
        provider,
        action: 'check',
      })
      status((c) => ({ ...c, [provider]: row }))
    } catch (e) {
      fail(err(e))
    } finally {
      wait(false)
    }
  }
  async function run(path: string, payload: object) {
    block(true)
    fail('')
    try {
      const job = await api<Job>(path, payload)
      update((old) => [
        ...('action' in payload && payload.action === 'forget' ? [] : [job]),
        ...old.filter((i) => i.id !== job.id),
      ])
      approve('')
      check((n) => n + 1)
    } catch (e) {
      fail(err(e))
      preview.reload()
      check((n) => n + 1)
    } finally {
      block(false)
    }
  }
  return (
    <div className="scroll">
      <div className="tk">
        <div className="tk-compose">
          <div className="switch">
            <button
              className={!external ? 'on' : ''}
              aria-pressed={!external}
              onClick={() => copy(false)}
              disabled={!local}
            >
              <Bot size={16} />在 Jarvis 运行
            </button>
            <button
              className={external ? 'on' : ''}
              aria-pressed={external}
              onClick={() => {
                copy(true)
                approve('')
              }}
            >
              <Copy size={15} />
              复制给 Agent
            </button>
          </div>
          {!local && <p>演示库和只读库不直接调用助手。请核对外部助手连接的知识库。</p>}
          {external && omit.length > 0 && (
            <p className="warn">外部助手按范围重新读取，不继承此处逐篇排除的设置。</p>
          )}
          <Organize
            db={db}
            plan={effective}
            change={change}
            connect={external ? connect : settings}
            checkpoint={external ? undefined : last}
          >
            {!external && (
              <>
                {preview.error ? (
                  <div className="warn" role="alert">
                    {preview.error}
                    <button
                      className="textbtn"
                      onClick={() => {
                        skip([])
                        preview.reload()
                      }}
                    >
                      重置预览
                    </button>
                  </div>
                ) : outdated ? (
                  <div className="warn" role="alert">
                    资料版本有变化，请刷新后重新核对。
                    <button className="textbtn" onClick={refresh}>
                      刷新笔记
                    </button>
                  </div>
                ) : !view ? (
                  <p>正在本机预览…</p>
                ) : (
                  <div className="tk-preview">
                    <div className="tk-line">
                      <strong>
                        将发送 {view.eligible} 篇 · 预计 {view.calls} 次调用
                      </strong>
                      <button className="icon" title="刷新预览" onClick={() => preview.reload()}>
                        <RefreshCw size={15} />
                      </button>
                    </div>
                    <small>
                      {view.from ? date(view.from) + ' 至 ' : '全部可用资料，截至 '}
                      {date(view.until)} · 北京时间
                    </small>
                    <details open={expanded} onToggle={(e) => expand(e.currentTarget.open)}>
                      <summary>核对资料，逐篇排除</summary>
                      {view.entries.slice(0, limit).map((n) => (
                        <div key={n.id} className="tk-entry">
                          <input
                            type="checkbox"
                            checked={!n.omit}
                            aria-label={'发送 ' + notes.get(n.id)?.title}
                            onChange={() => {
                              skip(n.omit ? omit.filter((id) => id !== n.id) : [...omit, n.id])
                              approve('')
                            }}
                          />
                          <button onClick={() => open(n.id)}>
                            {notes.get(n.id)?.title} <ArrowUpRight size={13} />
                          </button>
                          <small>
                            {n.scope} · {n.chars} 字
                          </small>
                        </div>
                      ))}
                      {view.entries.length > limit && (
                        <button className="textbtn" onClick={() => more(limit + 30)}>
                          再显示 30 篇
                        </button>
                      )}
                      {!!omit.length && (
                        <button className="textbtn" onClick={() => skip([])}>
                          还原排除项
                        </button>
                      )}
                    </details>
                    {!!view.excluded && (
                      <details>
                        <summary>已排除 {view.excluded} 篇</summary>
                        {Object.entries(view.breakdown).map(([why, count]) => (
                          <small key={why}>
                            {why} · {count}
                          </small>
                        ))}
                      </details>
                    )}
                  </div>
                )}
                <div className="tk-agent">
                  <div className="gd-fields">
                    <label>
                      助手
                      <select
                        disabled={checking}
                        value={provider}
                        onChange={(e) => {
                          pick(e.target.value as Provider)
                          select('')
                          reason('')
                          approve('')
                        }}
                      >
                        <option value="codex">Codex</option>
                        <option value="workbuddy">WorkBuddy</option>
                      </select>
                    </label>
                    <label>
                      模型
                      <select
                        value={model}
                        disabled={!choices.length || checking}
                        onChange={(e) => {
                          select(e.target.value)
                          reason('')
                          approve('')
                        }}
                      >
                        <option value="">{choices.length ? '请选择模型' : '先检测模型'}</option>
                        {choices.map((m) => (
                          <option value={m} key={m}>
                            {client?.labels?.[m] || m}
                          </option>
                        ))}
                      </select>
                    </label>
                    {!!efforts.length && (
                      <label>
                        思考等级
                        <select
                          value={effort}
                          onChange={(e) => {
                            reason(e.target.value)
                            approve('')
                          }}
                        >
                          <option value="">跟随模型</option>
                          {efforts.map((item) => (
                            <option key={item}>{item}</option>
                          ))}
                        </select>
                      </label>
                    )}
                  </div>
                  <div className="tk-line">
                    <small>
                      {choices.length
                        ? '已发现 ' + choices.length + ' 个可选模型'
                        : client?.message || '检测助手，不发送笔记'}
                    </small>
                    <button className="textbtn" disabled={checking} onClick={discover}>
                      <RefreshCw size={14} />
                      {checking ? '检测中…' : '检测模型'}
                    </button>
                  </div>
                </div>
                <label className="gd-file">
                  <input
                    type="checkbox"
                    checked={plan.autoFile}
                    onChange={(e) => change({ autoFile: e.target.checked })}
                  />
                  自动收纳本次新增的导航、小结、归并和安全分类
                </label>
                <label className="gd-file tk-permit">
                  <input
                    type="checkbox"
                    checked={approved}
                    disabled={!allow || !view?.calls || running || outdated}
                    onChange={(e) => approve(e.target.checked ? signature : '')}
                  />
                  我同意将所选正文、标题、范围、日期、类型、证据类型、分类和整理要求发给{' '}
                  {agentName(provider)} 的所选模型，可能消耗额度。
                </label>
                <div className="tk-line">
                  <small>
                    <ShieldCheck size={15} />
                    本机保存任务设置和进度。请先核对隐私。
                  </small>
                  <button
                    className="btn primary"
                    disabled={
                      !view?.calls ||
                      !approved ||
                      !allow ||
                      busy ||
                      running ||
                      outdated ||
                      !!historyError
                    }
                    onClick={() =>
                      view &&
                      run('tasks', {
                        ...preview.spec,
                        provider,
                        model,
                        effort,
                        token: view.token,
                        snapshot: view.snapshot,
                        allow_send: true,
                        auto_file: effective.autoFile,
                      })
                    }
                  >
                    <Play size={15} />
                    {running ? '任务运行中' : '开始整理'}
                  </button>
                </div>
              </>
            )}
          </Organize>
        </div>
        <div>
          {error && (
            <p className="warn" role="alert">
              {error}
            </p>
          )}
          {historyError && <p className="warn">{historyError}</p>}
          <Records
            db={db}
            jobs={jobs}
            open={open}
            review={review}
            busy={busy}
            command={(j, action) =>
              run('tasks/' + j.id, { action, allow_send: action === 'resume' })
            }
          />
          <p className="tk-note">
            <Check size={15} />
            整理参考不会直接进入问答。个人事实、冲突取舍和替换正文仍由你确认。
          </p>
        </div>
      </div>
    </div>
  )
}
