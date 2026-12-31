// The frame of the result: --crop, --out-long-edge and --border, applied in that order after the finishing stage.
import CoreGraphics
import Foundation
import ImageIO
import SpektrafilmCore
import UniformTypeIdentifiers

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

/// --toe t: a black point for the hand-off that cuts nothing off. Brightness Y (the mean of the channels) becomes Y - t + t * exp(-Y / t):
/// from about 3 t up that is Y - t, which is what the RAW decoder's shadow bias does to the whole picture, and below that the values
/// are pressed together but stay apart and above zero, so a later lift still finds them (the bias leaves them negative: exact black
/// at any exposure). The channels are scaled together, so a colour keeps its hue. Meant for a decode with the shadow bias at 0.
func toed(_ b: ImageBuffer, _ toe: Double) -> ImageBuffer {
    guard b.channels >= 3 else { return b }
    var data = b.data
    for i in stride(from: 0, to: data.count, by: b.channels) {
        let y = (Double(data[i]) + Double(data[i + 1]) + Double(data[i + 2])) / 3
        let k = y > 0 ? Float((y - toe + toe * exp(-y / toe)) / y) : 0
        for c in 0..<3 { data[i + c] *= k }
    }
    return ImageBuffer(width: b.width, height: b.height, channels: b.channels, data: data)
}

/// --float: the linear picture as a 16-bit float TIFF in linear Display P3, values above 1 kept. This is how a decoded
/// RAW is handed to another developer (LightCraft) as scene light; the integer formats would clip its highlights at 1.
/// Half floats: 11 bits of mantissa at every brightness, and half the bytes of 32-bit (a 33 MP frame is 200 MB).
func writeFloatTIFF(_ b: ImageBuffer, to url: URL) throws {
    var half = [Float16](repeating: 0, count: b.width * b.height * 3)
    for i in 0..<b.width * b.height { for c in 0..<3 { half[i * 3 + c] = Float16(b.data[i * b.channels + min(c, b.channels - 1)]) } }
    let info = CGBitmapInfo(rawValue: CGImageAlphaInfo.none.rawValue | CGBitmapInfo.floatComponents.rawValue | CGBitmapInfo.byteOrder16Little.rawValue)
    guard let space = CGColorSpace(name: CGColorSpace.extendedLinearDisplayP3),
          let provider = CGDataProvider(data: half.withUnsafeBufferPointer { Data(buffer: $0) } as CFData),
          let image = CGImage(width: b.width, height: b.height, bitsPerComponent: 16, bitsPerPixel: 48, bytesPerRow: b.width * 6, space: space,
                              bitmapInfo: info, provider: provider, decode: nil, shouldInterpolate: false, intent: .defaultIntent),
          let dest = CGImageDestinationCreateWithURL(url as CFURL, UTType.tiff.identifier as CFString, 1, nil) else { die("could not make a float TIFF") }
    CGImageDestinationAddImage(dest, image, nil)
    guard CGImageDestinationFinalize(dest) else { die("could not write \(url.path)") }
}

/// --finish: the input is a finished picture (LightCraft's 16-bit TIFF). Cut the crop out of it, resize, add the white border and
/// encode, in Core Graphics on the file's own pixels and in its own colour space. The crop is the same pixels as that part of the
/// whole; nothing is resampled unless a size or a border is asked for. (The float pipeline above takes 12 s to read a 30 MP TIFF.)
func finishFile(_ input: URL, to output: URL, type: UTType, crop cropArg: String?, outLongEdge: Int?, border: Double, quality: Double, metaFrom: String?) {
    guard let source = CGImageSourceCreateWithURL(input as CFURL, nil), var image = CGImageSourceCreateImageAtIndex(source, 0, nil) else { die("cannot read \(input.path)") }
    if let c = cropArg?.split(separator: ",").compactMap({ Double($0) }), c.count == 4 {
        let x = min(max(Int((c[0] * Double(image.width)).rounded()), 0), image.width - 1), y = min(max(Int((c[1] * Double(image.height)).rounded()), 0), image.height - 1)
        let w = min(max(Int((c[2] * Double(image.width)).rounded()), 1), image.width - x), h = min(max(Int((c[3] * Double(image.height)).rounded()), 1), image.height - y)
        guard let cut = image.cropping(to: CGRect(x: x, y: y, width: w, height: h)) else { die("--crop \(cropArg!) does not fit the picture") }
        image = cut
    } else if cropArg != nil { die("--crop needs x,y,w,h") }
    var w = image.width, h = image.height
    if let e = outLongEdge, e > 0, max(w, h) > e {
        let k = Double(e) / Double(max(w, h))
        (w, h) = (max(1, Int((Double(w) * k).rounded())), max(1, Int((Double(h) * k).rounded())))
    }
    let pad = Int((Double(max(w, h)) * border / 100).rounded())
    if w != image.width || pad > 0 {
        let info = CGImageAlphaInfo.noneSkipLast.rawValue | CGBitmapInfo.byteOrder16Little.rawValue
        guard let space = image.colorSpace ?? CGColorSpace(name: CGColorSpace.sRGB),
              let page = CGContext(data: nil, width: w + pad * 2, height: h + pad * 2, bitsPerComponent: 16, bytesPerRow: 0, space: space, bitmapInfo: info) else { die("cannot resize \(input.path)") }
        page.setFillColor(CGColor(gray: 1, alpha: 1)); page.fill(CGRect(x: 0, y: 0, width: w + pad * 2, height: h + pad * 2))
        page.interpolationQuality = .high
        page.draw(image, in: CGRect(x: pad, y: pad, width: w, height: h))
        guard let drawn = page.makeImage() else { die("cannot resize \(input.path)") }
        image = drawn
    }
    var properties: [CFString: Any] = [kCGImageDestinationLossyCompressionQuality: quality]
    if let metaFrom, let original = CGImageSourceCreateWithURL(URL(fileURLWithPath: metaFrom) as CFURL, nil),
       let all = CGImageSourceCopyPropertiesAtIndex(original, 0, nil) as? [CFString: Any] {
        // what the camera wrote, without its orientation: the finished picture is already upright
        for key in [kCGImagePropertyExifDictionary, kCGImagePropertyGPSDictionary, kCGImagePropertyExifAuxDictionary] { properties[key] = all[key] }
        if var tiff = all[kCGImagePropertyTIFFDictionary] as? [CFString: Any] { tiff[kCGImagePropertyTIFFOrientation] = nil; properties[kCGImagePropertyTIFFDictionary] = tiff }
    }
    guard let dest = CGImageDestinationCreateWithURL(output as CFURL, type.identifier as CFString, 1, nil) else { die("cannot write \(output.path)") }
    CGImageDestinationAddImage(dest, image, properties as CFDictionary)
    guard CGImageDestinationFinalize(dest) else { die("could not write \(output.path)") }
    print("\(output.path): finished picture, \(image.width)x\(image.height)")
}
