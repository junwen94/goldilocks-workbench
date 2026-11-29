"""Offline tests of the desk checks' scripts, on hand-written text: the readings of vasprun.xml and OUTCAR that S7's
comparison rests on (no transpose, the field-direction tables matched to rows or to columns, the neutrality sum), the
XML site moments and sphere radii S6a reports, the versions and the reasons taken from uv's output, and the refusal of a
download whose size or sha256 is not the pinned one. No network, plugin, phonopy or parsevasp."""

import hashlib
import io
import json
import sys
import tarfile
import urllib.request
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import desk_born as b
import desk_fetch as f
import desk_qe_moments as q
import desk_resolve as r

# Two atoms with asymmetric tensors, so that a transpose would show; their sum is not zero.
BORN = [
    [[1.0, 2.0, 3.0], [4.0, 5.0, 6.0], [7.0, 8.0, 9.0]],
    [[-1.0, -2.0, -3.0], [-4.0, -5.0, -6.0], [-7.0, -8.0, -9.5]],
]


def vasprun_text(born: list[list[list[float]]], epsilons: list[list[list[float]]]) -> str:
    sets = "".join("<set>" + "".join(f"<v>{' '.join(str(x) for x in row)}</v>" for row in m) + "</set>" for m in born)
    varrays = "".join(
        '<varray name="epsilon">' + "".join(f"<v>{' '.join(str(x) for x in row)}</v>" for row in e) + "</varray>"
        for e in epsilons
    )
    return (
        "<modeling><calculation>"
        f'{varrays}<varray name="epsilon_rpa"><v>1 0 0</v><v>0 1 0</v><v>0 0 1</v></varray>'
        f'<array name="born_charges"><dimension dim="1">ion</dimension>{sets}</array>'
        "</calculation></modeling>"
    )


def outcar_lines(born: list[list[list[float]]], directions: dict[int, list[list[float]]]) -> list[str]:
    lines = [" MACROSCOPIC STATIC DIELECTRIC TENSOR (including local field effects in DFT)", " ----"]
    lines += ["  9.0 0.0 0.0", "  0.0 9.0 0.0", "  0.0 0.0 9.5", " ----"]
    for d, rows in directions.items():
        lines.append(f"      POSITION         DIRECTION {d}           BORN EFFECTIVE CHARGE    (rigid.aug.   ionic)")
        lines.append(" " + "-" * 40)
        lines += [f"  0.1 0.2 0.3 {a:.5f} {c:.5f} {e:.5f} (  0.48679  5.00000)" for a, c, e in rows]
        lines.append("")
    lines += [" BORN EFFECTIVE CHARGES (in e, cummulative output)", " ----"]
    for n, m in enumerate(born, start=1):
        lines.append(f" ion    {n}")
        lines += [f"    {i}  {row[0]:.5f}  {row[1]:.5f}  {row[2]:.5f}" for i, row in enumerate(m, start=1)]
    lines.append(" ----")
    return lines


def test_vasprun_born_keeps_the_stored_orientation(tmp_path: Path) -> None:
    path = tmp_path / "vasprun.xml"
    path.write_text(vasprun_text(BORN, [[[1, 0, 0], [0, 2, 0], [0, 0, 3]], [[4, 0, 0], [0, 5, 0], [0, 0, 6]]]))
    assert b.vasprun_born(path) == BORN
    assert b.vasprun_varray(path, "epsilon") == [[4, 0, 0], [0, 5, 0], [0, 0, 6]]  # the last one
    assert b.vasprun_varray(path, "epsilon_ion") is None
    assert b.vasprun_varray_names(path) == ["epsilon", "epsilon_rpa"]


def test_vasprun_without_born_charges(tmp_path: Path) -> None:
    path = tmp_path / "vasprun.xml"
    path.write_text("<modeling><calculation/></modeling>")
    assert b.vasprun_born(path) == []
    assert b.neutrality([]) is None


def test_compare_a_run_without_born_charges(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """parsevasp's reader returns None for Born charges and epsilon a run does not have: reported as None, no crash."""
    (tmp_path / "vasprun.xml").write_text(
        '<modeling><calculation><varray name="epsilon"><v>1 0 0</v><v>0 1 0</v><v>0 0 1</v></varray>'
        "</calculation></modeling>"
    )
    readers = {"parsevasp": {"version": "3.4.0", "born": None, "epsilon": None}}
    monkeypatch.setattr(b, "other_readers", lambda path: readers)
    result = b.compare(tmp_path)
    assert result["atoms"] == 0
    assert result["neutrality"] is None
    assert result["parsevasp"] == {"version": "3.4.0", "born_vs_vasprun": None, "epsilon_vs_vasprun": None}


def test_outcar_final_block_and_epsilon() -> None:
    lines = outcar_lines(BORN, {})
    assert b.outcar_final_born(lines) == BORN
    assert b.outcar_epsilon(lines) == [[9.0, 0.0, 0.0], [0.0, 9.0, 0.0], [0.0, 0.0, 9.5]]
    assert b.outcar_final_born(["nothing here"]) == []
    assert b.outcar_epsilon(["nothing here"]) is None


def test_transposed_and_largest_difference() -> None:
    assert b.transposed(BORN)[0] == [[1.0, 4.0, 7.0], [2.0, 5.0, 8.0], [3.0, 6.0, 9.0]]
    assert b.largest_difference(BORN, BORN) == 0.0
    assert b.largest_difference(BORN, b.transposed(BORN)) == pytest.approx(4.0)
    assert b.largest_difference(BORN, BORN[:1]) is None
    assert b.largest_difference([], []) is None
    assert b.largest_difference(BORN, None) is None


def test_direction_tables_matched_to_rows() -> None:
    """A table per field direction d holds each atom's row d: the rows match, the columns do not."""
    tables = {d: [m[d - 1] for m in BORN] for d in (1, 2, 3)}
    parsed = b.outcar_direction_rows(outcar_lines(BORN, tables))
    assert parsed == tables
    match = b.direction_match(BORN, parsed)
    assert match["rows"] == pytest.approx(0.0)
    assert match["columns"] == pytest.approx(4.0)


def test_direction_tables_matched_to_columns() -> None:
    tables = {d: [[m[k][d - 1] for k in range(3)] for m in BORN] for d in (1, 2, 3)}
    match = b.direction_match(BORN, b.outcar_direction_rows(outcar_lines(BORN, tables)))
    assert match["columns"] == pytest.approx(0.0)
    assert match["rows"] == pytest.approx(4.0)


def test_direction_tables_incomplete() -> None:
    tables = {1: [m[0] for m in BORN]}
    assert b.direction_match(BORN, tables) == {"rows": None, "columns": None}


def test_neutrality_sum() -> None:
    assert b.neutrality(BORN) == pytest.approx(0.5)
    neutral = [BORN[0], [[-x for x in row] for row in BORN[0]]]
    assert b.neutrality(neutral) == 0.0


QE_XML = """<qes:espresso xmlns:qes="http://www.quantum-espresso.org/ns/qes/qes-1.0"><output><magnetization>
<lsda>true</lsda><total>0.0</total><absolute>0.5</absolute>
<Scalar_Site_Magnetic_Moments nat="2">
<SiteMagnetization species="Fe1" atom="1" charge="14.5">2.25</SiteMagnetization>
<SiteMagnetization species="Fe2" atom="2" charge="14.5">-2.25</SiteMagnetization>
</Scalar_Site_Magnetic_Moments></magnetization></output></qes:espresso>"""

QE_STDOUT = """     Program PWSCF v.7.5 starts on  1Jan2026 at 10:00:00
     Generating pointlists ...
     new r_m :   0.2901 (alat units)  2.1990 (a.u.) for type    1
     new r_m :   0.2901 (alat units)  2.1990 (a.u.) for type    2

     Magnetic moment per site  (integrated on atomic sphere of radius R)
     atom   1 (R=0.290)  charge= 14.5000  magn=  2.2500
     atom   2 (R=0.290)  charge= 14.5000  magn= -2.2500
"""


def test_xml_site_moments(tmp_path: Path) -> None:
    path = tmp_path / "data-file-schema.xml"
    path.write_text(QE_XML)
    sites = q.xml_site_moments(path)
    assert sites == [
        {"atom": 1, "species": "Fe1", "charge": 14.5, "moment": 2.25},
        {"atom": 2, "species": "Fe2", "charge": 14.5, "moment": -2.25},
    ]


def test_xml_without_site_moments(tmp_path: Path) -> None:
    path = tmp_path / "data-file-schema.xml"
    path.write_text("<espresso><output><magnetization><total>1.0</total></magnetization></output></espresso>")
    assert q.xml_site_moments(path) is None


def test_printed_radii() -> None:
    radii = q.printed_radii(QE_STDOUT)
    assert radii["R_values_in_moment_blocks"] == [0.29]
    assert radii["new_r_m"] == [
        {"type": 1, "alat": 0.2901, "bohr": 2.199},
        {"type": 2, "alat": 0.2901, "bohr": 2.199},
    ]
    old_format = "     atom:    1    charge:    8.6872    magn:    0.7537    constr:    0.0000\n"
    assert q.printed_radii(old_format) == {"R_values_in_moment_blocks": [], "new_r_m": []}


def test_moment_difference() -> None:
    assert q.largest_difference([2.25, -2.25], [2.2500, -2.2499]) == pytest.approx(1e-4)
    assert q.largest_difference([1.0], [1.0, 2.0]) is None


MLIP_GIT = "git+https://github.com/stfc/aiida-mlip@0a7becb95ff27f7944ba0b7b26f207589c8e3fde"
UV_COMPILED = f"""aiida-core==2.9.4
    # via aiida-phonopy
aiida-mlip @ {MLIP_GIT}
    # via -r requirements.in
aiida-phonopy==1.2.1
numpy==1.26.4
phonopy==2.48.0
requests==2.33.0
"""

UV_FAILED = """  \u00d7 No solution found when resolving dependencies:
  \u2570\u2500\u25b6 Because janus-core>=0.7.5,<=0.7.6 depends on phonopy>=2.23.1,<3.0.0 and
      aiida-phonopy>=1.8.0 depends on phonopy>=4.0, we can conclude that your requirements are unsatisfiable.
"""


def test_resolve_picks_only_the_reported_packages() -> None:
    assert r.picked(UV_COMPILED) == {
        "aiida-core": "2.9.4",
        "aiida-mlip": MLIP_GIT,
        "aiida-phonopy": "1.2.1",
        "numpy": "1.26.4",
        "phonopy": "2.48.0",
    }


def test_resolve_reason_is_one_line() -> None:
    reason = r.reason(UV_FAILED)
    assert reason.startswith("No solution found when resolving dependencies: Because janus-core")
    assert "\n" not in reason and "\u2570" not in reason and "\u00d7" not in reason


def test_resolve_cases_cover_every_plugin() -> None:
    joined = json.dumps(r.CASES)
    for plugin in ("aiida-phonopy", "aiida-vasp", "aiida-cp2k", "aiida-castep", "aiida-hyperqueue"):
        assert plugin in joined
    without = dict(r.CASES)["aiida-phonopy 1.8.0 and aiida-vasp 5.1.0, without aiida-mlip"]
    assert not any(req.startswith("aiida-mlip") for req in without)


def tar_gz(name: str, content: bytes) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        info = tarfile.TarInfo(name)
        info.size = len(content)
        tar.addfile(info, io.BytesIO(content))
    return buffer.getvalue()


class FakeResponse(io.BytesIO):
    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()


def test_fetch_keeps_and_unpacks_a_pinned_release(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = tar_gz("pkg-1.0/README", b"hello")
    release = f.Release("pkg", "1.0", "pkg-1.0.tar.gz", len(data), hashlib.sha256(data).hexdigest())
    monkeypatch.setattr(urllib.request, "urlopen", lambda url, timeout: FakeResponse(data))
    outcome = f.fetch(release, tmp_path)
    assert outcome["ok"] is True
    assert (tmp_path / "pkg-1.0" / "unpacked" / "pkg-1.0" / "README").read_bytes() == b"hello"


def test_fetch_refuses_a_release_whose_digest_differs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = tar_gz("pkg-1.0/README", b"hello")
    release = f.Release("pkg", "1.0", "pkg-1.0.tar.gz", len(data), "0" * 64)
    monkeypatch.setattr(urllib.request, "urlopen", lambda url, timeout: FakeResponse(data))
    outcome = f.fetch(release, tmp_path)
    assert outcome["ok"] is False
    assert not (tmp_path / "pkg-1.0" / "pkg-1.0.tar.gz").exists()
    assert not (tmp_path / "pkg-1.0" / "unpacked").exists()


def test_fetch_refuses_a_release_whose_size_differs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = tar_gz("pkg-1.0/README", b"hello")
    release = f.Release("pkg", "1.0", "pkg-1.0.tar.gz", len(data) + 1, hashlib.sha256(data).hexdigest())
    monkeypatch.setattr(urllib.request, "urlopen", lambda url, timeout: FakeResponse(data))
    assert f.fetch(release, tmp_path)["ok"] is False


def test_pinned_releases() -> None:
    folders = [release.folder for release in f.RELEASES]
    assert len(folders) == len(set(folders))
    assert all(len(release.sha256) == 64 and release.size > 0 for release in f.RELEASES)
    assert f.RELEASES[0].url.startswith("https://files.pythonhosted.org/packages/source/a/aiida-core/")
