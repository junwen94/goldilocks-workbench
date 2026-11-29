# S6a, S7, S8, S9: desk checks

The desk checks of the workbench plan ([`plan.md`](../../changes/2026-11-25-workbench/plan.md), "S6a, S7, S8, S9
desk checks"), in one PR. Result:
[`S6a-S9-desk-checks.md`](../../changes/2026-11-25-workbench/spikes/S6a-S9-desk-checks.md).

- **S6a**: the per-site magnetic moments aiida-quantumespresso parses (names, units, integration method), for D52's
  QE reader (M9).
- **S7**: aiida-vasp's Born-charge and dielectric outputs against aiida-phonopy's `nac_parameters` (units, axes,
  atom order), for D53's VASP hand-over (M21, where the real test is).
- **S8**: whether aiida-vasp stores POTCAR contents in the AiiDA repository, for hook 4's POTCAR flag.
- **S9**: aiida-hyperqueue's maturity (T08-04), the monitoring AiiDA and the plugins provide, and whether aiida-cp2k
  and aiida-castep have protocol builders.

A desk check reads source and test data; nothing here runs a DFT code or a cluster job. The scripts below make the
readings that can be repeated by a program.

## Isolation

- Every download goes into its own new folder under `~/.cache/goldilocks-spikes/desk/`, never into the repository.
  `desk_fetch.py` keeps a source release only if its size and sha256 are the pinned ones, and unpacks it with
  tarfile's "data" filter.
- Nothing from a downloaded release is imported. `desk_born.py` imports phonopy and parsevasp from an environment uv
  makes for one command; `desk_qe_moments.py` imports aiida-quantumespresso from the workspace, the version in
  `uv.lock`. Neither needs an AiiDA profile.
- `desk_resolve.py` asks uv to resolve requirements into a new temporary folder; it installs nothing.

## Files

- `desk_fetch.py` (standard library only): the pinned source releases (aiida-core, aiida-quantumespresso, aiida-vasp,
  parsevasp, aiida-phonopy 1.8.0 and 1.2.1, aiida-cp2k, aiida-castep, aiida-hyperqueue).
- `desk_qe_moments.py` (S6a): a pw.x run's per-site moments as aiida-quantumespresso's parsing functions return them,
  beside the XML's own site moments and the sphere radii pw.x printed.
- `desk_born.py` (S7): one VASP run's Born charges and dielectric tensor from vasprun.xml, OUTCAR, phonopy's reader
  and parsevasp's (aiida-vasp's) reader; which index is the applied field's; the charge-neutrality sum.
- `desk_resolve.py` (S7, S9): whether each later code's plugin resolves beside goldilocks-agent's AiiDA pins.
- `test_desk.py`: offline tests of the four scripts on hand-written text. The check runs them; they need no network,
  plugin, phonopy or parsevasp.

## Running it

```
python3 -I spikes/S6a-S9/desk_fetch.py
D=~/.cache/goldilocks-spikes/desk
git clone --depth 1 --branch v5.1.0 https://github.com/aiidateam/aiida-quantumespresso.git $D/git/aiida-quantumespresso
F=$D/git/aiida-quantumespresso/tests/parsers/fixtures/pw
mkdir -p $D/qe/pw_lsda && curl -sL -o $D/qe/pw_lsda/aiida.out \
  'https://gitlab.com/QEF/q-e/-/raw/qe-7.5/test-suite/pw_lsda/benchmark.out.git.inp%3Dlsda.in'
uv run python spikes/S6a-S9/desk_qe_moments.py $F/default_xml_260128 $F/magnetic_moments_v68 $F/tot_magnetization \
  $D/qe/pw_lsda
V=$D/src/aiida-vasp-5.1.0/unpacked/aiida_vasp-5.1.0/tests/test_data
uv run --no-project --python 3.12 --with phonopy==4.11.0 --with parsevasp==3.4.0 \
  python -I spikes/S6a-S9/desk_born.py $V/born_effective_charge $V/lepsilon $V/localfield
uv run python spikes/S6a-S9/desk_resolve.py
```

`desk_born.py` was also run with `phonopy==2.48.0`, the version in `uv.lock`. The result names the other sources it
read (Quantum ESPRESSO's own source and test suite at `qe-7.5`, the plugins' main branches) with their commits.
