import { useState } from 'react'
import { BookOpen, FileText, Link2, Plus, Unlink } from 'lucide-react'
import { Dialog, api, date, type Full, type Note, type Open, type Workspace } from './shared'
import { Thumbnail, photoPath, sourcePhoto } from './Thumbnail'

function Preview({ note }: { note?: Note }) {
  return note && sourcePhoto(note) ? (
    <Thumbnail src={photoPath(note)} name={note.title} />
  ) : note?.type === 'source' ? (
    <FileText size={16} />
  ) : (
    <BookOpen size={16} />
  )
}

type Pair = { owner: Note; id: string; file?: Note }

export function MaterialLinks({
  db,
  note,
  open,
  blocked,
  act,
  changed,
}: {
  db: Workspace
  note: Full
  open: Open
  blocked: boolean
  act: (fn: () => Promise<void>) => Promise<void>
  changed: (value: Full, message: string) => void
}) {
  const [picking, choose] = useState(false)
  const [query, type] = useState('')
  const [limit, more] = useState(30)
  const index = new Map(db.notes.map((n) => [n.id, n]))
  const source = note.type === 'source'
  if (source ? note.status !== 'source' : !index.get(note.id)?.linkable) return null

  const pairs: Pair[] = source
    ? db.notes
        .filter((n) => n.linkable && (n.source_ref === note.id || n.related_sources?.[note.id]))
        .map((n) => ({ owner: n, id: note.id, file: note }))
    : Object.keys(note.related_sources || {}).map((id) => ({
        owner: note,
        id,
        file: index.get(id),
      }))
  const noun = source ? '笔记' : '资料'
  const writable = !db.readOnly && (!source || note.attachment)
  if (!pairs.length && !writable) return null
  const full = !source && pairs.length >= 12
  const candidates = picking
    ? db.notes.filter((n) => {
        if (source) {
          if (
            !n.linkable ||
            n.source_ref === note.id ||
            n.related_sources?.[note.id] ||
            Object.keys(n.related_sources || {}).length >= 12
          )
            return false
        } else if (
          n.type !== 'source' ||
          n.status !== 'source' ||
          !n.attachment ||
          n.id === note.source_ref ||
          note.related_sources?.[n.id]
        )
          return false
        return [n.title, n.scope, n.filename, ...n.tags]
          .join(' ')
          .toLowerCase()
          .includes(query.trim().toLowerCase())
      })
    : []

  function update({ owner, id, file }: Pair, action: 'link' | 'unlink') {
    if (!writable || blocked) return
    choose(false)
    act(async () => {
      const value = await api<Full>('notes/' + owner.id + '/sources', {
        expected: owner.sha256,
        source: { id, sha256: action === 'link' ? file?.sha256 : owner.related_sources?.[id] },
        action,
      })
      changed(value, action === 'link' ? '已关联，原件保持不变' : '已解除关联，笔记和原件均已保留')
    })
  }
  return (
    <div className="material-links">
      <div>
        <Link2 size={14} />
        关联{noun}
        {pairs.length > 0 && ' · ' + pairs.length}
        {writable && (
          <button
            type="button"
            className="textbtn"
            disabled={blocked || full}
            onClick={() => {
              type('')
              more(30)
              choose(true)
            }}
            aria-label={'关联' + noun}
          >
            <Plus size={14} />
            {full ? '已达 12 份上限' : '添加'}
          </button>
        )}
      </div>
      {pairs.map((pair) => {
        const { owner, id, file } = pair
        const peer = source ? owner : file
        const original = owner.source_ref === id
        const current = file?.type === 'source' && file.status === 'source'
        const stale = !original && owner.related_sources?.[id] !== file?.sha256
        const name = peer?.title || id
        return (
          <div key={source ? owner.id : id} className="material-link">
            <button
              type="button"
              onClick={() => peer && open(peer.id)}
              disabled={!peer}
              aria-label={'打开关联' + noun + ' ' + name}
            >
              <Preview note={peer} />
              <strong title={name}>{name}</strong>
            </button>
            {original ? (
              <small>提炼出处</small>
            ) : (
              <>
                {!current ? (
                  <small>资料不可用</small>
                ) : (
                  stale && (
                    <>
                      <small>资料已更新</small>
                      {writable && (
                        <button
                          className="textbtn"
                          type="button"
                          disabled={blocked}
                          onClick={() => update(pair, 'link')}
                        >
                          确认新版
                        </button>
                      )}
                    </>
                  )
                )}
                {writable && (
                  <button
                    type="button"
                    disabled={blocked}
                    className="icon"
                    title="解除关联，保留双方"
                    aria-label={'解除关联 ' + name}
                    onClick={() => update(pair, 'unlink')}
                  >
                    <Unlink size={14} />
                  </button>
                )}
              </>
            )}
          </div>
        )
      })}
      {picking && (
        <Dialog title={'关联' + noun} close={() => choose(false)} classes="link-picker">
          <p>
            为《{note.title}》选择{noun}。仅在笔记里记录关联版本，不改原件，也不会自动核实内容。
          </p>
          <input
            data-focus
            className="query"
            placeholder="搜索标题、文件名、范围或标签"
            aria-label={'筛选' + noun}
            value={query}
            onChange={(e) => {
              type(e.target.value)
              more(30)
            }}
            maxLength={200}
          />
          <div className="link-options">
            {candidates.slice(0, limit).map((item) => (
              <button
                type="button"
                key={item.id}
                disabled={blocked}
                aria-label={'关联 ' + item.title}
                onClick={() =>
                  update(
                    source
                      ? { owner: item, id: note.id, file: note }
                      : { owner: note, id: item.id, file: item },
                    'link',
                  )
                }
              >
                <Preview note={item} />
                <span>
                  <strong>{item.title}</strong>
                  <small>
                    {item.filename || (item.scope === 'global' ? '全局' : item.scope)} ·{' '}
                    {date(item.modified)}
                  </small>
                </span>
                <Plus size={15} />
              </button>
            ))}
            {!candidates.length && (
              <p>
                没有可关联的{noun}。
                {source ? '可选择未达到上限的正式笔记。' : '可选择有原件的在库资料。'}
              </p>
            )}
            {candidates.length > limit && (
              <button type="button" className="textbtn" onClick={() => more(limit + 30)}>
                显示更多
              </button>
            )}
          </div>
        </Dialog>
      )}
    </div>
  )
}
