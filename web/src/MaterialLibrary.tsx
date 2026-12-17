import { useEffect, useRef, useState } from 'react'
import {
  ArrowRight,
  Check,
  ChevronDown,
  FileText,
  Files,
  Image as Photo,
  LayoutGrid,
  Link2,
  List,
  LoaderCircle,
  ScanSearch,
  Search,
  Sparkles,
  X,
  AudioLines,
} from 'lucide-react'
import { date, Dialog, err, request, type Note, type Open, type Workspace } from './shared'
import { Thumbnail, photoPath, sourcePhoto } from './Thumbnail'
import type { Chat } from './useChat'
import './materials.css'

const kinds = { all: '全部', image: '图片', document: '文档', audio: '录音' } as const
const via = {
  name: '名称或标签',
  body: '正文',
  link: '关联笔记',
  ocr: '图片文字',
  caption: '图注',
  visual: '画面候选',
  similar: '相似画面',
  pixels: '颜色与布局',
} as const
type Kind = keyof typeof kinds
type Hit = { id: string; sha256: string; via: keyof typeof via; excerpt?: string; score?: number }
type Cursor = { offset: number; snapshot: string }
type Batch = {
  hits: Hit[]
  checked: number
  total: number
  skipped: number
  next: Cursor | null
  warning: string
}
type Results = {
  hits: Map<string, Hit>
  checked: number
  total: number
  skipped: number
  message: string
  busy: boolean
}

const kindOf = (n: Note) =>
  sourcePhoto(n) ? 'image' : n.recognition === 'voice' ? 'audio' : 'document'
const empty: Results = {
  hits: new Map(),
  checked: 0,
  total: 0,
  skipped: 0,
  message: '',
  busy: false,
}

function useSearch(db: Workspace, kind: Kind, query: string, visual: boolean, probe?: Note) {
  const [results, show] = useState<Results>(empty)
  const active = useRef<AbortController | null>(null)
  const [attempt, retry] = useState(0)
  useEffect(() => {
    if (!query && !probe) {
      show(empty)
      return
    }
    const controller = new AbortController()
    active.current = controller
    const { signal } = controller
    show({ ...empty, busy: true })
    async function run() {
      let cursor: Cursor | null = null
      let skipped = 0
      const hits = new Map<string, Hit>()
      try {
        do {
          const response = await request(
            'library/search',
            {
              query,
              kind,
              visual,
              cursor,
              similar: probe && { id: probe.id, sha256: probe.sha256 },
            },
            'POST',
            signal,
          )
          const batch: Batch = await response.json()
          if (signal.aborted) return
          for (const hit of batch.hits) if (!hits.has(hit.id)) hits.set(hit.id, hit)
          cursor = batch.next
          skipped += batch.skipped
          show({
            hits: new Map(hits),
            checked: batch.checked,
            total: batch.total,
            skipped,
            message: batch.warning,
            busy: !!cursor,
          })
        } while (cursor && !signal.aborted)
      } catch (e) {
        if (!signal.aborted) show({ ...empty, message: err(e) })
      }
    }
    const scheduled = window.setTimeout(run, probe ? 0 : 350)
    return () => {
      window.clearTimeout(scheduled)
      controller.abort()
    }
  }, [db, kind, query, visual, probe, attempt])
  return {
    ...results,
    retry: () => retry((n) => n + 1),
    stop: () => {
      active.current?.abort()
      show((s) => ({ ...s, busy: false, message: '已停止，仅列出已检查的资料。' }))
    },
  }
}

function ModelInfo({ db, close }: { db: Workspace; close: () => void }) {
  const { ready, installed, runtime } = db.imageModel
  return (
    <Dialog title="本机图片检索" close={close} classes="picture-help">
      <p>输入文件名、图注或图片中的已识别文字。点图片下的「找相似图」可以直接从一张图开始。</p>
      <h3>{ready ? '已启用 Chinese-CLIP' : '想用一句话找画面？'}</h3>
      <p>
        Chinese-CLIP
        在本机把中文和画面转换成向量。输入「海边的白帆」，即使没有图注，也能找到画面相近的候选。结果按相似度排序，分数不代表内容属实的概率。
      </p>
      {!ready && (
        <>
          <p>当前可用文字查找以及颜色与布局匹配。在运行 Jarvis 的 Python 环境内完成以下步骤。</p>
          {!runtime && (
            <>
              <p>在解压的发布包目录中补装语义扩展。</p>
              <pre>
                python -m pip install './jarvis_local_kb-{db.version}-py3-none-any.whl[semantic]'
              </pre>
            </>
          )}
          {!installed && (
            <>
              <p>从 Hugging Face 获取指定版本的模型并核对校验和，约 191 MB。</p>
              <pre>jarvis image-model --install</pre>
            </>
          )}
          <p>完成后重启 Jarvis，重新打开资料库。</p>
        </>
      )}
      <small>查找只在本机运行，向量留在内存。选入提问后，由你决定是否发送给外部模型。</small>
    </Dialog>
  )
}

export function MaterialLibrary({
  db,
  chat,
  open,
  done,
  initialQuery = '',
}: {
  db: Workspace
  chat: Chat
  open?: Open
  done: () => void
  initialQuery?: string
}) {
  const [kind, choose] = useState<Kind>('all')
  const [query, type] = useState(initialQuery)
  const [visual, matchImages] = useState(true)
  const [probe, similar] = useState<Note>()
  const [grid, layout] = useState(true)
  const [sort, order] = useState('modified')
  const [selected, pick] = useState<Note[]>([])
  const [info, explain] = useState(false)
  const [limit, more] = useState(36)
  const panel = useRef<HTMLDivElement>(null)
  const sources = db.notes.filter(
    (n) => n.status === 'source' && n.type === 'source' && (!!open || (n.attachment && n.filename)),
  )
  const byId = new Map(sources.map((n) => [n.id, n]))
  const links = new Map<string, number>()
  for (const { target } of db.materialEdges) links.set(target, (links.get(target) || 0) + 1)
  const looking = !!query.trim() || !!probe
  const result = useSearch(db, kind, query.trim(), visual || !!probe, probe)
  const shown = sources.filter(
    (n) =>
      (kind === 'all' || kindOf(n) === kind) &&
      (!looking || result.hits.get(n.id)?.sha256 === n.sha256),
  )
  if (looking)
    shown.sort((a, b) => (result.hits.get(b.id)?.score ?? 2) - (result.hits.get(a.id)?.score ?? 2))
  else if (sort === 'name') shown.sort((a, b) => a.title.localeCompare(b.title, 'zh'))
  const remaining = 6 - chat.files.items.length
  const matches = looking ? shown.filter((n) => result.hits.get(n.id)?.via === 'visual').length : 0
  const stale = selected.some((n) => byId.get(n.id)?.sha256 !== n.sha256)
  const disabled = chat.busy || chat.loading || stale || selected.length > remaining
  function toggle(n: Note) {
    pick((list) =>
      list.some((s) => s.id === n.id)
        ? list.filter((s) => s.id !== n.id)
        : list.length < remaining
          ? [...list, n]
          : list,
    )
  }
  function reset() {
    type('')
    similar(undefined)
    more(36)
  }
  function findMore(n: Note) {
    reset()
    similar(n)
    choose('image')
    panel.current?.scrollTo({ top: 0 })
  }
  function attach() {
    if (!selected.length || disabled) return
    chat.files.add(selected)
    if (selected.length > 1 && !chat.draft.trim())
      chat.write('请对比这些资料，列出一致点、差异和需要核实的内容，逐项标注出处。')
    done()
  }
  return (
    <div className={'library-space' + (open ? '' : ' compact-library')}>
      <div className="library-scroll" ref={panel}>
        <div className="materials">
          <div className="material-search">
            <label>
              <Search size={17} />
              <input
                data-focus
                aria-label="查找资料"
                maxLength={300}
                value={query}
                placeholder={
                  db.imageModel.ready && visual
                    ? '搜索文件、正文或描述画面，例如「夜空下的山峰」'
                    : '搜索文件名、文档正文、图注或关联笔记'
                }
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.nativeEvent.isComposing) {
                    e.preventDefault()
                    if (query.trim()) result.retry()
                  }
                }}
                onChange={(e) => {
                  similar(undefined)
                  type(e.target.value)
                  more(36)
                }}
              />
              {looking && (
                <button type="button" className="icon" aria-label="清空资料搜索" onClick={reset}>
                  <X size={16} />
                </button>
              )}
            </label>
            <button
              type="button"
              className={'model-signal' + (db.imageModel.ready ? ' ready' : '')}
              onClick={() => explain(true)}
            >
              <ScanSearch size={16} />
              {db.imageModel.ready ? '本机画面检索' : '图片检索设置'}
            </button>
          </div>
          <div className="material-filters">
            <div className="material-types">
              {(Object.keys(kinds) as Kind[]).map((k) => (
                <button
                  type="button"
                  key={k}
                  aria-pressed={kind === k}
                  onClick={() => {
                    choose(k)
                    similar(undefined)
                    more(36)
                  }}
                >
                  {kinds[k]}{' '}
                  <span>
                    {k === 'all' ? sources.length : sources.filter((n) => kindOf(n) === k).length}
                  </span>
                </button>
              ))}
            </div>
            <div className="material-view">
              {!looking && (
                <label>
                  <select
                    aria-label="资料排序"
                    value={sort}
                    onChange={(e) => order(e.target.value)}
                  >
                    <option value="modified">最近更新</option>
                    <option value="name">标题排序</option>
                  </select>
                  <ChevronDown size={13} />
                </label>
              )}
              <button
                type="button"
                className="icon"
                aria-label="网格视图"
                aria-pressed={grid}
                onClick={() => layout(true)}
              >
                <LayoutGrid size={16} />
              </button>
              <button
                type="button"
                className="icon"
                aria-label="列表视图"
                aria-pressed={!grid}
                onClick={() => layout(false)}
              >
                <List size={17} />
              </button>
            </div>
          </div>
          {looking && (
            <div className="material-progress" role="status">
              {probe && (
                <button type="button" onClick={reset} className="probe">
                  <Thumbnail src={photoPath(probe)} name={probe.title} />
                  <strong>类似「{probe.title}」</strong>
                  <X size={14} />
                </button>
              )}
              {result.busy && <LoaderCircle className="picker-spin" size={15} />}
              <span>
                {result.busy
                  ? '正在本机查找'
                  : matches
                    ? '文字命中 ' + (shown.length - matches) + ' 份 · 画面候选 ' + matches + ' 张'
                    : '找到 ' + shown.length + ' 份'}
                {result.total > 0 && ' · 已检查图片 ' + result.checked + ' / ' + result.total}
                {result.skipped > 0 && ' · 跳过 ' + result.skipped + ' 张不可用图片'}
              </span>
              {!probe && db.imageModel.ready && (kind === 'image' || kind === 'all') && (
                <label className="match-images">
                  <input
                    type="checkbox"
                    checked={visual}
                    onChange={(e) => matchImages(e.target.checked)}
                  />
                  同时匹配画面
                </label>
              )}
              {result.busy && (
                <button type="button" className="textbtn" onClick={result.stop}>
                  停止
                </button>
              )}
              {result.message && (
                <>
                  <span>{result.message}</span>
                  <button className="textbtn" type="button" onClick={result.retry}>
                    重新查找
                  </button>
                </>
              )}
            </div>
          )}
          {shown.length > 0 ? (
            <div className={grid ? 'material-grid' : 'material-list'}>
              {shown.slice(0, limit).map((n) => {
                const photo = sourcePhoto(n)
                const kind = kindOf(n)
                const hit = looking ? result.hits.get(n.id) : undefined
                const included = chat.files.ready.some((f) => f.source === n.id)
                const pos = selected.findIndex((s) => s.id === n.id)
                const available = !!n.attachment && !!n.filename
                const blocked = !available || included || (pos < 0 && selected.length >= remaining)
                const ext = n.filename?.split('.').pop()?.toUpperCase().slice(0, 9) || '摘录'
                const Icon = kind === 'audio' ? AudioLines : FileText
                const count = links.get(n.id)
                return (
                  <article
                    key={n.id}
                    className={'material ' + kind + (pos >= 0 ? ' selected' : '')}
                  >
                    <button
                      type="button"
                      className="material-main"
                      disabled={!open && blocked}
                      aria-label={(open ? '打开资料 ' : '选取 ') + n.title}
                      onClick={() => (open ? open(n.id) : toggle(n))}
                    >
                      <div className="material-cover">
                        {photo ? (
                          <Thumbnail src={photoPath(n)} name={n.title} />
                        ) : (
                          <>
                            <span>
                              <Icon size={18} />
                              {ext}
                            </span>
                            <p>{hit?.via === 'body' ? hit.excerpt : n.summary || n.excerpt}</p>
                          </>
                        )}
                      </div>
                      <div className="material-meta">
                        <strong title={n.filename || n.title}>{n.title}</strong>
                        <small className={hit?.score !== undefined ? 'visual-hit' : ''}>
                          {hit ? (
                            <>
                              {via[hit.via]}
                              {hit.score !== undefined && ' · ' + hit.score.toFixed(2)}
                            </>
                          ) : (
                            <>
                              {ext} · {date(n.modified).slice(0, 10)}
                            </>
                          )}
                        </small>
                        {hit?.excerpt && hit.via !== 'name' && <p>{hit.excerpt}</p>}
                      </div>
                    </button>
                    {available && (
                      <button
                        type="button"
                        className="pick-file"
                        aria-label={'选择 ' + n.title}
                        aria-pressed={included || pos >= 0}
                        disabled={blocked}
                        title={included ? '已在本次提问中' : '选择资料'}
                        onClick={() => toggle(n)}
                      >
                        {included ? <Check size={13} /> : pos >= 0 ? pos + 1 : ''}
                      </button>
                    )}
                    <div className="material-extra">
                      {count && (
                        <span title="当前关联的笔记">
                          <Link2 size={14} />
                          {count}
                        </span>
                      )}
                      {photo && (
                        <button
                          type="button"
                          title={'按 ' + n.title + ' 找相似图'}
                          onClick={() => findMore(n)}
                        >
                          <Photo size={13} />
                          找相似图
                        </button>
                      )}
                    </div>
                  </article>
                )
              })}
            </div>
          ) : (
            !result.busy && (
              <div className="material-empty">
                <Files size={36} />
                <strong>
                  {!sources.length
                    ? '还没有资料'
                    : looking
                      ? '没有找到匹配的资料'
                      : '这个分类还没有资料'}
                </strong>
                <small>
                  {!sources.length
                    ? '导入文件或将聊天附件存到资料库后，可在这里一起查找。'
                    : looking
                      ? '试试更短的关键词，或切换到全部分类。'
                      : '换个分类，或将文件拖入资料库。'}
                </small>
              </div>
            )
          )}
          {shown.length > limit && (
            <button type="button" className="btn" onClick={() => more(limit + 36)}>
              继续显示 · 余 {shown.length - limit} 份
            </button>
          )}
        </div>
      </div>
      <div className="material-actions">
        {selected.length ? (
          <div className="material-basket">
            {selected.map((n) => (
              <button
                type="button"
                key={n.id}
                onClick={() => toggle(n)}
                aria-label={'移除 ' + n.title}
              >
                <span>{n.title}</span>
                <X size={13} />
              </button>
            ))}
          </div>
        ) : (
          <span>
            <Sparkles size={15} />
            {remaining ? '勾选资料提问 · 还可选 ' + remaining + ' 份' : '已达 6 份上限，请先移除附件'}
          </span>
        )}
        {stale && <span className="bad">所选资料已变化，请重新选择</span>}
        {selected.length > 0 && (
          <button className="textbtn" type="button" onClick={() => pick([])}>
            清空
          </button>
        )}
        <button
          type="button"
          disabled={disabled || !selected.length}
          className="btn primary"
          onClick={attach}
        >
          {open ? (selected.length > 1 ? '对比提问' : '带入问答') : '添加到提问'}
          {selected.length ? ' · ' + selected.length : ''}
          <ArrowRight size={15} />
        </button>
      </div>
      {info && <ModelInfo db={db} close={() => explain(false)} />}
    </div>
  )
}
