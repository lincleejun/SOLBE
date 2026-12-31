// The sky, without a model: Vision has no sky request and no sky model is on this machine. This is a heuristic on
// the 2048 px copy and it says how far to trust it (`confidence`, warnings). The sky is taken to be the smooth region
// connected to the top edge: tone edges (ridges, roofs, trees, cloud edges) stop it, gaps narrower than 5 px do not
// let it through, what it fully encloses is filled, and whatever Vision calls a subject is taken out.
// Known limits: a horizon lost in haze lets it run down onto distant ridges or water; any smooth out-of-focus
// background that reaches the top edge (water, a wall) is taken for sky; sky seen through branches is left out; a sky
// that does not reach the top edge is not found; clouds on the horizon and sky under a cloud layer are left out.
#if os(macOS)
import CoreImage
import Foundation
import Vision

func sky(_ image: CGImage, _ rgbx: [UInt8]) -> Found {
    var found = Found()
    let w = image.width, h = image.height, n = w * h
    // ---- luminance, lightly smoothed so noise is not read as texture ----
    var Y = [Float](repeating: 0, count: n)
    for i in 0..<n { Y[i] = (0.2126 * Float(rgbx[i * 4]) + 0.7152 * Float(rgbx[i * 4 + 1]) + 0.0722 * Float(rgbx[i * 4 + 2])) / 255 }
    func box3(_ a: [Float]) -> [Float] {
        var t = a, o = a
        for y in 0..<h { for x in 1..<(w - 1) { let i = y * w + x; t[i] = (a[i - 1] + a[i] + a[i + 1]) / 3 } }
        for y in 1..<(h - 1) { for x in 0..<w { let i = y * w + x; o[i] = (t[i - w] + t[i] + t[i + w]) / 3 } }
        return o
    }
    let S = timed("sky") { box3(box3(Y)) }
    // ---- tone edges ----
    var T = [Float](repeating: 1, count: n)
    for y in 1..<(h - 1) { for x in 1..<(w - 1) { let i = y * w + x; let gx = S[i + 1] - S[i - 1], gy = S[i + w] - S[i - w]; T[i] = (gx * gx + gy * gy).squareRoot() / 2 } }
    for x in 0..<w { T[x] = T[w + x]; T[(h - 1) * w + x] = T[(h - 2) * w + x] }
    for y in 0..<h { T[y * w] = T[y * w + 1]; T[y * w + w - 1] = T[y * w + w - 2] }
    // The threshold follows the texture of the top band, so a grainy or cloudy sky still counts as smooth.
    var top = Array(T[0..<(max(h / 20, 4) * w)]); top.sort()
    let quiet = top[top.count * 3 / 4], limit = min(max(4 * quiet, 0.006), 0.02)
    // ---- smooth, and not much darker than the sky at the top ----
    var open = [Bool](repeating: false, count: n)
    for i in 0..<n { open[i] = T[i] < limit }
    var topY = [Float](); for i in 0..<(max(h / 20, 4) * w) where open[i] { topY.append(S[i]) }
    topY.sort(); let floorY = topY.isEmpty ? 0 : 0.5 * topY[topY.count / 2] - 0.02
    for i in 0..<n where S[i] < floorY { open[i] = false }
    // Slow edges: an out-of-focus hill or a ridge in haze has no sharp edge, but its tone changes faster than a sky
    // does. Looked for on 8 px blocks. They do not bound the matte (a sun's glow has them too, and a matte edge in
    // the middle of a plain sky shows as a line); they only measure how much of the matte hangs on such a joint.
    let c = 8, cw = (w + c - 1) / c, ch = (h + c - 1) / c
    var C = [Float](repeating: 0, count: cw * ch), N = [Float](repeating: 0, count: cw * ch)
    for y in 0..<h { for x in 0..<w { C[(y / c) * cw + x / c] += S[y * w + x]; N[(y / c) * cw + x / c] += 1 } }
    for i in 0..<(cw * ch) { C[i] /= N[i] }
    var slow = [Float](repeating: 0, count: cw * ch)
    for y in 0..<ch { for x in 0..<cw {
        let gx = C[y * cw + min(x + 1, cw - 1)] - C[y * cw + max(x - 1, 0)], gy = C[min(y + 1, ch - 1) * cw + x] - C[max(y - 1, 0) * cw + x]
        slow[y * cw + x] = (gx * gx + gy * gy).squareRoot() / Float(2 * c)
    } }
    var topSlow = Array(slow[0..<(max(ch / 20, 1) * cw)]); topSlow.sort()
    let slowLimit = min(max(4 * topSlow[topSlow.count * 3 / 4], 0.0012), 0.004)
    var steady = open
    for y in 0..<h { for x in 0..<w where slow[(y / c) * cw + x / c] >= slowLimit { steady[y * w + x] = false } }
    // ---- flood from the top edge, through pixels with nothing closed within 2 px (so gaps under 5 px stay shut) ----
    let k = 2
    var stack = [Int]()
    func flood(_ open: [Bool]) -> (mask: [Bool], seeded: Int, area: Int) {
        var rowOK = [Bool](repeating: false, count: n), wide = rowOK, mask = rowOK
        for y in 0..<h { for x in 0..<w { var ok = true; for d in -k...k where ok { let xx = min(max(x + d, 0), w - 1); ok = open[y * w + xx] }; rowOK[y * w + x] = ok } }
        for y in 0..<h { for x in 0..<w { var ok = true; for d in -k...k where ok { let yy = min(max(y + d, 0), h - 1); ok = rowOK[yy * w + x] }; wide[y * w + x] = ok } }
        for x in 0..<w where wide[x] { mask[x] = true; stack.append(x) }
        let seeded = stack.count; var area = 0
        while let p = stack.popLast() {
            area += 1; let x = p % w
            for q in [p - w, p + w, x > 0 ? p - 1 : -1, x < w - 1 ? p + 1 : -1] where q >= 0 && q < n && wide[q] && !mask[q] { mask[q] = true; stack.append(q) }
        }
        return (mask, seeded, area)
    }
    let whole = timed("sky") { flood(open) }, core = timed("sky") { flood(steady) }
    var skyMask = whole.mask
    let seeded = whole.seeded, steadyShare = Double(core.area) / Double(max(whole.area, 1))
    // Back out to the true edge: the flood stopped a few px short of it (the gap rule, the smoothing). A pixel joins
    // while its own colour still matches the smoothed sky colour it was reached from.
    var ref = [Int32](repeating: -1, count: n), rim = [Int]()
    for i in 0..<n where skyMask[i] { ref[i] = Int32(i) }
    func matches(_ q: Int, _ r: Int) -> Bool {
        if abs(Y[q] - S[r]) > 0.05 { return false }
        for ch in 0..<3 where abs(Int(rgbx[q * 4 + ch]) - Int(rgbx[r * 4 + ch])) > 20 { return false }
        return true
    }
    for y in 0..<h { for x in 0..<w { let i = y * w + x; if skyMask[i] && ((x > 0 && !skyMask[i - 1]) || (x < w - 1 && !skyMask[i + 1]) || (y > 0 && !skyMask[i - w]) || (y < h - 1 && !skyMask[i + w])) { rim.append(i) } } }
    for _ in 0..<8 {
        var next = [Int]()
        for p in rim {
            let x = p % w
            for q in [p - w, p + w, x > 0 ? p - 1 : -1, x < w - 1 ? p + 1 : -1] where q >= 0 && q < n && !skyMask[q] && matches(q, Int(ref[p])) { skyMask[q] = true; ref[q] = ref[p]; next.append(q) }
        }
        rim = next
    }
    // One more pixel regardless: the pixel on the edge is half sky, and left out it shows as a bright line.
    let before = skyMask
    for y in 0..<h { for x in 0..<w { let i = y * w + x; if !before[i] && ((x > 0 && before[i - 1]) || (x < w - 1 && before[i + 1]) || (y > 0 && before[i - w]) || (y < h - 1 && before[i + w])) { skyMask[i] = true } } }
    // ---- fill what the sky encloses: anything not reachable from the left, right or bottom edge ----
    var outside = [Bool](repeating: false, count: n)
    func seed(_ i: Int) { if !skyMask[i] && !outside[i] { outside[i] = true; stack.append(i) } }
    for x in 0..<w { seed((h - 1) * w + x) }
    for y in 0..<h { seed(y * w); seed(y * w + w - 1) }
    while let p = stack.popLast() {
        let x = p % w
        for q in [p - w, p + w, x > 0 ? p - 1 : -1, x < w - 1 ? p + 1 : -1] where q >= 0 && q < n && !skyMask[q] && !outside[q] { outside[q] = true; stack.append(q) }
    }
    var v = [UInt8](repeating: 0, count: n), area = 0
    var edges = 0                                                   // tone edges the sky swallowed: clouds, or ridges in haze
    for i in 0..<n where !outside[i] { v[i] = 255; area += 1; if T[i] >= limit { edges += 1 } }
    guard area * 200 >= n else { found.warnings.append("no sky found: nothing smooth reaches the top edge"); return found }
    guard area * 10 <= n * 9 else { found.warnings.append("no sky found: the whole frame is smooth (an out-of-focus background or a flat picture), there is no horizon to find"); return found }
    // ---- how far to trust it: the tone step across the lower boundary, column by column ----
    var columns = 0, weak = 0
    for x in 0..<w {
        var y = h - 1; while y >= 0 && v[y * w + x] == 0 { y -= 1 }
        if y < 16 { continue }
        columns += 1
        if y >= h - 25 { weak += 1; continue }                     // runs to the bottom of the frame: no horizon at all
        var above: Float = 0, below: Float = 0                     // far enough apart to span a blurred boundary
        for d in 0..<10 { above += S[(y - 6 - d) * w + x]; below += S[(y + 10 + d) * w + x] }
        if abs(above - below) / 10 < 0.05 { weak += 1 }
    }
    var inTone = 0.0, outTone = 0.0                              // mean tone of the sky and of the rest
    for i in 0..<n { if v[i] == 255 { inTone += Double(S[i]) } else { outTone += Double(S[i]) } }
    inTone /= Double(area); outTone /= Double(max(n - area, 1))
    let topShare = Double(seeded) / Double(w), weakShare = columns == 0 ? 1 : Double(weak) / Double(columns), cover = Double(area) / Double(n)
    var confidence = (1 - weakShare) * min(1, topShare / 0.5) * min(1, steadyShare / 0.9)
    if steadyShare < 0.8 { found.warnings.append("low confidence sky: \(Int(((1 - steadyShare) * 100).rounded()))% of it is joined on through a soft change of tone, with no edge between; haze on distant ridges, water under a lost horizon or an out-of-focus background") }
    if weakShare > 0.15 { found.warnings.append("low confidence sky: \(Int((weakShare * 100).rounded()))% of its lower boundary has little contrast; haze, water or a blurred background may be included, or sky under clouds left out") }
    if topShare < 0.5 { found.warnings.append("low confidence sky: it reaches only \(Int((topShare * 100).rounded()))% of the top edge; sky behind branches or under clouds is left out") }
    if cover > 0.85 { confidence *= 0.3; found.warnings.append("low confidence sky: \(Int((cover * 100).rounded()))% of the frame is smooth; this is probably an out-of-focus background, not a sky") }
    if inTone < outTone { confidence *= 0.3; found.warnings.append("low confidence sky: it is darker than the rest of the frame, so it is probably a dark background and not a sky (a night sky over lit ground gets this warning too)") }
    found.confidence = confidence
    found.extra["confidence_means"] = "how clear the boundary is, not whether this is a sky: the share of the lower boundary with a clear tone step, scaled down when part of the matte hangs on a soft change of tone, misses half the top edge, fills the frame or is darker than the rest. A smooth wall or blurred water that reaches the top edge can still score 1"
    found.extra["sky"] = ["top_edge_share": r4(topShare), "weak_boundary_share": r4(weakShare), "steady_share": r4(steadyShare), "tone": r4(inTone), "tone_of_the_rest": r4(outTone), "edges_inside_share": r4(Double(edges) / Double(max(area, 1))), "edge_limit": r4(Double(limit)), "slow_edge_limit": r4(Double(slowLimit))]

    let data = Data(v)
    var matte = CIImage(bitmapData: data, bytesPerRow: w, size: CGSize(width: w, height: h), format: .L8, colorSpace: nil)
        .samplingLinear().transformed(by: CGAffineTransform(scaleX: CGFloat(W) / CGFloat(w), y: CGFloat(H) / CGFloat(h)))
    // ---- take out the subjects ----
    let handler = VNImageRequestHandler(cgImage: image, options: [:]), req = VNGenerateForegroundInstanceMaskRequest()
    if (try? handler.perform([req])) != nil, let obs = req.results?.first, !obs.allInstances.isEmpty, let pb = try? obs.generateScaledMaskForImage(forInstances: obs.allInstances, from: handler) {
        let subject = affine(blurred(placed(pb, in: frame), 0.001 * Double(max(W, H))), scale: -2, bias: 1)       // 1 - the subject grown a little
        matte = matte.applyingFilter("CIMultiplyCompositing", parameters: [kCIInputBackgroundImageKey: subject])
        found.extra["subjects_removed"] = obs.allInstances.count
    }
    found.matte = blurred(matte.cropped(to: frame), 0.0004 * Double(max(W, H)))
    return found
}
#endif
