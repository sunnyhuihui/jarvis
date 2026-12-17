import { Children, createContext, memo, useContext, useState, type ReactNode } from 'react'
import { ExternalLink, ImageIcon, ZoomIn } from 'lucide-react'
import type { Components } from 'react-markdown'
import Markdown from './Markdown'
import { answerMarkup } from './answerMarkup'
import { CodeBlock } from './CodeBlock'
import { DocumentPreview, previewName } from './DocumentPreview'
import { ImageAnswer, type FileView } from './ChatFiles'
import { isImage } from './useChatFiles'
import { Dialog, type Open } from './shared'
import type { Answer } from './useChat'

type Props = { answer: Answer; open: Open; preview: (view: FileView) => void }
const Context = createContext<Props | null>(null)

function CitationLink({ number }: { number: number }) {
  const { answer, open, preview } = useContext(Context)!
  const ref = answer.citations[number - 1]
  if (!ref || (answer.cited && !answer.cited.includes(number))) return <>[{number}]</>
  const file = answer.files?.find((item) => item.id === ref.id)
  return (
    <button
      type="button"
      title={ref.title}
      className="cite-link"
      aria-label={
        '引用 ' + number + ' · ' + ref.title + (ref.file_location ? ' · ' + ref.file_location : '')
      }
      onClick={() => (file ? preview({ file, citation: ref }) : open(ref.id, ref))}
    >
      {number}
    </button>
  )
}

function citations(children: ReactNode) {
  return Children.map(children, (child) =>
    typeof child === 'string'
      ? child.split(/(\[\d{1,2}\])/g).map((part, i) => {
          const citation = /^\[(\d+)\]$/.exec(part)
          return citation ? <CitationLink key={i} number={Number(citation[1])} /> : part
        })
      : child,
  )
}

function link(url: string) {
  try {
    const parsed = new URL(url)
    if (['https:', 'http:'].includes(parsed.protocol) && !parsed.username && !parsed.password)
      return parsed
  } catch {
    /* Relative paths and file URLs are not knowledge base resources. */
  }
}

function Picture({ src, alt }: { src: string; alt: string }) {
  const { answer, preview } = useContext(Context)!
  const [loaded, load] = useState(false)
  const [failed, fail] = useState(false)
  const [large, zoom] = useState(false)
  const match = /^attachment:([1-6])$/.exec(src)
  const file = match && answer.files?.[Number(match[1]) - 1]
  if (file && isImage(file))
    return <ImageAnswer file={file} caption={alt} preview={(f) => preview({ file: f })} />
  const remote = link(src)
  const data = /^data:image\/(?:png|jpeg|webp);base64,[a-z0-9+/]+={0,2}$/i.test(src)
  if (!data && !remote)
    return (
      <span className="image-placeholder">
        <ImageIcon size={15} />
        {alt || '图片未附带'}
      </span>
    )
  if (remote && (!loaded || failed)) {
    if (failed || remote.protocol !== 'https:')
      return (
        <a href={remote.href} target="_blank" rel="noopener noreferrer">
          {alt || '在浏览器中打开图片'} · {remote.hostname} <ExternalLink size={12} />
        </a>
      )
    return (
      <button
        className="image-placeholder"
        title={'将访问 ' + remote.href}
        onClick={() => load(true)}
      >
        <ImageIcon size={15} />
        {alt || '外部图片'} · 点击从 {remote.hostname} 加载
      </button>
    )
  }
  if (failed) return <span className="image-placeholder">无法显示图片</span>
  const image = (
    <img
      crossOrigin="anonymous"
      referrerPolicy="no-referrer"
      src={src}
      alt={alt}
      onError={() => fail(true)}
    />
  )
  return (
    <>
      <button className="answer-image" onClick={() => zoom(true)}>
        {image}
        <span>
          {alt || '图片'}
          <ZoomIn size={14} />
        </span>
      </button>
      {large && (
        <Dialog title={alt || '图片'} classes="image-view" close={() => zoom(false)}>
          {image}
        </Dialog>
      )}
    </>
  )
}

function Code({ language, code }: { language: string; code: string }) {
  return <CodeBlock code={code} language={language} files={useContext(Context)!.answer.files} />
}

const renderers: Components = {
  img: ({ src, alt }) => <Picture key={String(src)} src={String(src || '')} alt={alt || ''} />,
  a: ({ href, children, node }) => {
    // A picture owns its click. A surrounding link must not silently navigate as well.
    if (node?.children.some((child) => child.type === 'element' && child.tagName === 'img'))
      return <>{children}</>
    const url = link(href || '')
    return url ? (
      <a href={url.href} target="_blank" rel="noopener noreferrer" title={url.href}>
        {children}
        <ExternalLink size={11} />
      </a>
    ) : (
      <>{children}</>
    )
  },
  pre: ({ node, children }) => {
    const first = node?.children[0]
    if (first?.type !== 'element' || first.tagName !== 'code') return <pre>{children}</pre>
    const language = /language-([\w#+.-]+)/.exec(String(first.properties.className))?.[1] || ''
    const code = first.children
      .map((c) => (c.type === 'text' ? c.value : ''))
      .join('')
      .replace(/\n$/, '')
    return <Code language={language} code={code} />
  },
  table: ({ children }) => (
    <div className="answer-table">
      <table>{children}</table>
    </div>
  ),
  p: ({ children }) => <p>{citations(children)}</p>,
  li: ({ children }) => <li>{citations(children)}</li>,
  td: ({ children }) => <td>{citations(children)}</td>,
  th: ({ children }) => <th>{citations(children)}</th>,
  strong: ({ children }) => <strong>{citations(children)}</strong>,
  em: ({ children }) => <em>{citations(children)}</em>,
  h1: ({ children }) => <h2>{citations(children)}</h2>,
  h2: ({ children }) => <h2>{citations(children)}</h2>,
  h3: ({ children }) => <h3>{citations(children)}</h3>,
}

function FileComparison({ answer, preview }: Pick<Props, 'answer' | 'preview'>) {
  const files = answer.files || []
  if (files.length < 2) return null
  const cited = new Set(answer.cited?.map((i) => answer.citations[i - 1]?.id))
  const unused = answer.mode === 'model' ? files.filter((f) => !cited.has(f.id)) : []
  const rows = answer.comparison || []
  return (
    <>
      {unused.length > 0 && (
        <small className="file-coverage">
          模型引用了 {files.length - unused.length} / {files.length} 份附件。未引用{' '}
          {unused.map((f) => f.name).join('、')}。
        </small>
      )}
      {!!rows.length && (
        <details className="file-compare" open={answer.mode === 'extract'}>
          <summary>原文字段对照 · {rows.filter((r) => r.different).length} 项取值不同</summary>
          <div className="answer-table">
            <table>
              <thead>
                <tr>
                  <th>字段</th>
                  {files.map((f, i) => (
                    <th key={f.id} title={f.name}>
                      {i + 1} · {f.name}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.name}>
                    <td>
                      {row.name}
                      {row.different && <small>不同</small>}
                    </td>
                    {files.map((file) => {
                      const item = row.items.find(
                        (v) => answer.citations[v.ref - 1]?.id === file.id,
                      )
                      const citation = item && answer.citations[item.ref - 1]
                      return (
                        <td key={file.id}>
                          {item && citation ? (
                            <button
                              type="button"
                              onClick={() =>
                                preview({
                                  file,
                                  focusText: true,
                                  citation: {
                                    ...citation,
                                    excerpt: item.quote,
                                    offset: item.offset,
                                    file_location: item.location,
                                  },
                                })
                              }
                              title={item.location}
                            >
                              {item.value}
                              <span className="cite-link">{item.ref}</span>
                            </button>
                          ) : (
                            '—'
                          )}
                        </td>
                      )
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <small>本机按同名字段对照节选，点取值核对原文。“—” 表示节选中没有该字段。</small>
        </details>
      )}
    </>
  )
}

// Earlier turns stay immutable while the user types or another answer streams.
export const AnswerText = memo(function AnswerText(props: Props) {
  const { answer, preview } = props
  return (
    <Context.Provider value={props}>
      <FileComparison answer={answer} preview={preview} />
      {answer.mode === 'extract' ? (
        <div className="local-extract">
          {answer.citations.map((ref, i) => {
            const file = answer.files?.find((item) => item.id === ref.id)
            return (
              <div key={i}>
                <div className="extract-heading">
                  <CitationLink number={i + 1} />
                  {ref.title}
                  {ref.file_location && <small>{ref.file_location}</small>}
                </div>
                {file && isImage(file) && (!ref.file_number || ref.file_number === i + 1) && (
                  <ImageAnswer
                    file={file}
                    caption={file.name}
                    preview={(f) => preview({ file: f })}
                  />
                )}
                {file && previewName(file) && !ref.truncated ? (
                  <DocumentPreview file={file} text={ref.excerpt} />
                ) : (
                  <div className="extract-text">{ref.excerpt}</div>
                )}
                {file && ref.truncated && (
                  <button
                    type="button"
                    className="textbtn"
                    onClick={() => preview({ file, citation: ref })}
                  >
                    查看完整提取文字
                  </button>
                )}
              </div>
            )
          })}
        </div>
      ) : (
        <Markdown
          components={renderers}
          urlTransform={(url, key) => (key === 'src' ? url : link(url)?.href || '')}
        >
          {answerMarkup(answer.answer)}
        </Markdown>
      )}
    </Context.Provider>
  )
})
