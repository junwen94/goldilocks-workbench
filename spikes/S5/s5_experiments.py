"""S5, aiida-mlip with MACE (workbench plan, Phase 1): the experiments.

Imports only the standard library and s5_env, so it also runs in a bare Python (the linux/amd64 container). Every
experiment works in one folder, --work, where the separate janus environments and the checkpoints live, so that a later
experiment can run without the network (the Linux container's second phase does). Experiments:
  env       the janus environment (spikes/S5/janus-env) installed from its lock with a fresh uv cache and a fresh
            Python folder (a cold install), then again from the warm cache; the imports a single point needs, timed
            the first and the second time; the same project resolved now without its typer bound, and with
            janus-core 0.9.9, each started once (`janus --version`)
  weights   MACE-MP-0 small and medium downloaded under a temporary name and kept only if their sha256 and size are
            the pinned ones; a float32 copy of each, made twice, for MPS
  numerics  s5_numerics.py in the janus environment, for each checkpoint: CPU float64 and float32, MPS float32
  cli       `janus singlepoint` run directly with the command line aiida-mlip 0.3.0 builds: three times with
            janus-core 0.7.6, once with 0.9.9
  aiida     aiida-mlip's CalcJobs through the daemon on presto's localhost (s5_inside.py): single point, relaxation
            and descriptors; failures (a relaxation cut short, a species the model lacks, a code that keeps the
            daemon's PYTHONPATH, janus-core 0.9.9, the environment without the typer bound, MPS with the float64
            checkpoint); repeats with caching on, of a finished job and of failed ones; and the time AiiDA adds to a
            short job, at presto's poll interval and at 0.1 s
Every step that loads a checkpoint checks the file it loads first, and refuses it otherwise: an original against its
pinned sha256 and size, a float32 copy against the sha256 recorded when it was made (s5_env.check_pinned, check_copy).
Before and after, the names and modification times under ~/.aiida and ~/.cache/mace are compared, never their
contents. Results are JSON lines in --out; the driver refuses a results file that already has lines, so two runs are
never mixed.
Usage: uv run python spikes/S5/s5_experiments.py [--only env,weights] [--work DIR] [--out FILE]
"""

import argparse
import json
import platform
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

import s5_env as e

Writer = Callable[[dict[str, Any]], None]
CHECKPOINTS = ("mace-mp-0-small", "mace-mp-0-medium")
MEDIUM = "mace-mp-0-medium"
ENVS = {"locked": "janus-env", "warm": "janus-env-warm", "typer": "janus-env-typer", "newest": "janus-env-newest"}
TYPER_BOUND = '  "typer<0.29",\n'


class Work:
    """The folders of one --work directory."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.cache = root / "uv-cache"
        self.pythons = root / "uv-python"
        self.weights = root / "weights"

    def env(self, kind: str) -> Path:
        return self.root / ENVS[kind]

    def model(self, name: str, float32: bool = False) -> Path:
        return self.weights / (f"{name}-float32.model" if float32 else f"{name}.model")


def mac() -> bool:
    return platform.system() == "Darwin"


def package_version(name: str) -> str | None:
    try:
        return version(name)
    except PackageNotFoundError:
        return None


# What a `janus singlepoint` imports before it computes anything; the first time after an install, Python also
# compiles these modules.
IMPORTS = "import torch, mace.calculators, janus_core.cli.janus"


def janus_start(env_dir: Path) -> dict[str, Any]:
    return e.timed([str(e.janus_paths(env_dir)["janus"]), "--version"], timeout=600)


def janus_imports(env_dir: Path) -> dict[str, Any]:
    return e.timed([str(e.janus_paths(env_dir)["python"]), "-c", IMPORTS], timeout=600)


def experiment_env(w: Work, write: Writer) -> None:
    locked = w.env("locked")
    for label, folder, cache, pythons in (
        ("cold", locked, w.cache, w.pythons),
        ("warm", w.env("warm"), w.cache, w.pythons),
    ):
        if folder.exists():
            shutil.rmtree(folder)
        if label == "cold":
            for fresh in (cache, pythons):
                shutil.rmtree(fresh, ignore_errors=True)
        e.copy_project(folder)
        entry = e.build_env(folder, cache, pythons)
        write({"experiment": "env", "install": label, **entry})
    for attempt in ("first", "second"):
        write({"experiment": "env", "imports": attempt, "env": "locked", **janus_imports(locked)})
    for kind, edits in (
        ("typer", {TYPER_BOUND: ""}),
        ("newest", {TYPER_BOUND: "", '"janus-core[mace]==0.7.6"': f'"janus-core[mace]=={e.NEWEST_JANUS}"'}),
    ):
        folder = w.env(kind)
        shutil.rmtree(folder, ignore_errors=True)
        e.copy_project(folder, edits=edits)
        entry = e.build_env(folder, w.cache, w.pythons, locked=False)
        write({"experiment": "env", "install": kind, **entry, "start": janus_start(folder) if entry["ok"] else None})


def experiment_weights(w: Work, write: Writer) -> None:
    for name in CHECKPOINTS:
        entry = e.fetch_weights(name, w.weights)
        if entry["kept"]:
            entry["float32"] = e.float32_copy(w.env("locked"), name, w.model(name), w.model(name, float32=True))
        write({"experiment": "weights", **entry})


def experiment_numerics(w: Work, out: Path, write: Writer) -> None:
    python = e.janus_paths(w.env("locked"))["python"]
    for name in CHECKPOINTS:
        e.check_pinned(w.model(name), name)
        e.check_copy(w.model(name, float32=True))
        args = [str(python), str(e.HERE / "s5_numerics.py"), "--model", str(w.model(name))]
        args += ["--model32", str(w.model(name, float32=True)), "--label", name, "--out", str(out)]
        started = time.monotonic()
        done = subprocess.run(args, capture_output=True, text=True, timeout=4 * 3600, cwd=w.root)
        write(
            {
                "experiment": "numerics",
                "kind": "run",
                "model": name,
                "returncode": done.returncode,
                "seconds": round(time.monotonic() - started, 1),
                "error": e.last_error(done.stderr) if done.returncode else None,
            }
        )


WRITE_SI = (
    "import sys; from ase.collections import dcdft; from ase.io import write; "
    "a = dcdft['Si'] * (2, 2, 2); a.rattle(stdev=0.05, seed=5); write(sys.argv[1], a)"
)


def aiida_mlip_command(device: str, precision: str) -> list[str]:
    """The arguments aiida-mlip 0.3.0's Singlepoint gives `janus` for a model input (calculations/base.py and
    singlepoint.py): the calculation, then --struct, --log, --calc-kwargs (precision, then the model's file name),
    --device, --arch and --out."""
    calc_kwargs = {"default_dtype": precision, "model": "mlff.model"}
    return [
        *("singlepoint", "--struct", "aiida.xyz", "--log", "aiida.log", "--calc-kwargs", str(calc_kwargs)),
        *("--device", device, "--arch", e.ARCH, "--out", "aiida-results.xyz"),
    ]


def experiment_cli(w: Work, write: Writer) -> None:
    for kind, runs in (("locked", 3), ("newest", 1)):
        env_dir = w.env(kind)
        if not e.janus_paths(env_dir)["janus"].exists():
            write({"experiment": "cli", "env": kind, "skipped": "environment not installed"})
            continue
        for attempt in range(1, runs + 1):
            folder = w.root / "cli" / f"{kind}-{attempt}"
            shutil.rmtree(folder, ignore_errors=True)
            folder.mkdir(parents=True)
            shutil.copy2(w.model(MEDIUM), folder / "mlff.model")
            e.check_pinned(folder / "mlff.model", MEDIUM)
            python = str(e.janus_paths(w.env("locked"))["python"])
            subprocess.run([python, "-c", WRITE_SI, str(folder / "aiida.xyz")], check=True, capture_output=True)
            janus = str(e.janus_paths(env_dir)["janus"])
            entry = e.timed([janus, *aiida_mlip_command("cpu", "float64")], cwd=folder)
            results = folder / "aiida-results.xyz"
            energy = re.search(r"mace_mp_energy=(\S+)", results.read_text()) if results.exists() else None
            entry["energy"] = float(energy.group(1)) if energy else None
            write({"experiment": "cli", "env": kind, "attempt": attempt, **entry})


def code_spec(w: Work, kind: str) -> dict[str, Any]:
    paths = e.janus_paths(w.env(kind))
    found = e.installed_versions(w.env(kind))
    versions = ", ".join(f"{k} {found[k]}" for k in ("janus_core", "mace_torch", "torch") if k in found)
    return {"janus": str(paths["janus"]), "python": str(paths["python"]), "versions": versions}


def aiida_spec(w: Work) -> dict[str, Any]:
    """The codes, checkpoints and jobs of the AiiDA experiment. Each checkpoint carries the sha256 s5_inside.py
    requires of it. The short jobs that time AiiDA run a code without the probe, so that their time from submission to
    the end is a plain job's."""

    def job(name: str, calc: str = "sp", structure: str = "Si-rattled", **extra: Any) -> dict[str, Any]:
        return {"name": name, "calc": calc, "code": "janus-0.7.6", "model": "medium", "structure": structure} | extra

    pinned = {"path": str(w.model(MEDIUM)), "sha256": e.WEIGHTS[MEDIUM]["sha256"], "pinned": True}
    models = {"medium": pinned, "medium-again": dict(pinned)}
    basic = [
        job("sp-cpu-float64"),
        job("opt-cpu-float64", calc="opt", structure="Si-stretched", inputs={"opt_cell_fully": True}),
        job("descriptors-cpu-float64", calc="descriptors"),
    ]
    failures = [
        job("opt-2-steps", calc="opt", structure="Si-stretched", inputs={"opt_cell_fully": True, "steps": 2}),
        job("sp-po", structure="Po"),
        job("sp-inherited-env", code="janus-0.7.6-inherited", structure="Si-seed-31"),
        job("sp-janus-newest", code="janus-newest"),
        job("sp-janus-typer", code="janus-typer"),
    ]
    if mac():
        basic.append(job("sp-mps-float32", model="medium-float32", device="mps", precision="float32"))
        failures.append(job("sp-mps-original", device="mps", precision="float32"))
        copy = w.model(MEDIUM, float32=True)
        models["medium-float32"] = {"path": str(copy), "sha256": e.recorded_sha256(copy), "pinned": False}
    caching = [
        job("sp-cpu-float64-again"),
        job("sp-cpu-float64-model-again", model="medium-again"),
        job("sp-po-again", structure="Po"),
        job("sp-inherited-env-again", code="janus-0.7.6-inherited", structure="Si-seed-31"),
    ]
    timing: dict[str, Any] = {"code": "janus-0.7.6-no-probe", "disable_cache": True}
    overhead = [job(f"sp-seed-{n}", structure=f"Si-seed-{n}", **timing) for n in range(11, 16)]
    overhead_fast = [job(f"sp-seed-{n}", structure=f"Si-seed-{n}", **timing) for n in range(21, 26)]
    return {
        "codes": {
            "janus-0.7.6": code_spec(w, "locked"),
            "janus-0.7.6-inherited": code_spec(w, "locked") | {"inherit": True},
            "janus-0.7.6-no-probe": code_spec(w, "locked") | {"probe": False},
            "janus-newest": code_spec(w, "newest"),
            "janus-typer": code_spec(w, "typer"),
        },
        "models": models,
        "steps": [
            {"group": "basic", "jobs": basic},
            {"group": "failures", "jobs": failures},
            {"group": "caching", "jobs": caching},
            {"group": "overhead-default", "jobs": overhead},
            {"poll_interval": 0.1},
            {"group": "overhead-poll-0.1s", "jobs": overhead_fast},
        ],
    }


def experiment_aiida(w: Work, out: Path, write: Writer) -> None:
    e.check_pinned(w.model(MEDIUM), MEDIUM)
    if mac():
        e.check_copy(w.model(MEDIUM, float32=True))
    run = e.new_run("aiida")
    write({"experiment": "aiida", "group": "profile", "run": str(run), "presto": e.setup_profile(run)})
    spec_file = run / "spec.json"
    spec_file.write_text(json.dumps(aiida_spec(w), indent=1))
    try:
        e.daemon_start(run)
        done = e.inside(run, "--spec", str(spec_file), "--out", str(out))
        if done.returncode:
            write({"experiment": "aiida", "group": "error", "error": done.stderr[-3000:]})
    finally:
        e.daemon_stop(run)
        write({"experiment": "aiida", "group": "leftovers", "processes": e.leftovers(run)})


EXPERIMENTS = ("env", "weights", "numerics", "cli", "aiida")


def arguments(argv: list[str] | None = None) -> argparse.Namespace:
    """The command line, with --out and --work made absolute: the experiments run subprocesses in other folders and
    pass these paths to them."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--only", default=",".join(EXPERIMENTS))
    parser.add_argument("--work", type=Path, help="the folder for environments and checkpoints (default: a new one)")
    parser.add_argument("--out", type=Path, default=e.ROOT / "results" / f"{time.strftime('%Y%m%d-%H%M%S')}.jsonl")
    args = parser.parse_args(argv)
    args.chosen = [x for x in args.only.split(",") if x]
    unknown = sorted(set(args.chosen) - set(EXPERIMENTS))
    if unknown:
        parser.error(f"unknown experiments: {unknown}")
    args.out = args.out.expanduser().resolve()
    args.work = args.work.expanduser().resolve() if args.work else None
    if args.out.exists() and args.out.stat().st_size:
        parser.error(f"{args.out} already has results; give a new --out")
    return args


def main() -> None:
    args = arguments()
    chosen = args.chosen
    args.out.parent.mkdir(parents=True, exist_ok=True)
    w = Work(args.work or e.new_run("work"))
    w.root.mkdir(parents=True, exist_ok=True)

    def write(entry: dict[str, Any]) -> None:
        e.record(args.out, entry)
        print(json.dumps(entry, default=str)[:300], flush=True)

    write(
        {
            "experiment": "system",
            "machine": platform.machine(),
            "system": platform.platform(),
            "python": platform.python_version(),
            "aiida_core": package_version("aiida-core"),
            "aiida_mlip": package_version("aiida-mlip"),
            "uv": subprocess.run(["uv", "--version"], capture_output=True, text=True).stdout.strip(),
            "work": str(w.root),
            "only": chosen,
        }
    )
    before = e.home_snapshots()
    for name in chosen:
        started = time.monotonic()
        try:
            if name == "env":
                experiment_env(w, write)
            elif name == "weights":
                experiment_weights(w, write)
            elif name == "numerics":
                experiment_numerics(w, args.out, write)
            elif name == "cli":
                experiment_cli(w, write)
            else:
                experiment_aiida(w, args.out, write)
        except Exception as error:
            write({"experiment": name, "error": f"{type(error).__name__}: {error}"[:2000]})
        write({"experiment": name, "finished_after": round(time.monotonic() - started, 1)})
    after = e.home_snapshots()
    write({"experiment": "isolation", **{k: before[k] == after[k] for k in before}})
    print(f"results: {args.out}", file=sys.stderr)


if __name__ == "__main__":
    main()
