import Foundation
import ImageIO
import Metal

public enum DecodedImageKind: String, Codable, Sendable, Equatable {
    case proRAW
    case bayerRAW
    case standard
}

/// Preserved EXIF / TIFF / GPS / MakerNote metadata extracted via ImageIO.
public struct ImageMetadata: @unchecked Sendable {
    public let rawProperties: [String: Any]
    public let cameraMake: String?
    public let cameraModel: String?
    public let lensMake: String?
    public let lensModel: String?
    public let focalLength: Double?
    public let focalLengthIn35mm: Double?
    public let fNumber: Double?
    public let isoSpeed: Double?
    public let exposureTime: Double?
    public let exposureBias: Double?
    public let dateTimeOriginal: String?
    public let orientation: Int
    public let pixelWidth: Int?
    public let pixelHeight: Int?
    public let colorModel: String?
    public let profileName: String?
    public let hasDNGDictionary: Bool

    public init(rawProperties: [String: Any] = [:]) {
        self.rawProperties = rawProperties

        let tiff = rawProperties[kCGImagePropertyTIFFDictionary as String] as? [String: Any]
        let exif = rawProperties[kCGImagePropertyExifDictionary as String] as? [String: Any]
        let dng = rawProperties[kCGImagePropertyDNGDictionary as String] as? [String: Any]

        self.cameraMake = (tiff?[kCGImagePropertyTIFFMake as String] as? String)?
            .trimmingCharacters(in: .whitespacesAndNewlines)
        self.cameraModel = (tiff?[kCGImagePropertyTIFFModel as String] as? String)?
            .trimmingCharacters(in: .whitespacesAndNewlines)
        self.lensMake = (exif?[kCGImagePropertyExifLensMake as String] as? String)?
            .trimmingCharacters(in: .whitespacesAndNewlines)
        self.lensModel = (exif?[kCGImagePropertyExifLensModel as String] as? String)?
            .trimmingCharacters(in: .whitespacesAndNewlines)
        self.focalLength = (exif?[kCGImagePropertyExifFocalLength as String] as? NSNumber)?.doubleValue
        self.focalLengthIn35mm = (exif?[kCGImagePropertyExifFocalLenIn35mmFilm as String] as? NSNumber)?.doubleValue
        self.fNumber = (exif?[kCGImagePropertyExifFNumber as String] as? NSNumber)?.doubleValue
        if let isoArray = exif?[kCGImagePropertyExifISOSpeedRatings as String] as? [NSNumber], let first = isoArray.first {
            self.isoSpeed = first.doubleValue
        } else {
            self.isoSpeed = nil
        }
        self.exposureTime = (exif?[kCGImagePropertyExifExposureTime as String] as? NSNumber)?.doubleValue
        self.exposureBias = (exif?[kCGImagePropertyExifExposureBiasValue as String] as? NSNumber)?.doubleValue
        self.dateTimeOriginal = exif?[kCGImagePropertyExifDateTimeOriginal as String] as? String

        let topOrientation = (rawProperties[kCGImagePropertyOrientation as String] as? NSNumber)?.intValue
        let tiffOrientation = (tiff?[kCGImagePropertyTIFFOrientation as String] as? NSNumber)?.intValue
        let resolvedOrientation = topOrientation ?? tiffOrientation ?? 1
        self.orientation = (1...8).contains(resolvedOrientation) ? resolvedOrientation : 1

        self.pixelWidth = (rawProperties[kCGImagePropertyPixelWidth as String] as? NSNumber)?.intValue
            ?? (exif?[kCGImagePropertyExifPixelXDimension as String] as? NSNumber)?.intValue
        self.pixelHeight = (rawProperties[kCGImagePropertyPixelHeight as String] as? NSNumber)?.intValue
            ?? (exif?[kCGImagePropertyExifPixelYDimension as String] as? NSNumber)?.intValue
        self.colorModel = rawProperties[kCGImagePropertyColorModel as String] as? String
        self.profileName = rawProperties[kCGImagePropertyProfileName as String] as? String
        self.hasDNGDictionary = (dng != nil)
    }

    /// Raw TIFF PhotometricInterpretation tag value when present (`32803` = CFA Bayer, `34892` = LinearRaw).
    public var tiffPhotometricInterpretation: Int? {
        guard let tiff = rawProperties[kCGImagePropertyTIFFDictionary as String] as? [String: Any] else {
            return nil
        }
        return (tiff[kCGImagePropertyTIFFPhotometricInterpretation as String] as? NSNumber)?.intValue
    }

    /// True when TIFF/DNG metadata explicitly identifies an un-demosaiced Bayer CFA image
    /// (`PhotometricInterpretation == 32803` or CFA layout tags), even if it embeds a local tone map.
    public var isBayerCFARAW: Bool {
        if let photometric = tiffPhotometricInterpretation {
            return photometric == 32803
        }
        if let dng = rawProperties[kCGImagePropertyDNGDictionary as String] as? [String: Any],
           (dng["CFALayout"] != nil || dng["CFAPlaneColor"] != nil) {
            return true
        }
        return false
    }

    /// True when the DNG metadata indicates a demosaiced / stacked LinearRaw image
    /// (e.g. Apple ProRAW, Pixel / Samsung / computational stacked LinearRaw DNGs).
    /// Plain Bayer CFA DNGs (PhotometricInterpretation 32803, even from an iPhone or Project Indigo) return `false`.
    public var isStackedLinearRAW: Bool {
        guard hasDNGDictionary else { return false }
        if let photometric = tiffPhotometricInterpretation {
            return photometric == 34892
        }
        if let dng = rawProperties[kCGImagePropertyDNGDictionary as String] as? [String: Any] {
            for (_, value) in dng {
                if let str = value as? String, str.localizedCaseInsensitiveContains("Apple ProRAW") {
                    return true
                }
            }
        }
        return false
    }

    /// A demosaiced LinearRaw DNG whose samples already start at zero: no `BlackLevel` tag, or all zeros.
    /// DxO PureRAW writes these. Apple ProRAW carries a black level and is not one of them.
    public var isLinearRAWWithZeroBlack: Bool {
        guard isStackedLinearRAW, tiffPhotometricInterpretation == 34892 else { return false }
        let dng = rawProperties[kCGImagePropertyDNGDictionary as String] as? [String: Any]
        guard let black = dng?[kCGImagePropertyDNGBlackLevel as String] else { return true }
        let levels = (black as? [NSNumber]) ?? [black as? NSNumber].compactMap { $0 }
        return !levels.isEmpty && levels.allSatisfy { $0.doubleValue == 0 }
    }

    public var isLikelyAppleProRAW: Bool {
        isStackedLinearRAW
    }
}

public struct DecodedImageResult: Sendable {
    public let buffer: ImageBuffer
    public let kind: DecodedImageKind
    public let inputColorSpace: String
    public let inputCCTFDecoding: Bool
    public let metadata: ImageMetadata
    public let asShotTemperature: Double?
    public let asShotTint: Double?
    public let nativeWidth: Int
    public let nativeHeight: Int
    public let isLocalToneMapSupported: Bool
    public let decoderVersion: String?
    public let supportedDecoderVersions: [String]

    public init(
        buffer: ImageBuffer,
        kind: DecodedImageKind,
        inputColorSpace: String = "ITU-R BT.2020",
        inputCCTFDecoding: Bool = false,
        metadata: ImageMetadata,
        asShotTemperature: Double? = nil,
        asShotTint: Double? = nil,
        nativeWidth: Int,
        nativeHeight: Int,
        isLocalToneMapSupported: Bool = false,
        decoderVersion: String? = nil,
        supportedDecoderVersions: [String] = []
    ) {
        self.buffer = buffer
        self.kind = kind
        self.inputColorSpace = inputColorSpace
        self.inputCCTFDecoding = inputCCTFDecoding
        self.metadata = metadata
        self.asShotTemperature = asShotTemperature
        self.asShotTint = asShotTint
        self.nativeWidth = nativeWidth
        self.nativeHeight = nativeHeight
        self.isLocalToneMapSupported = isLocalToneMapSupported
        self.decoderVersion = decoderVersion
        self.supportedDecoderVersions = supportedDecoderVersions
    }
}

public struct ImageInspectionResult: Sendable {
    public let kind: DecodedImageKind
    public let metadata: ImageMetadata
    public let asShotTemperature: Double?
    public let asShotTint: Double?
    public let nativeWidth: Int
    public let nativeHeight: Int
    public let isLocalToneMapSupported: Bool
    public let decoderVersion: String?
    public let supportedDecoderVersions: [String]

    public init(
        kind: DecodedImageKind,
        metadata: ImageMetadata,
        asShotTemperature: Double? = nil,
        asShotTint: Double? = nil,
        nativeWidth: Int,
        nativeHeight: Int,
        isLocalToneMapSupported: Bool = false,
        decoderVersion: String? = nil,
        supportedDecoderVersions: [String] = []
    ) {
        self.kind = kind
        self.metadata = metadata
        self.asShotTemperature = asShotTemperature
        self.asShotTint = asShotTint
        self.nativeWidth = nativeWidth
        self.nativeHeight = nativeHeight
        self.isLocalToneMapSupported = isLocalToneMapSupported
        self.decoderVersion = decoderVersion
        self.supportedDecoderVersions = supportedDecoderVersions
    }
}

/// GPU-direct decoded texture result (`.rgba16Float`, Extended Linear Display P3, Metal top-down rows).
public struct DecodedTextureResult: @unchecked Sendable {
    public let texture: MTLTexture
    public let kind: DecodedImageKind
    public let inputColorSpace: String
    public let inputCCTFDecoding: Bool
    public let metadata: ImageMetadata
    public let asShotTemperature: Double?
    public let asShotTint: Double?
    public let nativeWidth: Int
    public let nativeHeight: Int
    public let isLocalToneMapSupported: Bool
    public let decoderVersion: String?
    public let supportedDecoderVersions: [String]

    public init(
        texture: MTLTexture,
        kind: DecodedImageKind,
        inputColorSpace: String = "Display P3",
        inputCCTFDecoding: Bool = false,
        metadata: ImageMetadata,
        asShotTemperature: Double? = nil,
        asShotTint: Double? = nil,
        nativeWidth: Int,
        nativeHeight: Int,
        isLocalToneMapSupported: Bool = false,
        decoderVersion: String? = nil,
        supportedDecoderVersions: [String] = []
    ) {
        self.texture = texture
        self.kind = kind
        self.inputColorSpace = inputColorSpace
        self.inputCCTFDecoding = inputCCTFDecoding
        self.metadata = metadata
        self.asShotTemperature = asShotTemperature
        self.asShotTint = asShotTint
        self.nativeWidth = nativeWidth
        self.nativeHeight = nativeHeight
        self.isLocalToneMapSupported = isLocalToneMapSupported
        self.decoderVersion = decoderVersion
        self.supportedDecoderVersions = supportedDecoderVersions
    }
}
