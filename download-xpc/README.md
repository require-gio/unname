# unname-download

The app's download service on the Mac, an XPC service at
`unname.app/Contents/XPCServices/org.unname.desktop.download.xpc`. It downloads
models, release metadata and update files over HTTPS. It sees no documents, no paths and no files of the app, and writes
nothing itself.

## Interface (protocol 1)

The shell (`app/src-tauri/src/download_service.rs`) sends one message per file
and waits for the reply:

| Field | Type | Content |
|---|---|---|
| `protocol` | int64 | `1` |
| `url` | string | Model source or fixed GitHub Releases address |
| `hosts` | [string] | Allowed hosts of the source; `*.x` allows subdomains, not `x` |
| `offset` | int64 | `> 0` resumes with `Range: bytes=offset-` |
| `user_agent` | string | `unname/<version>` |
| `fd` | fd | Write end of a pipe (socket pair) |

The service writes one JSON line `{"status":206,"content_length":…}` into the
pipe, then the bytes of the response, then closes it. The reply to the message
comes after that: `{ok, code, message, http_status}` with `code` one of
`invalid_request`, `host_not_allowed`, `network`, `cancelled`. If the shell
closes its end, the service aborts.

The service checks: HTTPS only, allowed hosts only, no credentials in the
address, at most five redirects and each only to an allowed host; TLS 1.2 or
newer with the system roots; no cookies, no cache, `Accept-Encoding: identity`.
The shell checks size and SHA-256.

## Entitlements

`Entitlements.plist`: `app-sandbox` and `network.client`, nothing else – no
`inherit` (the service is not a child of the app; launchd starts it) and no
`network.server`. `scripts/build-download-xpc.mjs` checks this after signing.

## Update installer

The separate `org.unname.desktop.install.xpc` service runs outside the app
sandbox as the logged-in user so it can replace the app bundle. It performs
no network requests. Its XPC peer must match the code hash of the enclosing
app. The only inputs are a read-only ZIP descriptor, the version and a base64
signature. It copies and hashes the ZIP in a temporary directory on the same
volume, checks the signature against the embedded key, verifies the extracted
app identifier, version and code signature, and exchanges the two bundles
atomically. A failed exchange leaves the running app in place.

## Build and test

```bash
swift test --package-path download-xpc                          # validation rules
node scripts/build-download-xpc.mjs --target aarch64-apple-darwin  # bundle into app/src-tauri/binaries/
scripts/download-xpc-e2e.sh                                     # real download through the service (network)
```

libxpc finds the service only in the bundle of the calling program. In
development outside a bundle (`npm run tauri:dev`), the shell therefore
downloads by itself; a release without the service does not download.
