# S5 in a Linux container (workbench plan, "S5 aiida-mlip with MACE"): goldilocks-agent's locked environment on
# Debian with Python 3.12, for aiida-mlip's CalcJobs; the separate janus environment is installed at run time by
# s5_experiments.py, from spikes/S5/janus-env's lock (CPU wheels of torch on Linux), so that its install is measured.
# With WORKSPACE=0 (the linux/amd64 image) goldilocks-agent's environment is left out, and only the experiments that
# need no AiiDA run. Build from the repository root: bash spikes/S5/run_container.sh
FROM python:3.12-slim
ARG WORKSPACE=1
# As S2's image: a compiler for pycifrw, which has no wheel for Linux arm64 and Python 3.12, and procps, without
# which AiiDA's core.direct scheduler reports every job as finished at once (S2); git, with which uv installs
# aiida-mlip from its git source (plan, "aiida-core and aiida-mlip versions").
RUN apt-get update && apt-get install -y --no-install-recommends gcc libc6-dev procps git && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir "uv>=0.12.9,<0.14"
WORKDIR /repo
COPY pyproject.toml uv.lock .python-version ./
COPY packages packages
RUN if [ "$WORKSPACE" = 1 ]; then uv sync --locked --all-packages --python /usr/local/bin/python3.12; fi
COPY spikes/S5 spikes/S5
ENV PATH="/repo/.venv/bin:${PATH}" GOLDILOCKS_SPIKES_CACHE=/tmp/goldilocks-spikes
CMD ["python", "spikes/S5/s5_experiments.py", "--work", "/work", "--out", "/out/linux.jsonl"]
