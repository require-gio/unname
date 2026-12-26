"""Include the sources of both PDF libraries with each desktop release."""

import hashlib
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# PyMuPDF's sdist fetches MuPDF separately. Review its setup.py on each upgrade.
PYMUPDF_VERSION = "1.28.0"
MUPDF_SOURCE = "https://mupdf.com/downloads/archive/mupdf-1.28.0-source.tar.gz"
MUPDF_HASH = "sha256:21c7f064903154f1c3a7458bee81f130fc36f9b5147ea13328f9980e02d2dea2"


def download(directory: Path, url: str, expected: str) -> None:
    target = directory / url.rsplit("/", 1)[-1]
    subprocess.run(
        ["curl", "--fail", "--location", "--retry", "3", "--proto", "=https", "-o", target, url],
        check=True,
    )
    with target.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    if f"sha256:{actual}" != expected:
        raise SystemExit(f"Source checksum mismatch for {target.name}")


def main(directory: Path) -> None:
    with (ROOT / "sidecar/uv.lock").open("rb") as stream:
        packages = tomllib.load(stream)["package"]
    (binding,) = (package for package in packages if package["name"] == "pymupdf")
    if binding["version"] != PYMUPDF_VERSION:
        raise SystemExit("Check the MuPDF source URL and checksum for the new PyMuPDF version")
    download(directory, binding["sdist"]["url"], binding["sdist"]["hash"])
    download(directory, MUPDF_SOURCE, MUPDF_HASH)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
