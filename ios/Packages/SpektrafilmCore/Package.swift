// swift-tools-version: 5.9

import PackageDescription

let package = Package(
    name: "SpektrafilmCore",
    platforms: [
        .iOS(.v17),
        .macOS(.v14),
    ],
    products: [
        .library(
            name: "SpektrafilmCore",
            targets: ["SpektrafilmCore"]
        ),
        .executable(name: "solbe-film", targets: ["solbe-film"]),
        .executable(name: "filmlab-matte", targets: ["filmlab-matte"]),
    ],
    targets: [
        .target(
            name: "SpektrafilmCore",
            // Copy each item individually: a top-level "Resources" folder inside an
            // iOS resource bundle makes codesign reject it ("bundle format unrecognized").
            resources: [
                .process("Resources/SpektrafilmShaders.metal"),
                .copy("Resources/filters"),
                .copy("Resources/hanatos2025_spectra.bin"),
                .copy("Resources/profiles"),
                .copy("Resources/spectral_tables.json"),
            ]
        ),
        .executableTarget(
            name: "solbe-film",
            dependencies: ["SpektrafilmCore"]
        ),
        // Mattes for local edits (subject, person, sky) with Apple Vision; standalone, macOS only.
        .executableTarget(
            name: "filmlab-matte"
        ),
        .testTarget(
            name: "SpektrafilmCoreTests",
            dependencies: ["SpektrafilmCore"],
            resources: [
                .copy("Fixtures"),
            ]
        ),
    ]
)
