//! The system window: dock progress, notifications, and screen sharing.
//!
//! - **Progress:** The UI queries the job progress anyway and forwards the
//!   fraction; the dock icon displays it as a bar.
//! - **Notification:** „n Dateien fertig", only when the window is not in the
//!   foreground, and without the filename: notifications land in the
//!   notification center and on the lock screen.
//! - **Screen sharing:** On request, macOS hides the window in recordings
//!   (`NSWindowSharingNone`). Not every recording respects this; the settings
//!   text states that. The shell remembers the choice, not the sidecar: it must
//!   apply before the sidecar starts.

use std::fs;
use std::path::{Path, PathBuf};
use std::sync::Mutex;

use serde::{Deserialize, Serialize};
use tauri::window::{ProgressBarState, ProgressBarStatus};
use tauri::{AppHandle, Manager, Runtime, WebviewWindow, WebviewWindowBuilder};
use tauri_plugin_notification::NotificationExt;

use crate::busy_files::retry_while_busy;
#[cfg(windows)]
use crate::microsoft_store;

const SETTINGS_FILE: &str = "window.json";
const MAIN_WINDOW: &str = "main";

/// Window settings, stored in the shell.
#[derive(Clone, Debug, Default, Deserialize, PartialEq, Serialize)]
pub struct WindowSettings {
    /// Hide window in screen shares and screenshots.
    #[serde(default)]
    pub hide_from_capture: bool,
}

pub struct WindowPreferences {
    path: PathBuf,
    current: Mutex<WindowSettings>,
}

impl WindowPreferences {
    /// Reads the stored choice. If it is missing or unreadable, defaults apply
    /// (all off).
    pub fn open(app_data: &Path) -> Self {
        let path = app_data.join(SETTINGS_FILE);
        let current = retry_while_busy(|| fs::read(&path))
            .ok()
            .and_then(|raw| serde_json::from_slice(&raw).ok())
            .unwrap_or_default();
        Self {
            path,
            current: Mutex::new(current),
        }
    }

    pub fn get(&self) -> WindowSettings {
        self.current
            .lock()
            .unwrap_or_else(|poison| poison.into_inner())
            .clone()
    }

    pub fn set(&self, settings: WindowSettings) -> Result<(), String> {
        let content = serde_json::to_vec_pretty(&settings).map_err(|error| error.to_string())?;
        if let Some(parent) = self.path.parent() {
            fs::create_dir_all(parent).map_err(|error| error.to_string())?;
        }
        crate::saving::write_atomically(&self.path, &content)?;
        *self
            .current
            .lock()
            .unwrap_or_else(|poison| poison.into_inner()) = settings;
        Ok(())
    }
}

/// Creates the window from `tauri.conf.json`. It has `create: false` there, because
/// the old form history can only be deleted while no WebView has it open.
pub fn open<R: Runtime>(app: &AppHandle<R>) -> tauri::Result<()> {
    let config = app
        .config()
        .app
        .windows
        .iter()
        .find(|window| window.label == MAIN_WINDOW)
        .ok_or(tauri::Error::WindowNotFound)?;
    let window = WebviewWindowBuilder::from_config(app, config)?;
    #[cfg(windows)]
    let window = {
        let data = microsoft_store::local_data(app)?;
        let shared = app.path().app_local_data_dir()?;
        forget_form_history(&shared);
        if data != shared {
            forget_form_history(&data);
            // Version 1.0.0 from the Store kept its profile outside of the package.
            // Without an installer version nobody uses it any more.
            if microsoft_store::installer_version().is_none() {
                remove_profile(&shared);
            }
        }
        window.data_directory(data)
    };
    window.build()?;
    Ok(())
}

/// Deletes what WebView2 remembered from text fields.
///
/// Up to version 1.0.0 its form history was on: everything typed or pasted,
/// including whole letters, stayed readable in the database `Web Data`, even in
/// fields with `autocomplete="off"`. `generalAutofillEnabled: false` stops that
/// but keeps the old entries. The WebView creates the file again without them.
#[cfg(any(windows, test))]
fn forget_form_history(webview_data: &Path) {
    let profile = webview_data.join("EBWebView").join("Default");
    for name in ["Web Data", "Web Data-journal"] {
        match retry_while_busy(|| fs::remove_file(profile.join(name))) {
            Err(error) if error.kind() != std::io::ErrorKind::NotFound => {
                log::warn!("Formularverlauf ließ sich nicht löschen: {error}");
            }
            _ => {}
        }
    }
}

#[cfg(windows)]
fn remove_profile(webview_data: &Path) {
    match fs::remove_dir_all(webview_data.join("EBWebView")) {
        Err(error) if error.kind() != std::io::ErrorKind::NotFound => {
            log::warn!("Altes WebView-Profil ließ sich nicht löschen: {error}");
        }
        _ => {}
    }
}

fn main_window<R: Runtime>(app: &AppHandle<R>) -> Option<WebviewWindow<R>> {
    app.get_webview_window(MAIN_WINDOW)
}

/// Applies the stored choice to the window (on startup and after every change).
pub fn apply<R: Runtime>(app: &AppHandle<R>, settings: &WindowSettings) -> Result<(), String> {
    let window = main_window(app).ok_or("Kein Hauptfenster.")?;
    window
        .set_content_protected(settings.hide_from_capture)
        .map_err(|error| error.to_string())
}

/// Fraction 0…1 as percentage for the dock; clamped outside the range.
fn percent(fraction: f64) -> u64 {
    if fraction.is_nan() {
        return 0;
    }
    (fraction.clamp(0.0, 1.0) * 100.0).round() as u64
}

/// Zeigt den Fortschritt am Dock-Symbol; `None` nimmt den Balken weg.
pub fn set_progress<R: Runtime>(app: &AppHandle<R>, fraction: Option<f64>) -> Result<(), String> {
    let window = main_window(app).ok_or("Kein Hauptfenster.")?;
    let state = match fraction {
        Some(fraction) => ProgressBarState {
            status: Some(ProgressBarStatus::Normal),
            progress: Some(percent(fraction)),
        },
        None => ProgressBarState {
            status: Some(ProgressBarStatus::None),
            progress: None,
        },
    };
    window
        .set_progress_bar(state)
        .map_err(|error| error.to_string())
}

/// Short, single-line, no control characters: the text comes from the
/// dictionary and must not be able to hold a filename that breaks a line.
fn valid_text(text: &str) -> bool {
    let length = text.chars().count();
    (1..=120).contains(&length) && !text.chars().any(char::is_control)
}

/// Sends a notification for „n Dateien fertig" only when the window is not in
/// front. Returns whether a notification was sent.
pub fn notify_finished<R: Runtime>(
    app: &AppHandle<R>,
    title: &str,
    body: &str,
) -> Result<bool, String> {
    if !valid_text(title) || !valid_text(body) {
        return Err("Ungültiger Mitteilungstext.".to_string());
    }
    let in_front = main_window(app)
        .map(|window| window.is_focused().unwrap_or(false) && window.is_visible().unwrap_or(false))
        .unwrap_or(false);
    if in_front {
        return Ok(false);
    }
    app.notification()
        .builder()
        .title(title)
        .body(body)
        .show()
        .map_err(|error| error.to_string())?;
    Ok(true)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn fraction_is_clamped_to_percent() {
        assert_eq!(percent(0.0), 0);
        assert_eq!(percent(0.504), 50);
        assert_eq!(percent(1.0), 100);
        assert_eq!(percent(-1.0), 0);
        assert_eq!(percent(7.0), 100);
        assert_eq!(percent(f64::NAN), 0);
    }

    #[test]
    fn notification_text_is_short_and_single_line() {
        assert!(valid_text("3 Dateien fertig"));
        assert!(!valid_text(""));
        assert!(!valid_text("a\nb"));
        assert!(!valid_text(&"x".repeat(121)));
    }

    #[test]
    fn form_history_is_deleted_and_the_rest_of_the_profile_stays() {
        let directory = tempfile::tempdir().unwrap();
        forget_form_history(directory.path());

        let profile = directory.path().join("EBWebView").join("Default");
        fs::create_dir_all(profile.join("Local Storage")).unwrap();
        for name in ["Web Data", "Web Data-journal", "Preferences"] {
            fs::write(profile.join(name), "Erika Mustermann").unwrap();
        }
        forget_form_history(directory.path());

        assert!(!profile.join("Web Data").exists());
        assert!(!profile.join("Web Data-journal").exists());
        assert!(profile.join("Preferences").exists());
        assert!(profile.join("Local Storage").is_dir());
    }

    /// Without `create: false` Tauri would open the window before the history is
    /// deleted, and the WebView would hold the file open.
    #[test]
    fn the_window_is_ours_to_open_and_remembers_no_input() {
        let config: serde_json::Value =
            serde_json::from_str(include_str!("../tauri.conf.json")).unwrap();
        for window in config["app"]["windows"].as_array().unwrap() {
            assert_eq!(window["create"], false);
            assert_eq!(window["generalAutofillEnabled"], false);
        }
    }

    #[test]
    fn choice_is_remembered_and_default_applies_without_file() {
        let directory = tempfile::tempdir().unwrap();
        let preferences = WindowPreferences::open(directory.path());
        assert_eq!(preferences.get(), WindowSettings::default());
        preferences
            .set(WindowSettings {
                hide_from_capture: true,
            })
            .unwrap();
        #[cfg(windows)]
        {
            use crate::busy_files::other_program::{opens_for_a_moment, NOTHING};
            opens_for_a_moment(&directory.path().join(SETTINGS_FILE), NOTHING);
        }
        let reopened = WindowPreferences::open(directory.path());
        assert!(reopened.get().hide_from_capture);

        fs::write(directory.path().join(SETTINGS_FILE), b"kaputt").unwrap();
        assert_eq!(
            WindowPreferences::open(directory.path()).get(),
            WindowSettings::default()
        );
    }
}
