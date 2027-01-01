// --dodge masks.json: local exposure before the film. The decoded linear picture is multiplied by 2^(ev x mask) for each mask,
// so a masked area is developed as if it had been given more or less light: its grain stays the film's own, where a lift of the
// finished picture would enlarge it. The masks are filmlab's, in the uncropped picture after --trim (positions as fractions of it):
//   {"ev": 0.5, "matte": "m.pgm", "rect": [x0, y0, x1, y1]}      a matte (binary PGM, 8 bit) laid over that part, nothing outside it
//   {"ev": -0.3, "start": [x, y], "end": [x, y]}                 a gradient: full at start and beyond, gone at end
//   {"ev": -0.3, "center": [x, y], "rx": 0.4, "ry": 0.3, "angle": 0, "feather": 50}     an ellipse, radii as fractions of the long edge
// each with an optional "invert". The gradient and the ellipse are LightCraft's formulas (crates/pipeline/src/masks.rs), so the
// other adjustments of the same mask, which LightCraft makes afterwards, lie on the same area.
import Foundation
import SpektrafilmCore

struct DodgeMask: Decodable {
    var ev: Double, invert: Bool?
    var matte: String?, rect: [Double]?
    var start: [Double]?, end: [Double]?
    var center: [Double]?, rx: Double?, ry: Double?, angle: Double?, feather: Double?
}
private func smooth(_ e0: Double, _ e1: Double, _ x: Double) -> Double { let t = min(max((x - e0) / (e1 - e0), 0), 1); return t * t * (3 - 2 * t) }
private func pgm(_ path: String) -> (w: Int, h: Int, v: [UInt8]) {
    guard let d = FileManager.default.contents(atPath: path) else { die("--dodge: cannot read the matte \(path)") }
    var i = 0, fields = [String]()
    while fields.count < 4, i < d.count {                       // P5, width, height, 255, each followed by white space
        var s = ""
        while i < d.count, !" \n\r\t".utf8.contains(d[i]) { s.append(Character(UnicodeScalar(d[i]))); i += 1 }
        i += 1; if !s.isEmpty { fields.append(s) }
    }
    guard fields.count == 4, fields[0] == "P5", fields[3] == "255", let w = Int(fields[1]), let h = Int(fields[2]), w > 0, h > 0, d.count - i >= w * h else { die("--dodge: \(path) is not a binary 8-bit PGM") }
    return (w, h, [UInt8](d[i..<(i + w * h)]))
}
func dodged(_ b: ImageBuffer, _ file: String) -> ImageBuffer {
    guard let d = FileManager.default.contents(atPath: file), let masks = try? JSONDecoder().decode([DodgeMask].self, from: d) else { die("--dodge: \(file) is not a list of masks") }
    guard b.channels >= 3, !masks.isEmpty else { return b }
    let w = b.width, h = b.height, long = Double(max(w, h)), kx = Double(w) / long, ky = Double(h) / long
    var stops = [Float](repeating: 0, count: w * h)
    for m in masks {
        let inv = m.invert ?? false, ev = Float(m.ev)
        var alpha: (Double, Double) -> Double                   // of a position in fractions of the frame
        if let path = m.matte {
            let p = pgm(path), r = m.rect ?? [0, 0, 1, 1]
            guard r.count == 4, r[2] > r[0], r[3] > r[1] else { die("--dodge: rect needs x0, y0, x1, y1") }
            alpha = { x, y in
                let u = (x - r[0]) / (r[2] - r[0]) * Double(p.w) - 0.5, v = (y - r[1]) / (r[3] - r[1]) * Double(p.h) - 0.5
                guard u > -1, v > -1, u < Double(p.w), v < Double(p.h) else { return 0 }
                let x0 = Int(u.rounded(.down)), y0 = Int(v.rounded(.down)), fx = u - Double(x0), fy = v - Double(y0)
                func at(_ x: Int, _ y: Int) -> Double { x < 0 || y < 0 || x >= p.w || y >= p.h ? 0 : Double(p.v[y * p.w + x]) / 255 }
                return (at(x0, y0) * (1 - fx) + at(x0 + 1, y0) * fx) * (1 - fy) + (at(x0, y0 + 1) * (1 - fx) + at(x0 + 1, y0 + 1) * fx) * fy
            }
        } else if let s = m.start, let e = m.end, s.count == 2, e.count == 2 {
            let ax = s[0] * kx, ay = s[1] * ky, dx = e[0] * kx - ax, dy = e[1] * ky - ay, len2 = max(dx * dx + dy * dy, 1e-12)
            alpha = { x, y in 1 - smooth(0, 1, ((x * kx - ax) * dx + (y * ky - ay) * dy) / len2) }
        } else if let c = m.center, c.count == 2, let rx = m.rx, let ry = m.ry {
            let a = -(m.angle ?? 0) * .pi / 180, sn = sin(a), cs = cos(a), f = max(min((m.feather ?? 0) / 100, 1), 0.01), rx = max(rx, 1e-6), ry = max(ry, 1e-6)
            alpha = { x, y in
                let px = x * kx - c[0] * kx, py = y * ky - c[1] * ky, ex = (px * cs - py * sn) / rx, ey = (px * sn + py * cs) / ry
                return 1 - smooth(1 - f, 1, (ex * ex + ey * ey).squareRoot())
            }
        } else { die("--dodge: a mask needs a matte, start and end, or center, rx and ry") }
        stops.withUnsafeMutableBufferPointer { out in
            DispatchQueue.concurrentPerform(iterations: h) { y in
                let fy = (Double(y) + 0.5) / Double(h)
                for x in 0..<w { let a = alpha((Double(x) + 0.5) / Double(w), fy); out[y * w + x] += ev * Float(inv ? 1 - a : a) }
            }
        }
    }
    var data = b.data
    data.withUnsafeMutableBufferPointer { px in
        DispatchQueue.concurrentPerform(iterations: h) { y in
            for x in 0..<w { let s = stops[y * w + x]; if s != 0 { let g = powf(2, s), i = (y * w + x) * b.channels; px[i] *= g; px[i + 1] *= g; px[i + 2] *= g } }
        }
    }
    return ImageBuffer(width: w, height: h, channels: b.channels, data: data)
}
