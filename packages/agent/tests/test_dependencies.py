"""aiida-mlip, from its main branch, loads with the locked aiida-core.

aiida-mlip comes from a pinned commit of its main branch until a release supports aiida-core 2.9 (the comment on the
dependency in packages/agent/pyproject.toml). These tests fail if a new lock breaks its calculations (the phonon
calculation included), its data types, or its workgraph workflow, which aiida-mlip 0.3.0 could not import with
aiida-core 2.9.
"""

import os
import subprocess
import sys
from pathlib import Path

CALCULATIONS = ["mlip.sp", "mlip.ph", "mlip.opt", "mlip.md", "mlip.train", "mlip.descriptors"]
DATA = ["mlip.modeldata", "mlip.config"]

LOAD = f"""
from aiida.plugins import CalculationFactory, DataFactory
for name in {CALCULATIONS!r}:
    CalculationFactory(name)
for name in {DATA!r}:
    DataFactory(name)
"""

WORKGRAPH = """
from aiida import load_profile
load_profile()
import aiida_mlip.workflows.ht_workgraph
"""


def run(code: list[str], aiida_path: Path) -> subprocess.CompletedProcess[str]:
    # Importing aiida creates a configuration folder; AIIDA_PATH keeps it out of the home folder.
    environment = {**os.environ, "AIIDA_PATH": str(aiida_path)}
    return subprocess.run(
        [sys.executable, *code], env=environment, capture_output=True, text=True, check=False, timeout=300
    )


def test_the_aiida_mlip_calculations_and_data_types_load(tmp_path: Path) -> None:
    result = run(["-c", LOAD], tmp_path)
    assert result.returncode == 0, result.stderr


def test_the_aiida_mlip_workgraph_workflow_imports_with_a_profile(tmp_path: Path) -> None:
    """aiida-workgraph 0.9.0 reads the AiiDA configuration when it is imported, so the workflow needs a profile."""
    presto = run(["-m", "aiida", "presto", "--profile-name", "deps", "--non-interactive"], tmp_path)
    assert presto.returncode == 0, presto.stderr
    result = run(["-c", WORKGRAPH], tmp_path)
    assert result.returncode == 0, result.stderr
