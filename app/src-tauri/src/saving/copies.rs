//! Only a saved export can be opened or downloaded. Resolve IDs against the
//! local entry again so the webview cannot nominate a path or a checksum.

use std::fs::{self, File};
use std::io::{self, Read, Write};
use std::path::{Path, PathBuf};

use serde::Serialize;
use serde_json::Value;
use sha2::{Digest, Sha256};
use tauri::{AppHandle, Manager};
use tauri_plugin_opener::OpenerExt;
use zip::{write::SimpleFileOptions, CompressionMethod, ZipWriter};

use super::{
    numbered, persist_unique, plain_file_name, read_response, validate_tag, MAX_DUPLICATES,
};
use crate::clipboard::{self, CopyKind};
use crate::finder;
use crate::inputs::{self, validate_entry_id, Part};
use crate::platform_security::SecurityScopedBookmarks;
use crate::sidecar::{SidecarConnection, SidecarState};

#[derive(Debug, PartialEq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum CopyError {
    Unavailable,
    Changed,
    Cloud,
    Open,
    Download,
    Copy,
}

use CopyError::{Changed, Cloud, Download, Open, Unavailable};

struct Copy {
    name: String,
    size: u64,
    hash: String,
}

struct Selection {
    folder: PathBuf,
    files: Vec<Copy>,
}

fn published_name(name: &str, planned: &str) -> bool {
    if !plain_file_name(name) || !plain_file_name(planned) {
        return false;
    }
    let Some((stem, ext)) = name.rsplit_once('.') else {
        return false;
    };
    if !matches!(
        ext.to_ascii_lowercase().as_str(),
        "pdf"
            | "docx"
            | "xlsx"
            | "csv"
            | "txt"
            | "text"
            | "md"
            | "markdown"
            | "json"
            | "png"
            | "jpg"
            | "jpeg"
    ) {
        return false;
    }
    // The sidecar keeps its proposed name even when the shell had to number it.
    name == planned
        || stem
            .strip_suffix(')')
            .and_then(|s| s.rsplit_once(" ("))
            .and_then(|(_, n)| n.parse::<u32>().ok())
            .is_some_and(|n| (2..=MAX_DUPLICATES).contains(&n) && numbered(planned, n) == name)
}

impl Selection {
    fn from_entry(
        entry: &Value,
        export_id: Option<&str>,
        file_id: Option<&str>,
    ) -> Result<Self, CopyError> {
        let latest = entry["exports"].as_array().and_then(|all| all.last());
        let (save, directory, id_key, path_key) = match latest {
            Some(save) if export_id.is_some() && save["id"].as_str() == export_id => {
                (save, &save["directory"], "file_id", "path")
            }
            None if export_id.is_none() => (entry, &entry["output_dir"], "id", "output_path"),
            _ => return Err(Unavailable),
        };
        let folder = PathBuf::from(directory.as_str().ok_or(Unavailable)?);
        if !folder.is_absolute() {
            return Err(Unavailable);
        }
        let mut files = Vec::new();
        for row in save["files"].as_array().ok_or(Unavailable)? {
            let output = &row["output"];
            if output["status"] != "saved" || (file_id.is_some() && row[id_key].as_str() != file_id)
            {
                continue;
            }
            let path = Path::new(row[path_key].as_str().ok_or(Unavailable)?);
            let name = path
                .file_name()
                .and_then(|s| s.to_str())
                .ok_or(Unavailable)?;
            let planned = output["name"].as_str().ok_or(Unavailable)?;
            if path.parent() != Some(&folder) || !published_name(name, planned) {
                return Err(Unavailable);
            }
            files.push(Copy {
                name: name.to_owned(),
                size: output["size_bytes"].as_u64().ok_or(Unavailable)?,
                hash: output["sha256"]
                    .as_str()
                    .ok_or(Unavailable)?
                    .to_ascii_lowercase(),
            });
        }
        if files.is_empty() || (file_id.is_some() && files.len() != 1) {
            return Err(Unavailable);
        }
        Ok(Self { folder, files })
    }

    async fn load(
        connection: Option<SidecarConnection>,
        entry_id: &str,
        export_id: Option<&str>,
        file_id: Option<&str>,
    ) -> Result<Self, CopyError> {
        validate_entry_id(entry_id).map_err(|_| Unavailable)?;
        let connection = connection.ok_or(Unavailable)?;
        let response = connection
            .client()
            .get(format!("{}/entries/{entry_id}", connection.base_url))
            .bearer_auth(&connection.token)
            .send()
            .await
            .map_err(|_| Unavailable)?;
        let entry = read_response(response).await.map_err(|_| Unavailable)?;
        if entry["id"] != entry_id || entry["kind"] != "documents" {
            return Err(Unavailable);
        }
        Self::from_entry(&entry, export_id, file_id)
    }
}

/// A custom save uses its parent folder's grant. Legacy saves are themselves
/// the dialog target, and app-managed exports need no bookmark.
pub fn with_folder<T>(app: &AppHandle, folder: &Path, work: impl FnOnce(&Path) -> T) -> T {
    with_bookmark(&app.state::<SecurityScopedBookmarks>(), folder, work)
}

fn with_bookmark<T>(
    bookmarks: &SecurityScopedBookmarks,
    folder: &Path,
    work: impl FnOnce(&Path) -> T,
) -> T {
    let parent = super::save_parent(folder).map(|key| (key, folder.file_name()));
    for (key, child) in std::iter::once((folder, None)).chain(parent) {
        if let Ok(mut resolved) = bookmarks.restore(key) {
            if let Some(name) = child {
                resolved.push(name);
            }
            let result = work(&resolved);
            let _ = bookmarks.release(key);
            return result;
        }
    }
    work(folder)
}

impl Copy {
    fn transfer(&self, path: &Path, out: impl Write) -> Result<(), CopyError> {
        if !fs::symlink_metadata(path)
            .map_err(|_| Unavailable)?
            .is_file()
        {
            return Err(Changed);
        }
        if finder::state(path) == finder::CloudState::NotDownloaded {
            finder::start_download(path).map_err(|_| Unavailable)?;
            return Err(Cloud);
        }
        // A sync provider may replace the file while we're reading it.
        finder::read_coordinated(path, |granted| self.write_verified(granted, out))
            .map_err(|_| Unavailable)?
    }

    // Hash the same bytes we write. The destination is private until the entire
    // selection verifies, including the final member of a large archive.
    fn write_verified(&self, path: &Path, mut out: impl Write) -> Result<(), CopyError> {
        let metadata = fs::symlink_metadata(path).map_err(|_| Unavailable)?;
        if !metadata.is_file() || metadata.len() != self.size {
            return Err(Changed);
        }
        let mut file = File::open(path).map_err(|_| Unavailable)?;
        let mut hash = Sha256::new();
        let mut size = 0;
        let mut buffer = [0; 64 * 1024];
        loop {
            let count = file.read(&mut buffer).map_err(|_| Unavailable)?;
            if count == 0 {
                break;
            }
            size += count as u64;
            if size > self.size {
                return Err(Changed);
            }
            hash.update(&buffer[..count]);
            out.write_all(&buffer[..count]).map_err(|_| Download)?;
        }
        if size != self.size || format!("{:x}", hash.finalize()) != self.hash {
            return Err(Changed);
        }
        Ok(())
    }
}

fn download(
    folder: &Path,
    files: &[Copy],
    downloads: &Path,
    archive_name: &str,
) -> Result<PathBuf, CopyError> {
    let mut temp = tempfile::Builder::new()
        .prefix(".unname-")
        .tempfile_in(downloads)
        .map_err(|_| Download)?;
    let name = if let [file] = files {
        file.transfer(&folder.join(&file.name), &mut temp)?;
        &file.name
    } else {
        let mut zip = ZipWriter::new(temp.as_file_mut());
        let options = SimpleFileOptions::default().compression_method(CompressionMethod::Stored);
        for file in files {
            zip.start_file(&file.name, options.large_file(file.size >= u32::MAX as u64))
                .map_err(|_| Download)?;
            file.transfer(&folder.join(&file.name), &mut zip)?;
        }
        zip.finish().map_err(|_| Download)?;
        archive_name
    };
    temp.as_file().sync_all().map_err(|_| Download)?;
    persist_unique(temp, downloads, name).map_err(|_| Download)
}

#[cfg(target_os = "macos")]
fn downloads_directory(_app: &AppHandle) -> Result<PathBuf, CopyError> {
    // In a sandbox HOME points inside the container.
    use objc2_foundation::{NSFileManager, NSSearchPathDirectory, NSSearchPathDomainMask};
    NSFileManager::defaultManager()
        .URLsForDirectory_inDomains(
            NSSearchPathDirectory::DownloadsDirectory,
            NSSearchPathDomainMask::UserDomainMask,
        )
        .firstObject()
        .and_then(|url| url.to_file_path())
        .ok_or(Download)
}

#[cfg(not(target_os = "macos"))]
fn downloads_directory(app: &AppHandle) -> Result<PathBuf, CopyError> {
    app.path().download_dir().map_err(|_| Download)
}

#[tauri::command]
pub async fn open_saved_file(
    app: AppHandle,
    entry_id: String,
    export_id: Option<String>,
    file_id: String,
) -> Result<(), CopyError> {
    let connection = app.state::<SidecarState>().connection();
    let selection =
        Selection::load(connection, &entry_id, export_id.as_deref(), Some(&file_id)).await?;
    tauri::async_runtime::spawn_blocking(move || {
        with_folder(&app, &selection.folder, |folder| {
            let file = &selection.files[0];
            let path = folder.join(&file.name);
            file.transfer(&path, io::sink())?;
            app.opener()
                .open_path(path.to_string_lossy().into_owned(), None::<&str>)
                .map_err(|_| Open)
        })
    })
    .await
    .map_err(|_| Open)?
}

/// The text goes from the sidecar to the clipboard without passing the webview.
#[tauri::command]
pub async fn copy_saved_text(
    app: AppHandle,
    entry_id: String,
    export_id: Option<String>,
    file_id: String,
) -> Result<(), CopyError> {
    let connection = app
        .state::<SidecarState>()
        .upload_connection()
        .ok_or(Unavailable)?;
    let selection = Selection::load(
        Some(connection.clone()),
        &entry_id,
        export_id.as_deref(),
        Some(&file_id),
    )
    .await?;
    let handle = app.clone();
    let part = tauri::async_runtime::spawn_blocking(move || {
        with_folder(&handle, &selection.folder, |folder| {
            let file = &selection.files[0];
            let mut content = Vec::new();
            file.transfer(&folder.join(&file.name), &mut content)?;
            Ok(Part {
                name: file.name.clone(),
                content,
                path: None,
            })
        })
    })
    .await
    .map_err(|_| Unavailable)??;
    let url = format!("{}/text/from-file", connection.base_url);
    let response = inputs::post_parts(&connection.client(), &connection, &url, &[part])
        .await
        .map_err(|_| CopyError::Copy)?;
    let text = response["text"].as_str().ok_or(CopyError::Copy)?;
    clipboard::copy(&app, text, CopyKind::Masked).map_err(|_| CopyError::Copy)?;
    Ok(())
}

#[tauri::command]
pub async fn download_saved_files(
    app: AppHandle,
    entry_id: String,
    export_id: Option<String>,
    file_id: Option<String>,
    tag: String,
) -> Result<String, CopyError> {
    validate_tag(&tag).map_err(|_| Download)?;
    let connection = app.state::<SidecarState>().writable_connection();
    let selection = Selection::load(
        connection,
        &entry_id,
        export_id.as_deref(),
        file_id.as_deref(),
    )
    .await?;
    tauri::async_runtime::spawn_blocking(move || {
        let downloads = downloads_directory(&app)?;
        fs::create_dir_all(&downloads).map_err(|_| Download)?;
        let archive = format!("unname {}.zip", chrono::Local::now().date_naive());
        let path = with_folder(&app, &selection.folder, |folder| {
            download(folder, &selection.files, &downloads, &archive)
        })?;
        let _ = finder::set_tag(&path, &tag);
        Ok(path
            .file_name()
            .ok_or(Download)?
            .to_string_lossy()
            .into_owned())
    })
    .await
    .map_err(|_| Download)?
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn output(name: &str, data: &[u8]) -> Value {
        json!({
            "status":"saved", "name": name, "size_bytes": data.len(),
            "sha256": format!("{:x}", Sha256::digest(data))
        })
    }

    fn entry(folder: &Path) -> Value {
        json!({
            "exports": [
                {"id":"previous", "files":[]},
                {"id":"latest", "directory": folder, "files":[
                    {"file_id":"1", "path": folder.join("Karte (2).pdf"), "output":output("Karte.pdf", b"one")},
                    {"file_id":"2", "path": folder.join("Notiz.txt"), "output":output("Notiz.txt", b"two")},
                    {"file_id":"3", "path":null, "output":{"status":"unchanged"}}
                ]}
            ]
        })
    }

    #[test]
    fn only_the_requested_saved_version_can_be_used() {
        let folder = tempfile::tempdir().unwrap();
        let data = entry(folder.path());
        let select = |export, id| Selection::from_entry(&data, export, id);
        assert!(select(None, Some("1")).is_err());
        assert!(select(Some("previous"), None).is_err());
        assert!(select(Some("latest"), Some("3")).is_err());
        assert!(select(Some("latest"), Some("missing")).is_err());
        let single = select(Some("latest"), Some("1")).unwrap();
        assert_eq!(single.files.len(), 1);
        assert_eq!(single.files[0].name, "Karte (2).pdf");
        assert_eq!(select(Some("latest"), None).unwrap().files.len(), 2);
    }

    #[cfg(all(target_os = "macos", debug_assertions))]
    #[test]
    fn a_reopened_parent_bookmark_keeps_the_save_subfolder() {
        let root = tempfile::tempdir().unwrap();
        let data = root.path().join("app-data");
        let parent = root.path().join("chosen");
        fs::create_dir(&parent).unwrap();
        let folder = parent.join("unname 2026-03-09 16-23-40 (2)");
        fs::create_dir(&folder).unwrap();
        SecurityScopedBookmarks::new(&data)
            .unwrap()
            .remember_dialog_target(&parent)
            .unwrap();
        let bookmarks = SecurityScopedBookmarks::new(&data).unwrap();
        for path in [&parent, &folder] {
            assert_eq!(
                with_bookmark(&bookmarks, path, Path::to_owned),
                fs::canonicalize(path).unwrap()
            );
        }
    }

    #[test]
    fn legacy_download_preserves_the_original_and_never_overwrites() {
        let folder = tempfile::tempdir().unwrap();
        let path = folder.path().join("Karte.pdf");
        fs::write(&path, b"one").unwrap();
        let data = json!({"output_dir":folder.path(), "files":[
            {"id":"1","output_path":path,"output":output("Karte.pdf",b"one")}
        ]});
        let selected = Selection::from_entry(&data, None, Some("1")).unwrap();
        let copy = download(
            &selected.folder,
            &selected.files,
            folder.path(),
            "unused.zip",
        )
        .unwrap();
        assert_eq!(copy, folder.path().join("Karte (2).pdf"));
        assert_eq!(fs::read(copy).unwrap(), b"one");
        assert_eq!(fs::read(path).unwrap(), b"one");
    }

    #[test]
    fn rejects_redirects_unrelated_names_and_executable_extensions() {
        let folder = tempfile::tempdir().unwrap();
        let mut data = entry(folder.path());
        for path in [
            "../Karte.pdf",
            "Other.pdf",
            "Karte.pdf.exe",
            "Karte (0).pdf",
        ] {
            data["exports"][1]["files"][0]["path"] = json!(folder.path().join(path));
            assert!(Selection::from_entry(&data, Some("latest"), Some("1")).is_err());
        }
        assert!(!published_name("Dokument.exe", "Dokument.exe"));
        assert!(published_name("Test (23).DOCX", "Test.DOCX"));
    }

    #[test]
    fn failed_batch_leaves_no_download_and_success_has_only_verified_members() {
        let source = tempfile::tempdir().unwrap();
        let target = tempfile::tempdir().unwrap();
        let selection = Selection::from_entry(&entry(source.path()), Some("latest"), None).unwrap();
        let run = || {
            download(
                &selection.folder,
                &selection.files,
                target.path(),
                "unname.zip",
            )
        };
        fs::write(source.path().join("Karte (2).pdf"), b"one").unwrap();
        assert_eq!(run(), Err(Unavailable));
        fs::write(source.path().join("Notiz.txt"), b"bad").unwrap();
        assert_eq!(run(), Err(Changed));
        assert_eq!(fs::read_dir(target.path()).unwrap().count(), 0);
        fs::write(source.path().join("Notiz.txt"), b"two").unwrap();
        let mut zip = zip::ZipArchive::new(File::open(run().unwrap()).unwrap()).unwrap();
        assert_eq!(zip.len(), 2);
        for (name, expected) in [("Karte (2).pdf", "one"), ("Notiz.txt", "two")] {
            let mut bytes = String::new();
            zip.by_name(name)
                .unwrap()
                .read_to_string(&mut bytes)
                .unwrap();
            assert_eq!(bytes, expected);
        }
        assert_eq!(run().unwrap(), target.path().join("unname (2).zip"));
    }

    #[cfg(unix)]
    #[test]
    fn refuses_a_symlink_even_when_its_contents_match() {
        let root = tempfile::tempdir().unwrap();
        let selection =
            Selection::from_entry(&entry(root.path()), Some("latest"), Some("2")).unwrap();
        let file = &selection.files[0];
        let link = root.path().join(&file.name);
        let target = root.path().join("original.txt");
        fs::write(&target, b"two").unwrap();
        std::os::unix::fs::symlink(target, &link).unwrap();
        assert_eq!(file.transfer(&link, io::sink()), Err(Changed));
    }
}
