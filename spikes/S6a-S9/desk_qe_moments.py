"""S6a: per-site magnetic moments of a pw.x run, as aiida-quantumespresso reads them and as the XML holds them.

For a folder holding pw.x's stdout (`aiida.out`) and, if present, its XML (`data-file-schema.xml`), this prints one
JSON object with:

- the site moments that aiida-quantumespresso's stdout parser (`parse_raw.pw.parse_stdout`) puts in its trajectory
  (`atomic_magnetic_moments`, one row per converged SCF), and the unit label it sets beside them;
- which magnetisation keys its XML parser (`parse_xml.parse.parse_xml`) returns;
- the XML's `Scalar_Site_Magnetic_Moments`, read here with ElementTree, and the largest difference between them and
  the stdout parser's last row;
- the sphere radii pw.x printed ("(R=...)", and "new r_m" in alat units).

Run it in the workspace, which has aiida-quantumespresso; it needs no AiiDA profile:

    uv run python spikes/S6a-S9/desk_qe_moments.py FOLDER [FOLDER ...]

The functions that read the XML and the radii use the standard library only, so the tests run without the plugin.
"""

from __future__ import annotations

import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

RADIUS = re.compile(r"\(R=\s*([0-9.]+)\)")
NEW_RM = re.compile(r"new r_m\s*:\s*([0-9.]+)\s*\(alat units\)\s*([0-9.]+)\s*\(a\.u\.\) for type\s+(\d+)")


def xml_site_moments(path: Path) -> list[dict[str, Any]] | None:
    """The XML's `Scalar_Site_Magnetic_Moments` (QE schemas from qes_211101 on), in atom order; None if absent."""
    root = ET.parse(path).getroot()
    block = next((el for el in root.iter() if el.tag.endswith("Scalar_Site_Magnetic_Moments")), None)
    if block is None:
        return None
    sites = [el for el in block if el.tag.endswith("SiteMagnetization")]
    return [
        {
            "atom": int(el.get("atom", "0")),
            "species": el.get("species"),
            "charge": float(el.get("charge", "nan")),
            "moment": float((el.text or "nan").strip()),
        }
        for el in sites
    ]


def printed_radii(stdout: str) -> dict[str, Any]:
    """Sphere radii as pw.x prints them: per atom in the moment block, and per species when it sets r_m."""
    per_atom = sorted({float(r) for r in RADIUS.findall(stdout)})
    per_type = [{"type": int(t), "alat": float(alat), "bohr": float(bohr)} for alat, bohr, t in NEW_RM.findall(stdout)]
    return {"R_values_in_moment_blocks": per_atom, "new_r_m": per_type}


def largest_difference(a: list[float], b: list[float]) -> float | None:
    if len(a) != len(b) or not a:
        return None
    return max(abs(x - y) for x, y in zip(a, b, strict=True))


def plugin_reading(stdout: str, xml_path: Path | None) -> dict[str, Any]:
    """What aiida-quantumespresso's own parsing functions return (imported here, so the tests need no plugin)."""
    from importlib.metadata import version

    from aiida_quantumespresso.parsers.parse_raw.pw import parse_stdout  # type: ignore[import-untyped]
    from aiida_quantumespresso.parsers.parse_xml.parse import parse_xml  # type: ignore[import-untyped]

    parsed_xml: dict[str, Any] = {}
    if xml_path is not None:
        with xml_path.open() as handle:
            parsed_xml, _ = parse_xml(handle)
    parsed, _ = parse_stdout(stdout, {"CONTROL": {"calculation": "scf"}}, parsed_xml=parsed_xml)
    rows = parsed.get("trajectory", {}).get("atomic_magnetic_moments", [])
    return {
        "aiida_quantumespresso": version("aiida-quantumespresso"),
        "stdout_rows": len(rows),
        "stdout_last_row": rows[-1] if rows else None,
        "stdout_unit_label": parsed.get("atomic_magnetic_moments_units"),
        "xml_parser_magnetisation_keys": sorted(k for k in parsed_xml if "magnet" in k),
    }


def compare(folder: Path) -> dict[str, Any]:
    stdout = (folder / "aiida.out").read_text(errors="replace")
    xml_path = folder / "data-file-schema.xml"
    xml = xml_path if xml_path.exists() else None
    first = stdout.splitlines()[:3]
    result: dict[str, Any] = {
        "folder": folder.name,
        "program": next((line.strip() for line in first if "Program PWSCF" in line), None),
        **printed_radii(stdout),
    }
    reading = plugin_reading(stdout, xml)
    result.update(reading)
    sites = xml_site_moments(xml) if xml is not None else None
    result["xml_site_moments"] = sites
    if sites is not None and reading["stdout_last_row"] is not None:
        result["xml_vs_stdout_last_row"] = largest_difference([s["moment"] for s in sites], reading["stdout_last_row"])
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
