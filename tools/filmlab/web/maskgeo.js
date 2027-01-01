// Where a hand-placed mask is: the geometry of a linear or radial recipe, with no page in it (the selftest runs it in node).
// Recipes live in the uncropped, unstraightened photo as fractions of its width and height; ar is that photo's width / height.
// A radial's radii are fractions of the long edge and its angle turns it clockwise on screen, as LightCraft reads them (lab/engine.py mask).

const zoom = (t, ar) => Math.cos(Math.abs(t)) + Math.sin(Math.abs(t)) * Math.max(ar, 1 / ar)      // straightening keeps the largest frame of the same shape
// a point of the picture as shown (fractions of the crop) -> of the photo
export function toPhoto(q, crop, angle, ar) {
  const c = crop || [0, 0, 1, 1], X = c[0] + q[0] * c[2], Y = c[1] + q[1] * c[3]
  if (!angle) return [X, Y]
  const t = -angle * Math.PI / 180, z = zoom(t, ar), qx = (X - .5) * ar / z, qy = (Y - .5) / z
  return [(qx * Math.cos(t) + qy * Math.sin(t)) / ar + .5, -qx * Math.sin(t) + qy * Math.cos(t) + .5]
}
// and back: a point of the photo -> of the picture as shown (the same turn as turned() in lab/masks.py)
export function toShown(p, crop, angle, ar) {
  const c = crop || [0, 0, 1, 1]; let X = p[0], Y = p[1]
  if (angle) { const t = -angle * Math.PI / 180, z = zoom(t, ar), px = (p[0] - .5) * ar, py = p[1] - .5
    X = (px * Math.cos(t) - py * Math.sin(t)) * z / ar + .5; Y = (px * Math.sin(t) + py * Math.cos(t)) * z + .5 }
  return [(X - c[0]) / c[2], (Y - c[1]) / c[3]]
}
const axes = (m, ar) => { const A = (m.angle || 0) * Math.PI / 180, L = Math.max(ar, 1); return { L, ux: [Math.cos(A), Math.sin(A)], uy: [-Math.sin(A), Math.cos(A)] } }
// the points a mask is held by, in the photo: a gradient's two ends; an ellipse's centre and the ends of its two radii
export function grips(m, ar) {
  if (m.kind === 'linear') return { start: m.start, end: m.end }
  const { L, ux, uy } = axes(m, ar), at = (r, u) => [m.center[0] + r * L * u[0] / ar, m.center[1] + r * L * u[1]]
  return { center: m.center, rx: at(m.rx, ux), ry: at(m.ry, uy) }
}
// the outline of an ellipse as points of the photo
export function outline(m, ar, n = 64) {
  const { L, ux, uy } = axes(m, ar)
  return Array.from({ length: n }, (_, k) => { const a = k / n * 2 * Math.PI, x = m.rx * Math.cos(a), y = m.ry * Math.sin(a); return [m.center[0] + L * (x * ux[0] + y * uy[0]) / ar, m.center[1] + L * (x * ux[1] + y * uy[1])] })
}
// the recipe after grip g was dragged to p (a point of the photo): the keys that change. A radius follows its own axis; the angle stays.
export function moved(m, g, p, ar) {
  const r = v => +Math.min(Math.max(v, -1), 2).toFixed(4)
  if (g === 'start' || g === 'end' || g === 'center') return { [g]: [r(p[0]), r(p[1])] }
  const { L, ux, uy } = axes(m, ar), d = [(p[0] - m.center[0]) * ar / L, (p[1] - m.center[1]) / L], u = g === 'rx' ? ux : uy
  return { [g]: +Math.min(Math.max(Math.abs(d[0] * u[0] + d[1] * u[1]), .005), 3).toFixed(4) }
}
