import { parse, serialize, type DefaultTreeAdapterTypes as Tree } from 'parse5'

// Parse without creating DOM nodes. Even a discarded img, link or iframe must not make a request.
const tags = new Set(
  (
    'html head body style main header footer nav article section div span p br hr h1 h2 h3 h4 h5 h6 ' +
    'i b em strong s u del ins sub sup small mark time code pre blockquote abbr kbd samp var ' +
    'ul ol li dl dt dd table caption col colgroup thead tbody tfoot tr th td figure figcaption ' +
    'details summary progress meter a img button svg g rect path circle ellipse polyline polygon line text tspan ' +
    'defs linearGradient radialGradient stop'
  ).split(' '),
)
const attributes = new Set(
  (
    'class id lang dir style title alt role aria-label colspan rowspan scope align width height open value min max start ' +
    'viewBox preserveAspectRatio d points x y x1 y1 x2 y2 cx cy r rx ry fill stroke stroke-width opacity transform ' +
    'stroke-dasharray stroke-dashoffset stroke-linecap stroke-linejoin stroke-opacity fill-opacity fill-rule ' +
    'gradientUnits gradientTransform offset stop-color stop-opacity fx fy text-anchor font-size font-family font-weight'
  ).split(' '),
)
const unsafeStyle = /[<\\]|@(?:import|font-face)|(?:url|image-set|expression)\s*\(/i
const raster = /^data:image\/(?:png|jpeg|webp);base64,[a-z0-9+/]+={0,2}$/i

export function staticHtml(source: string, pictures: Map<number, string> = new Map()) {
  if (source.length > 100_000) throw Error('内容过长，请查看源码')
  const tree = parse(source)
  let removed = false
  let imageBudget = 12 * 1024 ** 2
  const clean = (parent: Tree.ParentNode, depth: number) => {
    if (depth > 64) throw Error('层级过深，请查看源码')
    parent.childNodes = parent.childNodes.filter((node) => {
      if ('value' in node) return true
      if (!('tagName' in node)) return false
      const tag = node.tagName
      if (!tags.has(tag)) {
        if (!['title', 'meta'].includes(tag) || node.attrs.some((a) => a.name === 'http-equiv'))
          removed = true
        return false
      }
      if (
        tag === 'style' &&
        node.childNodes.some((n) => !('value' in n) || unsafeStyle.test(n.value))
      ) {
        removed = true
        return false
      }
      if (tag === 'html' || tag === 'head') node.attrs = []
      node.attrs = node.attrs.filter((attr) => {
        if (tag === 'svg' && attr.name === 'xmlns' && attr.value === 'http://www.w3.org/2000/svg')
          return false
        if (
          !attr.namespace &&
          (attr.name === 'fill' || attr.name === 'stroke') &&
          /^url\(#[A-Za-z0-9_.:-]+\)$/.test(attr.value)
        )
          return true
        if (tag === 'img' && attr.name === 'src') {
          const match = /^attachment:([1-6])$/.exec(attr.value)
          if (match) attr.value = pictures.get(Number(match[1])) || ''
          if (attr.value.length <= imageBudget && raster.test(attr.value)) {
            imageBudget -= attr.value.length
            return true
          }
        }
        if (!attr.namespace && attributes.has(attr.name) && !unsafeStyle.test(attr.value))
          return true
        removed = true
        return false
      })
      if (tag === 'img' && !node.attrs.some((a) => a.name === 'src')) return false
      clean(node, depth + 1)
      return true
    })
  }
  clean(tree, 0)
  const policy =
    "default-src 'none'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'"
  const guard =
    '<meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="' +
    policy +
    '"><meta name="referrer" content="no-referrer"><style>body{font:15px/1.6 system-ui,sans-serif;color:#272e33;margin:18px;overflow-wrap:anywhere}*{box-sizing:border-box}img,svg{max-width:100%}body>svg:only-child{display:block;max-height:calc(100vh - 36px);margin:auto}table{border-collapse:collapse}th,td{padding:.4em .7em;border:1px solid #ddd}pre{white-space:pre-wrap}</style>'
  // The parser always supplies exactly one head, before any body content.
  const doc = '<!doctype html>' + serialize(tree).replace('<head>', () => '<head>' + guard)
  return { doc, removed }
}
