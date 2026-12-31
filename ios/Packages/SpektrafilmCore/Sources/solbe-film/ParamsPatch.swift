// --params: a JSON patch merged onto the defaults of a stock.
//   {"params": {"film_render": {...}, "camera": {...}, ...}, "raw": {...}, "wb": {"temp": 300, "tint": 5}, "finish": {...}}
// "params" patches the film engine, "raw" and "wb" the RAW decode, "finish" is handed back for Finish.swift.
// "raw" keys are those of ProRAWDecodeParams, e.g. colorNoiseReduction, luminanceNoiseReduction (0...1; the older
// noiseReduction sets both when they are absent), shadowBias, saturation, vibrance.
import Foundation
import SpektrafilmCore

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

/// Applies the file to the engine and decode parameters and returns its "finish" section.
func applyParamsFile(_ paramsFile: String, to params: inout RuntimePhotoParams, raw rawParams: inout ProRAWDecodeParams, input: URL) throws -> [String: Any] {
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
    if let wb = root["wb"] as? [String: Any], let shot = try? ProRAWDecoder.inspect(url: input), let t = shot.asShotTemperature, let tint = shot.asShotTint {
        // white balance as a shift from as-shot, so one look can be reused across photos; RAW only
        rawParams.temperature = t + ((wb["temp"] as? NSNumber)?.doubleValue ?? 0)
        rawParams.tint = tint + ((wb["tint"] as? NSNumber)?.doubleValue ?? 0)
    }
    params.camera.autoExposure = false
    return root["finish"] as? [String: Any] ?? [:]
}
