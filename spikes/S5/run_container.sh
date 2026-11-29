#!/bin/bash
# Builds S5's Linux images and runs its experiments in them. Results go to a folder outside the repository.
# - linux/arm64 (native on an Apple-silicon Mac), in two phases that share a Docker volume as the work folder: first,
#   with the network, the janus environment and the checkpoints; then, with no network at all, the numbers, the direct
#   runs and aiida-mlip's CalcJobs.
# - linux/amd64 (emulated on such a Mac), without goldilocks-agent's environment: the janus environment, the
#   checkpoints and the direct runs only. Its times are an emulator's, not a machine's.
# Usage: bash spikes/S5/run_container.sh [results folder] [experiments of the offline phase]
# Given the second argument (for example "aiida"), the linux/arm64 offline phase runs only those experiments and
# linux/amd64 is left out.
set -euo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
out="${1:-$HOME/.cache/goldilocks-spikes/s5/results/linux-$(date +%Y%m%d-%H%M%S)}"
offline="${2:-numerics,cli,aiida}"
mkdir -p "$out"
run="python spikes/S5/s5_experiments.py --work /work"

docker build -t goldilocks-s5 -f "$root/spikes/S5/Dockerfile" "$root"
docker volume rm goldilocks-s5-work >/dev/null 2>&1 || true
docker run --rm -v goldilocks-s5-work:/work -v "$out":/out goldilocks-s5 \
  $run --only env,weights --out /out/linux-arm64-online.jsonl
docker run --rm --network none -v goldilocks-s5-work:/work -v "$out":/out goldilocks-s5 \
  $run --only "$offline" --out /out/linux-arm64-offline.jsonl
docker volume rm goldilocks-s5-work >/dev/null
if [ -n "${2:-}" ]; then
  echo "results: $out"
  exit 0
fi

docker build --platform linux/amd64 --build-arg WORKSPACE=0 -t goldilocks-s5-amd64 -f "$root/spikes/S5/Dockerfile" "$root"
docker volume rm goldilocks-s5-work-amd64 >/dev/null 2>&1 || true
docker run --rm --platform linux/amd64 -v goldilocks-s5-work-amd64:/work -v "$out":/out goldilocks-s5-amd64 \
  $run --only env,weights,cli --out /out/linux-amd64.jsonl
docker volume rm goldilocks-s5-work-amd64 >/dev/null
echo "results: $out"
