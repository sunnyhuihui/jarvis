import { test } from 'node:test'
import { strict as assert } from 'node:assert'
import { staticHtml } from '../src/staticHtml.ts'
import { answerMarkup, excerptStart, staticLanguage } from '../src/answerMarkup.ts'

test('only previews supported source documents within the size limit', () => {
  assert.equal(staticLanguage('标志.SVG', 100_000), 'svg')
  assert.equal(staticLanguage('报告.htm', 450), 'html')
  assert.equal(staticLanguage('图.svg.txt', 16), undefined)
  assert.equal(staticLanguage('报告.html', 100_001), undefined)
})

test('selects the cited occurrence after emoji and supplementary Han characters', () => {
  const text = '集合🌙𠮷集合时间'
  assert.equal(excerptStart(text, 0), 0)
  assert.equal(excerptStart(text, 4), 6)
  assert.equal(text.slice(excerptStart(text, 4)), '集合时间')
})

test('wraps standalone HTML fragments without hiding surrounding citations', () => {
  const block = '<style>p{font-weight:500}</style>\n<h1>标题</h1><p>摘要</p>'
  const text = '见 [1]\n  ' + block + '\n\n依据 [2]'
  const rendered = answerMarkup(text)
  assert.ok(rendered.includes('~~~html\n' + block + '\n~~~'))
  assert.match(rendered, /^见 \[1\]/)
  assert.ok(rendered.endsWith('依据 [2]'))
  assert.equal(answerMarkup(rendered), rendered)
  const fenced = '\x60\x60\x60html\n<div>内容</div>\n\x60\x60\x60'
  assert.equal(answerMarkup(fenced), fenced)
  assert.equal(answerMarkup('保留行内 <code>样式</code>'), '保留行内 <code>样式</code>')
  assert.match(answerMarkup('<img src="attachment:2">'), /~~~html/)
})

test('preserves tables, inline styles, and static SVG with a restrictive policy first', () => {
  const { doc } = staticHtml(
    '<style>td{color:blue}</style><table><tr><td>时间</td></tr></table>' +
      '<svg viewBox="0 0 80 80"><circle cx="30" cy="30" r="20" fill="orange"/></svg>',
  )
  assert.ok(doc.indexOf('Content-Security-Policy') < doc.indexOf('td{color'))
  assert.match(doc, /default-src 'none'/)
  assert.match(doc, /form-action 'none'/)
  assert.match(doc, /<td>时间<\/td>/)
  assert.match(doc, /viewBox="0 0 80 80"/)
  assert.match(doc, /<circle/)
})

test('supports SVG paint from local gradients without opening external references', () => {
  const { doc, removed } = staticHtml(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 200"><defs>' +
      '<linearGradient id="tone"><stop offset="40%" stop-color="#f18b3e"/></linearGradient>' +
      '</defs><path d="M2 4" fill="url(#tone)" stroke="url(https://outside.invalid/paint)"/>' +
      '<image href="//outside.invalid/a"/><foreignObject><p>embedded</p></foreignObject>' +
      '<script>alert(1)</script><use href="#loop"/></svg>',
  )
  assert.ok(removed)
  assert.match(doc, /<linearGradient id="tone">/)
  assert.match(doc, /stop-color="#f18b3e"/)
  assert.match(doc, /fill="url\(#tone\)"/)
  assert.doesNotMatch(doc, /outside\.invalid|<use|foreignObject|embedded|<script|href=|stroke=/)
})

test('never exports navigation, remote requests, actions or active document content', () => {
  const { doc, removed } = staticHtml(
    '<html lang="zh"><head>' +
      '<meta http-equiv="refresh" content="0;url=https://outside.invalid/nav"/>' +
      '<base href="https://outside.invalid"><style>@import "https://outside.invalid";</style>' +
      '</head><body onload="run()">' +
      '<div onclick="run()" style="background:url(https://outside.invalid)">可见</div>' +
      '<a href="javascript:run()">link</a><img src="//outside.invalid" onerror="run()">' +
      '<form action="/api/x"><input type="submit"></form><iframe srcdoc="run()"></iframe>' +
      '<script>run()</script><svg><image href="https://outside.invalid"/><animate/></svg>' +
      '<object data="/api/y"></object><embed src="/api/y"><button formaction="/api/y">test</button>',
  )
  assert.equal(removed, true)
  assert.match(doc, /可见/)
  assert.doesNotMatch(
    doc,
    /outside\.invalid|<form|href=|<script|src=|run\(\)|<iframe|\/api\/|<animate|onload=/i,
  )
})

test('only accepts raster data and numbered images attached to this turn', () => {
  const image = 'data:image/jpeg;base64,YWJj'
  const { doc } = staticHtml(
    '<img src="attachment:2" srcset="https://outside.invalid/x"><img src="attachment:1">' +
      '<img src="file:///x"><img src="data:image/svg+xml;base64,AAAA"><img src="/api/workspace">',
    new Map([[2, image]]),
  )
  assert.equal(doc.match(/<img/g)?.length, 1)
  assert.ok(doc.includes(image))
  assert.doesNotMatch(doc, /srcset|file:|svg\+xml|\/api\/|attachment:/)
})

test('limits nested documents and repeated expansion of a local image', () => {
  assert.throws(() => staticHtml('<div>'.repeat(80)), /层级/)
  assert.throws(() => staticHtml('a'.repeat(100001)), /过长/)
  const image = 'data:image/jpeg;base64,' + 'a'.repeat(300000)
  const { doc, removed } = staticHtml('<img src="attachment:1">'.repeat(500), new Map([[1, image]]))
  assert.ok(doc.length < 14 * 1024 ** 2)
  assert.ok(removed)
})
