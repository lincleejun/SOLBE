import CoreGraphics
import CoreImage
import Foundation
import ImageIO
import Metal
import UniformTypeIdentifiers
import XCTest
@testable import SpektrafilmCore

final class ProRAWAndExportTests: XCTestCase {

    func testFilmAspectRatioCrop() throws {
        XCTAssertEqual(FilmAspectRatio.closest(width: 4032, height: 3024), .threeFour)
        XCTAssertEqual(FilmAspectRatio.closest(width: 3024, height: 4032), .threeFour)
        XCTAssertEqual(FilmAspectRatio.closest(width: 1920, height: 1080), .sixteenNine)

        let landscape = ImageBuffer(width: 8, height: 6, channels: 1, data: (0..<48).map { Float($0) })
        XCTAssertEqual(landscape.cropped(to: .threeFour), landscape)
        let croppedSquare = landscape.cropped(to: .square)
        XCTAssertEqual(croppedSquare.width, 6)
        XCTAssertEqual(croppedSquare.height, 6)
        XCTAssertEqual(Array(croppedSquare.data.prefix(6)), [1, 2, 3, 4, 5, 6])

        let portrait = ImageBuffer(width: 6, height: 8, channels: 1, data: (0..<48).map { Float($0) })
        let croppedPortrait = portrait.cropped(to: .twoThree)
        XCTAssertEqual(croppedPortrait.width, 5)
        XCTAssertEqual(croppedPortrait.height, 8)
        let croppedWide = portrait.cropped(to: .sixSeven)
        XCTAssertEqual(croppedWide.width, 6)
        XCTAssertEqual(croppedWide.height, 7)
    }

    private func repoRootURL() -> URL {
        // Tests/SpektrafilmCoreTests/ProRAWAndExportTests.swift -> repo root is 5 levels up
        URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent() // SpektrafilmCoreTests
            .deletingLastPathComponent() // Tests
            .deletingLastPathComponent() // SpektrafilmCore
            .deletingLastPathComponent() // Packages
            .deletingLastPathComponent() // ios
            .deletingLastPathComponent() // workspace root
            .appendingPathComponent("spektrafilm-0.3.3") // Python reference repo (holds img/test fixtures)
    }

    private func makeSynthetic16BitLinearTIFFData(width: Int = 32, height: Int = 24, orientation: Int = 1) throws -> Data {
        var pixels = [UInt16](repeating: 0, count: width * height * 4)
        for y in 0..<height {
            for x in 0..<width {
                let idx = (y * width + x) * 4
                let r = Double(x) / Double(max(width - 1, 1))
                let g = Double(y) / Double(max(height - 1, 1))
                let b = 0.25
                pixels[idx]     = UInt16((r * 65535.0).rounded())
                pixels[idx + 1] = UInt16((g * 65535.0).rounded())
                pixels[idx + 2] = UInt16((b * 65535.0).rounded())
                pixels[idx + 3] = 65535
            }
        }
        let colorSpace = try XCTUnwrap(CGColorSpace(name: CGColorSpace.linearSRGB))
        let data = pixels.withUnsafeBytes { Data($0) }
        let provider = try XCTUnwrap(CGDataProvider(data: data as CFData))
        let bitmapInfo = CGBitmapInfo(rawValue: CGImageAlphaInfo.premultipliedLast.rawValue | CGBitmapInfo.byteOrder16Little.rawValue)
        let cgImage = try XCTUnwrap(CGImage(
            width: width,
            height: height,
            bitsPerComponent: 16,
            bitsPerPixel: 64,
            bytesPerRow: width * 8,
            space: colorSpace,
            bitmapInfo: bitmapInfo,
            provider: provider,
            decode: nil,
            shouldInterpolate: false,
            intent: .defaultIntent
        ))

        let out = NSMutableData()
        let dest = try XCTUnwrap(CGImageDestinationCreateWithData(out, UTType.tiff.identifier as CFString, 1, nil))
        let tiffProps: [String: Any] = [
            kCGImagePropertyTIFFMake as String: "Apple",
            kCGImagePropertyTIFFModel as String: "iPhone 16 Pro",
        ]
        let exifProps: [String: Any] = [
            kCGImagePropertyExifLensMake as String: "Apple",
            kCGImagePropertyExifLensModel as String: "iPhone 16 Pro back triple camera 6.765mm f/1.78",
            kCGImagePropertyExifFocalLength as String: 6.765,
            kCGImagePropertyExifFNumber as String: 1.78,
            kCGImagePropertyExifISOSpeedRatings as String: [100],
            kCGImagePropertyExifExposureTime as String: 0.01,
            kCGImagePropertyExifDateTimeOriginal as String: "2026:11:24 12:34:56",
        ]
        let props: [String: Any] = [
            kCGImagePropertyTIFFDictionary as String: tiffProps,
            kCGImagePropertyExifDictionary as String: exifProps,
            kCGImagePropertyOrientation as String: orientation,
        ]
        CGImageDestinationAddImage(dest, cgImage, props as CFDictionary)
        XCTAssertTrue(CGImageDestinationFinalize(dest))
        return out as Data
    }

    func testProRAWDecodeDefaultsAndPortraitLeaves32BitLinearTIFF() throws {
        let defaults = ProRAWDecodeParams()
        XCTAssertEqual(defaults.localToneMapAmount, 0.0)
        XCTAssertEqual(defaults.boostAmount, 0.0)
        XCTAssertEqual(defaults.boostShadowAmount, 0.0)
        XCTAssertEqual(defaults.isGamutMappingEnabled, false)
        XCTAssertNil(defaults.temperature)
        XCTAssertNil(defaults.tint)

        let tiffURL = repoRootURL()
            .appendingPathComponent("img/test/portrait_leaves_32bit_linear_prophoto_rgb.tif")
        try XCTSkipIf(!FileManager.default.fileExists(atPath: tiffURL.path), "Test TIFF fixture missing at \(tiffURL.path)")

        let inspection = try ProRAWDecoder.inspect(url: tiffURL)
        XCTAssertEqual(inspection.kind, .standard)
        XCTAssertFalse(inspection.isLocalToneMapSupported)
        XCTAssertGreaterThan(inspection.nativeWidth, 0)
        XCTAssertGreaterThan(inspection.nativeHeight, 0)

        let decodedFull = try ProRAWDecoder.decode(url: tiffURL, maxLongEdge: 256)
        XCTAssertEqual(decodedFull.inputColorSpace, "ITU-R BT.2020")
        XCTAssertFalse(decodedFull.inputCCTFDecoding)
        XCTAssertFalse(decodedFull.isLocalToneMapSupported)
        XCTAssertEqual(max(decodedFull.buffer.width, decodedFull.buffer.height), 256)
        XCTAssertEqual(decodedFull.buffer.channels, 3)
        XCTAssertTrue(decodedFull.buffer.data.allSatisfy(\.isFinite))
        // Linear image should have values > 0 and reasonable dynamic range
        let maxVal = decodedFull.buffer.data.max() ?? 0
        XCTAssertGreaterThan(maxVal, 0.05)

    }

    func testGeneratedChartDecoding() throws {
        let sampleURL = try XCTUnwrap(SpektrafilmResourceLocator.sampleChartURL)
        try FileManager.default.removeItem(at: sampleURL)
        XCTAssertEqual(SpektrafilmResourceLocator.sampleChartURL, sampleURL)
        let decodedSample = try ProRAWDecoder.decode(url: sampleURL, maxLongEdge: 320)
        XCTAssertEqual(decodedSample.kind, .standard)
        XCTAssertFalse(decodedSample.isLocalToneMapSupported)
        XCTAssertEqual(max(decodedSample.buffer.width, decodedSample.buffer.height), 320)
        XCTAssertTrue(decodedSample.buffer.data.allSatisfy(\.isFinite))
    }

    func testSyntheticLinearTIFFMetadataExtractionAndDecoding() throws {
        let tiffData = try makeSynthetic16BitLinearTIFFData(width: 32, height: 24)
        let inspection = try ProRAWDecoder.inspect(data: tiffData, utType: .tiff)
        XCTAssertEqual(inspection.nativeWidth, 32)
        XCTAssertEqual(inspection.nativeHeight, 24)
        XCTAssertFalse(inspection.isLocalToneMapSupported)
        XCTAssertEqual(inspection.metadata.cameraMake, "Apple")
        XCTAssertEqual(inspection.metadata.cameraModel, "iPhone 16 Pro")
        XCTAssertEqual(inspection.metadata.isoSpeed, 100)
        XCTAssertEqual(inspection.metadata.dateTimeOriginal, "2026:11:24 12:34:56")
        XCTAssertEqual(inspection.metadata.focalLength ?? 0, 6.765, accuracy: 1e-3)

        let decoded = try ProRAWDecoder.decode(data: tiffData, utType: .tiff)
        XCTAssertEqual(decoded.buffer.width, 32)
        XCTAssertEqual(decoded.buffer.height, 24)
        XCTAssertEqual(decoded.buffer.data.count, 32 * 24 * 3, "In-place RGBA->RGB compaction must leave exact width*height*3 floats")
        XCTAssertEqual(decoded.inputColorSpace, "ITU-R BT.2020")
        XCTAssertFalse(decoded.inputCCTFDecoding)
        XCTAssertFalse(decoded.isLocalToneMapSupported)
        XCTAssertTrue(decoded.buffer.data.allSatisfy(\.isFinite))

        // Verify in-place compaction preserved start, middle, and final pixel channels without stride drift
        let topLeft = decoded.buffer.pixel(x: 0, y: 0)
        let topRight = decoded.buffer.pixel(x: 31, y: 0)
        let bottomLeft = decoded.buffer.pixel(x: 0, y: 23)
        let bottomRight = decoded.buffer.pixel(x: 31, y: 23)
        XCTAssertGreaterThan(topRight.x, topLeft.x + 0.5)
        XCTAssertGreaterThan(bottomLeft.y, topLeft.y + 0.5)
        XCTAssertGreaterThan(bottomRight.x, bottomLeft.x + 0.5)
        XCTAssertGreaterThan(bottomRight.y, topRight.y + 0.5)
        // Blue channel is constant 0.25 in linear sRGB across all corners -> consistent in linear Rec.2020
        XCTAssertEqual(topLeft.z, topRight.z, accuracy: 0.08)
        XCTAssertEqual(bottomLeft.z, bottomRight.z, accuracy: 0.08)
    }

    func testImageExporterAllFormatsAndColorSpacesWithEXIFAnd16BitDepth() throws {
        let tiffData = try makeSynthetic16BitLinearTIFFData(width: 24, height: 16)
        let decoded = try ProRAWDecoder.decode(data: tiffData, utType: .tiff)

        // Create a display-encoded test buffer
        let w = 24, h = 16
        var rgbData = [Float](repeating: 0, count: w * h * 3)
        for y in 0..<h {
            for x in 0..<w {
                let idx = (y * w + x) * 3
                rgbData[idx]     = Float(x) / Float(w - 1)
                rgbData[idx + 1] = Float(y) / Float(h - 1)
                rgbData[idx + 2] = 0.45
            }
        }
        let buffer = ImageBuffer(width: w, height: h, channels: 3, data: rgbData)

        for format in ExportFormat.allCases {
            for colorSpace in ExportColorSpace.allCases {
                let options = ExportOptions(
                    format: format,
                    colorSpace: colorSpace,
                    isDisplayEncoded: true,
                    quality: 0.95,
                    metadata: decoded.metadata
                )
                let exported = try ImageExporter.exportData(buffer: buffer, options: options)
                XCTAssertGreaterThan(exported.count, 100, "Empty export for \(format.rawValue) / \(colorSpace.rawValue)")

                let src = try XCTUnwrap(CGImageSourceCreateWithData(exported as CFData, nil))
                let props = try XCTUnwrap(CGImageSourceCopyPropertiesAtIndex(src, 0, nil) as? [String: Any])
                XCTAssertEqual(props[kCGImagePropertyPixelWidth as String] as? Int, w)
                XCTAssertEqual(props[kCGImagePropertyPixelHeight as String] as? Int, h)
                XCTAssertEqual(props[kCGImagePropertyOrientation as String] as? Int, 1)

                if format.is16Bit {
                    XCTAssertEqual(
                        props[kCGImagePropertyDepth as String] as? Int,
                        16,
                        "\(format.rawValue) must export 16-bit depth"
                    )
                }

                let tiff = try XCTUnwrap(props[kCGImagePropertyTIFFDictionary as String] as? [String: Any])
                XCTAssertEqual(tiff[kCGImagePropertyTIFFMake as String] as? String, "Apple")
                XCTAssertEqual(tiff[kCGImagePropertyTIFFModel as String] as? String, "iPhone 16 Pro")
                XCTAssertEqual(tiff[kCGImagePropertyTIFFSoftware as String] as? String, "SOLBE")

                let exif = try XCTUnwrap(props[kCGImagePropertyExifDictionary as String] as? [String: Any])
                XCTAssertEqual(exif[kCGImagePropertyExifDateTimeOriginal as String] as? String, "2026:11:24 12:34:56")
                XCTAssertEqual((exif[kCGImagePropertyExifISOSpeedRatings as String] as? [Int])?.first, 100)
                XCTAssertEqual((exif[kCGImagePropertyExifFocalLength as String] as? Double) ?? 0, 6.765, accuracy: 1e-3)

                let cgImg = try XCTUnwrap(CGImageSourceCreateImageAtIndex(src, 0, nil))
                if format.is16Bit {
                    XCTAssertEqual(cgImg.bitsPerComponent, 16, "\(format.rawValue) CGImage bitsPerComponent must be 16")
                }
                let csName = cgImg.colorSpace?.name as String? ?? props[kCGImagePropertyProfileName as String] as? String ?? ""
                if colorSpace == .displayP3 {
                    XCTAssertTrue(
                        csName.localizedCaseInsensitiveContains("P3"),
                        "Expected Display P3 profile for \(format.rawValue), got '\(csName)'"
                    )
                } else {
                    XCTAssertTrue(
                        csName.localizedCaseInsensitiveContains("sRGB"),
                        "Expected sRGB profile for \(format.rawValue), got '\(csName)'"
                    )
                }
            }
        }

        // Also test exportFile + round-trip decode
        let tmpURL = FileManager.default.temporaryDirectory
            .appendingPathComponent("solbe_export_test_\(UUID().uuidString).tiff")
        defer { try? FileManager.default.removeItem(at: tmpURL) }

        try ImageExporter.exportFile(
            buffer: buffer,
            to: tmpURL,
            options: ExportOptions(format: .tiff16, colorSpace: .displayP3, isDisplayEncoded: true, metadata: decoded.metadata)
        )
        let redecoded = try ProRAWDecoder.decode(url: tmpURL)
        XCTAssertEqual(redecoded.buffer.width, w)
        XCTAssertEqual(redecoded.buffer.height, h)
        XCTAssertEqual(redecoded.metadata.cameraMake, "Apple")
    }

    func testOrientedDimensionsSwapsOnlyForRotatedOrientations() {
        for o in 1...4 {
            XCTAssertTrue(ProRAWDecoder.orientedDimensions(width: 4032, height: 3024, orientation: o) == (4032, 3024))
        }
        for o in 5...8 {
            XCTAssertTrue(ProRAWDecoder.orientedDimensions(width: 4032, height: 3024, orientation: o) == (3024, 4032))
        }
    }

    func testRotatedSourceNativeSizeMatchesDecodedAspect() throws {
        let inputs: [(width: Int, height: Int, initial: FilmAspectRatio)] = [
            (60, 80, .threeFour),
            (80, 60, .threeFour),
            (60, 90, .twoThree),
            (96, 54, .sixteenNine),
        ]

        for input in inputs {
            for orientation in [1, 6, 8] {
                let context = "\(input.width)×\(input.height), EXIF \(orientation)"
                let tiffData = try makeSynthetic16BitLinearTIFFData(
                    width: orientation == 1 ? input.width : input.height,
                    height: orientation == 1 ? input.height : input.width,
                    orientation: orientation
                )
                let inspection = try ProRAWDecoder.inspect(data: tiffData, utType: .tiff)
                XCTAssertEqual(inspection.nativeWidth, input.width, context)
                XCTAssertEqual(inspection.nativeHeight, input.height, context)

                let decoded = try ProRAWDecoder.decode(data: tiffData, utType: .tiff)
                XCTAssertEqual(decoded.nativeWidth, input.width, context)
                XCTAssertEqual(decoded.nativeHeight, input.height, context)
                XCTAssertEqual(decoded.buffer.width, input.width, context)
                XCTAssertEqual(decoded.buffer.height, input.height, context)
                let depth = try ProRAWDecoder.makeDepthSDRCGImage(
                    fromSource: .data(tiffData, .tiff), maxLongEdge: max(input.width, input.height) / 2
                )
                XCTAssertEqual(depth.width, input.width / 2, context)
                XCTAssertEqual(depth.height, input.height / 2, context)
                XCTAssertEqual(depth.bitsPerComponent, 8, context)

                let initial = FilmAspectRatio.closest(width: decoded.nativeWidth, height: decoded.nativeHeight)
                XCTAssertEqual(initial, input.initial, context)
                XCTAssertEqual(decoded.buffer.cropped(to: initial), decoded.buffer, context)

                for ratio in FilmAspectRatio.allCases {
                    let cropped = decoded.buffer.cropped(to: ratio)
                    let selection = "\(context), \(ratio.rawValue)"
                    if ratio == .square {
                        XCTAssertEqual(cropped.width, cropped.height, selection)
                    } else if input.width > input.height {
                        XCTAssertGreaterThan(cropped.width, cropped.height, selection)
                    } else {
                        XCTAssertLessThan(cropped.width, cropped.height, selection)
                    }
                }
            }
        }
    }

    func testStripRenderingMatchesSingleRenderAndHasExactCapacity() throws {
        let tiffData = try makeSynthetic16BitLinearTIFFData(width: 37, height: 29)
        let src = try XCTUnwrap(CGImageSourceCreateWithData(tiffData as CFData, nil))
        let cg = try XCTUnwrap(CGImageSourceCreateImageAtIndex(src, 0, nil))
        let image = CIImage(cgImage: cg)

        let single = try ProRAWDecoder.renderToLinearRec2020Buffer(image, stripTargetBytes: Int.max / 2)
        // 3 rows per strip -> 10 strips with a short last strip.
        let strips = try ProRAWDecoder.renderToLinearRec2020Buffer(image, stripTargetBytes: 37 * 16 * 3)
        XCTAssertEqual(strips.width, 37)
        XCTAssertEqual(strips.height, 29)
        XCTAssertEqual(strips.data.count, 37 * 29 * 3)
        XCTAssertLessThan(strips.data.capacity, 37 * 29 * 4, "Decoded buffer must not keep an RGBA-sized allocation")
        XCTAssertEqual(single.data.count, strips.data.count)
        var maxDiff: Float = 0
        for i in 0..<single.data.count {
            maxDiff = max(maxDiff, abs(single.data[i] - strips.data[i]))
        }
        XCTAssertLessThan(maxDiff, 1e-6)
        // Row 0 is the top of the image (green ramps with y in the source).
        XCTAssertGreaterThan(strips.pixel(x: 0, y: 28).y, strips.pixel(x: 0, y: 0).y + 0.5)
    }

    func testProRAWDecodeParamsExtendedDynamicRangeDefaultClampAndRoundTrip() throws {
        XCTAssertEqual(ProRAWDecodeParams().extendedDynamicRangeAmount, 0.0)
        XCTAssertEqual(ProRAWDecodeParams(extendedDynamicRangeAmount: 5).extendedDynamicRangeAmount, 2.0)
        XCTAssertEqual(ProRAWDecodeParams(extendedDynamicRangeAmount: -1).extendedDynamicRangeAmount, 0.0)

        let custom = ProRAWDecodeParams(exposureEV: 1, decoderVersion: "9.dng", extendedDynamicRangeAmount: 0.75)
        let roundTrip = try JSONDecoder().decode(ProRAWDecodeParams.self, from: JSONEncoder().encode(custom))
        XCTAssertEqual(roundTrip, custom)
        XCTAssertEqual(roundTrip.decoderVersion, "9.dng")
    }

    func testAppleBypassDecodeHonorsBoostAndShadowBoost() throws {
        let url = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("samples/iphone17pro/proraw01.DNG")
        try XCTSkipUnless(FileManager.default.fileExists(atPath: url.path), "proraw01.DNG fixture missing")
        XCTAssertTrue(try ProRAWDecoder.supportsAppleBypass(source: .fileURL(url)))

        func decode(boost: Double, shadow: Double = 0) throws -> [Float] {
            let params = ProRAWDecodeParams(localToneMapAmount: 1, boostAmount: boost, boostShadowAmount: shadow)
            return try ProRAWDecoder.decode(url: url, params: params, maxLongEdge: 384,
                                            preferLatestDecoder: false).buffer.data
        }
        let unboosted = try decode(boost: 0)
        let midpoint = try decode(boost: 0.5)
        let fullBoost = try decode(boost: 1)
        XCTAssertNotEqual(unboosted, midpoint)
        XCTAssertNotEqual(midpoint, fullBoost)
        XCTAssertNotEqual(try decode(boost: 1, shadow: 0.4), fullBoost)
    }

    func testEDRSliderMappingEndpointsAndRoundTrips() {
        XCTAssertEqual(EDRSliderMapping.amount(forPosition: 0), 0)
        XCTAssertEqual(EDRSliderMapping.amount(forPosition: 1), 2)
        XCTAssertEqual(EDRSliderMapping.position(forAmount: 0), 0)
        XCTAssertEqual(EDRSliderMapping.position(forAmount: 2), 1)

        for (position, amount) in [(0.1, 0.00949), (0.5, 0.15888), (0.9, 1.21944)] {
            XCTAssertEqual(EDRSliderMapping.amount(forPosition: position), amount, accuracy: 0.000005)
        }

        for index in 0...1000 {
            let position = Double(index) / 1000
            let mappedAmount = EDRSliderMapping.amount(forPosition: position)
            XCTAssertEqual(EDRSliderMapping.position(forAmount: mappedAmount), position, accuracy: 1e-12)

            let amount = 2 * position
            let mappedPosition = EDRSliderMapping.position(forAmount: amount)
            XCTAssertEqual(EDRSliderMapping.amount(forPosition: mappedPosition), amount, accuracy: 1e-12)
        }
    }

    func testExportStripsSourceRawEncodingTIFFTags() throws {
        let metadata = ImageMetadata(rawProperties: [
            kCGImagePropertyTIFFDictionary as String: [
                kCGImagePropertyTIFFMake as String: "Apple",
                kCGImagePropertyTIFFCompression as String: 7,
                kCGImagePropertyTIFFPhotometricInterpretation as String: 34892,
                kCGImagePropertyTIFFTileWidth as String: 256,
                kCGImagePropertyTIFFTileLength as String: 256,
            ] as [String: Any],
        ])
        let buffer = ImageBuffer(width: 16, height: 12, channels: 3, repeating: 0.5)
        for format in ExportFormat.allCases {
            let options = ExportOptions(format: format, colorSpace: .sRGB, isDisplayEncoded: true, metadata: metadata)
            let exported = try ImageExporter.exportData(buffer: buffer, options: options)
            let src = try XCTUnwrap(CGImageSourceCreateWithData(exported as CFData, nil))
            let props = try XCTUnwrap(CGImageSourceCopyPropertiesAtIndex(src, 0, nil) as? [String: Any])
            let tiff = (props[kCGImagePropertyTIFFDictionary as String] as? [String: Any]) ?? [:]
            XCTAssertEqual(tiff[kCGImagePropertyTIFFMake as String] as? String, "Apple", "\(format.rawValue)")
            XCTAssertNotEqual(
                tiff[kCGImagePropertyTIFFPhotometricInterpretation as String] as? Int, 34892,
                "\(format.rawValue) must not claim LinearRaw photometric interpretation"
            )
            XCTAssertNotEqual(tiff[kCGImagePropertyTIFFCompression as String] as? Int, 7, "\(format.rawValue)")
        }
    }

    func testExportHandlesNonFinitePixelsWithoutCrashing() throws {
        let data: [Float] = [
            .nan, .infinity, -.infinity,
            -0.5, 0.5, 1.5,
            0.0, 1.0, .signalingNaN,
            0.25, 0.75, 0.5,
        ]
        let buffer = ImageBuffer(width: 2, height: 2, channels: 3, data: data)
        for format in ExportFormat.allCases {
            let exported = try ImageExporter.exportData(
                buffer: buffer,
                options: ExportOptions(format: format, colorSpace: .sRGB, isDisplayEncoded: true)
            )
            XCTAssertGreaterThan(exported.count, 50, "Non-finite buffer export failed for \(format.rawValue)")
        }
    }

    func testDecoderVersionDisplayNamesAndMetadataExtras() async throws {
        XCTAssertEqual(ProRAWDecoder.displayName(forDecoderVersion: "9"), "RAW 9")
        XCTAssertEqual(ProRAWDecoder.displayName(forDecoderVersion: "9.dng"), "RAW 9 (DNG)")
        XCTAssertEqual(ProRAWDecoder.displayName(forDecoderVersion: "8.dng"), "RAW 8 (DNG)")
        XCTAssertEqual(ProRAWDecoder.displayName(forDecoderVersion: "None"), "None")
        XCTAssertTrue(ProRAWDecoder.isRAW9Version("9"))
        XCTAssertTrue(ProRAWDecoder.isRAW9Version("9.dng"))
        XCTAssertFalse(ProRAWDecoder.isRAW9Version("8.dng"))

        let stackedMeta = ImageMetadata(rawProperties: [
            kCGImagePropertyDNGDictionary as String: ["DNGVersion": "1.6"],
            kCGImagePropertyTIFFDictionary as String: [
                kCGImagePropertyTIFFPhotometricInterpretation as String: 34892,
            ] as [String: Any],
        ])
        XCTAssertTrue(stackedMeta.isStackedLinearRAW)
        // No BlackLevel (DxO PureRAW): the decoder's shadow bias would cut real shadows, so it is turned off.
        XCTAssertTrue(stackedMeta.isLinearRAWWithZeroBlack)
        func linear(black: Any) -> ImageMetadata {
            ImageMetadata(rawProperties: [
                kCGImagePropertyDNGDictionary as String: [kCGImagePropertyDNGBlackLevel as String: black],
                kCGImagePropertyTIFFDictionary as String: [kCGImagePropertyTIFFPhotometricInterpretation as String: 34892] as [String: Any],
            ])
        }
        XCTAssertTrue(linear(black: [0, 0, 0]).isLinearRAWWithZeroBlack)
        XCTAssertFalse(linear(black: [528, 528, 528]).isLinearRAWWithZeroBlack)   // Apple ProRAW keeps the decoder's default
        XCTAssertFalse(linear(black: 64).isLinearRAWWithZeroBlack)
        // Old parameter JSON without the split noise reduction and shadow bias still decodes.
        var oldParams = try JSONSerialization.jsonObject(with: JSONEncoder().encode(ProRAWDecodeParams(noiseReduction: 0.4))) as! [String: Any]
        XCTAssertNil(oldParams["colorNoiseReduction"])
        oldParams["luminanceNoiseReduction"] = 0.3
        let splitParams = try JSONDecoder().decode(ProRAWDecodeParams.self, from: JSONSerialization.data(withJSONObject: oldParams))
        XCTAssertEqual(splitParams.noiseReduction, 0.4)
        XCTAssertEqual(splitParams.luminanceNoiseReduction, 0.3)
        XCTAssertNil(splitParams.colorNoiseReduction)
        XCTAssertNil(splitParams.shadowBias)

        let bayerCFAMeta = ImageMetadata(rawProperties: [
            kCGImagePropertyDNGDictionary as String: ["DNGVersion": "1.7", "CFALayout": 1] as [String: Any],
            kCGImagePropertyTIFFDictionary as String: [
                kCGImagePropertyTIFFMake as String: "Apple",
                kCGImagePropertyTIFFPhotometricInterpretation as String: 32803,
            ] as [String: Any],
        ])
        XCTAssertTrue(bayerCFAMeta.isBayerCFARAW)
        XCTAssertFalse(bayerCFAMeta.isStackedLinearRAW)
        // Project Indigo embeds a DNG ProfileGainTableMap (isLocalToneMapSupported == true) on Bayer CFA 32803.
        XCTAssertEqual(
            ProRAWDecoder.classifyRAWKind(isLocalToneMapSupported: true, metadata: bayerCFAMeta),
            .bayerRAW
        )
        XCTAssertEqual(
            ProRAWDecoder.classifyRAWKind(isLocalToneMapSupported: true, metadata: stackedMeta),
            .proRAW
        )

        let bayerAppleNoPhotoTag = ImageMetadata(rawProperties: [
            kCGImagePropertyDNGDictionary as String: ["DNGVersion": "1.6"],
            kCGImagePropertyTIFFDictionary as String: [
                kCGImagePropertyTIFFMake as String: "Apple",
            ] as [String: Any],
        ])
        XCTAssertFalse(bayerAppleNoPhotoTag.isStackedLinearRAW)

        let meta = ImageMetadata(rawProperties: [
            kCGImagePropertyExifDictionary as String: [
                kCGImagePropertyExifFocalLength as String: 6.765,
                kCGImagePropertyExifFocalLenIn35mmFilm as String: 24,
                kCGImagePropertyExifExposureBiasValue as String: -0.33,
            ] as [String: Any],
        ])
        XCTAssertEqual(meta.focalLength ?? 0, 6.765, accuracy: 1e-3)
        XCTAssertEqual(meta.focalLengthIn35mm ?? 0, 24.0, accuracy: 1e-3)
        XCTAssertEqual(meta.exposureBias ?? 0, -0.33, accuracy: 1e-3)

        // Non-RAW TIFF should return immediately without throwing.
        let tiffData = try makeSynthetic16BitLinearTIFFData(width: 8, height: 8)
        try await ProRAWDecoder.downloadResourcesIfNeeded(data: tiffData, utType: .tiff, timeout: 5.0)
    }

    func testHighResAutoDownscaleDimensionsAndLanczosBufferDownscale() {
        // <= 20 MP photos should not be downscaled.
        XCTAssertNil(ImageExporter.autoDownscaledDimensions(width: 4032, height: 3024))
        XCTAssertNil(ImageExporter.autoDownscaledDimensions(width: 5472, height: 3648))
        // 24 MP photos use exact 3/4 scale (~13.5–13.8 MP).
        let d24iPhone = ImageExporter.autoDownscaledDimensions(width: 5712, height: 4284)
        XCTAssertEqual(d24iPhone?.width, 4284)
        XCTAssertEqual(d24iPhone?.height, 3213)
        let d24Camera = ImageExporter.autoDownscaledDimensions(width: 6000, height: 4000)
        XCTAssertEqual(d24Camera?.width, 4500)
        XCTAssertEqual(d24Camera?.height, 3000)
        // 40–60 MP photos use exact 1/2 scale (1/4 area, 10–15 MP).
        let d40 = ImageExporter.autoDownscaledDimensions(width: 7728, height: 5152)
        XCTAssertEqual(d40?.width, 3864)
        XCTAssertEqual(d40?.height, 2576)
        let d48Even = ImageExporter.autoDownscaledDimensions(width: 8000, height: 6000)
        XCTAssertEqual(d48Even?.width, 4000)
        XCTAssertEqual(d48Even?.height, 3000)
        let d48iPhone = ImageExporter.autoDownscaledDimensions(width: 8064, height: 6048)
        XCTAssertEqual(d48iPhone?.width, 4032)
        XCTAssertEqual(d48iPhone?.height, 3024)
        let d60 = ImageExporter.autoDownscaledDimensions(width: 9504, height: 6336)
        XCTAssertEqual(d60?.width, 4752)
        XCTAssertEqual(d60?.height, 3168)

        // Verify ImageBuffer.downscaled preserves uniform values and smooth gradients cleanly.
        let uniform = ImageBuffer(width: 64, height: 48, channels: 3, repeating: 0.42)
        let smallUniform = uniform.downscaled(toWidth: 32, height: 24)
        XCTAssertEqual(smallUniform.width, 32)
        XCTAssertEqual(smallUniform.height, 24)
        for v in smallUniform.data {
            XCTAssertEqual(v, 0.42, accuracy: 1e-4)
        }

        var grad = [Float](repeating: 0, count: 64 * 48 * 3)
        for y in 0..<48 {
            for x in 0..<64 {
                let idx = (y * 64 + x) * 3
                grad[idx] = Float(x) / 63.0
                grad[idx + 1] = Float(y) / 47.0
                grad[idx + 2] = 0.5
            }
        }
        let gradBuf = ImageBuffer(width: 64, height: 48, channels: 3, data: grad)
        let downGrad = gradBuf.downscaled(toWidth: 32, height: 24)
        XCTAssertTrue(downGrad.data.allSatisfy(\.isFinite))
        XCTAssertGreaterThan(downGrad.pixel(x: 31, y: 12).x, downGrad.pixel(x: 0, y: 12).x + 0.8)
        XCTAssertGreaterThan(downGrad.pixel(x: 16, y: 23).y, downGrad.pixel(x: 16, y: 0).y + 0.8)
    }

    /// A uniform image must stay uniform up to its last row / column after the decoder's downscale
    /// (no darkened or semi-transparent border from out-of-extent taps or a fractional extent).
    func testDecoderDownscaleKeepsUniformEdgesAndExactSize() throws {
        guard let device = MTLCreateSystemDefaultDevice() else { throw XCTSkip("No Metal device") }
        let value: CGFloat = 0.5
        let src = CIImage(color: CIColor(red: value, green: value, blue: value, colorSpace: CGColorSpace(name: CGColorSpace.linearDisplayP3)!)!)
            .cropped(to: CGRect(x: 0, y: 0, width: 1001, height: 751))
        let scaled = ProRAWDecoder.scaleCIImage(src, scale: 0.3337)
        XCTAssertEqual(scaled.extent, CGRect(x: 0, y: 0, width: 334, height: 251))
        let tex = try ProRAWDecoder.renderToLinearDisplayP3Texture(scaled, device: device)
        XCTAssertEqual(tex.width, 334)
        XCTAssertEqual(tex.height, 251)
        var px = [Float16](repeating: 0, count: tex.width * tex.height * 4)
        px.withUnsafeMutableBytes { raw in
            tex.getBytes(raw.baseAddress!, bytesPerRow: tex.width * 8,
                         from: MTLRegionMake2D(0, 0, tex.width, tex.height), mipmapLevel: 0)
        }
        var worst: Float = 0
        var bad: [String] = []
        for i in stride(from: 0, to: px.count, by: 4) {
            let e = max(abs(Float(px[i]) - Float(value)), abs(Float(px[i + 3]) - 1))
            worst = max(worst, e)
            if e >= 0.01 && bad.count < 8 {
                let p = i / 4
                bad.append("(\(p % tex.width),\(p / tex.width)) r=\(Float(px[i])) a=\(Float(px[i + 3]))")
            }
        }
        if !bad.isEmpty { print("[edge] bad:", bad) }
        XCTAssertLessThan(worst, 0.01, "border pixels darkened or semi-transparent")
    }

    func testMatchingRAW9VersionNeverCrossesDecoderFamily() {
        // Camera-native profile (e.g. Pentax K-r DNG default "7") must never cross to generic "9.dng".
        let pentaxSupported = ["6", "6.dng", "7", "7.dng", "8.dng", "9.dng"]
        XCTAssertFalse(ProRAWDecoder.isDNGDecoderVersion("7"))
        XCTAssertTrue(ProRAWDecoder.isDNGDecoderVersion("9.dng"))
        XCTAssertNil(ProRAWDecoder.matchingRAW9Version(for: "7", in: pentaxSupported))

        // Generic DNG default (e.g. iPhone Project Indigo "8.dng") matches same-family "9.dng".
        let indigoSupported = ["6.dng", "7.dng", "8.dng", "9.dng"]
        XCTAssertEqual(ProRAWDecoder.matchingRAW9Version(for: "8.dng", in: indigoSupported), "9.dng")

        // Camera-native RAW 8 with camera-native RAW 9 available matches "9" (not "9.dng").
        let native9Supported = ["7", "8", "8.dng", "9", "9.dng"]
        XCTAssertEqual(ProRAWDecoder.matchingRAW9Version(for: "8", in: native9Supported), "9")
        XCTAssertEqual(ProRAWDecoder.matchingRAW9Version(for: "8.dng", in: native9Supported), "9.dng")
    }
}
