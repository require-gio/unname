// swift-tools-version: 6.0
//
// Separate XPC services keep HTTPS transfers inside the download sandbox
// and app replacement in a narrowly scoped installer.

import PackageDescription

let package = Package(
    name: "unname-download",
    platforms: [.macOS(.v14)],
    products: [
        .executable(name: "unname-install", targets: ["unname-install"]),
        .executable(name: "unname-download", targets: ["unname-download"]),
    ],
    targets: [
        // The validation rules are a library so the tests can call them
        // without XPC and without a network.
        .target(name: "InstallCore"),
        .executableTarget(
            name: "unname-install",
            dependencies: ["InstallCore"],
            swiftSettings: [.swiftLanguageMode(.v5)]
        ),
        .testTarget(name: "InstallCoreTests", dependencies: ["InstallCore"]),
        .target(name: "DownloadCore"),
        .executableTarget(
            name: "unname-download",
            dependencies: ["DownloadCore"],
            // libxpc objects are not Sendable; the program keeps them only on
            // its own queue.
            swiftSettings: [.swiftLanguageMode(.v5)]
        ),
        .testTarget(
            name: "DownloadCoreTests",
            dependencies: ["DownloadCore"]
        ),
    ]
)
