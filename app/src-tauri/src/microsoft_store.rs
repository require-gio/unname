//! The Microsoft Store ships the same binary as the installers, wrapped in an
//! MSIX package. Two things differ there: the Store installs all updates, and
//! Windows redirects app data into a private folder that it deletes on
//! uninstall.

use tauri::AppHandle;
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
    }
}
