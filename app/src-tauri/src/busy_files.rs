//! Waiting for a file that another program still has open.
//!
//! Windows refuses to move, replace or delete an open file, and to rename a folder
//! while any file in it is open; macOS and Linux allow all of it. The other program
//! is a virus scanner, a backup or our own sidecar, and it is done within moments.
//! The sidecar has the same rule for its files (`busy_files.py`).

use std::fs::File;
use std::io;
use std::thread;
use std::time::{Duration, Instant};

use tempfile::{NamedTempFile, PersistError};

/// Far longer than reading a file takes, short enough for someone who waits.
const BUSY_TIMEOUT: Duration = Duration::from_secs(2);
const PAUSE: Duration = Duration::from_millis(10);

/// Repeats `action` until the file is free; returns its error when time is up.
pub fn retry_while_busy<T>(action: impl FnMut() -> io::Result<T>) -> io::Result<T> {
    let deadline = Instant::now() + BUSY_TIMEOUT;
    retry_busy_while(|| Instant::now() < deadline, action)
}

/// The same for as long as `may_wait` allows it.
pub fn retry_busy_while<T>(
    may_wait: impl Fn() -> bool,
    mut action: impl FnMut() -> io::Result<T>,
) -> io::Result<T> {
    loop {
        match action() {
            Err(error) if is_busy(&error) && may_wait() => thread::sleep(PAUSE),
            result => return result,
        }
    }
}

/// Gives a finished temporary file its name with `persist`. Another program may have
/// the file itself open or the one it replaces.
pub fn persist_when_free(
    temporary: NamedTempFile,
    persist: impl Fn(NamedTempFile) -> Result<File, PersistError>,
) -> Result<File, PersistError> {
    // `persist` consumes the file and hands it back when it fails.
    let mut pending = Some(temporary);
    retry_while_busy(|| {
        persist(pending.take().expect("temporäre Datei fehlt")).map_err(|failed| {
            pending = Some(failed.file);
            failed.error
        })
    })
    .map_err(|error| PersistError {
        error,
        file: pending.take().expect("temporäre Datei fehlt"),
    })
}

/// Access denied, sharing violation, lock violation. Other systems let us work with an
/// open file, and the same numbers mean something else there.
pub fn is_busy(error: &io::Error) -> bool {
    cfg!(windows) && matches!(error.raw_os_error(), Some(5 | 32 | 33))
}

/// The other program, for the tests of everything that waits.
#[cfg(all(test, windows))]
pub mod other_program {
    use std::fs::{File, OpenOptions};
    use std::io;
    use std::os::windows::fs::OpenOptionsExt;
    use std::path::Path;
    use std::time::Duration;

    /// What everybody else may do in the meantime. Nobody may move, replace or delete.
    pub const NOTHING: u32 = 0;
    pub const READ: u32 = 1;
    pub const READ_AND_WRITE: u32 = 3;

    pub fn opens(path: &Path, others: u32) -> io::Result<File> {
        OpenOptions::new().read(true).share_mode(others).open(path)
    }

    /// Shorter than the wait, long enough that nothing succeeds by chance.
    pub fn closes_soon(file: File) {
        std::thread::spawn(move || {
            std::thread::sleep(Duration::from_millis(300));
            drop(file);
        });
    }

    pub fn opens_for_a_moment(path: &Path, others: u32) {
        closes_soon(opens(path, others).expect("Datei der anderen Anwendung"));
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_a_busy_file_is_worth_waiting_for() {
        let mut attempts = 0;
        let error = retry_while_busy(|| -> io::Result<()> {
            attempts += 1;
            Err(io::Error::from(io::ErrorKind::NotFound))
        })
        .unwrap_err();
        assert_eq!(error.kind(), io::ErrorKind::NotFound);
        assert_eq!(attempts, 1);
    }

    #[cfg(windows)]
    #[test]
    fn a_file_that_stays_open_is_reported_when_time_is_up() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("datei");
        std::fs::write(&path, b"x").unwrap();
        let reader = other_program::opens(&path, other_program::READ).unwrap();

        let start = Instant::now();
        let error = retry_while_busy(|| std::fs::remove_file(&path)).unwrap_err();
        assert!(is_busy(&error), "{error}");
        assert!(start.elapsed() >= BUSY_TIMEOUT);

        drop(reader);
        retry_while_busy(|| std::fs::remove_file(&path)).unwrap();
    }
}
