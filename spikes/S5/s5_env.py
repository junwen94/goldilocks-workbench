"""S5's environments, weights and AiiDA profiles (workbench plan, "S5 aiida-mlip with MACE").

Imports neither AiiDA nor torch, and only the standard library, so the driver also runs in a bare Python 3.12 (the
linux/amd64 container, which installs nothing else). Everything that imports AiiDA runs as a subprocess with
AIIDA_PATH set to a fresh run folder under ~/.cache/goldilocks-spikes/s5/, as S2 and S3 do; everything that imports
torch or MACE runs in the separate janus environment's own Python. The user's ~/.aiida and ~/.cache/mace are never
read or written: the driver compares their names and modification times before and after, never their contents.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("GOLDILOCKS_SPIKES_CACHE", Path.home() / ".cache" / "goldilocks-spikes")) / "s5"
JANUS_PROJECT = HERE / "janus-env"
PROFILE = "s5"
ARCH = "mace_mp"

# MACE-MP-0's small and medium checkpoints, at the URLs mace-torch 0.3.12 uses for "small" and "medium"
# (mace/calculators/foundations_models.py), with the sha256 and size Claude observed when downloading them on
# 2026-11-28. The mace-mp README gives MACE-MP-0's licence as MIT (checked 2026-11-28). S5 tests that a pinned digest
# can be checked before a model is used; which checkpoint is the default is the owner's to confirm (plan, "Spec items
# resolved here").
RELEASES = "https://github.com/ACEsuit/mace-mp/releases/download/mace_mp_0"
WEIGHTS: dict[str, dict[str, Any]] = {
    "mace-mp-0-small": {
        "url": f"{RELEASES}/2023-12-10-mace-128-L0_energy_epoch-249.model",
        "sha256": "2ddb079cee0e131eaaf6912ba581b394551ead283e95c99cfe78c605d10b5736",
        "size": 32581838,
    },
    "mace-mp-0-medium": {
        "url": f"{RELEASES}/2023-12-03-mace-128-L1_epoch-199.model",
        "sha256": "01bfe22100139f424713cf921144e5509cbe353d67aa9fa1be9c6e1e0ed35845",
        "size": 44422970,
    },
}
# The newest janus-core on PyPI on 2026-11-28, for the one question whether aiida-mlip 0.3.0's command lines still
# work with it. Not locked: resolved when the experiment runs, and the versions it got are recorded.
NEWEST_JANUS = "0.9.9"


def new_run(name: str, root: Path = ROOT) -> Path:
    folder = root / f"{time.strftime('%Y%m%d-%H%M%S')}-{name}"
    folder.mkdir(parents=True)
    return folder


def record(out: Path, entry: dict[str, Any]) -> None:
    with out.open("a") as stream:
        stream.write(json.dumps(entry, default=str) + "\n")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def du_bytes(path: Path) -> int:
    """Bytes on disk under `path`, as `du -sk` counts them (APFS clones count in full)."""
    if not path.exists():
        return 0
    out = subprocess.run(["du", "-sk", str(path)], capture_output=True, text=True, check=True).stdout
    return int(out.split()[0]) * 1024


def snapshot(folder: Path) -> list[str]:
    """Names and modification times under `folder`, two levels deep; never the files' contents."""
    if not folder.exists():
        return []
    entries = [folder, *folder.iterdir()]
    entries += [child for entry in list(folder.iterdir()) if entry.is_dir() for child in entry.iterdir()]
    return sorted(f"{int(entry.stat().st_mtime)} {entry}" for entry in entries)


def home_snapshots() -> dict[str, list[str]]:
    home = Path.home()
    return {"~/.aiida": snapshot(home / ".aiida"), "~/.cache/mace": snapshot(home / ".cache" / "mace")}


# The separate janus environment


def janus_paths(env_dir: Path) -> dict[str, Path]:
    venv = env_dir / ".venv"
    return {"venv": venv, "python": venv / "bin" / "python", "janus": venv / "bin" / "janus"}


def copy_project(env_dir: Path, project: Path = JANUS_PROJECT, edits: dict[str, str] | None = None) -> None:
    """Copies the environment's pyproject.toml (and its lock, unless `edits` change the project) into `env_dir`, so
    the environment is built there and never inside the repository."""
    env_dir.mkdir(parents=True, exist_ok=True)
    text = (project / "pyproject.toml").read_text()
    for old, new in (edits or {}).items():
        if old not in text:
            raise ValueError(f"{old!r} is not in {project / 'pyproject.toml'}")
        text = text.replace(old, new)
    (env_dir / "pyproject.toml").write_text(text)
    if not edits:
        shutil.copy2(project / "uv.lock", env_dir / "uv.lock")


def uv_env(cache: Path, pythons: Path | None) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("VIRTUAL_ENV", "UV_", "PYTHON"))}
    env["UV_CACHE_DIR"] = str(cache)
    # Only uv's own Python builds, as the app's first launch uses (D21.2), never one already on the machine.
    env["UV_PYTHON_PREFERENCE"] = "only-managed"
    if pythons is not None:
        env["UV_PYTHON_INSTALL_DIR"] = str(pythons)
    return env


def build_env(env_dir: Path, cache: Path, pythons: Path | None, locked: bool = True) -> dict[str, Any]:
    """Installs the environment in `env_dir` with uv: from the lock (`locked`) or resolved now. With a fresh `cache`
    and `pythons` folder this is a cold install: Python itself and every wheel are downloaded."""
    env = uv_env(cache, pythons)
    started = time.monotonic()
    if not locked:
        lock = subprocess.run(["uv", "lock", "--project", str(env_dir)], env=env, capture_output=True, text=True)
        if lock.returncode:
            return {"ok": False, "step": "lock", "stderr": lock.stderr[-2000:]}
    args = ["uv", "sync", "--project", str(env_dir), "--python", "3.12"] + (["--locked"] if locked else [])
    sync = subprocess.run(args, env=env, capture_output=True, text=True)
    seconds = round(time.monotonic() - started, 2)
    return {
        "ok": sync.returncode == 0,
        "seconds": seconds,
        "stderr": sync.stderr[-2000:] if sync.returncode else sync.stderr.strip().splitlines()[:3],
        "venv_bytes": du_bytes(janus_paths(env_dir)["venv"]),
        "cache_bytes": du_bytes(cache),
        "python_bytes": du_bytes(pythons) if pythons else None,
        "packages": installed_versions(env_dir),
    }


def installed_versions(env_dir: Path) -> dict[str, str]:
    """Versions of the packages S5 cares about, read from the environment's dist-info folders (no import)."""
    wanted = {"janus_core", "mace_torch", "torch", "numpy", "ase", "typer", "e3nn", "codecarbon", "torch_dftd"}
    found = {}
    for site in janus_paths(env_dir)["venv"].glob("lib/python3.*/site-packages"):
        for info in site.glob("*.dist-info"):
            name, _, version = info.name[: -len(".dist-info")].partition("-")
            if name.lower() in wanted:
                found[name.lower()] = version
    return dict(sorted(found.items()))


def timed(
    args: list[str], cwd: Path | None = None, timeout: float = 600, env: dict[str, str] | None = None
) -> dict[str, Any]:
    started = time.monotonic()
    done = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env)
    return {
        "returncode": done.returncode,
        "seconds": round(time.monotonic() - started, 2),
        "stdout_tail": done.stdout.strip().splitlines()[-3:],
        "error": last_error(done.stderr) if done.returncode else None,
    }


def last_error(stderr: str) -> str:
    """The last line of a traceback that names an exception, or the last non-empty line."""
    lines = [line.strip(" │") for line in stderr.splitlines() if line.strip(" │╰─╯")]
    for line in reversed(lines):
        if re.match(r"^[A-Za-z_.]*(Error|Exception)\b", line):
            index = lines.index(line)
            return " ".join([line, *lines[index + 1 : index + 2]])[:400]
    return lines[-1][:400] if lines else ""


# Weights


class Refused(ValueError):
    """A checkpoint that is not the file it must be. Nothing loads it: a MACE checkpoint is a pickled torch module, and
    loading it runs code."""


def check_pinned(path: Path, name: str) -> str:
    """Returns the sha256 of checkpoint `name` at `path`, or refuses (Refused) unless the file has the size and sha256
    pinned in WEIGHTS. Every step that loads a checkpoint calls this first, on the file it loads."""
    spec = WEIGHTS[name]
    if not path.is_file():
        raise Refused(f"{path} does not exist")
    if path.stat().st_size != spec["size"]:
        raise Refused(f"{path} has {path.stat().st_size} bytes, not the {spec['size']} pinned for {name}")
    digest = sha256(path)
    if digest != spec["sha256"]:
        raise Refused(f"{path} has sha256 {digest}, not the one pinned for {name}")
    return digest


def digest_file(copy: Path) -> Path:
    """Where float32_copy records the sha256 of a copy it made."""
    return copy.with_name(copy.name + ".sha256")


def recorded_sha256(copy: Path) -> str | None:
    record = digest_file(copy)
    return record.read_text().strip() if record.is_file() else None


def check_copy(path: Path) -> str:
    """Returns the sha256 of a float32 copy, or refuses (Refused) unless it is the one recorded when float32_copy made
    it from a pinned original. S5 pins no copy: a copy's bytes differ between macOS and Linux (result, item 4)."""
    recorded = recorded_sha256(path)
    if recorded is None or not path.is_file():
        raise Refused(f"{path} or the record of its sha256 does not exist")
    digest = sha256(path)
    if digest != recorded:
        raise Refused(f"{path} has sha256 {digest}, not the {recorded} recorded when it was made")
    return digest


def fetch_weights(name: str, folder: Path) -> dict[str, Any]:
    """Downloads a pinned checkpoint under a temporary name and keeps it only if its sha256 and size are the pinned
    ones; otherwise deletes it. Nothing loads the file here; the steps that do check it again (check_pinned)."""
    spec = WEIGHTS[name]
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.model"
    partial = folder / f"{name}.model.part"
    started = time.monotonic()
    with urllib.request.urlopen(spec["url"], timeout=300) as response, partial.open("wb") as stream:
        final_url = response.geturl()
        shutil.copyfileobj(response, stream)
    digest, size = sha256(partial), partial.stat().st_size
    with partial.open("rb") as stream:
        is_zip = stream.read(4) == b"PK\x03\x04"
    kept = digest == spec["sha256"] and size == spec["size"]
    if kept:
        partial.replace(path)
    else:
        partial.unlink()
    return {
        "name": name,
        "path": str(path),
        "seconds": round(time.monotonic() - started, 2),
        "bytes": size,
        "sha256": digest,
        "digest_matches": digest == spec["sha256"],
        "size_matches": size == spec["size"],
        "kept": kept,
        "served_from": final_url.split("/")[2],
        "zip": is_zip,
    }


def archive_root(path: Path) -> str:
    """The folder that holds a torch archive's records, read from the zip's directory; nothing is unpickled."""
    with zipfile.ZipFile(path) as archive:
        return archive.namelist()[0].split("/", 1)[0]


def float32_copy(env_dir: Path, name: str, source: Path, target: Path) -> dict[str, Any]:
    """Writes the float32 copy that MPS needs (s5_float32.py) twice, from checkpoint `name` at `source` once it is
    checked against its pin, and records whether the two files are identical, which decides whether a digest can be
    pinned for the copy as well as for the original. torch.save puts an archive's records under a folder named after
    the file, so both attempts are written under `target`'s name, in two folders. The first becomes `target`, and its
    sha256 is recorded beside it (digest_file) for check_copy."""
    check_pinned(source, name)
    python = str(janus_paths(env_dir)["python"])
    runs: list[dict[str, Any]] = []
    for attempt in (1, 2):
        path = target.parent / f"float32-{attempt}" / target.name
        path.parent.mkdir(parents=True, exist_ok=True)
        done = subprocess.run(
            [python, str(HERE / "s5_float32.py"), str(source), str(path)], capture_output=True, text=True
        )
        if done.returncode:
            return {"ok": False, "error": last_error(done.stderr)}
        runs.append(
            {
                "path": path,
                "sha256": sha256(path),
                "bytes": path.stat().st_size,
                "dtypes": done.stdout.strip().splitlines()[-1],
                "archive_root": archive_root(path),
            }
        )
    shutil.copy2(Path(runs[0]["path"]), target)
    digest_file(target).write_text(sha256(target) + "\n")
    return {
        "ok": True,
        "path": str(target),
        "sha256": [r["sha256"] for r in runs],
        "identical": runs[0]["sha256"] == runs[1]["sha256"],
        "bytes": runs[0]["bytes"],
        "dtypes": runs[0]["dtypes"],
        "archive_root": runs[0]["archive_root"],
    }


# AiiDA profiles (as S2 and S3)


def config_dir(run: Path) -> Path:
    return run / ".aiida"


def environment(run: Path) -> dict[str, str]:
    """The environment of every AiiDA subprocess of a run: its own AIIDA_PATH and S5's modules on PYTHONPATH (daemon
    workers inherit the starting process's environment, and so do the CalcJobs they run)."""
    env = dict(os.environ)
    env["AIIDA_PATH"] = str(run)
    env["PYTHONPATH"] = os.pathsep.join([str(HERE), *filter(None, [env.get("PYTHONPATH", "")])])
    env.pop("AIIDA_PROFILE", None)
    return env


def verdi(run: Path, *args: str, check: bool = True, timeout: float = 300) -> subprocess.CompletedProcess[str]:
    command = ["verdi", *args] if args[:1] == ("presto",) else ["verdi", "-p", PROFILE, *args]
    return subprocess.run(command, env=environment(run), capture_output=True, text=True, check=check, timeout=timeout)


def inside(run: Path, *args: str, timeout: float = 3600) -> subprocess.CompletedProcess[str]:
    """Runs s5_inside.py (which imports AiiDA) under the run's AIIDA_PATH, with the driver's Python."""
    return subprocess.run(
        [sys.executable, str(HERE / "s5_inside.py"), *args],
        env=environment(run),
        capture_output=True,
        text=True,
        timeout=timeout,
        cwd=run,
    )


def setup_profile(run: Path, caching: bool = True) -> list[str]:
    """A profile like goldilocks-agent's: SQLite storage, the ZeroMQ broker, presto's localhost; caching on for every
    process (D39: on by default)."""
    presto = verdi(run, "presto", "--use-zeromq", "--profile-name", PROFILE, "--non-interactive")
    if caching:
        verdi(run, "config", "set", "caching.default_enabled", "True")
    return presto.stdout.strip().splitlines()[-3:]


def daemon_start(run: Path) -> None:
    verdi(run, "daemon", "start", "1")
    started = time.monotonic()
    while not alive(broker_pid(run)):
        if time.monotonic() - started > 20:
            raise TimeoutError(f"the broker of {run} did not start within 20 s")
        time.sleep(0.2)


def daemon_stop(run: Path) -> None:
    verdi(run, "daemon", "stop", check=False, timeout=120)


def broker_pid(run: Path) -> int | None:
    found = sorted((config_dir(run) / "broker").glob(f"*-{PROFILE}/broker.pid"))
    return int(found[0].read_text().split()[-1]) if found else None


def alive(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def leftovers(run: Path) -> list[str]:
    """Processes of this run still alive: the circus daemon and the broker, from their pid files."""
    found = []
    for pid_file in [
        *(config_dir(run) / "daemon").glob("circus-*.pid"),
        *(config_dir(run) / "broker").glob("*/broker.pid"),
    ]:
        try:
            pid = int(pid_file.read_text().split()[-1])
        except (OSError, ValueError):
            continue
        if alive(pid):
            found.append(f"{pid_file.name}: {pid}")
    return found
