"""Saving and loading while another program has one of the files open.

Virus scanners, backups and the search index open a file moments after it was written. Windows
then refuses to replace or delete it; macOS and Linux do not.
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from presidio_sidecar.entries import EntryStore
from presidio_sidecar.exporting import export_plain_text
from presidio_sidecar.masking import MaskingSpec
from presidio_sidecar.registry import MasterDataRegistry, RegistrySources
from presidio_sidecar.registry_crypto import load_or_create_registry_key
from presidio_sidecar.settings_store import SettingsStore
from presidio_sidecar.vault import TokenVault
from presidio_sidecar.vocabulary import TermIn, VocabularyStore, parse_name_list

windows_only = pytest.mark.skipif(os.name != "nt", reason="Nur Windows sperrt geoeffnete Dateien")

PASSWORD = "ein langes Passwort"
SECRET, TABLE = "token-vault.secret", "token-vault.sqlite.enc"


@dataclass(frozen=True)
class Stored:
    """One kind of data: its file, how to save a name in it and how to find the name again."""

    file: str
    save: Callable[[Path, str], object]
    has: Callable[[Path, str], bool]
    #: Files that have to be opened for it as well.
    needs: tuple[str, ...] = ()


def _history(state: Path) -> EntryStore:
    return EntryStore(state / "entries.enc", state / "entries.key")


def _settings(state: Path) -> SettingsStore:
    return SettingsStore(state / "settings.json")


def _vocabulary(state: Path) -> VocabularyStore:
    return VocabularyStore(state / "vocabulary.enc", state / "vocabulary.key")


def _master_data(state: Path) -> MasterDataRegistry:
    key = load_or_create_registry_key(state / "master-data.registry.key")
    return MasterDataRegistry(state / "master-data.registry.enc", key)


def _import_master_data(state: Path, name: str) -> None:
    sources = RegistrySources(state.with_name("personen.csv"), state.with_name("firmen.csv"))
    sources.persons.write_text(f"name\n{name}\n", encoding="utf-8")
    sources.organizations.write_text("name\nHolzbau Gruber\n", encoding="utf-8")
    _master_data(state).reimport(sources)


@contextmanager
def _vault(state: Path) -> Iterator[TokenVault]:
    vault = TokenVault(state)
    try:
        yield vault
    finally:
        vault.close()


def _remember(state: Path, name: str) -> None:
    with _vault(state) as vault:
        vault.token_for("PERSON", name, reversible=True)


def _remembers(state: Path, name: str) -> bool:
    with _vault(state) as vault:
        token = vault.token_for("PERSON", name, reversible=False)
        return vault.deanonymize_tokens(token).text == name


STORED = (
    Stored(
        "entries.enc",
        lambda state, name: _history(state).create(
            kind="documents", masking=MaskingSpec.default(), title=name
        ),
        lambda state, name: name in {entry.title for entry in _history(state).list()},
        ("entries.key",),
    ),
    Stored(
        "settings.json",
        lambda state, name: _settings(state).update({"names_terms": {"template": name}}),
        lambda state, name: _settings(state).get().names_terms.template == name,
    ),
    Stored(
        "vocabulary.enc",
        lambda state, name: _vocabulary(state).set_terms([TermIn(text=name, entity_type="PERSON")]),
        lambda state, name: name in {term.text for term in _vocabulary(state).terms()},
        ("vocabulary.key",),
    ),
    Stored(
        "master-data.registry.enc",
        _import_master_data,
        lambda state, name: name.casefold() in _master_data(state).recognizers()[0].deny_list,
        ("master-data.registry.key",),
    ),
    Stored(TABLE, _remember, _remembers, (SECRET, f".{TABLE}.lock")),
)


class OtherProgram:
    """Keeps a file open until someone waits for it."""

    def __init__(self) -> None:
        self.close: Callable[[], object] = lambda: None

    def read(self, path: Path) -> None:
        self.close = path.open("rb").close

    def lock(self, path: Path) -> None:
        """Nobody else can open the file meanwhile."""

        import _winapi

        not_shared = 0
        handle = _winapi.CreateFile(
            str(path), _winapi.GENERIC_READ, not_shared, 0, _winapi.OPEN_EXISTING, 0, 0
        )

        def close() -> None:
            self.close = lambda: None
            _winapi.CloseHandle(handle)

        self.close = close


@pytest.fixture
def other_program(monkeypatch: pytest.MonkeyPatch) -> Iterator[OtherProgram]:
    program = OtherProgram()
    monkeypatch.setattr("presidio_sidecar.busy_files.time.sleep", lambda _seconds: program.close())
    yield program
    program.close()


@pytest.mark.parametrize("stored", STORED, ids=lambda stored: stored.file)
def test_saving_waits_for_a_file_that_is_being_read(
    stored: Stored, tmp_path: Path, other_program: OtherProgram
) -> None:
    state = tmp_path / "state"
    stored.save(state, "Anna Beispiel")
    other_program.read(state / stored.file)
    stored.save(state, "Berta Beispiel")
    assert stored.has(state, "Berta Beispiel")
    assert not list(state.glob("*.tmp"))


@windows_only
@pytest.mark.parametrize(
    ("stored", "file"),
    [
        pytest.param(stored, file, id=file)
        for stored in STORED
        for file in (stored.file, *stored.needs)
    ],
)
def test_loading_waits_for_a_file_that_is_locked(
    stored: Stored, file: str, tmp_path: Path, other_program: OtherProgram
) -> None:
    state = tmp_path / "state"
    stored.save(state, "Anna Beispiel")
    other_program.lock(state / file)
    assert stored.has(state, "Anna Beispiel")


@windows_only
def test_vault_status_waits_for_a_key_that_is_locked(
    tmp_path: Path, other_program: OtherProgram
) -> None:
    with _vault(tmp_path / "state") as vault:
        other_program.lock(vault.secret_path)
        assert vault.status().mapping_count == 0


def _export(folder: Path, text: str = "[Person]") -> None:
    source = folder.with_name("brief.txt")
    source.write_text("Sabine Hofer", encoding="utf-8")
    folder.mkdir()
    export_plain_text(source, folder / "brief.txt", text)


@pytest.mark.parametrize(
    "create",
    [TokenVault, lambda folder: load_or_create_registry_key(folder / "entries.key"), _export],
    ids=["vault", "key", "export"],
)
def test_new_file_is_finished_although_it_is_being_read(
    create: Callable[[Path], object],
    tmp_path: Path,
    other_program: OtherProgram,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """It gets its final name first. Then the temporary name is deleted."""

    link = os.link
    names: list[tuple[Path, Path]] = []

    def read_and_link(temporary: Path, path: Path, **options: bool) -> None:
        other_program.read(temporary)
        link(temporary, path, **options)
        names.append((temporary, path))

    monkeypatch.setattr(os, "link", read_and_link)
    create(tmp_path / "new")
    ((temporary, path),) = names
    assert path.exists() and not temporary.exists()


def test_failed_export_gives_its_own_reason(
    tmp_path: Path, other_program: OtherProgram, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A document is saved as text if its format was the reason, but not if a file was busy."""

    mkstemp = tempfile.mkstemp

    def create_and_read(**options: Any) -> tuple[int, str]:
        descriptor, name = mkstemp(**options)
        other_program.read(Path(name))
        return descriptor, name

    monkeypatch.setattr(tempfile, "mkstemp", create_and_read)
    not_encodable = "\ud800"
    with pytest.raises(UnicodeEncodeError):
        _export(tmp_path / "new", not_encodable)
    assert not list((tmp_path / "new").iterdir())


@pytest.mark.parametrize("how", ["read", pytest.param("lock", marks=windows_only)])
@pytest.mark.parametrize("file", [SECRET, TABLE])
@pytest.mark.parametrize("change", ["new key", "import"])
def test_new_key_waits_for_a_file_that_is_open(
    change: str, file: str, how: str, tmp_path: Path, other_program: OtherProgram
) -> None:
    state = tmp_path / "state"
    with _vault(tmp_path / "other computer") as other:
        other.token_for("PERSON", "Berta Beispiel", reversible=True)
        backup = other.export_backup(PASSWORD)
    with _vault(state) as vault:
        vault.token_for("PERSON", "Anna Beispiel", reversible=True)
        getattr(other_program, how)(state / file)
        if change == "import":
            vault.import_backup(backup, PASSWORD, confirm=True)
        else:
            vault.rotate_secret(confirm_loss=True)
    assert not _remembers(state, "Anna Beispiel")
    assert _remembers(state, "Berta Beispiel") is (change == "import")


@pytest.mark.parametrize("failing", [SECRET, TABLE])
@pytest.mark.parametrize("names", [("Anna Beispiel",), ()], ids=["used", "unused"])
def test_failed_import_changes_nothing(
    names: tuple[str, ...],
    failing: str,
    tmp_path: Path,
    other_program: OtherProgram,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The table can only be read with its own key, so neither may be replaced alone."""

    state = tmp_path / "state"
    with _vault(tmp_path / "other computer") as other:
        backup = other.export_backup(PASSWORD)
    replace = os.replace

    def fail(source: Path, target: Path) -> None:
        if Path(target).name == failing:
            if (state / TABLE).exists():
                other_program.read(state / TABLE)
            raise OSError("Datentraeger voll")
        replace(source, target)

    def contents() -> list[bytes | None]:
        files = (state / SECRET, state / TABLE)
        return [file.read_bytes() if file.exists() else None for file in files]

    with _vault(state) as vault:
        for name in names:
            vault.token_for("PERSON", name, reversible=True)
        before = contents()
        with monkeypatch.context() as patch, pytest.raises(OSError, match="voll"):
            patch.setattr(os, "replace", fail)
            vault.import_backup(backup, PASSWORD, confirm=True)
        assert contents() == before
        assert vault.status().mapping_count == len(names)


def test_name_list_is_read_without_a_copy_on_disk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A copy that another program has open could not be deleted, and it is plain text."""

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "missing"))
    csv = b"Name;Ort\nSabine Hofer;Wien\n"
    assert parse_name_list("kunden.csv", csv, "persons") == ("Sabine Hofer",)
    assert parse_name_list("kunden.json", b'["Sabine Hofer"]', "persons") == ("Sabine Hofer",)
