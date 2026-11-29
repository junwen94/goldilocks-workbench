"""S7: read one VASP run's Born effective charges and dielectric tensor in every way the VASP route would.

For a folder holding `vasprun.xml` (and, if present, `OUTCAR`) this prints one JSON object that compares:

- vasprun.xml's `born_charges` array and `epsilon` varray, read here with ElementTree (the raw values);
- OUTCAR's final "BORN EFFECTIVE CHARGES" block and its last "MACROSCOPIC STATIC DIELECTRIC TENSOR (including local
  field effects in DFT)";
- OUTCAR's linear-response tables "DIRECTION 1" to "DIRECTION 3" (one per direction of the applied field), against
  each tensor's rows and against its columns, which shows which index is the field's;
- phonopy's own vasprun.xml reader (`phonopy.interface.vasp.VasprunxmlExpat`) and parsevasp's (`Xml`, which
  aiida-vasp's parser uses), if they can be imported;
- the charge-neutrality sum over all atoms.

Run it in an environment that has the readers, outside the workspace:

    uv run --no-project --python 3.12 --with phonopy==4.11.0 --with parsevasp==3.4.0 \
      python -I spikes/S6a-S9/desk_born.py FOLDER [FOLDER ...]

The parsing functions use the standard library only, so the tests run without phonopy or parsevasp.
"""

from __future__ import annotations

import importlib
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

Matrix = list[list[float]]

OUTCAR_BORN = "BORN EFFECTIVE CHARGES"
OUTCAR_EPSILON = "MACROSCOPIC STATIC DIELECTRIC TENSOR (including local field effects in DFT)"
DIRECTION = re.compile(r"POSITION\s+DIRECTION\s+([123])\s+BORN EFFECTIVE CHARGE")


def _floats(text: str) -> list[float]:
    return [float(x) for x in text.split()]


def vasprun_born(path: Path) -> list[Matrix]:
    """The `born_charges` array of vasprun.xml: one 3x3 per atom, rows as stored."""
    root = ET.parse(path).getroot()
    array = root.find(".//array[@name='born_charges']")
    if array is None:
        return []
    return [[_floats(v.text or "") for v in each.findall("v")] for each in array.findall("set")]


def vasprun_varray(path: Path, name: str) -> Matrix | None:
    """The last varray of that name in vasprun.xml (`epsilon`, `epsilon_ion`, `epsilon_scf`, ...)."""
    root = ET.parse(path).getroot()
    found = root.findall(f".//varray[@name='{name}']")
    if not found:
        return None
    return [_floats(v.text or "") for v in found[-1].findall("v")]


def vasprun_varray_names(path: Path) -> list[str]:
    root = ET.parse(path).getroot()
    return sorted({v.get("name", "") for v in root.iter("varray") if v.get("name", "").startswith("epsilon")})


def outcar_final_born(lines: list[str]) -> list[Matrix]:
    """OUTCAR's last "BORN EFFECTIVE CHARGES" block: "ion n" lines, each followed by rows "i a b c"."""
    starts = [i for i, line in enumerate(lines) if line.strip().startswith(OUTCAR_BORN)]
    if not starts:
        return []
    tensors: list[Matrix] = []
    for line in lines[starts[-1] + 2 :]:
        parts = line.split()
        if len(parts) == 2 and parts[0] == "ion":
            tensors.append([])
        elif len(parts) == 4 and tensors and parts[0] in {"1", "2", "3"}:
            tensors[-1].append([float(x) for x in parts[1:]])
        else:
            break
    return tensors


def outcar_epsilon(lines: list[str]) -> Matrix | None:
    starts = [i for i, line in enumerate(lines) if line.strip() == OUTCAR_EPSILON]
    if not starts:
        return None
    return [_floats(lines[starts[-1] + k]) for k in (2, 3, 4)]


def outcar_direction_rows(lines: list[str]) -> dict[int, list[list[float]]]:
    """For each field direction, the last table's three numbers per atom (after the position, before the bracket)."""
    tables: dict[int, list[list[float]]] = {}
    for i, line in enumerate(lines):
        match = DIRECTION.search(line)
        if not match:
            continue
        rows: list[list[float]] = []
        for row in lines[i + 2 :]:
            head = row.split("(")[0].split()
            if len(head) != 6:
                break
            rows.append([float(x) for x in head[3:6]])
        tables[int(match.group(1))] = rows
    return tables


def largest_difference(a: list[Matrix] | None, b: list[Matrix] | None) -> float | None:
    """Largest difference between two lists of tensors; None if either is missing or empty, or their lengths differ.

    parsevasp's `get_born()` and `get_epsilon()` return None for a run without them."""
    if not a or not b or len(a) != len(b):
        return None
    return max(
        abs(x - y)
        for ma, mb in zip(a, b, strict=True)
        for ra, rb in zip(ma, mb, strict=True)
        for x, y in zip(ra, rb, strict=True)
    )


def transposed(tensors: list[Matrix]) -> list[Matrix]:
    return [[list(col) for col in zip(*m, strict=True)] for m in tensors]


def direction_match(born: list[Matrix], tables: dict[int, list[list[float]]]) -> dict[str, float | None]:
    """Largest difference between each DIRECTION table and the tensors' rows (index 1), or their columns (index 2)."""
    if sorted(tables) != [1, 2, 3] or any(len(rows) != len(born) for rows in tables.values()):
        return {"rows": None, "columns": None}
    rows = max(abs(tables[d][a][k] - born[a][d - 1][k]) for d in (1, 2, 3) for a in range(len(born)) for k in range(3))
    cols = max(abs(tables[d][a][k] - born[a][k][d - 1]) for d in (1, 2, 3) for a in range(len(born)) for k in range(3))
    return {"rows": rows, "columns": cols}


def neutrality(born: list[Matrix]) -> float | None:
    """Largest element of the sum of all atoms' tensors (zero for a neutral cell, by the acoustic sum rule)."""
    if not born:
        return None
    return max(abs(sum(m[i][j] for m in born)) for i in range(3) for j in range(3))


def _as_lists(value: Any) -> Any:
    return value.tolist() if hasattr(value, "tolist") else value


def other_readers(path: Path) -> dict[str, Any]:
    """Born charges and epsilon as phonopy's and parsevasp's readers return them, where they can be imported."""
    out: dict[str, Any] = {}
    try:
        phonopy = importlib.import_module("phonopy")
        vasp = importlib.import_module("phonopy.interface.vasp")
        with path.open("rb") as handle:
            reader = vasp.VasprunxmlExpat(handle)
            reader.parse()
        out["phonopy"] = {
            "version": phonopy.__version__,
            "born": _as_lists(reader.born),
            "epsilon": _as_lists(reader.epsilon),
        }
    except Exception as exc:
        out["phonopy"] = {"error": f"{type(exc).__name__}: {exc}"}
    try:
        meta = importlib.import_module("importlib.metadata")
        parsevasp = importlib.import_module("parsevasp.vasprun")
        # As aiida-vasp 5.1.0 calls it (parsers/content_parsers/vasprun.py:163), on a file opened in binary mode.
        with path.open("rb") as handle:
            reader = parsevasp.Xml(file_handler=handle, k_before_band=True)
        out["parsevasp"] = {
            "version": meta.version("parsevasp"),
            "born": _as_lists(reader.get_born()),
            "epsilon": _as_lists(reader.get_epsilon()),
        }
    except Exception as exc:
        out["parsevasp"] = {"error": f"{type(exc).__name__}: {exc}"}
    return out


def compare(folder: Path) -> dict[str, Any]:
    vasprun = folder / "vasprun.xml"
    born = vasprun_born(vasprun)
    epsilon = vasprun_varray(vasprun, "epsilon")
    result: dict[str, Any] = {
        "folder": folder.name,
        "atoms": len(born),
        "epsilon_varrays": vasprun_varray_names(vasprun),
        "epsilon": epsilon,
        "epsilon_ion": vasprun_varray(vasprun, "epsilon_ion"),
        "neutrality": neutrality(born),
    }
    outcar = folder / "OUTCAR"
    if outcar.exists():
        lines = outcar.read_text(errors="replace").splitlines()
        final = outcar_final_born(lines)
        result["outcar"] = {
            "atoms": len(final),
            "vs_vasprun": largest_difference(born, final),
            "vs_vasprun_transposed": largest_difference(transposed(born), final),
            "direction_tables_vs": direction_match(born, outcar_direction_rows(lines)),
            "epsilon": outcar_epsilon(lines),
        }
    for name, read in other_readers(vasprun).items():
        if "error" in read:
            result[name] = read
            continue
        theirs = read["epsilon"]
        result[name] = {
            "version": read["version"],
            "born_vs_vasprun": largest_difference(born, read["born"]),
            "epsilon_vs_vasprun": largest_difference([epsilon], [theirs]) if epsilon and theirs else None,
        }
    return result


def main(argv: list[str] | None = None) -> int:
    folders = [Path(a) for a in (argv if argv is not None else sys.argv[1:])]
    if not folders:
        print(__doc__)
        return 2
    for folder in folders:
        print(json.dumps(compare(folder)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
