"""Whatever the review shows masked can be saved: at the latest as text.

The view has already shown the user the masked document. If a file cannot be edited in its own
format, the user still gets the masked content, and both the view and the diagnostics say so.
"""

# The ``api`` fixture is imported from ``test_documents_v2``; as a parameter it hides the import.
# ruff: noqa: F811

from __future__ import annotations

import errno
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import fitz
import pytest
from docx import Document
from openpyxl import Workbook

from presidio_sidecar import document_workflow, exporting, saving
from test_documents_v2 import (
    AUTH,
    CODES,
    SECRET,
    Harness,
    _image,
    _pdf,
    _save,
    _staged,
    _submit,
    api,  # noqa: F401
)
from test_protected_pdf import SIZES
from test_protected_pdf import _pdf as _raw_pdf


def _docx(path: Path) -> Path:
    document = Document()
    document.add_paragraph(f"Kunde: {SECRET}")
    document.save(path)
    return path


def _xlsx(path: Path) -> Path:
    workbook = Workbook()
    workbook.active["A1"] = SECRET
    workbook.save(path)
    workbook.close()
    return path


FILES: dict[str, tuple[Callable[[Path], Path], str]] = {
    "brief.docx": (_docx, "export_docx"),
    "kunden.xlsx": (_xlsx, "export_xlsx"),
    "rechnung.pdf": (lambda path: _pdf(path, [(90, f"Kunde: {SECRET}")]), "export_protected_pdf"),
    "scan.png": (_image, "export_redacted_image"),
}


def _failing(error: Exception) -> Callable[..., Any]:
    def fail(*_arguments: Any, **_options: Any) -> None:
        raise error

    return fail


def _output(saved: dict[str, Any]) -> dict[str, Any]:
    return saved["entry"]["files"][0]["output"]


def _fallbacks(api: Harness) -> list[Any]:
    entries = api.services.diagnostics.entries()
    return [entry for entry in entries if entry.category == "export_fallback"]


@pytest.mark.parametrize("name", FILES)
def test_file_that_cannot_be_edited_is_saved_as_text(
    api: Harness, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    write, writer = FILES[name]
    # A library can fail in any way, also with text from the document in its message.
    monkeypatch.setattr(document_workflow, writer, _failing(ValueError(f"cannot write {SECRET}")))
    source = write(api.tmp_path / name)
    entry_id, _ = _submit(api, source)
    saved = _save(api, entry_id, CODES)

    path = _staged(api, saved, source)
    assert path.name == f"{source.stem}_geschützt.txt"
    # Nothing else is left in the folder.
    assert [item.name for item in path.parent.iterdir()] == [path.name]
    text = path.read_text(encoding="utf-8")
    assert SECRET not in text
    assert re.search(r"<<PERSON_[0-9a-f]{8}>>", text)
    assert saved["committed_mappings"] == 1

    output = _output(saved)
    assert (output["format"], output["saved_as_text"]) == ("txt", True)
    assert (output["readback_failed"], output["from_scan"]) == (False, name == "scan.png")
    assert (output["picture_pages"], output["scan_text_layer"]) == (0, False)

    (note,) = _fallbacks(api)
    assert note.severity == "warning"
    assert note.details["format"] == source.suffix[1:]
    assert note.details["error_type"] == "ValueError"
    assert re.fullmatch(r"test_save_fallbacks\.py:\d+", note.details["place"])
    assert SECRET not in repr(note)


def test_text_copy_leaves_out_the_words_below_a_drawn_area(
    api: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(document_workflow, "export_protected_pdf", _failing(RuntimeError()))
    source = _pdf(api.tmp_path / "vertrag.pdf", [(90, "Vertraulich"), (125, f"Kunde: {SECRET}")])
    entry_id, job = _submit(api, source)
    area = {"page": 0, "x0": 0.1, "y0": 0.08, "x1": 0.4, "y1": 0.12}
    response = api.client.post(
        f"/entries/{entry_id}/save",
        headers=AUTH,
        json={
            "masking": CODES,
            "confirm_irreversible": True,
            "files": [{"file_id": job, "review": {"redactions": [area]}}],
        },
    )
    assert response.status_code == 200, response.text
    text = _staged(api, response.json(), source).read_text(encoding="utf-8")
    assert "Vertraulich" not in text and SECRET not in text
    assert "Kunde: <<PERSON_" in text


@pytest.mark.parametrize(
    ("error", "status"),
    [(exporting.OriginalChangedError("changed"), 422), (OSError(errno.ENOSPC, "disk full"), 503)],
)
def test_text_does_not_help_against_trouble_with_the_files(
    api: Harness, monkeypatch: pytest.MonkeyPatch, error: Exception, status: int
) -> None:
    monkeypatch.setattr(document_workflow, "export_docx", _failing(error))
    entry_id, _ = _submit(api, _docx(api.tmp_path / "brief.docx"))
    response = api.client.post(
        f"/entries/{entry_id}/save", headers=AUTH, json={"masking": CODES, "files": []}
    )
    assert response.status_code == status, response.text
    assert api.services.entries().get(entry_id).files[0].output is None
    assert not _fallbacks(api)


def test_nothing_is_saved_if_even_the_text_fails(
    api: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(document_workflow, "export_docx", _failing(ValueError()))
    monkeypatch.setattr(saving, "export_plain_text", _failing(exporting.ExportError("no text")))
    entry_id, file_id = _submit(api, _docx(api.tmp_path / "brief.docx"))
    response = api.client.post(
        f"/entries/{entry_id}/save", headers=AUTH, json={"masking": CODES, "files": []}
    )
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert (detail["code"], detail["file_id"]) == ("export_failed", file_id)


def test_pages_saved_as_pictures_are_reported(api: Harness) -> None:
    source = _raw_pdf(api.tmp_path / "rechnung.pdf", SIZES)
    entry_id, _ = _submit(api, source)
    saved = _save(api, entry_id, CODES)
    output = _output(saved)
    assert (output["format"], output["picture_pages"]) == ("pdf", 1)
    assert (output["saved_as_text"], output["scan_text_layer"]) == (False, False)
    (note,) = _fallbacks(api)
    assert (note.severity, note.details) == ("info", {"pages": 1})


def test_places_that_only_the_check_finds_count_as_masked(api: Harness) -> None:
    # The detection does not know the name without its space, but everybody can read it.
    lines = [(90, f"Kunde: {SECRET}"), (125, "Datei HansMeier"), (160, "Ende")]
    source = _pdf(api.tmp_path / "rechnung.pdf", lines)
    entry_id, _ = _submit(api, source)
    saved = _save(api, entry_id, CODES)
    output = _output(saved)
    assert (output["format"], output["masked"], output["masked_without_decision"]) == ("pdf", 2, 1)
    audit = api.services.audit_log().get(output["audit_id"])
    assert audit.context.masked_without_decision == 1
    with fitz.open(_staged(api, saved, source)) as pdf:
        text = pdf[0].get_text()
    assert "Hans" not in text and "Ende" in text
    codes = re.findall(r"<<PERSON_[0-9a-f]{8}>>", text)
    assert len(codes) == 2 and len(set(codes)) == 1
