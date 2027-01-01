// Subjects and people with Apple Vision, in two passes. The model's mask is 512 x 512 whatever the input, so pass 1
// (the 2048 px copy) only says where the instances are; pass 2 runs again on a full-resolution crop round each chosen
// one and gives the outline. Everything here reads the globals of main.swift: full, small, W, H, pick, all.
#if os(macOS)
import CoreImage
import Foundation
import Vision

struct Instance {
    let index: Int
    var box: [Double]          // x0, y0, x1, y1 as fractions of the frame, origin top left
    var area: Double           // share of the frame
    var score: Double          // share of the frame's attention saliency that falls on it (its area when saliency fails)
    var touchesEdge: Bool
    var look: [Double]?        // where attention saliency peaks when only this instance (its box and a tenth more) is shown: x, y in the frame, and the peak's value.
                               // On a bird the peak sits on the head when the face shows and is lower when the head is turned away or hidden (filmlab's culling uses it)
    var point = [0.5, 0.5]     // a point that is on the instance, the one nearest the middle of its box: what --pick takes to choose it (the middle itself can be off a flying bird)
}
struct Found {
    var matte: CIImage?        // in the full frame, 0 to 1, before edge work; nil when nothing was found
    var instances = [Instance]()
    var chosen = [Int]()
    var confidence: Double?
    var warnings = [String]()
    var extra = [String: Any]()
}

/// A one-byte-per-pixel Vision buffer (instance labels, or the person matte), top row first.
struct Bytes {
    var w = 0, h = 0, v = [UInt8]()
    init(_ pb: CVPixelBuffer) {
        guard CVPixelBufferGetPixelFormatType(pb) == kCVPixelFormatType_OneComponent8 else { die("Vision returned a mask in an unexpected pixel format") }
        CVPixelBufferLockBaseAddress(pb, .readOnly); defer { CVPixelBufferUnlockBaseAddress(pb, .readOnly) }
        w = CVPixelBufferGetWidth(pb); h = CVPixelBufferGetHeight(pb)
        let row = CVPixelBufferGetBytesPerRow(pb), base = CVPixelBufferGetBaseAddress(pb)!.assumingMemoryBound(to: UInt8.self)
        v.reserveCapacity(w * h)
        for y in 0..<h { v.append(contentsOf: UnsafeBufferPointer(start: base + y * row, count: w)) }
    }
    /// The value at a point given as fractions of the frame.
    func at(_ fx: Double, _ fy: Double) -> UInt8 { v[min(max(Int(fy * Double(h)), 0), h - 1) * w + min(max(Int(fx * Double(w)), 0), w - 1)] }
}

/// Attention saliency of the small copy as a function of position; nil when Vision gives none.
func saliency(_ handler: VNImageRequestHandler) -> ((Double, Double) -> Double)? {
    let req = VNGenerateAttentionBasedSaliencyImageRequest()
    guard (try? handler.perform([req])) != nil, let pb = req.results?.first?.pixelBuffer, CVPixelBufferGetPixelFormatType(pb) == kCVPixelFormatType_OneComponent32Float else { return nil }
    CVPixelBufferLockBaseAddress(pb, .readOnly); defer { CVPixelBufferUnlockBaseAddress(pb, .readOnly) }
    let w = CVPixelBufferGetWidth(pb), h = CVPixelBufferGetHeight(pb), row = CVPixelBufferGetBytesPerRow(pb), base = CVPixelBufferGetBaseAddress(pb)!
    var v = [Float](); v.reserveCapacity(w * h)
    for y in 0..<h { v.append(contentsOf: UnsafeBufferPointer(start: (base + y * row).assumingMemoryBound(to: Float.self), count: w)) }
    return { fx, fy in Double(v[min(max(Int(fy * Double(h)), 0), h - 1) * w + min(max(Int(fx * Double(w)), 0), w - 1)]) }
}

/// A Vision mask as a matte in the full frame: stretched over `rect` (pixels, origin top left), black elsewhere.
func placed(_ pb: CVPixelBuffer, in rect: CGRect) -> CIImage {
    let im = CIImage(cvPixelBuffer: pb, options: [.colorSpace: NSNull()])
    let t = CGAffineTransform(translationX: rect.minX, y: CGFloat(H) - rect.maxY).scaledBy(x: rect.width / im.extent.width, y: rect.height / im.extent.height)
    return im.samplingLinear().transformed(by: t).composited(over: CIImage(color: .black).cropped(to: frame)).cropped(to: frame)
}

/// A matte from bytes (0 or 255 where `v` equals `index`), stretched over `rect`.
func placed(_ b: Bytes, equals index: Int, in rect: CGRect) -> CIImage {
    let data = Data(b.v.map { Int($0) == index ? 255 : 0 })
    let im = CIImage(bitmapData: data, bytesPerRow: b.w, size: CGSize(width: b.w, height: b.h), format: .L8, colorSpace: nil)
    let t = CGAffineTransform(translationX: rect.minX, y: CGFloat(H) - rect.maxY).scaledBy(x: rect.width / CGFloat(b.w), y: rect.height / CGFloat(b.h))
    return im.samplingLinear().transformed(by: t).composited(over: CIImage(color: .black).cropped(to: frame)).cropped(to: frame)
}

/// Vision's person matte, accurate setting. One matte for everybody in the picture.
func personMatte(_ handler: VNImageRequestHandler) -> CVPixelBuffer? {
    let seg = VNGeneratePersonSegmentationRequest(); seg.qualityLevel = .accurate
    return (try? handler.perform([seg])) == nil ? nil : seg.results?.first?.pixelBuffer
}
/// People as instances: the connected regions of the person matte above one half, largest first, at most eight.
/// (VNGeneratePersonInstanceMaskRequest was tried: it reported a person covering the whole frame on bird photos.)
func people(_ matte: CVPixelBuffer) -> Bytes {
    var b = Bytes(matte)
    let w = b.w, h = b.h
    var comp = [Int32](repeating: 0, count: w * h), sizes = [Int](), stack = [Int]()
    for start in 0..<(w * h) where b.v[start] >= 128 && comp[start] == 0 {
        let id = Int32(sizes.count + 1); var n = 0
        comp[start] = id; stack.append(start)
        while let p = stack.popLast() {
            n += 1
            let x = p % w
            for q in [p - w, p + w, x > 0 ? p - 1 : -1, x < w - 1 ? p + 1 : -1] where q >= 0 && q < w * h && b.v[q] >= 128 && comp[q] == 0 { comp[q] = id; stack.append(q) }
        }
        sizes.append(n)
    }
    // smaller than 0.03% of the frame is a speck of the matte, not a person
    let order = sizes.indices.filter { sizes[$0] * 3000 >= w * h }.sorted { sizes[$0] > sizes[$1] }.prefix(8)
    var label = [UInt8](repeating: 0, count: sizes.count + 1)
    for (k, c) in order.enumerated() { label[c + 1] = UInt8(k + 1) }
    for i in 0..<(w * h) { b.v[i] = label[Int(comp[i])] }
    return b
}

func instances(person: Bool) -> Found {
    var found = Found()
    // ---- pass 1: who is there ----
    let handler = VNImageRequestHandler(cgImage: small.image, options: [:])
    let req = VNGenerateForegroundInstanceMaskRequest()
    var labels: Bytes, ids: [Int]
    if person {
        guard let pb = timed("pass1", { personMatte(handler) }) else { die("Vision failed on pass 1") }
        labels = people(pb); ids = Array(Set(labels.v.map { Int($0) }).subtracting([0])).sorted()
    } else {
        do { try timed("pass1") { try handler.perform([req]) } } catch { die("Vision failed on pass 1: \(error.localizedDescription)") }
        guard let obs = req.results?.first else { found.warnings.append("no subject found"); return found }
        labels = Bytes(obs.instanceMask); ids = Array(obs.allInstances)
    }
    let sal = timed("pass1") { saliency(handler) }
    var count = [Int](repeating: 0, count: 256), weight = [Double](repeating: 0, count: 256), total = 0.0
    var x0 = [Int](repeating: labels.w, count: 256), y0 = [Int](repeating: labels.h, count: 256), x1 = [Int](repeating: -1, count: 256), y1 = [Int](repeating: -1, count: 256)
    for y in 0..<labels.h { for x in 0..<labels.w {
        let s = sal?((Double(x) + 0.5) / Double(labels.w), (Double(y) + 0.5) / Double(labels.h)) ?? 1; total += s
        let i = Int(labels.v[y * labels.w + x]); if i == 0 { continue }
        count[i] += 1; weight[i] += s
        x0[i] = min(x0[i], x); x1[i] = max(x1[i], x); y0[i] = min(y0[i], y); y1[i] = max(y1[i], y)
    } }
    let lw = Double(labels.w), lh = Double(labels.h)
    for i in ids where count[i] > 0 {
        found.instances.append(Instance(index: i, box: [Double(x0[i]) / lw, Double(y0[i]) / lh, Double(x1[i] + 1) / lw, Double(y1[i] + 1) / lh], area: Double(count[i]) / (lw * lh),
                                        score: sal == nil ? Double(count[i]) / (lw * lh) : weight[i] / max(total, 1e-9),
                                        touchesEdge: x0[i] <= 1 || y0[i] <= 1 || x1[i] >= labels.w - 2 || y1[i] >= labels.h - 2))
    }
    if sal == nil { found.warnings.append("no saliency from Vision: scores are area shares") }
    if !person { timed("look") { for k in found.instances.indices {
        let b = found.instances[k].box, m = 0.1 * max(b[2] - b[0], b[3] - b[1]), sw = Double(small.image.width), sh = Double(small.image.height)
        let r = CGRect(x: (max(b[0] - m, 0) * sw).rounded(.down), y: (max(b[1] - m, 0) * sh).rounded(.down), width: 0, height: 0).union(CGRect(x: (min(b[2] + m, 1) * sw).rounded(.down), y: (min(b[3] + m, 1) * sh).rounded(.down), width: 0, height: 0))
        guard r.width >= 8, r.height >= 8, let crop = small.image.cropping(to: r), let s = saliency(VNImageRequestHandler(cgImage: crop, options: [:])) else { continue }
        var top = -1.0, tx = 0.5, ty = 0.5; let n = 68                      // the saliency map is 68 x 68
        for y in 0..<n { for x in 0..<n { let fx = (Double(x) + 0.5) / Double(n), fy = (Double(y) + 0.5) / Double(n), v = s(fx, fy); if v > top { top = v; tx = fx; ty = fy } } }
        found.instances[k].look = [(Double(r.minX) + tx * Double(r.width)) / sw, (Double(r.minY) + ty * Double(r.height)) / sh, top]
    } } }
    guard !found.instances.isEmpty else { found.warnings.append(person ? "no person found" : "no subject found"); return found }
    var best = [Double](repeating: .infinity, count: 256)
    let at = Dictionary(uniqueKeysWithValues: found.instances.indices.map { (found.instances[$0].index, $0) })
    for y in 0..<labels.h { for x in 0..<labels.w {
        let i = Int(labels.v[y * labels.w + x]); guard i != 0, let k = at[i] else { continue }
        let b = found.instances[k].box, fx = (Double(x) + 0.5) / lw, fy = (Double(y) + 0.5) / lh, d = pow(fx - (b[0] + b[2]) / 2, 2) + pow(fy - (b[1] + b[3]) / 2, 2)
        if d < best[i] { best[i] = d; found.instances[k].point = [fx, fy] }
    } }

    // ---- which ----
    if let p = pick {
        // the label under the point, or the nearest one within 1% of the frame, so a click on the outline still counts
        var hit = 0
        search: for r in 0...5 { for dy in -r...r { for dx in -r...r where max(abs(dx), abs(dy)) == r {
            let l = Int(labels.at(p.x + Double(dx) / lw, p.y + Double(dy) / lh)); if l != 0 { hit = l; break search }
        } } }
        guard hit != 0 else { found.warnings.append("no \(person ? "person" : "subject") under --pick \(p.x),\(p.y)"); return found }
        found.chosen = [hit]
    } else if all {
        found.chosen = found.instances.map(\.index)
    } else {
        found.chosen = [found.instances.max { ($0.score, $0.area) < ($1.score, $1.area) }!.index]
        if found.instances.count > 1 { found.warnings.append("\(found.instances.count) instances found, the most salient was chosen; use --pick or --all for another choice") }
    }
    for i in found.instances where person && found.chosen.contains(i.index) && i.area < 0.01 { found.warnings.append("person \(i.index) covers only \(String(format: "%.1f", i.area * 100))% of the frame: it may be a false detection (Vision marked the tail of a gull this way)") }
    for i in found.instances where found.chosen.contains(i.index) && i.touchesEdge { found.warnings.append("\(person ? "person" : "subject") \(i.index) touches the frame edge") }

    // ---- pass 2: the outline, one full-resolution crop per chosen instance ----
    var matte: CIImage?
    for i in found.instances where found.chosen.contains(i.index) {
        let bw = (i.box[2] - i.box[0]) * Double(W), bh = (i.box[3] - i.box[1]) * Double(H), mx = max(bw * 0.2, 16), my = max(bh * 0.2, 16)
        let rect = CGRect(x: (i.box[0] * Double(W) - mx).rounded(.down), y: (i.box[1] * Double(H) - my).rounded(.down), width: (bw + 2 * mx).rounded(.up), height: (bh + 2 * my).rounded(.up)).intersection(frame)
        var one = timed("pass2") { refined(index: i.index, rect: rect, labels: labels, person: person, alone: found.instances.count == 1 || all, warnings: &found.warnings) }
        if one == nil {
            found.warnings.append("pass 2 found nothing round instance \(i.index): its outline is the coarse one of pass 1")
            if person { one = placed(labels, equals: i.index, in: frame) }
            else {
                guard let pb = try? req.results?.first?.generateScaledMaskForImage(forInstances: [i.index], from: handler) else { die("Vision could not make the mask of instance \(i.index)") }
                one = placed(pb, in: frame)
            }
        }
        matte = matte.map { one!.applyingFilter("CIMaximumCompositing", parameters: [kCIInputBackgroundImageKey: $0]) } ?? one
    }
    found.matte = matte
    return found
}

/// Pass 2 for one instance of pass 1: Vision again on the crop `rect`, keeping only what lies on that instance.
func refined(index: Int, rect: CGRect, labels: Bytes, person: Bool, alone: Bool, warnings: inout [String]) -> CIImage? {
    guard let crop = full.cropping(to: rect) else { return nil }
    let handler = VNImageRequestHandler(cgImage: crop, options: [:])
    if !person {
        let req = VNGenerateForegroundInstanceMaskRequest()
        guard (try? handler.perform([req])) != nil, let obs = req.results?.first, !obs.allInstances.isEmpty else { return nil }
        // A crop can hold the perch or a second bird as well: keep the instances that lie mostly on the chosen one.
        let l2 = Bytes(obs.instanceMask)
        var n = [Int](repeating: 0, count: 256), on = [Int](repeating: 0, count: 256), inside = 0
        for y in 0..<l2.h { for x in 0..<l2.w {
            let fx = (rect.minX + (Double(x) + 0.5) / Double(l2.w) * rect.width) / Double(W), fy = (rect.minY + (Double(y) + 0.5) / Double(l2.h) * rect.height) / Double(H)
            let hit = Int(labels.at(fx, fy)) == index; if hit { inside += 1 }
            let j = Int(l2.v[y * l2.w + x]); if j == 0 { continue }
            n[j] += 1; if hit { on[j] += 1 }
        } }
        var keep = IndexSet(obs.allInstances.filter { on[$0] > 0 && on[$0] * 2 >= n[$0] })
        if keep.isEmpty, let best = obs.allInstances.max(by: { on[$0] < on[$1] }), on[best] > 0 { keep = [best] }
        guard !keep.isEmpty else { return nil }
        let kept = keep.reduce(0) { $0 + n[$1] }, overlap = keep.reduce(0) { $0 + on[$1] }, iou = Double(overlap) / Double(max(kept + inside - overlap, 1))
        if iou < 0.5 { warnings.append("instance \(index): the outline of pass 2 differs from pass 1 (overlap \(Int((iou * 100).rounded()))%); look at the matte") }
        else if overlap * 100 < inside * 85 { warnings.append("instance \(index): pass 2 kept \(overlap * 100 / max(inside, 1))% of what pass 1 marked; a perch was dropped, or a dark tail or a leg was cut: look at the matte") }
        guard let pb = try? obs.generateScaledMaskForImage(forInstances: keep, from: handler) else { return nil }
        return placed(pb, in: rect)
    }
    // People: the segmentation matte has partial values on loose hair, which the instance mask has not.
    guard let pb = personMatte(handler) else { return nil }
    var matte = placed(pb, in: rect)
    if !alone {            // several people: keep this one, with room for the hair that pass 1 was too coarse to hold
        let grown = affine(blurred(placed(labels, equals: index, in: frame), 0.004 * Double(max(W, H))), scale: 4, bias: 0)
        matte = matte.applyingFilter("CIMultiplyCompositing", parameters: [kCIInputBackgroundImageKey: grown])
    }
    return matte
}
#endif
