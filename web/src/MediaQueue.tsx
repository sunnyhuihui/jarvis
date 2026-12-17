import { useEffect, useRef, useState } from 'react'
import { ScanText, CheckCircle2 } from 'lucide-react'
import { api, Dialog, err, type Note, type Open, type Result } from './shared'

export type MediaStats = {
  waiting: number
  recognized: number
  kept: number
  captioned: number
  scanned: number
  voice: number
}
type Item = {
  note: Note
  checked: boolean
  state?: 'done' | 'running' | 'failed'
  message?: string
}

export function MediaQueue({
  open,
  stats,
  notes,
  enabled,
  locked,
  refresh,
}: {
  open: Open
  stats: MediaStats
  notes: Note[]
  enabled: boolean
  locked: boolean
  refresh: () => Promise<void>
}) {
  const [items, change] = useState<Item[]>()
  const [busy, wait] = useState(false)
  const [stopping, stop] = useState(false)
  const cancel = useRef(false)
  useEffect(
    () => () => {
      cancel.current = true
    },
    [],
  )
  if (!items && !Object.values(stats).some(Boolean)) return null
  const picked = items?.filter((item) => item.checked && item.state !== 'done') || []
  const done = items?.filter((item) => item.state === 'done').length || 0
  function update(id: string, fields: Partial<Item>) {
    change((current) => current?.map((row) => (row.note.id === id ? { ...row, ...fields } : row)))
  }
  async function run() {
    if (busy || !enabled || locked || !picked.length) return
    wait(true)
    cancel.current = false
    stop(false)
    try {
      for (const { note } of picked) {
        if (cancel.current) break
        update(note.id, { state: 'running', message: '本机识别中…' })
        try {
          const result = await api<Result>('notes/' + note.id + '/recognize', {
            expected: note.sha256,
          })
          update(note.id, {
            state: 'done',
            checked: false,
            message: result.warning || (result.note.indexed ? '已识别并摘录' : '已识别，待提炼'),
          })
        } catch (error) {
          update(note.id, { state: 'failed', message: err(error) })
        }
      }
      await refresh()
    } finally {
      wait(false)
      stop(false)
    }
  }
  return (
    <>
      <div className="media-health">
        <ScanText size={19} />
        <div>
          <strong>{stats.waiting ? stats.waiting + ' 张图片待识别' : '多媒体资料'}</strong>
          <small>
            已识别 {stats.recognized} 张图片、{stats.scanned} 份扫描件 · 已转写 {stats.voice} 段录音
            {!!stats.kept && ' · 保留原图 ' + stats.kept + ' 张'}
            {!!stats.captioned && ' · 手写图注 ' + stats.captioned + ' 张'}
          </small>
        </div>
        {stats.waiting > 0 &&
          (enabled ? (
            <button
              className="btn"
              disabled={!notes.length || locked}
              onClick={() => change(notes.map((note) => ({ note, checked: true })))}
            >
              批量识别
            </button>
          ) : (
            <small>需本机 OCR 组件</small>
          ))}
      </div>
      {items && (
        <Dialog
          title="批量识别图片"
          classes="media-queue"
          close={() => {
            if (!busy) change(undefined)
          }}
        >
          <p>
            逐张核对原件和版本，在本机识别文字、提取原句。保留原图和修订历史，不自动转成个人记忆。
          </p>
          <div className="media-count" role="status">
            <button
              className="textbtn"
              disabled={busy || done === items.length}
              onClick={() =>
                change(
                  items.map((item) => ({
                    ...item,
                    checked: !picked.length && item.state !== 'done',
                  })),
                )
              }
            >
              {picked.length ? '取消选择' : '全选'}
            </button>
            <small>
              已完成 {done} / {items.length}
            </small>
          </div>
          <div className="media-items">
            {items.map(({ note, state, checked, message }) => (
              <div key={note.id}>
                <label className={state}>
                  {state === 'done' ? (
                    <CheckCircle2 size={16} />
                  ) : (
                    <input
                      type="checkbox"
                      disabled={busy}
                      checked={checked}
                      onChange={(e) => update(note.id, { checked: e.target.checked })}
                    />
                  )}
                  <span>
                    <strong>{note.filename || note.title}</strong>
                    {message && <small>{message}</small>}
                  </span>
                </label>
                {state === 'failed' && (
                  <button
                    className="textbtn"
                    disabled={busy}
                    onClick={() => {
                      change(undefined)
                      open(note.id)
                    }}
                  >
                    查看原图并处理
                  </button>
                )}
              </div>
            ))}
          </div>
          <footer>
            {busy ? (
              <button
                className="btn"
                disabled={stopping}
                onClick={() => {
                  cancel.current = true
                  stop(true)
                }}
              >
                {stopping ? '正在完成当前图片…' : '本张完成后停止'}
              </button>
            ) : (
              <>
                <button className="btn" onClick={() => change(undefined)}>
                  关闭
                </button>
                {done < items.length && (
                  <button className="btn primary" disabled={locked || !picked.length} onClick={run}>
                    识别并摘录 · {picked.length}
                  </button>
                )}
              </>
            )}
          </footer>
        </Dialog>
      )}
    </>
  )
}
