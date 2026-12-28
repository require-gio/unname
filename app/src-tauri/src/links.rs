//! Links from Settings › About. The webview names a page; the addresses are
//! fixed here, so it can never open one of its own.

use serde::Deserialize;
use tauri::AppHandle;
use tauri_plugin_opener::OpenerExt;

#[derive(Clone, Copy, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Page {
    Repository,
    Consulting,
}

impl Page {
    const fn url(self) -> &'static str {
        match self {
            Self::Repository => "https://github.com/require-gio/unname",
            Self::Consulting => "https://giolom.de",
        }
    }
}

#[tauri::command]
pub fn open_page(app: AppHandle, page: Page) -> Result<(), &'static str> {
    app.opener()
        .open_url(page.url(), None::<&str>)
        .map_err(|_| "open")
}

#[cfg(test)]
mod tests {
    use super::Page;

    #[test]
    fn only_known_pages_can_be_opened() {
        let url = |name: &str| serde_json::from_value::<Page>(name.into()).map(Page::url);
        assert_eq!(
            url("repository").unwrap(),
            "https://github.com/require-gio/unname"
        );
        assert_eq!(url("consulting").unwrap(), "https://giolom.de");
        assert!(url("https://example.com").is_err());
    }
}
