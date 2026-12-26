# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the Tauri sidecar.

The spec is executed by ``scripts/build-sidecar.mjs`` on the exact target platform.
Native Tesseract files and the Vision helper (macOS) are intentionally included via
``binaries``: only then does PyInstaller normalize macOS install names/rpaths and
sign the entire Mach-O dependency chain (with ``SidecarEntitlements.plist``).

``PRESIDIO_SIDECAR_LAYOUT`` chooses the shape (``scripts/sidecar-artifact.mjs``):
``onedir`` on macOS, because a onefile bootloader cannot start inside the App
Sandbox, and ``onefile`` on Windows, where Tauri expects a single ``externalBin``.
"""

import json
import os
import re
from pathlib import Path, PurePosixPath, PureWindowsPath

from PyInstaller import isolated
from PyInstaller.depend.bindepend import get_imports
from PyInstaller.utils.hooks import (
    collect_all,
    collect_data_files,
    collect_submodules,
    copy_metadata,
)


SIDE_CAR_ROOT = Path(SPECPATH).resolve()
ASSET_ROOT = Path(
    os.environ.get("PRESIDIO_SIDECAR_ASSETS", SIDE_CAR_ROOT / "bundle-assets")
).resolve()
MANIFEST_PATH = ASSET_ROOT / "asset-manifest.json"
TARGET = os.environ.get("PRESIDIO_SIDECAR_TARGET", "").strip()
BINARY_NAME = os.environ.get("PRESIDIO_SIDECAR_BINARY_NAME", "").strip()
CODESIGN_IDENTITY = os.environ.get("PRESIDIO_CODESIGN_IDENTITY") or None
ENTITLEMENTS_FILE = os.environ.get("PRESIDIO_ENTITLEMENTS_FILE") or None
LAYOUT = os.environ.get("PRESIDIO_SIDECAR_LAYOUT", "").strip()
#: In a onedir build: the executable inside the folder named ``BINARY_NAME``.
EXECUTABLE_NAME = os.environ.get("PRESIDIO_SIDECAR_EXECUTABLE_NAME", "").strip()

if not TARGET or not BINARY_NAME:
    raise SystemExit(
        "PRESIDIO_SIDECAR_TARGET und PRESIDIO_SIDECAR_BINARY_NAME muessen gesetzt sein."
    )
if LAYOUT not in ("onefile", "onedir"):
    raise SystemExit("PRESIDIO_SIDECAR_LAYOUT muss onefile oder onedir sein.")
if LAYOUT == "onedir" and not EXECUTABLE_NAME:
    raise SystemExit("Ein onedir-Build braucht PRESIDIO_SIDECAR_EXECUTABLE_NAME.")
if not MANIFEST_PATH.is_file():
    raise SystemExit(
        f"Vorbereitete Assets fehlen: {MANIFEST_PATH}. Erst prepare-sidecar-assets.py ausfuehren."
    )

manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
if manifest.get("schema") != 1 or manifest.get("target") != TARGET:
    raise SystemExit("Asset-Manifest passt nicht zum angeforderten Zielsystem.")

datas = []
binaries = []
hiddenimports = []
for entry in manifest.get("files", []):
    relative = PurePosixPath(entry["path"])
    source = ASSET_ROOT.joinpath(*relative.parts)
    destination = str(PurePosixPath("assets", *relative.parts[:-1]))
    item = (str(source), destination)
    if entry.get("kind") == "binary":
        binaries.append(item)
    elif entry.get("kind") == "data":
        datas.append(item)
    else:
        raise SystemExit(f"Unbekannter Asset-Typ: {entry!r}")
datas.append((str(MANIFEST_PATH), "assets"))

# FastAPI/Presidio/spaCy use registries and dynamic imports.
# ``collect_all`` includes data, native extensions, and submodules;
# package metadata remains available for health reports and plugin detection.
COLLECTED_PACKAGES = (
    "faker",
    "presidio_analyzer",
    "pycountry",
    "spacy",
    "tldextract",
)
for package in COLLECTED_PACKAGES:
    package_datas, package_binaries, package_hidden = collect_all(package)
    datas.extend(package_datas)
    binaries.extend(package_binaries)
    hiddenimports.extend(package_hidden)

# python-docx opens ``docx/parts/../templates``. On macOS that works only if ``parts``
# exists as a folder; without it, every Word file that has no comments is refused.
datas.extend(collect_data_files("docx", include_py_files=True, includes=["parts/__init__.py"]))

for package in (
    "uvicorn",
    "presidio_analyzer",
    "spacy.lang.de",
):
    hiddenimports.extend(collect_submodules(package))

for distribution in (
    "fastapi",
    "onnxruntime",
    "presidio-analyzer",
    "pymupdf",
    "spacy",
    "tokenizers",
    "uvicorn",
    # Nothing reads these. They bring the license texts of cffi, Pillow and pytesseract,
    # and of tzdata, which only Windows needs.
    "cryptography",
    "faker",
    "pytesseract",
):
    try:
        datas.extend(copy_metadata(distribution, recursive=True))
    except Exception as error:
        raise SystemExit(f"Paketmetadaten fehlen fuer {distribution}: {error}") from error

EXCLUDED_MODULES = [
    "tkinter",
    "pytest",
    # Name detection uses ONNX without gliner, PyTorch
    # and transformers. Explicitly exclude them so they do not
    # end up in the package even if the build environment has the ``modellbau`` group.
    "gliner",
    "torch",
    "transformers",
    # pytesseract, tqdm, PyMuPDF and others import these if they are installed. An
    # existing environment keeps packages that the lock no longer names.
    "azure",
    "fontTools",
    "matplotlib",
    "pandas",
    # The sidecar only checks numbers. The names of places, carriers and time zones
    # are most of phonenumbers.
    "phonenumbers.carrier",
    "phonenumbers.carrierdata",
    "phonenumbers.geocoder",
    "phonenumbers.geodata",
    "phonenumbers.timezone",
    "phonenumbers.tzdata",
    # Tests that the packages install along with themselves.
    "spacy.tests",
    "thinc.tests",
]


@isolated.decorate
def loaded_faker_modules():
    """The provider modules Faker loads for every locale of the invented values."""
    import sys

    from faker import Faker

    from presidio_sidecar.languages import SURROGATE_LOCALES

    for locale in SURROGATE_LOCALES:
        Faker(locale)
    return [name for name in sys.modules if name.startswith("faker.providers")]


FAKER_MODULES = frozenset(loaded_faker_modules())


def is_unused_module(name):
    # Faker brings some 80 locales and finds them at runtime by their folders, so an
    # unused one has to go both as a module and as a file.
    return name.startswith("faker.providers.") and name not in FAKER_MODULES


SOURCE_SUFFIXES = {".py", ".pyi", ".pyx", ".pxd", ".hh", ".c", ".cpp"}


def is_unused_file(destination):
    # A Windows path understands the separators of both build platforms.
    path = PureWindowsPath(destination)
    # Country names in other languages; the sidecar reads only the ISO codes.
    if path.parts[:2] == ("pycountry", "locales"):
        return True
    # Sources of modules that the package contains in compiled form. The generated ``.cpp``
    # files are by far the largest part; only the Windows wheels bring them. What has to
    # stay: the ``.cu`` files of thinc, which it reads on import, and the sources of
    # Presidio, which opens ``nlp_engine/../conf`` and needs the folder to exist for that.
    if path.parts[0] in {"spacy", "thinc"} and path.suffix in SOURCE_SUFFIXES:
        return True
    return is_unused_module(".".join(path.parent.parts))


def unlinked_onnx_libraries(binaries):
    """The second copy of the runtime in the macOS and Windows wheels of ONNX Runtime.

    The Python module contains the whole runtime; the library next to it is meant for
    programs in other languages. It stays as soon as a file of the package links it.
    """
    own = [entry for entry in binaries if PureWindowsPath(entry[0]).parts[0] == "onnxruntime"]
    # Windows ignores the case of a library name.
    linked = {
        PurePosixPath(name).name.lower() for entry in own for name, _path in get_imports(entry[1])
    }
    names = {PureWindowsPath(entry[0]).name.lower(): entry[0] for entry in own}
    return {
        destination
        for name, destination in names.items()
        if re.fullmatch(r"libonnxruntime\..*\.dylib|onnxruntime\.dll", name) and name not in linked
    }


target_arch = None
if "apple-darwin" in TARGET:
    target_arch = "arm64" if TARGET.startswith("aarch64-") else "x86_64"
if ENTITLEMENTS_FILE and not Path(ENTITLEMENTS_FILE).is_file():
    raise SystemExit(f"Sidecar-Entitlements fehlen: {ENTITLEMENTS_FILE}")

analysis = Analysis(
    [str(SIDE_CAR_ROOT / "pyinstaller_entry.py")],
    pathex=[str(SIDE_CAR_ROOT / "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=sorted(set(hiddenimports)),
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDED_MODULES,
    noarchive=False,
    optimize=1,
)
# PyInstaller's own hooks add whole packages during ``Analysis``, so what the sidecar
# never reads can only be dropped here. Change the lists in place: ``PYZ`` finds the
# compiled modules through the identity of ``pure``.
unlinked = unlinked_onnx_libraries(analysis.binaries)
analysis.binaries[:] = [entry for entry in analysis.binaries if entry[0] not in unlinked]
analysis.datas[:] = [entry for entry in analysis.datas if not is_unused_file(entry[0])]
analysis.pure[:] = [entry for entry in analysis.pure if not is_unused_module(entry[0])]
pyz = PYZ(analysis.pure)

executable_options = dict(
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=target_arch,
    codesign_identity=CODESIGN_IDENTITY,
    entitlements_file=ENTITLEMENTS_FILE,
)

if LAYOUT == "onefile":
    executable = EXE(
        pyz,
        analysis.scripts,
        analysis.binaries,
        analysis.datas,
        [],
        name=BINARY_NAME,
        **executable_options,
    )
else:
    # COLLECT signs every collected binary with the executable's identity and
    # entitlements, so the whole folder carries one signature chain.
    executable = EXE(
        pyz,
        analysis.scripts,
        [],
        exclude_binaries=True,
        name=EXECUTABLE_NAME,
        **executable_options,
    )
    COLLECT(
        executable,
        analysis.binaries,
        analysis.datas,
        strip=False,
        upx=False,
        name=BINARY_NAME,
    )
