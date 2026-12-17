import { useEffect, useState } from 'react'
import { api, err } from './shared'
import { CodeBlock } from './CodeBlock'
import { staticLanguage } from './answerMarkup'
import Markdown from './Markdown'
import type { ChatFile } from './useChatFiles'

type Table = { rows: string[][]; truncated: boolean }

function TablePreview({ file, text }: { file: ChatFile; text: string }) {
  const [table, set] = useState<Table>()
  const [error, fail] = useState('')
  useEffect(() => {
    let ignore = false
    api<Table>('chat/files/' + file.id + '?part=table')
      .then((value) => {
        if (!ignore) set(value)
      })
      .catch((e) => {
        if (!ignore) fail(err(e))
      })
    return () => {
      ignore = true
    }
  }, [file.id])
  if (error)
    return (
      <>
        <small role="alert">{error}</small>
        <pre className="attachment-text">{text}</pre>
      </>
    )
  if (!table) return <small role="status">正在排列表格…</small>
  return (
    <>
      <div className="answer-table file-table">
        <table aria-label={file.name}>
          <tbody>
            {table.rows.map((row, i) => (
              <tr key={i}>
                {row.map((cell, j) => (
                  <td key={j}>{cell}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {table.truncated && (
        <small>仅预览前 100 行、20 列，单元格最多 1,024 个字符。切换到原文可查看完整文字。</small>
      )}
    </>
  )
}

function format(file: ChatFile) {
  if (file.mime === 'text/csv' || file.mime === 'text/tab-separated-values') return 'table'
  if (file.chars > 100000) return
  if (file.mime === 'text/markdown') return 'markdown'
  return staticLanguage(file.name, file.chars)
}

export function previewName(file: ChatFile) {
  const type = format(file)
  if (!type) return
  return type === 'table' ? '表格' : type === 'markdown' ? '排版预览' : '静态预览'
}

export function DocumentPreview({ file, text }: { file: ChatFile; text: string }) {
  const type = format(file)
  if (type === 'table') return <TablePreview file={file} text={text} />
  if (type === 'html' || type === 'svg') return <CodeBlock code={text} language={type} />
  return (
    <div className="markdown-file">
      <Markdown
        components={{
          img: ({ alt }) => <span>〔{alt || '未加载外部图片'}〕</span>,
          a: ({ children }) => <span>{children}</span>,
          table: ({ children }) => (
            <div className="answer-table">
              <table>{children}</table>
            </div>
          ),
        }}
      >
        {text}
      </Markdown>
    </div>
  )
}
