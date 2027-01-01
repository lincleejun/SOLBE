// solbe-film --serve: the hand-off decode (what --no-film --float --no-auto-exposure does) in a process that stays alive.
// A fresh process spends most of its half second on starting Core Image (context, shaders) before it decodes; kept alive,
// a white balance or noise reduction change is the decode alone. One JSON object per line on stdin:
//   {"input": "a.ARW", "output": "a.tiff", "ev": 0.85, "longEdge": 1800, "trim": 0, "toe": 0.009, "params": "patch.json"}
// (longEdge 0 or absent = full size; params as --params, of which raw and wb matter here) and one line back for each:
//   {"ok": true, "width": 1800, "height": 1200, "seconds": 0.12}   or   {"error": "..."}
// The file written is the same as the one-shot command's, bit for bit (the selftest compares them).
import Foundation
import SpektrafilmCore

private struct Request: Decodable { var input: String, output: String, ev: Double?, longEdge: Int?, trim: Double?, toe: Double?, params: String? }

func handoff(input: URL, output: URL, ev: Double, longEdge: Int?, trim: Double, toe: Double, paramsFile: String?, base: RuntimePhotoParams) throws -> (Int, Int) {
    var params = base, rawParams = ProRAWDecodeParams()
    if let paramsFile { _ = try applyParamsFile(paramsFile, to: &params, raw: &rawParams, input: input) }
    let applier = DNGProfileApplier(profile: DNGProfileExtractor.extract(url: input), bypassFilm: false, params: rawParams)
    rawParams.exposureEV = ev
    let d = try ProRAWDecoder.decode(url: input, params: applier?.decodeParams(rawParams) ?? rawParams, maxLongEdge: longEdge, preferLatestDecoder: true, rawInDisplayP3: true, forMetering: false)
    var image = try applier?.apply(to: d.buffer) ?? d.buffer
    if trim > 0 {
        let tx = trim / Double(d.nativeWidth), ty = trim / Double(d.nativeHeight)
        guard tx < 0.25, ty < 0.25 else { throw NSError(domain: "solbe-film", code: 1, userInfo: [NSLocalizedDescriptionKey: "--trim \(trim) is too much for a \(d.nativeWidth)x\(d.nativeHeight) frame"]) }
        image = cropped(image, [tx, ty, 1 - 2 * tx, 1 - 2 * ty])
    }
    if d.inputColorSpace != "Display P3" {
        image = ImageBuffer(width: image.width, height: image.height, channels: image.channels, doubleData: ColorSpace.rgbToRGB(image.asDoubleArray(), from: d.inputColorSpace, to: "Display P3"))
    }
    try writeFloatTIFF(toe > 0 ? toed(image, toe) : image, to: output)
    return (image.width, image.height)
}

func serve() throws -> Never {
    let base = try ParamsBuilder.createParams(filmProfile: "kodak_portra_400", printProfile: "kodak_portra_endura")       // only its raw and wb parts are used
    func answer(_ o: [String: Any]) { print(String(decoding: try! JSONSerialization.data(withJSONObject: o, options: [.withoutEscapingSlashes]), as: UTF8.self)); fflush(stdout) }
    while let line = readLine() {
        autoreleasepool {
            let t = Date()
            do {
                let r = try JSONDecoder().decode(Request.self, from: Data(line.utf8))
                let (w, h) = try handoff(input: URL(fileURLWithPath: r.input), output: URL(fileURLWithPath: r.output), ev: r.ev ?? 0, longEdge: (r.longEdge ?? 0) > 0 ? r.longEdge : nil,
                                         trim: r.trim ?? 0, toe: r.toe ?? 0, paramsFile: r.params, base: base)
                answer(["ok": true, "width": w, "height": h, "seconds": (Date().timeIntervalSince(t) * 1000).rounded() / 1000])
            } catch { answer(["error": error.localizedDescription]) }
        }
    }
    exit(0)
}
