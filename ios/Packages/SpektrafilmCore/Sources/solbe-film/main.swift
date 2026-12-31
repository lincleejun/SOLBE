// solbe-film: develop one image through the film engine on macOS.
//   solbe-film in.ARW -o out.tiff [--film kodak_portra_400] [--print kodak_portra_endura | --scan] [--scanner hs1800|sp3000|flextight_x5|drum]
//              [--ev 0.3] [--no-auto-exposure] [--no-grain] [--film-mm 60] [--long-edge 3000] [--p3] [--quality 0.94]
//              [--upsampling hanatos2025|mallett2019] [--no-adaptation-surface] [--cpu] [--no-spatial] [--tap cmy_film] [--no-film]
//              [--params patch.json] [--crop x,y,w,h] [--out-long-edge 3000] [--border 4]
//   solbe-film --dump-params [--film ...] [--print ... | --scan] [--scanner ...]
//   solbe-film --list
// Output format follows the extension of -o: .tiff/.tif (16-bit), .png (16-bit), .jpg, .heic.
import CoreImage
import Foundation
import SpektrafilmCore

func die(_ message: String) -> Never {
    FileHandle.standardError.write(Data(("solbe-film: " + message + "\n").utf8))
    exit(1)
}

var args = Array(CommandLine.arguments.dropFirst())
func flag(_ name: String) -> Bool {
    guard let i = args.firstIndex(of: name) else { return false }
    args.remove(at: i)
    return true
}
func value(_ name: String) -> String? {
    guard let i = args.firstIndex(of: name) else { return nil }
    guard i + 1 < args.count else { die("\(name) needs a value") }
    let v = args[i + 1]
    args.removeSubrange(i...i + 1)
    return v
}
func number(_ name: String) -> Double? {
    guard let v = value(name) else { return nil }
    guard let d = Double(v) else { die("\(name) needs a number, got '\(v)'") }
    return d
}

let repo = ProfileRepository.shared
if flag("--list") {
    print("films:")
    for s in repo.filmSummaries { print("  \(s.stock)\t\(s.name)\t\(s.type)") }
    print("papers:")
    for s in repo.printSummaries { print("  \(s.stock)\t\(s.name)") }
    exit(0)
}

let film = value("--film") ?? "kodak_portra_400"
let paper = value("--print") ?? "kodak_portra_endura"
let scan = flag("--scan")
let scannerName = value("--scanner")
let ev = number("--ev") ?? 0
let noAuto = flag("--no-auto-exposure")
let noGrain = flag("--no-grain")
let filmMM = number("--film-mm")   // long side of the film frame; larger = finer grain (default 35)
let longEdge = number("--long-edge").map { Int($0) }
let p3 = flag("--p3")
let upsampling = value("--upsampling")
let noSurface = flag("--no-adaptation-surface")   // upstream spektrafilm default
let cpu = flag("--cpu")             // CPU reference pipeline instead of Metal (slow)
let noSpatial = flag("--no-spatial") // no blur, scatter or halation, so flat patches can be compared with upstream Python
let tap = value("--tap")           // collect a pipeline tap (e.g. cmy_film) and write raw Float32 to -o, for diagnosis
let noFilm = flag("--no-film")      // write the decoded RAW as the film stage receives it, for diagnosis
let quality = number("--quality") ?? 0.94
let paramsFile = value("--params")   // JSON {"params": {"film_render": {...}, ...}, "raw": {...}, "wb": {"temp": 300, "tint": 5}} merged onto the defaults
let cropArg = value("--crop")        // x,y,w,h as fractions of the output, applied after the film stage
let outLongEdge = number("--out-long-edge").map { Int($0) }   // resize the result; unlike --long-edge the film still sees every pixel
let dump = flag("--dump-params")
let border = number("--border") ?? 0   // white border, percent of the long edge, added last
var finish: [String: Any] = [:]         // from --params {"finish": {...}}: tone work on the finished picture

// Deep-merge a JSON patch onto a Codable value. Sections are patched one by one because the
// film and paper profiles hold NaN, which JSON cannot carry.
func merged(_ base: Any, _ patch: Any) -> Any {
    guard let b = base as? [String: Any], let p = patch as? [String: Any] else { return patch }
    var out = b
    for (k, v) in p { out[k] = b[k].map { merged($0, v) } ?? v }
    return out
}
func json<T: Encodable>(_ v: T) throws -> Any { try JSONSerialization.jsonObject(with: JSONEncoder().encode(v)) }
func patched<T: Codable>(_ v: T, _ patch: Any?) throws -> T {
    guard let patch else { return v }
    return try JSONDecoder().decode(T.self, from: JSONSerialization.data(withJSONObject: merged(try json(v), patch)))
}
func cropped(_ b: ImageBuffer, _ r: [Double]) -> ImageBuffer {
    let x = min(max(Int((r[0] * Double(b.width)).rounded()), 0), b.width - 1), y = min(max(Int((r[1] * Double(b.height)).rounded()), 0), b.height - 1)
    let w = min(max(Int((r[2] * Double(b.width)).rounded()), 1), b.width - x), h = min(max(Int((r[3] * Double(b.height)).rounded()), 1), b.height - y)
    var data = [Float](); data.reserveCapacity(w * h * b.channels)
    for row in y..<(y + h) { let i = (row * b.width + x) * b.channels; data.append(contentsOf: b.data[i..<(i + w * b.channels)]) }
    return ImageBuffer(width: w, height: h, channels: b.channels, data: data)
}
/// Tone work on the result with Core Image. Colour management is off, so the filters see the display-encoded
/// values as they are and contrast pivots on mid grey as it looks, not on linear 0.5.
/// Keys (all optional): highlights 0...1 (how much to pull highlights down), shadows -1...1, contrast 0.5...1.5,
/// saturation 0...2, vibrance -1...1, bw (bool), vignette 0...1, angle in degrees (straighten; zooms in so no corner is empty).
func toned(_ b: ImageBuffer, _ f: [String: Any]) -> ImageBuffer {
    func num(_ k: String, _ d: Double) -> Double { (f[k] as? NSNumber)?.doubleValue ?? d }
    let hi = num("highlights", 0), sh = num("shadows", 0), con = num("contrast", 1), sat = (f["bw"] as? Bool) == true ? 0 : num("saturation", 1)
    let vib = num("vibrance", 0), vig = num("vignette", 0), angle = num("angle", 0)
    if hi == 0, sh == 0, con == 1, sat == 1, vib == 0, vig == 0, angle == 0 { return b }
    let w = b.width, h = b.height, n = w * h
    var rgba = [Float](repeating: 1, count: n * 4)
    for i in 0..<n { rgba[i * 4] = b.data[i * b.channels]; rgba[i * 4 + 1] = b.data[i * b.channels + 1]; rgba[i * 4 + 2] = b.data[i * b.channels + 2] }
    let rect = CGRect(x: 0, y: 0, width: w, height: h)
    var image = CIImage(bitmapData: rgba.withUnsafeBufferPointer { Data(buffer: $0) }, bytesPerRow: w * 16, size: rect.size, format: .RGBAf, colorSpace: nil)
    func apply(_ name: String, _ values: [String: Any]) { image = image.applyingFilter(name, parameters: values) }
    if hi != 0 || sh != 0 { apply("CIHighlightShadowAdjust", ["inputHighlightAmount": 1 - hi, "inputShadowAmount": sh]) }
    if con != 1 || sat != 1 { apply("CIColorControls", ["inputContrast": con, "inputSaturation": sat]) }
    if vib != 0 { apply("CIVibrance", ["inputAmount": vib]) }
    if vig != 0 { apply("CIVignette", ["inputIntensity": vig * 0.45, "inputRadius": 2.0]) }      // radius 2 is the widest falloff; 0.45 makes 1 a strong but usable vignette
    if angle != 0 {
        let a = angle * .pi / 180, ar = Double(w) / Double(h)
        let zoom = cos(abs(a)) + sin(abs(a)) * max(ar, 1 / ar)                    // fill the frame after turning
        let t = CGAffineTransform(translationX: rect.midX, y: rect.midY).rotated(by: a).scaledBy(x: zoom, y: zoom).translatedBy(x: -rect.midX, y: -rect.midY)
        image = image.clampedToExtent().transformed(by: t, highQualityDownsample: true)
    }
    var out = [Float](repeating: 0, count: n * 4)
    let context = CIContext(options: [.workingFormat: CIFormat.RGBAf, .workingColorSpace: NSNull(), .outputColorSpace: NSNull()])
    out.withUnsafeMutableBytes { context.render(image.cropped(to: rect), toBitmap: $0.baseAddress!, rowBytes: w * 16, bounds: rect, format: .RGBAf, colorSpace: nil) }
    var data = [Float](repeating: 0, count: n * 3)
    for i in 0..<n { data[i * 3] = out[i * 4]; data[i * 3 + 1] = out[i * 4 + 1]; data[i * 3 + 2] = out[i * 4 + 2] }
    return ImageBuffer(width: w, height: h, channels: 3, data: data)
}
func bordered(_ b: ImageBuffer, percent: Double) -> ImageBuffer {
    let pad = Int((Double(max(b.width, b.height)) * percent / 100).rounded())
    guard pad > 0 else { return b }
    let w = b.width + pad * 2, h = b.height + pad * 2
    var data = [Float](repeating: 1, count: w * h * b.channels)
    for y in 0..<b.height {
        let src = y * b.width * b.channels, dst = ((y + pad) * w + pad) * b.channels
        data.replaceSubrange(dst..<(dst + b.width * b.channels), with: b.data[src..<(src + b.width * b.channels)])
    }
    return ImageBuffer(width: w, height: h, channels: b.channels, data: data)
}
func finished(_ b: ImageBuffer) -> ImageBuffer {      // crop, then resize, as asked on the command line
    var out = b
    if let c = cropArg?.split(separator: ",").compactMap({ Double($0) }), c.count == 4 { out = cropped(out, c) } else if cropArg != nil { die("--crop needs x,y,w,h") }
    if let e = outLongEdge, e > 0, max(out.width, out.height) > e {
        let k = Double(e) / Double(max(out.width, out.height))
        out = out.downscaled(toWidth: max(1, Int((Double(out.width) * k).rounded())), height: max(1, Int((Double(out.height) * k).rounded())))
    }
    return bordered(out, percent: border)
}
guard let outPath = value("-o") ?? (dump ? "dump.json" : nil) else { die("missing -o <output file>; see the header of main.swift or --list") }
guard dump || (args.count == 1 && !args[0].hasPrefix("-")) else { die("expected exactly one input file, got: \(args)") }
let input = URL(fileURLWithPath: args.first ?? "/")
let output = URL(fileURLWithPath: outPath)

let formats: [String: ExportFormat] = ["tiff": .tiff16, "tif": .tiff16, "png": .png16, "jpg": .jpeg, "jpeg": .jpeg, "heic": .heic]
guard let format = formats[output.pathExtension.lowercased()] ?? (tap != nil || dump ? .png16 : nil) else {
    die("unknown output extension '.\(output.pathExtension)'; use tiff, png, jpg or heic")
}
guard dump || FileManager.default.fileExists(atPath: input.path) else { die("no such file: \(input.path)") }

do {
    var params = try ParamsBuilder.createParams(filmProfile: film, printProfile: paper)
    let space: ExportColorSpace = p3 ? .displayP3 : .sRGB
    params.io.outputColorSpace = space.rawValue
    params.io.outputCCTFEncoding = true
    if let scannerName {
        guard let model = ScannerModel(rawValue: scannerName) else { die("unknown scanner '\(scannerName)'; use \(ScannerModel.allCases.map(\.rawValue).joined(separator: ", "))") }
        params.scanner = ScannerParams(scannerModel: model)
    }
    params.setDigitalScan(scan || params.film.isPositive) // reversal stocks are always scanned; also loads the scanner profile
    params.camera.autoExposure = false                    // exposure is set at RAW decode, as in the app
    params.settings.previewMode = false
    params.settings.useEnlargerLUT = true                 // the Metal backend always samples the 3D LUTs
    params.settings.useScannerLUT = true
    if let tap { params.taps.collect = tap }
    if noSpatial { params.debug.deactivateSpatialEffects = true }
    if noSurface { params.settings.applyHanatos2025AdaptationSurface = false }
    if let upsampling { params.settings.rgbToRawMethod = upsampling }
    if let filmMM { params.camera.filmFormatMM = filmMM }
    if noGrain { params.filmRender.grain.active = false }
    var rawParams = ProRAWDecodeParams()
    if let paramsFile {
        guard let root = try JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: paramsFile))) as? [String: Any] else { die("--params: not a JSON object") }
        let p = root["params"] as? [String: Any] ?? [:]
        params.filmRender = try patched(params.filmRender, p["film_render"])
        params.printRender = try patched(params.printRender, p["print_render"])
        params.camera = try patched(params.camera, p["camera"])
        params.enlarger = try patched(params.enlarger, p["enlarger"])
        params.scanner = try patched(params.scanner, p["scanner"])
        params.io = try patched(params.io, p["io"])
        params.settings = try patched(params.settings, p["settings"])
        rawParams = try patched(rawParams, root["raw"])
        finish = root["finish"] as? [String: Any] ?? [:]
        if let wb = root["wb"] as? [String: Any], let shot = try? ProRAWDecoder.inspect(url: input), let t = shot.asShotTemperature, let tint = shot.asShotTint {
            // white balance as a shift from as-shot, so one look can be reused across photos; RAW only
            rawParams.temperature = t + ((wb["temp"] as? NSNumber)?.doubleValue ?? 0)
            rawParams.tint = tint + ((wb["tint"] as? NSNumber)?.doubleValue ?? 0)
        }
        params.camera.autoExposure = false
    }
    if dump {
        let all: [String: Any] = ["film_render": try json(params.filmRender), "print_render": try json(params.printRender), "camera": try json(params.camera),
                                  "enlarger": try json(params.enlarger), "scanner": try json(params.scanner), "io": try json(params.io),
                                  "settings": try json(params.settings), "raw": try json(rawParams)]
        print(String(decoding: try JSONSerialization.data(withJSONObject: ["params": all], options: [.prettyPrinted, .sortedKeys]), as: UTF8.self))
        exit(0)
    }

    // Same decode path as the app: a DNG's embedded profile is applied when it has one, and
    // exposure is metered on a small zero-EV decode, then applied by the RAW decoder.
    let applier = DNGProfileApplier(profile: DNGProfileExtractor.extract(url: input), bypassFilm: false, params: rawParams)
    func decode(ev: Double, maxLongEdge: Int?, forMetering: Bool) throws -> (DecodedImageResult, ImageBuffer) {
        var raw = rawParams; raw.exposureEV = ev
        let d = try ProRAWDecoder.decode(url: input, params: applier?.decodeParams(raw) ?? raw, maxLongEdge: maxLongEdge,
                                         preferLatestDecoder: !forMetering, rawInDisplayP3: applier != nil || noFilm, forMetering: forMetering)
        return (d, try applier?.apply(to: d.buffer) ?? d.buffer)
    }
    var meteredEV = 0.0
    if !noAuto {
        let (m, image) = try decode(ev: 0, maxLongEdge: 256, forMetering: true)
        var meter = params
        meter.io.inputColorSpace = m.inputColorSpace
        meter.io.inputCCTFDecoding = false
        meteredEV = AutoExposure.measureAutoExposureEV(image: image, params: meter)
    }
    let clock = Date()
    let (decoded, buffer) = try decode(ev: meteredEV + ev, maxLongEdge: longEdge, forMetering: false)
    let tDecode = Date().timeIntervalSince(clock)
    params.io.inputColorSpace = decoded.inputColorSpace
    params.io.inputCCTFDecoding = decoded.inputCCTFDecoding
    params = ParamsBuilder.digestParams(params, applyStocksSpecifics: false)

    if noFilm {
        // RAW was decoded straight into Display P3; other inputs arrive in their own linear space.
        let p3Buffer = decoded.inputColorSpace == "Display P3" ? buffer : ImageBuffer(
            width: buffer.width, height: buffer.height, channels: buffer.channels,
            doubleData: ColorSpace.rgbToRGB(buffer.asDoubleArray(), from: decoded.inputColorSpace, to: "Display P3"))
        // the reference image only follows the straighten angle, so it lines up with the developed one
        let turned = toned(p3Buffer, finish.filter { $0.key == "angle" })
        try ImageExporter.exportFile(buffer: finished(turned), to: output, options: ExportOptions(
            format: format, colorSpace: .displayP3, isDisplayEncoded: false, quality: quality, metadata: decoded.metadata))
        print("\(output.path): decoded RAW only, \(buffer.width)x\(buffer.height) Display P3, metered EV \(String(format: "%+.2f", meteredEV))")
        exit(0)
    }
    let backend: any SimulationBackend = cpu ? SimulationPipeline(params: params) : MetalSimulationBackend.shared
    let result = try await backend.simulate(image: buffer, params: params)
    if tap != nil {
        try result.image.data.withUnsafeBufferPointer { Data(buffer: $0) }.write(to: output)
        print("\(output.path): tap \(tap!), Float32 \(result.image.width)x\(result.image.height)x\(result.image.channels)")
        exit(0)
    }
    let image = finished(toned(result.image, finish))
    try ImageExporter.exportFile(
        buffer: image, to: output,
        options: ExportOptions(format: format, colorSpace: space, isDisplayEncoded: true, quality: quality, metadata: decoded.metadata)
    )
    let m = decoded.metadata
    print("""
    \(input.lastPathComponent): \(decoded.kind.rawValue), \(m.cameraModel ?? "?"), native \(decoded.nativeWidth)x\(decoded.nativeHeight), input \(decoded.inputColorSpace)
    \(film) -> \(params.io.scanFilm ? "scan" : paper), backend \(result.backendName), metered EV \(noAuto ? "off" : String(format: "%+.2f", meteredEV)), DNG profile \(applier == nil ? "none" : "applied")
    \(output.path): \(image.width)x\(image.height) \(space.rawValue), decode \(String(format: "%.1f", tDecode))s, film \(String(format: "%.1f", result.totalElapsedTime))s
    """)
} catch {
    die("\(error.localizedDescription)")
}
