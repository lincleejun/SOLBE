// solbe-film: develop one image through the film engine on macOS.
//   solbe-film in.ARW -o out.tiff [--film kodak_portra_400] [--print kodak_portra_endura | --scan] [--scanner hs1800|sp3000|flextight_x5|drum]
//              [--ev 0.3] [--no-auto-exposure] [--no-grain] [--film-mm 60] [--long-edge 3000] [--p3] [--quality 0.94]
//              [--upsampling hanatos2025|mallett2019] [--no-adaptation-surface] [--cpu] [--no-spatial] [--tap cmy_film] [--no-film]
//   solbe-film --list
// Output format follows the extension of -o: .tiff/.tif (16-bit), .png (16-bit), .jpg, .heic.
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
guard let outPath = value("-o") else { die("missing -o <output file>; see the header of main.swift or --list") }
guard args.count == 1, !args[0].hasPrefix("-") else { die("expected exactly one input file, got: \(args)") }
let input = URL(fileURLWithPath: args[0])
let output = URL(fileURLWithPath: outPath)

let formats: [String: ExportFormat] = ["tiff": .tiff16, "tif": .tiff16, "png": .png16, "jpg": .jpeg, "jpeg": .jpeg, "heic": .heic]
guard let format = formats[output.pathExtension.lowercased()] ?? (tap != nil ? .png16 : nil) else {
    die("unknown output extension '.\(output.pathExtension)'; use tiff, png, jpg or heic")
}
guard FileManager.default.fileExists(atPath: input.path) else { die("no such file: \(input.path)") }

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

    // Same decode path as the app: a DNG's embedded profile is applied when it has one, and
    // exposure is metered on a small zero-EV decode, then applied by the RAW decoder.
    let applier = DNGProfileApplier(profile: DNGProfileExtractor.extract(url: input), bypassFilm: false, params: ProRAWDecodeParams())
    func decode(ev: Double, maxLongEdge: Int?, forMetering: Bool) throws -> (DecodedImageResult, ImageBuffer) {
        let raw = ProRAWDecodeParams(exposureEV: ev)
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
        try ImageExporter.exportFile(buffer: p3Buffer, to: output, options: ExportOptions(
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
    try ImageExporter.exportFile(
        buffer: result.image, to: output,
        options: ExportOptions(format: format, colorSpace: space, isDisplayEncoded: true, quality: quality, metadata: decoded.metadata)
    )
    let m = decoded.metadata
    print("""
    \(input.lastPathComponent): \(decoded.kind.rawValue), \(m.cameraModel ?? "?"), native \(decoded.nativeWidth)x\(decoded.nativeHeight), input \(decoded.inputColorSpace)
    \(film) -> \(params.io.scanFilm ? "scan" : paper), backend \(result.backendName), metered EV \(noAuto ? "off" : String(format: "%+.2f", meteredEV)), DNG profile \(applier == nil ? "none" : "applied")
    \(output.path): \(result.image.width)x\(result.image.height) \(space.rawValue), decode \(String(format: "%.1f", tDecode))s, film \(String(format: "%.1f", result.totalElapsedTime))s
    """)
} catch {
    die("\(error.localizedDescription)")
}
