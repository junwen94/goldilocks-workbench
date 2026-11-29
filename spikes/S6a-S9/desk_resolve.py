"""S7, S9: whether each later code's AiiDA plugin resolves beside goldilocks-agent's AiiDA pins.

For each case below this asks uv to resolve goldilocks-agent's four AiiDA requirements (packages/agent/pyproject.toml)
plus one plugin, for macOS arm64 and Python 3.12, with packages published before 2026-11-29, and prints one JSON line
per case: the versions picked, or uv's reason for finding no solution. It writes only into a new temporary folder,
installs nothing, and reads only the package index.

    uv run python spikes/S6a-S9/desk_resolve.py
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

AGENT = ["aiida-core~=2.9.4", "aiida-quantumespresso~=5.1.0", "aiida-pseudo~=1.11.0", "aiida-mlip~=0.3.0"]
WITHOUT_MLIP = [r for r in AGENT if not r.startswith("aiida-mlip")]
EXCLUDE_NEWER = "2026-11-29T00:00:00Z"
# aiida-mlip's main on 2026-11-29, not released; the next release is expected to be close to it.
MLIP_MAIN = "aiida-mlip @ git+https://github.com/stfc/aiida-mlip@0a7becb95ff27f7944ba0b7b26f207589c8e3fde"

CASES: list[tuple[str, list[str]]] = [
    ("aiida-phonopy, unpinned", [*AGENT, "aiida-phonopy"]),
    ("aiida-phonopy 1.8.0", [*AGENT, "aiida-phonopy==1.8.0"]),
    ("aiida-phonopy 1.4.0", [*AGENT, "aiida-phonopy==1.4.0"]),
    ("aiida-phonopy 1.5.0", [*AGENT, "aiida-phonopy==1.5.0"]),
    (
        "aiida-phonopy 1.8.0 and aiida-vasp 5.1.0, without aiida-mlip",
        [*WITHOUT_MLIP, "aiida-phonopy==1.8.0", "aiida-vasp==5.1.0"],
    ),
    (
        "aiida-phonopy 1.8.0 and aiida-vasp 5.1.0, with aiida-mlip's unreleased main",
        [*WITHOUT_MLIP, MLIP_MAIN, "aiida-phonopy==1.8.0", "aiida-vasp==5.1.0"],
    ),
    ("aiida-vasp 5.1.0", [*AGENT, "aiida-vasp==5.1.0"]),
    ("aiida-cp2k 2.2.1", [*AGENT, "aiida-cp2k==2.2.1"]),
    ("aiida-castep 2.0.1", [*AGENT, "aiida-castep==2.0.1"]),
    ("aiida-hyperqueue 0.4.0", [*AGENT, "aiida-hyperqueue==0.4.0"]),
]

SHOWN = {
    "aiida-core",
    "aiida-phonopy",
    "aiida-vasp",
    "parsevasp",
    "aiida-cp2k",
    "aiida-castep",
    "aiida-hyperqueue",
    "phonopy",
    "aiida-pythonjob",
    "aiida-workgraph",
    "janus-core",
    "aiida-mlip",
    "numpy",
}
# The characters uv draws its explanation with.
TREE = "\u00d7\u2570\u2500\u25b6 "
# "name==version", or "name @ git+URL@commit" for a package taken from a git source (aiida-mlip's main).
PIN = re.compile(r"^([A-Za-z0-9_.-]+)(?:==| @ )(\S+)")


def picked(compiled: str) -> dict[str, str]:
    """The versions uv picked (for a git source, its URL and commit), for the packages this spike reports, from
    `uv pip compile` output."""
    out: dict[str, str] = {}
    for line in compiled.splitlines():
        match = PIN.match(line.strip())
        if match and match.group(1).lower() in SHOWN:
            out[match.group(1).lower()] = match.group(2)
    return out


def reason(stderr: str) -> str:
    """uv's explanation, joined into one line, without its tree drawing."""
    lines = [line.strip().lstrip(TREE).strip() for line in stderr.splitlines()]
    return " ".join(line for line in lines if line)


def resolve(requirements: list[str], work: Path) -> dict[str, object]:
    req = work / "requirements.in"
    req.write_text("\n".join(requirements) + "\n")
    command = [
        "uv", "pip", "compile", "--quiet", "--python-version", "3.12", "--python-platform", "aarch64-apple-darwin",
        "--exclude-newer", EXCLUDE_NEWER, str(req), "-o", str(work / "requirements.txt"),
    ]  # fmt: skip
    done = subprocess.run(command, capture_output=True, text=True, check=False, timeout=600)
    if done.returncode != 0:
        return {"resolves": False, "reason": reason(done.stderr)}
    return {"resolves": True, "picked": picked((work / "requirements.txt").read_text())}


def main() -> int:
    for name, requirements in CASES:
        # A new folder for each case: `uv pip compile` prefers the versions already in an existing output file.
        with tempfile.TemporaryDirectory(prefix="desk-resolve-") as tmp:
            print(json.dumps({"case": name, "requirements": requirements, **resolve(requirements, Path(tmp))}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
