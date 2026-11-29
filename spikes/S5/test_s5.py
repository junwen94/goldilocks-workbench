"""Offline tests of S5's harness: the summaries behind the result's tables on hand-written records, and the stamps and
log lines a job's figures come from, on hand-written text (AGENTS.md rule 10); the job outcomes and package sources
the AiiDA table shows, the error line taken from a traceback, the codes' prepend text, the janus environment's project
and its edits, the pinned checkpoints and the refusal of any checkpoint that is not the pinned or recorded file, the
command line aiida-mlip 0.3.0 builds, the AiiDA job list, and the driver's command line. No AiiDA profile, daemon,
torch, MACE or network."""

import hashlib
import io
import json
import platform
import subprocess
import sys
import urllib.request
import zipfile
from importlib.util import find_spec
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import s5_env as e
import s5_experiments as x
import s5_inside as i
import s5_report as r
from ase.units import GPa

HERE = Path(__file__).resolve().parent


def sp(setting: str, structure: str, energy: float, forces: list[list[float]], stress: list[float]) -> dict[str, Any]:
    return {
        "experiment": "numerics",
        "model": "m",
        "kind": "single_point",
        "setting": setting,
        "structure": structure,
        "fmax": None,
        "n_atoms": len(forces),
        "energy": energy,
        "forces": forces,
        "stress": stress,
    }


def relax(
    setting: str, structure: str, fmax: float, volume: float, energy: float, steps: int, converged: bool
) -> dict[str, Any]:
    return {
        "experiment": "numerics",
        "model": "m",
        "kind": "relax",
        "setting": setting,
        "structure": structure,
        "fmax": fmax,
        "n_atoms": 1,
        "volume_per_atom": volume,
        "energy_per_atom": energy,
        "steps": steps,
        "converged": converged,
        "seconds": 1.0,
    }


def failed(kind: str, setting: str, structure: str, fmax: float | None = None) -> dict[str, Any]:
    entry = {"experiment": "numerics", "model": "m", "kind": kind, "setting": setting, "structure": structure}
    return entry | {"fmax": fmax, "error": "ValueError: 84 is not in list"}


ZERO6 = [0.0] * 6


# Single points


def test_single_points_agree_and_report_largest_differences_in_their_units() -> None:
    records = [
        sp("cpu-float64", "Si", -10.0, [[0.0, 0.0, 0.0], [0.1, 0.0, 0.0]], ZERO6),
        sp("mps-float32", "Si", -10.000002, [[0.0, 0.0, 0.0], [0.1, 0.0, 0.000003]], [0.0, 0.0, 2e-6, 0, 0, 0]),
        sp("cpu-float64", "Cu", -4.0, [[0.0, 0.0, 0.0]], ZERO6),
        sp("mps-float32", "Cu", -4.000001, [[0.0, 0.000001, 0.0]], ZERO6),
    ]
    c = r.compare_single_points(records, "m", "cpu-float64", "mps-float32")
    assert c is not None
    assert c["compared"] == 2 and c["skipped"] == []
    assert c["energy_mev_atom"] == pytest.approx(0.001)  # Si: 2e-6 eV over 2 atoms; Cu: 1e-6 eV over 1 atom
    assert c["force_mev_a"] == pytest.approx(0.003)
    assert c["stress_gpa"] == pytest.approx(2e-6 / GPa)


def test_single_points_skip_structures_that_failed_or_ran_in_one_setting_only() -> None:
    records = [
        sp("cpu-float64", "Si", -10.0, [[0.0, 0.0, 0.0]], ZERO6),
        sp("cpu-float32", "Si", -10.0, [[0.0, 0.0, 0.0]], ZERO6),
        failed("single_point", "cpu-float64", "Po"),
        failed("single_point", "cpu-float32", "Po"),
        sp("cpu-float32", "Rn", -1.0, [[0.0, 0.0, 0.0]], ZERO6),  # only in the second setting
        sp("cpu-float64", "He", -1.0, [[0.0, 0.0, 0.0]], ZERO6),  # only in the first
    ]
    c = r.compare_single_points(records, "m", "cpu-float64", "cpu-float32")
    assert c is not None
    assert c["compared"] == 1
    assert c["skipped"] == ["He", "Po", "Rn"]


def test_single_points_without_one_setting_give_nothing_to_compare() -> None:
    records = [sp("cpu-float64", "Si", -10.0, [[0.0, 0.0, 0.0]], ZERO6)]  # Linux: no MPS
    assert r.compare_single_points(records, "m", "cpu-float64", "mps-float32") is None
    nothing_in_common = [failed("single_point", "cpu-float64", "Po"), failed("single_point", "mps-float32", "Po")]
    assert r.compare_single_points(nothing_in_common, "m", "cpu-float64", "mps-float32") == {
        "compared": 0,
        "skipped": ["Po"],
    }


# Relaxations


def test_relaxations_report_volume_energy_steps_and_the_worst_structure() -> None:
    records = [
        relax("cpu-float64", "Si", 0.1, 20.0, -5.0, 3, True),
        relax("mps-float32", "Si", 0.1, 20.002, -5.0000005, 3, True),
        relax("cpu-float64", "Fe", 0.1, 10.0, -8.0, 2, True),
        relax("mps-float32", "Fe", 0.1, 10.0, -8.000001, 4, True),
        relax("cpu-float64", "Si", 0.01, 20.5, -5.0, 9, True),  # another fmax: never compared with the 0.1 runs
    ]
    c = r.compare_relaxations(records, "m", "cpu-float64", "mps-float32", 0.1)
    assert c is not None
    assert c["compared"] == 2
    assert c["volume_percent"] == pytest.approx(0.01)
    assert c["volume_median"] == pytest.approx(0.005)  # Si 0.01 %, Fe 0
    assert [name for name, _ in c["worst_volumes"]] == ["Si", "Fe"]
    assert c["energy_mev_atom"] == pytest.approx(0.001)
    assert c["steps"] == 2
    assert c["converged_disagree"] == []


def test_relaxations_count_structures_that_converged_in_one_setting_only() -> None:
    records = [
        relax("cpu-float64", "H", 0.01, 17.0, -1.0, 1000, False),
        relax("cpu-float32", "H", 0.01, 17.1, -1.0, 400, True),
        relax("cpu-float64", "Si", 0.01, 20.0, -5.0, 4, True),
        relax("cpu-float32", "Si", 0.01, 20.0, -5.0, 4, True),
    ]
    c = r.compare_relaxations(records, "m", "cpu-float64", "cpu-float32", 0.01)
    assert c is not None
    assert c["converged_disagree"] == ["H"]
    assert c["steps"] == 600


def test_relax_counts_list_errors_and_count_converged_runs() -> None:
    records = [
        relax("cpu-float64", "Si", 0.1, 20.0, -5.0, 3, True),
        relax("cpu-float64", "H", 0.1, 17.0, -1.0, 1000, False),
        failed("relax", "cpu-float64", "Po", 0.1),
    ]
    c = r.relax_counts(records, "m", "cpu-float64", 0.1)
    assert c == {
        "ran": 2,
        "errors": ["Po"],
        "converged": 1,
        "not_converged": ["H"],
        "median_steps": 501.5,
        "median_seconds": 1.0,
    }


def test_speed_takes_the_median_of_each_size_and_setting() -> None:
    records = [
        {
            "experiment": "numerics",
            "model": "m",
            "kind": "speed",
            "setting": "cpu-float64",
            "n_atoms": 64,
            "seconds": [0.5, 0.2, 0.3],
        },
        {
            "experiment": "numerics",
            "model": "m",
            "kind": "speed",
            "setting": "mps-float32",
            "n_atoms": 64,
            "seconds": [1.0, 0.1, 0.1],
        },
    ]
    assert r.speed(records, "m") == {64: {"cpu-float64": 0.3, "mps-float32": 0.1}}


# AiiDA jobs


def job(name: str, **extra: Any) -> dict[str, Any]:
    return {"experiment": "aiida", "group": "overhead-default", "name": name, "exit_status": 0} | extra


def test_added_seconds_counts_only_jobs_that_ran_themselves() -> None:
    records = [
        job("a", seconds=5.0, own_seconds=3.0),
        job("b", seconds=6.0, own_seconds=3.5),
        job("c", seconds=7.0, own_seconds=4.0),
        job("failed", seconds=2.0, own_seconds=0.1, exit_status=305),
        job("cached", seconds=0.4, own_seconds=3.0, cached_from="uuid"),
        job("no stamps", seconds=8.0, own_seconds=None),
        job("other group", group="basic", seconds=9.0, own_seconds=1.0),
    ]
    a = r.added_seconds(records, "overhead-default")
    assert a == {"jobs": 3, "total": 6.0, "own": 3.5, "added": 2.5}
    assert r.added_seconds(records, "overhead-poll-0.1s") is None


def test_the_stamps_give_the_seconds_between_them_or_nothing() -> None:
    assert i.elapsed("1764369000.25\n", "1764369003.5\n") == 3.25
    assert i.elapsed(None, "1764369003.5\n") is None  # the job never reached its first stamp
    assert i.elapsed("1764369000.25\n", "") is None  # nor its last
    assert i.elapsed("Traceback (most recent call last):\n", "1764369003.5\n") is None


def test_the_stamps_bracket_the_probe_and_the_timing_code_runs_none() -> None:
    spec = {"python": "/w/.venv/bin/python", "versions": "janus_core 0.7.6"}
    lines = i.prepend_text(spec).splitlines()
    assert lines[1] == "unset PYTHONPATH"
    assert "s5-start.txt" in lines[2] and "s5-probe.txt" in lines[3] and len(lines) == 4
    timing = i.prepend_text(spec | {"probe": False}).splitlines()
    assert "s5-start.txt" in timing[-1] and not any("s5-probe.txt" in line for line in timing)
    assert "unset PYTHONPATH" not in i.prepend_text(spec | {"inherit": True})
    assert i.append_text(spec).endswith("> s5-end.txt")


JANUS_LOG = """- timestamp: 2026-11-28 22:29:06,538
  level: INFO
  message:
    - "Max force: {force}"
  trace: geom_opt
{warning}
- timestamp: 2026-11-28 22:29:06,541
  level: INFO
  message:
    - "Geometry optimization complete"
"""
NOT_CONVERGED = """- timestamp: 2026-11-28 22:29:06,539
  level: WARNING
  message:
    - "geomopt.py:355: UserWarning: Optimization has not converged after 2 steps. Current max force 0.15 > target 0.1"
"""


def test_the_log_gives_the_last_max_force_and_whether_it_converged() -> None:
    converged = JANUS_LOG.format(force="0.5", warning="") + JANUS_LOG.format(force="0.022945647625679716", warning="")
    assert i.log_facts(converged) == {"log_max_force": 0.022945647625679716, "log_not_converged": False}
    cut_short = JANUS_LOG.format(force="0.15432536793337714", warning=NOT_CONVERGED)
    assert i.log_facts(cut_short) == {"log_max_force": 0.15432536793337714, "log_not_converged": True}
    single_point = '- timestamp: 2026-11-28 22:29:06,538\n  message: \n    - "Final energy: -340.188"\n'
    assert i.log_facts(single_point) == {"log_max_force": None, "log_not_converged": False}


def test_job_outcome_shows_values_the_log_and_the_error_line() -> None:
    relaxed = job("opt", energy=-42.7, volume_per_atom=20.64, log_max_force=0.154, log_not_converged=True)
    assert r.job_outcome(relaxed) == "E = -42.700000 eV; V = 20.6400 Å³/atom; max force 0.154 eV/Å; log: not converged"
    assert r.job_outcome(job("descriptors", descriptor_keys=["mace_mp_descriptor"])) == "mace_mp_descriptor"
    broken = job("po", exit_status=305, stderr=["Traceback (most recent call last):", "ValueError: 84 is not in list"])
    assert r.job_outcome(broken) == "ValueError: 84 is not in list"
    assert r.job_outcome(job("silent", exit_status=305, stderr=[])) == "(no error line)"


def test_packages_from_tells_the_jobs_own_environment_from_another() -> None:
    own = {"prefix": "/w/janus-env/.venv", "typer": "/w/janus-env/.venv/lib/python3.12/site-packages/typer/__init__.py"}
    assert r.packages_from(job("a", probe=own)) == "its own"
    leaked = own | {"typer": "/repo/workbench/.venv/lib/python3.12/site-packages/typer/__init__.py"}
    assert r.packages_from(job("b", probe=leaked)) == "another: workbench"
    assert r.packages_from(job("c", probe={})) == "-"


def test_the_probe_is_parsed_from_its_labelled_lines() -> None:
    text = (
        "FutureWarning: pynvml\n  import pynvml\nprefix=/w/.venv\nnumpy=/w/numpy/__init__.py\ntyper=/t\nPYTHONPATH=\n"
    )
    assert i.probe(text) == {"prefix": "/w/.venv", "numpy": "/w/numpy/__init__.py", "typer": "/t", "PYTHONPATH": ""}
    for label in ("prefix", "numpy", "typer", "PYTHONPATH"):
        assert f"'{label}=' + " in i.PROBE


def test_notable_keeps_warnings_errors_and_convergence_lines() -> None:
    stderr = "loading\nUserWarning: Optimization has not converged after 2 steps\nok\nValueError: 84 is not in list\n"
    assert i.notable(stderr) == [
        "UserWarning: Optimization has not converged after 2 steps",
        "ValueError: 84 is not in list",
    ]
    assert i.notable(None) == []


def test_files_of_one_system_are_reported_together(tmp_path: Path) -> None:
    system = {"experiment": "system", "system": "Linux", "machine": "aarch64"}
    for name in ("online.jsonl", "offline.jsonl"):
        (tmp_path / name).write_text(json.dumps(system) + "\n" + json.dumps({"experiment": "x", "file": name}) + "\n")
    joined = r.by_system([tmp_path / "online.jsonl", tmp_path / "offline.jsonl"])
    assert list(joined) == ["Linux aarch64"]
    names, records = joined["Linux aarch64"]
    assert names == ["online.jsonl", "offline.jsonl"] and len(records) == 4


# Environments, weights, command lines


def test_last_error_takes_the_exception_line_from_a_rich_traceback() -> None:
    stderr = """│ ❱  81 │   Option(                                                                │
╰──────────────────────────────────────────────────────────────────────────────╯
TypeError: Cannot convert a MPS Tensor to float64 dtype as the MPS framework
doesn't support float64. Please use float32 instead.
"""
    assert e.last_error(stderr) == (
        "TypeError: Cannot convert a MPS Tensor to float64 dtype as the MPS framework "
        "doesn't support float64. Please use float32 instead."
    )
    assert e.last_error("some output\nlast words\n") == "last words"
    assert e.last_error("") == ""


def test_the_janus_project_pins_what_the_experiments_edit(tmp_path: Path) -> None:
    text = (e.JANUS_PROJECT / "pyproject.toml").read_text()
    assert x.TYPER_BOUND in text and '"janus-core[mace]==0.7.6"' in text
    e.copy_project(tmp_path / "locked")
    assert (tmp_path / "locked" / "uv.lock").exists()
    e.copy_project(tmp_path / "typer", edits={x.TYPER_BOUND: ""})
    assert "typer" not in (tmp_path / "typer" / "pyproject.toml").read_text().split("dependencies")[1].split("]")[0]
    assert not (tmp_path / "typer" / "uv.lock").exists()
    with pytest.raises(ValueError, match="is not in"):
        e.copy_project(tmp_path / "bad", edits={"no such line": ""})


def test_the_lock_resolves_the_versions_the_result_names() -> None:
    lock = (e.JANUS_PROJECT / "uv.lock").read_text()
    for name, version in (("janus-core", "0.7.6"), ("mace-torch", "0.3.12"), ("typer", "0.28.0"), ("numpy", "1.26.4")):
        assert f'name = "{name}"\nversion = "{version}"' in lock
    assert (
        'name = "torch"\nversion = "2.15.0+cpu"\nsource = { registry = "https://download.pytorch.org/whl/cpu" }' in lock
    )


def test_checkpoints_are_pinned_by_digest_and_size() -> None:
    for spec in e.WEIGHTS.values():
        assert spec["url"].startswith("https://github.com/ACEsuit/mace-mp/releases/download/")
        assert len(spec["sha256"]) == 64 and int(spec["sha256"], 16) >= 0
        assert spec["size"] > 0
    assert set(x.CHECKPOINTS) == set(e.WEIGHTS) and x.MEDIUM in e.WEIGHTS


GOOD = b"PK\x03\x04 a checkpoint"


def pin(monkeypatch: pytest.MonkeyPatch, name: str, content: bytes) -> None:
    spec = {
        "url": "https://example.invalid/x.model",
        "sha256": hashlib.sha256(content).hexdigest(),
        "size": len(content),
    }
    monkeypatch.setitem(e.WEIGHTS, name, spec)


class Download(io.BytesIO):
    def geturl(self) -> str:
        return "https://release-assets.example.invalid/x.model"


def test_a_download_is_kept_only_if_it_is_the_pinned_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    pin(monkeypatch, "fake", GOOD)
    served = [GOOD]
    monkeypatch.setattr(urllib.request, "urlopen", lambda url, timeout: Download(served[0]))
    kept = e.fetch_weights("fake", tmp_path)
    assert kept["kept"] and kept["digest_matches"] and kept["size_matches"] and kept["zip"]
    assert (tmp_path / "fake.model").read_bytes() == GOOD and not (tmp_path / "fake.model.part").exists()
    (tmp_path / "fake.model").unlink()
    served[0] = b"PK\x03\x04 another file"
    refused = e.fetch_weights("fake", tmp_path)
    assert not refused["kept"] and not refused["digest_matches"]
    assert list(tmp_path.iterdir()) == []


def test_a_checkpoint_is_refused_unless_it_is_the_pinned_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    pin(monkeypatch, "fake", GOOD)
    path = tmp_path / "fake.model"
    with pytest.raises(e.Refused, match="does not exist"):
        e.check_pinned(path, "fake")
    path.write_bytes(GOOD + b"!")
    with pytest.raises(e.Refused, match="bytes, not the"):
        e.check_pinned(path, "fake")
    path.write_bytes(GOOD.replace(b"a", b"b"))  # the same size
    with pytest.raises(e.Refused, match="not the one pinned"):
        e.check_pinned(path, "fake")
    path.write_bytes(GOOD)
    assert e.check_pinned(path, "fake") == hashlib.sha256(GOOD).hexdigest()


def test_a_copy_is_refused_unless_it_is_the_one_recorded(tmp_path: Path) -> None:
    copy = tmp_path / "fake-float32.model"
    copy.write_bytes(GOOD)
    with pytest.raises(e.Refused, match="does not exist"):
        e.check_copy(copy)  # no record of its digest
    e.digest_file(copy).write_text(hashlib.sha256(GOOD).hexdigest() + "\n")
    assert e.check_copy(copy) == hashlib.sha256(GOOD).hexdigest()
    copy.write_bytes(b"another file")
    with pytest.raises(e.Refused, match=r"not the .* recorded"):
        e.check_copy(copy)


def test_both_float32_copies_have_the_same_file_name(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """torch.save names an archive's folder after the file, so two copies under different names always differ."""
    pin(monkeypatch, "fake", GOOD)
    (tmp_path / "fake.model").write_bytes(GOOD)

    def save(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        target = Path(args[-1])
        with zipfile.ZipFile(target, "w") as archive:  # what torch.save writes, in miniature
            archive.writestr(f"{target.stem}/data.pkl", b"float32 weights")
        return subprocess.CompletedProcess(args, 0, stdout="{'after': ['torch.float32']}\n", stderr="")

    monkeypatch.setattr(subprocess, "run", save)
    copy = e.float32_copy(tmp_path / "env", "fake", tmp_path / "fake.model", tmp_path / "fake-float32.model")
    assert copy["ok"] and copy["identical"] and copy["archive_root"] == "fake-float32"
    assert e.check_copy(tmp_path / "fake-float32.model") == copy["sha256"][0]


def test_no_step_loads_a_checkpoint_that_is_not_the_pinned_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def never(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("started before the checkpoint was checked")

    monkeypatch.setattr(subprocess, "run", never)
    monkeypatch.setattr(e, "new_run", never)
    monkeypatch.setattr(platform, "system", lambda: "Darwin")
    w = x.Work(tmp_path)
    w.weights.mkdir()
    for name in x.CHECKPOINTS:
        w.model(name).write_bytes(b"not the pinned file")
    (w.env("locked") / ".venv" / "bin").mkdir(parents=True)
    (w.env("locked") / ".venv" / "bin" / "janus").touch()
    with pytest.raises(e.Refused):
        e.float32_copy(w.env("locked"), x.MEDIUM, w.model(x.MEDIUM), w.model(x.MEDIUM, float32=True))
    with pytest.raises(e.Refused):
        x.experiment_numerics(w, tmp_path / "out.jsonl", lambda entry: None)
    with pytest.raises(e.Refused):
        x.experiment_aiida(w, tmp_path / "out.jsonl", lambda entry: None)
    monkeypatch.setattr(e, "timed", never)
    with pytest.raises(e.Refused):
        x.experiment_cli(w, lambda entry: None)


def test_the_aiida_side_refuses_a_checkpoint_without_the_expected_digest() -> None:
    assert i.refusal("medium", "ab12", "ab12") is None
    assert "is not the expected" in str(i.refusal("medium", "ab12", "cd34"))
    assert "gives no sha256" in str(i.refusal("medium-float32", "ab12", None))


def test_the_command_line_is_the_one_aiida_mlip_builds() -> None:
    """Checked against aiida-mlip 0.3.0's own source, which puts the model's file name into --calc-kwargs."""
    spec = find_spec("aiida_mlip")
    assert spec is not None and spec.origin is not None
    base = (Path(spec.origin).parent / "calculations" / "base.py").read_text()
    assert 'cmd_line["calc-kwargs"] = {"default_dtype": precision}' in base
    assert 'cmd_line.setdefault("calc-kwargs", {})["model"] = model_path' in base
    assert 'model_path = "mlff.model"' in base
    command = x.aiida_mlip_command("cpu", "float64")
    assert command[0] == "singlepoint"
    assert command[command.index("--calc-kwargs") + 1] == "{'default_dtype': 'float64', 'model': 'mlff.model'}"
    assert command[command.index("--arch") + 1] == "mace_mp" and command[-2:] == ["--out", "aiida-results.xyz"]


def test_the_aiida_jobs_name_known_codes_and_models(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for system, has_mps in (("Darwin", True), ("Linux", False)):
        monkeypatch.setattr(platform, "system", lambda system=system: system)
        spec = x.aiida_spec(x.Work(tmp_path))
        jobs = [j for step in spec["steps"] if "jobs" in step for j in step["jobs"]]
        assert len({j["name"] for j in jobs}) == len(jobs)
        assert all(j["code"] in spec["codes"] and j["model"] in spec["models"] for j in jobs)
        assert any(j.get("device") == "mps" for j in jobs) is has_mps
        assert spec["codes"]["janus-0.7.6-inherited"]["inherit"] is True
        assert not spec["codes"]["janus-0.7.6"].get("inherit")
        assert spec["codes"]["janus-0.7.6-no-probe"]["probe"] is False
        overhead = [j for s in spec["steps"] if s.get("group", "").startswith("overhead") for j in s["jobs"]]
        assert len(overhead) == 10
        assert all(j.get("disable_cache") and j["code"] == "janus-0.7.6-no-probe" for j in overhead)
        assert spec["models"]["medium"]["sha256"] == e.WEIGHTS[x.MEDIUM]["sha256"]
        assert ("medium-float32" in spec["models"]) is has_mps


def test_the_driver_refuses_a_results_file_that_has_lines(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    out = tmp_path / "results.jsonl"
    out.write_text('{"experiment": "system"}\n')
    monkeypatch.setattr(sys, "argv", ["s5_experiments.py", "--only", "cli", "--work", str(tmp_path), "--out", str(out)])
    with pytest.raises(SystemExit):
        x.main()
    monkeypatch.setattr(sys, "argv", ["s5_experiments.py", "--only", "nonsense", "--out", str(tmp_path / "new.jsonl")])
    with pytest.raises(SystemExit):
        x.main()


def test_the_driver_makes_relative_paths_absolute(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The experiments pass --out and --work to subprocesses that run in other folders."""
    monkeypatch.chdir(tmp_path)
    args = x.arguments(["--only", "cli", "--work", "work", "--out", "results.jsonl"])
    assert args.out == tmp_path.resolve() / "results.jsonl" and args.work == tmp_path.resolve() / "work"
    assert args.chosen == ["cli"]
    assert x.arguments(["--out", "new.jsonl"]).work is None


def test_snapshots_hold_names_and_times_only(tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "secret").write_text("never read")
    entries = e.snapshot(tmp_path)
    assert any(entry.endswith("/a/secret") for entry in entries)
    assert not any("never read" in entry for entry in entries)
    assert e.snapshot(tmp_path / "missing") == []
