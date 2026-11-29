"""Fetch the source releases that the desk checks S6a, S7, S8 and S9 read.

Standard library only. Each release is downloaded from PyPI into its own new folder under the work folder
(default `~/.cache/goldilocks-spikes/desk/src/`), kept only if its size and sha256 are the pinned ones, and unpacked
with tarfile's "data" filter. Nothing from a release is imported or run here.

    python3 -I spikes/S6a-S9/desk_fetch.py [--work DIR]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tarfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path

DEFAULT_WORK = Path.home() / ".cache" / "goldilocks-spikes" / "desk"


@dataclass(frozen=True)
class Release:
    name: str
    version: str
    filename: str
    size: int
    sha256: str

    @property
    def url(self) -> str:
        return f"https://files.pythonhosted.org/packages/source/{self.name[0]}/{self.name}/{self.filename}"

    @property
    def folder(self) -> str:
        return f"{self.name}-{self.version}"


# Each package's newest release on PyPI on 2026-11-29, except aiida-core and aiida-quantumespresso, which are the
# versions in `uv.lock`, and aiida-phonopy 1.2.1. Size and sha256 as PyPI lists them for the source distribution.
RELEASES: tuple[Release, ...] = (
    Release(
        "aiida-core",
        "2.9.4",
        "aiida_core-2.9.4.tar.gz",
        1093363,
        "32dfab7ce678c2d42ce4c1327422a54ae05a4f76993cbec50c05f6ea250a4a80",
    ),
    Release(
        "aiida-quantumespresso",
        "5.1.0",
        "aiida_quantumespresso-5.1.0.tar.gz",
        734481,
        "489946c36b921b1c4e365da19c49df51e96feafadd5bf39416aa260aebdb5471",
    ),
    Release(
        "aiida-vasp",
        "5.1.0",
        "aiida_vasp-5.1.0.tar.gz",
        14410804,
        "558c39c1de110254a9bb93095e0da9cec96411d8cb07881fa7d02d6f6f7f576d",
    ),
    Release(
        "parsevasp",
        "3.4.0",
        "parsevasp-3.4.0.tar.gz",
        1908101,
        "c761f2c85572eae5924e7fca2fc89ee31ed8f6c3f21babf8ece9da983629904f",
    ),
    Release(
        "aiida-phonopy",
        "1.8.0",
        "aiida_phonopy-1.8.0.tar.gz",
        265103,
        "21fe68173717d61618a8875e8bf8dace84a32d0c793e6f51e7fbe4d6fe30de2d",
    ),
    # The newest aiida-phonopy that resolves beside aiida-mlip 0.3.0 (desk_resolve.py).
    Release(
        "aiida-phonopy",
        "1.2.1",
        "aiida_phonopy-1.2.1.tar.gz",
        264750,
        "45bd9d5184f5879f11895f77f6f73c154ec8cf693a6a5a95ffcb5ab9b6670353",
    ),
    Release(
        "aiida-cp2k",
        "2.2.1",
        "aiida_cp2k-2.2.1.tar.gz",
        30184,
        "68f28f6486df9601f007ca4ef873fc4329227c9b3567c3deca6a410c228d9ced",
    ),
    Release(
        "aiida-castep",
        "2.0.1",
        "aiida-castep-2.0.1.tar.gz",
        140005,
        "2e64174f48a2e6b41d46480e21713a15de0e4f429699d75c0ff420dca008aebc",
    ),
    Release(
        "aiida-hyperqueue",
        "0.4.0",
        "aiida_hyperqueue-0.4.0.tar.gz",
        11542,
        "8e0796bb721fd1eceeeb71468f37fc17f0b6258011e87b664886fa7a82cb0343",
    ),
)


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def fetch(release: Release, src: Path) -> dict[str, object]:
    """Download, check and unpack one release into a new folder; return what was done."""
    folder = src / release.folder
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    archive = folder / release.filename
    with urllib.request.urlopen(release.url, timeout=120) as response, archive.open("wb") as out:
        shutil.copyfileobj(response, out)
    size = archive.stat().st_size
    digest = sha256_of(archive)
    if size != release.size or digest != release.sha256:
        archive.unlink()
        return {"release": release.folder, "ok": False, "size": size, "sha256": digest}
    with tarfile.open(archive) as tar:
        tar.extractall(folder / "unpacked", filter="data")
    return {"release": release.folder, "ok": True, "size": size, "sha256": digest}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--work", type=Path, default=DEFAULT_WORK, help="work folder (default: %(default)s)")
    args = parser.parse_args(argv)
    src = args.work.expanduser() / "src"
    failed = 0
    for release in RELEASES:
        outcome = fetch(release, src)
        print(json.dumps(outcome))
        failed += 0 if outcome["ok"] else 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
