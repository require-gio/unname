"""Job isolation, progress, worker pool and TTL deletion."""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event, Timer

import pytest

from presidio_sidecar.detection import (
    DetectionResult,
    DuplicateReviewCapacityError,
    Finding,
    FindingSource,
)
from presidio_sidecar.extraction import DocumentExtractor, SegmentKind
from presidio_sidecar.jobs import (
    JobManager,
    JobNotFoundError,
    JobNotReadyError,
    JobStatus,
    RestoredJob,
)
from presidio_sidecar.processing import ProcessingMode, ProcessingRequest, TextProcessor
from presidio_sidecar.vault import TokenVault


class FakeRunner:
    def analyze(self, text: str, *, progress, layout=()):  # noqa: ANN001, ANN201
        progress("master_data")
        progress("rules")
        progress("ner")
        progress("suspicion")
        start = text.index("Erika")
        return DetectionResult(
            confirmed=(
                Finding(
                    entity_type="PERSON",
                    start=start,
                    end=start + len("Erika Musterfrau"),
                    score=1.0,
                    source=FindingSource.MASTER_DATA,
                ),
            )
        )


class LongBlockingRunner:
    def __init__(self) -> None:
        self.started = Event()
        self.release = Event()

    def analyze(self, text: str, *, progress, layout=()):  # noqa: ANN001, ANN201
        del text
        progress("ner")
        self.started.set()
        self.release.wait(timeout=2)
        return DetectionResult()


class LeakyErrorRunner:
    def analyze(self, text: str, *, progress, layout=()):  # noqa: ANN001, ANN201
        progress("ner")
        raise ValueError(f"Fehler in vertraulichem Text: {text}")


class DuplicateCapacityRunner:
    def analyze(self, text: str, *, progress, layout=()):  # noqa: ANN001, ANN201
        progress("suspicion")
        raise DuplicateReviewCapacityError(f"Zu viele Wiederholungen von {text}")


def _wait(manager: JobManager, job_id: str, timeout: float = 2) -> dict[str, object]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = manager.get(job_id).status_dict()
        if status["status"] in {JobStatus.COMPLETED, JobStatus.FAILED}:
            return status
        time.sleep(0.01)
    raise AssertionError("Job wurde nicht fertig.")


def test_job_lives_in_random_isolated_folder(tmp_path: Path) -> None:
    manager = JobManager(
        FakeRunner(),
        max_workers=1,
        ttl_seconds=60,
        max_text_bytes=1024,
        root=tmp_path,
    )
    try:
        first = manager.submit_text("Hallo Erika Musterfrau")
        second = manager.submit_text("Hallo Erika Musterfrau")
        assert first.id != second.id
        assert first.workspace.parent == tmp_path
        assert second.workspace.parent == tmp_path
        assert first.text_path.name == "input.txt"
    finally:
        manager.close()


def test_job_reports_phases_and_result(tmp_path: Path) -> None:
    manager = JobManager(
        FakeRunner(),
        max_workers=1,
        ttl_seconds=60,
        max_text_bytes=1024,
        root=tmp_path,
    )
    try:
        job = manager.submit_text("Hallo Erika Musterfrau", filename="../../rechnung.txt")
        status = _wait(manager, job.id)
        assert status["status"] == JobStatus.COMPLETED
        assert status["progress"] == 100
        assert status["filename"] == "rechnung.txt"
        assert all(phase["status"] == "completed" for phase in status["phases"])  # type: ignore[index]
        assert manager.get_result(job.id).confirmed[0].entity_type == "PERSON"
        assert manager.get_source_text(job.id) == "Hallo Erika Musterfrau"
        assert not job.text_path.exists()
    finally:
        manager.close()


class LayoutRecordingRunner:
    def __init__(self) -> None:
        self.layout: tuple[object, ...] = ()

    def analyze(self, text: str, *, progress, layout=()):  # noqa: ANN001, ANN201
        del text, progress
        self.layout = tuple(layout)
        return DetectionResult()


def test_job_hands_the_document_layout_to_the_analysis(tmp_path: Path) -> None:
    runner = LayoutRecordingRunner()
    manager = JobManager(runner, max_workers=1, ttl_seconds=60, max_text_bytes=1024, root=tmp_path)
    try:
        job = manager.submit_deferred(
            b"Name;Kundennummer\nAnna Berger;40718265\n",
            filename="kunden.csv",
            extractor=lambda content, name: DocumentExtractor().extract_bytes(
                content, filename=name
            ),
            profile_id="grundprofil",
            entry_id="e",
        )
        assert _wait(manager, job.id)["status"] == JobStatus.COMPLETED
        assert [getattr(segment, "kind", None) for segment in runner.layout] == [
            SegmentKind.CSV_CELL
        ] * 4
    finally:
        manager.close()


def test_older_apply_must_not_overwrite_newer_export_state(
    tmp_path: Path,
) -> None:
    manager = JobManager(
        FakeRunner(),
        max_workers=1,
        ttl_seconds=60,
        max_text_bytes=1024,
        root=tmp_path / "jobs",
    )
    vault = TokenVault(tmp_path / "state")
    try:
        job = manager.submit_text("Hallo Erika Musterfrau")
        _wait(manager, job.id)
        text = manager.get_source_text(job.id)
        detection = manager.get_result(job.id)
        processor = TextProcessor(vault)
        older_request = ProcessingRequest(mode=ProcessingMode.REMOVE)
        newer_request = ProcessingRequest(mode=ProcessingMode.PLACEHOLDER)
        older_result = processor.apply(text, detection, older_request)
        newer_result = processor.apply(text, detection, newer_request)

        older_revision = manager.begin_processing(job.id)
        newer_revision = manager.begin_processing(job.id)
        assert manager.store_processing(
            job.id,
            newer_revision,
            newer_request,
            newer_result,
        )
        assert not manager.store_processing(
            job.id,
            older_revision,
            older_request,
            older_result,
        )

        stored_request, stored_result = manager.get_processing(job.id)
        assert stored_request is newer_request
        assert stored_result is newer_result
        snapshot = manager.get_processing_snapshot(job.id)
        assert snapshot.revision == newer_revision
        assert snapshot.request is newer_request
        assert snapshot.result is newer_result

        # If a newer apply has started, the previous completed state must not be
        # overwritten until it finishes successfully.
        pending_revision = manager.begin_processing(job.id)
        with pytest.raises(JobNotReadyError, match="aktuelle Review-Stand"):
            manager.get_processing(job.id)
        assert manager.abandon_processing(job.id, pending_revision)
        restored = manager.get_processing_snapshot(job.id)
        assert restored.revision == newer_revision
        assert manager.begin_processing(job.id) > pending_revision
    finally:
        vault.close()
        manager.close()


def test_findings_before_completion_not_output(tmp_path: Path) -> None:
    runner = LongBlockingRunner()
    manager = JobManager(
        runner,
        max_workers=1,
        ttl_seconds=60,
        max_text_bytes=1024,
        root=tmp_path,
    )
    try:
        job = manager.submit_text("Noch nicht fertig")
        with pytest.raises(JobNotReadyError):
            manager.get_result(job.id)
    finally:
        runner.release.set()
        manager.close()


def test_expiry_and_deletion_report_job_id(tmp_path: Path) -> None:
    """Page images and layout maps are removed from memory when the job ends."""

    now = datetime(2026, 7, 30, tzinfo=UTC)
    manager = JobManager(
        FakeRunner(),
        max_workers=1,
        ttl_seconds=10,
        max_text_bytes=1024,
        root=tmp_path,
        clock=lambda: now,
    )
    removed: list[str] = []
    manager.on_removed(removed.append)
    manager.on_removed(lambda _: 1 / 0)  # a broken listener does not interfere
    try:
        expiring = manager.submit_text("Hallo Erika Musterfrau")
        _wait(manager, expiring.id)
        assert manager.cleanup_expired(now + timedelta(seconds=11)) == 1
        assert removed == [expiring.id]
        deleted = manager.submit_text("Hallo Max Mustermann")
        _wait(manager, deleted.id)
        manager.delete(deleted.id)
        assert removed == [expiring.id, deleted.id]
    finally:
        manager.close()


def test_ttl_removes_data_and_status(tmp_path: Path) -> None:
    now = datetime(2026, 7, 30, tzinfo=UTC)
    manager = JobManager(
        FakeRunner(),
        max_workers=1,
        ttl_seconds=10,
        max_text_bytes=1024,
        root=tmp_path,
        clock=lambda: now,
    )
    try:
        job = manager.submit_text("Hallo Erika Musterfrau")
        _wait(manager, job.id)
        workspace = job.workspace
        assert manager.cleanup_expired(now + timedelta(seconds=11)) == 1
        assert not workspace.exists()
        with pytest.raises(JobNotFoundError):
            manager.get(job.id)
    finally:
        manager.close()


def test_lease_protects_apply_and_export_from_delete_and_ttl(
    tmp_path: Path,
) -> None:
    now = datetime(2026, 7, 30, tzinfo=UTC)
    manager = JobManager(
        FakeRunner(),
        max_workers=1,
        ttl_seconds=10,
        max_text_bytes=1024,
        root=tmp_path,
        clock=lambda: now,
    )
    try:
        job = manager.submit_text("Hallo Erika Musterfrau")
        _wait(manager, job.id)
        expired_at = now + timedelta(seconds=11)

        with manager.lease(job.id):
            assert manager.cleanup_expired(expired_at) == 0
            with pytest.raises(JobNotReadyError, match="verarbeitet oder exportiert"):
                manager.delete(job.id)
            assert job.workspace.exists()

        assert manager.cleanup_expired(expired_at) == 1
        assert not job.workspace.exists()
    finally:
        manager.close()


def test_ttl_janitor_does_not_wait_for_export_under_manager_lock(
    tmp_path: Path,
) -> None:
    now = datetime(2026, 7, 30, tzinfo=UTC)
    manager = JobManager(
        FakeRunner(),
        max_workers=1,
        ttl_seconds=10,
        max_text_bytes=1024,
        root=tmp_path,
        clock=lambda: now,
    )
    try:
        job = manager.submit_text("Hallo Erika Musterfrau")
        _wait(manager, job.id)
        expired_at = now + timedelta(seconds=11)

        # Simulate a long record lock held by an ongoing PDF verification.
        # cleanup_expired must skip the job instead of acquiring the global lock and affecting
        # health_status.
        with ThreadPoolExecutor(max_workers=1) as executor:
            job.lock.acquire()
            cleanup = executor.submit(manager.cleanup_expired, expired_at)
            try:
                assert cleanup.result(timeout=0.5) == 0
                assert manager.health_status()["healthy"] is True
                assert job.workspace.exists()
            finally:
                # Ensure the test finishes cleanly even if a regression occurs:
                # the previous blocking janitor can still terminate afterwards.
                job.lock.release()

        assert manager.cleanup_expired(expired_at) == 1
        assert not job.workspace.exists()
    finally:
        manager.close()


def test_error_status_does_not_reflect_document_content(
    tmp_path: Path,
) -> None:
    manager = JobManager(
        LeakyErrorRunner(),
        max_workers=1,
        ttl_seconds=60,
        max_text_bytes=1024,
        root=tmp_path,
    )
    try:
        job = manager.submit_text("GEHEIMER PERSONENNAME")
        status = _wait(manager, job.id)
        assert status["status"] is JobStatus.FAILED
        assert "GEHEIMER" not in str(status["error"])
        assert status["error"] == "Analyse fehlgeschlagen (ValueError)."
    finally:
        manager.close()


def test_duplicate_capacity_error_provides_safe_helpful_message(
    tmp_path: Path,
) -> None:
    manager = JobManager(
        DuplicateCapacityRunner(),
        max_workers=1,
        ttl_seconds=60,
        max_text_bytes=1024,
        root=tmp_path,
    )
    try:
        job = manager.submit_text("GEHEIMER PERSONENNAME")
        status = _wait(manager, job.id)
        assert status["status"] is JobStatus.FAILED
        assert "GEHEIMER" not in str(status["error"])
        assert status["error"] == (
            "Analyse fehlgeschlagen: Zu viele wiederholte Fundstellen fuer ein sicheres Review."
        )
    finally:
        manager.close()


def test_too_large_and_empty_texts_rejected_before_file_creation(tmp_path: Path) -> None:
    manager = JobManager(
        FakeRunner(),
        max_workers=1,
        ttl_seconds=60,
        max_text_bytes=4,
        root=tmp_path,
    )
    try:
        with pytest.raises(ValueError, match="leer"):
            manager.submit_text("")
        with pytest.raises(ValueError, match="groesser"):
            manager.submit_text("12345")
        assert not tuple(tmp_path.iterdir())
    finally:
        manager.close()


def test_partial_write_error_leaves_no_plaintext_folder(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manager = JobManager(
        FakeRunner(),
        max_workers=1,
        ttl_seconds=60,
        max_text_bytes=1024,
        root=tmp_path,
    )
    original_write = Path.write_bytes

    def fail_after_partial_write(path: Path, data: bytes) -> int:
        original_write(path, data[:4])
        raise OSError("simulierter Schreibfehler")

    monkeypatch.setattr(Path, "write_bytes", fail_after_partial_write)
    try:
        with pytest.raises(OSError, match="Schreibfehler"):
            manager.submit_text("personenbezogener Klartext")

        assert not tuple(tmp_path.iterdir())
    finally:
        manager.close()


def test_janitor_survives_file_lock_and_retries_deletion(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manager = JobManager(
        FakeRunner(),
        max_workers=1,
        ttl_seconds=0.1,
        max_text_bytes=1024,
        root=tmp_path,
    )
    original_delete = manager._delete_workspace
    delete_calls = 0

    def fail_once(workspace: Path) -> None:
        nonlocal delete_calls
        delete_calls += 1
        if delete_calls == 1:
            raise PermissionError("Datei voruebergehend gesperrt")
        original_delete(workspace)

    monkeypatch.setattr(manager, "_delete_workspace", fail_once)
    try:
        job = manager.submit_text("Hallo Erika Musterfrau")
        _wait(manager, job.id)
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and (delete_calls < 2 or job.workspace.exists()):
            time.sleep(0.02)

        assert delete_calls >= 2
        assert not job.workspace.exists()
        assert manager._janitor is not None
        assert manager._janitor.is_alive()
    finally:
        manager.close()


@pytest.mark.usefixtures("late_close")
@pytest.mark.parametrize("way", ["cancel", "delete", "forget_entry"])
def test_job_is_dropped_while_its_file_is_being_read(tmp_path: Path, way: str) -> None:
    """Windows does not delete an open file: the request failed, and the text stayed."""

    runner = LongBlockingRunner()
    manager = JobManager(
        runner,
        max_workers=1,
        ttl_seconds=60,
        max_text_bytes=1024,
        root=tmp_path,
    )
    job = manager.submit_deferred(
        b"Hallo Erika Musterfrau",
        filename="a.txt",
        extractor=lambda content, name: DocumentExtractor().extract_bytes(content, filename=name),
        profile_id="grundprofil",
        entry_id="entry",
    )
    try:
        assert runner.started.wait(timeout=2)
        if way == "delete":
            runner.release.set()
            _wait(manager, job.id)
        reader = job.source_path.open("rb")
        end_of_reading = Timer(0.2, reader.close)
        end_of_reading.start()
        try:
            getattr(manager, way)("entry" if way == "forget_entry" else job.id)
            assert not job.workspace.exists()
            assert not manager.is_loaded(job.id)
        finally:
            end_of_reading.join()
    finally:
        runner.release.set()
        manager.close()


@pytest.mark.parametrize("way", ["cancel", "delete"])
def test_waiting_for_an_open_file_holds_up_no_other_job(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    way: str,
) -> None:
    waiting = Event()
    file_is_free = Event()

    def wait_for_the_file(action: Callable[[], None]) -> None:
        waiting.set()
        file_is_free.wait(timeout=30)
        action()

    monkeypatch.setattr("presidio_sidecar.jobs.retry_while_busy", wait_for_the_file)
    runner = LongBlockingRunner()
    manager = JobManager(
        runner,
        max_workers=1,
        ttl_seconds=60,
        max_text_bytes=1024,
        root=tmp_path,
    )
    try:
        dropped = manager.submit_text("Hallo Erika Musterfrau")
        assert runner.started.wait(timeout=2)
        if way == "delete":
            runner.release.set()
            _wait(manager, dropped.id)
        other = manager.submit_text("Hallo Erika Musterfrau")
        with ThreadPoolExecutor(max_workers=2) as requests:
            deletion = requests.submit(getattr(manager, way), dropped.id)
            try:
                assert waiting.wait(timeout=5)
                assert requests.submit(manager.get, other.id).result(timeout=5) is other
            finally:
                file_is_free.set()
            deletion.result(timeout=5)
        assert not dropped.workspace.exists()
    finally:
        runner.release.set()
        manager.close()


def _do_not_wait_for_open_files(monkeypatch: pytest.MonkeyPatch) -> None:
    """As if the time that a request waits for an open file had already passed."""

    monkeypatch.setattr("presidio_sidecar.jobs.retry_while_busy", lambda action: action())


def test_file_that_stays_open_delays_only_its_own_folder(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _do_not_wait_for_open_files(monkeypatch)
    delays: list[Exception] = []
    manager = JobManager(
        FakeRunner(),
        max_workers=1,
        ttl_seconds=60,
        max_text_bytes=1024,
        root=tmp_path,
        on_cleanup_delayed=delays.append,
    )
    try:
        locked, other, used = (manager.submit_text("Hallo Erika Musterfrau") for _ in range(3))
        for job in (locked, other, used):
            _wait(manager, job.id)
        staging = manager.create_staging()
        saved = staging / "saved.txt"
        saved.write_bytes(b"Hallo <<PERSON_1>>")
        with locked.source_path.open("rb"), saved.open("rb"):
            manager.delete(locked.id)
            manager.delete(other.id)
            manager.remove_staging(staging)
            assert not other.workspace.exists()
            # Each access tries again to delete the folders and must not fail with them.
            assert manager.get(used.id) is used
            assert manager.get(used.id) is used

        manager.cleanup_expired()
        assert not locked.workspace.exists()
        assert not staging.exists()
        assert used.source_path.is_file()
        # Only Windows keeps the open files; one message per folder is enough.
        reported = [PermissionError, PermissionError] if os.name == "nt" else []
        assert [type(error) for error in delays] == reported
    finally:
        manager.close()


def test_expiry_goes_on_after_a_folder_with_an_open_file(tmp_path: Path) -> None:
    now = datetime(2026, 7, 30, tzinfo=UTC)
    manager = JobManager(
        FakeRunner(),
        max_workers=1,
        ttl_seconds=10,
        max_text_bytes=1024,
        root=tmp_path,
        clock=lambda: now,
    )
    try:
        locked = manager.submit_text("Hallo Erika Musterfrau")
        other = manager.submit_text("Hallo Erika Musterfrau")
        for job in (locked, other):
            _wait(manager, job.id)
        with locked.source_path.open("rb"):
            assert manager.cleanup_expired(now + timedelta(seconds=11)) == 2
            assert not other.workspace.exists()

        manager.cleanup_expired()
        assert not locked.workspace.exists()
    finally:
        manager.close()


def _saved_job(job_id: str) -> RestoredJob:
    content = b"Hallo Erika Musterfrau"
    return RestoredJob(
        id=job_id,
        entry_id="entry",
        filename="a.txt",
        profile_id="grundprofil",
        source_size=len(content),
        created_at=datetime.now(UTC),
        status="completed",
        extracted_document=DocumentExtractor().extract_bytes(content, filename="a.txt"),
        result=DetectionResult(),
        write_source=lambda path: path.write_bytes(content),
    )


@pytest.mark.parametrize("way", ["reload", "retry"])
def test_job_that_comes_back_gets_a_folder_of_its_own(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    way: str,
) -> None:
    """The folder of the earlier load may still have to be deleted, the new one must stay."""

    _do_not_wait_for_open_files(monkeypatch)
    manager = JobManager(
        FakeRunner(),
        max_workers=1,
        ttl_seconds=60,
        max_text_bytes=1024,
        root=tmp_path,
    )
    manager.set_loader(_saved_job)
    job_id = "0" * 32
    try:
        earlier = manager.get(job_id)
        with earlier.source_path.open("rb"):
            if way == "reload":
                manager.delete(job_id)
                later = manager.get(job_id)
            else:
                later = manager.retry(
                    job_id,
                    lambda _previous: _saved_job(job_id),
                    allow_completed=True,
                )

        manager.cleanup_expired()
        assert not earlier.workspace.exists()
        assert later.source_path.read_bytes() == b"Hallo Erika Musterfrau"
    finally:
        manager.close()


def test_folder_of_a_deleted_job_does_not_come_back(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A request that already had the job in hand wrote the original into it once more."""

    manager = JobManager(
        FakeRunner(),
        max_workers=1,
        ttl_seconds=60,
        max_text_bytes=1024,
        root=tmp_path,
    )
    manager.set_loader(_saved_job)
    job_id = "0" * 32
    # The first step of a lease after it has got the job.
    monkeypatch.setattr(manager, "_touch_record", lambda _record: manager.delete(job_id))
    try:
        with pytest.raises(JobNotFoundError), manager.lease(job_id):
            pass
        assert not list(tmp_path.iterdir())
    finally:
        manager.close()


def test_failed_reload_leaves_no_folder(tmp_path: Path) -> None:
    manager = JobManager(
        FakeRunner(),
        max_workers=1,
        ttl_seconds=60,
        max_text_bytes=1024,
        root=tmp_path,
    )

    def break_off(path: Path) -> None:
        path.write_bytes(b"Hallo Erika")
        raise OSError("Der Datentraeger ist voll.")

    try:
        with pytest.raises(OSError, match="Datentraeger"):
            manager.restore(replace(_saved_job("0" * 32), write_source=break_off))
        assert not list(tmp_path.iterdir())
    finally:
        manager.close()


def test_failed_write_keeps_its_error_although_the_file_is_open(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manager = JobManager(
        FakeRunner(),
        max_workers=1,
        ttl_seconds=60,
        max_text_bytes=1024,
        root=tmp_path,
    )
    readers = []

    def refuse(path: Path, _mode: int) -> None:
        readers.append(path.open("rb"))
        raise OSError("Der Datentraeger ist voll.")

    monkeypatch.setattr("presidio_sidecar.jobs._restrict_permissions", refuse)
    try:
        # The open file must not replace the error that the user has to see.
        with pytest.raises(OSError, match="Datentraeger"):
            manager.submit_text("Hallo Erika Musterfrau")
        for reader in readers:
            reader.close()
        manager.cleanup_expired()
        assert not list(tmp_path.iterdir())
    finally:
        manager.close()


def test_ttl_marks_stuck_job_as_failed_and_deletes_plaintext(
    tmp_path: Path,
) -> None:
    now = datetime(2026, 7, 30, tzinfo=UTC)
    runner = LongBlockingRunner()
    manager = JobManager(
        runner,
        max_workers=1,
        ttl_seconds=10,
        timeout_seconds=10,
        max_text_bytes=1024,
        root=tmp_path,
        clock=lambda: now,
    )
    try:
        job = manager.submit_text("Klartext darf nicht liegen bleiben")
        assert runner.started.wait(timeout=1)
        assert manager.cleanup_expired(now + timedelta(seconds=11)) == 1
        assert manager.get(job.id).status is JobStatus.FAILED
        assert manager.health_status()["healthy"] is False
        with pytest.raises(RuntimeError, match="Neustart"):
            manager.submit_text("zweiter Job")
        assert not job.workspace.exists()
        assert manager.get(job.id).status is JobStatus.FAILED

        before_close = time.monotonic()
        manager.close()
        assert time.monotonic() - before_close < 0.1
    finally:
        runner.release.set()
        manager.close()


@pytest.mark.usefixtures("late_close")
def test_close_deletes_a_folder_once_its_file_is_free(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Windows does not delete an open file, and the model still hangs at this point."""

    monkeypatch.setattr("tempfile.gettempdir", lambda: str(tmp_path))
    runner = LongBlockingRunner()
    manager = JobManager(runner, max_workers=1, ttl_seconds=60, max_text_bytes=1024)
    job = manager.submit_text("Hallo Erika Musterfrau")
    assert runner.started.wait(timeout=2)
    reader = job.source_path.open("rb")
    end_of_reading = Timer(0.2, reader.close)
    end_of_reading.start()
    try:
        manager.close()
        assert not runner.release.is_set()
        assert not manager.root.exists()
    finally:
        runner.release.set()
        end_of_reading.join()


def test_close_gives_up_only_the_folder_whose_file_stays_open(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("tempfile.gettempdir", lambda: str(tmp_path))
    delays: list[Exception] = []
    manager = JobManager(
        FakeRunner(),
        max_workers=1,
        ttl_seconds=60,
        max_text_bytes=1024,
        on_cleanup_delayed=delays.append,
    )
    first = manager.submit_text("Hallo Erika Musterfrau")
    second = manager.submit_text("Hallo Erika Musterfrau")
    staging = manager.create_staging()
    with first.source_path.open("rb"):
        manager.close()
        assert not second.workspace.exists()
        assert not staging.exists()

    # Only Windows keeps the open file; a later start removes the folder.
    kept = os.name == "nt"
    assert first.workspace.exists() == kept
    assert [type(error) for error in delays] == ([PermissionError] if kept else [])


def test_close_deletes_no_folder_outside_its_root(tmp_path: Path) -> None:
    manager = JobManager(
        FakeRunner(),
        max_workers=1,
        ttl_seconds=60,
        max_text_bytes=1024,
        root=tmp_path / "jobs",
    )
    job = manager.submit_text("Hallo Erika Musterfrau")
    _wait(manager, job.id)
    job.workspace = tmp_path / "documents"
    job.workspace.mkdir()

    with pytest.raises(RuntimeError, match="Unsicherer Jobpfad"):
        manager.close()
    assert job.workspace.exists()


def test_restart_removes_ttl_old_job_root_of_hard_stopped_sidecar(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    orphan = tmp_path / "presidio-sidecar-jobs-999999-verwaist"
    orphan.mkdir()
    (orphan / "input.txt").write_text("personenbezogener Klartext", encoding="utf-8")
    old = time.time() - 120
    import os

    os.utime(orphan, (old, old))
    monkeypatch.setattr("tempfile.gettempdir", lambda: str(tmp_path))

    manager = JobManager(
        FakeRunner(),
        max_workers=1,
        ttl_seconds=60,
        max_text_bytes=1024,
    )
    try:
        assert not orphan.exists()
        assert manager.root.parent == tmp_path
    finally:
        manager.close()


def test_restart_keeps_only_the_open_file_of_a_hard_stopped_sidecar(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The next try comes only after another idle time: the root has just been changed."""

    orphan = tmp_path / "presidio-sidecar-jobs-999999-verwaist"
    sources = [orphan / name / "source.txt" for name in ("a", "b", "c")]
    for source in sources:
        source.parent.mkdir(parents=True)
        source.write_text("personenbezogener Klartext", encoding="utf-8")
    old = time.time() - 120
    os.utime(orphan, (old, old))
    monkeypatch.setattr("tempfile.gettempdir", lambda: str(tmp_path))
    with sources[1].open("rb"):
        manager = JobManager(FakeRunner(), max_workers=1, ttl_seconds=60, max_text_bytes=1024)
        manager.close()
        kept = [sources[1]] if os.name == "nt" else []
        assert [source for source in sources if source.exists()] == kept


def test_busy_from_submit_to_job_end(tmp_path: Path) -> None:
    """``/health`` reports ``busy``, the harness prevents an activity."""

    runner = LongBlockingRunner()
    manager = JobManager(
        runner,
        max_workers=1,
        ttl_seconds=60,
        max_text_bytes=1024,
        root=tmp_path,
    )
    try:
        assert not manager.busy
        job = manager.submit_text("Hallo Erika Musterfrau")
        assert manager.busy
        assert runner.started.wait(timeout=2)
        assert manager.busy
        runner.release.set()
        assert job.future is not None
        job.future.result(timeout=2)
        deadline = time.monotonic() + 2
        while manager.busy and time.monotonic() < deadline:
            time.sleep(0.01)
        assert not manager.busy
    finally:
        runner.release.set()
        manager.close()
