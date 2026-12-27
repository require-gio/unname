//! Saving an entry via the shell.
//!
//! "Save all n files" runs in three steps:
//!
//! 1. The sidecar computes the final state, exports each file to a private
//!    staging folder in the shell's temp area, writes the mappings to the
//!    translation table and the audit log (`POST /entries/{id}/save`).
//! 2. The shell verifies each staged file (location, type, size, SHA-256) and
//!    publishes the same bytes to the target folder — never overwriting: if the
//!    name already exists, the copy is named `… (2)`.
//! 3. It reports the paths back (`POST /entries/{id}/outputs`); only then is
//!    the entry considered saved. If a step fails, the shell reverts what it
//!    published in this run — a batch lands entirely or not at all.
//!
//! Each publication gets a fresh folder under the local day's exports or a
//! parent chosen in the system dialog. Only the parent is remembered for
//! future saves. Input access does not imply write access to its parent.
//!
//! The shell knows the original paths only in memory: they often contain names
//! ("Angebot_Hofer.docx") and therefore must not be stored unencrypted on disk.

use std::collections::HashMap;
use std::fs::{self, File};
use std::io::{self, Read};
use std::path::{Component, Path, PathBuf};
use std::sync::Mutex;

use chrono::{Local, NaiveDateTime, NaiveTime};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use tauri::{AppHandle, Manager};
use tauri_plugin_dialog::DialogExt;

use crate::busy_files::{persist_when_free, retry_while_busy};
use crate::diagnostics::{DiagnosticsLog, Severity};
use crate::finder;
use crate::inputs::{self, Part};
use crate::microsoft_store;
use crate::platform_security::{SecurityScopedBookmarks, SidecarRuntimeDirectories};
use crate::sidecar::{SidecarConnection, SidecarState};

pub mod copies;

/// The shell remembers this many entries; older ones fall out.
const MAX_ENTRIES: usize = 64;
const MAX_RESPONSE_BYTES: usize = 4 * 1024 * 1024;
/// As large as the longest text the sidecar restores (`max_text_bytes`).
const MAX_TEXT_FILE_BYTES: usize = 12 * 1024 * 1024;
/// At most this many copies with the same name (`… (2)` to `… (999)`).
const MAX_DUPLICATES: u32 = 999;

/// Information shown to the UI when a save fails.
///
/// `code` comes from the sidecar (`irreversible_confirmation_required`,
/// `files_expired`, `export_failed` …) or from the shell (`not_ready`,
/// `target`, `publish`). The UI translates the code; `message` is only for the
/// diagnostic log.
#[derive(Debug, Serialize, PartialEq)]
pub struct SaveFailure {
    pub code: String,
    pub message: String,
    pub file_id: Option<String>,
}

impl SaveFailure {
    fn new(code: &str, message: impl Into<String>) -> Self {
        Self {
            code: code.to_string(),
            message: message.into(),
            file_id: None,
        }
    }
}

impl From<String> for SaveFailure {
    fn from(message: String) -> Self {
        Self::new("save_failed", message)
    }
}

// -- Originals and target folder per entry ------------------------------------

#[derive(Default)]
struct Origin {
    files: HashMap<String, PathBuf>,
    /// The target folder selected in the dialog (identified by a bookmark key).
    target: Option<PathBuf>,
}

#[derive(Default)]
struct Origins {
    order: Vec<String>,
    entries: HashMap<String, Origin>,
}

/// Store original paths and selected target folders for each entry; this data
/// exists only in memory.
#[derive(Default)]
pub struct EntryOrigins {
    inner: Mutex<Origins>,
}

impl EntryOrigins {
    fn with_entry<T>(&self, entry_id: &str, change: impl FnOnce(&mut Origin) -> T) -> T {
        let mut origins = self.inner.lock().expect("Ursprungs-Sperre vergiftet");
        if !origins.entries.contains_key(entry_id) {
            if origins.order.len() >= MAX_ENTRIES {
                let oldest = origins.order.remove(0);
                origins.entries.remove(&oldest);
            }
            origins.order.push(entry_id.to_string());
        }
        change(origins.entries.entry(entry_id.to_string()).or_default())
    }

    fn read<T>(&self, entry_id: &str, read: impl FnOnce(&Origin) -> T) -> Option<T> {
        let origins = self.inner.lock().expect("Ursprungs-Sperre vergiftet");
        origins.entries.get(entry_id).map(read)
    }

    pub fn remember_file(&self, entry_id: &str, file_id: &str, path: &Path) {
        self.with_entry(entry_id, |origin| {
            origin.files.insert(file_id.to_string(), path.to_path_buf());
        });
    }

    /// A newly imported file gets a new ID at the old location.
    pub fn replace_file(&self, entry_id: &str, old_id: &str, new_id: &str, path: &Path) {
        self.with_entry(entry_id, |origin| {
            origin.files.remove(old_id);
            origin.files.insert(new_id.to_string(), path.to_path_buf());
        });
    }

    pub fn original(&self, entry_id: &str, file_id: &str) -> Option<PathBuf> {
        self.read(entry_id, |origin| origin.files.get(file_id).cloned())
            .flatten()
    }

    pub fn target(&self, entry_id: &str) -> Option<PathBuf> {
        self.read(entry_id, |origin| origin.target.clone())
            .flatten()
    }

    pub fn set_target(&self, entry_id: &str, path: &Path) {
        self.with_entry(entry_id, |origin| origin.target = Some(path.to_path_buf()));
    }

    /// When an entry is deleted, remove all traces here: neither original paths
    /// nor target folders remain.
    pub fn forget(&self, entry_id: &str) {
        let mut origins = self.inner.lock().expect("Ursprungs-Sperre vergiftet");
        origins.order.retain(|id| id != entry_id);
        origins.entries.remove(entry_id);
    }

    /// Clear all stored data so that "Verlauf leeren" is no longer retained.
    pub fn forget_all(&self) {
        let mut origins = self.inner.lock().expect("Ursprungs-Sperre vergiftet");
        origins.order.clear();
        origins.entries.clear();
    }
}

// -- Save -------------------------------------------------------------------

pub struct SaveOptions {
    /// Choose the target folder in a dialog, rather than the remembered or
    /// default one.
    pub choose: bool,
    pub dialog_title: String,
    /// Finder tag for each copy, in the app language (X5): "geschützt" (protected).
    pub tag: String,
    /// History can suggest a starting point for the picker, never grant access.
    pub last_directory: Option<PathBuf>,
}

/// Exports live in local app data, except in the Microsoft Store package.
/// There Windows would redirect them to a private folder, which the file
/// manager does not find under the recorded path and which disappears when the
/// app is uninstalled. The profile folder has neither problem and, unlike
/// Documents, is not part of the OneDrive folder backup.
fn exports_root(app: &AppHandle) -> tauri::Result<PathBuf> {
    if microsoft_store::packaged() {
        Ok(app.path().home_dir()?.join("unname"))
    } else {
        app.path().app_local_data_dir()
    }
}

/// The parent is either the app's Exports directory or a user-selected folder.
struct Target {
    parent: PathBuf,
    bookmark: Option<PathBuf>,
}

#[allow(clippy::too_many_arguments)]
pub async fn save(
    app: &AppHandle,
    sidecar: &SidecarState,
    directories: &SidecarRuntimeDirectories,
    bookmarks: &SecurityScopedBookmarks,
    origins: &EntryOrigins,
    entry_id: &str,
    request: Value,
    options: SaveOptions,
) -> Result<Option<Value>, SaveFailure> {
    inputs::validate_entry_id(entry_id).map_err(|error| SaveFailure::new("invalid", error))?;
    validate_tag(&options.tag).map_err(|error| SaveFailure::new("invalid", error))?;
    if !request.is_object() {
        return Err(SaveFailure::new("invalid", "Die Anfrage ist kein Objekt."));
    }
    // Explicitly the writable connection: saving requires a verified healthy
    // service, not just an reachable one.
    let connection = sidecar.writable_connection().ok_or_else(|| {
        SaveFailure::new(
            "not_ready",
            "Die lokale Verarbeitung ist nicht bereit; Speichern bleibt gesperrt.",
        )
    })?;
    let Some(target) = resolve_target(app, bookmarks, origins, entry_id, &options).await? else {
        return Ok(None);
    };
    let result = save_into(
        &connection,
        directories,
        &app.state::<DiagnosticsLog>(),
        entry_id,
        &request,
        &target,
        &options.tag,
    )
    .await;
    if let Some(key) = &target.bookmark {
        if let Err(error) = bookmarks.release(key) {
            log::warn!("Freigabe des Zielordners blieb offen: {error}");
        }
    }
    result.map(Some)
}

fn ensure_directory(path: &Path) -> io::Result<()> {
    match fs::create_dir(path) {
        Err(error) if error.kind() == io::ErrorKind::AlreadyExists => {
            // Neither Exports nor the day folder may redirect writes via a link.
            if fs::symlink_metadata(path)?.is_dir() {
                Ok(())
            } else {
                Err(error)
            }
        }
        result => result,
    }
}

const CUSTOM_FOLDER: &str = "unname %Y-%m-%d %H-%M-%S";
const SAVE_TIME: &str = "%H-%M-%S";

impl Target {
    fn managed(app_data: &Path) -> io::Result<Self> {
        fs::create_dir_all(app_data)?;
        let parent = app_data.join("Exports");
        ensure_directory(&parent)?;
        Ok(Self {
            parent,
            bookmark: None,
        })
    }

    fn output_folder(&self, now: NaiveDateTime, has_files: bool) -> io::Result<PathBuf> {
        // The sidecar still records a destination for an unchanged review.
        // Don't create an empty save folder when no copies were produced.
        if !has_files {
            return Ok(self.parent.clone());
        }
        let (parent, name) = if self.bookmark.is_some() {
            (self.parent.clone(), now.format(CUSTOM_FOLDER).to_string())
        } else {
            let day = self.parent.join(format!("unname {}", now.date()));
            ensure_directory(&day)?;
            (day, now.format(SAVE_TIME).to_string())
        };
        // Reserve the entire folder atomically, even for concurrent saves or
        // when the local clock repeats an hour. Never reuse an existing folder.
        for n in 1..=MAX_DUPLICATES {
            let folder = parent.join(numbered(&name, n));
            match fs::create_dir(&folder) {
                Ok(()) => return Ok(folder),
                Err(error) if error.kind() == io::ErrorKind::AlreadyExists => continue,
                Err(error) => return Err(error),
            }
        }
        Err(io::Error::from(io::ErrorKind::AlreadyExists))
    }
}

/// A new picker should start beside a previous save, not inside it. Older
/// exports used the selected directory itself and must keep that location.
fn save_parent(folder: &Path) -> Option<&Path> {
    let parent = folder.parent()?;
    let name = folder.file_name()?.to_str()?;
    let base = name
        .strip_suffix(')')
        .and_then(|s| s.rsplit_once(" ("))
        .filter(|(_, n)| {
            n.parse::<u32>()
                .is_ok_and(|n| (2..=MAX_DUPLICATES).contains(&n))
        })
        .map_or(name, |(base, _)| base);
    if NaiveDateTime::parse_from_str(base, CUSTOM_FOLDER).is_ok()
        || (parent.parent()?.ends_with("Exports")
            && parent.file_name()?.to_str()?.starts_with("unname ")
            && NaiveTime::parse_from_str(base, SAVE_TIME).is_ok())
    {
        Some(parent)
    } else {
        None
    }
}

async fn resolve_target(
    app: &AppHandle,
    bookmarks: &SecurityScopedBookmarks,
    origins: &EntryOrigins,
    entry_id: &str,
    options: &SaveOptions,
) -> Result<Option<Target>, SaveFailure> {
    let selected = origins.target(entry_id);
    if !options.choose {
        if let Some(key) = &selected {
            if let Ok(directory) = bookmarks.restore(key) {
                if directory.is_dir() {
                    return Ok(Some(Target {
                        parent: directory,
                        bookmark: selected,
                    }));
                }
                let _ = bookmarks.release(key);
            }
        } else if let Ok(root) = exports_root(app) {
            match Target::managed(&root) {
                Ok(target) => return Ok(Some(target)),
                Err(error) => log::warn!("Exportordner nicht verfügbar: {error}"),
            }
        }
    }
    let start = selected.as_deref().or_else(|| {
        options
            .last_directory
            .as_deref()
            .filter(|directory| directory.is_absolute())
            .map(|folder| save_parent(folder).unwrap_or(folder))
    });
    let Some(chosen) = pick_directory(app, &options.dialog_title, start).await? else {
        return Ok(None);
    };
    bookmarks
        .remember_dialog_target(&chosen)
        .map_err(|error| SaveFailure::new("target", error))?;
    origins.set_target(entry_id, &chosen);
    let directory = bookmarks
        .restore(&chosen)
        .map_err(|error| SaveFailure::new("target", error))?;
    Ok(Some(Target {
        parent: directory,
        bookmark: Some(chosen),
    }))
}

async fn pick_directory(
    app: &AppHandle,
    title: &str,
    start: Option<&Path>,
) -> Result<Option<PathBuf>, SaveFailure> {
    let (sender, receiver) = tokio::sync::oneshot::channel();
    let mut dialog = app.dialog().file().set_title(title);
    if let Some(start) = start.filter(|start| start.is_dir()) {
        dialog = dialog.set_directory(start);
    }
    dialog.pick_folder(move |path| {
        let _ = sender.send(path);
    });
    let chosen = receiver
        .await
        .map_err(|_| SaveFailure::new("target", "Der Ordnerdialog wurde unerwartet beendet."))?;
    Ok(chosen.and_then(|path| path.into_path().ok()))
}

async fn save_into(
    connection: &SidecarConnection,
    directories: &SidecarRuntimeDirectories,
    diagnostics: &DiagnosticsLog,
    entry_id: &str,
    request: &Value,
    target: &Target,
    tag: &str,
) -> Result<Value, SaveFailure> {
    let client = connection.client();
    let saved = post_json(
        &client,
        connection,
        &format!("/entries/{entry_id}/save"),
        request,
    )
    .await?;
    let staging = StagedSave::from_response(&saved, directories.job_temp())
        .map_err(|error| SaveFailure::new("staging", error))?;

    let directory = target
        .output_folder(Local::now().naive_local(), !staging.files.is_empty())
        .map_err(|error| {
            staging.remove(directories.job_temp());
            SaveFailure::new("target", error.to_string())
        })?;
    let mut published: Vec<(String, PathBuf)> = Vec::new();
    let outcome = async {
        for file in &staging.files {
            let path = publish_unique(&file.path, &directory, &file.name, &file.sha256, file.size)
                .map_err(|error| SaveFailure {
                    code: "publish".to_string(),
                    message: error,
                    file_id: Some(file.file_id.clone()),
                })?;
            // Without a tag the copy is still saved; the error names neither
            // path nor name.
            if let Err(error) = finder::set_tag(&path, tag) {
                diagnostics.record(
                    "save",
                    Severity::Warning,
                    "Finder-Tag ließ sich nicht setzen.",
                    json!({ "fehler": error }),
                );
            }
            published.push((file.file_id.clone(), path));
        }
        sync_directory(&directory).map_err(|error| SaveFailure::new("publish", error))?;
        post_json(
            &client,
            connection,
            &format!("/entries/{entry_id}/outputs"),
            &json!({
                "directory": directory.to_string_lossy(),
                "files": published
                    .iter()
                    .map(|(file_id, path)| json!({
                        "file_id": file_id,
                        "path": path.to_string_lossy(),
                    }))
                    .collect::<Vec<_>>(),
            }),
        )
        .await
    }
    .await;
    staging.remove(directories.job_temp());

    match outcome {
        Ok(entry) => Ok(json!({
            "entry": entry,
            "directory": directory.to_string_lossy(),
            "files": published
                .iter()
                .map(|(file_id, path)| json!({
                    "file_id": file_id,
                    "path": path.to_string_lossy(),
                    "name": path.file_name().map(|name| name.to_string_lossy()),
                }))
                .collect::<Vec<_>>(),
            "unchanged": saved.get("unchanged").cloned().unwrap_or(json!([])),
            "committed_mappings": saved.get("committed_mappings").cloned().unwrap_or(json!(0)),
            // The folder is synchronized; masked is allowed, the UI only
            // comments on it.
            "cloud": finder::is_cloud_location(&directory),
        })),
        Err(error) => {
            // All or nothing: what this run published goes away again. The
            // assignments in the table remain — a renewed attempt writes the
            // same short codes.
            for (_, path) in &published {
                if let Err(remove) = retry_while_busy(|| fs::remove_file(path)) {
                    log::warn!("Teilweise gespeicherte Datei blieb liegen: {remove}");
                }
            }
            // A user or sync service may have added another file during the save.
            if !staging.files.is_empty() {
                if let Err(remove) = fs::remove_dir(&directory) {
                    log::warn!("Exportordner blieb liegen: {remove}");
                }
            }
            Err(error)
        }
    }
}

async fn post_json(
    client: &reqwest::Client,
    connection: &SidecarConnection,
    path: &str,
    body: &Value,
) -> Result<Value, SaveFailure> {
    let bytes = serde_json::to_vec(body)
        .map_err(|error| SaveFailure::new("invalid", format!("Anfrage ungültig: {error}")))?;
    let response = client
        .post(format!("{}{path}", connection.base_url))
        .bearer_auth(&connection.token)
        .header(reqwest::header::CONTENT_TYPE, "application/json")
        .body(bytes)
        .send()
        .await
        .map_err(|error| SaveFailure::new("not_ready", format!("nicht erreichbar: {error}")))?;
    read_response(response).await
}

async fn read_response(response: reqwest::Response) -> Result<Value, SaveFailure> {
    let status = response.status();
    if response.content_length().unwrap_or(0) > MAX_RESPONSE_BYTES as u64 {
        return Err(SaveFailure::new("save_failed", "unerwartet große Antwort"));
    }
    let bytes = response.bytes().await.map_err(|error| {
        SaveFailure::new("save_failed", format!("Antwort nicht lesbar: {error}"))
    })?;
    if bytes.len() > MAX_RESPONSE_BYTES {
        return Err(SaveFailure::new("save_failed", "unerwartet große Antwort"));
    }
    if !status.is_success() {
        return Err(rejection(&bytes, status));
    }
    serde_json::from_slice(&bytes)
        .map_err(|error| SaveFailure::new("save_failed", format!("Antwort ungültig: {error}")))
}

/// Code, message and file of a sidecar rejection (`detail`).
fn rejection(body: &[u8], status: reqwest::StatusCode) -> SaveFailure {
    let fallback = || SaveFailure::new("save_failed", format!("Status {status}"));
    let Ok(payload) = serde_json::from_slice::<Value>(body) else {
        return fallback();
    };
    match payload.get("detail") {
        Some(Value::Object(detail)) => SaveFailure {
            code: detail
                .get("code")
                .and_then(Value::as_str)
                .unwrap_or("save_failed")
                .to_string(),
            message: detail
                .get("message")
                .and_then(Value::as_str)
                .unwrap_or_default()
                .to_string(),
            file_id: detail
                .get("file_id")
                .and_then(Value::as_str)
                .map(str::to_string),
        },
        Some(Value::String(message)) => SaveFailure::new("save_failed", message.clone()),
        _ => fallback(),
    }
}

// -- Check staging ---------------------------------------------------------

#[derive(Debug, PartialEq)]
struct StagedFile {
    file_id: String,
    name: String,
    path: PathBuf,
    sha256: String,
    size: u64,
}

#[derive(Debug)]
struct StagedSave {
    directory: PathBuf,
    files: Vec<StagedFile>,
}

impl StagedSave {
    /// Validates the sidecar's response before touching any files.
    ///
    /// The staging directory must reside in the shell's private temp area, with
    /// each file located exactly at `<Ordner>/<Datei-ID>/<Name>` using a clean
    /// filename. A sidecar pointing elsewhere receives no publication.
    fn from_response(saved: &Value, job_temp: &Path) -> Result<Self, String> {
        let directory = saved
            .get("staging_directory")
            .and_then(Value::as_str)
            .map(PathBuf::from)
            .ok_or_else(|| "Antwort ohne Bereitstellungsordner.".to_string())?;
        let root = fs::canonicalize(job_temp)
            .map_err(|error| format!("Temp-Bereich nicht lesbar: {error}"))?;
        let resolved = fs::canonicalize(&directory)
            .map_err(|error| format!("Bereitstellungsordner fehlt: {error}"))?;
        if resolved == root || !resolved.starts_with(&root) {
            return Err("Der Bereitstellungsordner liegt außerhalb des Temp-Bereichs.".to_string());
        }
        let staged = saved
            .get("staged")
            .and_then(Value::as_array)
            .ok_or_else(|| "Antwort ohne bereitgestellte Dateien.".to_string())?;
        let mut files = Vec::with_capacity(staged.len());
        for item in staged {
            let text = |key: &str| {
                item.get(key)
                    .and_then(Value::as_str)
                    .map(str::to_string)
                    .ok_or_else(|| format!("Bereitgestellte Datei ohne {key}."))
            };
            let file_id = text("file_id")?;
            let name = text("name")?;
            let path = PathBuf::from(text("path")?);
            let sha256 = text("sha256")?.to_ascii_lowercase();
            let size = item
                .get("size_bytes")
                .and_then(Value::as_u64)
                .ok_or_else(|| "Bereitgestellte Datei ohne Größe.".to_string())?;
            if !valid_id(&file_id) || !plain_file_name(&name) {
                return Err("Bereitgestellte Datei mit ungültiger Kennung oder Name.".to_string());
            }
            if path != directory.join(&file_id).join(&name) {
                return Err("Bereitgestellte Datei liegt nicht am vereinbarten Ort.".to_string());
            }
            if sha256.len() != 64 || !sha256.bytes().all(|byte| byte.is_ascii_hexdigit()) {
                return Err("Bereitgestellte Datei ohne gültige Prüfsumme.".to_string());
            }
            files.push(StagedFile {
                file_id,
                name,
                path,
                sha256,
                size,
            });
        }
        Ok(Self { directory, files })
    }

    fn remove(&self, job_temp: &Path) {
        let inside = match (
            fs::canonicalize(job_temp),
            fs::canonicalize(&self.directory),
        ) {
            (Ok(root), Ok(resolved)) => resolved != root && resolved.starts_with(root),
            _ => false,
        };
        if inside {
            if let Err(error) = fs::remove_dir_all(&self.directory) {
                log::warn!("Bereitstellungsordner blieb liegen: {error}");
            }
        }
    }
}

fn valid_id(id: &str) -> bool {
    !id.is_empty()
        && id.len() <= 128
        && id
            .bytes()
            .all(|byte| byte.is_ascii_alphanumeric() || matches!(byte, b'-' | b'_'))
}

/// A single, ordinary file name without path components.
pub(crate) fn plain_file_name(name: &str) -> bool {
    let mut components = Path::new(name).components();
    matches!(components.next(), Some(Component::Normal(part)) if part == name)
        && components.next().is_none()
        && !name.contains(['/', '\\', ':', '\0'])
        && name.len() <= 255
}

/// A finder tag: short, single-line, and non-empty.
fn validate_tag(name: &str) -> Result<(), String> {
    let length = name.chars().count();
    if (1..=64).contains(&length) && !name.chars().any(char::is_control) {
        Ok(())
    } else {
        Err("Ungültiger Name für das Finder-Tag.".to_string())
    }
}

// -- Publish ---------------------------------------------------------------

/// Example: "Invoice_protected.pdf" → "Invoice_protected (2).pdf".
fn numbered(name: &str, number: u32) -> String {
    if number <= 1 {
        return name.to_string();
    }
    match name.rfind('.').filter(|&dot| dot > 0) {
        Some(dot) => format!("{} ({number}){}", &name[..dot], &name[dot..]),
        None => format!("{name} ({number})"),
    }
}

/// Publishes a reviewed file under a free name in the target folder.
///
/// The same bytes reported by the sidecar: type, size, and SHA-256 are verified
/// before and after copying. An existing name is never overwritten; nor is a
/// file that appears between review and renaming (`persist_noclobber`).
fn publish_unique(
    staged: &Path,
    directory: &Path,
    name: &str,
    expected_hash: &str,
    expected_size: u64,
) -> Result<PathBuf, String> {
    let metadata = fs::symlink_metadata(staged)
        .map_err(|error| format!("Bereitgestellte Datei fehlt: {error}"))?;
    if !metadata.file_type().is_file() || metadata.len() != expected_size {
        return Err("Bereitgestellte Datei stimmt in Typ oder Größe nicht.".to_string());
    }
    if sha256_file(staged)? != expected_hash {
        return Err("SHA-256 der bereitgestellten Datei stimmt nicht.".to_string());
    }
    if !directory.is_dir() {
        return Err("Der Zielordner existiert nicht.".to_string());
    }
    let mut source = File::open(staged)
        .map_err(|error| format!("Bereitgestellte Datei nicht lesbar: {error}"))?;
    let mut temporary = tempfile::Builder::new()
        .prefix(".unname-")
        .tempfile_in(directory)
        .map_err(|error| format!("Im Zielordner ließ sich nichts anlegen: {error}"))?;
    let copied = io::copy(&mut source, &mut temporary)
        .map_err(|error| format!("Kopieren in den Zielordner scheiterte: {error}"))?;
    if copied != expected_size {
        return Err("Beim Kopieren kam eine andere Bytezahl an.".to_string());
    }
    temporary
        .as_file()
        .sync_all()
        .map_err(|error| format!("Die Datei ließ sich nicht dauerhaft schreiben: {error}"))?;
    if sha256_file(temporary.path())? != expected_hash {
        return Err("SHA-256 der Kopie im Zielordner stimmt nicht.".to_string());
    }
    persist_unique(temporary, directory, name)
}

fn persist_unique(
    mut temporary: tempfile::NamedTempFile,
    directory: &Path,
    name: &str,
) -> Result<PathBuf, String> {
    for number in 1..=MAX_DUPLICATES {
        let candidate = directory.join(numbered(name, number));
        match persist_when_free(temporary, |file| file.persist_noclobber(&candidate)) {
            Ok(_) => return Ok(candidate),
            Err(error) if error.error.kind() == io::ErrorKind::AlreadyExists => {
                temporary = error.file;
            }
            Err(error) => {
                return Err(format!(
                    "Die Datei ließ sich nicht veröffentlichen: {}",
                    error.error
                ))
            }
        }
    }
    Err("Im Zielordner gibt es zu viele gleichnamige Dateien.".to_string())
}

fn sync_directory(directory: &Path) -> Result<(), String> {
    #[cfg(unix)]
    File::open(directory)
        .and_then(|handle| handle.sync_all())
        .map_err(|error| format!("Zielordner ließ sich nicht synchronisieren: {error}"))?;
    #[cfg(not(unix))]
    let _ = directory;
    Ok(())
}

fn sha256_file(path: &Path) -> Result<String, String> {
    let mut input =
        File::open(path).map_err(|error| format!("Datei für SHA-256 nicht lesbar: {error}"))?;
    let mut hasher = Sha256::new();
    let mut buffer = [0_u8; 64 * 1024];
    loop {
        let read = input
            .read(&mut buffer)
            .map_err(|error| format!("Datei für SHA-256 nicht lesbar: {error}"))?;
        if read == 0 {
            break;
        }
        hasher.update(&buffer[..read]);
    }
    Ok(format!("{:x}", hasher.finalize()))
}

// -- Edit again ---------------------------------------------------------------

#[derive(Debug, Deserialize)]
pub struct FileRef {
    pub id: String,
    pub name: String,
}

/// Re-reads the originals of expired files and replaces them in the entry.
///
/// The shell reads known originals itself. For the rest — e.g. after a restart
/// — it asks via a file dialog; the selected files are matched by name. The
/// sidecar reports whether an original has changed via the hash (`changed`).
pub async fn reload(
    app: &AppHandle,
    sidecar: &SidecarState,
    origins: &EntryOrigins,
    entry_id: &str,
    files: Vec<FileRef>,
    title: String,
) -> Result<Value, String> {
    inputs::validate_entry_id(entry_id)?;
    if files.iter().any(|file| !valid_id(&file.id)) {
        return Err("Ungültige Datei-ID.".to_string());
    }
    let connection = sidecar.upload_connection().ok_or_else(|| {
        "Die lokale Verarbeitung ist nicht bereit; neue Dokumente bleiben gesperrt.".to_string()
    })?;

    let mut found: Vec<(FileRef, Part)> = Vec::new();
    let mut missing: Vec<FileRef> = Vec::new();
    for file in files {
        let read = match origins.original(entry_id, &file.id) {
            Some(path) => read_blocking(path).await.ok(),
            None => None,
        };
        match read {
            Some(part) => found.push((file, part)),
            None => missing.push(file),
        }
    }
    if !missing.is_empty() {
        let chosen = inputs::pick(app, false, title, None)
            .await?
            .unwrap_or_default();
        let mut unmatched = Vec::new();
        for file in missing {
            let wanted = Path::new(&file.name)
                .file_name()
                .map(|name| name.to_owned());
            let path = chosen
                .iter()
                .find(|path| path.file_name().map(|name| name.to_owned()) == wanted);
            match path {
                Some(path) => match read_blocking(path.clone()).await {
                    Ok(part) => found.push((file, part)),
                    Err(_) => unmatched.push(file),
                },
                None => unmatched.push(file),
            }
        }
        missing = unmatched;
    }

    let client = connection.client();
    let mut replaced = Vec::new();
    let mut failed: Vec<String> = Vec::new();
    let mut entry = Value::Null;
    for (file, part) in found {
        let url = format!(
            "{}/entries/{entry_id}/files/{}/replace",
            connection.base_url, file.id
        );
        match inputs::post_parts(&client, &connection, &url, std::slice::from_ref(&part)).await {
            Ok(response) => {
                let new_id = response
                    .get("file")
                    .and_then(|item| item.get("id"))
                    .and_then(Value::as_str)
                    .unwrap_or_default()
                    .to_string();
                if let (true, Some(path)) = (valid_id(&new_id), &part.path) {
                    origins.replace_file(entry_id, &file.id, &new_id, path);
                }
                replaced.push(json!({
                    "file_id": file.id,
                    "new_id": new_id,
                    "changed": response.get("changed").cloned().unwrap_or(json!(false)),
                }));
                if let Some(value) = response.get("entry") {
                    entry = value.clone();
                }
            }
            Err(reason) => {
                log::warn!("Original wurde nicht neu eingelesen: {reason}");
                failed.push(file.name);
            }
        }
    }
    Ok(json!({
        "entry": entry,
        "replaced": replaced,
        "missing": missing.into_iter().map(|file| file.name).collect::<Vec<_>>(),
        "failed": failed,
    }))
}

async fn read_blocking(path: PathBuf) -> Result<Part, Value> {
    tauri::async_runtime::spawn_blocking(move || inputs::read_input(&path))
        .await
        .map_err(|_| json!({ "code": "unreadable" }))?
}

// -- Review report ------------------------------------------------------------

/// Saves text at a location chosen in the dialog: the review report
/// (content-free, counters) or a restored answer (with real names, phase G) —
/// both, because the user explicitly wants to save.
///
/// The system dialog has already confirmed any overwrite. `None` means
/// cancelled.
pub async fn save_text(
    app: &AppHandle,
    title: String,
    name: String,
    content: String,
) -> Result<Option<String>, String> {
    if content.len() > MAX_TEXT_FILE_BYTES {
        return Err("Der Text ist zu groß.".to_string());
    }
    let suggested = Path::new(&name)
        .file_name()
        .map(|name| name.to_string_lossy().into_owned())
        .filter(|name| plain_file_name(name))
        .unwrap_or_else(|| "Pruefbericht.txt".to_string());
    let (sender, receiver) = tokio::sync::oneshot::channel();
    app.dialog()
        .file()
        .set_title(title)
        .set_file_name(suggested)
        .save_file(move |path| {
            let _ = sender.send(path);
        });
    let chosen = receiver
        .await
        .map_err(|_| "Der Speicherdialog wurde unerwartet beendet.".to_string())?;
    let Some(path) = chosen.and_then(|path| path.into_path().ok()) else {
        return Ok(None);
    };
    write_atomically(&path, content.as_bytes())?;
    Ok(Some(path.to_string_lossy().into_owned()))
}

pub(crate) fn write_atomically(path: &Path, content: &[u8]) -> Result<(), String> {
    let parent = path
        .parent()
        .filter(|parent| parent.is_dir())
        .ok_or_else(|| "Der gewählte Ordner existiert nicht.".to_string())?;
    let mut temporary = tempfile::Builder::new()
        .prefix(".unname-")
        .tempfile_in(parent)
        .map_err(|error| format!("Die Datei ließ sich nicht anlegen: {error}"))?;
    io::Write::write_all(&mut temporary, content)
        .and_then(|()| temporary.as_file().sync_all())
        .map_err(|error| format!("Die Datei ließ sich nicht schreiben: {error}"))?;
    persist_when_free(temporary, |file| file.persist(path))
        .map_err(|error| format!("Die Datei ließ sich nicht speichern: {}", error.error))?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn stage(root: &Path, file_id: &str, name: &str, content: &[u8]) -> (PathBuf, Value) {
        let directory = root.join("presidio-sidecar-jobs-1-x").join("save-abc");
        fs::create_dir_all(directory.join(file_id)).expect("staging");
        let path = directory.join(file_id).join(name);
        fs::write(&path, content).expect("staged file");
        let response = json!({
            "staging_directory": directory.to_string_lossy(),
            "staged": [{
                "file_id": file_id,
                "name": name,
                "path": path.to_string_lossy(),
                "sha256": format!("{:x}", Sha256::digest(content)),
                "size_bytes": content.len(),
            }],
        });
        (path, response)
    }

    #[test]
    fn same_name_copies_are_numbered_not_overwritten() {
        let root = tempfile::tempdir().expect("tempdir");
        let target = Target::managed(root.path())
            .unwrap()
            .output_folder(Local::now().naive_local(), true)
            .expect("target");
        fs::write(target.join("Rechnung_geschützt.pdf"), b"alt").expect("existing");
        let (staged, response) = stage(root.path(), "j1", "Rechnung_geschützt.pdf", b"neu");
        let save = StagedSave::from_response(&response, root.path()).expect("staging");
        let file = &save.files[0];

        let first =
            publish_unique(&staged, &target, &file.name, &file.sha256, file.size).expect("publish");
        let second = publish_unique(&staged, &target, &file.name, &file.sha256, file.size)
            .expect("publish again");

        assert_eq!(first, target.join("Rechnung_geschützt (2).pdf"));
        assert_eq!(second, target.join("Rechnung_geschützt (3).pdf"));
        assert_eq!(
            fs::read(target.join("Rechnung_geschützt.pdf")).expect("old"),
            b"alt"
        );
        assert_eq!(fs::read(first).expect("new"), b"neu");
        // No remnants of the temporary copies in the target folder.
        let names: Vec<_> = fs::read_dir(&target)
            .expect("list")
            .map(|item| item.expect("item").file_name())
            .collect();
        assert_eq!(names.len(), 3);
    }

    #[test]
    fn wrong_hash_publishes_nothing() {
        let root = tempfile::tempdir().expect("tempdir");
        let target = root.path().join("ziel");
        fs::create_dir(&target).expect("target");
        let (staged, _) = stage(root.path(), "j1", "a.txt", b"daten");

        let error = publish_unique(&staged, &target, "a.txt", &"0".repeat(64), 5)
            .expect_err("hash mismatch");

        assert!(error.contains("SHA-256"));
        assert_eq!(fs::read_dir(&target).expect("list").count(), 0);
    }

    #[test]
    fn staging_outside_temp_area_is_rejected() {
        let root = tempfile::tempdir().expect("tempdir");
        let other = tempfile::tempdir().expect("other");
        let (_, response) = stage(other.path(), "j1", "a.txt", b"x");

        let error = StagedSave::from_response(&response, root.path()).expect_err("outside");

        assert!(error.contains("außerhalb"));
    }

    #[test]
    fn staged_file_must_be_at_agreed_location() {
        let root = tempfile::tempdir().expect("tempdir");
        let (_, mut response) = stage(root.path(), "j1", "a.txt", b"x");
        let directory = response["staging_directory"]
            .as_str()
            .expect("dir")
            .to_string();
        response["staged"][0]["path"] = json!(format!("{directory}/anders/a.txt"));
        assert!(StagedSave::from_response(&response, root.path()).is_err());

        let (_, mut response) = stage(root.path(), "j1", "a.txt", b"x");
        response["staged"][0]["name"] = json!("../a.txt");
        assert!(StagedSave::from_response(&response, root.path()).is_err());

        let (_, mut response) = stage(root.path(), "j1", "a.txt", b"x");
        response["staged"][0]["file_id"] = json!("../j1");
        assert!(StagedSave::from_response(&response, root.path()).is_err());
    }

    #[test]
    fn numbering_keeps_extension() {
        assert_eq!(numbered("Brief_geschützt.docx", 1), "Brief_geschützt.docx");
        assert_eq!(
            numbered("Brief_geschützt.docx", 2),
            "Brief_geschützt (2).docx"
        );
        assert_eq!(numbered("notiz", 3), "notiz (3)");
        assert_eq!(numbered(".profil", 2), ".profil (2)");
    }

    #[test]
    fn saves_share_the_day_but_never_their_files() {
        let root = tempfile::tempdir().expect("tempdir");
        let target = Target::managed(root.path()).unwrap();
        let now: NaiveDateTime = "2026-03-09T16:23:40".parse().unwrap();
        let day = root.path().join("Exports").join("unname 2026-03-09");
        fs::create_dir(&day).unwrap();
        fs::write(day.join("legacy.txt"), b"legacy").unwrap();
        let first = target.output_folder(now, true).unwrap();
        assert_eq!(first, day.join("16-23-40"));
        fs::write(first.join("a.txt"), b"first").unwrap();
        fs::write(first.join("b.txt"), b"second").unwrap();

        let again = target.output_folder(now, true).unwrap();
        assert_eq!(again, day.join("16-23-40 (2)"));
        assert_eq!(save_parent(&again), Some(day.as_path()));
        assert_eq!(save_parent(&day), None);
        assert_eq!(fs::read_dir(&again).unwrap().count(), 0);
        fs::write(again.join("a.txt"), b"another").unwrap();
        assert_eq!(fs::read(first.join("a.txt")).unwrap(), b"first");
        assert_eq!(fs::read(day.join("legacy.txt")).unwrap(), b"legacy");
        let next = target
            .output_folder(now + chrono::Days::new(1), true)
            .unwrap();
        assert_eq!(
            next,
            target.parent.join("unname 2026-03-10").join("16-23-40")
        );
    }

    #[test]
    fn selected_folder_is_a_parent_even_on_repeated_saves() {
        let root = tempfile::tempdir().unwrap();
        let target = Target {
            parent: root.path().to_owned(),
            bookmark: Some(root.path().to_owned()),
        };
        let now: NaiveDateTime = "2026-03-09T16:23:40".parse().unwrap();
        assert_eq!(target.output_folder(now, false).unwrap(), root.path());
        assert_eq!(fs::read_dir(root.path()).unwrap().count(), 0);
        let first = target.output_folder(now, true).unwrap();
        let second = target.output_folder(now, true).unwrap();
        assert_eq!(first, root.path().join("unname 2026-03-09 16-23-40"));
        assert_eq!(second, root.path().join("unname 2026-03-09 16-23-40 (2)"));
        assert_eq!(save_parent(&first), Some(root.path()));
        assert_eq!(save_parent(&second), Some(root.path()));
        assert_eq!(save_parent(&root.path().join("Kunden")), None);
        assert_eq!(fs::read_dir(&first).unwrap().count(), 0);
    }

    #[test]
    fn concurrent_saves_reserve_distinct_folders() {
        let root = tempfile::tempdir().unwrap();
        let target = Target::managed(root.path()).unwrap();
        let now = Local::now().naive_local();
        std::thread::scope(|scope| {
            let first = scope.spawn(|| target.output_folder(now, true).unwrap());
            let second = scope.spawn(|| target.output_folder(now, true).unwrap());
            assert_ne!(first.join().unwrap(), second.join().unwrap());
        });
    }

    #[test]
    fn a_batch_reports_its_own_folder_and_a_failed_repeat_leaves_it_intact() {
        use std::io::{BufRead, BufReader, Write};
        use std::net::TcpListener;

        // Stand in for the two local sidecar responses. Capture the paths the
        // shell submits for history before accepting or rejecting the save.
        fn respond(listener: &TcpListener, status: u16, body: Value) -> Value {
            let (mut stream, _) = listener.accept().unwrap();
            let mut reader = BufReader::new(&stream);
            let mut length = 0;
            for line in reader.by_ref().lines() {
                let line = line.unwrap();
                if line.is_empty() {
                    break;
                }
                if let Some(size) = line.to_ascii_lowercase().strip_prefix("content-length:") {
                    length = size.trim().parse().unwrap();
                }
            }
            let mut request = vec![0; length];
            reader.read_exact(&mut request).unwrap();
            let request: Value = serde_json::from_slice(&request).unwrap();
            // A virus scanner looks at a copy as soon as it is there.
            #[cfg(windows)]
            if let Some(copy) = request["files"][0]["path"].as_str() {
                use crate::busy_files::other_program::{opens_for_a_moment, READ};
                opens_for_a_moment(Path::new(copy), READ);
            }
            let body = body.to_string();
            write!(
                stream,
                "HTTP/1.1 {status} X\r\ncontent-length: {}\r\nconnection: close\r\n\r\n{body}",
                body.len()
            )
            .unwrap();
            request
        }

        let root = tempfile::tempdir().unwrap();
        let dirs = SidecarRuntimeDirectories::prepare(root.path(), root.path()).unwrap();
        let target = Target::managed(root.path()).unwrap();
        let run = |status| {
            let (_, mut staged) = stage(dirs.job_temp(), "j1", "a.txt", b"one");
            let (_, second) = stage(dirs.job_temp(), "j2", "b.txt", b"two");
            staged["staged"]
                .as_array_mut()
                .unwrap()
                .push(second["staged"][0].clone());
            let listener = TcpListener::bind("127.0.0.1:0").unwrap();
            let connection =
                SidecarConnection::tcp(listener.local_addr().unwrap().port(), "test".into())
                    .unwrap();
            let server = std::thread::spawn(move || {
                respond(&listener, 200, staged);
                let reply = if status == 200 {
                    json!({"id": "e1"})
                } else {
                    json!({"detail": {"code": "history_rejected"}})
                };
                respond(&listener, status, reply)
            });
            let result = tauri::async_runtime::block_on(save_into(
                &connection,
                &dirs,
                &DiagnosticsLog::new(),
                "e1",
                &json!({}),
                &target,
                "protected",
            ));
            assert_eq!(result.is_ok(), status == 200);
            if let Err(error) = &result {
                assert_eq!(error.code, "history_rejected");
            }
            let history = server.join().unwrap();
            if let Ok(saved) = result {
                assert_eq!(saved["directory"], history["directory"]);
            }
            let directory = PathBuf::from(history["directory"].as_str().unwrap());
            assert_eq!(
                history["files"],
                json!([
                    {"file_id": "j1", "path": directory.join("a.txt")},
                    {"file_id": "j2", "path": directory.join("b.txt")}
                ])
            );
            directory
        };
        let first = run(200);
        let failed = run(409);
        assert_ne!(first, failed);
        assert!(!failed.exists());
        assert_eq!(fs::read(first.join("a.txt")).unwrap(), b"one");
        assert_eq!(fs::read(first.join("b.txt")).unwrap(), b"two");
    }

    #[cfg(unix)]
    #[test]
    fn exports_do_not_follow_redirected_folders() {
        let root = tempfile::tempdir().unwrap();
        let outside = tempfile::tempdir().unwrap();
        std::os::unix::fs::symlink(outside.path(), root.path().join("Exports")).unwrap();
        assert!(Target::managed(root.path()).is_err());
        let target = Target::managed(&root.path().join("data")).unwrap();
        let now: NaiveDateTime = "2026-03-09T16:23:40".parse().unwrap();
        let day = target.parent.join("unname 2026-03-09");
        std::os::unix::fs::symlink(outside.path(), &day).unwrap();
        assert!(target.output_folder(now, true).is_err());
        fs::remove_file(&day).unwrap();
        fs::create_dir(&day).unwrap();
        std::os::unix::fs::symlink(outside.path(), day.join("16-23-40")).unwrap();
        assert_eq!(
            target.output_folder(now, true).unwrap(),
            day.join("16-23-40 (2)")
        );
        assert_eq!(fs::read_dir(outside.path()).unwrap().count(), 0);
    }

    #[test]
    fn finder_tag_is_short_and_single_line() {
        assert!(validate_tag("geschützt").is_ok());
        assert!(validate_tag("protected").is_ok());
        for bad in ["", "a\nb", "\u{0}", &"x".repeat(65)] {
            assert!(validate_tag(bad).is_err(), "{bad:?}");
        }
    }

    #[test]
    fn sidecar_rejection_keeps_code_and_file() {
        let body = serde_json::to_vec(&json!({
            "detail": {
                "code": "export_failed",
                "message": "Text-Export konnte nicht nachgeprueft werden.",
                "file_id": "j1"
            }
        }))
        .expect("json");

        let failure = rejection(&body, reqwest::StatusCode::UNPROCESSABLE_ENTITY);

        assert_eq!(failure.code, "export_failed");
        assert_eq!(failure.file_id.as_deref(), Some("j1"));
        let plain = rejection(b"<html>", reqwest::StatusCode::BAD_GATEWAY);
        assert_eq!(plain.code, "save_failed");
        assert!(plain.message.contains("502"));
    }

    #[test]
    fn origins_remember_replace_and_forget_old_entries() {
        let origins = EntryOrigins::default();
        origins.remember_file("e1", "j1", Path::new("/Kunden/Rechnung.pdf"));
        origins.remember_file("e1", "j2", Path::new("/Kunden/Angebot.docx"));
        assert_eq!(
            origins.original("e1", "j1"),
            Some(PathBuf::from("/Kunden/Rechnung.pdf"))
        );

        origins.replace_file("e1", "j1", "j9", Path::new("/Kunden/Rechnung.pdf"));
        assert_eq!(origins.original("e1", "j1"), None);
        assert_eq!(
            origins.original("e1", "j9"),
            Some(PathBuf::from("/Kunden/Rechnung.pdf"))
        );
        assert_eq!(
            origins.original("e1", "j2"),
            Some(PathBuf::from("/Kunden/Angebot.docx"))
        );

        for index in 0..MAX_ENTRIES {
            origins.set_target(&format!("x{index}"), Path::new("/ziel"));
        }
        assert_eq!(origins.original("e1", "j9"), None);
    }

    #[test]
    fn deleted_entries_leave_no_paths() {
        let origins = EntryOrigins::default();
        origins.remember_file("e1", "j1", Path::new("/Kunden/Rechnung.pdf"));
        origins.set_target("e1", Path::new("/ziel"));
        origins.remember_file("e2", "j2", Path::new("/Kunden/Angebot.docx"));

        origins.forget("e1");
        assert_eq!(origins.original("e1", "j1"), None);
        assert_eq!(origins.target("e1"), None);
        assert_eq!(
            origins.original("e2", "j2"),
            Some(PathBuf::from("/Kunden/Angebot.docx"))
        );

        origins.forget_all();
        assert_eq!(origins.original("e2", "j2"), None);
    }

    #[test]
    fn review_report_is_written_atomically() {
        let root = tempfile::tempdir().expect("tempdir");
        let path = root.path().join("Prüfbericht.txt");
        fs::write(&path, b"alt").expect("existing");

        write_atomically(&path, "Prüfbericht\n".as_bytes()).expect("write");

        assert_eq!(fs::read_to_string(&path).expect("read"), "Prüfbericht\n");
        assert_eq!(fs::read_dir(root.path()).expect("list").count(), 1);
    }

    #[cfg(windows)]
    #[test]
    fn saving_waits_for_another_program() {
        use crate::busy_files::other_program::{opens_for_a_moment, READ, READ_AND_WRITE};

        let root = tempfile::tempdir().expect("tempdir");
        // It reads the file that is replaced …
        let path = root.path().join("source.json");
        fs::write(&path, b"alt").expect("existing");
        opens_for_a_moment(&path, READ);
        write_atomically(&path, b"neu").expect("replace");
        assert_eq!(fs::read(&path).expect("read"), b"neu");

        // … or a copy that is complete but has no name yet.
        let mut copy = tempfile::NamedTempFile::new_in(root.path()).expect("copy");
        io::Write::write_all(&mut copy, b"kopie").expect("write");
        opens_for_a_moment(copy.path(), READ_AND_WRITE);
        let published = persist_unique(copy, root.path(), "Rechnung.pdf").expect("publish");
        assert_eq!(fs::read(published).expect("read"), b"kopie");
        assert_eq!(fs::read_dir(root.path()).expect("list").count(), 2);
    }
}
