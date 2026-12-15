import { useState } from 'react'
import { ArrowUpRight, Bot, Check, ChevronRight, Copy, Feather, MessageSquareText } from 'lucide-react'
import { active, agentName, date, Dot, type Workspace, type Open, type Note } from './shared'
import './agents.css'

const prompts = [
  ['记住方法', '把刚才验证过的方法记到我的个人知识库，写清适用条件、步骤和限制。'],
  ['记录决定', '把这次讨论最后的决定和原因记到我的个人知识库，保留日期和来源。'],
  ['生成候选', '从本次任务里提炼一条值得复用的经验，交给 Jarvis 待我确认。'],
]
const kinds: Record<string, string> = {
  method: '方法',
  preference: '偏好',
  profile: '背景',
  event: '经历',
  knowledge: '知识',
  decision: '决策',
  project: '项目',
  fragment: '碎片',
}

function Examples() {
  const [index, pick] = useState(0)
  const [status, message] = useState('')
  const text = prompts[index][1]
  async function copy() {
    try {
      await navigator.clipboard.writeText(text)
      message('已复制')
    } catch {
      message('请选中文字复制')
    }
  }
  return (
    <section className="example-ask">
      <header>
        <MessageSquareText />
        <h2>在对话里记一笔</h2>
      </header>
      <p>在 Codex 或 WorkBuddy 对话中直接说</p>
      <div className="utterance">{text}</div>
      <button className="btn" onClick={copy}>
        {status === '已复制' ? <Check /> : <Copy />}
        {status || '复制示例'}
      </button>
      <div className="sample-choices">
        {prompts.map(([label], i) => (
          <button
            key={label}
            aria-pressed={i === index}
            onClick={() => {
              pick(i)
              message('')
            }}
          >
            {label}
          </button>
        ))}
      </div>
      <details>
        <summary>保存后在哪里查看？</summary>
        <p>
          明确要求记住的内容直接加入知识库。助手主动整理的建议会先留在「待确认」，确认前不会进入问答或个人画像。
        </p>
        <p>需在助手端启用 Jarvis 写入工具或 Skill。页面显示已收到的记录，无法判断助手是否在线。</p>
      </details>
    </section>
  )
}

function Entry({ note: n, open }: { note: Note; open: Open }) {
  const pending = n.status === 'needs-review' && !n.filed
  return (
    <button className={'agent-entry' + (pending ? ' suggested' : '')} onClick={() => open(n.id)}>
      <div className="agent-meta">
        <Bot size={15} />
        <span>{agentName(n.agent)}</span>
        <i /> {n.fact_key ? '个人事实' : kinds[n.type] || '笔记'}{' '}
        <time className="push">{date(n.modified)}</time>
      </div>
      <h3>
        <Dot id={n.category} />
        {n.title}
      </h3>
      <p>{n.excerpt.replace(/\[\[([^|\]]+\|)?(.*?)\]\]/g, '$2').replace(/(^|\s)#+ /g, ' ')}</p>
      <footer>
        <small>
          {n.scope === 'global' ? '全局' : n.scope}
          {n.tags.slice(0, 3).map((t) => '　#' + t)}
        </small>
        <span>
          {n.filed ? '查看参考' : pending ? '核对内容' : active(n) ? '打开笔记' : '查看归档'}
          {pending ? <ArrowUpRight /> : <ChevronRight />}
        </span>
      </footer>
    </button>
  )
}

export function Agents({ db, open }: { db: Workspace; open: Open }) {
  const [filter, choose] = useState('all')
  const notes = db.notes.filter((n) => n.agent && (filter === 'all' || filter === n.agent))
  const groups = [
    ['待确认', notes.filter((n) => n.status === 'needs-review' && !n.filed)],
    ['整理参考', notes.filter((n) => n.filed)],
    ['已入库', notes.filter(active)],
    ['已归档', notes.filter((n) => n.status === 'archived')],
  ] as const
  return (
    <div className="scroll">
      <div className="agent-layout">
        <div>
          <div className="switch">
            {[
              'all',
              'codex',
              'workbuddy',
              'claude',
              ...(db.notes.some((n) => n.agent === 'other') ? ['other'] : []),
            ].map((id) => (
              <button
                key={id}
                className={filter === id ? 'on' : ''}
                aria-pressed={filter === id}
                onClick={() => choose(id)}
              >
                {id === 'all' ? '全部助手' : agentName(id)}
              </button>
            ))}
          </div>
          {!notes.length && (
            <section className="agent-empty">
              <Feather size={27} />
              <h2>这里还没有{filter === 'all' ? '助手' : agentName(filter)}记录</h2>
              <p>写入后会自动显示。可以复制一条示例，在助手对话中试一试。</p>
            </section>
          )}
          {groups.map(
            ([title, items]) =>
              items.length > 0 && (
                <section key={title}>
                  <header>
                    <h2>{title}</h2>
                    <small>{items.length} 条</small>
                  </header>
                  {items.map((n) => (
                    <Entry key={n.id} note={n} open={open} />
                  ))}
                </section>
              ),
          )}
        </div>
        <Examples />
      </div>
    </div>
  )
}
