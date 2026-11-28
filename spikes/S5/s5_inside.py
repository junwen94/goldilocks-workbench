"""S5's AiiDA side (workbench plan, "S5 aiida-mlip with MACE"): aiida-mlip 0.3.0's CalcJobs on presto's localhost,
with a `janus` executable from a separate environment as the code.

Runs under a run's AIIDA_PATH (s5_env.inside), with goldilocks-agent's locked environment, which has aiida-mlip but no
torch or MACE. The driver passes a JSON spec: the codes (a label, the `janus` executable, that environment's Python
and its versions), the checkpoints (a path and, where one is pinned, its sha256) and groups of jobs. Jobs run one at a
time through the daemon, so each one's time from submission to the end is its own. Each code's prepend text names its
versions (one Code per code version, the plan's resolution of D39), clears PYTHONPATH unless the code is marked
"inherit", records which Python and packages the job would import, and writes a time stamp; its append text writes
another, so the job's own run time can be told apart from AiiDA's. aiida-core 2.9.4's daemon gives its workers a
PYTHONPATH made of the starting process's whole sys.path (aiida/engine/daemon/client.py, DaemonClient.get_env), and
the jobs they start on localhost inherit it, so a program from another environment imports goldilocks-agent's
packages first unless its job clears it. Outputs on localhost are read from the remote folder, as aiida-mlip 0.3.0's
parsers also do.
Usage: python s5_inside.py --spec SPEC.json --out FILE
"""

import argparse
import json
import os
import re
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

SEED = 5
RATTLE = 0.05  # Å; the same test perturbations as s5_numerics.py
STRETCH = 1.03
RESOURCES = {"num_machines": 1, "num_mpiprocs_per_machine": 1}
PROBE = (
    "import os, sys, numpy, torch, typer; print('prefix=' + sys.prefix); print('numpy=' + numpy.__file__); "
    "print('typer=' + typer.__file__); print('PYTHONPATH=' + os.environ.get('PYTHONPATH', ''))"
)
STAMP = "import time; print(time.time())"


def load() -> None:
    from aiida import load_profile

    load_profile()


def fresh_reads() -> None:
    """Ends the current read transaction, so reads see what the daemon committed (as S3 does)."""
    from aiida.manage import get_manager

    storage = get_manager().get_profile_storage()
    if hasattr(storage, "get_session"):
        storage.get_session().commit()


def write(out: Path, entry: dict[str, Any]) -> None:
    with out.open("a") as stream:
        stream.write(json.dumps({"experiment": "aiida", **entry}, default=str) + "\n")


def structure(name: str) -> Any:
    """The structures of s5_numerics.py, built the same way: "Si-rattled" (Si's 2x2x2 supercell, every atom moved by
    the seeded perturbation), "Si-stretched" (Si's cell stretched by 3 %), "Si-seed-<n>" (as Si-rattled with seed n,
    so that each is a new input), or any crystal of ASE's dcdft collection as it is."""
    from aiida.orm import StructureData
    from ase.collections import dcdft

    if name.startswith("Si-seed-") or name == "Si-rattled":
        atoms = dcdft["Si"] * (2, 2, 2)
        atoms.rattle(stdev=RATTLE, seed=int(name.rsplit("-", 1)[1]) if name.startswith("Si-seed-") else SEED)
    elif name == "Si-stretched":
        atoms = dcdft["Si"].copy()
        atoms.set_cell(atoms.cell * STRETCH, scale_atoms=True)
    else:
        atoms = dcdft[name].copy()
    return StructureData(ase=atoms)


def create_code(label: str, spec: dict[str, Any]) -> Any:
    from aiida.orm import InstalledCode, load_computer

    python = spec["python"]
    code = InstalledCode(
        computer=load_computer("localhost"),
        filepath_executable=spec["janus"],
        label=label,
        default_calc_job_plugin="mlip.sp",
        prepend_text="\n".join(
            [
                f"# {spec['versions']} (S5)",
                *([] if spec.get("inherit") else ["unset PYTHONPATH"]),
                f'"{python}" -c "{PROBE}" > s5-probe.txt 2>&1',
                f'"{python}" -c "{STAMP}" > s5-start.txt',
            ]
        ),
        append_text=f'"{python}" -c "{STAMP}" > s5-end.txt',
    )
    return code.store()


def create_models(models: dict[str, dict[str, Any]], out: Path) -> dict[str, Any]:
    from aiida.plugins import DataFactory

    model_data: Any = DataFactory("mlip.modeldata")
    nodes = {}
    for label, spec in models.items():
        node = model_data.from_local(spec["path"], architecture="mace_mp").store()
        nodes[label] = node
        write(
            out,
            {
                "group": "models",
                "model": label,
                "pk": node.pk,
                "model_hash": node.model_hash,
                "pinned": spec.get("sha256"),
                "matches_pin": node.model_hash == spec["sha256"] if spec.get("sha256") else None,
                "bytes": Path(spec["path"]).stat().st_size,
            },
        )
    return nodes


def builder_for(job: dict[str, Any], codes: dict[str, Any], models: dict[str, Any]) -> Any:
    from aiida.plugins import CalculationFactory

    calculation: Any = CalculationFactory(f"mlip.{job['calc']}")
    builder: Any = calculation.get_builder()
    builder.code = codes[job["code"]]
    builder.model = models[job["model"]]
    builder.struct = structure(job["structure"])
    builder.arch = node_of("mace_mp")
    builder.device = node_of(job.get("device", "cpu"))
    builder.precision = node_of(job.get("precision", "float64"))
    builder.metadata.options.resources = RESOURCES
    builder.metadata.options.max_wallclock_seconds = 1800
    builder.metadata.label = job["name"]
    if job.get("disable_cache"):
        builder.metadata.disable_cache = True
    for key, value in job.get("inputs", {}).items():
        builder[key] = node_of(value)
    return builder


def node_of(value: bool | int | float | str) -> Any:
    """The AiiDA node for a plain input value (aiida's node classes are untyped)."""
    from aiida.orm import Bool, Float, Int, Str

    node_type: Any = {bool: Bool, int: Int, float: Float, str: Str}[type(value)]
    return node_type(value)


def wait(pk: int, timeout: float) -> Any:
    from aiida.orm import load_node

    deadline = time.monotonic() + timeout
    while True:
        fresh_reads()
        node = load_node(pk)
        if node.is_terminated or time.monotonic() > deadline:
            return node
        time.sleep(0.25)


def remote_text(node: Any, name: str) -> str | None:
    try:
        path = Path(node.get_remote_workdir(), name)
    except Exception:
        return None
    return path.read_text(errors="replace") if path.exists() else None


def retrieved_text(node: Any, name: str) -> str | None:
    retrieved = node.outputs.retrieved if "retrieved" in node.outputs else None
    if retrieved is None or name not in retrieved.list_object_names():
        return None
    with retrieved.open(name) as stream:
        return str(stream.read())


def stamps(node: Any) -> float | None:
    start, end = remote_text(node, "s5-start.txt"), remote_text(node, "s5-end.txt")
    try:
        return round(float(end or "") - float(start or ""), 2)
    except ValueError:
        return None


def probe(text: str | None) -> dict[str, str]:
    """The probe's labelled lines (PROBE): which Python the job ran and where numpy and typer came from."""
    found = {}
    for line in (text or "").splitlines():
        key, sep, value = line.partition("=")
        if sep and key in ("prefix", "numpy", "typer", "PYTHONPATH"):
            found[key] = value
    return found


def notable(text: str | None, limit: int = 4) -> list[str]:
    """Lines of a job's standard error that warn, fail or say it did not converge."""
    lines = [line.strip() for line in (text or "").splitlines()]
    hits = [line for line in lines if re.search(r"Warning|Error|not converged|Traceback", line)]
    return [line[:300] for line in hits[-limit:]]


def summary(node: Any) -> dict[str, Any]:
    """What a job produced: its state and exit code, the values its outputs carry, and what its files say."""
    entry: dict[str, Any] = {
        "pk": node.pk,
        "process_state": node.process_state.value if node.process_state else None,
        "exit_status": node.exit_status,
        "exit_message": node.exit_message,
        "cached_from": node.base.caching.get_cache_source(),
        "outputs": sorted(node.outputs),
        "janus_seconds": stamps(node),
        "probe": probe(remote_text(node, "s5-probe.txt")),
        "stderr": notable(retrieved_text(node, "_scheduler-stderr.txt") or remote_text(node, "_scheduler-stderr.txt")),
    }
    model_copy = remote_text(node, "mlff.model") is not None
    if model_copy:
        entry["model_copy_bytes"] = Path(node.get_remote_workdir(), "mlff.model").stat().st_size
    if "results_dict" in node.outputs:
        results = node.outputs.results_dict.get_dict()
        info = results.get("info", {})
        entry["info_keys"] = sorted(info)
        entry["energy"] = info.get("mace_mp_energy", info.get("energy"))
        entry["descriptor_keys"] = sorted(k for k in [*info, *results] if "descriptor" in k)
    if "final_structure" in node.outputs:
        atoms = node.outputs.final_structure.get_ase()
        entry["volume_per_atom"] = atoms.get_volume() / len(atoms)
        entry["frames"] = node.outputs.traj_output.numsteps
    if "log_output" in node.outputs:
        log = node.outputs.log_output.get_content()
        forces = re.findall(r"Max force: ([0-9.eE+-]+)", log)
        entry["log_max_force"] = float(forces[-1]) if forces else None
        entry["log_not_converged"] = "has not converged" in log
    return entry


def run_jobs(group: str, jobs: list[dict[str, Any]], codes: dict[str, Any], models: dict[str, Any], out: Path) -> None:
    from aiida.engine import submit

    for job in jobs:
        started = time.monotonic()
        submitted: Any = submit(builder_for(job, codes, models))
        node = wait(submitted.pk, job.get("timeout", 900))
        entry = {"group": group, **{k: v for k, v in job.items() if k != "timeout"}}
        entry["seconds"] = round(time.monotonic() - started, 2)
        entry |= summary(node)
        write(out, entry)


def set_poll_interval(seconds: float, out: Path) -> None:
    from aiida.orm import load_computer

    computer = load_computer("localhost")
    before = computer.get_minimum_job_poll_interval()
    computer.set_minimum_job_poll_interval(seconds)
    write(out, {"group": "poll-interval", "before": before, "after": computer.get_minimum_job_poll_interval()})


def computer_facts(out: Path) -> None:
    from aiida.orm import User, load_computer

    computer = load_computer("localhost")
    user: Any = User.collection.get_default()
    auth = computer.get_authinfo(user)
    write(
        out,
        {
            "group": "computer",
            "transport": computer.transport_type,
            "scheduler": computer.scheduler_type,
            "minimum_job_poll_interval": computer.get_minimum_job_poll_interval(),
            "safe_interval": auth.get_auth_params().get("safe_interval"),
        },
    )


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if "AIIDA_PATH" not in os.environ:
        parser.error("run under a run's AIIDA_PATH (s5_env.inside)")
    spec = json.loads(args.spec.read_text())
    load()
    computer_facts(args.out)
    codes = {label: create_code(label, code) for label, code in spec["codes"].items()}
    models = create_models(spec["models"], args.out)
    for step in spec["steps"]:
        if "poll_interval" in step:
            set_poll_interval(step["poll_interval"], args.out)
        else:
            run_jobs(step["group"], step["jobs"], codes, models, args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
