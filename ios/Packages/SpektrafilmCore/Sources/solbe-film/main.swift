// solbe-film: develop one image through the film engine on macOS.
//   solbe-film in.ARW -o out.tiff [--film kodak_portra_400] [--print kodak_portra_endura | --scan] [--scanner hs1800|sp3000|flextight_x5|drum]
//              [--ev 0.3] [--no-auto-exposure] [--no-grain] [--film-mm 60] [--long-edge 3000] [--p3] [--quality 0.94]
//              [--upsampling hanatos2025|mallett2019] [--no-adaptation-surface] [--cpu] [--no-spatial] [--tap cmy_film] [--no-film [--float [--toe 0.008]]]
//              [--params patch.json] [--trim 18] [--dodge masks.json] [--crop x,y,w,h] [--out-long-edge 3000] [--border 4]
//   solbe-film finished.tiff -o out.jpg --finish [--crop x,y,w,h] [--out-long-edge 3000] [--border 4] [--quality 0.94] [--meta original.ARW]
//   solbe-film in.RAF -o out.tiff --lut FLog2_to_PROVIA.cube [--ev 1] [--no-auto-exposure] [--long-edge ...] [--crop ...]   a Film Simulation LUT in place of a film (Lut.swift)
//   solbe-film --dump-params [--film ...] [--print ... | --scan] [--scanner ...]
//   solbe-film in.ARW --neutral-at x,y      the white balance that makes that spot neutral, as JSON; x,y are fractions of the upright frame from the top left
//   solbe-film --serve                       the --no-film --float decode kept alive: one JSON request per line on stdin (Serve.swift)
//   solbe-film --list
// Output format follows the extension of -o: .tiff/.tif (16-bit), .png (16-bit), .jpg, .heic.
import CoreImage
import Foundation
import SpektrafilmCore

// Arguments.swift reads the command line, ParamsPatch.swift applies --params, Finish.swift is the tone stage on the
// finished picture, Frame.swift crops, resizes and adds the border. This file is the run from input to output.
var args = Arguments()

let repo = ProfileRepository.shared
if args.flag("--list") {
    print("films:")
    for s in repo.filmSummaries { print("  \(s.stock)\t\(s.name)\t\(s.type)") }
    print("papers:")
    for s in repo.printSummaries { print("  \(s.stock)\t\(s.name)") }
    exit(0)
}

if args.flag("--serve") { do { try serve() } catch { die("\(error.localizedDescription)") } }

let film = args.value("--film") ?? "kodak_portra_400"
let paper = args.value("--print") ?? "kodak_portra_endura"
let scan = args.flag("--scan")
let scannerName = args.value("--scanner")
let ev = args.number("--ev") ?? 0
let noAuto = args.flag("--no-auto-exposure")
let noGrain = args.flag("--no-grain")
let filmMM = args.number("--film-mm")   // long side of the film frame; larger = finer grain (default 35)
let longEdge = args.number("--long-edge").map { Int($0) }
let p3 = args.flag("--p3")
let upsampling = args.value("--upsampling")
let noSurface = args.flag("--no-adaptation-surface")   // upstream spektrafilm default
let cpu = args.flag("--cpu")             // CPU reference pipeline instead of Metal (slow)
let noSpatial = args.flag("--no-spatial") // no blur, scatter or halation, so flat patches can be compared with upstream Python
let tap = args.value("--tap")           // collect a pipeline tap (e.g. cmy_film) and write raw Float32 to -o, for diagnosis
let lutFile = args.value("--lut")        // an F-Log2 Film Simulation LUT (.cube) develops the decoded picture; no film
let noFilm = args.flag("--no-film") || lutFile != nil      // write the decoded picture without a film: the reference image, and with --float the input of another developer
let float = args.flag("--float")         // with --no-film and a .tiff output: 16-bit float, linear Display P3, highlights above 1 kept
let toe = args.number("--toe") ?? 0       // with --float: a soft black point in the hand-off's own units (see toed in Frame.swift)
let finishOnly = args.flag("--finish")   // the input is a finished picture: only crop, resize, add the border and encode it, in the colour space it has
let metaFrom = args.value("--meta")      // with --finish: the file whose EXIF the result carries (the original; the finished picture has none)
let quality = args.number("--quality") ?? 0.94
let paramsFile = args.value("--params")   // JSON {"params": {"film_render": {...}, ...}, "raw": {...}, "wb": {"temp": 300, "tint": 5}} merged onto the defaults
let trim = args.number("--trim") ?? 0     // pixels of the full-size frame to cut from every edge right after decode (DxO DNGs fade to black there)
let dodgeFile = args.value("--dodge")    // local exposure before the film: a JSON list of masks (Dodge.swift)
let cropArg = args.value("--crop")        // x,y,w,h as fractions of the output, applied after the film stage
let outLongEdge = args.number("--out-long-edge").map { Int($0) }   // resize the result; unlike --long-edge the film still sees every pixel
let dump = args.flag("--dump-params")
let border = args.number("--border") ?? 0   // white border, percent of the long edge, added last
if let at = args.value("--neutral-at") {   // a white-balance picker: Apple's decoder is asked what makes the spot neutral (five samples round it, averaged); nothing is written
    let p = at.split(separator: ",").compactMap { Double($0) }
    guard p.count == 2, let file = args.rest.first, let f = CIRAWFilter(imageURL: URL(fileURLWithPath: file)), let e = f.outputImage?.extent else { die("--neutral-at x,y needs one RAW file") }
    let (t0, i0) = (Double(f.neutralTemperature), Double(f.neutralTint)); var t = 0.0, i = 0.0; let r = 0.004 * max(e.width, e.height)
    for (dx, dy) in [(0.0, 0.0), (r, 0.0), (-r, 0.0), (0.0, r), (0.0, -r)] {
        f.neutralLocation = CGPoint(x: e.minX + p[0] * e.width + dx, y: e.minY + (1 - p[1]) * e.height + dy)      // Core Image counts from the bottom left
        t += Double(f.neutralTemperature) / 5; i += Double(f.neutralTint) / 5
    }
    print("{\"temp\": \(t), \"tint\": \(i), \"asShotTemp\": \(t0), \"asShotTint\": \(i0)}")
    exit(0)
}
var finish: [String: Any] = [:]         // from --params {"finish": {...}}: tone work on the finished picture
guard let outPath = args.value("-o") ?? (dump ? "dump.json" : nil) else { die("missing -o <output file>; see the header of main.swift or --list") }
guard dump || (args.rest.count == 1 && !args.rest[0].hasPrefix("-")) else { die("expected exactly one input file, got: \(args.rest)") }
let input = URL(fileURLWithPath: args.rest.first ?? "/")
let output = URL(fileURLWithPath: outPath)

let formats: [String: ExportFormat] = ["tiff": .tiff16, "tif": .tiff16, "png": .png16, "jpg": .jpeg, "jpeg": .jpeg, "heic": .heic]
guard let format = formats[output.pathExtension.lowercased()] ?? (tap != nil || dump ? .png16 : nil) else {
    die("unknown output extension '.\(output.pathExtension)'; use tiff, png, jpg or heic")
}
guard dump || FileManager.default.fileExists(atPath: input.path) else { die("no such file: \(input.path)") }
if finishOnly {
    finishFile(input, to: output, type: format.utType, crop: cropArg, outLongEdge: outLongEdge, border: border, quality: quality, metaFrom: metaFrom)
    exit(0)
}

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
    if let paramsFile { finish = try applyParamsFile(paramsFile, to: &params, raw: &rawParams, input: input) }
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
        let image = try applier?.apply(to: d.buffer) ?? d.buffer
        guard trim > 0 else { return (d, image) }
        // as fractions of the full-size frame, so a small preview and the export cut the same picture area
        let tx = trim / Double(d.nativeWidth), ty = trim / Double(d.nativeHeight)
        guard tx < 0.25, ty < 0.25 else { die("--trim \(trim) is too much for a \(d.nativeWidth)x\(d.nativeHeight) frame") }
        return (d, cropped(image, [tx, ty, 1 - 2 * tx, 1 - 2 * ty]))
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
    var (decoded, buffer) = try decode(ev: meteredEV + ev, maxLongEdge: longEdge, forMetering: false)
    if let dodgeFile { buffer = dodged(buffer, dodgeFile) }
    let tDecode = Date().timeIntervalSince(clock)
    params.io.inputColorSpace = decoded.inputColorSpace
    params.io.inputCCTFDecoding = decoded.inputCCTFDecoding
    params = ParamsBuilder.digestParams(params, applyStocksSpecifics: false)

    if noFilm {
        // RAW was decoded straight into Display P3; other inputs arrive in their own linear space.
        let p3Buffer = decoded.inputColorSpace == "Display P3" ? buffer : ImageBuffer(
            width: buffer.width, height: buffer.height, channels: buffer.channels,
            doubleData: ColorSpace.rgbToRGB(buffer.asDoubleArray(), from: decoded.inputColorSpace, to: "Display P3"))
        if let lutFile {       // the LUT's picture is finished and BT.709: it is written as sRGB, which is what matched the camera's JPEG
            let image = finished(toned(filmSimulated(p3Buffer, lut: lutFile), finish), crop: cropArg, outLongEdge: outLongEdge, border: border)
            try ImageExporter.exportFile(buffer: image, to: output, options: ExportOptions(
                format: format, colorSpace: .sRGB, isDisplayEncoded: true, quality: quality, metadata: decoded.metadata))
            print("\(output.path): \(URL(fileURLWithPath: lutFile).lastPathComponent), \(image.width)x\(image.height) sRGB, metered EV \(noAuto ? "off" : String(format: "%+.2f", meteredEV))")
            exit(0)
        }
        if float {
            guard format == .tiff16 else { die("--float needs a .tiff output") }
            try writeFloatTIFF(toe > 0 ? toed(p3Buffer, toe) : p3Buffer, to: output)
            print("\(output.path): decoded only, \(buffer.width)x\(buffer.height) linear Display P3, 16-bit float")
            exit(0)
        }
        // the reference image only follows the straighten angle, so it lines up with the developed one
        let turned = toned(p3Buffer, finish.filter { $0.key == "angle" })
        try ImageExporter.exportFile(buffer: finished(turned, crop: cropArg, outLongEdge: outLongEdge, border: border), to: output, options: ExportOptions(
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
    let image = finished(toned(result.image, finish), crop: cropArg, outLongEdge: outLongEdge, border: border)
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
