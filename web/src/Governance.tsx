import { useEffect, useRef, useState } from 'react'
import {
  Bot,
  Check,
  ChevronDown,
  ChevronRight,
  CircleCheck,
  FileStack,
  FolderInput,
  Layers,
  ListChecks,
  RefreshCw,
  RotateCcw,
  ScanText,
  Sparkles,
  TriangleAlert,
} from 'lucide-react'
import {
  api,
  categories,
  date,
  Dialog,
  err,
  agentName,
  type Cat,
  type Issue,
  type Note,
  type Open,
  type Workspace,
} from './shared'
import './governance.css'
import { MediaQueue, type MediaStats } from './MediaQueue'
import { Inspection } from './Inspection'

const rules = {
  extract: ['资料摘录', '提取原句并标明出处', ScanText],
  file: ['收纳建议', '整理成果单独收纳', FileStack],
  classify: ['分类调整', '沿用建议，保留手动分类', FolderInput],
  collapse: ['折叠副本', '保留原件，不删除文件', Layers],
} as const
type Rule = keyof typeof rules
const ruleNames = Object.keys(rules) as Rule[]
const labels: Record<string, string> = {
  conflict: '存在冲突',
  similar: '内容相似',
  duplicate: '核对副本',
  stale: '引用待更新',
  recheck: '核对原文',
  material: '资料待核对',
  blocked: '跟随原文暂停',
  due: '到期复核',
  check: '待核实',
  source: '核对资料',
  recognize: '图片待识别',
  image: '保留原图',
  revise: '修订正文',
  redundant: '已一致',
  guide: '知识导航',
  summary: '知识小结',
  merge: '归并参考',
  approve: '批量确认',
  dismiss: '批量归档',
  combine: '合并正文',
  supersede: '归档旧版',
  distinct: '分别保留',
  ...Object.fromEntries(ruleNames.map((k) => [k, rules[k][0]])),
}
type Row = {
  kind: string
  id: string
  other?: string
  reason: string
  category?: Cat
  approve?: boolean
  dismiss?: boolean
}
type Batch = {
  id: string
  created: string
  actor: string
  scope: string | null
  undone: string
  changed: number
  interrupted: boolean
  counts: Record<string, number>
  items: Pick<Row, 'id' | 'kind'>[]
}
type Report = {
  media: MediaStats
  token: string
  score: number | null
  carried: number
  coverage: Record<string, [number, number]>
  total: number
  affected: number
  ready: number
  excluded: number
  automatic: Row[]
  review: Row[]
  organized: Row[]
  history: Batch[]
  warnings: string[]
}
type Props = {
  db: Workspace
  open: Open
  compare: (issue: Issue) => void
  refresh: () => Promise<void>
  scope: string
  choose: (scope: string) => void
  setup: () => void
  check: () => void
  analyzing: boolean
}

function Health({ data }: { data: Report }) {
  const color =
    data.score === null
      ? '#a5a59e'
      : data.score >= 90
        ? '#27866c'
        : data.score >= 65
          ? '#e97b41'
          : '#ce633e'
  return (
    <div className="gov-health">
      <div
        className="gov-ring"
        aria-label={'知识健康度 ' + (data.score === null ? '暂无评分' : data.score + ' 分')}
      >
        <svg viewBox="0 0 112 112" aria-hidden="true">
          <circle cx="56" cy="56" r="50" stroke="#eaeae6" />
          <circle
            cx="56"
            cy="56"
            r="50"
            stroke={color}
            pathLength="100"
            strokeLinecap="round"
            strokeDasharray={(data.score || 0) + ' 100'}
          />
        </svg>
        <b>{data.score ?? '—'}</b>
        <small>健康度</small>
      </div>
      <div>
        <h3>
          {!data.total
            ? '先添加一些资料'
            : !data.affected
              ? '暂无待处理问题'
              : data.affected + ' 条记录需要整理'}
        </h3>
        <p>
          {data.total} 条纳入检查 · {data.ready} 篇可用于问答
        </p>
        <details>
          <summary>
            评分依据{data.carried > 0 ? ' · 已排除 ' + data.carried + ' 篇仅有属性变化的误报' : ''}
          </summary>
          <p>
            健康度按没有待处理项的记录占比计算。同一条只计一次，冲突涉及的两条都计入。未纳入{' '}
            {data.excluded}{' '}
            条，包含归档、已折叠、暂停与尚未生效的内容。文件告警另列。分数不衡量知识真伪。
          </p>
        </details>
      </div>
    </div>
  )
}

function History({
  data,
  index,
  undo,
  open,
  locked,
}: {
  data: Batch[]
  index: Map<string, Note>
  undo: (batch: Batch) => void
  open: Open
  locked: boolean
}) {
  if (!data.length)
    return <p className="gov-empty">执行治理或批量审核后，可在这里查看记录和撤销。</p>
  return (
    <div>
      {data.map((b) => (
        <div key={b.id} className="gov-line">
          <div className="gov-main">
            <strong>
              {b.actor === 'jarvis' ? 'Jarvis' : b.actor === 'cli' ? '命令行' : agentName(b.actor)}{' '}
              ·{' '}
              {Object.entries(b.counts)
                .map(([k, v]) => labels[k] + ' ' + v)
                .join('　')}
            </strong>
            <small>
              {date(b.created)} ·{' '}
              {b.actor === 'jarvis' ? 'Jarvis' : b.actor === 'cli' ? 'CLI' : agentName(b.actor)} ·{' '}
              {b.scope || '全部范围'}{' '}
              {b.interrupted && !b.undone && ' · 上次执行中断，可撤销已写入的部分'}
            </small>
            <details>
              <summary>查看明细</summary>
              {b.items.map((x) => (
                <button
                  key={x.id}
                  className="textbtn"
                  onClick={() => open(x.id)}
                  disabled={!index.has(x.id)}
                >
                  {index.get(x.id)?.title || '原记录不可用'} <ChevronRight size={14} />
                </button>
              ))}
            </details>
          </div>
          {b.undone ? (
            <small>已撤销</small>
          ) : (
            <button className="btn" disabled={locked} onClick={() => undo(b)}>
              <RotateCcw />
              撤销本批
            </button>
          )}
        </div>
      ))}
    </div>
  )
}

type Confirm = { label: string; detail: string; execute: () => void }
const views = {
  automatic: '默认建议',
  review: '需要你确认',
  inspect: '深度检查',
  organized: '整理成果',
  history: '操作记录',
}
type View = keyof typeof views

export function Governance(props: Props) {
  const { scope, choose } = props
  const scopes = [...new Set(props.db.notes.map((n) => n.scope))].sort()
  return (
    <div className="scroll">
      <div className="gov">
        <div className="gov-heading">
          <h2>知识治理中心</h2>
          <label className="gov-select">
            <select aria-label="治理范围" value={scope} onChange={(e) => choose(e.target.value)}>
              <option value="">全部范围</option>
              {scope && !scopes.includes(scope) && (
                <option value={scope}>{scope} · 暂无记录</option>
              )}
              {scopes.map((s) => (
                <option key={s} value={s}>
                  {s === 'global' ? '全局' : s}
                </option>
              ))}
            </select>
            <ChevronDown size={14} />
          </label>
        </div>
        <WorkspaceHealth {...props} key={scope} />
      </div>
    </div>
  )
}

function WorkspaceHealth({ db, scope, setup, open, compare, refresh, check, analyzing }: Props) {
  const [data, show] = useState<Report>()
  const [failure, fail] = useState('')
  const [busy, wait] = useState(false)
  const [view, choose] = useState<View>('automatic')
  const [filter, narrow] = useState('')
  const [enabled, enable] = useState<Rule[]>(ruleNames)
  const [selected, select] = useState<string[]>([])
  const [notice, tell] = useState('')
  const [confirm, ask] = useState<Confirm>()
  const [retry, reload] = useState(0)
  const initial = useRef(true)
  const index = new Map(db.notes.map((n) => [n.id, n]))
  function tab(v: View) {
    choose(v)
    narrow('')
    select([])
  }
  useEffect(() => {
    let active = true
    api<Report>('governance' + (scope ? '?scope=' + encodeURIComponent(scope) : ''))
      .then((d) => {
        if (!active) return
        show(d)
        fail('')
        if (initial.current) {
          if (!d.automatic.length)
            tab(d.review.length ? 'review' : d.organized.length ? 'organized' : 'automatic')
          initial.current = false
        }
      })
      .catch((e) => active && fail(err(e)))
    return () => {
      active = false
    }
  }, [db, scope, retry])
  useEffect(() => {
    select([])
    ask(undefined)
  }, [data?.token])
  function retryNow() {
    reload((x) => x + 1)
    refresh()
  }
  const error = failure && (
    <div className="warn" role="alert">
      {failure} <button onClick={retryNow}>刷新重试</button>
    </div>
  )
  if (!data) return error || <p role="status">正在本机检查知识库…</p>
  const locked = db.readOnly || busy || !!failure || !!data.warnings.length
  const count = data.automatic.filter((x) => enabled.includes(x.kind as Rule)).length
  const rows = view === 'history' || view === 'inspect' ? [] : data[view]
  const activeRows = rows.filter((x) => !filter || x.kind === filter)
  const picks = activeRows.filter((x) => selected.includes(x.id))
  const spec = { token: data.token, scope: scope || undefined }
  async function run(path: string, body: unknown, label: string) {
    if (locked) return
    ask(undefined)
    wait(true)
    tell('')
    try {
      const b = await api<Batch>('governance/' + path, body)
      const next = await api<Report>(
        'governance' + (scope ? '?scope=' + encodeURIComponent(scope) : ''),
      )
      const delta =
        data?.score != null && next.score != null
          ? ' · 健康度 ' + data.score + ' → ' + next.score
          : ''
      tell(label + ' ' + b.changed + ' 项' + delta)
      show(next)
      tab(
        path === 'run'
          ? next.review.length
            ? 'review'
            : 'organized'
          : path === 'review'
            ? 'review'
            : 'history',
      )
      await refresh()
    } catch (e) {
      fail(err(e))
    } finally {
      wait(false)
    }
  }
  function decide(action: 'approve' | 'dismiss') {
    const label = action === 'approve' ? '确认入库' : '归档建议'
    ask({
      label,
      detail:
        action === 'approve'
          ? '所选的 ' + picks.length + ' 条建议将成为已核实笔记，可用于知识问答。请先阅读正文。'
          : '归档选中的 ' + picks.length + ' 条建议，引用的原笔记保持不变。',
      execute: () => run('review', { ...spec, ids: picks.map((r) => r.id), action }, '已处理'),
    })
  }
  function undo(b: Batch) {
    ask({
      label: '撤销本批',
      detail:
        '撤销 ' +
        date(b.created) +
        ' 的 ' +
        b.changed +
        ' 项操作。手动审核后又编辑的笔记将阻止整批撤销。',
      execute: () => run(b.id + '/undo', {}, '已撤销'),
    })
  }
  function toggle(id: string) {
    select((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]))
  }
  function verify(n: Note) {
    ask({
      label: '确认仍有效',
      detail:
        '已核实《' + n.title + '》仍适用？确认后将从今天重新计算复核时间，并清除原指定复核日。',
      execute: async () => {
        ask(undefined)
        wait(true)
        try {
          await api('notes/' + n.id + '/memory', { action: 'verify', expected: n.sha256 }, 'PATCH')
          await refresh()
        } catch (e) {
          fail(err(e))
        } finally {
          wait(false)
        }
      },
    })
  }
  return (
    <>
      <section className="gov-overview">
        <Health data={data} />
        <div className="gov-action">
          <div>
            <button
              className="btn primary"
              onClick={() => run('run', { ...spec, rules: enabled }, '已自动处理')}
              disabled={locked || !count}
            >
              <Sparkles />
              {busy ? '处理中…' : '一键治理' + (count ? ' · ' + count : '')}
            </button>
            <button className="btn" disabled={busy} onClick={setup}>
              <Bot />让 Agent 整理
            </button>
          </div>
          <small>
            {db.readOnly
              ? '只读库可查看报告或复制提示词。'
              : '一键治理仅在本机执行，原文不变，可整批撤销。'}
          </small>
        </div>
      </section>
      <div className="gov-coverage">
        {(
          [
            ['memory', '记忆可用', '当前可用于问答的记忆 / 纳入检查的正式记忆'],
            ['sources', '资料已整理', '已摘录、已提炼笔记或明确仅保留原图的资料 / 原始资料'],
            ['citations', '引用可用', '原文当前可用且依据未变 / 已确认的整理稿'],
            ['automation', '可自动处理', '一键治理可直接处理的记录 / 全部待处理记录'],
          ] as const
        ).map(([id, title, tip]) => {
          const [ready, total] = data.coverage[id]
          return (
            <div key={id} title={tip}>
              <span>
                {title}
                <b>{total ? ready + ' / ' + total : '—'}</b>
              </span>
              <div>
                <i style={{ width: (total ? (ready * 100) / total : 0) + '%' }} />
              </div>
            </div>
          )
        })}
      </div>
      <MediaQueue
        open={open}
        stats={data.media}
        enabled={db.media.ocr}
        locked={locked}
        refresh={refresh}
        notes={data.review.flatMap((item) =>
          item.kind === 'recognize' && index.has(item.id) ? [index.get(item.id)!] : [],
        )}
      />
      {error}
      {data.warnings.map((w) => (
        <div className="warn" key={w}>
          {w}
        </div>
      ))}
      {notice && (
        <div className="gov-done" role="status">
          <CircleCheck size={17} />
          {notice}
          <button onClick={() => tab('history')}>查看记录</button>
        </div>
      )}
      <div className="gov-tabs">
        {(Object.keys(views) as View[]).map((k) => (
          <button key={k} disabled={busy} aria-pressed={view === k} onClick={() => tab(k)}>
            {views[k]} {k === 'inspect' ? <ScanText size={15} /> : <span>{data[k].length}</span>}
          </button>
        ))}
        <button
          className="icon"
          title="重新检查"
          aria-label="重新检查"
          onClick={retryNow}
          disabled={busy}
        >
          <RefreshCw size={15} />
        </button>
      </div>
      {view === 'automatic' && (
        <div className="gov-rules">
          {ruleNames.map((k) => {
            const [title, desc, Icon] = rules[k]
            const n = rows.filter((r) => r.kind === k).length
            return (
              <label key={k} className={n && enabled.includes(k) ? 'on' : ''}>
                <span>
                  <Icon size={18} />
                  {title}
                  <b>{n}</b>
                  <input
                    type="checkbox"
                    aria-label={title}
                    checked={!!n && enabled.includes(k)}
                    disabled={!n || locked}
                    onChange={() =>
                      enable(enabled.includes(k) ? enabled.filter((x) => x !== k) : [...enabled, k])
                    }
                  />
                </span>
                <small>{desc}</small>
              </label>
            )
          })}
        </div>
      )}
      {view === 'review' && !db.readOnly && (
        <div className="gov-bulk">
          <button
            className="btn"
            disabled={locked || (!picks.length && !activeRows.some((r) => r.approve || r.dismiss))}
            onClick={() =>
              select(
                picks.length
                  ? []
                  : activeRows
                      .filter((r) => r.approve || r.dismiss)
                      .map((r) => r.id)
                      .slice(0, 100),
              )
            }
          >
            <ListChecks />
            {picks.length ? '取消选择' : '选择可批量项'}
          </button>
          {!!picks.length && (
            <>
              <span>已选 {picks.length} 项</span>
              <button
                className="btn"
                onClick={() => decide('dismiss')}
                disabled={locked || !picks.every((r) => r.dismiss)}
              >
                归档建议
              </button>
              <button
                className="btn primary"
                onClick={() => decide('approve')}
                disabled={locked || !picks.every((r) => r.approve)}
              >
                <Check />
                确认入库
              </button>
            </>
          )}
          {!picks.length && <small>冲突、个人陈述与正文改写需单独核对。</small>}
        </div>
      )}
      {view === 'inspect' ? (
        <Inspection
          db={db}
          scope={scope}
          index={index}
          open={open}
          compare={compare}
          verify={verify}
          locked={locked}
          retry={retry}
        />
      ) : view === 'history' ? (
        <History data={data.history} index={index} open={open} undo={undo} locked={locked} />
      ) : (
        <>
          {rows.length > 0 && (
            <div className="gov-filter">
              <button
                aria-pressed={!filter}
                onClick={() => {
                  narrow('')
                  select([])
                }}
              >
                全部
              </button>
              {[...new Set(rows.map((x) => x.kind))].map((k) => (
                <button
                  key={k}
                  aria-pressed={filter === k}
                  onClick={() => {
                    narrow(k)
                    select([])
                  }}
                >
                  {labels[k]} {rows.filter((r) => r.kind === k).length}
                </button>
              ))}
            </div>
          )}
          {!activeRows.length && (
            <div className="gov-empty">
              <CircleCheck size={28} />
              {view === 'review'
                ? '暂无需要你核对的记录'
                : view === 'automatic'
                  ? '暂无可自动处理的项目'
                  : '治理后的资料摘录、分类和参考笔记会显示在这里。'}
              {filter && (
                <button className="textbtn" onClick={() => narrow('')}>
                  查看全部
                </button>
              )}
            </div>
          )}
          {activeRows.map((row) => {
            const n = index.get(row.id)
            if (!n) return null
            const issue: Issue | undefined =
              row.other &&
              (row.kind === 'conflict' || row.kind === 'similar' || row.kind === 'duplicate')
                ? (db.issues.find(
                    (i) => i.left === row.id && i.right === row.other && i.kind === row.kind,
                  ) ?? { left: row.id, right: row.other, kind: row.kind, reason: row.reason })
                : undefined
            const title = issue ? n.title + ' · ' + index.get(issue.right)?.title : n.title
            const picked = selected.includes(row.id)
            return (
              <div
                key={row.kind + row.id + (row.other || '')}
                className={'gov-line ' + (picked ? 'picked' : '')}
              >
                {view === 'review' && (row.approve || row.dismiss) && !db.readOnly && (
                  <input
                    type="checkbox"
                    aria-label={'选择 ' + n.title}
                    checked={picked}
                    disabled={locked || (!picked && picks.length >= 100)}
                    onChange={() => toggle(row.id)}
                  />
                )}
                <button
                  className="gov-open"
                  onClick={() => (issue ? compare(issue) : open(row.id))}
                >
                  <span className={'gov-label ' + view}>
                    {view === 'review' && <TriangleAlert size={13} />}
                    {labels[row.kind]}
                  </span>
                  <div className="gov-main">
                    <strong>{title}</strong>
                    <small>
                      {row.reason}
                      {row.category && ' · ' + categories[row.category].label}
                    </small>
                    {view === 'review' && row.approve && <p>{n.excerpt}</p>}
                  </div>
                  <span className="gov-scope">{n.scope === 'global' ? '全局' : n.scope}</span>
                  <ChevronRight size={16} />
                </button>
                {row.kind === 'recheck' && (
                  <button className="btn" onClick={() => open(n.id)}>
                    核对引用
                  </button>
                )}
                {row.kind === 'due' && !db.readOnly && (
                  <button className="btn" disabled={locked} onClick={() => verify(n)}>
                    仍有效
                  </button>
                )}
              </div>
            )
          })}
        </>
      )}
      {db.model && !db.readOnly && (
        <div className="model-review">
          <span>全库最多 8 对候选原句交给本机模型核对，结果仅供参考。</span>
          <button className="btn" onClick={check} disabled={analyzing || busy}>
            <Sparkles />
            {analyzing ? '核对中…' : '检查潜在冲突'}
          </button>
        </div>
      )}
      {confirm && (
        <Dialog title={confirm.label} close={() => ask(undefined)}>
          <p>{confirm.detail}</p>
          <footer>
            <button className="btn" onClick={() => ask(undefined)}>
              取消
            </button>
            <button className="btn primary" disabled={locked} onClick={confirm.execute}>
              {confirm.label}
            </button>
          </footer>
        </Dialog>
      )}
    </>
  )
}
