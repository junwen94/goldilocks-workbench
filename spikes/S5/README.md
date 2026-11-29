# S5: aiida-mlip with MACE

The fifth spike of the workbench plan ([`plan.md`](../../changes/2026-11-25-workbench/plan.md), "S5"). It gates M11
(MLIP through aiida-mlip, task 3). Result:
[`S5-aiida-mlip-mace.md`](../../changes/2026-11-25-workbench/spikes/S5-aiida-mlip-mace.md).

It tests aiida-mlip 0.3.0, the version goldilocks-agent pinned when S5 ran, with MACE: the install on macOS arm64 and in
Linux containers, a `janus` executable from a separate environment as a localhost AiiDA code, MPS in float32 against
the CPU in float64, and pinned checkpoints. Since 2026-11-29 goldilocks-agent takes aiida-mlip from its main branch
(plan, "aiida-core and aiida-mlip versions"), so the AiiDA experiments run from a later checkout use that version, not
0.3.0. To repeat them as S5 ran them, check out main at `9b4c07f`, which still pins 0.3.0.

## Isolation

- The separate janus environment, the uv cache and uv's own Python are installed into a work folder under
  `~/.cache/goldilocks-spikes/s5/`, never into the repository or goldilocks-agent's environment.
- The MACE checkpoints are downloaded there by S5 and kept only if their sha256 and size are the pinned ones. Every
  step that loads a checkpoint first checks the file it loads, and refuses it otherwise. S5 pins no float32 copy,
  whose bytes differ between macOS and Linux; a copy is checked against the sha256 recorded when S5 made it. The
  checkpoints are passed to MACE as files, so MACE never downloads anything into `~/.cache/mace`.
- Every AiiDA experiment makes its own profile ("s5") in a fresh folder there, as S2 and S3 do.
- The driver compares the names and modification times under `~/.aiida` and `~/.cache/mace` before and after each
  run, never the files' contents.

## Files

- `janus-env/pyproject.toml`, `janus-env/uv.lock`: the separate janus environment (janus-core 0.7.6 with MACE; CPU
  wheels of torch on Linux). Not a member of the workspace.
- `s5_env.py` (standard library only): the work folder, uv installs, the checkpoints and their float32 copies, AiiDA
  profiles, snapshots of `~/.aiida` and `~/.cache/mace`.
- `s5_float32.py`, `s5_numerics.py`: run in the janus environment's own Python, since they import torch and MACE.
  The first writes a float32 copy of a checkpoint; the second computes the numbers on ASE's `dcdft` collection.
- `s5_inside.py`: aiida-mlip's CalcJobs through the daemon, under a run's `AIIDA_PATH`.
- `s5_experiments.py`: the driver. Its docstring lists the experiments.
- `s5_report.py`: the tables for the result.
- `Dockerfile`, `Dockerfile.dockerignore`, `run_container.sh`: the same in Linux. In the linux/arm64 container the
  numbers and the CalcJobs run with no network at all. linux/amd64 runs only the install and direct runs, emulated.
- `test_s5.py`: offline tests. The check runs them; they need no AiiDA profile, torch, MACE or network.

## Running it

```
caffeinate -i uv run python spikes/S5/s5_experiments.py --out ~/.cache/goldilocks-spikes/s5/results/macos.jsonl
bash spikes/S5/run_container.sh ~/.cache/goldilocks-spikes/s5/results/linux
uv run python spikes/S5/s5_report.py ~/.cache/goldilocks-spikes/s5/results/macos.jsonl \
  ~/.cache/goldilocks-spikes/s5/results/linux/*.jsonl
```

`--only env,weights` runs some experiments; `--work DIR` reuses a work folder with the environments and checkpoints.
`bash spikes/S5/run_container.sh DIR aiida` runs only the AiiDA experiment in the offline phase, and leaves out
linux/amd64.
