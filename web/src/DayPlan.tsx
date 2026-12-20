import { useEffect, useState } from 'react'
import {
  CalendarClock,
  ChevronRight,
  Clock3,
  LockKeyhole,
  Moon,
  Star,
  Sunrise,
  X,
} from 'lucide-react'
import { api, Dialog, err } from './shared'
import {
  beijingNow,
  kinds,
  plansFromText,
  overlaps,
  repeats,
  shiftTime,
  weekday,
  type Period,
  type Plan,
} from './intent'
import type { Item } from './Agenda'
import './dayplan.css'

type Shared = { close: () => void; busy: boolean; scopes: string[] }
type Draft = Pick<Plan, 'title' | 'kind' | 'repeat' | 'due'> & { unresolved: boolean }
const project = (scope: string) => (scope === 'global' ? '全局' : scope)

export function BatchDialog({
  text,
  items,
  scope,
  scopes,
  busy,
  close,
  submit,
}: Shared & {
  text: string
  items: Item[]
  scope: string
  submit: (plans: Plan[]) => Promise<void>
}) {
  const [raw, write] = useState(text)
  const [target, select] = useState(scope)
  const [rows, setRows] = useState<Draft[]>(() => plansFromText(text))
  const [error, fail] = useState('')
  function patch(index: number, fields: Partial<Draft>) {
    setRows(rows.map((r, i) => (index === i ? { ...r, ...fields } : r)))
    fail('')
  }
  const invalid =
    rows.length > 20
      ? '一次最多保存 20 项，请分批添加。'
      : rows.some((r) => r.kind !== 'todo')
        ? '晨晚报、项目简报和检查需要单独设置。请移除对应行。'
        : rows.some((r) => !r.title.trim() || r.title.length > 180)
          ? '每行需要 1 到 180 个字的标题。'
          : rows.some((r) => r.repeat !== 'once' && !r.due)
            ? '重复待办需要设置首次时间。'
            : rows.some((r) => r.repeat === 'weekdays' && r.due && [0, 6].includes(weekday(r.due)))
              ? '请把工作日提醒调整到周一至周五。'
              : ''
  async function save() {
    if (invalid || !rows.length || busy) return
    try {
      await submit(
        rows.map(({ title, repeat, due }) => ({
          title: title.trim(),
          repeat,
          due,
          kind: 'todo',
          priority: false,
          shared: false,
          scope: target,
        })),
      )
    } catch (e) {
      fail(err(e))
    }
  }
  return (
    <Dialog title="批量添加待办" classes="day-panel batch-dialog editor" close={close}>
      <textarea
        aria-label="待办清单"
        data-focus={!text || undefined}
        placeholder={'每行写一件事，或试试\n明天九点写周报，下午三点开会'}
        rows={3}
        maxLength={4000}
        value={raw}
        disabled={busy}
        onChange={(e) => {
          write(e.target.value)
          setRows(plansFromText(e.target.value))
          fail('')
        }}
      />
      <div className="day-options">
        <span>预览 · {rows.length} 项</span>
        <label>
          所属项目
          <select
            aria-label="批量添加到项目"
            value={target}
            onChange={(e) => select(e.target.value)}
          >
            {scopes.map((s) => (
              <option key={s} value={s}>
                {project(s)}
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className="batch-rows">
        {rows.length <= 20 &&
          rows.map((r, i) => (
            <div className="batch-line" key={i}>
              <input
                aria-label={'第' + (i + 1) + '项标题'}
                placeholder="待办标题"
                value={r.title}
                onChange={(e) => patch(i, { title: e.target.value })}
              />
              <input
                aria-label={'第' + (i + 1) + '项时间'}
                type="datetime-local"
                value={r.due || ''}
                onChange={(e) => patch(i, { due: e.target.value || null, unresolved: false })}
              />
              <select
                aria-label={'第' + (i + 1) + '项重复'}
                value={r.repeat}
                onChange={(e) => patch(i, { repeat: e.target.value as Plan['repeat'] })}
              >
                {Object.entries(repeats).map(([key, v]) => (
                  <option value={key} key={key}>
                    {v}
                  </option>
                ))}
              </select>
              <button
                className="icon"
                disabled={busy}
                aria-label={'移除第' + (i + 1) + '项'}
                onClick={() => setRows(rows.filter((_, idx) => i !== idx))}
              >
                <X size={15} />
              </button>
              {r.due &&
                (overlaps(r.due, items) ||
                  rows.some((other, j) => j !== i && r.due === other.due)) && (
                  <small>同一时间还有待办，请核对。</small>
                )}
              {r.unresolved && !r.due && <small>未识别到时间，将保存为未排期待办。</small>}
              {r.due && r.due <= beijingNow() && <small>设定时间已到，请核对日期。</small>}
            </div>
          ))}
      </div>
      {(invalid || error) && (
        <p className="warn" role="alert">
          {invalid || error}
        </p>
      )}
      <footer>
        <small>
          <LockKeyhole size={14} />
          私人待办 · 北京时间 · 自动跳过重复项
        </small>
        <button className="btn" disabled={busy} onClick={close}>
          取消
        </button>
        <button className="btn primary" disabled={busy || !rows.length || !!invalid} onClick={save}>
          保存 {rows.length} 项
        </button>
      </footer>
    </Dialog>
  )
}

export type Slot = { id: string; version: number; due: string }
type Preview = { slots: Slot[]; remaining: number }
type Options = {
  date: string
  start: string
  end: string
  minutes: number
  lunch: boolean
  overdue: boolean
  scope: string
}

export function ArrangeDialog({
  scope,
  date,
  items,
  scopes,
  busy,
  close,
  submit,
}: Shared & {
  scope: string
  date: string
  items: Item[]
  submit: (options: Options, confirm: Slot[]) => Promise<void>
}) {
  const now = beijingNow()
  const tomorrow = shiftTime(now, 1440).slice(0, 10)
  const [prefs, change] = useState<Options>({
    scope,
    date: date || (now.slice(11) >= '17:30' ? tomorrow : now.slice(0, 10)),
    start: '09:00',
    end: '18:00',
    minutes: 30,
    lunch: true,
    overdue: false,
  })
  const [preview, load] = useState<Preview>()
  const [excluded, exclude] = useState<string[]>([])
  const [error, fail] = useState('')

  const byID = new Map(items.map((it) => [it.id, it]))
  const chosen = preview?.slots.filter((s) => !excluded.includes(s.id)) || []
  const stale = preview?.slots.some((s) => byID.get(s.id)?.version !== s.version)
  const invalid =
    !prefs.date ||
    !prefs.start ||
    !prefs.end ||
    prefs.start >= prefs.end ||
    prefs.date < now.slice(0, 10)
  function patch(fields: Partial<Options>) {
    load(undefined)
    fail('')
    change({ ...prefs, ...fields })
  }
  useEffect(() => {
    if (invalid) return
    let live = true
    api<Preview>('planner/arrange', prefs)
      .then((value) => {
        if (live) {
          load(value)
          exclude([])
        }
      })
      .catch((e) => {
        if (live) fail(err(e))
      })
    return () => {
      live = false
    }
  }, [prefs, invalid])
  return (
    <Dialog title="智能排期" classes="day-panel arrange-dialog" close={close}>
      <p>优先安排星标待办，避开所有项目已有的待办时间。勾选后才会更新提醒。</p>
      <div className="day-options">
        <input
          type="date"
          aria-label="排期日期"
          min={now.slice(0, 10)}
          value={prefs.date}
          onChange={(e) => patch({ date: e.target.value })}
        />
        <div className="switch">
          {[now.slice(0, 10), tomorrow].map((d, i) => (
            <button
              className={prefs.date === d ? 'on' : ''}
              key={d}
              onClick={() => patch({ date: d })}
            >
              {i ? '明天' : '今天'}
            </button>
          ))}
        </div>
        <select
          aria-label="待排期项目"
          className="push"
          value={prefs.scope}
          onChange={(e) => patch({ scope: e.target.value })}
        >
          <option value="">全部项目</option>
          {scopes.map((s) => (
            <option key={s} value={s}>
              {project(s)}
            </option>
          ))}
        </select>
      </div>
      <div className="day-options">
        <Clock3 size={16} />
        <input
          type="time"
          aria-label="开始时间"
          value={prefs.start}
          onChange={(e) => patch({ start: e.target.value })}
        />
        至
        <input
          type="time"
          aria-label="结束时间"
          value={prefs.end}
          onChange={(e) => patch({ end: e.target.value })}
        />
        <label className="push">
          间隔
          <select
            aria-label="提醒间隔"
            value={prefs.minutes}
            onChange={(e) => patch({ minutes: Number(e.target.value) })}
          >
            {[15, 30, 45, 60].map((n) => (
              <option key={n} value={n}>
                {n} 分钟
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className="day-options">
        <label>
          <input
            type="checkbox"
            checked={prefs.lunch}
            onChange={(e) => patch({ lunch: e.target.checked })}
          />
          避开 12:00 – 13:00
        </label>
        <label>
          <input
            type="checkbox"
            checked={prefs.overdue}
            onChange={(e) => patch({ overdue: e.target.checked })}
          />
          包括逾期的单次待办
        </label>
      </div>
      {invalid ? (
        <p className="warn">请核对日期和起止时间。</p>
      ) : error || stale ? (
        <div role="alert" className="warn">
          {error || '待办已更新，请重新预览。'}
          <button
            className="textbtn"
            onClick={() => {
              patch({})
            }}
          >
            重新预览
          </button>
        </div>
      ) : !preview ? (
        <p role="status">正在查找空档…</p>
      ) : (
        <div className="slot-list">
          {preview.slots.map((s) => {
            const t = byID.get(s.id)!
            return (
              <label className="slot" key={s.id}>
                <input
                  type="checkbox"
                  checked={!excluded.includes(s.id)}
                  onChange={(e) =>
                    exclude(
                      e.target.checked ? excluded.filter((id) => id !== s.id) : [...excluded, s.id],
                    )
                  }
                />
                <time>{s.due.slice(11)}</time>
                {t.priority && <Star size={14} fill="currentColor" />}
                <span>{t.title}</span>
                <small>
                  {t.shared ? '已共享 · ' : ''}
                  {project(t.scope)}
                </small>
              </label>
            )
          })}
          {!!preview.remaining && (
            <p>还有 {preview.remaining} 项没有空档，暂时保留原状。可以缩短间隔或调整时间。</p>
          )}
          {!preview.slots.length && !preview.remaining && (
            <p>没有待排期的事项。先记下不带时间的待办，或勾选逾期事项。</p>
          )}
        </div>
      )}
      <footer>
        <small>北京时间 · 仅参考 Jarvis 待办</small>
        <button className="btn" disabled={busy} onClick={close}>
          取消
        </button>
        <button
          className="btn primary"
          disabled={busy || invalid || !!stale || !!error || !chosen.length}
          onClick={() => submit(prefs, chosen).catch((e) => fail(err(e)))}
        >
          安排 {chosen.length} 项
        </button>
      </footer>
    </Dialog>
  )
}

type Entry = Pick<Item, 'id' | 'title' | 'scope'> & { at: string; priority?: boolean }
const buckets = { late: '已逾期', today: '今天接下来', tomorrow: '明日安排', done: '今天已完成' }
type Bucket = keyof typeof buckets
type Report = Record<Bucket, Entry[]> & { summary: string; now: string; unscheduled: number }
export function ReportDialog({
  initial,
  items,
  close,
  schedule,
  open,
  arrange,
}: {
  initial: Period
  items: Item[]
  close: () => void
  schedule: (period: Period) => void
  open: (t: Item) => void
  arrange: () => void
}) {
  const [period, set] = useState(initial)
  const [report, load] = useState<Report>()
  const [error, fail] = useState('')
  const morning = period === 'morning'
  const order: Bucket[] = morning
    ? ['late', 'today', 'tomorrow']
    : ['done', 'late', 'today', 'tomorrow']
  useEffect(() => {
    let live = true
    api<Report>('planner/report?period=' + period)
      .then((value) => {
        if (live) {
          load(value)
          fail('')
        }
      })
      .catch((e) => {
        if (live) fail(err(e))
      })
    return () => {
      live = false
    }
  }, [period, items])
  const active = items.find((it) => it.kind === period && !it.finished)
  return (
    <Dialog title="晨晚报" classes="day-panel report-dialog" close={close}>
      <div className="plan-kinds">
        {(['morning', 'evening'] as const).map((p) => (
          <button
            key={p}
            aria-pressed={period === p}
            onClick={() => {
              if (period !== p) {
                load(undefined)
                set(p)
              }
            }}
          >
            {p === 'morning' ? <Sunrise size={17} /> : <Moon size={17} />}
            {kinds[p]}
          </button>
        ))}
      </div>
      {error ? (
        <p role="alert">{error}</p>
      ) : report ? (
        <>
          <h3>{report.summary}</h3>
          <small>所有项目 · 北京时间 {report.now.replace('T', ' ')} · 实时更新</small>
          <div className="slot-list">
            {order.map((key) =>
              !report[key].length ? null : (
                <div key={key}>
                  <h4>
                    {buckets[key]} · {report[key].length}
                  </h4>
                  {report[key].map((entry, i) => {
                    const task = items.find((t) => t.id === entry.id)
                    return (
                      <button
                        className="slot"
                        key={i}
                        disabled={!task}
                        onClick={() => task && open(task)}
                      >
                        <time>
                          {key === 'late'
                            ? entry.at.slice(5).replace('T', ' ')
                            : entry.at.slice(11)}
                        </time>
                        {entry.priority && <Star size={13} fill="currentColor" />}
                        <span>{entry.title}</span>
                        <small>{project(entry.scope)}</small>
                        <ChevronRight size={14} />
                      </button>
                    )
                  })}
                </div>
              ),
            )}
            {!order.some((k) => report[k].length) && <p>今天和明天都没有排期。</p>}
          </div>
          {(report.unscheduled > 0 || report.late.length > 0) && (
            <button className="textbtn" onClick={arrange}>
              智能排期 · {report.unscheduled} 项未排期，{report.late.length} 项逾期
              <ChevronRight size={14} />
            </button>
          )}
        </>
      ) : (
        <p>读取本机安排…</p>
      )}
      <footer>
        <small>{active ? '下次 ' + active.due?.replace('T', ' ') : '可以定时提醒你查看'}</small>
        <button className="btn primary" onClick={() => (active ? open(active) : schedule(period))}>
          <CalendarClock size={15} />
          {active ? '调整' + kinds[period] : '订阅' + kinds[period]}
        </button>
      </footer>
    </Dialog>
  )
}
