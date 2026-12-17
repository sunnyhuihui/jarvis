// Keep the same static preview available in the chat and the library reader.
export function staticLanguage(name: string, length: number) {
  if (length > 100_000) return
  if (/\.svg$/i.test(name)) return 'svg'
  if (/\.html?$/i.test(name)) return 'html'
}

// Python reports Unicode code points. Browser strings index UTF-16 units.
export function excerptStart(text: string, offset: number) {
  let start = 0
  for (const character of text) {
    if (offset === 0) break
    start += character.length
    offset -= 1
  }
  return start
}

// Models sometimes return a document or a group of HTML elements without a code fence.
// Fence the fragment so that only the sandboxed code viewer can render it.
const start =
  /^ {0,3}<(?:!doctype\s+html|html|head|body|style|header|section|main|div|article|table|svg|h[1-6]|figure|p|ul|ol|blockquote|img)\b/im
const end =
  /<\/(?:html|head|body|style|header|footer|section|main|div|article|table|svg|h[1-6]|figure|p|ul|ol|blockquote)\s*>|<img\b[^>]*>/gi

export function answerMarkup(text: string) {
  if (/^ {0,3}(?:\x60{3}|~{3})/m.test(text)) return text
  const first = start.exec(text)
  if (!first) return text
  let last = first.index
  for (const match of text.matchAll(end)) last = match.index + match[0].length
  if (last <= first.index) return text
  const fragment = text.slice(first.index, last).trimStart()
  const fence = '~'.repeat(
    Math.max(3, ...(fragment.match(/~+/g) || []).map((run) => run.length + 1)),
  )
  return (
    text.slice(0, first.index) +
    '\n\n' +
    fence +
    'html\n' +
    fragment +
    '\n' +
    fence +
    '\n\n' +
    text.slice(last)
  )
}
