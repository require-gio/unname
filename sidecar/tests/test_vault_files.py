"""The files of the vault: who may open them, and when they are read again."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

import presidio_sidecar.vault as vault_module
from presidio_sidecar.vault import TokenVault, VaultCryptoError

windows_only = pytest.mark.skipif(os.name != "nt", reason="Windows-Dateirechte")

VAULT_FILES = ("token-vault.secret", "token-vault.sqlite.enc", ".token-vault.sqlite.enc.lock")

#: The user ID that Windows gives to everyone. In the reports it is called ``WD``.
EVERYONE = "*S-1-1-0"

#: The system, the administrators and the owner. Python lets them into each folder that it creates
#: with mode 0o700, as pytest does for ``tmp_path``.
LET_IN_BY_PYTHON = ("*S-1-5-18", "*S-1-5-32-544", "*S-1-3-4")


@windows_only
def test_vault_files_are_open_to_the_current_user_only(tmp_path: Path) -> None:
    state = tmp_path / "state"
    vault = TokenVault(state)
    try:
        vault.token_for("PERSON", "Anna Beispiel", reversible=True)
        assert _rights(state) == _rights_of_the_current_user(tmp_path)

        # Both files are replaced by new ones.
        vault.rotate_secret(confirm_loss=True)
        vault.token_for("PERSON", "Berta Beispiel", reversible=True)
        vault.token_for("PERSON", "Clara Beispiel", reversible=True)
        assert _rights(state) == _rights_of_the_current_user(tmp_path)
    finally:
        vault.close()


@windows_only
@pytest.mark.parametrize("restart", [True, False])
def test_rights_given_to_others_are_taken_away_again(tmp_path: Path, restart: bool) -> None:
    state = tmp_path / "state"
    vault = TokenVault(state)
    vault.token_for("PERSON", "Anna Beispiel", reversible=True)
    # Everyone gets into each file twice: through the folder, and with rights to the file.
    _icacls(state, "/grant", f"{EVERYONE}:(OI)(CI)F")
    for name in VAULT_FILES:
        _icacls(state / name, "/reset")
        _icacls(state / name, "/grant", f"{EVERYONE}:R")
    opened = _rights(state)
    assert all(opened[name].count(";;;WD)") == 2 for name in VAULT_FILES)

    if restart:
        vault.close()
        vault = TokenVault(state)
    try:
        vault.prepare_surrogate("PERSON", "Berta Beispiel")
        rights, expected = _rights(state), _rights_of_the_current_user(tmp_path)
        # A running vault keeps the folder and the secret as they are: it has read both already.
        for name in expected if restart else VAULT_FILES[1:]:
            assert rights[name] == expected[name], name
    finally:
        vault.close()


@windows_only
def test_vault_stops_when_the_rights_cannot_be_set(tmp_path: Path) -> None:
    with pytest.raises(VaultCryptoError, match="Dateirechte"):
        vault_module._secure_windows_path(tmp_path / "missing", directory=False)


@windows_only
def test_choosing_an_invented_name_starts_no_program(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With ``icacls`` for each access, 1,000 names took more than six minutes."""

    vault = TokenVault(tmp_path / "state")
    vault.token_for("PERSON", "Anna Beispiel", reversible=True)

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("Ein Programm wurde gestartet.")

    monkeypatch.setattr(subprocess, "Popen", refuse)
    try:
        assert vault.prepare_surrogate("PERSON", "Berta Beispiel").surrogate
    finally:
        vault.close()


def test_unchanged_vault_is_decrypted_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    state = tmp_path / "state"
    vault = TokenVault(state)
    vault.token_for("PERSON", "Anna Beispiel", reversible=True)
    vault.close()
    decrypted = 0
    adopt = vault_module._adopt_database

    def count(*args: object) -> None:
        nonlocal decrypted
        decrypted += 1
        adopt(*args)

    monkeypatch.setattr(vault_module, "_adopt_database", count)
    restarted = TokenVault(state)
    try:
        for number in range(5):
            restarted.prepare_surrogate("PERSON", f"Person {number}")
        assert decrypted == 1
    finally:
        restarted.close()


def test_running_vault_sees_what_another_one_saved(tmp_path: Path) -> None:
    first, second = TokenVault(tmp_path / "state"), TokenVault(tmp_path / "state")
    try:
        for number in range(3):
            for writer, reader in ((first, second), (second, first)):
                name = f"Person {number} {'Anna' if writer is first else 'Berta'}"
                token = writer.token_for("PERSON", name, reversible=True)
                assert reader.deanonymize_tokens(token).text == name
        assert first.status().mapping_count == second.status().mapping_count == 6
    finally:
        first.close()
        second.close()


def test_damaged_vault_is_noticed_while_running(tmp_path: Path) -> None:
    vault = TokenVault(tmp_path / "state")
    token = vault.token_for("PERSON", "Anna Beispiel", reversible=True)
    assert vault.deanonymize_tokens(token).text == "Anna Beispiel"
    payload = bytearray(vault.mapping_path.read_bytes())
    payload[len(payload) // 2] ^= 1
    # Written in place, so size and permissions stay the same.
    with vault.mapping_path.open("r+b") as stream:
        stream.write(payload)
    try:
        with pytest.raises(VaultCryptoError, match="authentifiziert"):
            vault.deanonymize_tokens(token)
    finally:
        vault.close()


def test_interrupted_save_does_not_stay_in_memory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vault = TokenVault(tmp_path / "state")
    vault.token_for("PERSON", "Anna Beispiel", reversible=True)

    def interrupt(*_args: object, **_kwargs: object) -> None:
        raise KeyboardInterrupt

    try:
        with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
            patch.setattr(vault_module, "_atomic_private_write", interrupt)
            vault.token_for("PERSON", "Berta Beispiel", reversible=True)
        assert vault.status().mapping_count == 1
    finally:
        vault.close()


def test_unsupported_vault_does_not_stay_in_memory(tmp_path: Path) -> None:
    vault, newer = TokenVault(tmp_path / "state"), TokenVault(tmp_path / "state")
    try:
        vault.token_for("PERSON", "Anna Beispiel", reversible=True)
        assert vault.status().mapping_count == 1
        supported = vault.mapping_path.read_bytes()
        mapping = newer._mapping_store()
        mapping._connection.executescript(
            "DELETE FROM mappings; UPDATE vault_metadata SET schema_version = 99;"
        )
        mapping._persist()
        with pytest.raises(VaultCryptoError, match="Schemaversion"):
            vault.status()

        vault.mapping_path.write_bytes(supported)
        assert vault.status().mapping_count == 1
    finally:
        vault.close()
        newer.close()


def _icacls(path: Path, *arguments: str) -> None:
    subprocess.run(["icacls", str(path), *arguments, "/q"], check=True, capture_output=True)


def _rights(folder: Path) -> dict[str, str]:
    """All rights to a folder (``"."``) and to each file in it, as Windows reports them."""

    report = folder.with_name("rights.txt")
    _icacls(folder, "/save", str(report), "/t")
    lines = report.read_text("utf-16-le").splitlines()
    names = (name.removeprefix(folder.name).lstrip("\\") or "." for name in lines[::2])
    return dict(zip(names, lines[1::2], strict=True))


def _rights_of_the_current_user(tmp_path: Path) -> dict[str, str]:
    """What ``_rights`` reports when Windows' own programs have locked everyone else out."""

    account = subprocess.run(
        ["whoami", "/user", "/fo", "csv", "/nh"], check=True, capture_output=True
    ).stdout
    user_id = account.decode("ascii", "replace").split('"')[-2]
    folder = tmp_path / "reference"
    folder.mkdir(exist_ok=True)
    _icacls(folder, "/inheritance:r", "/grant:r", f"*{user_id}:(OI)(CI)F")
    # On GitHub's Windows runner the new folder has the rights from ``tmp_path`` as its own, not as
    # inherited ones, so ``/inheritance:r`` leaves them in place.
    _icacls(folder, "/remove", *LET_IN_BY_PYTHON)
    for name in VAULT_FILES:
        (folder / name).touch()
        _icacls(folder / name, "/inheritance:r", "/grant:r", f"*{user_id}:F")
    return _rights(folder)
