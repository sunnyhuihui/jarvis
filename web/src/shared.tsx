import { BookOpen, BriefcaseBusiness, CodeXml, Inbox, Leaf, X } from 'lucide-react'
import { useEffect, useRef, type ReactNode } from 'react'

export const categories = {
  work: { label: '工作项目', icon: BriefcaseBusiness, color: '#4884ed' },
  code: { label: '编程开发', icon: CodeXml, color: '#8f70df' },
  learn: { label: '学习研究', icon: BookOpen, color: '#f18b3e' },
  life: { label: '个人日常', icon: Leaf, color: '#2eaf8c' },
  inbox: { label: '收集箱', icon: Inbox, color: '#db6e8c' },
}
export type Cat = keyof typeof categories
export const cats = Object.keys(categories) as Cat[]
export type Note = {
  id: string
  title: string
  type: string
  status: string
  sha256: string
  modified: string
  created: string
  path: string
  scope: string
  tags: string[]
  category: Cat
  starred: boolean
  automatic: boolean
  aliases: string[]
  permalink: string
  excerpt: string
  last_editor?: string
  agent?: string
  capture_mode?: 'explicit' | 'suggested'
  reviewed_at?: string
  attachment: boolean
  filename?: string
  recognition?: 'pdf' | 'pdf-ocr' | 'ocr' | 'voice' | 'html' | 'image' | 'caption'
  web_url?: string
  evidence: string
  summary?: string
  filed?: boolean
  redundant?: boolean
  duplicate_of?: string
  organized?: boolean
  indexed?: boolean
  source_ref?: string
  related_sources?: Record<string, string>
  linkable?: boolean
  fact_key?: string
  as_of?: string
  organize_action?: 'summary' | 'guide' | 'merge' | 'classify' | 'revise'
  organize_mode?: 'incremental' | 'initialize' | 'rebuild'
  organize_from?: string
  organize_until?: string
  organize_category?: Cat
}
export type ReferenceCheck = { blocked: boolean; changed: string[]; carried: string[] }
export type Full = Note & {
  reference_check?: ReferenceCheck | null
  body: string
  extracts?: string[]
  sources: string[]
  recorded_at?: string
  original_status?: string
  aliases: string[]
}
export type Edge = {
  source: string
  target: string
  kind: 'link' | 'similar' | 'tag' | 'material'
  weight: number
  label: string
}
export type InspectionPair = {
  left_quote?: string
  right_quote?: string
  mode: 'semantic' | 'terms' | 'rules' | 'exact'
  expected_left: string
  expected_right: string
  merge_left: string
  merge_right: string
  protected_left: boolean
  protected_right: boolean
}
export type Issue = {
  left: string
  right: string
  kind: 'similar' | 'conflict' | 'duplicate'
  reason: string
  left_quote?: string
  right_quote?: string
  inspection?: InspectionPair
}
export type Workspace = {
  notes: Note[]
  edges: Edge[]
  materialEdges: Edge[]
  issues: Issue[]
  waiting: string[]
  warnings: string[]
  readOnly: boolean
  model: string | null
  semantic: boolean
  semanticWarning: string
  imageModel: { ready: boolean; installed: boolean; runtime: boolean }
  version: string
  governanceVersion: string
  verificationDue: number
  vault: string
  demo: boolean
  connectionsEnabled: boolean
  media: { ocr: boolean; voice: boolean }
  extensions: string[]
  watch: null | { folder: string; imported: number; duplicates: number; errors: string[] }
}
export type Result = {
  warning?: string
  note: Full
  action: 'created' | 'duplicate' | 'imported' | 'corrected' | 'repaired'
}
export type Anchor = {
  excerpt: string
  sha256?: string
  location?: {
    line: number
    end_line: number
    heading: string
    page: number | null
    repeated: boolean
  } | null
}
export type Open = (id: string, anchor?: Anchor) => void
export const active = (n: Note) => n.status === 'active' && n.type !== 'source' && !n.duplicate_of
export const date = (s: string) => s?.replace('T', ' ').slice(0, 16)
export function label(n: Note) {
  if (n.duplicate_of) return '已折叠副本'
  if (n.filed) return '整理参考'
  return n.status === 'archived'
    ? '已归档'
    : n.type === 'source'
      ? '来源资料'
      : n.status === 'needs-review'
        ? '待核实'
        : n.fact_key
          ? '个人事实'
          : categories[n.category].label
}
export function err(e: unknown) {
  return e instanceof Error ? e.message : '操作失败，请重试'
}
export async function request(url: string, body?: unknown, method = 'POST', signal?: AbortSignal) {
  const binary = body instanceof Blob
  const response = await fetch('/api/' + url, {
    method: body === undefined ? 'GET' : method,
    signal,
    headers: {
      'X-Jarvis': '1',
      ...(!binary && body !== undefined ? { 'Content-Type': 'application/json' } : {}),
    },
    body: binary ? body : JSON.stringify(body),
  })
  if (!response.ok) {
    const message = await response.json().catch(() => null)
    throw new Error(message?.detail || '操作失败，请检查本机服务')
  }
  return response
}
export async function api<T>(url: string, body?: unknown, method?: string): Promise<T> {
  return (await request(url, body, method)).json()
}
export function Dialog({
  title,
  children,
  close,
  classes = '',
}: {
  title: string
  children: ReactNode
  close: () => void
  classes?: string
}) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const el = ref.current!
    el.showModal()
    el.querySelector<HTMLElement>('[data-focus]')?.focus()
    return () => el.close()
  }, [])
  return (
    <dialog
      ref={ref}
      className={classes}
      onCancel={(e) => {
        e.preventDefault()
        close()
      }}
      aria-label={title}
      onClick={(e) => {
        if (e.target === ref.current && !classes.includes('editor')) close()
      }}
    >
      <section>
        <header>
          <h2>{title}</h2>
          <button type="button" aria-label="关闭" className="icon" onClick={close}>
            <X />
          </button>
        </header>
        {children}
      </section>
    </dialog>
  )
}
export function Dot({ id }: { id: Cat }) {
  return <i className="dot" style={{ background: categories[id].color }} />
}

export function briefText(text: string) {
  return text
    .replace(/\[\[([^|\]]+\|)?(.*?)\]\]/g, '$2')
    .replace(/(^|\s)#{1,6} /g, ' ')
    .trim()
}

export const agentName = (id?: string) =>
  id === 'codex'
    ? 'Codex'
    : id === 'workbuddy'
      ? 'WorkBuddy'
      : id === 'claude'
        ? 'Claude'
        : '其他助手'
