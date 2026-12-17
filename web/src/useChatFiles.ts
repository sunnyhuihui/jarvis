import { useRef, useState } from 'react'
import { api, err, type Note } from './shared'

export type ChatFile = {
  id: string
  name: string
  size: number
  mime: string
  method: 'text' | 'image' | 'pdf' | 'pdf-ocr' | 'ocr' | 'voice' | 'caption'
  sha256: string
  chars: number
  source?: string
}

type Item = {
  key: string
  name: string
  size: number
  input?: File | Note
  ready?: ChatFile
  reused?: boolean
  error?: string
}

const mb = 1024 * 1024
const extensions: Record<string, string> = {
  'image/png': 'png',
  'image/jpeg': 'jpg',
  'image/webp': 'webp',
  'image/gif': 'gif',
  'image/tiff': 'tiff',
  'image/svg+xml': 'svg',
  'application/pdf': 'pdf',
  'text/html': 'html',
  'text/plain': 'txt',
}
function withName(file: File) {
  // Some clipboards only provide the MIME type. The server still validates the bytes.
  const ext = extensions[file.type]
  if (!ext || /\.[a-z0-9]+$/i.test(file.name)) return file
  return new File([file], (file.name || '粘贴的附件') + '.' + ext, { type: file.type })
}
export const isImage = (file: ChatFile) => file.mime.startsWith('image/')
export const fileSize = (n: number) =>
  n < 1024 ? n + ' B' : n < mb ? Math.ceil(n / 1024) + ' KB' : (n / mb).toFixed(1) + ' MB'

function release(id: string) {
  // DELETE only evicts an unsent draft. History is deleted with its conversation.
  api('chat/files/' + id, {}, 'DELETE').catch(() => {})
}

export function useChatFiles() {
  const [items, show] = useState<Item[]>([])
  const current = useRef<Item[]>([])
  const [warning, warn] = useState('')
  const [combine, include] = useState(false)
  const queue = useRef(Promise.resolve())
  const temporary = useRef(new Set<string>())
  const ready = items.flatMap((item) => item.ready || [])

  function update(next: Item[]) {
    current.current = next
    show(next)
  }

  function enqueue(item: Item) {
    // Vision and the local transcription engine each process one document at a time.
    queue.current = queue.current.then(async () => {
      const active = () => current.current.some((row) => row.key === item.key)
      if (!active() || !item.input) return
      const input = item.input
      try {
        const file =
          input instanceof File
            ? await api<ChatFile>(
                'chat/files?' + new URLSearchParams({ filename: input.name }),
                input,
              )
            : await api<ChatFile>('chat/source/' + input.id, { expected: input.sha256 })
        if (!active()) return release(file.id)
        const others = current.current.filter((row) => row.key !== item.key)
        if (others.some((row) => row.ready?.sha256 === file.sha256)) {
          release(file.id)
          update(others)
          warn('已跳过内容相同的附件')
          return
        }
        if (others.reduce((sum, row) => sum + row.size, file.size) > 32 * mb) {
          release(file.id)
          throw Error('本轮附件合计超过 32 MB')
        }
        temporary.current.add(file.id)
        update(
          current.current.map((row) =>
            row === item ? { ...row, input: undefined, size: file.size, ready: file } : row,
          ),
        )
      } catch (e) {
        if (active())
          update(current.current.map((row) => (row === item ? { ...row, error: err(e) } : row)))
      }
    })
  }

  function add(inputs: (File | Note | ChatFile)[]) {
    warn('')
    const next = [...current.current]
    for (const original of inputs) {
      const input = original instanceof File ? withName(original) : original
      if (next.length >= 6) {
        warn('每轮最多 6 个附件，其余文件未添加')
        break
      }
      const size = 'size' in input ? input.size : 0
      const name = 'name' in input ? input.name : input.filename || input.title
      if (size > 20 * mb || next.reduce((sum, row) => sum + row.size, size) > 32 * mb) {
        warn('未添加「' + name + '」。单个文件最多 20 MB，每轮合计 32 MB')
        continue
      }
      const key = crypto.randomUUID()
      if ('method' in input) {
        if (!next.some((row) => row.ready?.sha256 === input.sha256))
          next.push({ key, name, size, ready: input, reused: true })
      } else {
        const item = { key, name, size, input }
        next.push(item)
        enqueue(item)
      }
    }
    update(next)
  }

  function remove(item: Item) {
    if (item.ready && !item.reused && temporary.current.delete(item.ready.id))
      release(item.ready.id)
    const rest = current.current.filter((row) => row !== item)
    update(rest)
    warn('')
    if (!rest.length) include(false)
  }

  function clear(reset: boolean) {
    update([])
    warn('')
    include(false)
    if (reset) {
      for (const id of temporary.current) release(id)
      temporary.current.clear()
    }
  }

  return {
    items,
    ready,
    add,
    remove,
    clear,
    combine,
    include,
    warning,
    warn,
    blocked: items.length !== ready.length,
    hasImages: ready.some(isImage),
    retry: (item: Item) => {
      const retry = { ...item, error: undefined }
      update(current.current.map((row) => (row === item ? retry : row)))
      enqueue(retry)
    },
    sent: (files: ChatFile[], saved: boolean) => {
      if (saved) for (const file of files) temporary.current.delete(file.id)
      clear(false)
    },
  }
}
