// The installer runs independently of the app sandbox, as the same user.
// Only the enclosing app can be replaced. The caller supplies no paths.
import CryptoKit
import Foundation
import Security

public enum Installer {
    enum Failure: Error {
        case invalidHost, invalidArchive, invalidSignature, invalidVersion, install
    }

    /// Pin the XPC client to this exact app build, including for ad hoc signatures.
    public static func requirement(for host: URL) throws -> String {
        var code: SecStaticCode?
        var attributes: CFDictionary?
        guard SecStaticCodeCreateWithPath(host as CFURL, [], &code) == errSecSuccess, let code,
              SecCodeCopySigningInformation(code, [], &attributes) == errSecSuccess,
              let info = attributes as? [String: Any],
              info[kSecCodeInfoIdentifier as String] as? String == "org.unname.desktop",
              let hash = info[kSecCodeInfoUnique as String] as? Data
        else { throw Failure.invalidHost }
        return "cdhash H\"\(hex(hash))\""
    }

    private static func hex(_ data: some Sequence<UInt8>) -> String {
        data.map { String(format: "%02x", $0) }.joined()
    }

    private static func version(of app: URL) throws -> String {
        let data = try Data(contentsOf: app.appendingPathComponent("Contents/Info.plist"))
        let plist = try PropertyListSerialization.propertyList(from: data, format: nil)
        guard let info = plist as? [String: Any],
              info["CFBundleIdentifier"] as? String == "org.unname.desktop",
              let version = info["CFBundleShortVersionString"] as? String
        else { throw Failure.invalidHost }
        return version
    }

    private static func run(_ tool: String, _ arguments: [String]) throws {
        let task = Process()
        task.executableURL = URL(fileURLWithPath: tool)
        task.arguments = arguments
        try task.run()
        task.waitUntilExit()
        guard task.terminationStatus == 0 else { throw Failure.install }
    }

    public static func install(host: URL, input: FileHandle, version: String,
                               signature: Data, publicKey: Data) throws {
        let current = try self.version(of: host)
        guard version.utf8.count <= 32,
              version.wholeMatch(of: /[0-9]+\.[0-9]+\.[0-9]+/) != nil,
              version.compare(current, options: .numeric) == .orderedDescending
        else { throw Failure.invalidVersion }
        let key = try Curve25519.Signing.PublicKey(rawRepresentation: publicKey)
        let fm = FileManager.default
        let staging = try fm.url(for: .itemReplacementDirectory, in: .userDomainMask,
                                 appropriateFor: host, create: true)
        defer { try? fm.removeItem(at: staging) }

        // Hash a private copy. The calling process could still change its own file.
        let zip = staging.appendingPathComponent("archive.zip")
        guard fm.createFile(atPath: zip.path, contents: nil) else { throw Failure.install }
        let output = try FileHandle(forWritingTo: zip)
        var hash = SHA256()
        var size = 0
        while let chunk = try input.read(upToCount: 1024 * 1024), !chunk.isEmpty {
            size += chunk.count
            guard size <= 2 * 1024 * 1024 * 1024 else { throw Failure.invalidArchive }
            hash.update(data: chunk)
            try output.write(contentsOf: chunk)
        }
        try output.close()
        let line = "\(hex(hash.finalize()))  unname-\(version)-macos-arm64.zip\n"
        guard key.isValidSignature(signature, for: Data(line.utf8)) else {
            throw Failure.invalidSignature
        }

        try run("/usr/bin/ditto", ["-x", "-k", zip.path, staging.path])
        let update = staging.appendingPathComponent("unname.app")
        guard try self.version(of: update) == version else { throw Failure.invalidArchive }
        try run("/usr/bin/codesign", ["--verify", "--deep", "--strict", update.path])
        // A failed exchange (e.g. read-only DMG) leaves the running app intact.
        guard renamex_np(update.path, host.path, UInt32(RENAME_SWAP)) == 0 else {
            throw Failure.install
        }
    }
}
