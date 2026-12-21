import { version as clientVersion } from '../package.json'
import {
  lazy,
  Suspense,
  useEffect,
  useRef,
  useState,
  useMemo,
  useCallback,
  type DragEvent,
  type ComponentType,
} from 'react'
import { createRoot } from 'react-dom/client'
import {
  Orbit,
  Monitor,
  Archive,
  ArchiveRestore,
  ArrowUpRight,
  CheckCircle2,
  CircleHelp,
  CalendarDays,
  ListChecks,
  History,
  Bot,
  Fingerprint,
  BrainCircuit,
  CloudUpload,
  FileText,
  Files,
  FolderOpen,
  HardDrive,
  Inbox,
  Menu,
  MessagesSquare,
  MessageCirclePlus,
  Network,
  PanelLeft,
  PanelRight,
  Plus,
  Search,
  Settings2,
  Sparkles,
  Star,
  Upload,
  X,
  ListFilter,
  ChevronRight,
  AlertTriangle,
} from 'lucide-react'
import {
  active,
  api,
  err,
  categories,
  cats,
  Dialog,
  Dot,
  label,
  date,
  type Workspace,
  type Note,
  type Cat,
  type Open,
  type Anchor,
  type Result,
  type Issue,
  type Full,
} from './shared'
import { Editor, Reader, Compare } from './panels'
import { Lookup } from './Passages'
import './style.css'
import { ImportPanel, importDefaults } from './Import'
import { Agents } from './Agents'
import { Daily, Profile } from './Memory'
import { ChatPage, Composer, HistoryPage } from './Chat'
import { useChat } from './useChat'
import { MaterialLibrary } from './MaterialLibrary'
import { Assistant } from './Assistant'
import { Alerts, BellButton, useAgenda } from './Agenda'
import { ThemeButton } from './Desktop'
import './theme.css'

// Load less frequent views on demand. The assistant and chat remain available if an update
// replaces a chunk while a client is still open.
function deferred<P extends object>(
  title: string,
  load: () => Promise<ComponentType<P>>,
  modal = false,
) {
  const Page = lazy(() =>
    load()
      .then((component) => ({ default: component }))
      .catch(() => ({
        default: () => (
          <div className={modal ? 'toast' : 'empty'} role="alert">
            未能加载{title}。请保存编辑后刷新页面。
          </div>
        ),
      })),
  )
  return (props: P) => (
    <Suspense
      fallback={
        <div className={modal ? 'toast' : 'empty'} role="status">
          正在打开{title}…
        </div>
      }
    >
      <Page {...props} />
    </Suspense>
  )
}
const Guide = deferred('使用指南', async () => (await import('./Guide')).Guide, true)
const Tasks = deferred('整理任务', async () => (await import('./Tasks')).Tasks)
const LongTerm = deferred('长期记忆', async () => (await import('./LongTerm')).LongTerm)
const Governance = deferred('智能整理', async () => (await import('./Governance')).Governance)
const Timeline = deferred('时间线', async () => (await import('./Timeline')).Timeline)
const Graph = deferred('知识图谱', async () => (await import('./Graph')).default)

const pages = {
  assistant: ['个人助理', Orbit],
  graph: ['知识图谱', Network],
  chat: ['知识问答', MessagesSquare],
  chats: ['历史会话', History],
  all: ['全部笔记', Files],
  starred: ['我的收藏', Star],
  sources: ['资料库', FolderOpen],
  review: ['智能整理', Sparkles],
  tasks: ['整理任务', ListChecks],
  agents: ['助手记录', Bot],
  memory: ['长期记忆', BrainCircuit],
  timeline: ['时间线', History],
  daily: ['每日回顾', CalendarDays],
  profile: ['个人画像', Fingerprint],
  archive: ['已归档', Archive],
} as const
type Page = keyof typeof pages | Cat

const sections = [
  { home: 'assistant', views: [] },
  { home: 'chat', views: ['chats'] },
  { home: 'all', views: ['all', 'sources', 'graph', 'starred', 'archive'] },
  { home: 'review', views: ['tasks', 'agents'] },
  { home: 'memory', views: ['daily', 'timeline', 'profile'] },
] satisfies { home: keyof typeof pages; views: (keyof typeof pages)[] }[]
type Modal =
  | { type: 'editor'; note?: Full; source?: Full; newFact?: boolean }
  | { type: 'reader'; id: string; anchor?: Anchor }
  | { type: 'search' }
  | { type: 'guide'; initial?: 'intro' | 'connect' | 'daily' | 'model' }
  | { type: 'settings' | 'help' | 'upload' }
  | { type: 'compare'; issue: Issue }
type FileItem = { name: string; status: string; id?: string; error?: boolean }
type ChatTarget = { id?: string; draft?: string; image?: File }

function App() {
  const [db, setDB] = useState<Workspace>()
  const [center, locate] = useState<string>()
  const [page, go] = useState<Page>(pageFromLocation)
  const [libraryQuery, startQuery] = useState('')
  const [modal, set] = useState<Modal | undefined>(guideFromLocation)
  const chat = useChat(!!db && !db.demo && !db.readOnly, modal?.type === 'guide')
  const [nextChat, promptSwitch] = useState<ChatTarget>()
  useEffect(() => {
    const uid = location.hash.match(/^#chat\/([a-f0-9]{32})$/)?.[1]
    if (uid) chat.restore(uid)
  }, [])
  useEffect(() => {
    const change = () => {
      const guide = guideFromLocation()
      if (guide) {
        set((current) => current || guide)
        return
      }
      const next = pageFromLocation()
      if (next === 'chat') {
        const uid = location.hash.split('/')[1]
        if (uid !== chat.id) {
          if (chat.dirty || chat.busy || chat.loading) {
            window.history.replaceState(null, '', '#chat' + (chat.id ? '/' + chat.id : ''))
            if (chat.dirty) promptSwitch({ id: uid })
          } else if (uid) chat.restore(uid)
          else chat.reset()
        }
      }
      fold(undefined)
      go(next)
      startQuery('')
      locate(undefined)
      toggle(false)
      focus(false)
    }
    window.addEventListener('hashchange', change)
    return () => window.removeEventListener('hashchange', change)
  }, [chat.id, chat.dirty, chat.busy, chat.loading])
  function pageFromLocation(): Page {
    const view = location.hash.slice(1)
    if (/^chat\/[a-f0-9]{32}$/.test(view)) return 'chat'
    return Object.hasOwn(pages, view) || Object.hasOwn(categories, view)
      ? (view as Page)
      : 'assistant'
  }
  function guideFromLocation(): Modal | undefined {
    const initial = location.hash === '#guide' ? 'intro' : location.hash.split('#guide/')[1]
    if (initial === 'intro' || initial === 'connect' || initial === 'daily' || initial === 'model')
      return { type: 'guide', initial }
  }
  const [error, fail] = useState('')
  const [toast, tell] = useState('')
  const agenda = useAgenda(
    db,
    tell,
    chat.busy || chat.loading
      ? undefined
      : (draft, image) => {
          if (page === 'chat' || page === 'graph') {
            chat.write(draft)
            if (image) chat.files.add([image])
          } else switchChat({ draft, image })
        },
  )
  const [full, focus] = useState(false)
  const [menu, toggle] = useState(false)
  const [folded, fold] = useState<Page>()
  const [drag, highlight] = useState<'' | 'chat' | 'import'>('')
  const [options, chooseOptions] = useState(importDefaults)
  const [uploads, files] = useState<FileItem[]>([])
  const [taskScope, targetTasks] = useState('')
  const [analyzing, analyze] = useState(false)
  const [busy, setBusy] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  const token = useRef(0)
  const open = useCallback<Open>((id, anchor) => set({ type: 'reader', id, anchor }), [])
  const close = () => {
    if (guideFromLocation()) window.history.replaceState(null, '', '#' + page)
    set(undefined)
  }
  const refresh = useCallback(async () => {
    const key = ++token.current
    try {
      const next = await api<Workspace>('workspace')
      if (key === token.current) {
        setDB(next)
        fail('')
      }
    } catch (e) {
      fail(err(e))
    }
  }, [])
  useEffect(() => {
    refresh()
  }, [refresh])
  useEffect(() => {
    if (!db) return
    async function poll() {
      if (document.hidden || !db) return
      try {
        const next = await api<Record<string, string>>('changes?view=true')
        if (
          error ||
          next.__governance !== db.governanceVersion ||
          Object.keys(next).length - 1 !== db.notes.length ||
          db.notes.some((n) => next[n.id] !== n.sha256)
        )
          await refresh()
      } catch (e) {
        fail(e instanceof TypeError ? '无法连接本机服务，正在重试' : err(e))
      }
    }
    const interval = setInterval(poll, 8000)
    window.addEventListener('focus', poll)
    return () => {
      clearInterval(interval)
      window.removeEventListener('focus', poll)
    }
  }, [db, error, refresh])
  useEffect(() => {
    function handle(e: KeyboardEvent) {
      if (document.querySelector('dialog[open]')) return
      if (e.key === 'Escape' && !modal) {
        focus(false)
        toggle(false)
      }
      if (modal) return
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        set({ type: 'search' })
      }
      if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === 't' && !db?.readOnly) {
        e.preventDefault()
        agenda.create()
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'j' && !db?.readOnly) {
        e.preventDefault()
        set({ type: 'editor' })
      }
    }
    window.addEventListener('keydown', handle)
    return () => window.removeEventListener('keydown', handle)
  }, [modal, db, agenda.scope])
  useEffect(() => {
    if (toast) {
      const id = setTimeout(() => tell(''), 3100)
      return () => clearTimeout(id)
    }
  }, [toast])
  const live = useMemo(() => db?.notes.filter(active) || [], [db])
  const graph = useMemo(() => {
    const materials = new Set(db?.materialEdges.map((e) => e.target))
    return {
      nodes: db?.notes.filter((n) => active(n) || materials.has(n.id)) || [],
      edges: db ? db.edges.concat(db.materialEdges) : [],
    }
  }, [db])
  if (!db)
    return (
      <div className="empty center">
        <img width="40" alt="" src="/jarvis.png" />
        {error || '正在打开知识库…'}
        {error && (
          <button className="btn" onClick={refresh}>
            重新连接
          </button>
        )}
      </div>
    )
  const { notes, issues, waiting, readOnly } = db
  const readonly = readOnly || !!error
  const count = issues.length + waiting.length + db.warnings.length + db.verificationDue
  const current = graph.nodes.find((n) => n.id === center)
  const title = current
    ? '局部图谱'
    : page in pages
      ? pages[page as keyof typeof pages][0]
      : categories[page as Cat].label
  const listing = notes.filter((n) => {
    if (page === 'all') return active(n)
    if (page === 'archive') return n.status === 'archived'
    if (page === 'sources') return n.status === 'source'
    if (page === 'starred') return n.starred && n.status !== 'archived'
    return active(n) && n.category === page
  })
  const nav = (id: keyof typeof pages) => {
    const [text, Icon] = pages[id]
    return (
      <button
        className={'nav ' + (page === id ? 'current' : '')}
        key={id}
        aria-current={page === id ? 'page' : undefined}
        onClick={() => navigate(id)}
      >
        <Icon />
        {text}
      </button>
    )
  }
  function navigate(id: Page, query = '') {
    fold(undefined)
    startQuery(query)
    locate(undefined)
    go(id)
    window.history.replaceState(
      null,
      '',
      '#' + id + (id === 'chat' && chat.id ? '/' + chat.id : ''),
    )
    focus(false)
    toggle(false)
    close()
  }
  async function upload(batch: File[]) {
    if (!batch.length || busy || readonly) return
    toggle(false)
    setBusy(true)
    set({ type: 'upload' })
    const rows = batch.map<FileItem>((f) => ({ name: f.name, status: '等待导入' }))
    files([...rows])
    for (const [i, f] of batch.entries()) {
      rows[i].status = '正在提取…'
      files([...rows])
      try {
        if (f.size > 20 * 1024 * 1024) throw Error('文件超过 20 MiB')
        const params = new URLSearchParams({
          filename: f.name,
          ocr: String(options.ocr && db?.media.ocr),
          article: String(options.article),
          indexed: String(options.indexed),
        })
        const { note, action, warning } = await api<Result>('import?' + params, f)
        rows[i] = {
          name: f.name,
          status:
            warning ||
            (action === 'duplicate'
              ? '已存在'
              : action === 'repaired'
                ? '已补回原件'
                : note.recognition === 'voice'
                  ? '已转写'
                  : note.recognition?.includes('ocr')
                    ? '已识别文字'
                    : note.indexed
                      ? '已提取原句'
                      : '已导入'),
          id: note.id,
        }
      } catch (e) {
        rows[i] = { name: f.name, status: err(e), error: true }
      }
      files([...rows])
    }
    await refresh()
    setBusy(false)
  }
  function dropTarget(e: DragEvent) {
    if (modal || document.querySelector('dialog[open]'))
      return modal?.type === 'upload' ? 'import' : ''
    const target = e.target as Element
    if ((page === 'chat' && !target.closest('.drop-card')) || target.closest('.composer'))
      return chat.busy || chat.loading || error ? '' : 'chat'
    return readonly ? '' : 'import'
  }
  function onDrop(e: DragEvent) {
    if (!e.dataTransfer.types.includes('Files')) return
    e.preventDefault()
    highlight('')
    const target = dropTarget(e)
    if (target === 'chat') chat.files.add([...e.dataTransfer.files])
    if (target === 'import') upload([...e.dataTransfer.files])
  }
  function after(message: string, id?: string) {
    refresh()
    tell(message)
    if (id) open(id)
    else close()
  }
  async function checkWithModel() {
    analyze(true)
    try {
      const result = await api<{ mode: string; warning: string }>('analyze', {})
      await refresh()
      tell(
        result.warning ||
          (result.mode === 'model' ? '已完成本机模型核对' : '没有需要模型核对的候选句'),
      )
    } catch (e) {
      tell(err(e))
    } finally {
      analyze(false)
    }
  }
  const startUpload = () => {
    if (!busy) files([])
    set({ type: 'upload' })
  }
  const create = () => set({ type: 'editor' })
  const settings = () => set({ type: 'guide', initial: 'model' })
  const saved = (r: Result) =>
    after(
      r.warning || (r.action === 'duplicate' ? '资料库已有这份原件' : '已存到资料库'),
      r.note.id,
    )
  function switchChat(target: ChatTarget = {}, discard = false) {
    if (chat.busy || chat.loading) return
    if (target.id && target.id === chat.id) return navigate('chat')
    if (chat.dirty && !discard) {
      close()
      promptSwitch(target)
      return
    }
    promptSwitch(undefined)
    navigate('chat')
    window.history.replaceState(null, '', '#chat' + (target.id ? '/' + target.id : ''))
    if (target.id) chat.restore(target.id)
    else {
      chat.reset(target.draft)
      if (target.image) chat.files.add([target.image])
    }
  }
  const mobileMenu = menu ? ' show-nav' : ''
  const refsOpen = chat.refs
  return (
    <div
      className={'app' + (full ? ' focus' : '') + mobileMenu}
      data-unsaved={chat.dirty || undefined}
      data-answering={chat.busy || undefined}
      onDragOver={(e) => {
        if (e.dataTransfer.types.includes('Files')) {
          e.preventDefault()
          highlight(dropTarget(e))
        }
      }}
      onDragLeave={(e) => {
        if (!e.relatedTarget) highlight('')
      }}
      onDrop={onDrop}
      onPaste={(e) => {
        if (
          page === 'chat' &&
          !modal &&
          !chat.busy &&
          !chat.loading &&
          !document.querySelector('dialog[open]') &&
          e.clipboardData.files.length
        ) {
          e.preventDefault()
          chat.files.add(Array.from(e.clipboardData.files))
        }
      }}
    >
      {menu && <button className="scrim" aria-label="关闭侧边栏" onClick={() => toggle(false)} />}
      <aside>
        <div className="brand">
          <button
            className="brand-guide"
            title="使用指南与连接设置"
            aria-label="关于 Jarvis 与连接设置"
            onClick={() => {
              toggle(false)
              set({ type: 'guide' })
            }}
          >
            <img alt="" src="/jarvis.png" />
            Jarvis <small>v{clientVersion}</small>
          </button>
          <button
            title="收起侧边栏"
            className="icon push"
            onClick={() => {
              if (menu) toggle(false)
              else focus(true)
            }}
          >
            <PanelLeft />
          </button>
        </div>
        <button className="quick-search" onClick={() => set({ type: 'search' })}>
          <Search />
          搜索知识库<kbd>⌘ K</kbd>
        </button>
        <nav aria-label="主导航">
          {sections.map(({ home, views }) => {
            const [name, Glyph] = pages[home]
            const library = home === 'all'
            const nested = home !== 'chat' && views.length > 0
            const category = library && Object.hasOwn(categories, page)
            const selected = page === home || category || views.some((view) => view === page)
            const expanded = selected && nested && folded !== home
            const title = library ? '知识库' : name
            return (
              <div className="nav-group" key={home}>
                <button
                  type="button"
                  className={'nav nav-root' + (selected ? ' current' : '')}
                  aria-expanded={nested ? expanded : undefined}
                  aria-current={page === home && !library ? 'page' : undefined}
                  onClick={() => {
                    if (nested && page === home) fold(expanded ? home : undefined)
                    else {
                      navigate(home)
                      if (nested && menu) toggle(true)
                    }
                  }}
                >
                  <Glyph />
                  {title}
                  {home === 'review' && !!count && (
                    <span className="review-indicator" title="有可处理的建议或文件告警" />
                  )}
                  {nested && <ChevronRight className="nav-arrow push" size={14} />}
                </button>
                {expanded && (
                  <div className="nav-children" role="group" aria-label={title + '视图'}>
                    {views.map(nav)}
                    {library && (
                      <details open={category || undefined} className="nav-categories">
                        <summary>
                          <ChevronRight size={14} />
                          知识分类
                        </summary>
                        {cats.map((c) => (
                          <button
                            key={c}
                            className={'nav ' + (page === c ? 'current' : '')}
                            aria-current={page === c ? 'page' : undefined}
                            onClick={() => navigate(c)}
                          >
                            {c === 'inbox' ? <Inbox /> : <Dot id={c} />}
                            {categories[c].label}
                            <span className="qty">
                              {live.filter((n) => n.category === c).length}
                            </span>
                          </button>
                        ))}
                      </details>
                    )}
                  </div>
                )}
              </div>
            )
          })}
        </nav>
        {!readOnly && (
          <button className="drop-card" onClick={startUpload}>
            <CloudUpload size={23} />
            <strong>拖放文件到这里</strong>
            <span>或点击导入资料</span>
          </button>
        )}
        <div className="workspace">
          <HardDrive size={17} />
          <div>
            <strong>{db.demo ? '临时演示库' : db.vault}</strong>
            <small>
              <i className={error ? 'offline' : ''} />
              {error ? '已断开' : readOnly ? '本地只读' : db.demo ? '退出后清空' : '本地存储'}
              <span className="native-version">· v{clientVersion}</span>
            </small>
          </div>
          <button
            title="知识库设置"
            className="icon push"
            onClick={() => set({ type: 'settings' })}
          >
            <Settings2 />
          </button>
        </div>
      </aside>
      <main>
        <header className="top" data-page={page}>
          <button className="icon mobile" aria-label="菜单" onClick={() => toggle(true)}>
            <Menu />
          </button>
          {full && (
            <button title="展开侧边栏" className="icon" onClick={() => focus(false)}>
              <PanelLeft />
            </button>
          )}
          <h1>{title}</h1>
          <span className="stats">
            {current ? (
              current.title
            ) : page === 'assistant' ? (
              readOnly ? (
                '本地只读'
              ) : (
                '待办与项目'
              )
            ) : page === 'graph' ? (
              <>
                {graph.nodes.length} 个节点 <b>·</b> {graph.edges.length} 条关系
              </>
            ) : page === 'chat' ? (
              <span className="thread-name">{chat.title}</span>
            ) : page === 'chats' ? (
              '保存在本机'
            ) : page === 'review' ? (
              '本机检查与助手协作'
            ) : page === 'tasks' ? (
              '助手与执行记录'
            ) : page === 'memory' ? (
              '按范围召回已确认的知识'
            ) : page === 'agents' ? (
              notes.filter((n) => n.agent && n.status === 'needs-review' && !n.filed).length +
              ' 条待确认'
            ) : page === 'timeline' ? (
              '记录与决策'
            ) : page === 'daily' ? (
              '北京时间'
            ) : page === 'profile' ? (
              '个人档案与知识变化'
            ) : (
              listing.length + ' 条'
            )}
          </span>
          <div className="push actions">
            <ThemeButton />
            {!readOnly && <BellButton agenda={agenda} />}
            <button
              className="icon mobile"
              aria-label="搜索"
              onClick={() => set({ type: 'search' })}
            >
              <Search />
            </button>
            {page === 'assistant' && !readOnly ? (
              <>
                <button
                  className="btn quiet"
                  title="操作 Mac"
                  aria-label="操作 Mac"
                  onClick={() =>
                    agenda.control({ intent: [{ action: 'open', target: 'calendar' }] })
                  }
                >
                  <Monitor />
                  <span>操作 Mac</span>
                </button>
                <button
                  className="btn primary"
                  disabled={!!error}
                  aria-label="添加待办"
                  title="添加待办 · ⇧⌘T"
                  onClick={() => agenda.create()}
                >
                  <Plus />
                  <span>添加待办</span>
                </button>
              </>
            ) : page === 'chat' || page === 'chats' ? (
              <>
                {page === 'chat' && !!chat.turns.length && (
                  <button
                    className="icon ref-toggle"
                    title={refsOpen ? '收起回答依据' : '显示回答依据'}
                    aria-label="回答依据"
                    aria-pressed={refsOpen}
                    onClick={() => chat.showRefs(!refsOpen)}
                  >
                    <PanelRight size={17} />
                  </button>
                )}
                {page === 'chat' && chat.persistent && (
                  <button
                    className="btn quiet"
                    title="历史会话"
                    aria-label="历史会话"
                    onClick={() => navigate('chats')}
                  >
                    <History />
                    <span>历史会话</span>
                  </button>
                )}
                <button
                  className="btn primary"
                  aria-label="新会话"
                  disabled={chat.busy || chat.loading}
                  onClick={() => switchChat()}
                >
                  <MessageCirclePlus />
                  <span>新会话</span>
                </button>
              </>
            ) : !readOnly ? (
              <>
                <button
                  className="btn"
                  aria-label="导入文件"
                  disabled={!!error}
                  onClick={startUpload}
                >
                  <Upload />
                  <span>导入</span>
                </button>
                <button
                  className="btn primary"
                  aria-label="新建笔记"
                  disabled={!!error}
                  onClick={create}
                >
                  <Plus />
                  <span>新建笔记</span>
                </button>
              </>
            ) : (
              <span className="pill">只读模式</span>
            )}
          </div>
        </header>
        {error && (
          <div className="warn">
            {error} <button onClick={refresh}>重试</button>
          </div>
        )}
        {!error && clientVersion !== db.version && (
          <div className="warn" role="status">
            本机服务已切换到 v{db.version}，当前页面为 v{clientVersion}。请先保存草稿。
            <button
              disabled={chat.busy || busy}
              onClick={() => {
                if (document.querySelector('dialog[open], [data-unsaved]')) {
                  tell('请先处理未保存的内容，再刷新页面')
                } else location.reload()
              }}
            >
              刷新页面
            </button>
          </div>
        )}
        <div className="body">
          {page === 'assistant' ? (
            <Assistant
              agenda={agenda}
              db={db}
              open={open}
              review={(scope) => {
                targetTasks(scope)
                navigate('review')
              }}
              connect={() => set({ type: 'guide', initial: 'connect' })}
            />
          ) : page === 'graph' ? (
            live.length ? (
              <Graph
                key={current?.id || 'global'}
                center={current?.id}
                reset={() => locate(undefined)}
                notes={graph.nodes}
                edges={graph.edges}
                open={open}
                full={full}
                expand={() => focus(!full)}
              />
            ) : (
              <div className="empty center first">
                <img width="55" src="/jarvis.png" alt="" />
                <h2>欢迎使用 Jarvis</h2>
                <p>
                  {readOnly
                    ? '当前知识库没有有效笔记。'
                    : count
                      ? '还有资料待提炼或笔记待确认。'
                      : '记下第一条想法，或拖入一份资料，开始建立你的知识图谱。'}
                </p>
                {!readonly && (
                  <div className="actions">
                    <button className="btn" onClick={startUpload}>
                      导入资料
                    </button>
                    <button
                      className="btn primary"
                      onClick={count ? () => navigate('review') : create}
                    >
                      {count ? '查看智能整理' : '新建笔记'}
                    </button>
                  </div>
                )}
                {!error && (
                  <button
                    className="textbtn"
                    onClick={() => set({ type: 'guide', initial: 'connect' })}
                  >
                    <Bot size={16} />
                    {db.connectionsEnabled ? '连接助手' : '查看助手接入说明'}
                  </button>
                )}
              </div>
            )
          ) : page === 'chat' ? (
            <ChatPage
              action={readonly ? undefined : agenda.create}
              db={db}
              save={saved}
              refresh={refresh}
              chat={chat}
              open={open}
              settings={settings}
              compare={(issue) => set({ type: 'compare', issue })}
            />
          ) : page === 'chats' ? (
            <HistoryPage chat={chat} resume={(id) => switchChat({ id })} />
          ) : page === 'timeline' ? (
            <Timeline db={db} open={open} />
          ) : page === 'memory' ? (
            <LongTerm db={db} open={open} refresh={refresh} />
          ) : page === 'agents' ? (
            <Agents db={db} open={open} />
          ) : page === 'daily' ? (
            <Daily
              db={db}
              open={open}
              tell={tell}
              setup={() => set({ type: 'guide', initial: 'daily' })}
            />
          ) : page === 'profile' ? (
            <Profile db={db} open={open} create={() => set({ type: 'editor', newFact: true })} />
          ) : page === 'tasks' ? (
            <Tasks
              db={db}
              open={open}
              refresh={refresh}
              scope={taskScope}
              setScope={targetTasks}
              settings={settings}
              connect={() => set({ type: 'guide', initial: 'connect' })}
              review={() => navigate('review')}
            />
          ) : page === 'sources' ? (
            <MaterialLibrary
              db={db}
              chat={chat}
              open={open}
              done={() => navigate('chat')}
              initialQuery={libraryQuery}
            />
          ) : page === 'review' ? (
            <Governance
              db={db}
              refresh={refresh}
              open={open}
              compare={(issue) => set({ type: 'compare', issue })}
              check={checkWithModel}
              analyzing={analyzing}
              scope={taskScope}
              choose={targetTasks}
              setup={() => navigate('tasks')}
            />
          ) : (
            <Library key={page} notes={listing} open={open} archive={page === 'archive'} />
          )}
          {page === 'graph' && !!live.length && (
            <Composer
              action={readonly ? undefined : agenda.create}
              graph
              db={db}
              save={saved}
              chat={chat}
              settings={settings}
              submit={(approved) => {
                navigate('chat')
                const start = !chat.files.items.some((file) => file.reused)
                if (start) window.history.replaceState(null, '', '#chat')
                chat.send(start, approved)
              }}
              history={chat.persistent ? () => navigate('chats') : undefined}
            />
          )}
          {page === 'graph' && (
            <button title="使用帮助" className="icon help" onClick={() => set({ type: 'help' })}>
              <CircleHelp />
            </button>
          )}
        </div>
      </main>
      {!readOnly && <Alerts db={db} agenda={agenda} desk={() => navigate('assistant')} />}
      {agenda.modals}
      {drag && (
        <div className="drag">
          <CloudUpload size={38} />
          {drag === 'chat' ? '松开以添加到本次提问' : '松开即可导入资料'}
          {drag === 'chat' && <small>附件仅留在会话中</small>}
        </div>
      )}
      <input
        hidden
        ref={input}
        type="file"
        accept={db.extensions.join(',')}
        multiple
        onChange={(e) => {
          upload(Array.from(e.target.files || []))
          e.target.value = ''
        }}
      />
      {modal?.type === 'upload' && (
        <Dialog title="导入资料" close={close}>
          <ImportPanel
            db={db}
            options={options}
            change={chooseOptions}
            after={after}
            busy={busy}
            footer={
              !!uploads.length &&
              !busy && (
                <footer>
                  <button className="btn" onClick={() => navigate('sources')}>
                    打开资料库
                  </button>
                </footer>
              )
            }
          >
            <button className="drop-target" onClick={() => input.current?.click()} disabled={busy}>
              <CloudUpload size={32} />
              <strong>{busy ? '正在本地处理…' : '拖放文件，或点击选择'}</strong>
              <small>PDF、Office、文本、代码、图片、录音等 · 每个文件不超过 20 MiB</small>
            </button>
            <p>本地保存原件、提取正文和摘要。同一文件自动去重。核对后可提炼为正式笔记。</p>
            <div className="imports">
              {uploads.map((u, i) => (
                <button key={i} disabled={!u.id} onClick={() => open(u.id!)}>
                  {u.error ? <AlertTriangle /> : u.id ? <CheckCircle2 /> : <FileText />}
                  <span>{u.name}</span>
                  <small className={u.error ? 'bad' : ''}>{u.status}</small>
                  {u.id && <ArrowUpRight />}
                </button>
              ))}
            </div>
          </ImportPanel>
        </Dialog>
      )}
      {modal?.type === 'reader' && (
        <Reader
          anchor={modal.anchor}
          graph={(id) => {
            navigate('graph')
            locate(id)
          }}
          key={modal.id}
          id={modal.id}
          db={db}
          close={close}
          open={open}
          after={after}
          edit={(note) => set({ type: 'editor', note })}
          askSource={
            chat.busy || chat.loading
              ? undefined
              : (source) => {
                  navigate('chat')
                  chat.files.add([source])
                }
          }
          derive={(source) => set({ type: 'editor', source })}
        />
      )}
      {modal?.type === 'editor' && (
        <Editor
          notes={notes}
          note={modal.note}
          source={modal.source}
          newFact={modal.newFact}
          close={close}
          after={after}
          category={page in categories ? (page as Cat) : undefined}
        />
      )}
      {modal?.type === 'search' && (
        <Lookup
          db={db}
          ask={(draft) => switchChat({ draft })}
          open={open}
          close={close}
          library={page === 'sources' ? undefined : (query) => navigate('sources', query)}
        />
      )}
      {nextChat && (
        <Dialog title="放弃未发送的内容？" close={() => promptSwitch(undefined)}>
          <p>切换会话会清空当前草稿和待发送的附件。已保存的历史会话与资料库不受影响。</p>
          <footer>
            <button
              className="btn"
              data-focus
              onClick={() => {
                promptSwitch(undefined)
                navigate('chat')
              }}
            >
              继续编辑
            </button>
            <button className="btn primary" onClick={() => switchChat(nextChat, true)}>
              放弃并切换
            </button>
          </footer>
        </Dialog>
      )}
      {modal?.type === 'compare' && (
        <Compare db={db} issue={modal.issue} after={after} close={close} open={open} />
      )}
      {modal?.type === 'guide' && <Guide db={db} initial={modal.initial} close={close} />}
      {modal?.type === 'settings' && (
        <Dialog title="知识库设置" close={close}>
          <h3>存储位置</h3>
          <p>
            {db.demo
              ? '演示库使用虚构数据，服务退出后清空。'
              : db.vault + ' · ' + (readOnly ? '只读' : '本地读写') + ' · Markdown'}
          </p>
          <h3>本地搜索</h3>
          <p>
            {db.semantic
              ? '已启用语义检索。向量只缓存在本机内存中，#标签仍按原词筛选。'
              : db.semanticWarning ||
                '当前使用关键词。安装 semantic 扩展后可用 --embeddings 指定本机中文模型目录。'}
          </p>
          <h3>助手与模型</h3>
          <div className="settings-links">
            <button className="btn" onClick={() => set({ type: 'guide', initial: 'connect' })}>
              连接助手
            </button>
            <button className="btn" onClick={() => set({ type: 'guide', initial: 'model' })}>
              问答模型
            </button>
            <button className="btn" onClick={() => set({ type: 'guide', initial: 'daily' })}>
              知识整理
            </button>
          </div>
          <p>
            定时总结使用助手端选择的模型。
            {db.model
              ? '资料提炼和手动冲突检查使用本机模型 ' + db.model + '。'
              : '提炼和冲突检查使用本地规则，可通过 --model 指定本机模型。'}
          </p>
          <h3>自动整理</h3>
          <p>自动分类、重复检查与关系识别已启用。每 8 秒检查外部修改。分类可在编辑时手动调整。</p>
          {db.watch && (
            <>
              <h3>自动收件 · {db.watch.folder}</h3>
              <p>
                本次运行已导入 {db.watch.imported} 份，跳过重复 {db.watch.duplicates} 份。
              </p>
              {db.watch.errors.map((w) => (
                <div key={w} className="warn">
                  {w}
                </div>
              ))}
            </>
          )}
          <footer>
            <small>Jarvis v{clientVersion}</small>
            <button
              className="btn"
              onClick={() => {
                refresh()
                close()
              }}
            >
              重新扫描
            </button>
          </footer>
        </Dialog>
      )}
      {modal?.type === 'help' && (
        <Dialog title="使用图谱" close={close}>
          <p>
            拖动画布平移，滚轮缩放。悬停查看邻居，点击节点打开笔记。节点颜色代表分类，带图标的是分类中关系较多的笔记。
          </p>
          <p>实线表示正文链接，虚线表示共同标签或相似内容。在左上角筛选分类、关系和标签显示。</p>
          <p>
            ⌘ / Ctrl + K　搜索知识库
            <br />⌘ / Ctrl + J　新建笔记
            <br />
            Esc　关闭窗口或退出专注模式
          </p>
        </Dialog>
      )}
      {toast && !modal && (
        <div className="toast" role="status">
          {toast}
          <button onClick={() => tell('')}>
            <X size={14} />
          </button>
        </div>
      )}
    </div>
  )
}

function Library({ notes, open, archive }: { notes: Note[]; open: Open; archive: boolean }) {
  const [q, type] = useState(''),
    [sort, order] = useState('modified')
  const rows = notes.filter((n) =>
    [n.title, ...n.tags, n.excerpt].join(' ').toLowerCase().includes(q.trim().toLowerCase()),
  )
  if (sort === 'name') rows.sort((a, b) => a.title.localeCompare(b.title, 'zh'))
  return (
    <div className="scroll">
      <div className="sheet">
        <div className="list-tools">
          <label>
            <ListFilter />
            <input
              value={q}
              onChange={(e) => type(e.target.value)}
              placeholder="筛选标题、标签或摘要"
            />
          </label>
          <select aria-label="排序" value={sort} onChange={(e) => order(e.target.value)}>
            <option value="modified">最近更新</option>
            <option value="name">标题排序</option>
          </select>
        </div>
        {archive && <p>已归档的笔记不会进入图谱和问答，打开笔记即可恢复。</p>}
        {rows.length ? (
          <Rows notes={rows} open={open} />
        ) : (
          <div className="empty">{archive ? <ArchiveRestore /> : <Inbox />}暂无匹配内容</div>
        )}
      </div>
    </div>
  )
}

export function Rows({ notes, open }: { notes: Note[]; open: Open }) {
  return (
    <div className="rows">
      {notes.map((n) => (
        <button className="row" key={n.id} onClick={() => open(n.id)}>
          <Dot id={n.category} />
          <div>
            <strong>
              {n.title} {n.starred && <Star size={13} fill="#eeaf31" stroke="none" />}
            </strong>
            <small>{n.summary || n.excerpt}</small>
          </div>
          <span>{label(n)}</span>
          <time>{date(n.modified).slice(0, 10)}</time>
          <ChevronRight size={16} />
        </button>
      ))}
    </div>
  )
}

createRoot(document.getElementById('root')!).render(<App />)
