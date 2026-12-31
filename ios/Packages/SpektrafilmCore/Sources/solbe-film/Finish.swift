// The finishing stage: tone and colour work on the developed picture, after the film engine and before crop, resize and border.
// Its settings come from --params {"finish": {...}}; a new finishing control is a key read here.
import CoreImage
import Foundation
import SpektrafilmCore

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
