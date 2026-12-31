// The frame of the result: --crop, --out-long-edge and --border, applied in that order after the finishing stage.
import Foundation
import SpektrafilmCore

func cropped(_ b: ImageBuffer, _ r: [Double]) -> ImageBuffer {
    let x = min(max(Int((r[0] * Double(b.width)).rounded()), 0), b.width - 1), y = min(max(Int((r[1] * Double(b.height)).rounded()), 0), b.height - 1)
    let w = min(max(Int((r[2] * Double(b.width)).rounded()), 1), b.width - x), h = min(max(Int((r[3] * Double(b.height)).rounded()), 1), b.height - y)
    var data = [Float](); data.reserveCapacity(w * h * b.channels)
    for row in y..<(y + h) { let i = (row * b.width + x) * b.channels; data.append(contentsOf: b.data[i..<(i + w * b.channels)]) }
    return ImageBuffer(width: w, height: h, channels: b.channels, data: data)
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
/// Crop, then resize, then border, as asked on the command line.
func finished(_ b: ImageBuffer, crop cropArg: String?, outLongEdge: Int?, border: Double) -> ImageBuffer {
    var out = b
    if let c = cropArg?.split(separator: ",").compactMap({ Double($0) }), c.count == 4 { out = cropped(out, c) } else if cropArg != nil { die("--crop needs x,y,w,h") }
    if let e = outLongEdge, e > 0, max(out.width, out.height) > e {
        let k = Double(e) / Double(max(out.width, out.height))
        out = out.downscaled(toWidth: max(1, Int((Double(out.width) * k).rounded())), height: max(1, Int((Double(out.height) * k).rounded())))
    }
    return bordered(out, percent: border)
}
