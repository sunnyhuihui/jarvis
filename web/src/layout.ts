import { cats, type Edge, type Note, type Cat } from './shared'

function seed(s: string) {
  let h = 378001
  for (const k of s) h = Math.imul(h ^ k.charCodeAt(0), 0x5bd1e995)
  return (h >>> 0) / 4294967296
}
export type Point = {
  n: Note
  x: number
  y: number
  r: number
  degree: number
  hub: boolean
  primary: boolean
}
const places: Record<number, number[][]> = {
  1: [[0.5, 0.5]],
  2: [
    [0.312, 0.42],
    [0.705, 0.56],
  ],
  3: [
    [0.29, 0.47],
    [0.695, 0.276],
    [0.68, 0.752],
  ],
  4: [
    [0.248, 0.333],
    [0.665, 0.265],
    [0.415, 0.73],
    [0.8, 0.69],
  ],
  5: [
    [0.258, 0.318],
    [0.718, 0.275],
    [0.448, 0.665],
    [0.813, 0.74],
    [0.148, 0.785],
  ],
}
// A stable, category-centred force layout. Only actual notes become vertices.
export function layout(notes: Note[], edges: Edge[], w: number, h: number, center?: string) {
  const deg = new Map<string, number>()
  for (const e of edges) for (const id of [e.source, e.target]) deg.set(id, (deg.get(id) || 0) + e.weight)
  const degree = (n: Note) => deg.get(n.id) || 0
  const groups = cats
    .map((c) => ({
      cat: c,
      items: notes
        .filter((n) => n.category === c)
        .sort((a, b) => degree(b) - degree(a) || a.title.localeCompare(b.title, 'zh')),
    }))
    .filter((g) => g.items.length)
  if (groups.some((g) => g.items.length < notes.length * 0.07))
    groups.sort((a, b) => b.items.length - a.items.length)
  const crowded = notes.length > 200
  const unit = Math.min(1.15, Math.max(0.52, Math.sqrt((w * h) / (Math.max(42, notes.length) * 9750))))
  const points: Point[] = []
  const centers = new Map<Cat, { x: number; y: number }>()
  groups.forEach(({ cat, items }, k) => {
    const xy = places[groups.length][k],
      cx = xy[0] * w,
      cy = xy[1] * h
    centers.set(cat, { x: cx, y: cy })
    items.forEach((n, i) => {
      const hub = i === 0 && (items.length > 2 || notes.length <= 4)
      const primary = i > 0 && i < 4 && degree(n) > 2
      const a = i * 2.39996 + k * 1.77 + seed(n.title) * 0.46
      const spread = (0.88 + 0.28 * seed('p' + n.title)) * Math.sqrt(i / (notes.length + 7))
      const r = hub
        ? 24
        : primary
          ? 11 + seed(n.title) * 3
          : Math.min(10, 4 + Math.sqrt(degree(n)) * 1.63 + 2.6 * seed(n.title))
      points.push({
        n,
        hub,
        primary,
        r: r * unit,
        x: cx + Math.cos(a) * w * 0.49 * spread,
        y: cy + Math.sin(a) * h * 0.57 * spread,
        degree: degree(n),
      })
    })
  })
  const index = new Map(points.map((p) => [p.n.id, p]))
  const lines = edges
    .map((edge) => ({ a: index.get(edge.source)!, b: index.get(edge.target)!, edge }))
    .filter((l) => l.a && l.b)
  if (center) {
    const others = points.filter((p) => p.n.id !== center).sort((a, b) => b.degree - a.degree)
    const origin = index.get(center)!
    origin.x = w / 2
    origin.y = h / 2
    origin.hub = true
    origin.r = Math.min(29, w * 0.068)
    others.forEach((p, i) => {
      const spokeCount = others.length > 15 ? Math.ceil(others.length / 2) : others.length
      const first = i < spokeCount
      const angle = (((i % spokeCount) + (first ? 0 : 0.5)) * Math.PI * 2) / spokeCount - 0.5 * Math.PI
      const radius = others.length > 15 && first ? 0.225 : 0.402
      p.hub = false
      p.primary = true
      p.r = unit * (9 + Math.min(5, p.degree * 0.55))
      p.x = w / 2 + Math.cos(angle) * radius * w
      p.y = h / 2 + Math.sin(angle) * radius * h
    })
    return { points: [origin, ...others], lines }
  }
  const gap = Math.min(102, Math.sqrt((w * h) / Math.max(notes.length, 1)) * 0.93)
  for (let t = 0; t < (crowded ? 24 : 88); t++) {
    const step = 1 - t / (crowded ? 26 : 90)
    for (const p of points) {
      const c = centers.get(p.n.category)!
      const pull = p.hub ? 0.28 : p.primary ? 0.039 : 0.015
      p.x += (c.x - p.x) * pull * step
      p.y += (c.y - p.y) * pull * step
    }
    for (const { a, b, edge } of lines) {
      const dx = a.x - b.x,
        dy = a.y - b.y
      const d = Math.hypot(dx, dy) || 1
      const same = a.n.category === b.n.category
      const F = (step * (same ? 0.02 : 0.0025) * edge.weight * (d - gap * (same ? 1.3 : 2.8))) / d
      a.x -= dx * F
      a.y -= dy * F
      b.x += dx * F
      b.y += dy * F
    }
    for (let i = 0; i < points.length; i++) {
      const a = points[i]
      for (let j = i + 1; j < points.length; j++) {
        const b = points[j],
          dx = a.x - b.x,
          dy = (a.y - b.y) * 1.22
        if (Math.abs(dx) > gap * 2.3 || Math.abs(dy) > gap * 2.3) continue
        const d = Math.sqrt(dx * dx + dy * dy) || 0.01
        const min = gap * 0.73 + (a.r + b.r) * 0.82
        const f = step * ((Math.max(0, min - d) * 0.26) / d + (0.009 * gap * gap) / (d * d))
        a.x += dx * f
        a.y += dy * f * 0.8
        b.x -= dx * f
        b.y -= dy * f * 0.8
      }
      a.x = Math.max(24, Math.min(w - 24, a.x))
      a.y = Math.max(19, Math.min(h - 27, a.y))
    }
  }
  // Reserve room below hub icons, in particular on narrow screens.
  for (const a of points.filter((p) => p.hub)) {
    for (const b of points) {
      if (b.hub || Math.abs(b.x - a.x) > Math.min(106, 8 * a.n.title.length) + b.r) continue
      const bottom = a.y + a.r
      if (b.y + b.r > bottom + 5 && b.y - b.r < bottom + 31) b.y = Math.min(h - 8, bottom + 33 + b.r)
    }
  }
  points.sort((a, b) => Number(b.hub) - Number(a.hub) || b.degree - a.degree)
  return { points, lines }
}

// Cull intersecting labels first, then reveal more as the user zooms in.
export function labels(points: Point[], scale: number, w: number) {
  const boxes = points.map((p) => [p.x - p.r - 3, p.y - p.r - 3, p.x + p.r + 3, p.y + p.r + 3])
  const visible = new Map<string, string>()
  for (const p of points) {
    const limit = p.hub ? (w < 550 ? 7 : 14) : p.primary ? 11 : 9
    const title =
      Array.from(p.n.title).length <= limit
        ? p.n.title
        : Array.from(p.n.title).slice(0, limit).join('') + '…'
    const width =
      (Array.from(title).reduce((s, c) => s + (c.charCodeAt(0) < 256 ? 0.6 : 1), 0) * (p.hub ? 15 : 12)) /
      scale
    const x = p.x,
      y = p.y + p.r + 6 / scale
    const l = x - width / 2 - 4,
      r = x + width / 2 + 4,
      b = y + 17 / scale
    if (
      !p.hub &&
      (l < -19 || r > w + 19 || boxes.some(([x1, y1, x2, y2]) => x2 > l && y2 > y && x1 < r && y1 < b))
    )
      continue
    visible.set(p.n.id, title)
    boxes.push([l, y, r, b])
  }
  return visible
}
