import { useEffect, useState, useRef, useCallback } from 'react'
import {
  ArrowUpRight,
  CalendarDays,
  CalendarClock,
  Check,
  CheckCircle2,
  ChevronRight,
  Eye,
  Flame,
  ArrowRight,
  Layers3,
  Plus,
  ScanFace,
  Star,
  TrendingUp,
  X,
} from 'lucide-react'
import {
  api,
  err,
  date,
  categories,
  Dot,
  type Workspace,
  type Note,
  type Full,
  type Open,
} from './shared'
import { Growth } from './Growth'
import { Body } from './panels'
import './memory.css'

type DailyData = {
  date: string
  summaries: string[]
  created: string[]
  recent: string[]
  activity: { date: string; created: number; modified: number }[]
  queue: string[]
  reviewed: string[]
  overdue: number
  next_due: Record<string, string>
  streak: number
}
type ProfileData = {
  facts: string[]
  preferences: string[]
  profiles: string[]
  interests: { tag: string; count: number; ids: string[] }[]
}
type Props = { db: Workspace; open: Open }
type Toast = (message: string) => void
const shortDate = (day: string) => day.slice(5).replace('-', '/')

function useReport<T>(name: string, db: Workspace) {
  const [data, show] = useState<T>()
  const [error, fail] = useState('')
  const generation = useRef(0)
  const load = useCallback(async () => {
    const request = ++generation.current
    try {
      const next = await api<T>(name)
      if (request === generation.current) {
        show(next)
        fail('')
      }
    } catch (e) {
      if (request === generation.current) fail(err(e))
    }
  }, [name])
  useEffect(() => {
    load()
    if (name !== 'daily') return
    const id = window.setInterval(() => {
      if (!document.hidden) load()
    }, 60000)
    window.addEventListener('focus', load)
    return () => {
      clearInterval(id)
      window.removeEventListener('focus', load)
    }
  }, [db, load, name])
  const status = error ? (
    <div className="warn" role="alert">
      {error} <button onClick={load}>重试</button>
    </div>
  ) : (
    <small role="status">正在读取…</small>
  )
  return { data, error, status, load }
}

function Activity({ report }: { report: DailyData }) {
  const max = Math.max(1, ...report.activity.map((d) => d.created + d.modified))
  const today = new Date(report.date + 'T12:00:00+08:00')
  const title = new Intl.DateTimeFormat('zh-CN', {
    month: 'long',
    day: 'numeric',
    timeZone: 'Asia/Shanghai',
  }).format(today)
  return (
    <div className="memory-grid overview">
      <div className="dateline">
        <h2>
          {title}
          <span>星期{'日一二三四五六'[today.getUTCDay()]}</span>
        </h2>
        <p>
          今天新增 <b>{report.created.length}</b> 篇，更新 <b>{report.recent.length}</b> 篇
        </p>
        <div className="streak">
          <Flame />
          连续复习 {report.streak} 天{report.overdue > 0 && <span> · {report.overdue} 篇逾期</span>}
        </div>
        <svg className="horizon" viewBox="0 0 300 160" fill="none" aria-hidden="true">
          <defs>
            <linearGradient id="sun" x2="0" y2="1">
              <stop stopColor="#ff9462" />
              <stop offset="1" stopColor="#ffcb93" />
            </linearGradient>
            <linearGradient id="mist">
              <stop stopColor="#fff7ee" />
              <stop offset="1" stopColor="#f6b691" />
            </linearGradient>
          </defs>
          <circle cx="199" cy="75" r="41" fill="url(#sun)" />
          <path d="M55 132Q130 75 173 90T300 60V160H55Z" fill="#ffe3c9" />
          <path d="M20 150C90 100 120 96 170 103S247 78 300 78V160H20Z" fill="url(#mist)" />
          <path d="M0 155Q86 106 177 126T300 109V160H0Z" fill="#fff0df" />
          <path d="M96 160C210 135 230 99 300 107V160Z" fill="url(#mist)" />
          <g stroke="#9a6550" strokeLinecap="round" strokeWidth="1.6">
            <path d="M110 51q6-1 10 4 2-6 9-8M137 36q4-1 7 2 2-4 7-6M89 67q4-1 6 2 1-4 6-6" />
          </g>
        </svg>
      </div>
      <section className="week">
        <header>
          <h3>近七天笔记</h3>
          <small>
            <i />
            新增
            <i />
            更新
          </small>
        </header>
        <div className="bars">
          {report.activity.map((d) => (
            <div key={d.date} title={d.date + ' 新增 ' + d.created + ' 篇，更新 ' + d.modified + ' 篇'}>
              <div className={d.modified ? 'bar' : 'bar single'}>
                <small>{d.modified + d.created}</small>
                <i style={{ height: (d.modified / max) * 54 + 'px' }} />
                <i style={{ height: (d.created / max) * 54 + 'px' }} />
              </div>
              <small>{report.date === d.date ? '今天' : shortDate(d.date)}</small>
            </div>
          ))}
        </div>
      </section>
    </div>
  )
}

function Study({
  db,
  note,
  open,
  load,
  tell,
  due,
}: { note: Note; load: () => Promise<void>; tell: Toast; due?: string } & Props) {
  const [full, read] = useState<Full>()
  const [busy, wait] = useState(false)
  const [error, fail] = useState('')
  async function reveal() {
    wait(true)
    fail('')
    try {
      const result = await api<Full>('notes/' + note.id)
      if (result.sha256 !== note.sha256) throw new Error('笔记已更新，请等待同步后再试。')
      read(result)
    } catch (e) {
      fail(err(e))
    } finally {
      wait(false)
    }
  }
  async function rate(rating: string) {
    if (!full || busy) return
    wait(true)
    fail('')
    try {
      const saved = await api<{ next_due: string }>('notes/' + full.id + '/review', {
        rating,
        expected: full.sha256,
      })
      tell('已记录，下次复习在 ' + saved.next_due)
      await load()
    } catch (e) {
      fail(err(e))
      await load()
    } finally {
      wait(false)
    }
  }
  return (
    <div className={'study' + (full ? ' revealed' : '')}>
      <header>
        <span>
          <Dot id={note.category} />
          {categories[note.category].label}
        </span>
        <span>{due ? shortDate(due) + ' 到期' : '首次复习'}</span>
        <button className="textbtn push" onClick={() => open(note.id)}>
          原笔记 <ArrowUpRight />
        </button>
      </header>
      <div className="study-text">
        <h2>{note.title}</h2>
        {full ? (
          <article tabIndex={0}>
            <Body note={full} db={db} open={open} />
          </article>
        ) : (
          <p>还记得这篇笔记的要点吗？</p>
        )}
      </div>
      {error && (
        <div role="alert" className="warn">
          {error}
        </div>
      )}
      {!full ? (
        <button className="btn primary" disabled={busy} onClick={reveal}>
          <Eye />
          {busy ? '读取中…' : '查看内容'}
        </button>
      ) : db.readOnly ? (
        <small>只读模式下不记录复习进度</small>
      ) : (
        <footer className="ratings">
          <button className="btn" disabled={busy} onClick={() => rate('again')}>
            需要再看
          </button>
          <button className="btn primary" disabled={busy} onClick={() => rate('good')}>
            <Check />
            记住了
          </button>
          <button className="btn" disabled={busy} onClick={() => rate('easy')}>
            很熟悉
          </button>
        </footer>
      )}
    </div>
  )
}
function notesFor(db: Workspace) {
  const index = new Map(db.notes.map((n) => [n.id, n]))
  return (ids: string[]) => ids.map((id) => index.get(id)).filter((n): n is Note => !!n)
}

export function Daily({ db, open, tell, setup }: Props & { tell: Toast; setup: () => void }) {
  const { data, error, status, load } = useReport<DailyData>('daily', db)
  const [select, choose] = useState<string>()
  if (!data || error) return <div className="memory">{status}</div>
  const get = notesFor(db),
    queue = get(data.queue),
    done = get(data.reviewed)
  const next = queue.find((n) => n.id === select) || queue[0]
  const changed = get([...data.created, ...data.recent])
  const future = Object.values(data.next_due)
    .filter((d) => d > data.date)
    .sort()[0]
  return (
    <div className="scroll">
      <div className="memory">
        <Activity report={data} />
        <section className="summary-list">
          <header>
            <CalendarClock />
            <h2>整理记录</h2>
            <button className="textbtn push" onClick={setup}>
              设置知识整理 <ArrowRight size={15} />
            </button>
          </header>
          {get(data.summaries).map((n) => (
            <button className="memory-row" key={n.id} onClick={() => open(n.id)}>
              <Dot id={n.category} />
              <strong>{n.title}</strong>
              <small>
                {n.filed ? '已收纳' : n.status === 'needs-review' ? '待核实' : '已入库'}
              </small>
              <ChevronRight />
            </button>
          ))}
          {!data.summaries.length && (
            <p>可先让助手建立知识导航，再按周整理新增笔记。助手提交的小结和重构建议会显示在这里。</p>
          )}
        </section>
        <div className="memory-grid review-area">
          <section>
            <header>
              <Layers3 />
              <h2>今日复习</h2>
              <small className="push">
                {done.length} / {queue.length + done.length} 已完成
              </small>
            </header>
            {next ? (
              <Study
                key={next.id + next.sha256}
                db={db}
                note={next}
                open={open}
                load={load}
                tell={tell}
                due={data.next_due[next.id]}
              />
            ) : (
              <div className="study complete">
                <CheckCircle2 size={36} />
                <h2>{done.length ? '今天的复习已完成' : '暂无待复习的笔记'}</h2>
                <p>
                  {future ? '下次已排期的复习在 ' + future + '。' : '新的有效笔记会自动加入复习计划。'}
                </p>
              </div>
            )}
          </section>
          <section>
            <header>
              <h3>复习清单</h3>
              <small className="push">每天最多 5 篇</small>
            </header>
            <div className="queue">
              {[...queue, ...done].map((n) => {
                const reviewed = data.reviewed.includes(n.id)
                return (
                  <button
                    key={n.id}
                    className={next?.id === n.id ? 'selected' : ''}
                    onClick={() => (reviewed ? open(n.id) : choose(n.id))}
                  >
                    {reviewed ? <CheckCircle2 className="checked" /> : <Dot id={n.category} />}
                    <strong>{n.title}</strong>
                    {n.starred && !reviewed && <Star className="favorite" size={14} />}
                    {reviewed ? (
                      <small>
                        下次 {data.next_due[n.id] ? shortDate(data.next_due[n.id]) : '待排期'}
                      </small>
                    ) : next?.id === n.id ? (
                      <ArrowRight className="push" />
                    ) : null}
                  </button>
                )
              })}
              {!queue.length && !done.length && <p>复习完成后可在这里查看下次日期。</p>}
            </div>
          </section>
        </div>
        <section>
          <header>
            <CalendarDays />
            <h2>今日变动</h2>
            <small className="push">{changed.length} 篇</small>
          </header>
          {changed.map((n) => (
            <button className="memory-row" key={n.id} onClick={() => open(n.id)}>
              <Dot id={n.category} />
              <strong>{n.title}</strong>
              <small>{data.created.includes(n.id) ? '新增' : '更新'}</small>
              <time>{date(n.modified).slice(11)}</time>
              <ChevronRight />
            </button>
          ))}
          {!changed.length && <p className="memory-hint">今天还没有新增或更新的笔记。</p>}
        </section>
      </div>
    </div>
  )
}

function brief(text: string) {
  return text
    .replace(/\[\[([^\]|]+\|)?(.*?)\]\]/g, '$2')
    .replace(/(^|\s)#+ /g, ' ')
    .trim()
}

export function Profile({ db, open, create }: Props & { create: () => void }) {
  const { data, error, status } = useReport<ProfileData>('profile', db)
  const [growth, trend] = useState(false)
  const [tag, filter] = useState<string>()
  const topics = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (tag) topics.current?.scrollIntoView({ block: 'nearest' })
  }, [tag])
  if (!data || error) return <div className="memory">{status}</div>
  const get = notesFor(db)
  const selected = data.interests.find((t) => t.tag === tag)
  const groups = [
    ['个人事实', data.facts],
    ['习惯与偏好', data.preferences],
    ['个人背景', data.profiles],
  ] as const
  return (
    <div className="scroll">
      <div className="memory profile">
        <div className="switch profile-tabs">
          <button
            className={!growth ? 'on' : ''}
            aria-pressed={!growth}
            onClick={() => trend(false)}
          >
            <ScanFace size={15} />
            个人档案
          </button>
          <button className={growth ? 'on' : ''} aria-pressed={growth} onClick={() => trend(true)}>
            <TrendingUp size={15} />
            知识变化
          </button>
        </div>
        {growth ? (
          <Growth db={db} open={open} />
        ) : (
          <>
            <div className="profile-title">
              <div>
                <h2>关于我</h2>
                <p>这里收录你明确记录的事实、偏好和背景。打开原笔记可以更正内容或查看历史。</p>
              </div>
              {!db.readOnly && (
                <button className="btn" onClick={create}>
                  <Plus />
                  添加个人记录
                </button>
              )}
            </div>
            <div className="memory-grid">
              <div>
                {groups.map(([label, ids]) =>
                  label === '个人事实' || ids.length ? (
                    <section className="facts" key={label}>
                      <header>
                        <ScanFace />
                        <h2>{label}</h2>
                        <small className="push">{ids.length} 条</small>
                      </header>
                      {get(ids).map((n) => (
                        <button className="fact" key={n.id} onClick={() => open(n.id)}>
                          <div>
                            <strong>{n.title}</strong>
                            <ChevronRight className="push" />
                          </div>
                          <p>{brief(n.excerpt)}</p>
                          <small>
                            {n.scope === 'global' ? '全局' : n.scope} ·{' '}
                            {date(n.modified).slice(0, 10)} 更新
                          </small>
                        </button>
                      ))}
                      {!ids.length && (
                        <p className="memory-hint">
                          还没有确认的单值事实。你可以记录「默认编辑器」或「常用时区」，以后随时更新。
                        </p>
                      )}
                    </section>
                  ) : null,
                )}
              </div>
              <section className="themes">
                <header>
                  <TrendingUp />
                  <h2>常写的主题</h2>
                </header>
                <p className="memory-hint">
                  按个人陈述中的标签统计，点击查看笔记。记录次数仅代表写作频率。
                </p>
                {data.interests.map((t) => (
                  <button
                    key={t.tag}
                    aria-pressed={selected === t}
                    onClick={() => filter(t === selected ? undefined : t.tag)}
                  >
                    <span>#{t.tag}</span>
                    <small>{t.count} 篇</small>
                    <i style={{ width: (100 * t.count) / data.interests[0].count + '%' }} />
                  </button>
                ))}
                {!data.interests.length && (
                  <p className="memory-hint">至少两篇笔记使用相同的标签后，主题会出现在这里。</p>
                )}
                {selected && (
                  <div className="theme-notes" ref={topics}>
                    <header>
                      <strong>#{selected.tag}</strong>
                      <button
                        aria-label="关闭主题"
                        className="icon push"
                        onClick={() => filter(undefined)}
                      >
                        <X />
                      </button>
                    </header>
                    {get(selected.ids).map((n) => (
                      <button key={n.id} className="memory-row" onClick={() => open(n.id)}>
                        <Dot id={n.category} />
                        <strong>{n.title}</strong>
                        <ArrowUpRight className="push" />
                      </button>
                    ))}
                  </div>
                )}
              </section>
            </div>
          </>
        )}
      </div>
    </div>
  )
}
