# S5: aiida-mlip with MACE

Spike S5 (workbench plan, Phase 1, "S5 aiida-mlip with MACE"; it gates M11).

- Run on 2026-11-28 by Claude, with reruns on 2026-11-29 (below), on the owner's Mac and in two Linux containers on
  it: linux/arm64 natively, and linux/amd64 under emulation for the install and direct runs only.
- Scripts: `spikes/S5/`. Tables: `spikes/S5/s5_report.py`. The raw JSON lines are not committed.
- Each figure below comes from one run of every experiment per system on 2026-11-28, with the scripts at `ecc6075`,
  except where a rerun on 2026-11-29, after review, replaced it:
  - **The times through AiiDA** (items 11 and 12). The first run's first stamp came after the job's probe, so the
    probe's time was counted as AiiDA's. The AiiDA experiment was rerun on macOS with the scripts at `dac349f`,
    reusing the first run's work folder, and in the Linux arm64 container at `a3f6981` (`run_container.sh` with
    `aiida` as its offline phase). Every other outcome of these reruns was the first run's: states, exit codes, cache
    hits, energies, volumes, log lines and error lines.
  - **Whether two float32 copies are identical** (item 4). The first run wrote its two copies under different file
    names. The weights step was rerun at `a3f6981`, on macOS and in the Linux arm64 container; the macOS rerun at
    `dac349f` had also rerun it, under the first run's names.
- Earlier runs, made while the harness was being fixed, agree with these; what they showed first is reported where it
  matters (item 3).
- It tests aiida-mlip 0.3.0, the version goldilocks-agent pins (plan, "aiida-core and aiida-mlip versions"), with
  MACE-MP-0's small and medium checkpoints. Which checkpoint is the default is the owner's to confirm (plan, "Spec
  items resolved here"); S5 chose these two because janus-core 0.7.6 defaults to "small" and mace-torch 0.3.12 names
  "medium" its default before 0.3.10.

**Isolation.**
- The janus environments, their uv cache and uv's own Python were installed into a work folder under
  `~/.cache/goldilocks-spikes/s5/`.
- The checkpoints were downloaded there by S5 and passed to MACE as files, so MACE downloaded nothing.
- Every AiiDA experiment made its own profile ("s5") in a fresh folder there, as S2 and S3 did.
- The names and modification times under the owner's `~/.aiida` and `~/.cache/mace` were the same before and after
  each run. Their contents were never read.
- After each AiiDA experiment no daemon or broker of the run was alive.

## Environment

| | macOS | Linux arm64 | Linux amd64 (emulated) |
|---|---|---|---|
| System | macOS 27.2.1, arm64 (Apple M5 Pro, 48 GB) | Debian (python:3.12-slim), aarch64, Docker 29.8.0 on the same Mac (18 CPUs) | the same image without goldilocks-agent's environment, x86_64 under Docker's emulation |
| goldilocks-agent's environment | Python 3.12.13; aiida-core 2.9.4, aiida-mlip 0.3.0 (`uv.lock`) | the same | not installed |
| The separate janus environment | `spikes/S5/janus-env`: janus-core 0.7.6, mace-torch 0.3.12, torch 2.15.0, numpy 1.26.4, typer 0.28.0, ase 3.30.0; uv 0.12.9's CPython 3.12.14 | the same, with torch 2.15.0+cpu; uv 0.13.10's CPython 3.12.16 | the same as Linux arm64 |
| Profile | `verdi presto --use-zeromq`: SQLite, the ZeroMQ broker, presto's `localhost` (`core.local`, `core.direct`; job poll interval 1 s); caching on | the same | none |
| Structures | the 71 elemental crystals of ASE's `dcdft` collection (ase 3.30.0), 1 to 12 atoms per cell | the same | Si only |

## Answers

1. **The separate janus environment installs from its lock** (`spikes/S5/janus-env/uv.lock`, 102 packages):

   | | cold install | from the warm cache | environment | uv cache | uv's Python |
   |---|---|---|---|---|---|
   | macOS | 12.2 s | 0.31 s | 1.07 GB | 1.07 GB | 0.07 GB |
   | Linux arm64 | 15.88 s | 0.41 s | 1.23 GB | 1.23 GB | 0.09 GB |
   | Linux amd64, emulated | 15.32 s | 0.71 s | 1.36 GB | 1.36 GB | 0.11 GB |

   - A cold install had a fresh uv cache and a fresh folder for uv's Python, so Python (23.8 MiB on macOS, 28.1 and
     33.1 MiB in Linux) and every wheel were downloaded, as on the app's first launch (D21.2). The times include the
     downloads, over the owner's network.
   - The first import of what a single point needs (torch, MACE, janus-core's command line) took 20.39 s on macOS,
     because Python compiled the modules; the second took 2.19 s. In Linux: 6.34 s and 2.01 s (arm64), 9.24 s and
     3.81 s (amd64, emulated).
   - Linux gets torch's CPU wheels from PyTorch's own index. uv applies that index only to a direct dependency, so
     the environment lists `torch` itself; without it, uv locked torch from PyPI for Linux too (seen while the
     environment was being written).

2. **A `janus` from the separate environment runs as a localhost AiiDA code, but only if its job clears
   `PYTHONPATH`.**
   - aiida-core 2.9.4's daemon gives its workers a `PYTHONPATH` made of the starting process's whole `sys.path`, and
     puts that Python's folder first on `PATH` (`aiida/engine/daemon/client.py:388-391`, `DaemonClient.get_env`).
     Jobs on localhost inherit both.
   - With the Code's prepend text left as it was, the job's Python imported typer and numpy from goldilocks-agent's
     environment, not its own, and `janus` failed at start-up (`sp-inherited-env`, exit 305).
   - With `unset PYTHONPATH` in the Code's prepend text, every job imported its own packages (each job recorded
     where they came from) and ran.
   - aiida-mlip 0.3.0 itself imports no janus-core. Its modules import aiida, ase, numpy, yaml and click, and
     aiida-workgraph only in its workflow module. janus-core 0.7.6 is in goldilocks-agent's environment only as a
     declared dependency.

3. **aiida-mlip 0.3.0 needs a janus-core below 0.8, held to typer below 0.29.**
   - **janus-core 0.9.9 refuses the command line aiida-mlip 0.3.0 builds:** "Please set the `model` parameter
     explicitly", directly and through a CalcJob (exit 305). aiida-mlip 0.3.0 passes the model's file name inside
     `--calc-kwargs` (`calculations/base.py`); janus-core 0.9.9 wants `--model`.
   - **janus-core 0.7.6's `janus` does not start with typer 0.29.0 or later** ("`Option() got an unexpected keyword
     argument 'click_type'`"). janus-core 0.7.6 allows any typer below 1.0; typer 0.29.0 came out on 2026-11-09.
     Resolved now without a bound, the environment took typer 0.29.3 and failed; typer 0.28.0 works. The
     environment therefore holds typer below 0.29.
   - **goldilocks-agent's own `janus` does not start either:** the workspace lock has typer 0.29.3. The first runs of
     this spike showed it, before the `PYTHONPATH` finding: every job then imported the workspace's typer and failed
     the same way.

4. **MPS cannot load MACE-MP-0's checkpoints as they are released.**
   - Both checkpoints store float64 tensors. mace-torch loads a checkpoint straight onto the device it is given
     (`torch.load(..., map_location=device)`), and MPS cannot hold float64, so loading fails with "Cannot convert a
     MPS Tensor to float64 dtype", in float32 as in float64. The same happened with janus-core 0.9.9 and mace-torch
     0.3.17.
   - A float32 copy, made on the CPU, loads on MPS. On the CPU in float32 it gives the same energy as the original
     and forces within 4e-7 eV/Å (Si's 2x2x2 supercell).
   - **A float32 copy is the same file each time on one platform, but not across platforms.** Written twice under
     the same file name, the two copies were byte-identical, on macOS and in Linux arm64 (2 of 2 checkpoints each).
     macOS's copies had the same size as Linux's but different bytes (torch 2.15.0 against 2.15.0+cpu); which
     records differ was not examined.
   - `torch.save` puts an archive's records under a folder named after the file, so copies under different names
     always differ. The first run wrote its two copies as `-1` and `-2`; they differed only in that folder's name
     (every record's CRC and size were equal, read from the zip directory). Under those names, the two Linux
     containers, arm64 and emulated amd64, wrote identical copies, and macOS wrote the same two copies again a day
     later.
   - So a copy made on the user's machine could be checked against a digest pinned for its platform and file name,
     with these versions of torch and mace-torch; S5 tried no other versions, and only one Mac. A copy made once and
     published could be pinned as well.

5. **float32 against float64, on the 69 crystals the checkpoints cover** (2 of the 71, Po and Rn, are elements
   MACE-MP-0 lacks). Largest differences:

   | checkpoint | settings | single point: energy (meV/atom) | force (meV/Å) | stress (GPa) |
   |---|---|---|---|---|
   | medium | CPU float64 / CPU float32 | 0.0045 | 0.078 | 3.7e-5 |
   | medium | CPU float64 / MPS float32 | 0.0045 | 0.079 | 4.0e-5 |
   | medium | CPU float32 / MPS float32 | 0.0012 | 0.015 | 3.4e-5 |
   | small | CPU float64 / CPU float32 | 0.0048 | 0.079 | 6.0e-5 |
   | small | CPU float64 / MPS float32 | 0.0048 | 0.080 | 6.4e-5 |
   | small | CPU float32 / MPS float32 | 0.00095 | 0.015 | 6.6e-5 |

   - Single points were on each crystal's 2x2x2 supercell (8 to 96 atoms) with every atom moved at random (seeded),
     so that forces are not zero by symmetry.
   - Relaxations of cell and positions started from each cell stretched by 3 %, with janus-core's GeomOpt defaults
     (FrechetCellFilter, LBFGS, 1000 steps), at janus-core's default fmax of 0.1 eV/Å and at 0.01 eV/Å. Unstretched,
     the crystals already meet 0.1 eV/Å and no relaxation moves. The stretch and the tighter fmax are test inputs,
     not proposals for M11.

   | checkpoint | fmax (eV/Å) | settings | volume, median | volume, largest three | energy, largest (meV/atom) |
   |---|---|---|---|---|---|
   | medium | 0.1 | CPU float64 / CPU float32 | 3.2e-5 % | Rb 0.012 %, N 0.0037 %, Li 0.0033 % | 0.0030 |
   | medium | 0.1 | CPU float64 / MPS float32 | 3.1e-5 % | N 0.053 %, Rb 0.019 %, Li 0.0052 % | 0.0040 |
   | medium | 0.01 | CPU float64 / CPU float32 | 3.1e-5 % | **H 24 %**, I 0.16 %, Br 0.15 % | **34** |
   | medium | 0.01 | CPU float64 / MPS float32 | 3.9e-5 % | I 0.18 %, Br 0.18 %, O 0.089 % | 0.011 |
   | small | 0.1 | CPU float64 / CPU float32 | 2.3e-5 % | N 0.43 %, Cs 0.013 %, Rb 0.013 % | 0.016 |
   | small | 0.1 | CPU float64 / MPS float32 | 1.4e-5 % | N 0.33 %, Rb 0.038 %, Cs 0.026 % | 0.0082 |
   | small | 0.01 | CPU float64 / CPU float32 | 3.2e-5 % | O 1.9 %, N 0.069 %, Cl 0.017 % | 0.0064 |
   | small | 0.01 | CPU float64 / MPS float32 | 3.0e-5 % | O 1.2 %, N 0.082 %, He 0.049 % | 0.0040 |

   - **For most crystals the setting makes no visible difference:** the median volume difference is below 5e-5 %
     for every pair. The largest ones are in the molecular crystals: H, N and O, then I, Br and Cl.
   - **The large ones come from float32, not from MPS.** CPU float32 against CPU float64 shows largely the same
     outliers, and the largest one is CPU-only: with the medium checkpoint at fmax 0.01, CPU float32 ended H's
     relaxation in a state 34 meV/atom higher and 24 % larger (14.64 against 11.81 Å³/atom) than CPU float64, while
     MPS float32 ended where CPU float64 did (11.81 Å³/atom).
   - In those crystals the relaxations move far: with the small checkpoint at fmax 0.01, O's cell grew from 20.96 to
     65.3 to 66.5 Å³/atom, depending on the setting. The runs used no dispersion correction (janus-core's default).
   - Convergence agreed in every case (no crystal converged in one setting and not in another). With the small
     checkpoint at fmax 0.01, H did not converge in 1000 steps in any setting; every other relaxation converged.

6. **Speed, single points on Si supercells** (median of 3, seconds; torch used 6 threads on macOS):

   | atoms | medium, CPU float64 | medium, CPU float32 | medium, MPS float32 | small, CPU float64 | small, MPS float32 |
   |---|---|---|---|---|---|
   | 64 | 0.169 | 0.095 | 0.082 | 0.059 | 0.032 |
   | 216 | 0.536 | 0.259 | 0.183 | 0.163 | 0.077 |
   | 512 | 1.253 | 0.570 | 0.387 | 0.382 | 0.165 |
   | 1000 | 3.203 | 1.300 | 0.935 | 0.909 | 0.457 |

   - The relaxations of the small cells (1 to 12 atoms) went the other way: the median relaxation took 0.078 s on
     the CPU in float64 and 0.191 s on MPS (medium, fmax 0.1).
   - In the Linux arm64 container, where torch used 18 threads, the medium checkpoint took 2.586 s on 1,000 atoms in
     float64 and 1.452 s in float32, and 0.265 s and 0.234 s on 64.

7. **Pinned checkpoints work end to end.**
   - Both downloads matched the sha256 and size pinned in `s5_env.py` (2 of 2, each run). GitHub served them from
     `release-assets.githubusercontent.com`.
   - A download is kept only if it matches. Every step that loads a checkpoint first checks the file it loads, and
     refuses it otherwise: an original against its pin, a float32 copy against the sha256 recorded when S5 made it.
     The offline tests cover each refusal.
   - The first run checked only the downloads. In it, the AiiDA experiment, which ran last, hashed the files it used:
     the originals equalled the pins, and the float32 copy equalled the one made in that run, on macOS and in Linux
     arm64.
   - aiida-mlip's `ModelData.from_local` stores the file's sha256 as `model_hash`; it equalled the pin for both nodes
     made from the medium checkpoint.
   - Neither mace-torch nor aiida-mlip checks a digest when it downloads: mace-torch fetches by name into
     `~/.cache/mace` (`mace/calculators/foundations_models.py`, `download_mace_mp_checkpoint`), and aiida-mlip's
     `ModelData.from_uri` fetches any URL (`data/model.py`).
   - A checkpoint is a pickled torch module (a zip archive). mace-torch 0.3.12 sets
     `TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD=1` when it is imported (`mace/__init__.py:5`), so torch unpickles the whole
     module, which can run code. A digest checked before loading guards against running a substituted file, as well
     as checking the download.
   - The mace-mp README gives MACE-MP-0 (a, b, b2, b3) and MACE-MPA-0 the MIT licence, and MACE-OMAT-0, MATPES,
     OMOL and MH the Academic Software License (checked 2026-11-28).

8. **aiida-mlip 0.3.0's CalcJobs run through the daemon** with a clean code and the medium checkpoint (all exit 0):
   single point (CPU float64 and MPS float32 with the copy), relaxation of cell and positions, and descriptors.
   - The single point's energy, read from aiida-mlip's `results_dict`, equals the direct `janus` run's
     (-340.188286 eV) and differs from janus-core's Python API by 3e-8 eV (the text output's precision).
   - The relaxation gave the same volume as the Python API at fmax 0.1 (20.2472 Å³/atom), in 3 steps.
   - **One structure per CalcJob.** `Singlepoint`, `GeomOpt` and `Descriptors` take one `StructureData` (`struct`)
     and write it as one input file (`calculations/base.py`).
   - **The checkpoint is copied into every job's folder** (`mlff.model`, 44 MB for the medium checkpoint;
     `calculations/base.py:323`).
   - **The parsers read results from the remote folder**, not from the retrieved files
     (`parsers/sp_parser.py:100`, `parsers/opt_parser.py:85`), which works only where that folder is on the same
     file system, as on localhost.
   - Two `ModelData` nodes made from the same file have the same hash, so a job with either is a cache hit for the
     other.

9. **Failures, and what the cache does with them.**

   | job | exit | what says so |
   |---|---|---|
   | relaxation cut to 2 steps | **0** | only janus-core's log, stored as `log_output`: "Optimization has not converged after 2 steps", max force 0.154 eV/Å against fmax 0.1 |
   | Po, an element the model lacks | 305 | the job's standard error: "ValueError: 84 is not in list" |
   | MPS with the float64 checkpoint | 305 | "Cannot convert a MPS Tensor to float64 dtype" |
   | janus-core 0.9.9 | 305 | "Please set the `model` parameter explicitly" |
   | environment without the typer bound, or with the daemon's `PYTHONPATH` | 305 | "`Option() got an unexpected keyword argument 'click_type'`" |

   - Exit 305 ("Some output files missing or cannot be read") is aiida-mlip's only exit code for these CalcJobs,
     whatever the cause. The cause is in the job's standard error (`_scheduler-stderr.txt`), which AiiDA retrieves.
   - **aiida-mlip marks no exit code as invalidating the cache** (`calculations/base.py:184`). With caching on (D39),
     both failures repeated were taken from the cache, with exit 305 again, without running: the missing element,
     and the broken environment. The two finished single points repeated were cache hits too.

10. **aiida-mlip does not look at janus's exit status.** In the Linux arm64 container every `janus` run exited 1 after
    writing its results, and every CalcJob that ran it that far still finished with exit 0 (14 of 14, each with
    the error in its standard error).
    - janus-core 0.7.6 tracks its energy use with codecarbon by default and, at the end, reads its own log back as
      YAML (`janus_core/cli/utils.py:204-216`, `carbon_summary`). In the container codecarbon could not name the CPU
      and wrote `cpu_model: -`, which YAML reads as a list item, so janus failed with "ScannerError: sequence entries
      are not allowed here". The same happened with the network on.
    - On macOS and in emulated amd64 the CPU was named and janus exited 0.
    - aiida-mlip's parsers check only that the output files exist (`parsers/base_parser.py`), so a run that fails
      after writing them counts as a success. Whether janus's tracker can be turned off through aiida-mlip's `config`
      input was not tried.

11. **The time AiiDA adds to a short job.** Five single points (64 atoms, medium, CPU float64), one at a time,
    caching off, with a code that runs no probe:

    | localhost poll interval | from submission to the end, median | the job's own commands, median | added, median |
    |---|---|---|---|
    | 1 s (presto's) | 4.10 s | 3.11 s | 0.95 s |
    | 0.1 s | 3.85 s | 3.20 s | 0.61 s |

    - The job's own commands are timed between two stamps that bracket all of them. The added time also holds up to
      0.05 s of the driver's own polling and the start of the first stamp's Python (about 0.02 s on macOS, timed
      separately).
    - The job's own time is almost all start-up: `janus` run directly took 3.01 to 3.57 s (3 runs), and janus-core's
      Python API computed the same single point in 0.17 to 0.18 s once the model was loaded.
    - So with aiida-mlip 0.3.0 a 64-atom single point takes about 4 s, of which the calculation is a few per cent.
      Jobs run side by side were not measured.

12. **Linux.** Everything above that does not need MPS came out the same in the Linux arm64 container: the install,
    the leaked `PYTHONPATH`, the typer bound, janus-core 0.9.9's refusal, the failures and the cached failures.
    - Its numbers, direct runs and CalcJobs ran with no network at all (`--network none`), after a first phase with
      the network installed the environment and fetched the checkpoints.
    - float32 against float64 gave differences of the same size: single points within 0.0045 meV/atom, 0.077 meV/Å
      and 3.6e-5 GPa (medium), and relaxed volumes with medians of 1.8e-5 to 3.1e-5 %. Its outliers differed from the
      Mac's: with the small checkpoint at fmax 0.01, O by 4.7 %; with the medium one, H by 0.20 %.
    - AiiDA added 1.20 s to a short job at presto's poll interval and 0.52 s at 0.1 s; the jobs' own commands took
      2.55 s and 2.57 s, and the whole jobs 3.75 s and 3.08 s (medians of 5).
    - The direct CPU float64 single point gave -340.18828566780985 eV on macOS, in Linux arm64 and in emulated Linux
      amd64, the same to every printed digit.

## Decisions this touches

Checked against the workbench spec and plan; the decisions are the owner's to revisit.

- **D41 (MLIP tools on aiida-mlip and janus-core; only MACE)** is to be revisited "if janus-core cannot run MACE well
  on users' Macs". On the CPU it ran every crystal the checkpoints cover, in float64 and float32. On MPS it runs only
  with a float32 copy of the checkpoint made outside janus-core (item 4), and the first start after an install took
  20 s (item 1). In the Linux arm64 container every janus run exited 1 after writing its results (item 10); that
  is not a Mac. Whether any of this meets the condition is the owner's decision.
  - D41's decision already puts on our tool layer that "a relaxation always reports whether it converged". S5 shows
    that aiida-mlip does not report it, and that janus-core's log does (item 9).
- **D43 (every calculation through AiiDA)** is to be revisited "if aiida-mlip lacks what the five tasks need and cannot
  be extended in time, or AiiDA's overhead makes short steps too slow".
  - aiida-mlip 0.3.0 takes one structure per CalcJob (item 8), so M11's batch pre-screen, "one CalcJob per batch",
    is not available from it as it is. D43's known costs foresee this: what aiida-mlip lacks "waits for it or is
    added by us upstream". Whether it can be added in time was not tested.
  - aiida-mlip 0.3.0 counts a janus run that failed after writing its outputs as a success (item 10), and gives every
    other failure the same exit code (item 9).
  - A 64-atom single point took 3.1 to 4.1 s through AiiDA, of which 0.5 to 1.2 s was AiiDA's (less at a 0.1 s poll
    interval than at presto's 1 s) and 2.6 to 3.2 s the job's own, almost all janus's start-up, against 0.17 to
    0.18 s in a process that keeps the model loaded (items 11 and 12).
  - Whether any of these meets the condition is the owner's decision.
- **D39 (caching on by default)** is to be revisited "if cached results are reused where users expected a fresh run".
  Read literally, the condition is met for aiida-mlip: every failure of these CalcJobs is reused by an identical later
  job, a failure of the environment included (item 9). S2 found aiida-quantumespresso's codes below 400 invalidate the
  cache; that is a property of that plugin's specs, and aiida-mlip has no such code. The plan's resolution, that
  retries after failures turn caching off for themselves, guards retries only. Whether the condition is met is the
  owner's decision.
- **D21 (the app installs its backend with uv on first launch)**: its known cost, "the first launch needs a network
  connection and takes a while (torch and MLIP models are large)", is measured here: about 1.07 GB of environment
  plus as much uv cache for MLIP alone, 12 s to install over the owner's network, and 20 s for the first import.
  Its revisit condition (installs failing often) cannot be judged on one machine.
- **The plan's resolution of D41** ("Spec items resolved here"):
  - "MPS float32 only if S5 shows agreement within the check tolerances": M11's checks and their tolerances do not
    exist yet, so S5 can report the differences (item 5) but cannot say whether they are within tolerance. Each
    tolerance needs its source (AGENTS.md rule 2). The condition stays open.
  - "isolated janus environment if S5 allows": it works, with `PYTHONPATH` cleared by the Code (item 2).
  - "CPU wheels in the container": PyTorch's CPU index, with torch as a direct dependency (item 1).
  - "weights checksummed at first launch": the downloaded checkpoints can be. A float32 copy made at first launch
    could be checked against a digest pinned per platform, which S5 showed for one Mac and one Linux image only
    (item 4).
- **The plan's M11** says "one CalcJob per batch". aiida-mlip 0.3.0 cannot do that (item 8). Claude's reading: M11 as
  written would need a batch CalcJob of our own or upstream, or a newer aiida-mlip, or one CalcJob per structure;
  that departs from the plan's text, which stands until the owner decides otherwise.
- **The plan's "aiida-core and aiida-mlip versions"** and ddmms/goldilocks-workbench#2 (move aiida-mlip up): the janus
  environment cannot move ahead of aiida-mlip, since aiida-mlip 0.3.0's command lines fail with janus-core 0.9.9
  (item 3). numpy below 2 for the whole workspace comes from two declared dependencies that aiida-mlip 0.3.0's
  CalcJobs never import (item 2); the plan's account of that cost stands.

## What this means for M10, M11 and M17

Claude's reading of the results. Where one touches a decision, the owner decides in the milestone's PR.

- **The MLIP code is a localhost Code whose prepend text clears `PYTHONPATH`** (and names its versions, the plan's
  resolution of D39). Without it, every MLIP job imports goldilocks-agent's packages first: here it failed, and with
  other versions it could run with them. The doctor (M5) could run one tiny job and check where its packages came
  from.
- **The janus environment pins typer below 0.29** as well as janus-core 0.7.x, and lives apart from the workspace,
  whose own typer is 0.29.3. The plan's `packages/agent/mlip-env/` (if S5 shows it is needed) and the carried
  `mlip-cli/pyproject.toml` row are where it would go.
- **M11's checks cannot rely on the exit code:**
  - a relaxation that ran out of steps finishes with exit 0, and only the log says it did not converge, so "cell
    relaxation not converged on stress" and "step limit reached" read `log_output` or recompute the forces;
  - every other failure is exit 305, so "species unknown to the model" reads the standard error or checks the
    species before submitting against the model's element list, which mace-torch takes from the checkpoint
    (`atomic_numbers`, `mace/calculators/mace.py:196-197`). Po and Rn are not on it: their errors, "84 is not in list"
    and "86 is not in list", come from mace-torch's lookup in that list (`mace/tools/utils.py:107`). S5 did not read
    the list itself;
  - and exit 0 does not mean janus succeeded (item 10): the check also reads janus's own exit status or standard
    error, which the job's append text could record (not tried).
- **Caching:** an MLIP job that failed is reused by an identical one unless the job turns caching off (D39 above).
- **MPS is a choice with a cost:** a float32 copy per checkpoint (with its digest pinned for macOS, or made once and
  published), float32's path-sensitivity on molecular crystals, and slower relaxations of small cells; faster single
  points from 64 atoms up. The CPU in float64, the plan's default, has none of these.
- **M17's first launch** installs about 1.07 GB for MLIP and its first MLIP job waits about 20 s for Python to compile
  the modules; compiling at install time (uv's `--compile-bytecode`) was not tried.
- **The checkpoint goes into AiiDA's repository and into every job's folder,** 44 MB each time for the medium
  checkpoint; storage policy (M5) covers job folders.
- **M10's image**, if it is built for linux/arm64, meets item 10 on every MLIP job unless janus's carbon tracking is
  turned off or its CPU is named; the image needs no CUDA wheels, since PyTorch's CPU index serves both
  architectures (1.23 GB and 1.36 GB environments).

## Limits

- **One machine.** The Linux runs are containers on the same Mac; linux/amd64 is emulated, so its times are not a
  machine's.
- **Install times include the owner's network** and are single runs.
- **Elemental crystals only.** No compounds, surfaces or molecules; the numbers say nothing about them.
- **Two checkpoints of one family** (MACE-MP-0 small and medium); not MPA-0, OMAT-0 or others.
- **Jobs ran one at a time.** Many MLIP jobs at once on localhost, and peak memory, were not measured.
- **aiida-mlip's molecular dynamics and training CalcJobs** were not run; M11 does not plan them.
- **janus-core 0.8.x was not tried**; aiida-mlip 0.3.0 declares janus-core below 0.8.

## Reproducing

```
caffeinate -i uv run python spikes/S5/s5_experiments.py --out ~/.cache/goldilocks-spikes/s5/results/macos.jsonl
bash spikes/S5/run_container.sh ~/.cache/goldilocks-spikes/s5/results/linux
uv run python spikes/S5/s5_report.py ~/.cache/goldilocks-spikes/s5/results/macos.jsonl \
  ~/.cache/goldilocks-spikes/s5/results/linux/*.jsonl
```
