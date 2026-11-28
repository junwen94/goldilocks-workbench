"""S5's numbers (workbench plan, "S5 aiida-mlip with MACE"): one MACE checkpoint on CPU in float64 and float32 and,
where the Mac has it, on MPS in float32, over the 71 elemental crystals of ASE's `dcdft` collection.

Runs in the separate janus environment's own Python, because it imports torch, mace and janus-core; the driver
(s5_experiments.py) starts it there. It uses janus-core's own classes, which its `janus` command runs, with one
calculator per setting so that the model loads once:
- a single point on each crystal's 2x2x2 supercell, with every atom moved at random (seeded), so that the forces are
  not zero by symmetry: energy, forces and stress;
- a relaxation of each crystal's cell and positions, from the cell stretched by 3 % in every direction, with
  janus-core's GeomOpt defaults (FrechetCellFilter, LBFGS, 1000 steps) at its default fmax of 0.1 eV/Å and at
  0.01 eV/Å: volume, energy, steps, and whether it converged. The crystals as ASE gives them already meet 0.1 eV/Å, so
  without the stretch no relaxation moves; the tighter fmax separates float32 rounding from where the optimiser stops;
- single points on Si supercells of 64 to 1,000 atoms, three times each, to see where MPS is faster than the CPU.
The perturbations and the tighter fmax are test inputs of this spike, not values any tool of the product uses.
MPS cannot hold float64, and MACE-MP-0's checkpoints store float64 tensors, so the MPS setting loads a float32 copy
(s5_env.float32_copy); one attempt with the original checkpoint is recorded, and a CPU float32 comparison checks that
the copy changes nothing
else.
Usage: <janus env>/bin/python s5_numerics.py --model M --model32 M32 --label NAME --out FILE [--only Si,Cu]
"""

import argparse
import json
import platform
import tempfile
import time
import warnings
from pathlib import Path
from typing import Any

import numpy as np
import torch  # type: ignore[import-not-found,unused-ignore]
from ase.collections import dcdft
from janus_core.calculations.geom_opt import GeomOpt  # type: ignore[import-untyped]
from janus_core.helpers.mlip_calculators import choose_calculator  # type: ignore[import-untyped]

SEED = 5
RATTLE = 0.05  # Å; the spike's perturbations and tighter fmax (module docstring)
SUPERCELL = (2, 2, 2)
STRETCH = 1.03
FMAX = (0.1, 0.01)
SPEED_SIZES = (2, 3, 4, 5)  # Si supercells of 8 n^3 atoms
ARCH = "mace_mp"


def settings() -> list[tuple[str, str]]:
    found = [("cpu", "float64"), ("cpu", "float32")]
    if torch.backends.mps.is_available():
        found.append(("mps", "float32"))
    return found


def calculator(model: Path, device: str, dtype: str) -> Any:
    return choose_calculator(arch=ARCH, device=device, model_path=str(model), default_dtype=dtype)


def rattled(name: str) -> Any:
    atoms: Any = dcdft[name] * SUPERCELL
    atoms.rattle(stdev=RATTLE, seed=SEED)
    return atoms


def single_point(name: str, calc: Any) -> dict[str, Any]:
    atoms = rattled(name)
    calc.reset()
    atoms.calc = calc
    started = time.perf_counter()
    energy = float(atoms.get_potential_energy())
    forces = atoms.get_forces()
    stress = atoms.get_stress()
    return {
        "n_atoms": len(atoms),
        "seconds": round(time.perf_counter() - started, 4),
        "energy": energy,
        "forces": forces.tolist(),
        "stress": stress.tolist(),
    }


def stretched(name: str) -> Any:
    atoms: Any = dcdft[name].copy()
    atoms.set_cell(atoms.cell * STRETCH, scale_atoms=True)
    return atoms


def relax(name: str, calc: Any, fmax: float) -> dict[str, Any]:
    atoms = stretched(name)
    calc.reset()
    atoms.calc = calc
    volume0 = atoms.get_volume() / len(atoms)
    with tempfile.TemporaryDirectory() as folder, warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        opt = GeomOpt(struct=atoms, attach_logger=False, track_carbon=False, file_prefix=Path(folder) / name, fmax=fmax)
        started = time.perf_counter()
        opt.run()
        seconds = time.perf_counter() - started
    not_converged = [str(w.message) for w in caught if "has not converged" in str(w.message)]
    max_force = float(np.linalg.norm(opt.filtered_struct.get_forces(), axis=1).max())
    return {
        "n_atoms": len(atoms),
        "seconds": round(seconds, 3),
        "volume0_per_atom": volume0,
        "volume_per_atom": atoms.get_volume() / len(atoms),
        "energy_per_atom": float(atoms.get_potential_energy()) / len(atoms),
        "steps": int(opt.dyn.nsteps),
        "max_force": max_force,
        "converged": not not_converged,
    }


def run(model: Path, model32: Path, label: str, out: Path, names: list[str]) -> None:
    def write(entry: dict[str, Any]) -> None:
        with out.open("a") as stream:
            stream.write(json.dumps({"experiment": "numerics", "model": label, **entry}) + "\n")

    write(
        {
            "kind": "system",
            "machine": platform.machine(),
            "system": platform.system(),
            "torch": torch.__version__,
            "threads": torch.get_num_threads(),
            "mps": torch.backends.mps.is_available(),
            "settings": [f"{d}-{p}" for d, p in settings()],
            "structures": len(names),
        }
    )
    if torch.backends.mps.is_available():
        try:
            calculator(model, "mps", "float32")
            write({"kind": "mps-original", "loads": True})
        except Exception as error:
            write({"kind": "mps-original", "loads": False, "error": f"{type(error).__name__}: {error}"[:300]})
    # The float32 copy against the original, both on CPU in float32: the copy should change nothing.
    original, copy = (
        single_point("Si", calculator(model, "cpu", "float32")),
        single_point("Si", calculator(model32, "cpu", "float32")),
    )
    write(
        {
            "kind": "copy-check",
            "energy_difference": abs(original["energy"] - copy["energy"]),
            "max_force_difference": float(np.abs(np.array(original["forces"]) - np.array(copy["forces"])).max()),
        }
    )
    for device, dtype in settings():
        setting = f"{device}-{dtype}"
        started = time.perf_counter()
        calc = calculator(model32 if device == "mps" else model, device, dtype)
        write({"kind": "load", "setting": setting, "seconds": round(time.perf_counter() - started, 3)})
        single_point("Si", calc)  # warm-up, not recorded
        for name in names:
            jobs: list[tuple[str, float | None]] = [("single_point", None), *(("relax", f) for f in FMAX)]
            for kind, fmax in jobs:
                entry = {"kind": kind, "setting": setting, "structure": name, "fmax": fmax}
                try:
                    entry |= single_point(name, calc) if fmax is None else relax(name, calc, fmax)
                except Exception as error:
                    entry["error"] = f"{type(error).__name__}: {error}"[:300]
                write(entry)
        for n in SPEED_SIZES:
            atoms: Any = dcdft["Si"] * (n, n, n)
            atoms.rattle(stdev=RATTLE, seed=SEED)
            atoms.calc = calc
            seconds = []
            for _ in range(3):
                calc.reset()
                started = time.perf_counter()
                atoms.get_forces()
                seconds.append(time.perf_counter() - started)
            write(
                {"kind": "speed", "setting": setting, "n_atoms": len(atoms), "seconds": [round(t, 4) for t in seconds]}
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--model32", type=Path, required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--only", default="")
    args = parser.parse_args()
    names = [n for n in args.only.split(",") if n] or list(dcdft.names)
    run(args.model, args.model32, args.label, args.out, names)


if __name__ == "__main__":
    main()
