// filmlab-matte: one photo in, one greyscale matte out (white where the mask applies), a JSON description on stdout.
//   filmlab-matte subject|person|sky in.ARW [-o matte.png] [--pick x,y] [--all] [--invert]
//                 [--choke f] [--feather f] [--long-edge 2048 | --patch N] [--bits 8|16] [--picture part.ppm]
// Without -o nothing is written: the JSON still lists the instances, so a caller can offer a choice.
// Coordinates are fractions of the upright, uncropped frame, origin top left; boxes are [x0, y0, x1, y1].
// --choke and --feather are fractions of the long edge. Exit 0 with a matte, 2 when nothing was found, 1 on errors.
// The matte comes from a plain decode (CIRAWFilter defaults, as-shot white balance), never from an edit:
// pass 1 always runs on a 2048 px copy, pass 2 on a full-resolution crop; --long-edge only resamples the result.
// --patch N writes only the part of the frame round what was found (its box and a margin), stretched to N x N, and
// says which part in output.rect: a small subject keeps its full-resolution outline in a small file. -o x.pgm writes
// a binary PGM (8 bit), which a program reads without a PNG decoder. --picture writes the photo itself over the same
// part at the same size (binary PPM, sRGB values): what lab/twigs.py needs to see what crosses the outline.
// Vision.swift finds subjects and people, Sky.swift is the sky heuristic, this file is the run from input to output.
#if os(macOS)
import CoreImage
import Foundation
import ImageIO
import UniformTypeIdentifiers
import Vision

func die(_ message: String) -> Never {
    FileHandle.standardError.write(Data(("filmlab-matte: " + message + "\n").utf8))
    exit(1)
}

let usage = "usage: filmlab-matte subject|person|sky <photo> [-o matte.png] [--pick x,y] [--all] [--invert] [--choke f] [--feather f] [--long-edge N | --patch N] [--bits 8|16]"
let algorithms = ["subject": "vision-fg-2pass/1", "person": "vision-person-2pass/1", "sky": "sky-topfill/1"]
/// Pulls the soft edge inside the model's outline; these looked right at +1 stop on the test photos. The sky has its own edge.
let defaultChoke = ["subject": 0.0013, "person": 0.0006, "sky": 0.0]
let pass1LongEdge = 2048

// ---- command line -------------------------------------------------------------------------------
var kind = "", input = "", outPath: String?, pick: (x: Double, y: Double)?, all = false, invert = false
var chokeArg: Double?, feather = 0.0, longEdge = 2048, bits = 8, patch = 0, picturePath: String?
var argv = Array(CommandLine.arguments.dropFirst())
func value(_ name: String) -> String { if argv.isEmpty { die("\(name) needs a value") }; return argv.removeFirst() }
func number(_ name: String) -> Double { let s = value(name); guard let v = Double(s), v.isFinite else { die("\(name) needs a number, got \(s)") }; return v }
var positional = [String]()
while !argv.isEmpty {
    let a = argv.removeFirst()
    switch a {
    case "-o", "--out": outPath = value(a)
    case "--pick":
        let p = value(a).split(separator: ",").compactMap { Double($0) }
        guard p.count == 2, (0...1).contains(p[0]), (0...1).contains(p[1]) else { die("--pick needs x,y as fractions of the frame, 0 to 1") }
        pick = (p[0], p[1])
    case "--all": all = true
    case "--invert": invert = true
    case "--choke": chokeArg = number(a)
    case "--feather": feather = number(a)
    case "--long-edge": longEdge = Int(number(a))
    case "--bits": bits = Int(number(a))
    case "--patch": patch = Int(number(a))
    case "--picture": picturePath = value(a)
    case "-h", "--help": print(usage); exit(0)
    default: if a.hasPrefix("-") { die("unknown option \(a)\n" + usage) }; positional.append(a)
    }
}
guard positional.count == 2 else { die(usage) }
kind = positional[0]; input = positional[1]
guard let algorithm = algorithms[kind] else { die("unknown kind \(kind): subject, person or sky (linear and radial belong to the render engine)") }
guard bits == 8 || bits == 16 else { die("--bits is 8 or 16") }
guard longEdge >= 0, feather >= 0, feather <= 0.2, abs(chokeArg ?? 0) <= 0.2 else { die("--long-edge must be 0 (native) or more; --choke and --feather are fractions of the long edge, at most 0.2") }
if pick != nil && all { die("--pick and --all exclude each other") }
guard patch == 0 || (16...4096).contains(patch) && !invert else { die("--patch is 16 to 4096 and does not go with --invert (outside the patch nothing is selected)") }
if kind == "sky" && (pick != nil || all) { die("--pick and --all do not apply to sky") }
let choke = chokeArg ?? defaultChoke[kind]!
guard FileManager.default.isReadableFile(atPath: input) else { die("cannot read \(input)") }

// ---- decode -------------------------------------------------------------------------------------
let started = Date()
var timings = [String: Double](), warnings = [String]()
func timed<T>(_ name: String, _ work: () throws -> T) rethrows -> T {
    let t = Date(); defer { timings[name, default: 0] += (Date().timeIntervalSince(t) * 1000).rounded() / 1000 }
    return try work()
}
let sRGB = CGColorSpace(name: CGColorSpace.sRGB)!
let rawExtensions: Set<String> = ["arw", "dng", "cr2", "cr3", "nef", "nrw", "raf", "orf", "rw2", "srw", "pef", "3fr", "iiq", "x3f", "erf", "srf", "sr2"]

/// The whole photo, upright, 8-bit sRGB: what every pass looks at.
func decode(_ url: URL) -> CGImage {
    var image: CIImage?
    if rawExtensions.contains(url.pathExtension.lowercased()), let raw = CIRAWFilter(imageURL: url) { image = raw.outputImage }
    if image == nil { image = CIImage(contentsOf: url, options: [.applyOrientationProperty: true, .toneMapHDRtoSDR: true]) }
    guard let im = image, !im.extent.isInfinite, im.extent.width >= 1, im.extent.height >= 1,
          let cg = CIContext().createCGImage(im, from: im.extent, format: .RGBA8, colorSpace: sRGB) else { die("cannot decode \(url.path) as a photo") }
    return cg
}
/// A copy at another size as RGBX bytes, top row first.
func resized(_ image: CGImage, _ w: Int, _ h: Int) -> (image: CGImage, bytes: [UInt8]) {
    var bytes = [UInt8](repeating: 0, count: w * h * 4)
    let made: CGImage? = bytes.withUnsafeMutableBytes { p in
        guard let c = CGContext(data: p.baseAddress, width: w, height: h, bitsPerComponent: 8, bytesPerRow: w * 4, space: sRGB, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else { return nil }
        c.interpolationQuality = .high
        c.draw(image, in: CGRect(x: 0, y: 0, width: w, height: h))
        return c.makeImage()
    }
    guard let out = made else { die("cannot resize the photo to \(w)x\(h)") }
    return (out, bytes)
}
func fitted(_ w: Int, _ h: Int, longEdge: Int) -> (Int, Int) {
    let long = max(w, h)
    guard longEdge > 0, long > longEdge else { return (w, h) }
    let k = Double(longEdge) / Double(long)
    return (max(1, Int((Double(w) * k).rounded())), max(1, Int((Double(h) * k).rounded())))
}

let full = timed("decode") { decode(URL(fileURLWithPath: input)) }
let W = full.width, H = full.height
let frame = CGRect(x: 0, y: 0, width: W, height: H)
let (w1, h1) = fitted(W, H, longEdge: pass1LongEdge)
let small = timed("decode") { resized(full, w1, h1) }

// ---- the matte, in the full frame ---------------------------------------------------------------
var found = Found()
switch kind {
case "sky": found = sky(small.image, small.bytes)
default: found = instances(person: kind == "person")
}

// ---- edge, size, file ---------------------------------------------------------------------------
let plain = CIContext(options: [.workingColorSpace: NSNull(), .outputColorSpace: NSNull()])     // matte values are numbers, not colours
func affine(_ im: CIImage, scale: Double, bias: Double) -> CIImage {
    let v = CIVector(x: scale, y: 0, z: 0, w: 0)
    return im.applyingFilter("CIColorMatrix", parameters: ["inputRVector": v, "inputGVector": v, "inputBVector": v, "inputAVector": CIVector(x: 0, y: 0, z: 0, w: 0),
                                                           "inputBiasVector": CIVector(x: bias, y: bias, z: bias, w: 1)]).applyingFilter("CIColorClamp")
}
func blurred(_ im: CIImage, _ sigma: Double) -> CIImage { im.clampedToExtent().applyingGaussianBlur(sigma: sigma).cropped(to: frame) }

var out: (w: Int, h: Int, v: [Float])?
var window = [0.0, 0.0, 1.0, 1.0]                   // the part of the frame the output covers: all of it unless --patch
var box: [Double]?, coverage = 0.0
if var matte = found.matte {
    timed("edge") {
        let long = Double(max(W, H))
        // Pull inward: the soft edge ends at the model's outline and never reaches the background. Negative grows.
        if choke > 0 { matte = affine(blurred(matte, choke * long), scale: 2, bias: -1) }
        if choke < 0 { matte = affine(blurred(matte, -choke * long), scale: 2, bias: 0) }
        if feather > 0 { matte = blurred(matte, feather * long) }
        var (ow, oh) = fitted(W, H, longEdge: longEdge)
        if patch > 0 {                                  // the window: the chosen instances' boxes and a margin, in whole pixels; the whole frame for a sky
            let boxes = found.instances.filter { found.chosen.contains($0.index) }.map { $0.box }
            if !boxes.isEmpty {
                let b = [boxes.map { $0[0] }.min()!, boxes.map { $0[1] }.min()!, boxes.map { $0[2] }.max()!, boxes.map { $0[3] }.max()!]
                let mx = 0.15 * (b[2] - b[0]) + 0.01 + abs(choke) + 2 * feather, my = 0.15 * (b[3] - b[1]) + 0.01 + abs(choke) + 2 * feather
                let px = { (v: Double, n: Int) in (min(max(v, 0), 1) * Double(n)).rounded() }
                let x0 = px(b[0] - mx, W), y0 = px(b[1] - my, H), x1 = px(b[2] + mx, W), y1 = px(b[3] + my, H)
                window = [x0 / Double(W), y0 / Double(H), x1 / Double(W), y1 / Double(H)]
                matte = matte.cropped(to: CGRect(x: x0, y: Double(H) - y1, width: x1 - x0, height: y1 - y0)).transformed(by: CGAffineTransform(translationX: -x0, y: y1 - Double(H)))
            }
            (ow, oh) = (patch, patch)
        }
        let (sw, sh) = (Double(W) * (window[2] - window[0]), Double(H) * (window[3] - window[1]))
        if Double(ow) != sw || Double(oh) != sh {
            matte = matte.clampedToExtent().applyingFilter("CILanczosScaleTransform", parameters: [kCIInputScaleKey: Double(oh) / sh, kCIInputAspectRatioKey: (Double(ow) / sw) / (Double(oh) / sh)])
            matte = affine(matte, scale: 1, bias: 0)
        }
        var v = [Float](repeating: 0, count: ow * oh)
        v.withUnsafeMutableBytes { plain.render(matte, toBitmap: $0.baseAddress!, rowBytes: ow * 4, bounds: CGRect(x: 0, y: 0, width: ow, height: oh), format: .Rf, colorSpace: nil) }
        var x0 = ow, y0 = oh, x1 = -1, y1 = -1, sum = 0.0
        for y in 0..<oh { for x in 0..<ow {
            let m = v[y * ow + x]; sum += Double(m)
            if m >= 0.5 { x0 = min(x0, x); x1 = max(x1, x); y0 = min(y0, y); y1 = max(y1, y) }
        } }
        let (ww, wh) = (window[2] - window[0], window[3] - window[1])
        if x1 >= 0 { box = [window[0] + ww * Double(x0) / Double(ow), window[1] + wh * Double(y0) / Double(oh), window[0] + ww * Double(x1 + 1) / Double(ow), window[1] + wh * Double(y1 + 1) / Double(oh)] }
        coverage = sum / Double(ow * oh) * ww * wh
        if invert { for i in v.indices { v[i] = 1 - v[i] }; coverage = 1 - coverage }
        out = (ow, oh, v)
        if let pp = picturePath {                       // the same part of the photo, the same size
            let x0 = window[0] * Double(W), y0 = Double(H) - window[1] * Double(H) - sh
            let pic = CIImage(cgImage: full, options: [.colorSpace: NSNull()]).cropped(to: CGRect(x: x0, y: y0, width: sw, height: sh))
                .transformed(by: CGAffineTransform(scaleX: Double(ow) / sw, y: Double(oh) / sh).translatedBy(x: -x0, y: -y0))
            var px = [UInt8](repeating: 0, count: ow * oh * 4)
            px.withUnsafeMutableBytes { plain.render(pic, toBitmap: $0.baseAddress!, rowBytes: ow * 4, bounds: CGRect(x: 0, y: 0, width: ow, height: oh), format: .RGBA8, colorSpace: nil) }
            var rgb = Data("P6\n\(ow) \(oh)\n255\n".utf8); rgb.reserveCapacity(rgb.count + ow * oh * 3)
            for i in 0..<(ow * oh) { rgb.append(contentsOf: px[(i * 4)..<(i * 4 + 3)]) }
            do { try rgb.write(to: URL(fileURLWithPath: pp)) } catch { die("cannot write \(pp)") }
        }
    }
    if box == nil { out = nil; warnings.append("the matte is empty after --choke \(choke): nothing is left of the outline") }
}

if let o = out, let path = outPath {
    timed("write") {
        let n = o.w * o.h, max = bits == 8 ? Float(255) : 65535
        var data = Data(count: n * bits / 8)
        data.withUnsafeMutableBytes { p in
            if bits == 8 { let b = p.bindMemory(to: UInt8.self); for i in 0..<n { b[i] = UInt8(min(Swift.max(o.v[i], 0), 1) * max + 0.5) } }
            else { let b = p.bindMemory(to: UInt16.self); for i in 0..<n { b[i] = UInt16(min(Swift.max(o.v[i], 0), 1) * max + 0.5) } }
        }
        if path.lowercased().hasSuffix(".pgm") {
            guard bits == 8 else { die("a .pgm matte is 8 bit") }
            do { try (Data("P5\n\(o.w) \(o.h)\n255\n".utf8) + data).write(to: URL(fileURLWithPath: path)) } catch { die("cannot write \(path)") }
            return
        }
        let info = CGImageAlphaInfo.none.rawValue | (bits == 16 ? CGBitmapInfo.byteOrder16Little.rawValue : 0)
        guard let provider = CGDataProvider(data: data as CFData),
              let cg = CGImage(width: o.w, height: o.h, bitsPerComponent: bits, bitsPerPixel: bits, bytesPerRow: o.w * bits / 8, space: CGColorSpaceCreateDeviceGray(),
                               bitmapInfo: CGBitmapInfo(rawValue: info), provider: provider, decode: nil, shouldInterpolate: false, intent: .defaultIntent),
              let dest = CGImageDestinationCreateWithURL(URL(fileURLWithPath: path) as CFURL, UTType.png.identifier as CFString, 1, nil) else { die("cannot write \(path)") }
        CGImageDestinationAddImage(dest, cg, nil)
        if !CGImageDestinationFinalize(dest) { die("cannot write \(path)") }
    }
}

// ---- report -------------------------------------------------------------------------------------
/// Four decimals, and printed as such (a Double would come out as 0.22750000000000001).
func r4(_ v: Double) -> NSNumber { NSDecimalNumber(string: String(format: "%.4f", v)) }
func macOSBuild() -> String {
    var size = 0; sysctlbyname("kern.osversion", nil, &size, nil, 0)
    var buf = [CChar](repeating: 0, count: max(size, 1)); sysctlbyname("kern.osversion", &buf, &size, nil, 0)
    return String(cString: buf)
}
var animal: NSNumber?
if kind == "subject", let i = found.instances.first(where: { found.chosen.contains($0.index) }) {
    // "animal": how sure Vision's image classifier is that an animal is in the frame or in the chosen instance's box (the larger of the two).
    // A bird that fills the frame and a rock or a tree that does are both one large instance; this tells them apart.
    animal = timed("classify") { () -> NSNumber in
        func animal(_ image: CGImage?) -> Double {
            guard let image else { return 0 }
            let r = VNClassifyImageRequest(); try? VNImageRequestHandler(cgImage: image).perform([r])
            return Double(r.results?.first { $0.identifier == "animal" }?.confidence ?? 0)
        }
        let b = i.box, w = Double(w1), h = Double(h1)
        return r4(max(animal(small.image), animal(small.image.cropping(to: CGRect(x: b[0] * w, y: b[1] * h, width: (b[2] - b[0]) * w, height: (b[3] - b[1]) * h)))))
    }
}
var report: [String: Any] = [
    "kind": kind, "algorithm": algorithm, "macos_build": macOSBuild(),
    "input": ["path": input, "width": W, "height": H], "pass1_long_edge": max(w1, h1),
    "instances": found.instances.map { ["index": $0.index, "box": $0.box.map(r4), "area": r4($0.area), "score": r4($0.score), "touches_edge": $0.touchesEdge, "point": $0.point.map(r4)].merging($0.look.map { ["look": $0.map(r4)] } ?? [:]) { a, _ in a } as [String: Any] },
    "chosen": found.chosen, "choke": r4(choke), "feather": r4(feather), "invert": invert,
    "seconds": r4(Date().timeIntervalSince(started)), "timings": timings.mapValues(r4), "warnings": warnings + found.warnings,
]
if let o = out {
    report["coverage"] = r4(coverage); report["box"] = box!.map(r4)
    report["output"] = ["width": o.w, "height": o.h, "bits": bits, "path": outPath ?? NSNull(), "rect": window.map(r4)] as [String: Any]
}
if let a = animal { report["animal"] = a }
if let c = found.confidence { report["confidence"] = r4(c) }
for (k, v) in found.extra { report[k] = v }
print(String(data: try! JSONSerialization.data(withJSONObject: report, options: [.sortedKeys, .withoutEscapingSlashes]), encoding: .utf8)!)
exit(out == nil ? 2 : 0)
#else
fatalError("filmlab-matte runs on macOS only")
#endif
