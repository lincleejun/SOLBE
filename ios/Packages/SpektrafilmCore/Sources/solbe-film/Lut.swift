// --lut: a camera maker's Film Simulation LUT in place of a film. Fujifilm's F-Log2 3D LUTs (.cube) expect F-Log2 in
// F-Gamut and give a finished BT.709 picture, so the decoded scene light goes Display P3 -> F-Gamut -> F-Log2 -> LUT.
// Checked against tools/filmlab/fujilut.py (colour-science) by `filmlab selftest`; the exposure that makes the result
// match the camera's own JPEG is the caller's (filmlab gives +1 EV, measured on X-T5 RAFs).
import Foundation
import SpektrafilmCore

struct CubeLUT {
    let size: Int
    let data: [Float]      // size³ × 3, red changing fastest, as in the file

    init(path: String) {
        guard let text = try? String(contentsOfFile: path, encoding: .utf8) else { die("cannot read the LUT \(path)") }
        var n = 0; var d = [Float]()
        for line in text.split(whereSeparator: \.isNewline) {
            let l = line.trimmingCharacters(in: .whitespaces)
            if l.isEmpty || l.hasPrefix("#") { continue }
            if l.hasPrefix("LUT_3D_SIZE") { n = Int(l.dropFirst(11).trimmingCharacters(in: .whitespaces)) ?? 0; d.reserveCapacity(n * n * n * 3); continue }
            if l.hasPrefix("DOMAIN_") {       // only the default 0...1 domain is handled; anything else would be applied wrongly without a word
                guard l.split(separator: " ").dropFirst().compactMap({ Float($0) }) == (l.hasPrefix("DOMAIN_MIN") ? [0, 0, 0] : [1, 1, 1]) else { die("\(path): only LUTs with the domain 0...1 are supported") }
                continue
            }
            if l.first!.isLetter { continue }     // TITLE and other keywords
            let v = l.split(separator: " ").compactMap { Float($0) }
            guard v.count == 3 else { die("\(path): bad line '\(l)'") }
            d.append(contentsOf: v)
        }
        guard n >= 2, d.count == n * n * n * 3 else { die("\(path): not a 3D .cube LUT (size \(n), \(d.count / 3) entries)") }
        size = n; data = d
    }

    /// tetrahedral interpolation; r, g, b in 0...1
    @inline(__always) func apply(_ r: Float, _ g: Float, _ b: Float) -> (Float, Float, Float) {
        let m = Float(size - 1)
        let x = min(max(r, 0), 1) * m, y = min(max(g, 0), 1) * m, z = min(max(b, 0), 1) * m
        let i = min(Int(x), size - 2), j = min(Int(y), size - 2), k = min(Int(z), size - 2)
        let fx = x - Float(i), fy = y - Float(j), fz = z - Float(k)
        // the two corners every tetrahedron shares (000, 111) and the two on the way, picked by the order of the fractions
        let (a, b2): ((Int, Int, Int), (Int, Int, Int)); let (w0, w1, w2, w3): (Float, Float, Float, Float)
        if fx >= fy {
            if fy >= fz { a = (1, 0, 0); b2 = (1, 1, 0); (w0, w1, w2, w3) = (1 - fx, fx - fy, fy - fz, fz) }
            else if fx >= fz { a = (1, 0, 0); b2 = (1, 0, 1); (w0, w1, w2, w3) = (1 - fx, fx - fz, fz - fy, fy) }
            else { a = (0, 0, 1); b2 = (1, 0, 1); (w0, w1, w2, w3) = (1 - fz, fz - fx, fx - fy, fy) }
        } else {
            if fz >= fy { a = (0, 0, 1); b2 = (0, 1, 1); (w0, w1, w2, w3) = (1 - fz, fz - fy, fy - fx, fx) }
            else if fz >= fx { a = (0, 1, 0); b2 = (0, 1, 1); (w0, w1, w2, w3) = (1 - fy, fy - fz, fz - fx, fx) }
            else { a = (0, 1, 0); b2 = (1, 1, 0); (w0, w1, w2, w3) = (1 - fy, fy - fx, fx - fz, fz) }
        }
        func at(_ di: Int, _ dj: Int, _ dk: Int) -> Int { (((k + dk) * size + (j + dj)) * size + (i + di)) * 3 }
        let p0 = at(0, 0, 0), p1 = at(a.0, a.1, a.2), p2 = at(b2.0, b2.1, b2.2), p3 = at(1, 1, 1)
        return (w0 * data[p0] + w1 * data[p1] + w2 * data[p2] + w3 * data[p3],
                w0 * data[p0 + 1] + w1 * data[p1 + 1] + w2 * data[p2 + 1] + w3 * data[p3 + 1],
                w0 * data[p0 + 2] + w1 * data[p1 + 2] + w2 * data[p2 + 2] + w3 * data[p3 + 2])
    }
}

/// F-Log2, reflection in (0.18 = mid gray), full-range code value out (Fujifilm F-Log2 data sheet, 2022)
@inline(__always) private func flog2(_ v: Float) -> Float {
    let x = max(v, 0)
    return x < 0.000889 ? 8.799461 * x + 0.092864 : 0.245281 * log10f(5.555556 * x + 0.064829) + 0.384316
}

/// scene-linear Display P3 -> the LUT's finished picture (BT.709, display encoded, 0...1)
func filmSimulated(_ b: ImageBuffer, lut path: String) -> ImageBuffer {
    let lut = CubeLUT(path: path); let c = b.channels; var out = b.data
    out.withUnsafeMutableBufferPointer { o in
        nonisolated(unsafe) let o = o
        DispatchQueue.concurrentPerform(iterations: b.height) { row in
            for p in (row * b.width)..<((row + 1) * b.width) {
                let r = o[p * c], g = o[p * c + 1], bl = o[p * c + 2]
                // Display P3 -> F-Gamut (BT.2020 primaries, D65), colour-science's matrix_RGB_to_RGB
                let (R, G, B) = lut.apply(flog2(0.753833034 * r + 0.198597369 * g + 0.047569597 * bl),
                                          flog2(0.045743849 * r + 0.941777220 * g + 0.012478931 * bl),
                                          flog2(-0.001210340 * r + 0.017601717 * g + 0.983608623 * bl))
                o[p * c] = min(max(R, 0), 1); o[p * c + 1] = min(max(G, 0), 1); o[p * c + 2] = min(max(B, 0), 1)
            }
        }
    }
    return ImageBuffer(width: b.width, height: b.height, channels: c, data: out)
}
