"""The tables of S5's result (workbench plan, "S5 aiida-mlip with MACE") from the drivers' JSON lines.

Usage: uv run python spikes/S5/s5_report.py FILE [FILE ...]
Each file is one run of s5_experiments.py; files whose first record names the same system are reported together (the
Linux container's two phases). The comparisons between settings use only the structures that ran in both, and count
the ones that did not.
"""

import json
import statistics
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from ase.units import GPa  # eV/Å^3 per GPa

Record = dict[str, Any]
PAIRS = (("cpu-float64", "cpu-float32"), ("cpu-float64", "mps-float32"), ("cpu-float32", "mps-float32"))


def load(path: Path) -> list[Record]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def system_name(records: list[Record]) -> str:
    first = next((r for r in records if r.get("experiment") == "system"), {})
    return f"{first.get('system', '?')} {first.get('machine', '?')}"


def gb(n: int | None) -> str:
    return "-" if n is None else f"{n / 1e9:.2f} GB"


def table(header: list[str], rows: Iterable[list[Any]]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return "\n".join(lines)


def by(records: list[Record], **match: Any) -> list[Record]:
    return [r for r in records if all(r.get(k) == v for k, v in match.items())]


# Numerics


def numerics(
    records: list[Record], model: str, kind: str, setting: str, fmax: float | None = None
) -> dict[str, Record]:
    found = by(records, experiment="numerics", model=model, kind=kind, setting=setting)
    return {r["structure"]: r for r in found if kind != "relax" or r.get("fmax") == fmax}


def compare_single_points(records: list[Record], model: str, a: str, b: str) -> Record | None:
    """Largest differences between two settings' single points: energy per atom (meV), force component (meV/Å) and
    stress component (GPa), over the structures both computed; the others are counted as skipped."""
    left, right = numerics(records, model, "single_point", a), numerics(records, model, "single_point", b)
    if not left or not right:
        return None
    both = [s for s in left if s in right and "error" not in left[s] and "error" not in right[s]]
    skipped = sorted((set(left) | set(right)) - set(both))
    if not both:
        return {"compared": 0, "skipped": skipped}
    energy = force = stress = 0.0
    for s in both:
        x, y = left[s], right[s]
        energy = max(energy, abs(x["energy"] - y["energy"]) / x["n_atoms"] * 1000)
        force = max(
            force,
            max(
                abs(p - q) for fx, fy in zip(x["forces"], y["forces"], strict=True) for p, q in zip(fx, fy, strict=True)
            )
            * 1000,
        )
        stress = max(stress, max(abs(p - q) for p, q in zip(x["stress"], y["stress"], strict=True)) / GPa)
    return {
        "compared": len(both),
        "skipped": skipped,
        "energy_mev_atom": energy,
        "force_mev_a": force,
        "stress_gpa": stress,
    }


def compare_relaxations(records: list[Record], model: str, a: str, b: str, fmax: float) -> Record | None:
    """Differences between two settings' relaxations at one fmax: volume (per cent of the first setting's), its
    median and the three largest with their structures; the largest energy per atom (meV) and step difference; and the
    structures that converged in one setting and not the other."""
    left, right = numerics(records, model, "relax", a, fmax), numerics(records, model, "relax", b, fmax)
    if not left or not right:
        return None
    both = [s for s in left if s in right and "error" not in left[s] and "error" not in right[s]]
    skipped = sorted((set(left) | set(right)) - set(both))
    if not both:
        return {"compared": 0, "skipped": skipped}
    volumes = {
        s: abs(left[s]["volume_per_atom"] - right[s]["volume_per_atom"]) / left[s]["volume_per_atom"] * 100
        for s in both
    }
    ranked = sorted(volumes, key=lambda s: (-volumes[s], s))
    return {
        "compared": len(both),
        "skipped": skipped,
        "volume_percent": volumes[ranked[0]],
        "volume_median": statistics.median(volumes.values()),
        "worst_volumes": [(s, volumes[s]) for s in ranked[:3]],
        "energy_mev_atom": max(abs(left[s]["energy_per_atom"] - right[s]["energy_per_atom"]) * 1000 for s in both),
        "steps": max(abs(left[s]["steps"] - right[s]["steps"]) for s in both),
        "converged_disagree": sorted(s for s in both if left[s]["converged"] != right[s]["converged"]),
    }


def relax_counts(records: list[Record], model: str, setting: str, fmax: float) -> Record:
    found = numerics(records, model, "relax", setting, fmax)
    ran = [r for r in found.values() if "error" not in r]
    return {
        "ran": len(ran),
        "errors": sorted(s for s, r in found.items() if "error" in r),
        "converged": sum(r["converged"] for r in ran),
        "not_converged": sorted(s for s, r in found.items() if "error" not in r and not r["converged"]),
        "median_steps": statistics.median(r["steps"] for r in ran) if ran else None,
        "median_seconds": statistics.median(r["seconds"] for r in ran) if ran else None,
    }


def speed(records: list[Record], model: str) -> dict[int, dict[str, float]]:
    """Median seconds of a single point, by supercell size and setting."""
    found: dict[int, dict[str, float]] = {}
    for r in by(records, experiment="numerics", model=model, kind="speed"):
        found.setdefault(r["n_atoms"], {})[r["setting"]] = statistics.median(r["seconds"])
    return dict(sorted(found.items()))


# AiiDA


def aiida_jobs(records: list[Record]) -> list[Record]:
    return [r for r in records if r.get("experiment") == "aiida" and "name" in r]


def added_seconds(records: list[Record], group: str) -> Record | None:
    """For one group of short jobs that finished and were not taken from the cache: the median time from submission to
    the end, the median time the job's own commands took (between its two stamps, which bracket all of them), and the
    median difference, which AiiDA adds (with the driver's polling, at most s5_inside.POLL)."""
    jobs = [
        j
        for j in aiida_jobs(records)
        if j["group"] == group and j.get("exit_status") == 0 and j.get("own_seconds") and not j.get("cached_from")
    ]
    if not jobs:
        return None
    return {
        "jobs": len(jobs),
        "total": statistics.median(j["seconds"] for j in jobs),
        "own": statistics.median(j["own_seconds"] for j in jobs),
        "added": statistics.median(j["seconds"] - j["own_seconds"] for j in jobs),
    }


def packages_from(job: Record) -> str:
    """Whether the job imported typer from its own environment (the probe's prefix) or from another one."""
    probe = job.get("probe") or {}
    prefix, typer = str(probe.get("prefix") or ""), str(probe.get("typer") or "")
    if not prefix or not typer:
        return "-"
    if typer.startswith(prefix):
        return "its own"
    return "another: " + typer.split("/lib/python")[0].rsplit("/", 2)[-2]


def job_outcome(job: Record) -> str:
    if job.get("exit_status") == 0:
        values = []
        if job.get("energy") is not None:
            values.append(f"E = {job['energy']:.6f} eV")
        if job.get("volume_per_atom") is not None:
            values.append(f"V = {job['volume_per_atom']:.4f} Å³/atom")
        if job.get("log_max_force") is not None:
            values.append(f"max force {job['log_max_force']:.3f} eV/Å")
        if job.get("log_not_converged"):
            values.append("log: not converged")
        if job.get("descriptor_keys"):
            values.append(", ".join(job["descriptor_keys"]))
        return "; ".join(values)
    return str((job.get("stderr") or ["(no error line)"])[-1])[:120]


def by_system(paths: list[Path]) -> dict[str, tuple[list[str], list[Record]]]:
    """The files' records, joined per system (system_name of each file's first record), in the order given."""
    systems: dict[str, tuple[list[str], list[Record]]] = {}
    for path in paths:
        records = load(path)
        names, joined = systems.setdefault(system_name(records), ([], []))
        names.append(path.name)
        joined.extend(records)
    return systems


def report(paths: list[Path]) -> str:
    out = []
    for system, (names, records) in by_system(paths).items():
        out.append(f"## {system} ({', '.join(names)})\n")
        out.append(section_env(records))
        out.append(section_weights(records))
        out.append(section_numerics(records))
        out.append(section_cli(records))
        out.append(section_aiida(records))
        isolation = by(records, experiment="isolation")
        out.append(f"Isolation: {isolation[0] if isolation else 'not recorded'}\n")
    return "\n".join(out)


def section_env(records: list[Record]) -> str:
    rows = []
    for r in by(records, experiment="env"):
        if "install" in r:
            start = r.get("start") or {}
            started = "-" if not start else ("starts" if start.get("returncode") == 0 else start.get("error"))
            rows.append(
                [
                    r["install"],
                    r.get("ok"),
                    r.get("seconds"),
                    gb(r.get("venv_bytes")),
                    gb(r.get("cache_bytes")),
                    gb(r.get("python_bytes")),
                    r.get("packages", {}).get("janus_core"),
                    r.get("packages", {}).get("typer"),
                    started,
                ]
            )
    imports = [f"{r['imports']} {r['seconds']} s" for r in by(records, experiment="env") if "imports" in r]
    if not rows:
        return ""
    return (
        "### Environment\n\n"
        + table(["install", "ok", "s", "venv", "uv cache", "Python", "janus-core", "typer", "janus starts"], rows)
        + f"\n\nImports a single point needs: {', '.join(imports)}\n"
    )


def section_weights(records: list[Record]) -> str:
    rows = []
    for r in by(records, experiment="weights"):
        if "name" in r:
            copy = r.get("float32") or {}
            rows.append(
                [
                    r["name"],
                    r["bytes"],
                    r["seconds"],
                    r["digest_matches"],
                    r["size_matches"],
                    r["served_from"],
                    copy.get("bytes"),
                    copy.get("identical"),
                ]
            )
    if not rows:
        return ""
    return (
        "### Weights\n\n"
        + table(
            [
                "checkpoint",
                "bytes",
                "s",
                "sha256 matches",
                "size matches",
                "served from",
                "float32 copy bytes",
                "two copies identical",
            ],
            rows,
        )
        + "\n"
    )


def section_numerics(records: list[Record]) -> str:
    models = sorted({r["model"] for r in by(records, experiment="numerics") if "model" in r and r.get("kind") != "run"})
    out = []
    for model in models:
        out.append(f"### Numerics, {model}\n")
        for r in by(records, experiment="numerics", model=model):
            if r.get("kind") in ("mps-original", "copy-check"):
                out.append(
                    f"- {r['kind']}: { ({k: v for k, v in r.items() if k not in ('experiment', 'model', 'kind')}) }"
                )
        rows = []
        for a, b in PAIRS:
            c = compare_single_points(records, model, a, b)
            if c and c["compared"]:
                rows.append(
                    [
                        f"{a} / {b}",
                        c["compared"],
                        f"{c['energy_mev_atom']:.2e}",
                        f"{c['force_mev_a']:.2e}",
                        f"{c['stress_gpa']:.2e}",
                        ", ".join(c["skipped"]) or "-",
                    ]
                )
        if rows:
            out.append(
                "\nSingle points, largest difference:\n\n"
                + table(
                    ["settings", "structures", "energy (meV/atom)", "force (meV/Å)", "stress (GPa)", "not compared"],
                    rows,
                )
            )
        rows = []
        for fmax in (0.1, 0.01):
            for a, b in PAIRS:
                c = compare_relaxations(records, model, a, b, fmax)
                if c and c["compared"]:
                    rows.append(
                        [
                            fmax,
                            f"{a} / {b}",
                            c["compared"],
                            f"{c['volume_median']:.1e}",
                            ", ".join(f"{name} {v:.2g}" for name, v in c["worst_volumes"]),
                            f"{c['energy_mev_atom']:.2e}",
                            c["steps"],
                            ", ".join(c["converged_disagree"]) or "-",
                        ]
                    )
        if rows:
            out.append(
                "\nRelaxations, differences:\n\n"
                + table(
                    [
                        "fmax (eV/Å)",
                        "settings",
                        "structures",
                        "volume (%), median",
                        "volume (%), largest three",
                        "energy (meV/atom)",
                        "steps",
                        "converged in one only",
                    ],
                    rows,
                )
            )
        rows = []
        settings = sorted({r["setting"] for r in by(records, experiment="numerics", model=model, kind="relax")})
        for fmax in (0.1, 0.01):
            for setting in settings:
                c = relax_counts(records, model, setting, fmax)
                rows.append(
                    [
                        fmax,
                        setting,
                        c["ran"],
                        c["converged"],
                        c["median_steps"],
                        c["median_seconds"],
                        ", ".join(c["not_converged"]) or "-",
                        ", ".join(c["errors"]) or "-",
                    ]
                )
        if rows:
            out.append(
                "\nRelaxations per setting:\n\n"
                + table(
                    [
                        "fmax (eV/Å)",
                        "setting",
                        "ran",
                        "converged",
                        "median steps",
                        "median s",
                        "not converged",
                        "errors",
                    ],
                    rows,
                )
            )
        sizes = speed(records, model)
        if sizes:
            columns = sorted({s for row in sizes.values() for s in row})
            out.append(
                "\nSingle point on Si supercells, median s:\n\n"
                + table(
                    ["atoms", *columns],
                    ([n, *(f"{row.get(c, float('nan')):.3f}" for c in columns)] for n, row in sizes.items()),
                )
            )
        out.append("")
    return "\n".join(out)


def section_cli(records: list[Record]) -> str:
    rows = [
        [r["env"], r.get("attempt"), r.get("returncode"), r.get("seconds"), r.get("energy"), r.get("error") or "-"]
        for r in by(records, experiment="cli")
        if "attempt" in r
    ]
    if not rows:
        return ""
    return (
        "### janus run directly\n\n"
        + table(["environment", "attempt", "exit", "s", "energy (eV)", "error"], rows)
        + "\n"
    )


def section_aiida(records: list[Record]) -> str:
    jobs = aiida_jobs(records)
    if not jobs:
        return ""
    out = ["### aiida-mlip through the daemon\n"]
    for r in by(records, experiment="aiida", group="models"):
        against = "its pin" if r["pinned"] else "the digest recorded when it was made"
        out.append(f"- model {r['model']}: sha256 matches {against}: {r['matches']}, {r['bytes']} bytes")
    for r in by(records, experiment="aiida", group="computer"):
        out.append(
            f"- localhost: poll interval {r['minimum_job_poll_interval']} s, safe interval {r['safe_interval']} s"
        )
    rows = [
        [
            j["group"],
            j["name"],
            j.get("process_state"),
            j.get("exit_status"),
            "yes" if j.get("cached_from") else "no",
            j.get("seconds"),
            "-" if j.get("cached_from") else j.get("own_seconds"),
            packages_from(j),
            job_outcome(j),
        ]
        for j in jobs
    ]
    out.append(
        "\n" + table(["group", "job", "state", "exit", "cached", "s", "job's own s", "packages from", "outcome"], rows)
    )
    for group in sorted({j["group"] for j in jobs if j["group"].startswith("overhead")}):
        a = added_seconds(records, group)
        if a:
            own, added = f"{a['own']:.2f} s of their own", f"{a['added']:.2f} s added"
            out.append(f"\n{group}: {a['jobs']} jobs, median {a['total']:.2f} s in all, {own}, {added}")
    return "\n".join(out) + "\n"


def main() -> None:
    print(report([Path(p) for p in sys.argv[1:]]))


if __name__ == "__main__":
    main()
