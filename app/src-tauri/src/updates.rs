//! GitHub Releases is the only feed. The webview never supplies a version,
//! destination, download URL, installer path or command line.

#[cfg(any(target_os = "macos", target_os = "windows"))]
use std::fs::File;
use std::{fs, io::Write, path::Path, time::Duration};

use base64::{engine::general_purpose::STANDARD, Engine};
use ring::signature::{UnparsedPublicKey, ED25519};
use semver::Version;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use tauri::{AppHandle, Emitter, Manager, State};
use tauri_plugin_opener::OpenerExt;
use tempfile::TempDir;
use tokio::sync::Mutex;

use crate::{
    activity::BusyActivity,
    entry_lifecycle::EntryLifecycle,
    microsoft_store,
    models::{Fetcher, ModelStore},
    sidecar::SidecarState,
};

const LATEST: &str = "https://api.github.com/repos/require-gio/unname/releases/latest";
const RELEASES: &str = "https://github.com/require-gio/unname/releases";
const MAX_PACKAGE: u64 = 2 * 1024 * 1024 * 1024;
const CURRENT: &str = env!("CARGO_PKG_VERSION");
type Result<T> = std::result::Result<T, &'static str>;

fn public_key() -> Option<[u8; 32]> {
    STANDARD
        .decode(option_env!("UNNAME_UPDATE_PUBLIC_KEY")?)
        .ok()?
        .try_into()
        .ok()
}

#[derive(Serialize)]
pub struct Info {
    platform: &'static str,
    version: &'static str,
    /// The Microsoft Store installs the updates; the app offers none itself.
    store: bool,
    /// The Store version found a second copy of this version from an installer.
    installer: Option<String>,
}

#[tauri::command]
pub fn update_info() -> Option<Info> {
    let store = microsoft_store::packaged();
    matches!(std::env::consts::OS, "macos" | "windows").then(|| Info {
        platform: std::env::consts::OS,
        version: CURRENT,
        store,
        installer: store.then(microsoft_store::installer_version).flatten(),
    })
}

#[tauri::command]
pub fn open_releases(app: AppHandle, installed: bool) -> Result<()> {
    let url = if installed {
        format!("{RELEASES}/tag/v{CURRENT}")
    } else {
        format!("{RELEASES}/latest")
    };
    app.opener().open_url(url, None::<&str>).map_err(|_| "open")
}

#[derive(Deserialize)]
struct Release {
    tag_name: String,
    draft: bool,
    prerelease: bool,
    assets: Vec<Asset>,
}

#[derive(Deserialize)]
struct Asset {
    name: String,
    size: u64,
}

#[derive(Clone, Serialize)]
pub struct Offer {
    version: String,
    installable: bool,
    #[serde(skip)]
    package: String,
    #[serde(skip)]
    size: u64,
}

fn package_suffix() -> Option<&'static str> {
    if cfg!(debug_assertions) || public_key().is_none() {
        return None;
    }
    let exe = std::env::current_exe().ok()?;
    target_package(std::env::consts::OS, std::env::consts::ARCH, exe.parent()?)
}

fn target_package(os: &str, arch: &str, directory: &Path) -> Option<&'static str> {
    match (os, arch) {
        ("macos", "aarch64")
            if directory
                .parent()?
                .join("XPCServices/org.unname.desktop.install.xpc")
                .is_dir() =>
        {
            Some("macos-arm64.zip")
        }
        ("windows", "x86_64") if directory.join("uninstall.exe").is_file() => {
            Some("windows-x64-setup.exe")
        }
        ("windows", "x86_64") => Some("windows-x64.msi"),
        _ => None,
    }
}

impl Release {
    fn offer(self, current: &str, suffix: Option<&str>) -> Result<Option<Offer>> {
        let version = self
            .tag_name
            .strip_prefix('v')
            .and_then(|v| Version::parse(v).ok())
            .filter(|v| v.pre.is_empty() && v.build.is_empty())
            .ok_or("release")?;
        if self.draft || self.prerelease {
            return Err("release");
        }
        if version <= Version::parse(current).map_err(|_| "release")? {
            return Ok(None);
        }
        let package = format!("unname-{version}-{}", suffix.unwrap_or_default());
        let size_for = |name: &str| {
            self.assets
                .iter()
                .find(|asset| asset.name == name)
                .map(|a| a.size)
        };
        let size = size_for(&package).unwrap_or_default();
        let installable = suffix.is_some()
            && (1..=MAX_PACKAGE).contains(&size)
            && size_for(&format!("{package}.sig")) == Some(64);
        Ok(Some(Offer {
            version: version.to_string(),
            installable,
            package,
            size,
        }))
    }
}

async fn small_file(url: &str, limit: usize) -> Result<Vec<u8>> {
    tokio::time::timeout(Duration::from_secs(25), async {
        let mut body = Fetcher::release(url).await.map_err(|_| "network")?;
        if body.status() != reqwest::StatusCode::OK {
            return Err("network");
        }
        let mut bytes = Vec::new();
        while let Some(chunk) = body.chunk().await.map_err(|_| "network")? {
            if bytes.len() + chunk.len() > limit {
                return Err("release");
            }
            bytes.extend_from_slice(&chunk);
        }
        Ok(bytes)
    })
    .await
    .map_err(|_| "network")?
}

// An installer may still be reading its files after the app exits. Reclaim
// those directories on the new version's first launch, or after a day.
pub fn clean_cache(cache: &Path) {
    let Ok(entries) = fs::read_dir(cache.join("updates")) else {
        return;
    };
    for entry in entries.flatten() {
        let name = entry.file_name();
        let name = name.to_string_lossy();
        if !name.starts_with("release-") || !entry.file_type().is_ok_and(|t| t.is_dir()) {
            continue;
        }
        let old = entry
            .metadata()
            .and_then(|m| m.modified())
            .ok()
            .and_then(|date| date.elapsed().ok())
            .is_some_and(|age| age.as_secs() > 86400);
        if old || name.starts_with(&format!("release-{CURRENT}-")) {
            let _ = fs::remove_dir_all(entry.path());
        }
    }
}

#[cfg_attr(not(any(target_os = "macos", target_os = "windows")), allow(dead_code))]
struct Staged {
    directory: TempDir,
    signature: Vec<u8>,
}

#[derive(Default)]
struct Session {
    offer: Option<Offer>,
    staged: Option<Staged>,
}

#[derive(Default)]
pub struct Updates(Mutex<Session>);

#[tauri::command]
pub async fn check_update(state: State<'_, Updates>) -> Result<Option<Offer>> {
    let mut session = state.0.try_lock().map_err(|_| "busy")?;
    *session = Session::default();
    // Downloading and installing both need the offer from this check. Without
    // it, a Store install can never end up with a second copy from GitHub.
    if microsoft_store::packaged() {
        return Err("store");
    }
    let bytes = small_file(LATEST, 1024 * 1024).await?;
    let release: Release = serde_json::from_slice(&bytes).map_err(|_| "release")?;
    session.offer = release.offer(CURRENT, package_suffix())?;
    Ok(session.offer.clone())
}

// The signature covers the same line as SHA256SUMS.txt, binding the digest
// to the platform and version rather than trusting either from the feed.
fn verify(key: &[u8], name: &str, hash: Sha256, signature: &[u8]) -> Result<()> {
    let line = format!("{:x}  {name}\n", hash.finalize());
    UnparsedPublicKey::new(&ED25519, key)
        .verify(line.as_bytes(), signature)
        .map_err(|_| "verification")
}

#[tauri::command]
pub async fn download_update(app: AppHandle, state: State<'_, Updates>) -> Result<()> {
    let mut session = state.0.try_lock().map_err(|_| "busy")?;
    let offer = session
        .offer
        .as_ref()
        .filter(|o| o.installable)
        .ok_or("release")?;
    let url = format!("{RELEASES}/download/v{}/{}", offer.version, offer.package);
    let signature = small_file(&format!("{url}.sig"), 64).await?;
    let mut body = Fetcher::release(&url).await.map_err(|_| "network")?;
    if body.status() != reqwest::StatusCode::OK {
        return Err("network");
    }

    let cache = app
        .path()
        .app_cache_dir()
        .map_err(|_| "disk")?
        .join("updates");
    fs::create_dir_all(&cache).map_err(|_| "disk")?;
    let directory = tempfile::Builder::new()
        .prefix(&format!("release-{}-", offer.version))
        .tempdir_in(cache)
        .map_err(|_| "disk")?;
    let mut file = fs::OpenOptions::new()
        .create_new(true)
        .write(true)
        .open(directory.path().join(&offer.package))
        .map_err(|_| "disk")?;
    let mut hash = Sha256::new();
    let mut received = 0;
    let mut last = 0;
    while let Some(chunk) = body.chunk().await.map_err(|_| "network")? {
        received += chunk.len() as u64;
        if received > offer.size {
            return Err("verification");
        }
        file.write_all(&chunk).map_err(|_| "disk")?;
        hash.update(chunk);
        let percent = received * 100 / offer.size;
        if percent != last {
            last = percent;
            let _ = app.emit_to("main", "update://progress", percent);
        }
    }
    if received != offer.size {
        return Err("verification");
    }
    verify(
        &public_key().ok_or("verification")?,
        &offer.package,
        hash,
        &signature,
    )?;
    file.sync_all().map_err(|_| "disk")?;
    session.staged = Some(Staged {
        directory,
        signature,
    });
    Ok(())
}

#[tauri::command]
pub async fn install_update(app: AppHandle, state: State<'_, Updates>) -> Result<()> {
    let mut session = state.0.try_lock().map_err(|_| "busy")?;
    if app.state::<BusyActivity>().active() || app.state::<ModelStore>().busy() {
        return Err("busy");
    }
    let offer = session.offer.clone().ok_or("release")?;
    let staged = session.staged.take().ok_or("release")?;
    let lifecycle = app.state::<EntryLifecycle>();
    if !lifecycle.start_install() {
        session.staged = Some(staged);
        return Err("busy");
    }
    let result = tauri::async_runtime::spawn_blocking(move || install(staged, &offer))
        .await
        .unwrap_or(Err("install"));
    lifecycle.finish_install(result.is_ok());
    result?;
    if cfg!(target_os = "macos") {
        app.request_restart();
    } else {
        // The Windows installer relaunches the app when the upgrade finishes.
        app.state::<SidecarState>().shutdown_for_installer();
        app.exit(0);
    }
    Ok(())
}

#[cfg(target_os = "macos")]
fn install(staged: Staged, offer: &Offer) -> Result<()> {
    // Cache the original launch path before the installer exchanges the bundles.
    tauri::process::current_binary(&tauri::Env::default()).map_err(|_| "install")?;
    let file = File::open(staged.directory.path().join(&offer.package)).map_err(|_| "disk")?;
    crate::download_service::install_update(
        &file,
        &offer.version,
        &STANDARD.encode(staged.signature),
    )
    .map_err(|_| "install")
}

#[cfg(target_os = "windows")]
fn install(staged: Staged, offer: &Offer) -> Result<()> {
    use std::os::windows::fs::OpenOptionsExt;

    // Keep an exclusive lock against writes and deletes through process creation.
    let path = staged.directory.path().join(&offer.package);
    let mut file = File::options()
        .read(true)
        .share_mode(1)
        .open(&path)
        .map_err(|_| "disk")?;
    let mut hash = Sha256::new();
    std::io::copy(&mut file, &mut hash).map_err(|_| "disk")?;
    verify(
        &public_key().ok_or("verification")?,
        &offer.package,
        hash,
        &staged.signature,
    )?;
    let root = std::env::var_os("SystemRoot").ok_or("install")?;
    windows_installer(&path, Path::new(&root))
        .current_dir(staged.directory.path())
        .spawn()
        .map_err(|_| "install")?;
    // msiexec opens the file asynchronously.
    let _ = staged.directory.keep();
    Ok(())
}

// Use Tauri's passive installer modes. Both formats restart the app only
// after installation finishes. Pass paths as individual arguments.
#[cfg(any(test, target_os = "windows"))]
fn windows_installer(path: &Path, system_root: &Path) -> std::process::Command {
    use std::process::Command;

    if path.extension().is_some_and(|ext| ext == "msi") {
        let mut cmd = Command::new(system_root.join("System32/msiexec.exe"));
        cmd.arg("/i")
            .arg(path)
            .args(["/passive", "/norestart", "AUTOLAUNCHAPP=True"]);
        cmd
    } else {
        let mut cmd = Command::new(path);
        cmd.args(["/P", "/UPDATE", "/R"]);
        cmd
    }
}

#[cfg(not(any(target_os = "windows", target_os = "macos")))]
fn install(_: Staged, _: &Offer) -> Result<()> {
    Err("install")
}

#[cfg(test)]
mod tests {
    use super::*;
    use ring::signature::{Ed25519KeyPair, KeyPair};

    fn release(tag: &str) -> Release {
        Release {
            tag_name: tag.into(),
            draft: false,
            prerelease: false,
            assets: vec![
                Asset {
                    name: "unname-0.10.0-windows-x64-setup.exe".into(),
                    size: 200,
                },
                Asset {
                    name: "unname-0.10.0-windows-x64-setup.exe.sig".into(),
                    size: 64,
                },
            ],
        }
    }

    #[test]
    fn only_a_newer_stable_app_release_is_offered() {
        for tag in ["v0.9.9", "v0.10.0"] {
            assert!(release(tag).offer("0.10.0", None).unwrap().is_none());
        }
        for tag in [
            "v0.11.0-rc.1",
            "v1.0.0+build",
            "models-v1",
            "bundle-inputs-123",
            "v2.0.0/../",
        ] {
            assert!(release(tag).offer("0.10.0", None).is_err());
        }
        let mut candidate = release("v0.10.0");
        candidate.draft = true;
        assert!(candidate.offer("0.9.0", None).is_err());
        let mut candidate = release("v0.10.0");
        candidate.prerelease = true;
        assert!(candidate.offer("0.9.0", None).is_err());
    }

    #[test]
    fn missing_signature_wrong_target_and_oversize_only_offer_github() {
        let offer = |r: Release, suffix| r.offer("0.9.1", suffix).unwrap().unwrap().installable;
        let setup = Some("windows-x64-setup.exe");
        assert!(offer(release("v0.10.0"), setup));
        for suffix in [None, Some("windows-x64.msi"), Some("macos-arm64.zip")] {
            assert!(!offer(release("v0.10.0"), suffix));
        }
        let mut candidate = release("v0.10.0");
        candidate.assets.pop();
        assert!(!offer(candidate, setup));
        let mut candidate = release("v0.10.0");
        candidate.assets[0].size = MAX_PACKAGE + 1;
        assert!(!offer(candidate, setup));
    }

    #[test]
    fn cleanup_preserves_pending_installs_and_unrelated_files() {
        let root = tempfile::tempdir().unwrap();
        let updates = root.path().join("updates");
        let applied = updates.join(format!("release-{CURRENT}-abcdef"));
        let pending = updates.join("release-99.0.0-abcdef");
        for directory in [&applied, &pending, &updates.join("other")] {
            fs::create_dir_all(directory).unwrap();
        }
        clean_cache(root.path());
        assert!(!applied.exists());
        assert!(pending.is_dir());
        assert!(updates.join("other").is_dir());
    }

    #[test]
    fn windows_updates_preserve_the_installer_type_and_request_relaunch() {
        let dir = tempfile::tempdir().unwrap();
        let package = || target_package("windows", "x86_64", dir.path());
        assert_eq!(package(), Some("windows-x64.msi"));
        let root = Path::new("Windows");
        let msi = windows_installer(Path::new("App Cache/unname.msi"), root);
        assert_eq!(msi.get_program(), root.join("System32/msiexec.exe"));
        assert!(msi.get_args().eq([
            "/i",
            "App Cache/unname.msi",
            "/passive",
            "/norestart",
            "AUTOLAUNCHAPP=True"
        ]));
        fs::write(dir.path().join("uninstall.exe"), []).unwrap();
        assert_eq!(package(), Some("windows-x64-setup.exe"));
        let nsis = windows_installer(Path::new("App Cache/setup.exe"), root);
        assert_eq!(nsis.get_program(), "App Cache/setup.exe");
        assert!(nsis.get_args().eq(["/P", "/UPDATE", "/R"]));
        assert_eq!(target_package("macos", "x86_64", dir.path()), None);
    }

    #[test]
    fn signature_binds_bytes_version_and_platform() {
        let pair = Ed25519KeyPair::from_seed_unchecked(&[7; 32]).unwrap();
        let public = pair.public_key().as_ref();
        let name = "unname-0.10.0-macos-arm64.zip";
        let line = format!("{:x}  {name}\n", Sha256::digest(b"release"));
        let signature = pair.sign(line.as_bytes());
        let check = |file, bytes: &[u8]| {
            verify(
                public,
                file,
                Sha256::new().chain_update(bytes),
                signature.as_ref(),
            )
        };
        assert!(check(name, b"release").is_ok());
        assert!(check(name, b"changed").is_err());
        assert!(check("unname-0.11.0-macos-arm64.zip", b"release").is_err());
        assert!(check("unname-0.10.0-windows-x64.msi", b"release").is_err());
    }
}
