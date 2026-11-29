# S6a, S7, S8, S9: desk checks

The desk checks of the workbench plan (Phase 1, "S6a, S7, S8, S9 desk checks"), in one PR. S6a is input to D52's QE
reader (M9, which waits on it); S7 to D53's VASP hand-over (M21, where the real test is); S8 to hook 4's POTCAR flag;
S9 to T08-04 (not in the first version), D17.6 and D22.

- Done on 2026-11-29 by Claude, on the owner's Mac. A desk check reads source code and test data. Nothing here ran a
  DFT code, an AiiDA profile or a cluster job.
- Scripts: `spikes/S6a-S9/`. Their JSON output is not committed.
- Sources read. Each source release was kept only if its size and sha256 are the ones pinned in
  `spikes/S6a-S9/desk_fetch.py`; the other sources are named by tag or commit.

  | Source | Version | For |
  |---|---|---|
  | aiida-quantumespresso | 5.1.0, the version in `uv.lock`; its tests at the tag `v5.1.0`, commit `201ff8b` | S6a |
  | Quantum ESPRESSO | tag `qe-7.5`, commit `770a0b2`: `PW/src/report_mag.f90`, `make_pointlists.f90`, `electrons.f90`, `input.f90`, `PW/Doc/INPUT_PW.def`, `test-suite/pw_lsda/` | S6a |
  | aiida-vasp, with parsevasp | 5.1.0 (2026-06-18), the newest; parsevasp 3.4.0, the newest | S7, S8, S9 |
  | aiida-phonopy | 1.8.0 (2026-07-21), the newest; 1.2.1 (2025-07-17), the newest that installs beside aiida-mlip 0.3.0 (S7, item 8) | S7 |
  | phonopy | 4.11.0, the newest; 2.48.0, the version in `uv.lock` | S7 |
  | aiida-cp2k | 2.2.1 (2026-11-03); `main` at `f66bd3c` | S9 |
  | aiida-castep | 2.0.1 (2022-05-26); every branch: `dev` (the default) at `523a5b4`, `master` at `fdb9f0d`, `pdos`, and two of 2026-03-06 | S9 |
  | aiida-hyperqueue | 0.4.0 (2026-08-18); `main` at `034051a` | S9 |
  | aiida-core | 2.9.4, the version in `uv.lock` | S9 |

- Paths below are inside each package's source (`src/aiida_quantumespresso/...` and so on) unless they name a test
  file.

## S6a: per-site magnetic moments from aiida-quantumespresso

1. **Where they are.** In one array, `atomic_magnetic_moments`, of the `output_trajectory` output (TrajectoryData):
   one row per converged SCF, one value per site, beside `atomic_charges` (in e). The final moments are the last row;
   the plugin's own `get_magnetic_configuration` reads them that way (`tools/calculations/pw.py:69`). They are not
   copied into `output_parameters`, so they cannot be queried there: the copy of final values takes a fixed list that
   leaves them out (`parsers/pw.py:594-622`).

2. **Read from stdout, not from the XML.**
   - The stdout parser reads the block "Magnetic moment per site" that pw.x writes when an SCF converges, in both of
     pw.x's formats, before and from version 6.8 (`parsers/parse_raw/pw.py:665-694`).
   - The XML parser returns only the total and absolute magnetisation (`parsers/parse_xml/parse.py:339-340`).
   - pw.x's XML holds each site's moment at full precision (`Scalar_Site_Magnetic_Moments`, in the plugin's schema
     files from `qes_211101` on). The plugin does not read it. In its QE 7.5 test run (`default_xml_260128`, 3 sites)
     the XML's values and the stdout parser's differ by at most 3.8e-5 µB (`desk_qe_moments.py`).

3. **Unit.**
   - pw.x writes each moment in Bohr magnetons with four decimals (format `F8.4`, `report_mag.f90:116`), so the
     reading's resolution is 1e-4 µB.
   - The stdout parser labels the moments `'Bohrmag / cell'` (`parsers/parse_raw/pw.py:25,691`), the label it gives
     the total magnetisation, though each value is a site's.
   - The label does not reach `output_parameters`. `build_output_parameters` returns the XML parser's dictionary
     (`parsers/pw.py:461`), and the stdout keys copied in after it are a fixed list without it (`parsers/pw.py:186`).
     The plugin's recorded output for the QE 7.5 run (`tests/parsers/test_pw/test_pw_default_xml_260128_.yml`) has no
     unit for site moments, nor for the total magnetisation.
   - So D52's reader must record the unit itself.

4. **Integration method.** The moment pw.x writes is the magnetisation integrated over a sphere around each atom:
   - weight 1 within a radius R, falling linearly to 0 at 1.2 R (`make_pointlists.f90:83-87,188-193`);
   - R set per species to 0.99 × d / 2.4, where d is the shortest distance from an atom of that species to any other
     atom, at most the shortest lattice vector, so that no point lies in two spheres (`make_pointlists.f90:136-157`);
   - pw.x writes R, in units of alat, on each atom's line (from 6.8) and once per species ("new r_m"). The plugin
     keeps neither.
   - Checked on written values: QE's LSDA test (fcc Ni, one atom) has R = 0.2917 alat = 0.99 × 0.7071 / 2.4, and the
     plugin's Si test run (diamond) has R = 0.2526 alat = 0.99 × 0.6124 / 2.4.

5. **The sphere does not hold a site's whole moment.**
   - QE's LSDA test (fcc Ni, pw.x 6.1, `test-suite/pw_lsda/benchmark.out.git.inp=lsda.in`): 0.7537 µB in the sphere,
     0.73 µB in the cell.
   - The plugin's `tot_magnetization` test run (diamond Si with the cell's moment fixed at 1.00 µB, pw.x 6.6): 0.2056 µB
     in each of the two spheres, 0.41 of the 1.00 µB.
   - These are the only magnetic examples found. The plugin's two other test runs with site moments
     (`default_xml_260128`, `magnetic_moments_v68`) have moments of at most 1e-4 µB.

6. **When pw.x writes them.**
   - Only for collinear spin-polarised runs (`nspin = 2`, `report_mag.f90:45`). Non-collinear runs write a different
     block, which the stdout parser does not read: no rows.
   - Only if the input `report` is not 0. Its default, -1, is documented as "at the beginning of the scf and at
     convergence" (`PW/Doc/INPUT_PW.def:1574-1582`); in the SCF loop they are written at convergence
     (`electrons.f90:1049-1053`, `input.f90:1632-1637`).
   - An SCF that does not converge, or `report = 0`, leaves that step without a row.

7. **Order, and starting moments.**
   - The values follow the input structure's sites: the plugin writes `ATOMIC_POSITIONS` in the StructureData's site
     order (`calculations/__init__.py:579-589`).
   - QE takes starting moments per species (kind), as a fraction of the valence charge, not in µB per site. The
     plugin's protocol converts µB per kind by dividing by the pseudopotential's valence
     (`workflows/protocols/utils.py:273`). So an antiferromagnetic ordering needs one kind per spin direction, and
     D52's starting moment m₀ (µB, D15) comes from the ordering record, not from the QE input.

8. **The plugin's own tolerances.** `get_magnetic_configuration` counts a moment below 0.05 µB as zero and groups
   moments within 0.5 µB (`tools/calculations/pw.py:61`,
   `calculations/functions/create_magnetic_configuration.py:12-13`). When it needs new kinds, it reads the key `results`
   (`tools/calculations/pw.py:96`), which its calcfunction does not return (it returns `structure` and
   `magnetic_moments`), so that branch would raise a KeyError (read, not run). D52's reader should not rely on this
   tool.

**For D52's QE reader (M9).**
- What it reads: the last row of `atomic_magnetic_moments`, in µB per site, recorded by the reader with the
  integration method "sphere of radius R per species". R is kept nowhere by the plugin; the reader can compute it from
  the structure with QE's rule (item 4) or read it from the retrieved stdout.
- "Not checked" (D52) when the array is missing, or has no row for the final SCF: non-collinear runs (not in the first
  version) and `report = 0`. goldilocks-dft's QE inputs must leave `report` at its default or set it above 0.
- D52's collapse rule, |m| < max(0.1 µB, 0.1·|m₀|): the reading resolves 1e-4 µB, a thousandth of the floor. But the
  reading is the sphere's moment, which can be well below the site's (the Si case, item 5), so a small intended moment
  on a site whose moment spreads out of the sphere could read near the floor.
- **S6a does not calibrate D52's tolerances.** The plan says "S6a/S6b calibrate"; calibration needs magnetic runs whose
  outcome is known, which a desk check does not have. This result gives the reading's facts; the calibration waits for
  real QE runs (M9's run on a cluster, or recorded outputs). **Owner's answer (2026-11-29)** to whether the
  calibration can wait for M9's real runs: "Yes." (Translated from Chinese by Claude.)
- D52's revisit condition ("the tolerances prove unreliable for one code's moments, or many orderings end as another
  enumerated ordering") is not met: S6a has no evidence either way.

## S7: aiida-vasp's Born charges and dielectric tensor, and aiida-phonopy's `nac_parameters`

1. **What aiida-phonopy takes.**
   - An ArrayData with two arrays: `dielectric` (3×3, the high-frequency tensor) and `born_charges` (one 3×3 per atom
     of phonopy's primitive cell), both in Cartesian coordinates, indexed atom, polarisation, displacement
     (`data/raw.py:488,520-562`; `workflows/phonopy.py:104-125`, "in Cartesian coordinates!").
   - `PhonopyWorkChain`'s validator checks only that the two names exist (`utils/validators.py:39-45`). The shape is
     checked when the PhonopyData is built, against the number of atoms of the primitive cell (`data/raw.py:561`);
     their order is not checked.
   - phonopy symmetrises both by default (`symmetrize_borns_and_epsilon` when `is_symmetry`, `data/raw.py:419-440`).
     The factor is Hartree × Bohr (`data/raw.py:427`): charges in e, the tensor dimensionless.
   - 1.2.1 and 1.8.0 have the same contract: the validator, the setters, the symmetrisation, the factor and the
     primitive cell were compared line by line.

2. **What aiida-vasp gives**, when vasprun.xml holds them: two ArrayData outputs, `born_charges` with one array
   `born_charges` (atoms × 3 × 3), and `dielectrics` with `epsilon` (3×3), `epsilon_ion` (3×3, when VASP writes it)
   and the frequency-dependent `rdiel`, `idiel` and `ediel` (`parsers/vasp.py:97-104,412-423`;
   `parsers/content_parsers/vasprun.py:499-527`). Both come from parsevasp, which reads vasprun.xml's `born_charges`
   array one atom at a time as stored (`parsevasp/vasprun.py:630-645`), and the arrays named `epsilon` and
   `epsilon_ion` (`parsevasp/vasprun.py:1875-1886`).

3. **Units.** Born charges in e (OUTCAR: "BORN EFFECTIVE CHARGES (in e, cummulative output)"), the tensor
   dimensionless: nothing to convert between the two plugins.

4. **Axes: no transpose.** On aiida-vasp's own LEPSILON test run (`tests/test_data/born_effective_charge`: Zn₃(PS₄)₂,
   26 atoms, VASP 5.4.4), with `desk_born.py`:
   - vasprun.xml's tensors equal OUTCAR's final block to 4.9e-6 e (OUTCAR's rounding), and differ from their
     transposes by up to 0.98 e.
   - OUTCAR's linear-response tables, one per direction of the applied field ("Linear response to external field ...
     Direction: 1" to 3), match each tensor's rows to 0.0052 e (they precede the cumulative final block) and its
     columns only to 0.98 e. So the first tensor index is the field's, which is aiida-phonopy's polarisation index.
   - phonopy's own vasprun.xml reader (2.48.0 and 4.11.0) and parsevasp 3.4.0, called as aiida-vasp calls it, return
     the same Born charges and tensor as the raw arrays, with no difference at all, on this run and on aiida-vasp's two
     other test files with Born charges: `lepsilon` (MgO, 8 atoms, whose tensors were edited to be asymmetric, up to
     9.0 e from their transposes, so a transpose would show) and `localfield` (8 atoms).
   - The Cartesian frame is the POSCAR's, which aiida-vasp writes from the StructureData's cell as it is; phonopy's
     primitive cell keeps the unit cell's frame.

5. **Atom order.**
   - aiida-vasp writes POSCAR in the StructureData's site order. parsevasp, with the `conserve_order=True` aiida-vasp
     passes, only groups consecutive sites of one kind (`parsers/content_parsers/poscar.py:109`;
     `parsevasp/poscar.py:649-680`). So vasprun.xml's Born charges follow the input structure.
   - aiida-phonopy's `get_primitive_cell()` returns phonopy's primitive cell, in phonopy's order
     (`data/raw.py:450-454`).
   - The two line up only if the Born-charge run's input is that StructureData, unchanged. aiida-phonopy's docstring
     asks for exactly that (`workflows/phonopy.py:104-125`). A run on another cell with the same number of atoms (a
     reordered or standardised primitive cell) would pass the shape check and give wrong charges, silently.

6. **Which tensor.** aiida-phonopy wants the high-frequency tensor. vasprun.xml's `epsilon` is the electronic one:
   OUTCAR calls it "MACROSCOPIC STATIC DIELECTRIC TENSOR (including local field effects in DFT)" and gives the same
   values to 1e-6. `epsilon_ion`, the ions' part, must not be added. phonopy's reader also accepts an array named
   `epsilon_scf` (`phonopy/interface/vasp.py:1190` in 2.48.0); parsevasp reads only `epsilon` and `epsilon_ion`. The
   three test files hold only `epsilon` and `epsilon_rpa`.

7. **Neutrality.** The Born charges sum, element by element, to at most 6e-8 e in the 26-atom run (the acoustic sum
   rule), 0.032 e in `localfield`, and 38.7 e in `lepsilon` (edited data).

8. **Versions, beyond S7's question: aiida-phonopy 1.8.0 does not install beside aiida-mlip 0.3.0** (`desk_resolve.py`,
   packages published before 2026-11-29, macOS arm64, Python 3.12):
   - janus-core 0.7.6, which aiida-mlip 0.3.0 requires, needs phonopy below 3; aiida-phonopy needs phonopy 3 from 1.5.0
     and phonopy 4 from 1.8.0.
   - aiida-phonopy 1.4.0 fails on another conflict: it needs aiida-pythonjob 0.4 or later, every one of which needs
     node-graph 0.3.0 or later, while aiida-workgraph 0.5.3 (through aiida-mlip 0.3.0) pins node-graph 0.2.6.
   - Left unpinned, uv picks aiida-phonopy 1.2.1, with phonopy 2.48.0 (1.3.0 was not tried on its own).
   - Without aiida-mlip, aiida-phonopy 1.8.0, aiida-vasp 5.1.0 and aiida-core 2.9.4 resolve together (phonopy 4.11.0,
     numpy 2.5.5).
   - With aiida-mlip's main instead of 0.3.0 (`0a7becb`, not released; the owner expects a release soon), they also
     resolve together, with janus-core 0.9.9, which accepts phonopy from 4.5 to below 5, and aiida-workgraph 0.9.0.
     aiida-mlip's newest release, 0.5.0, requires aiida-core 2.7.
   - This is package metadata only: whether aiida-phonopy 1.2.1 imports and runs with aiida-core 2.9.4 was not tried.

**For D53's VASP hand-over (M21).** The calcfunction that the plan's D53 row describes (units, cell frame, atom order,
neutrality sum rule, symmetrised) needs: no unit conversion; no transpose; `epsilon`, never `epsilon_ion` nor their
sum; the Born-charge run on the StructureData from `get_primitive_cell()`, with species and positions checked against
it, since aiida-phonopy checks only the count; the neutrality sum checked, with a threshold whose source the M21 PR
names (AGENTS.md rule 2); symmetrisation left to phonopy's default. And the version conflict (item 8) must be settled
before M21.

## S8: POTCAR contents in AiiDA, with aiida-vasp 5.1.0

1. **Two node types** (`data/potcar.py:1-104`).
   - `PotcarFileData` holds a POTCAR file, in its repository as `archive.tar.gz` (`data/potcar.py:477-525`,
     `data/archive.py:53`), with the warning "Sharing nodes of this type may be illegal!" (`data/potcar.py:481`).
   - `PotcarData` holds metadata only: sha512, title, functional, element, symbol, original file name, full name,
     potential set. It is the calculation's input, and its docstring says it "holds no licenced data"
     (`data/potcar.py:675-680`).
   - They are not linked; a PotcarData finds its file node by sha512. POTCAR family groups hold PotcarData
     (`data/potcar.py:140-142`).

2. **A job's own node holds no POTCAR.** `VaspCalculation` writes POTCAR into the job's folder from the PotcarFileData
   nodes (`calcs/base.py:102`) and always adds it to `provenance_exclude_list` (`calcs/vasp.py:334`): it is uploaded,
   but not kept in the CalcJob node's repository. The NEB and Wannier90 calculations call the same method
   (`calcs/neb.py:167`, `calcs/vasp2w90.py:57`).

3. **Retrieved files carry POTCAR text.** aiida-vasp always retrieves OUTCAR and vasprun.xml (`calcs/vasp.py:74`).
   - OUTCAR holds each POTCAR's header: its title, VRHFIN, LEXCH, EATOM, POMASS, ZVAL, RCORE, ENMAX and the other
     header parameters, its atomic configuration and its "Description" table (in the 26-atom test run, lines 38-92 for
     P). It does not hold the radial data; VASP writes only "local pseudopotential read in" and the like.
   - vasprun.xml holds each POTCAR's title only (for example "PAW_PBE Mg 05Jan2001"). None of aiida-vasp's 67
     vasprun.xml test files (VASP 5.3.5 to 6.4.2) contains a header key (VRHFIN, TITEL, LEXCH or PSCTR).

4. **To submit, the POTCARs must be in the local AiiDA repository.** The POTCAR aiida-vasp uploads is written from
   PotcarFileData nodes, which a user creates by importing a POTCAR library (`aiida-vasp potcar`, `CHANGELOG.md`). No
   way to use the POTCAR files installed on the cluster was found in 5.1.0 (code and changelog searched); the module's
   design notes list it among things "nice to also allow optionally" (`data/potcar.py:43-46`).

5. **Importing a finished run stores its POTCAR.** The importer copies POTCAR from the run's folder
   (`calcs/immigrant.py:101`) and reads it (`calcs/immigrant.py:270`), which creates and stores a PotcarFileData for
   each potential not yet in the profile (`parsers/content_parsers/potcar.py:97-105`, `data/potcar.py:726-736`).

6. **Exports.** Following links from a task's group reaches each VASP job's PotcarData inputs, never a PotcarFileData
   (there is no link), and does reach the retrieved OUTCARs. An export of the whole profile would include every
   PotcarFileData. Read from the design; `verdi archive create` was not run.

**For hook 4 (the research record's POTCAR flag).** S8's facts: the POTCAR files live only in PotcarFileData nodes,
which an export can exclude by node type (`data.vasp.potcar_file.`); and every VASP job's retrieved OUTCAR carries its
POTCARs' headers. Whether that header text is licensed content, and so whether a record with VASP outputs is flagged
licensed, is a question of VASP's licence for the owner; S8 does not decide it. The same question bears on the plan's
risk 9 ("VASP replay recordings checked for POTCAR content before commit"): a recording that keeps OUTCAR keeps the
headers.

**Owner's answer (2026-11-29).** The owner asked for Claude's view. Claude proposed three rules: POTCAR files are never
exported; a record with VASP outputs is flagged "licensed", with a warning at export that does not block; recordings
committed to this repository have OUTCAR's POTCAR headers removed, and a check fails on `VRHFIN`, `TITEL` or `End of
Dataset`. The owner: "Agreed." (Translated from Chinese by Claude.) The plan records it as owner's decision 12.

## S9: protocol builders, monitoring, aiida-hyperqueue

**Protocol builders.**
- No `get_builder_from_protocol` and no protocol files in aiida-cp2k 2.2.1 or its `main` (`f66bd3c`), or in
  aiida-castep 2.0.1 or any of its five branches. aiida-cp2k has helpers that build its `&KIND` section from a
  `protocol_settings` dictionary the caller supplies (`aiida_cp2k/utils/workchains.py:49-62`).
- aiida-castep's default branch was last changed on 2022-11-18; its two newest branches, of 2026-03-06, are automated
  fixes, not merged.
- aiida-quantumespresso 5.1.0 and aiida-vasp 5.1.0 have one, as the spec's facts say.

**Monitoring.**
- **aiida-core 2.9.4: CalcJob monitors**, given in the CalcJob's top-level input namespace `monitors`, one `Dict` each
  (`engine/processes/calcjobs/calcjob.py:277-283`); being inputs, they change the job's hash (S2, item 8). Functions
  registered under the entry-point group `aiida.calculations.monitors`, called with the node and a transport each time
  the engine updates the job's scheduler state, no more often than an optional `minimum_poll_interval`
  (`engine/processes/calcjobs/monitors.py:77-140`, `engine/processes/calcjobs/tasks.py:598-614`).
  - A monitor that returns None changes nothing. One that returns a string kills the job. A `CalcJobMonitorResult` can
    instead disable itself or all monitors, attach outputs, or skip retrieval or parsing (`monitors.py:23-74`).
  - Any result other than None also replaces the job's final exit code with `STOPPED_BY_MONITOR`, unless it sets
    `override_exit_code=False` (`tasks.py:620-638`).
  - aiida-core registers one monitor, `core.always_kill`, a demonstration that kills every job
    (`calculations/monitors/base.py`).
  - Without any monitor, AiiDA writes the scheduler's state into the process status each time it polls ("Monitoring
    scheduler: job state ...", `tasks.py:599-602`).
- **aiida-quantumespresso 5.1.0: `quantumespresso.accuracy_stuck`.** It kills a pw.x job whose SCF accuracy has not
  improved over its last `min_repeats` (default 5) values (`tools/monitors/accuracy_stuck.py`). No protocol turns it on.
  `PwBaseWorkChain`'s handler then restarts the job from its folder: a relaxation with a smaller `IONS.upscale`, any
  other calculation (SCF, NSCF, bands) with its inputs otherwise unchanged (`workflows/pw/base.py:607-645`). A stuck
  SCF can therefore be stopped and sent again up to the work chain's `max_iterations`, 5 by default
  (aiida-core, `engine/processes/workchains/restart.py:162-167`).
- **aiida-vasp 5.1.0: `vasp.stdout` and `vasp.loop_time`.** The first truncates the job's stdout on the cluster beyond 5
  MB and kills the job (`calcs/monitors.py:86-87`). The second, called at most every 600 s, reads the electronic steps'
  times from OUTCAR and kills the job when the last step took longer than the wall time divided by 10 (or by NELM, if
  smaller), that is, when fewer than 10 such steps fit in the whole wall time; or when the job's stdout has not changed
  for more than both 1800 s and five times the last step's time, as a stalled or crashed run
  (`calcs/monitors.py:96-110,164-189`). **`VaspWorkChain` attaches both by default**, unless its inputs give monitors or
  set `settings.no_default_monitors` (`workchains/v2/vasp.py:650-655`).
- **aiida-cp2k 2.2.1, aiida-castep 2.0.1, aiida-hyperqueue 0.4.0:** none.

**aiida-hyperqueue (T08-04).**
- **What it does.** An AiiDA scheduler plugin, `hyperqueue`, that submits jobs to a HyperQueue server running on the
  cluster; HyperQueue's workers run inside Slurm jobs ("allocations") that HyperQueue submits when work is waiting.
  Set-up on the cluster: the `hq` binary installed by the user, a server started on a login node (`aiida-hq server
  start`) and allocations configured (`aiida-hq alloc add`) (`docs/source/get_started.md`). Slurm only (PBS: issue
  #4, open since 2021).
- **Maturity.** 0.4.0 of 2026-08-18; 6 releases on PyPI; 61 commits since 2021-12-15; 9 contributors and a bot, two
  contributors with 21 commits each; 8 stars; 12 open issues and pull requests; a scheduler module of 317 lines. Its
  README: "This package is still in the early stages of development and we will most likely break the API regularly in
  new 0.X versions." Its tests run a real HyperQueue server on Linux, v0.19.0 by default (`tests/conftest.py:31`);
  HyperQueue's newest release is v0.27.0 (2026-10-19), and the documentation installs v0.18.0.
- **Open issues that bear on D17's watcher:** #20 (2024), "Scheduler error such as run out of memory is not propagated
  to the hq"; #41 (2025), "Look into HyperQueue server 'journalling'"; #42 (2025), "Update `aiida-hyperqueue` for new
  Scheduler interface".
- **Installs beside goldilocks-agent's pins:** it declares aiida-core 2.7 or later below 3, and resolves with
  aiida-core 2.9.4 (metadata only).
- Packing small jobs (T08-04) is not in the first version (plan, "Not in the first version"). This is S9's written
  evaluation for when it is taken up.

## What this means for the decisions and the plan

Each accepted decision whose facts these checks touch, and whether it still holds:

- **D52 holds.** Its known costs say the plan decides how to read moments where a plugin returns none, or marks those
  orderings "not checked": aiida-quantumespresso returns them for collinear runs with `report` not 0. "S6a/S6b
  calibrate" is not done by S6a (S6a, last part); its revisit condition is not met.
- **D53 holds.** CP2K's plugin is unchanged (`main` is still at `f66bd3c`, the commit D53's facts cite). aiida-castep,
  which D53 left unchecked, retrieves `.phonon` and `.efield` files for its `phonon+efield` task but parses neither
  Born charges nor a dielectric tensor (2.0.1). Its revisit condition ("a plugin gains or loses the needed support") is
  not met; CASTEP's phonon route is decided when it is built (owner's decision 4). D53's VASP route works as its facts
  say, but the newest aiida-phonopy does not install beside aiida-mlip 0.3.0 (S7, item 8).
- **The plan's "aiida-core and aiida-mlip versions" (owner, 2026-11-26)** pins aiida-mlip 0.3.0, which now also holds
  aiida-phonopy at 1.2.1 or older (S7, item 8). The pin stands until the owner decides otherwise; M21 is the first
  milestone that needs aiida-phonopy. ddmms/goldilocks-workbench#2 (move aiida-mlip up) would lift it: with aiida-mlip's
  current main, aiida-phonopy 1.8.0 resolves (S7, item 8). **Owner's answer (2026-11-29):** "Good, for now we use
  aiida-mlip's newest version, downloaded from its address, and change back to PyPI once it is formally released. This
  differs from the decision made before; take care." (Translated from Chinese by Claude.) This replaces the
  2026-11-26 choice; it is made in its own PR, which changes the plan's "aiida-core and aiida-mlip versions", the
  dependency and the lock.
- **The plan's "Not in the first version" says MLIP phonons are out because "aiida-mlip lacks them" (D43).** aiida-mlip
  0.3.0 does lack them, but its main has a phonon calculation through janus-core (`mlip.ph`,
  `aiida_mlip/calculations/phonon.py` at `0a7becb`). When a release that supports aiida-core 2.9 comes, that reason no
  longer holds, and whether MLIP phonons enter is the owner's to decide.
- **Owner's decision 4** (VASP phonons through aiida-phonopy over aiida-vasp) holds, with the same version caveat.
- **D17.6: overturned in part by the owner.** Every monitor AiiDA and these plugins provide stops the job, so under
  D17.6 none could be used. Claude read that as no CalcJob monitors in the first version, with `VaspWorkChain`'s
  defaults switched off. **Owner's answer (2026-11-29):** "Use the built-in ones; killing jobs is allowed." (Translated
  from Chinese by Claude.) The plugins' own monitors are therefore used, and may stop jobs: `accuracy_stuck` on pw.x
  jobs (M9) and `VaspWorkChain`'s two defaults (M21). D17.6's "no monitoring code of its own" stands. The plan records
  it as owner's decision 13, with a Supersedes pair against the spec, and checks the decisions that rest on D17.6.
- **D22 holds.** Its "directly for CP2K and CASTEP" rests on their plugins having no protocol builders, which is still
  so.
- **Where the VASP route's POTCARs live: a premise that does not hold for aiida-vasp 5.1.0.** The spec's Concerns
  ("Users bring their own licences and point the agent at the codes and potentials installed on their HPC system (D22)")
  and the plan's code-review candidates ("POTCARs on the HPC side through goldilocks-dft") assume POTCARs stay on the
  cluster. aiida-vasp uploads them from the local AiiDA profile and has no way to use the cluster's files (S8, item 4).
  - D22 names aiida-vasp and says nothing of where POTCARs live; it holds.
  - "Neither the container nor the app may ship VASP, CASTEP or VASP's POTCAR files" holds: users import their own.
    But with aiida-vasp the user's POTCAR library ends up in the AiiDA repository inside the app or the container.
  - M21 ("POTCARs from the user's library") and goldilocks-dft dependencies 12 and 13 fit either way.
  - Which way M21 goes was the owner's to decide. **Owner's answer (2026-11-29):** "The user gives their own local
    POTCAR path; this setting should be added to settings." (Translated from Chinese by Claude.) The plan records it
    as owner's decision 11.
- **T08-04** stays out of the first version.

Changes to `plan.md` in this PR: the result's file name in "Files that change"; the rows of "Spec items resolved here"
for D52's tolerances, D53, the code-review checks (CP2K and CASTEP builders), aiida-hyperqueue and the monitoring;
hook 4's row and risk 9's; owner's decisions 11 to 13, with M9, M21, "Not in the first version" and the code-review
candidates following them; and a `Supersedes:` line for the part of D17.6 that decision 13 overturns, with its
`Superseded by` line in the spec.
