import CryptoKit
import Foundation
import XCTest
@testable import InstallCore

final class InstallerTests: XCTestCase {
    private func run(_ tool: String, _ arguments: [String]) throws {
        let task = Process()
        task.executableURL = URL(fileURLWithPath: tool)
        task.arguments = arguments
        try task.run()
        task.waitUntilExit()
        XCTAssertEqual(task.terminationStatus, 0)
    }

    private func app(in directory: URL, version: String) throws -> URL {
        let url = directory.appendingPathComponent("unname.app")
        let contents = url.appendingPathComponent("Contents")
        let binary = contents.appendingPathComponent("MacOS/unname")
        try FileManager.default.createDirectory(at: binary.deletingLastPathComponent(),
                                                withIntermediateDirectories: true)
        try FileManager.default.copyItem(at: URL(fileURLWithPath: "/usr/bin/true"), to: binary)
        let info = ["CFBundleIdentifier": "org.unname.desktop", "CFBundleExecutable": "unname",
                    "CFBundleShortVersionString": version, "CFBundlePackageType": "APPL"]
        try PropertyListEncoder().encode(info).write(to: contents.appendingPathComponent("Info.plist"))
        try run("/usr/bin/codesign", ["--force", "--sign", "-", url.path])
        return url
    }

    func testOnlyExchangesTheHostForANewerSignedArchive() throws {
        let fm = FileManager.default
        let root = fm.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? fm.removeItem(at: root) }
        let host = try app(in: root, version: "0.9.0")
        let update = try app(in: root.appendingPathComponent("new"), version: "0.10.0")
        let archive = root.appendingPathComponent("update.zip")
        try run("/usr/bin/ditto", ["-c", "-k", "--keepParent", update.path, archive.path])
        let hash = SHA256.hash(data: try Data(contentsOf: archive))
            .map { String(format: "%02x", $0) }.joined()
        let key = Curve25519.Signing.PrivateKey()
        let line = Data("\(hash)  unname-0.10.0-macos-arm64.zip\n".utf8)
        let signature = try key.signature(for: line)
        let original = try Installer.requirement(for: host)
        func install(_ version: String, _ proof: Data) throws {
            try Installer.install(host: host, input: FileHandle(forReadingFrom: archive),
                                  version: version, signature: proof,
                                  publicKey: key.publicKey.rawRepresentation)
        }
        XCTAssertThrowsError(try install("0.10.0", Data(repeating: 0, count: 64)))
        XCTAssertThrowsError(try install("0.11.0", signature))
        XCTAssertEqual(try Installer.requirement(for: host), original)
        try install("0.10.0", signature)
        XCTAssertEqual(try Installer.requirement(for: host), try Installer.requirement(for: update))
        XCTAssertThrowsError(try install("0.10.0", signature))
    }
}
