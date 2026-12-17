import { useMemo, useRef, useState, useEffect, type PointerEvent } from 'react'
import {
  Check,
  ChevronDown,
  Expand,
  FileText,
  Focus,
  Image as Photo,
  Maximize2,
  Minus,
  Plus,
  SlidersHorizontal,
  Shrink,
} from 'lucide-react'
import { categories, cats, Dot, type Cat, type Note, type Edge, type Open } from './shared'
import { layout, labels } from './layout'
import { sourcePhoto } from './Thumbnail'

type Props = {
  center?: string
  reset: () => void
  notes: Note[]
  edges: Edge[]
  open: Open
  full: boolean
  expand: () => void
}
const modes = ['全部关系', '笔记链接', '智能关联', '资料关联']
const origin = { x: 0, y: 0, k: 1 }
export default function Graph({ center, reset, notes, edges, open, full, expand }: Props) {
  const frame = useRef<HTMLDivElement>(null)
  const [size, resize] = useState({ w: 1000, h: 760 })
  const [category, choose] = useState<Cat>()
  const [menu, toggle] = useState('')
  const [mode, filter] = useState(0)
  const [hot, hover] = useState('')
  const [view, move] = useState(origin)
  const [display, show] = useState({ title: true, isolated: true })
  const drag = useRef<{ px: number; py: number; didMove: boolean }>({
    px: 0,
    py: 0,
    didMove: false,
  })
  const { w, h } = size,
    compact = w < 640
  const mx = compact ? 20 : 52,
    my = compact ? 77 : 82
  const width = Math.max(250, w - mx * 2),
    height = Math.max(250, h - my - (compact ? 166 : 145))
  const { points, lines } = useMemo(() => {
    const local = new Set([center])
    if (center)
      for (const e of edges)
        if (e.source === center || e.target === center) {
          local.add(e.source)
          local.add(e.target)
        }
    const nodes = notes.filter((n) =>
      center ? local.has(n.id) : !category || category === n.category || n.type === 'source',
    )
    if (center) nodes.sort((a, b) => Number(b.id === center) - Number(a.id === center))
    const ids = new Set(nodes.map((n) => n.id)),
      linked = new Set<string>()
    const filtered = edges.filter((e) => {
      if (!ids.has(e.source) || !ids.has(e.target)) return false
      if (mode === 1) return e.kind === 'link'
      if (mode === 2) return e.kind === 'similar' || e.kind === 'tag'
      return !mode || e.kind === 'material'
    })
    filtered.forEach((e) => {
      linked.add(e.source)
      linked.add(e.target)
    })
    return layout(
      nodes
        .filter(
          (n) =>
            n.id === center ||
            linked.has(n.id) ||
            (display.isolated && !center && mode !== 3 && n.type !== 'source'),
        )
        .slice(0, 550),
      filtered,
      width,
      height,
      center,
    )
  }, [notes, edges, mode, display.isolated, category, width, height, center])
  const adjacent = useMemo(
    () =>
      new Set([
        hot,
        ...lines.flatMap(({ a, b }) =>
          a.n.id === hot ? [b.n.id] : b.n.id === hot ? [a.n.id] : [],
        ),
      ]),
    [hot, lines],
  )
  const scale = Math.pow(view.k, 0.82) * (compact ? 1.06 : 1)
  const titles = useMemo(() => labels(points, scale, width), [points, scale, width])
  useEffect(() => {
    const el = frame.current!
    const ro = new ResizeObserver(() => resize({ w: el.clientWidth, h: el.clientHeight }))
    ro.observe(el)
    function wheel(e: WheelEvent) {
      e.preventDefault()
      const rect = el.getBoundingClientRect()
      zoom(
        Math.exp(-Math.sign(e.deltaY) * Math.min(Math.abs(e.deltaY) * 0.005, 0.19)),
        e.clientX - rect.left - rect.width / 2,
        e.clientY - rect.top - rect.height / 2,
      )
    }
    el.addEventListener('wheel', wheel, { passive: false })
    return () => {
      ro.disconnect()
      el.removeEventListener('wheel', wheel)
    }
  }, [])
  useEffect(() => {
    move(origin)
    hover('')
  }, [category, mode, w, h])
  function zoom(f: number, x = 0, y = 0) {
    move((v) => {
      const k = Math.min(4, Math.max(0.4, v.k * f))
      return { x: x - ((x - v.x) * k) / v.k, y: y - ((y - v.y) * k) / v.k, k }
    })
  }
  function pointer(e: PointerEvent<SVGSVGElement>) {
    if (!e.currentTarget.hasPointerCapture(e.pointerId)) return
    const dx = e.clientX - drag.current.px,
      dy = e.clientY - drag.current.py
    if (!drag.current.didMove && Math.hypot(dx, dy) < 4) return
    drag.current = { px: e.clientX, py: e.clientY, didMove: true }
    move((v) => ({ ...v, x: v.x + dx, y: v.y + dy }))
  }
  const selected = points.find((p) => p.n.id === hot)
  return (
    <div className="graph" ref={frame}>
      <svg
        className="network"
        height="100%"
        width="100%"
        aria-label="笔记关系图"
        onPointerDown={(e) => {
          toggle('')
          drag.current = { px: e.clientX, py: e.clientY, didMove: false }
          e.currentTarget.setPointerCapture(e.pointerId)
          const id = (e.target as Element).closest('[data-note]')?.getAttribute('data-note')
          hover(id || '')
        }}
        onPointerUp={(e) => {
          if (!drag.current.didMove && hot && e.button === 0) open(hot)
          hover('')
        }}
        onPointerMove={pointer}
        onPointerLeave={() => hover('')}
      >
        <defs>
          {cats.map((c) => (
            <radialGradient key={c} id={c} cx="35%" cy="24%" r="82%">
              <stop offset="0" stopColor={categories[c].color} stopOpacity=".73" />
              <stop offset="1" stopColor={categories[c].color} />
            </radialGradient>
          ))}
        </defs>
        <g
          transform={`translate(${w / 2 + view.x} ${h / 2 + view.y}) scale(${view.k}) translate(${mx - w / 2} ${my - h / 2})`}
        >
          {lines.map(({ a, b, edge }, i) => {
            const lit = hot && (a.n.id === hot || b.n.id === hot)
            const same = a.n.category === b.n.category
            const dx = b.x - a.x,
              dy = b.y - a.y,
              t = ((i % 5) - 2) * 0.027
            return (
              <path
                key={i}
                d={`M${a.x},${a.y} Q${(a.x + b.x) / 2 + dy * t},${(a.y + b.y) / 2 - dx * t} ${b.x},${b.y}`}
                fill="none"
                stroke={
                  edge.kind === 'material'
                    ? '#188c89'
                    : lit || same
                      ? categories[a.n.category].color
                      : '#939ba7'
                }
                strokeWidth={lit ? 1.9 : edge.kind === 'link' ? 1.18 : 1}
                opacity={hot ? (lit ? 0.85 : 0.09) : same ? 0.36 : 0.33}
                strokeDasharray={
                  edge.kind === 'material' ? '8 3 2 3' : edge.kind !== 'link' ? '4 4' : undefined
                }
                vectorEffect="non-scaling-stroke"
              />
            )
          })}
          {points
            .slice()
            .reverse()
            .map(({ n, x, y, r, hub, primary }) => {
              const material = n.type === 'source'
              const { color, icon: Icon } = material
                ? { color: '#188c89', icon: sourcePhoto(n) ? Photo : FileText }
                : categories[n.category]
              const selected = n.id === hot
              const title = selected ? n.title : titles.get(n.id)
              return (
                <g
                  key={n.id}
                  className="vertex"
                  role="button"
                  aria-label={n.title}
                  tabIndex={0}
                  data-note={n.id}
                  transform={`translate(${x} ${y})`}
                  opacity={!hot || adjacent.has(n.id) ? 1 : 0.26}
                  onPointerEnter={(e) => {
                    if (!e.buttons) hover(n.id)
                  }}
                  onPointerLeave={(e) => {
                    if (!e.buttons) hover('')
                  }}
                  onFocus={() => hover(n.id)}
                  onBlur={() => hover('')}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') open(n.id)
                  }}
                >
                  <circle r={Math.max(13, r + 5)} fill="transparent" />
                  {(hub || primary || selected) && (
                    <circle
                      r={r + (hub ? 8 : 4)}
                      fill={color}
                      fillOpacity={selected ? 0.22 : 0.115}
                      stroke={color}
                      strokeOpacity={selected ? 0.76 : hub ? 0.38 : 0.15}
                    />
                  )}
                  <circle
                    className={hub ? 'hub' : ''}
                    r={r}
                    fill={hub && !material ? 'url(#' + n.category + ')' : color}
                    stroke="white"
                    strokeWidth={hub ? 2.8 : 1.6}
                    style={{ color }}
                  />
                  {(hub || material) && (
                    <Icon
                      x={-r * 0.51}
                      y={-r * 0.51}
                      size={r * 1.02}
                      color="white"
                      strokeWidth={2}
                    />
                  )}
                  {((display.title && title) || selected) && (
                    <text
                      textAnchor="middle"
                      y={r + (hub ? 26 : 19) / scale}
                      fontSize={(hub ? 15.4 : primary ? 13.3 : 12.2) / scale}
                      fontWeight={hub ? 650 : primary ? 600 : 450}
                      strokeWidth={4.8 / scale}
                      fill={selected ? color : hub ? '#232529' : '#474a51'}
                    >
                      {selected ? titles.get(n.id) || n.title.slice(0, 10) : title}
                    </text>
                  )}
                </g>
              )
            })}
        </g>
      </svg>
      <div className="gra-controls">
        {center ? (
          <button className="raised" onClick={reset}>
            ← 全局图谱
          </button>
        ) : (
          <div className="pop-anchor">
            <button className="raised" onClick={() => toggle(menu === 'cat' ? '' : 'cat')}>
              {category ? (
                <>
                  <Dot id={category} />
                  {categories[category].label}
                </>
              ) : (
                '全部分类'
              )}
              <ChevronDown size={15} />
            </button>
            {menu === 'cat' && (
              <div className="popup">
                {[undefined, ...cats].map((c) => (
                  <button
                    key={c || 'all'}
                    onClick={() => {
                      choose(c)
                      toggle('')
                    }}
                  >
                    {c ? (
                      <>
                        <Dot id={c} />
                        {categories[c].label}
                      </>
                    ) : (
                      '全部分类'
                    )}
                    {category === c && <Check />}
                  </button>
                ))}
              </div>
            )}
          </div>
        )}
        <div className="pop-anchor">
          <button
            title="图谱设置"
            className={'raised icon ' + (menu === 'opt' || mode ? 'chosen' : '')}
            onClick={() => toggle(menu === 'opt' ? '' : 'opt')}
          >
            <SlidersHorizontal />
          </button>
          {menu === 'opt' && (
            <div className="popup options">
              {modes.map((m, i) => (
                <button
                  key={m}
                  onClick={() => {
                    filter(i)
                    toggle('')
                  }}
                >
                  <i className={'sample s' + i} />
                  {m}
                  {i === mode && <Check />}
                </button>
              ))}
              <hr />
              {(['title', 'isolated'] as const)
                .filter((k) => (!center && mode !== 3) || k === 'title')
                .map((k, i) => (
                  <button key={k} onClick={() => show({ ...display, [k]: !display[k] })}>
                    {['显示名称', '显示孤立笔记'][i]}
                    {display[k] && <Check />}
                  </button>
                ))}
            </div>
          )}
        </div>
        <button
          title={full ? '退出专注' : '专注模式'}
          className="icon raised push"
          onClick={expand}
        >
          {full ? <Shrink /> : <Maximize2 />}
        </button>
      </div>
      {selected && (
        <div className="hover-card">
          {selected.n.title} <span>{adjacent.size - 1} 条关联</span>
        </div>
      )}
      {!points.length && (
        <div className="center empty">
          {mode === 3 ? '暂无关联，打开一篇笔记即可关联资料' : '当前筛选下没有笔记'}
          <button
            className="btn"
            onClick={() => {
              choose(undefined)
              filter(0)
              show({ title: true, isolated: true })
            }}
          >
            重置筛选
          </button>
        </div>
      )}
      {points.length === 550 && notes.length > 550 && (
        <small className="limit">最多展示最新 550 个节点</small>
      )}
      <div className="zoom raised">
        <button title="缩小" className="icon" onClick={() => zoom(0.8)}>
          <Minus />
        </button>
        <button title="重置缩放" onClick={() => move(origin)}>
          {Math.round(view.k * 100)}%
        </button>
        <button title="放大" className="icon" onClick={() => zoom(1.25)}>
          <Plus />
        </button>
        <i />
        <button title="适应窗口" className="icon" onClick={() => move(origin)}>
          {view.k === 1 ? <Expand /> : <Focus />}
        </button>
      </div>
    </div>
  )
}
