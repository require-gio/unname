//! Wait for encrypted view writes and the review queue before closing or quitting.

use std::sync::Mutex;

use tauri::{AppHandle, Emitter, Manager, Window};

const FLUSH_EVENT: &str = "draft://flush";

#[derive(Clone, Debug, PartialEq)]
enum Request {
    Close(String),
    Exit(Option<i32>),
}

#[derive(Default)]
struct Guard {
    ready: bool,
    allowed: bool,
    installing: bool,
    pending: Option<Request>,
}

impl Guard {
    fn begin(&mut self, request: Request) -> Option<bool> {
        if self.installing {
            return Some(false);
        }
        if !self.ready || self.allowed {
            return None;
        }
        let first = self.pending.is_none();
        // Quitting takes precedence over a window close already being flushed.
        if first || matches!(request, Request::Exit(_)) {
            self.pending = Some(request);
        }
        Some(first)
    }

    fn finish(&mut self, success: bool) -> Option<Request> {
        let request = self.pending.take();
        self.allowed = success;
        request.filter(|_| success)
    }
}

#[derive(Default)]
pub struct EntryLifecycle(Mutex<Guard>);

impl EntryLifecycle {
    /// While swapping the app bundle, neither closing the last window nor quitting
    /// should race the installer. The UI has already flushed the active entry.
    pub fn start_install(&self) -> bool {
        let mut guard = self.0.lock().expect("entry lifecycle lock");
        if guard.pending.is_some() || guard.allowed || guard.installing {
            return false;
        }
        guard.installing = true;
        true
    }

    pub fn finish_install(&self, success: bool) {
        let mut guard = self.0.lock().expect("entry lifecycle lock");
        guard.installing = false;
        guard.allowed = success;
    }
}

fn begin(app: &AppHandle, request: Request) -> bool {
    let state = app.state::<EntryLifecycle>();
    let action = state.0.lock().expect("entry lifecycle lock").begin(request);
    match action {
        None => false,
        Some(false) => true,
        Some(true) => {
            if app.emit_to("main", FLUSH_EVENT, ()).is_ok() {
                true
            } else {
                state.0.lock().expect("entry lifecycle lock").finish(false);
                false
            }
        }
    }
}

pub fn request_close(window: &Window) -> bool {
    begin(
        window.app_handle(),
        Request::Close(window.label().to_owned()),
    )
}

pub fn request_exit(app: &AppHandle, code: Option<i32>) -> bool {
    begin(app, Request::Exit(code))
}

#[tauri::command]
pub fn set_entry_close_guard(state: tauri::State<'_, EntryLifecycle>, enabled: bool) {
    let mut guard = state.0.lock().expect("entry lifecycle lock");
    guard.ready = enabled;
    guard.allowed = false;
}

#[tauri::command]
pub fn finish_entry_flush(app: AppHandle, success: bool) -> Result<(), String> {
    let request = app
        .state::<EntryLifecycle>()
        .0
        .lock()
        .expect("entry lifecycle lock")
        .finish(success);
    match request {
        Some(Request::Close(label)) => {
            if let Some(window) = app.get_webview_window(&label) {
                window.destroy().map_err(|error| error.to_string())?;
            }
        }
        Some(Request::Exit(code)) => app.exit(code.unwrap_or(0)),
        None => {}
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_failed_install_resumes_the_normal_close_guard() {
        let state = EntryLifecycle::default();
        state.0.lock().unwrap().ready = true;
        assert!(state.start_install());
        assert_eq!(
            state.0.lock().unwrap().begin(Request::Exit(None)),
            Some(false)
        );
        state.finish_install(false);
        assert_eq!(
            state.0.lock().unwrap().begin(Request::Exit(None)),
            Some(true)
        );
        assert!(!state.start_install());
    }

    #[test]
    fn exit_waits_for_flush_and_overrides_a_pending_window_close() {
        let mut guard = Guard {
            ready: true,
            ..Guard::default()
        };
        assert_eq!(guard.begin(Request::Close("main".into())), Some(true));
        assert_eq!(guard.begin(Request::Exit(Some(0))), Some(false));
        assert_eq!(guard.finish(true), Some(Request::Exit(Some(0))));
        assert_eq!(guard.begin(Request::Exit(Some(0))), None);
    }

    #[test]
    fn failed_flush_keeps_the_window_open_and_allows_retry() {
        let mut guard = Guard {
            ready: true,
            ..Guard::default()
        };
        assert_eq!(guard.begin(Request::Close("main".into())), Some(true));
        assert_eq!(guard.finish(false), None);
        assert_eq!(guard.begin(Request::Close("main".into())), Some(true));
    }
}
