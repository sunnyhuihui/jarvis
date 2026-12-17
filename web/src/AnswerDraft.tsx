import { useState } from 'react'
import { BookmarkPlus } from 'lucide-react'
import { api, Dialog, err } from './shared'
import type { Answer } from './useChat'

export function AnswerDraft({
  question,
  result,
  close,
  saved,
}: {
  question: string
  result: Answer
  close: () => void
  saved: (id: string) => void
}) {
  const refs = result.citations.flatMap((ref, i) =>
    !result.cited || result.cited.includes(i + 1)
      ? [
          '[' +
            (i + 1) +
            '] ' +
            ref.title +
            (ref.file_location ? ' · ' + ref.file_location : '') +
            (ref.sha256 ? ' · 版本 ' + ref.sha256.slice(0, 10) : ''),
        ]
      : [],
  )
  const [body, write] = useState(
    result.answer + (refs.length ? '\n\n参考资料\n\n' + refs.join('\n\n') : ''),
  )
  const [title, name] = useState(question.replace(/\s+/g, ' ').slice(0, 90))
  const [scope, choose] = useState('global')
  const [error, fail] = useState('')
  const [busy, wait] = useState(false)
  return (
    <Dialog
      title="保存为待核实建议"
      classes="editor answer-draft"
      close={() => {
        if (!busy) close()
      }}
    >
      <form
        onSubmit={async (e) => {
          e.preventDefault()
          if (busy) return
          wait(true)
          try {
            const row = await api<{ id: string; action: string }>('chat/suggest', {
              title,
              body,
              scope,
            })
            if (row.action === 'dismissed') fail('相同建议已归档。如需恢复，请从归档中查看。')
            else saved(row.id)
          } catch (e) {
            fail(err(e))
          } finally {
            wait(false)
          }
        }}
      >
        <label>
          标题
          <input
            data-focus
            value={title}
            required
            maxLength={180}
            onChange={(e) => name(e.target.value)}
          />
        </label>
        <label>
          适用范围
          <input value={scope} required maxLength={120} onChange={(e) => choose(e.target.value)} />
        </label>
        <label>
          正文
          <textarea
            rows={9}
            maxLength={64000}
            value={body}
            required
            onChange={(e) => write(e.target.value)}
          />
        </label>
        <small>只保存以上文字。附件原件留在会话中，确认前不会作为长期记忆参与问答。</small>
        {error && (
          <div className="warn" role="alert">
            {error}
          </div>
        )}
        <footer>
          <button type="button" className="btn" disabled={busy} onClick={close}>
            取消
          </button>
          <button
            className="btn primary"
            disabled={busy || !title.trim() || !scope.trim() || !body.trim()}
          >
            <BookmarkPlus />
            保存建议
          </button>
        </footer>
      </form>
    </Dialog>
  )
}
