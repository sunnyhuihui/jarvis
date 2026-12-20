import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  AlarmClock,
  Bell,
  Check,
  ChevronRight,
  Clock3,
  LockKeyhole,
  Repeat2,
  Star,
  Trash2,
  UsersRound,
  X,
} from 'lucide-react'
import { api, Dialog, err, type Workspace } from './shared'
import {
  beijingNow,
  kinds,
  macCommand,
  planFromText,
  overlaps,
  plansFromText,
  isReport,
  reportTime,
  type Period,
  repeats,
  shiftTime,
  weekday,
  type MacCommand,
  type Plan,
} from './intent'
import { BatchDialog, ArrangeDialog, ReportDialog } from './DayPlan'
import { isDesktop, MacPanel } from './Desktop'
import { VoiceButton } from './Voice'

export type Item = Plan & {
  id: string
  agent: string
  created: string
  finished: string | null
  version: number
  next: string | null
  anchor: number
  alert: boolean
  snoozed: boolean
  result: string
}
type Run = {
  id: number
  plan: string
  action: 'remind' | 'run' | 'complete' | 'failed'
  stamp: string
  result: string
  actor: string
}
type Data = { now: string; items: Item[]; runs: Run[]; completed_today?: string[]; warning: string }
type Editor = { plan: Plan; item?: Item; after?: () => void; warning?: string }
type Panel =
  | { kind: 'arrange'; scope: string; date: string }
  | { kind: 'report'; period: Period }
  | { kind: 'batch'; text: string; scope: string; after?: () => void }
type Command = { intent: MacCommand; after?: () => void; project?: string }
type Notify = (message: string) => void
export type Agenda = ReturnType<typeof useAgenda>
export const scopeLabel = (s: string) => (s === 'global' ? '全局' : s)
export const effective = (item: Item) => (item.snoozed ? item.next : item.due)
export function when(stamp: string, now: string) {
  const same = (delta: number) => stamp.slice(0, 10) === shiftTime(now, delta * 1440).slice(0, 10)
  const clock = stamp.slice(11)
  return (
    (same(0)
      ? '今天'
      : same(1)
        ? '明天'
        : same(-1)
          ? '昨天'
          : stamp.slice(stamp.slice(0, 4) === now.slice(0, 4) ? 5 : 0, 10)) +
    ' ' +
    clock
  )
}
function empty(scope: string): Plan {
  return {
    scope,
    title: '',
    kind: 'todo',
    priority: false,
    shared: false,
    repeat: 'once',
    due: null,
  }
}
export function useAgenda(
  db: Workspace | undefined,
  tell: Notify,
  ask?: (draft: string, image?: File) => void,
) {
  const [data, update] = useState<Data>({ items: [], runs: [], now: beijingNow(), warning: '' })
  const [loading, load] = useState(true)
  const [failure, fail] = useState('')
  const [editor, edit] = useState<Editor>()
  const [panel, setPanel] = useState<Panel>()
  const arrange = (project = '', date = '') => setPanel({ kind: 'arrange', scope: project, date })
  const report = (period: Period) => setPanel({ kind: 'report', period })
  const batch = (text = '', project = scope, after?: () => void) =>
    setPanel({ kind: 'batch', scope: project, text, after })
  const [mac, control] = useState<Command>()
  const [busy, wait] = useState(false)
  const [alerts, show] = useState(false)
  const [scope, select] = useState('global')
  const [permissions, permission] = useState('unknown')
  const version = useRef(0)
  const scopes = useMemo(
    () =>
      [
        ...new Set([
          'global',
          ...(db?.notes.map((n) => n.scope) || []),
          ...data.items.map((n) => n.scope),
        ]),
      ].sort((a, b) => a.localeCompare(b, 'zh')),
    [db, data.items],
  )
  const refresh = useCallback(async () => {
    const key = ++version.current
    try {
      const value = await api<Data>('planner')
      if (key !== version.current) return
      update(value)
      fail('')
    } catch (e) {
      if (key === version.current) fail(err(e))
    } finally {
      if (key === version.current) load(false)
    }
  }, [])
  const ready = !!db
  useEffect(() => {
    if (!ready) return
    const poll = () => {
      if (!document.hidden) refresh()
    }
    const notify = (e: Event) => permission((e as CustomEvent<string>).detail)
    const alert = () => {
      show(true)
      refresh()
    }
    const open = () => {
      if (!document.querySelector('dialog[open]')) edit({ plan: empty(scope) })
    }
    window.addEventListener('focus', poll)
    window.addEventListener('jarvis-notifications', notify)
    window.addEventListener('jarvis-open-alerts', alert)
    window.addEventListener('jarvis-add-todo', open)
    document.addEventListener('visibilitychange', poll)
    window.dispatchEvent(new Event('jarvis-notification-status'))
    refresh()
    const timer = setInterval(poll, 10000)
    return () => {
      clearInterval(timer)
      window.removeEventListener('focus', poll)
      window.removeEventListener('jarvis-notifications', notify)
      window.removeEventListener('jarvis-open-alerts', alert)
      window.removeEventListener('jarvis-add-todo', open)
      document.removeEventListener('visibilitychange', poll)
    }
  }, [ready, refresh, scope])
  function create(text = '', after?: () => void, project = scope, day?: string) {
    const intent = macCommand(text)
    if (intent) {
      control({ intent, after, project })
      return
    }
    if (plansFromText(text).length > 1) {
      batch(text, project, after)
      return
    }
    const draft = planFromText(text)
    const plan = {
      ...empty(isReport(draft.kind) ? 'global' : project),
      title: draft.title,
      kind: draft.kind,
      repeat: draft.repeat,
      due: draft.due || (day && !draft.unresolved ? day + 'T09:00' : null),
    }
    edit({
      plan,
      after,
      warning: draft.unresolved ? '还没确定提醒时间。可以只记待办，也可以指定时间。' : '',
    })
  }
  function subscribe(period: Period) {
    setPanel(undefined)
    edit({
      plan: {
        ...empty('global'),
        kind: period,
        title: kinds[period],
        due: reportTime(period),
        repeat: 'daily',
      },
    })
  }
  function schedule(project = scope) {
    edit({
      plan: {
        ...empty(project),
        kind: 'briefing',
        title: kinds.briefing,
        due: shiftTime(beijingNow(), 1440).slice(0, 10) + 'T09:00',
        repeat: 'daily',
      },
    })
  }
  function open(item: Item) {
    setPanel(undefined)
    const { title, kind, due, repeat, scope, priority, shared } = item
    edit({ item, plan: { title, kind, due, repeat, scope, priority, shared } })
  }
  function save(item: Item | undefined, payload: object) {
    return write<Item>(
      item ? '/' + item.id : '',
      item ? { expected: item.version, ...payload } : payload,
    )
  }
  async function write<T>(path: string, payload: object) {
    wait(true)
    try {
      const result = await api<T>('planner' + path, payload)
      window.dispatchEvent(new Event('jarvis-sync-agenda'))
      return result
    } finally {
      await refresh()
      wait(false)
    }
  }
  async function act(
    item: Item,
    action: 'complete' | 'reopen' | 'dismiss' | 'snooze',
    minutes?: number,
  ) {
    if (busy) return
    try {
      const result = await save(item, { action, minutes })
      if (action === 'complete')
        tell(result.finished ? '已完成' : '已完成本次，下次 ' + when(result.due!, data.now))
      if (action === 'snooze') tell('将在' + when(result.next!, data.now) + ' 再次提醒')
      if (action === 'reopen') tell('已恢复待办')
    } catch (e) {
      tell(err(e))
    }
  }
  const pending = data.items.filter((t) => t.alert)
  const modals = db && (
    <>
      {!db.readOnly && panel?.kind === 'batch' && (
        <BatchDialog
          text={panel.text}
          items={data.items}
          scope={panel.scope}
          scopes={scopes}
          busy={busy}
          close={() => {
            if (!busy) setPanel(undefined)
          }}
          submit={async (plans) => {
            const result = await write<{ created: number; duplicates: number }>('/batch', { plans })
            setPanel(undefined)
            panel.after?.()
            tell(
              '已添加 ' +
                result.created +
                ' 项' +
                (result.duplicates ? '，跳过 ' + result.duplicates + ' 项重复待办' : ''),
            )
          }}
        />
      )}
      {!db.readOnly && panel?.kind === 'arrange' && (
        <ArrangeDialog
          scope={panel.scope}
          date={panel.date}
          items={data.items}
          scopes={scopes}
          busy={busy}
          close={() => {
            if (!busy) setPanel(undefined)
          }}
          submit={async (prefs, confirm) => {
            const result = await write<{ scheduled: number }>('/arrange', { ...prefs, confirm })
            setPanel(undefined)
            tell('已安排 ' + result.scheduled + ' 项待办 · ' + prefs.date)
          }}
        />
      )}
      {!db.readOnly && panel?.kind === 'report' && (
        <ReportDialog
          initial={panel.period}
          items={data.items}
          schedule={subscribe}
          open={open}
          arrange={() => arrange()}
          close={() => setPanel(undefined)}
        />
      )}
      {editor && !db.readOnly && (
        <PlanDialog
          key={editor.item?.id}
          initial={editor}
          items={data.items}
          whisper={db.media.voice}
          notify={isDesktop() && !db.demo && permissions !== 'enabled'}
          scopes={scopes}
          busy={busy}
          close={() => edit(undefined)}
          again={() =>
            edit({ plan: { ...editor.plan, due: shiftTime(beijingNow(), 10), shared: false } })
          }
          submit={async (plan) => {
            const { item, after } = editor
            const value = await save(
              item,
              item ? (plan ? { action: 'edit', plan } : { action: 'delete' }) : plan!,
            )
            edit(undefined)
            if (plan) {
              after?.()
              tell(
                (item ? '已更新' : '已保存') +
                  (value.due ? ' · ' + when(value.due, data.now) : ' · 无提醒'),
              )
            } else tell('已删除')
          }}
        />
      )}
      {mac && (
        <MacPanel
          intent={mac.intent}
          close={() => control(undefined)}
          batch={(text) => {
            control(undefined)
            batch(text, mac.project ?? scope, mac.after)
          }}
          ask={
            ask &&
            ((draft, image) => {
              control(undefined)
              mac.after?.()
              ask(draft, image)
            })
          }
          success={(message) => {
            mac.after?.()
            control(undefined)
            tell(message)
          }}
        />
      )}
    </>
  )
  return {
    ...data,
    loading,
    failure,
    refresh,
    create,
    arrange,
    report,
    batch,
    schedule,
    open,
    act,
    busy,
    scope,
    select,
    scopes,
    pending,
    alerts,
    show,
    permissions,
    modals,
    control,
  }
}

function PlanDialog({
  initial,
  items,
  scopes,
  whisper,
  notify,
  busy,
  submit,
  again,
  close,
}: {
  initial: Editor
  items: Item[]
  scopes: string[]
  whisper: boolean
  notify: boolean
  busy: boolean
  submit: (p?: Plan) => Promise<void>
  again: () => void
  close: () => void
}) {
  const [plan, replace] = useState(initial.plan)
  const [error, fail] = useState('')
  const [speaking, record] = useState(false)
  const [deleting, remove] = useState(false)
  const { item } = initial
  const now = beijingNow(),
    task = plan.kind !== 'todo'
  const patch = (change: Partial<Plan>) => {
    replace({ ...plan, ...change })
    fail('')
    remove(false)
  }
  function speak(input: string) {
    const parsed = planFromText(input)
    const kind = parsed.kind !== 'todo' ? parsed.kind : plan.kind
    patch({
      title: parsed.kind === 'todo' ? (plan.title + parsed.title).trim() : parsed.title,
      kind,
      scope: isReport(kind) ? 'global' : plan.scope,
      shared: kind === 'todo' && plan.shared,
      ...(parsed.due ? { due: parsed.due, repeat: parsed.repeat } : {}),
    })
  }
  const suggestion = !task && !plan.due ? planFromText(plan.title, now) : null
  const nextMorning = shiftTime(now, 1440).slice(0, 10) + 'T09:00'
  const weekend = plan.repeat === 'weekdays' && plan.due && [0, 6].includes(weekday(plan.due))
  const invalid = weekend
    ? '工作日从周一到周五，请调整首次日期。'
    : plan.title.length > 180
      ? '标题最多 180 个字符。'
      : null
  return (
    <Dialog
      title={item?.finished ? '完成记录' : item ? '编辑安排' : '添加待办或定时任务'}
      classes="plan-dialog editor"
      close={() => {
        if (!busy) close()
      }}
    >
      <form
        onSubmit={(e) => {
          e.preventDefault()
          if (!busy && !speaking && !invalid && !deleting && !item?.finished)
            submit(plan).catch((e) => fail(err(e)))
        }}
      >
        {item?.finished ? (
          <div className="plan-finished">
            <h3>{plan.title}</h3>
            <p>
              {scopeLabel(plan.scope)} · {kinds[plan.kind]} · {when(item.finished, now)} 完成
            </p>
            {item.result && <p>{item.result}</p>}
          </div>
        ) : (
          <>
            <div className="plan-kinds">
              {(Object.keys(kinds) as Plan['kind'][]).map((kind) => (
                <button
                  key={kind}
                  disabled={busy || speaking}
                  type="button"
                  aria-pressed={plan.kind === kind}
                  onClick={() =>
                    patch({
                      kind,
                      shared: kind === 'todo' && plan.shared,
                      scope: isReport(kind) ? 'global' : initial.plan.scope,
                      title:
                        !plan.title ||
                        Object.values(kinds).includes(
                          plan.title as (typeof kinds)[keyof typeof kinds],
                        )
                          ? kind === 'todo'
                            ? ''
                            : kinds[kind]
                          : plan.title,
                      due:
                        isReport(kind) && kind !== plan.kind
                          ? reportTime(kind)
                          : kind === 'todo'
                            ? plan.due
                            : plan.due || nextMorning,
                      repeat: isReport(kind) && kind !== plan.kind ? 'daily' : plan.repeat,
                    })
                  }
                >
                  {kinds[kind]}
                </button>
              ))}
            </div>
            <div className="plan-title">
              <input
                aria-label="待办标题"
                data-focus
                required
                maxLength={180}
                placeholder="要做什么？"
                value={plan.title}
                readOnly={speaking}
                onChange={(e) => patch({ title: e.target.value })}
              />
              <VoiceButton input={speak} active={record} disabled={busy} whisper={whisper} />
              <button
                type="button"
                title="重要"
                aria-label="重要"
                className="icon"
                aria-pressed={plan.priority}
                onClick={() => patch({ priority: !plan.priority })}
              >
                <Star size={17} fill={plan.priority ? 'currentColor' : 'none'} />
              </button>
            </div>
            {suggestion?.due && suggestion.title && (
              <button
                type="button"
                className="plan-suggestion"
                disabled={busy || speaking}
                onClick={() =>
                  patch({
                    kind: suggestion.kind,
                    scope: isReport(suggestion.kind) ? 'global' : plan.scope,
                    title: suggestion.title,
                    due: suggestion.due,
                    repeat: suggestion.repeat,
                    shared: plan.shared && suggestion.kind === 'todo',
                  })
                }
              >
                <Clock3 size={14} />
                应用识别时间 · {when(suggestion.due, now)}
                {suggestion.repeat === 'once' ? '' : ' · ' + repeats[suggestion.repeat]}
              </button>
            )}
            {!isReport(plan.kind) && (
              <label className="plan-field">
                <span>所属项目</span>
                <input
                  required
                  maxLength={120}
                  list="plan-scopes"
                  value={plan.scope}
                  onChange={(e) => patch({ scope: e.target.value })}
                  placeholder="项目范围或 global"
                />
              </label>
            )}
            <datalist id="plan-scopes">
              {scopes.map((s) => (
                <option key={s} value={s}>
                  {scopeLabel(s)}
                </option>
              ))}
            </datalist>
            <div className="plan-field">
              <span>{task ? '首次执行' : '提醒时间'}</span>
              <input
                type="datetime-local"
                aria-label="提醒时间"
                min="2000-01-01T00:00"
                max="2100-12-31T23:59"
                required={task || plan.repeat !== 'once'}
                value={plan.due || ''}
                onChange={(e) => patch({ due: e.target.value || null })}
              />
              <select
                aria-label="重复"
                value={plan.repeat}
                onChange={(e) =>
                  patch({ repeat: e.target.value as Plan['repeat'], due: plan.due || nextMorning })
                }
              >
                {Object.entries(repeats).map(([key, value]) => (
                  <option key={key} value={key}>
                    {value}
                  </option>
                ))}
              </select>
            </div>
            <div className="plan-presets">
              <button type="button" onClick={() => patch({ due: shiftTime(now, 10) })}>
                10 分钟后
              </button>
              <button type="button" onClick={() => patch({ due: shiftTime(now, 60) })}>
                1 小时后
              </button>
              <button type="button" onClick={() => patch({ due: nextMorning })}>
                明早 9 点
              </button>
              {!task && (
                <button type="button" onClick={() => patch({ due: null, repeat: 'once' })}>
                  不提醒
                </button>
              )}
            </div>
            {!task && (
              <label className="plan-share">
                <input
                  type="checkbox"
                  checked={plan.shared}
                  onChange={(e) => patch({ shared: e.target.checked })}
                />
                <UsersRound size={16} />
                允许已接入的 Agent 读取这条待办
              </label>
            )}
            <div className="plan-help">
              {task ? (
                <>
                  <Clock3 size={16} />
                  <span>
                    {isReport(plan.kind)
                      ? '汇总所有项目的待办。提醒中心显示统计，点开查看实时清单。'
                      : plan.kind === 'health'
                        ? '自动检查本项目的知识健康度，在执行记录里查看结果。'
                        : '统计项目里逾期、今天到期和重要待办，列出待复核记忆和可用依据的数量。'}
                    仅在本机计算，服务关闭期间错过的任务会在下次启动时补跑一次。
                  </span>
                </>
              ) : (
                <>
                  <LockKeyhole size={16} />
                  <span>
                    {plan.shared
                      ? '此项目的共享待办可通过 project_brief 读取。拥有直接写入权限的助手还可完成此项。'
                      : '仅你可见，待办不会进入知识问答或 Agent 记忆。'}
                  </span>
                </>
              )}
            </div>
            {!task && overlaps(plan.due, items, item?.id) && (
              <p className="plan-hint" role="status">
                同一时间已有待办，可以调整提醒时间或保留两项。
              </p>
            )}
            {notify && plan.due && (
              <p className="plan-hint">当前仅在应用内提醒。保存后可点右上角铃铛开启系统通知。</p>
            )}
            {!plan.due && initial.warning && <p className="plan-hint">{initial.warning}</p>}
            {plan.due && plan.due <= now && item?.due !== plan.due && (
              <p className="plan-hint">设定时间已到，保存后将尽快处理。</p>
            )}
          </>
        )}
        {(error || invalid) && <p role="alert">{error || invalid}</p>}
        <footer>
          {item && (
            <button
              type="button"
              className="icon remove-plan"
              disabled={busy}
              title="删除"
              aria-label="删除"
              onClick={() => remove(!deleting)}
            >
              <Trash2 size={16} />
            </button>
          )}
          {deleting ? (
            <>
              <small>同时移除执行记录</small>
              <button type="button" className="btn" onClick={() => remove(false)}>
                保留
              </button>
              <button
                type="button"
                className="btn primary"
                disabled={busy}
                onClick={() => submit().catch((e) => fail(err(e)))}
              >
                确认删除
              </button>
            </>
          ) : item?.finished ? (
            <>
              <button type="button" className="btn" onClick={close}>
                关闭
              </button>
              <button type="button" className="btn primary" onClick={again}>
                再次安排
              </button>
            </>
          ) : (
            <>
              <small>{plan.due ? '北京时间 · ' + when(plan.due, now) : '可以稍后设置时间'}</small>
              <button type="button" className="btn" disabled={busy} onClick={close}>
                取消
              </button>
              <button
                type="submit"
                className="btn primary"
                disabled={busy || speaking || !plan.title.trim() || !plan.scope.trim() || !!invalid}
              >
                {item ? '保存修改' : task ? '创建任务' : '添加待办'}
              </button>
            </>
          )}
        </footer>
      </form>
    </Dialog>
  )
}

export function BellButton({ agenda }: { agenda: Agenda }) {
  const n = agenda.pending.length
  return (
    <button
      className="icon bell-button"
      title="提醒中心"
      aria-label="提醒中心"
      onClick={() => agenda.show(true)}
    >
      <Bell size={17} />
      {!!n && <b>{n > 9 ? '9+' : n}</b>}
    </button>
  )
}

export function Alerts({ db, agenda, desk }: { db: Workspace; agenda: Agenda; desk: () => void }) {
  const { alerts, pending, show, permissions } = agenda
  const [first] = pending
  const [hide, dismiss] = useState('')
  const key = first && first.id + first.version
  function open() {
    show(false)
    desk()
  }
  if (!alerts) {
    if (!first || hide === key) return null
    return (
      <div className="alert-toast" role="status">
        <AlarmClock size={21} />
        <button type="button" onClick={() => show(true)}>
          <span>{first.title}</span>
          <small>
            {first.result ||
              (pending.length > 1
                ? '还有 ' + (pending.length - 1) + ' 项提醒'
                : '到时间了，点此查看')}
          </small>
        </button>
        {first.kind === 'todo' && (
          <button
            className="btn"
            disabled={agenda.busy}
            onClick={() => agenda.act(first, 'snooze', 10)}
          >
            10 分钟后
          </button>
        )}
        <button type="button" className="icon" aria-label="隐藏提示" onClick={() => dismiss(key)}>
          <X size={16} />
        </button>
      </div>
    )
  }
  const desktop = isDesktop() && !db.readOnly && !db.demo
  return (
    <Dialog title="提醒中心" classes="alarm-center" close={() => show(false)}>
      <div className="alarm-status">
        <Bell size={16} />
        <div>
          <strong>{desktop && permissions === 'enabled' ? '系统通知已开启' : '应用内提醒'}</strong>
          <small>
            {!desktop
              ? '使用 Mac 桌面版可开启系统通知。'
              : permissions === 'enabled'
                ? '锁屏不显示待办标题，系统保留最近 48 次提醒。'
                : permissions === 'denied'
                  ? '请在系统设置 → 通知 → Jarvis 中允许通知。'
                  : permissions === 'error'
                    ? '同步通知失败，仍可使用应用内提醒。'
                    : '允许 macOS 在你离开窗口时提醒。'}
          </small>
        </div>
        {desktop && (
          <button
            type="button"
            className="btn"
            data-host={permissions === 'enabled' ? 'mute-notifications' : 'notify'}
          >
            {permissions === 'enabled'
              ? '关闭通知'
              : permissions === 'denied'
                ? '系统设置'
                : '开启通知'}
          </button>
        )}
      </div>
      {!first ? (
        <div className="alarm-empty">
          <Check size={24} />
          没有待处理的提醒
        </div>
      ) : (
        pending.map((t) => (
          <div className="alarm-row" key={t.id}>
            <div>
              <strong>{t.title}</strong>
              <small>
                {t.result || (t.due && when(t.due, agenda.now))} ·{' '}
                {isReport(t.kind) ? '所有项目' : scopeLabel(t.scope)}
              </small>
              {isReport(t.kind) && (
                <button
                  className="textbtn"
                  onClick={() => {
                    if (isReport(t.kind)) {
                      show(false)
                      agenda.report(t.kind)
                    }
                  }}
                >
                  查看{kinds[t.kind]}
                </button>
              )}
            </div>
            {t.kind === 'todo' && (
              <>
                <button
                  className="textbtn"
                  disabled={agenda.busy}
                  onClick={() => agenda.act(t, 'snooze', 10)}
                >
                  10 分钟后
                </button>
                <button
                  className="textbtn"
                  disabled={agenda.busy}
                  onClick={() => agenda.act(t, 'snooze', 60)}
                >
                  1 小时后
                </button>
                <button
                  className="btn"
                  disabled={agenda.busy}
                  onClick={() => agenda.act(t, 'complete')}
                >
                  完成
                </button>
              </>
            )}
            <button
              className="icon"
              disabled={agenda.busy}
              title="我知道了"
              aria-label={'知道了 · ' + t.title}
              onClick={() => agenda.act(t, 'dismiss')}
            >
              <X size={15} />
            </button>
          </div>
        ))
      )}
      <footer>
        <small>
          <Repeat2 size={13} /> 所有时间均为北京时间
        </small>
        <button className="textbtn" onClick={open}>
          查看个人助理
          <ChevronRight size={15} />
        </button>
      </footer>
    </Dialog>
  )
}
