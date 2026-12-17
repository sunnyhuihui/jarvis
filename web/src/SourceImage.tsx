import { useEffect, useState } from 'react'
import { Pencil, ScanText, ZoomIn } from 'lucide-react'
import { api, Dialog, err, request, type Full, type Result } from './shared'

export function SourceImage({
  note,
  ocr,
  editable,
  saved,
}: {
  note: Full
  ocr: boolean
  editable: boolean
  saved: (result: Result) => void
}) {
  const [url, set] = useState('')
  const [message, fail] = useState('')
  const [editing, edit] = useState(false)
  const [caption, write] = useState(note.recognition === 'caption' ? note.body : '')
  const [zoom, show] = useState(false)
  const [busy, wait] = useState(false)
  const endpoint = 'notes/' + note.id
  useEffect(() => {
    const controller = new AbortController()
    let blob = ''
    request(endpoint + '/preview?expected=' + note.sha256, undefined, 'GET', controller.signal)
      .then((r) => r.blob())
      .then((file) => {
        if (controller.signal.aborted) return
        blob = URL.createObjectURL(file)
        set(blob)
      })
      .catch((e) => {
        if (!controller.signal.aborted) fail(err(e))
      })
    return () => {
      controller.abort()
      if (blob) URL.revokeObjectURL(blob)
    }
  }, [endpoint, note.sha256])
  const pending = !note.recognition || note.recognition === 'image'
  async function handle(action: 'keep' | 'caption' | 'ocr') {
    if (!editable || busy) return
    wait(true)
    fail('')
    try {
      const expected = note.sha256
      const result =
        action === 'ocr'
          ? await api<Result>(endpoint + '/recognize', { expected })
          : await api<Result>(endpoint + '/image', {
              expected,
              action,
              text: action === 'caption' ? caption : '',
            })
      edit(false)
      saved(result)
    } catch (e) {
      fail(err(e))
    } finally {
      wait(false)
    }
  }
  return (
    <div className="source-image">
      {url && (
        <button
          type="button"
          title="放大查看原图"
          aria-label="放大查看原图"
          onClick={() => show(true)}
        >
          <img src={url} alt={note.filename} />
          <ZoomIn size={17} />
        </button>
      )}
      {message && (
        <div className="warn" role="alert">
          {message}
        </div>
      )}
      {zoom && (
        <Dialog title={note.filename || '图片'} classes="image-view" close={() => show(false)}>
          <img src={url} alt={note.filename} />
        </Dialog>
      )}
      {url &&
        editable &&
        (pending || note.recognition === 'caption') &&
        (editing ? (
          <div className="image-caption" data-unsaved>
            <label>
              图注
              <textarea
                rows={4}
                autoFocus
                placeholder="写下图中信息，方便日后检索…"
                value={caption}
                onChange={(e) => write(e.target.value)}
                maxLength={2000}
              />
            </label>
            <div>
              <button className="btn" disabled={busy} onClick={() => edit(false)}>
                取消
              </button>
              <button
                className="btn primary"
                disabled={busy || !caption.trim()}
                onClick={() => handle('caption')}
              >
                保存图注
              </button>
            </div>
          </div>
        ) : (
          <div className="source-tools">
            {ocr && pending && (
              <button className="btn" disabled={busy} onClick={() => handle('ocr')}>
                <ScanText />
                识别图片文字
              </button>
            )}
            <button className="btn" disabled={busy} onClick={() => edit(true)}>
              <Pencil />
              {pending ? '补写图注' : '编辑图注'}
            </button>
            {!note.recognition && (
              <button className="textbtn" disabled={busy} onClick={() => handle('keep')}>
                仅保留原图
              </button>
            )}
          </div>
        ))}
    </div>
  )
}
