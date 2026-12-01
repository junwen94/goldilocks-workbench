"""The shared package imports whichever of its units is imported first (changes/2026-11-30-layering/plan.md, Proof).

Until the layering change, the registry and the dispatch path imported each other, and the package imported only
while ``dispatch/__init__.py`` left ``dispatch.langchain`` out. Each case starts a fresh interpreter, imports one unit
first and then every module of the package, so that an import cycle between modules, which
``tools/checks/import_boundary.py``'s table cannot see inside a unit, fails here.
"""

import subprocess
import sys
from pathlib import Path

import pytest

import goldilocks_workbench

SOURCE = Path(goldilocks_workbench.__file__).parent
UNITS = sorted(
    [p.name for p in SOURCE.iterdir() if p.is_dir() and (p / "__init__.py").is_file()]
    + [p.stem for p in SOURCE.glob("*.py") if p.name != "__init__.py"]
)
EVERY_MODULE = """
import importlib, pkgutil, sys
importlib.import_module(sys.argv[1])
import goldilocks_workbench
for found in pkgutil.walk_packages(goldilocks_workbench.__path__, "goldilocks_workbench."):
    importlib.import_module(found.name)
"""


def test_the_units_are_found() -> None:
    assert {"budgets", "contracts", "dispatch", "pauses", "registry", "server", "validation"} <= set(UNITS)


@pytest.mark.parametrize("unit", UNITS)
def test_the_package_imports_with_any_unit_first(unit: str) -> None:
    result = subprocess.run(
        [sys.executable, "-I", "-c", EVERY_MODULE, f"goldilocks_workbench.{unit}"],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr


def test_the_dispatch_path_exports_its_langchain_tools() -> None:
    """The line whose absence kept the package importing (intent, Problem) is now the package's own."""
    from goldilocks_workbench.dispatch import RegistryTool, langchain_tools, tool_node

    assert callable(langchain_tools) and callable(tool_node) and isinstance(RegistryTool, type)
