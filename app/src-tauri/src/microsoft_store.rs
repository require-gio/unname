//! The Microsoft Store ships the same binary as the installers, wrapped in an
//! MSIX package. Two things differ there: the Store installs all updates, and
//! app data belongs into a private folder that Windows deletes on uninstall.

use std::path::PathBuf;

use tauri::{AppHandle, Manager, Runtime};
use tauri_plugin_opener::OpenerExt;

/// The Store ID from Partner Center.
const PRODUCT_PAGE: &str = "ms-windows-store://pdp/?ProductId=9N5QPJX72SKK";

/// Does this process run from an MSIX package?
///
/// Asking Windows is reliable. A folder check is not: an MSI install and a
/// package both lack the NSIS uninstaller.
#[cfg(windows)]
pub fn packaged() -> bool {
    const APPMODEL_ERROR_NO_PACKAGE: i32 = 15700;

    #[link(name = "kernel32")]
    extern "system" {
        fn GetCurrentPackageFullName(length: *mut u32, name: *mut u16) -> i32;
    }

    let mut length = 0;
    // SAFETY: with a length of 0 Windows only writes the required length and
    // accepts a null buffer.
    let status = unsafe { GetCurrentPackageFullName(&mut length, std::ptr::null_mut()) };
    status != APPMODEL_ERROR_NO_PACKAGE
}

#[cfg(not(windows))]
pub fn packaged() -> bool {
    false
}

/// The folder for local app data: WebView profile and working files.
///
/// In a package Windows redirects app data by itself, but only partly. The WebView
/// runs in processes outside of the package, and a folder that already exists, for
/// example from an installer version, is used as it is. What ends up there stays
/// on the PC after uninstalling. A path inside the package folder is not redirected
/// and always goes with the app. It is the place Windows redirects to, so data of
/// earlier versions is still found.
pub fn local_data<R: Runtime>(app: &AppHandle<R>) -> tauri::Result<PathBuf> {
    #[cfg(windows)]
    if let Some(family) = package_family() {
        return Ok(app
            .path()
            .local_data_dir()?
            .join("Packages")
            .join(family)
            .join("LocalCache")
            .join("Local")
            .join(&app.config().identifier));
    }
    app.path().app_local_data_dir()
}

#[cfg(windows)]
fn package_family() -> Option<String> {
    #[link(name = "kernel32")]
    extern "system" {
        fn GetCurrentPackageFamilyName(length: *mut u32, name: *mut u16) -> i32;
    }

    // PACKAGE_FAMILY_NAME_MAX_LENGTH is 64, plus the terminating null.
    let mut name = [0u16; 65];
    let mut length = name.len() as u32;
    // SAFETY: `length` states the size of the buffer; on success Windows sets it to
    // the number of characters written, including the null.
    let status = unsafe { GetCurrentPackageFamilyName(&mut length, name.as_mut_ptr()) };
    (status == 0).then(|| String::from_utf16_lossy(&name[..length as usize - 1]))
}

/// Version of a copy from an installer (NSIS or MSI) on the same PC. Both copies have
/// the same name in the Start menu and in the list of installed apps.
#[cfg(windows)]
pub fn installer_version() -> Option<String> {
    use winreg::{
        enums::{HKEY_CURRENT_USER, HKEY_LOCAL_MACHINE},
        RegKey,
    };

    [HKEY_LOCAL_MACHINE, HKEY_CURRENT_USER]
        .into_iter()
        .find_map(|hive| {
            RegKey::predef(hive)
                .open_subkey(r"Software\Microsoft\Windows\CurrentVersion\Uninstall")
                .ok()
                .and_then(|programs| version_among(&programs))
        })
}

#[cfg(windows)]
fn version_among(programs: &winreg::RegKey) -> Option<String> {
    programs.enum_keys().flatten().find_map(|key| {
        let program = programs.open_subkey(key).ok()?;
        let text = |name| program.get_value::<String, _>(name).ok();
        (text("DisplayName")? == "unname" && text("Publisher")? == "unname contributors")
            .then(|| text("DisplayVersion"))?
    })
}

#[cfg(not(windows))]
pub fn installer_version() -> Option<String> {
    None
}

#[tauri::command]
pub fn open_store(app: AppHandle) -> Result<(), &'static str> {
    app.opener()
        .open_url(PRODUCT_PAGE, None::<&str>)
        .map_err(|_| "open")
}

#[cfg(test)]
mod tests {
    /// On Windows this also proves that the call itself works.
    #[test]
    fn a_plain_binary_is_not_packaged() {
        assert!(!super::packaged());
        #[cfg(windows)]
        assert_eq!(super::package_family(), None);
    }

    #[cfg(windows)]
    #[test]
    fn an_installer_copy_is_recognized_by_name_and_publisher() {
        use winreg::RegKey;

        // A private registry file instead of the registry of this PC.
        let folder = tempfile::tempdir().unwrap();
        let programs = RegKey::load_app_key(folder.path().join("hive"), false).unwrap();
        let add = |key: &str, name: &str, publisher: &str, version: &str| {
            let (program, _) = programs.create_subkey(key).unwrap();
            program.set_value("DisplayName", &name).unwrap();
            program.set_value("Publisher", &publisher).unwrap();
            program.set_value("DisplayVersion", &version).unwrap();
        };
        programs.create_subkey("no values").unwrap();
        add("other", "unname", "Someone else", "9.9.9");
        assert_eq!(super::version_among(&programs), None);

        add("{115CBE67}", "unname", "unname contributors", "0.2.0");
        assert_eq!(super::version_among(&programs).as_deref(), Some("0.2.0"));
    }
}
