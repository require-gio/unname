import Foundation
import InstallCore
import XPC

let service = Bundle.main
let host = service.bundleURL.deletingLastPathComponent().deletingLastPathComponent()
    .deletingLastPathComponent()
let queue = DispatchQueue(label: "org.unname.desktop.install")
xpc_main { peer in
    guard host.pathExtension == "app",
          let encoded = service.object(forInfoDictionaryKey: "UpdatePublicKey") as? String,
          let key = Data(base64Encoded: encoded), key.count == 32,
          let requirement = try? Installer.requirement(for: host),
          xpc_connection_set_peer_code_signing_requirement(peer, requirement) == 0 else {
        xpc_connection_cancel(peer)
        return
    }
    xpc_connection_set_target_queue(peer, queue)
    xpc_connection_set_event_handler(peer) { event in
        guard xpc_get_type(event) == XPC_TYPE_DICTIONARY,
              let reply = xpc_dictionary_create_reply(event) else { return }
        defer { xpc_connection_send_message(peer, reply) }
        guard let version = xpc_dictionary_get_string(event, "version"),
              let raw = xpc_dictionary_get_string(event, "signature"),
              let signature = Data(base64Encoded: String(cString: raw)) else { return }
        let fd = xpc_dictionary_dup_fd(event, "fd")
        guard fd >= 0 else { return }
        let input = FileHandle(fileDescriptor: fd, closeOnDealloc: true)
        do {
            try Installer.install(host: host, input: input, version: String(cString: version),
                                  signature: signature, publicKey: key)
            xpc_dictionary_set_bool(reply, "ok", true)
        } catch {
            xpc_dictionary_set_bool(reply, "ok", false)
        }
    }
    xpc_connection_resume(peer)
}
