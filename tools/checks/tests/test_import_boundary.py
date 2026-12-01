"""Tests of tools/checks/import_boundary.py, run on small package trees in a temporary folder, and of its table of
imports between the shared package's units (changes/2026-11-30-layering/plan.md, decisions 4 to 6)."""

import importlib.util
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "import_boundary.py"
REPO = Path(__file__).resolve().parents[3]
SHARED = Path("packages/workbench/src/goldilocks_workbench")
LAYERS = "LAYERS in tools/checks/import_boundary.py"
INSIDE = "a module inside goldilocks_workbench.registry; a form takes only"
NOT_ALL = "from goldilocks_workbench.registry, which is not in its __all__"


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("import_boundary_check", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


CHECK = load()
MODULES = {
    "workbench": "goldilocks_workbench",
    "chat": "goldilocks_chat",
    "ada": "goldilocks_ada",
    "agent": "goldilocks_agent",
}


def run(root: Path) -> subprocess.CompletedProcess[str]:
    """Run the script; it writes nothing to stderr, so anything there is a crash, which would also exit 1."""
    result = subprocess.run([sys.executable, str(SCRIPT), str(root)], capture_output=True, text=True, check=False)
    assert result.stderr == "", result.stderr
    return result


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    """Four empty packages, as in this repository."""
    for folder, module in MODULES.items():
        init = tmp_path / "packages" / folder / "src" / module / "__init__.py"
        init.parent.mkdir(parents=True)
        init.write_text('"""Empty."""\n')
    return tmp_path


def plant(root: Path, folder: str, code: str, name: str = "planted.py", place: str = "src") -> None:
    """Write a file into packages/<folder>/src/<module>, or into packages/<folder>/<place> ("" is the folder itself).
    A file of the shared package goes into its unit ``store``, which has a row in the table and may import no other
    unit, so that only the rule under test can fail."""
    unit = "store" if folder == "workbench" and place == "src" else ""
    path = root / "packages" / folder / place / (MODULES[folder] if place == "src" else "") / unit / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(code)


def test_this_repository_passes() -> None:
    result = run(REPO)
    assert result.returncode == 0, result.stdout
    assert result.stdout.startswith("import-boundary: ok")


def test_empty_packages_pass(tree: Path) -> None:
    result = run(tree)
    assert result.returncode == 0, result.stdout
    assert result.stdout == "import-boundary: ok (4 files)\n"


def test_the_shared_part_importing_agent_code_fails(tree: Path) -> None:
    plant(tree, "workbench", "import goldilocks_agent\n")
    result = run(tree)
    assert result.returncode == 1
    where = "packages/workbench/src/goldilocks_workbench/store/planted.py:1"
    assert f"{where}: goldilocks_workbench imports goldilocks_agent: agent code" in result.stdout


def test_a_clean_file_of_the_shared_package_passes(tree: Path) -> None:
    """The planted files of the other tests fail for the rule they test, not for where they are planted."""
    plant(tree, "workbench", "import json\nfrom goldilocks_workbench import store\n")
    result = run(tree)
    assert result.returncode == 0, result.stdout
    assert result.stdout == "import-boundary: ok (5 files)\n"


@pytest.mark.parametrize("folder", ["workbench", "chat", "ada"])
@pytest.mark.parametrize(
    "code",
    [
        "from goldilocks_agent.runs import start\n",
        "import deepagents\n",
        "import aiida.orm\n",
        "from aiida_quantumespresso.workflows.pw.base import PwBaseWorkChain\n",
        "import aiida_mlip\n",
        "import janus_core\n",
        "from mace.calculators import mace_mp\n",
        "import torch\n",
        "import importlib\nimportlib.import_module('deepagents')\n",
        "__import__('aiida')\n",
        "from importlib import import_module\nimport_module('janus_core.calculations')\n",
        "from importlib import import_module as im\nim('aiida')\n",
        "import importlib as il\nil.import_module('deepagents')\n",
        "import importlib\nimportlib.import_module(name='aiida.orm')\n",
        "__import__(name='torch')\n",
        "from builtins import __import__ as imp\nimp('mace')\n",
        "def f() -> None:\n    import torch\n",
    ],
)
def test_light_packages_importing_heavy_packages_fail(tree: Path, folder: str, code: str) -> None:
    plant(tree, folder, code)
    assert run(tree).returncode == 1


def test_a_heavy_import_in_a_test_file_fails(tree: Path) -> None:
    plant(tree, "chat", "import aiida\n", name="test_planted.py", place="tests")
    result = run(tree)
    assert result.returncode == 1
    assert "packages/chat/tests/test_planted.py:1:" in result.stdout


@pytest.mark.parametrize(
    ("place", "name"), [("", "conftest.py"), ("scripts", "make_data.py"), ("docs/examples", "example.py")]
)
def test_a_heavy_import_outside_src_and_tests_fails(tree: Path, place: str, name: str) -> None:
    plant(tree, "chat", "import aiida\n", name=name, place=place)
    result = run(tree)
    assert result.returncode == 1
    assert f"packages/chat/{place + '/' if place else ''}{name}:1:" in result.stdout


@pytest.mark.parametrize("place", [".venv/lib/python3.12/site-packages", "src/goldilocks_chat/__pycache__"])
def test_hidden_folders_and_pycache_are_skipped(tree: Path, place: str) -> None:
    plant(tree, "chat", "import aiida\n", place=place)
    result = run(tree)
    assert result.returncode == 0, result.stdout
    assert result.stdout == "import-boundary: ok (4 files)\n"


@pytest.mark.parametrize("folder", [".mypy_cache", ".venv", "__pycache__"])
def test_hidden_folders_and_pycache_directly_under_packages_are_skipped(tree: Path, folder: str) -> None:
    planted = tree / "packages" / folder / "planted.py"
    planted.parent.mkdir()
    planted.write_text("import aiida\n")
    result = run(tree)
    assert result.returncode == 0, result.stdout
    assert result.stdout == "import-boundary: ok (4 files)\n"


def test_the_agent_may_import_heavy_packages_and_the_shared_part(tree: Path) -> None:
    plant(tree, "agent", "import aiida.orm\nimport deepagents\nimport janus_core\nimport goldilocks_workbench\n")
    assert run(tree).returncode == 0


def test_ada_may_import_the_shared_part(tree: Path) -> None:
    plant(tree, "ada", "import goldilocks_workbench\nfrom goldilocks_workbench import registry\n")
    assert run(tree).returncode == 0


@pytest.mark.parametrize(
    ("folder", "module"),
    [
        ("workbench", "goldilocks_chat"),
        ("agent", "goldilocks_chat"),
        ("ada", "goldilocks_chat"),
        ("workbench", "goldilocks_ada"),
        ("agent", "goldilocks_ada"),
        ("chat", "goldilocks_ada"),
    ],
)
def test_importing_a_form_that_is_not_a_dependency_fails(tree: Path, folder: str, module: str) -> None:
    plant(tree, folder, f"from {module}.server import app\n")
    result = run(tree)
    assert result.returncode == 1
    unit = "store/" if folder == "workbench" else ""
    where = f"packages/{folder}/src/{MODULES[folder]}/{unit}planted.py:1"
    why = "a form this package does not depend on"
    assert f"{where}: {MODULES[folder]} imports {module}.server: {why}" in result.stdout


@pytest.mark.parametrize("folder", ["workbench", "chat", "ada", "agent"])
@pytest.mark.parametrize("module", ["goldilocks_dft", "goldilocks_core.api"])
def test_importing_goldilocks_dft_fails_everywhere(tree: Path, folder: str, module: str) -> None:
    plant(tree, folder, f"import {module}\n")
    assert run(tree).returncode == 1


def test_relative_imports_and_similar_names_pass(tree: Path) -> None:
    plant(tree, "chat", "from . import planted_two\nimport aiidalab_like\nimport torchvision_like\n")
    assert run(tree).returncode == 0


def test_a_package_folder_without_a_rule_fails(tree: Path) -> None:
    (tree / "packages" / "mcp" / "src" / "goldilocks_mcp").mkdir(parents=True)
    result = run(tree)
    assert result.returncode == 1
    assert "packages/mcp: no import rule" in result.stdout


def test_a_file_that_cannot_be_parsed_fails(tree: Path) -> None:
    plant(tree, "workbench", "def broken(:\n")
    result = run(tree)
    assert result.returncode == 1
    assert "cannot be parsed" in result.stdout


# --- the table of imports between the shared package's units (decisions 4 and 5) --------------------------------------


def put(root: Path, relative: str, code: str) -> None:
    """Write a file of the shared package, at a path under goldilocks_workbench/."""
    path = root / SHARED / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(code)


def test_the_real_table_has_no_problem() -> None:
    assert CHECK.table_problems(CHECK.LAYERS) == []
    assert CHECK.LAYERS["registry"] == {"contracts", "budgets", "validation"}
    assert "dispatch" not in CHECK.LAYERS["registry"]


def test_a_table_with_a_cycle_fails() -> None:
    table = {"__init__": set(), "a": {"b"}, "b": {"c"}, "c": {"a"}}
    assert CHECK.table_problems(table) == ["LAYERS: the table allows a cycle: a -> b -> c -> a"]


def test_a_table_with_an_edge_to_a_unit_without_a_row_fails() -> None:
    assert CHECK.table_problems({"__init__": set(), "a": {"nowhere"}}) == [
        "LAYERS: a may import nowhere, which has no row"
    ]


def test_a_table_without_a_row_for_the_package_s_init_fails() -> None:
    assert CHECK.table_problems({"a": set()}) == ["LAYERS: no row for the package's own __init__.py ('__init__')"]


@pytest.mark.parametrize(
    "code",
    [
        "from goldilocks_workbench.dispatch.call import dispatch\n",
        "import goldilocks_workbench.dispatch\n",
        "import goldilocks_workbench.dispatch.call as c\n",
        "from goldilocks_workbench.dispatch import call\n",
        "from goldilocks_workbench import dispatch\n",
        "from goldilocks_workbench import contracts, dispatch as d\n",
        "from ..dispatch import call\n",
        "from .. import dispatch\n",
        "from ..dispatch.call import dispatch\n",
        "def f() -> None:\n    from goldilocks_workbench import dispatch\n",
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from goldilocks_workbench.dispatch import call\n",
        "import importlib\nimportlib.import_module('goldilocks_workbench.dispatch')\n",
        "import importlib\nimportlib.import_module('.dispatch', 'goldilocks_workbench')\n",
        "import importlib\nimportlib.import_module('.call', package='goldilocks_workbench.dispatch')\n",
        "from importlib import import_module as im\nim(name='goldilocks_workbench.dispatch.call')\n",
        "__import__('goldilocks_workbench.dispatch')\n",
    ],
)
def test_the_registry_importing_the_dispatch_path_fails_by_any_import(tree: Path, code: str) -> None:
    put(tree, "registry/spec.py", code)
    result = run(tree)
    assert result.returncode == 1
    assert f"{SHARED}/registry/spec.py:" in result.stdout
    assert "goldilocks_workbench.registry imports goldilocks_workbench.dispatch" in result.stdout
    assert f"not in the row of registry ({LAYERS}" in result.stdout


def test_imports_the_table_allows_pass(tree: Path) -> None:
    put(
        tree,
        "registry/spec.py",
        "import goldilocks_workbench\nfrom goldilocks_workbench import contracts\n"
        "from goldilocks_workbench.validation import check_arguments\nfrom ..budgets import load_budgets\n"
        "from . import side_effects\nfrom .side_effects import SideEffect\n"
        "import goldilocks_workbench.registry.profile\n",
    )
    put(
        tree, "dispatch/call.py", "from goldilocks_workbench.registry import Registry\nfrom .store import ResultStore\n"
    )
    put(tree, "dispatch/store.py", "from goldilocks_workbench.dispatch.store import REFERENCE\n")
    result = run(tree)
    assert result.returncode == 0, result.stdout


def test_a_module_named_like_another_unit_is_not_that_unit(tree: Path) -> None:
    """dispatch/store.py belongs to unit dispatch, so its import of unit store is checked against dispatch's row."""
    put(tree, "dispatch/store.py", "from goldilocks_workbench.store import open_database\n")
    result = run(tree)
    assert result.returncode == 1
    assert (
        "goldilocks_workbench.dispatch imports goldilocks_workbench.store: not in the row of dispatch" in result.stdout
    )


@pytest.mark.parametrize(
    ("code", "allowed"),
    [
        ("from ....registry import ToolModule\n", True),
        ("from ...registry import ToolModule\n", True),
        ("from ....dispatch import call\n", False),
        ("from .... import server\n", False),
    ],
)
def test_relative_imports_are_resolved_at_any_depth(tree: Path, code: str, allowed: bool) -> None:
    """In modules/tool/sub/x.py, four dots name goldilocks_workbench and three name goldilocks_workbench.modules."""
    put(tree, "modules/tool/sub/x.py", code)
    result = run(tree)
    assert result.returncode == (0 if allowed else 1), result.stdout
    if not allowed:
        assert "goldilocks_workbench.modules imports" in result.stdout


@pytest.mark.parametrize(
    ("relative", "code", "allowed"),
    [
        ("registry/__init__.py", "from .spec import Form\nfrom . import spec\n", True),
        ("modules/finder/__init__.py", "from .. import registry\nfrom ...registry import Registry\n", True),
        ("registry/__init__.py", "from ..dispatch import call\n", False),
    ],
)
def test_an_init_s_relative_imports_are_resolved_against_its_own_package(
    tree: Path, relative: str, code: str, allowed: bool
) -> None:
    put(tree, relative, code)
    result = run(tree)
    assert result.returncode == (0 if allowed else 1), result.stdout
    if not allowed:
        assert "goldilocks_workbench.registry imports goldilocks_workbench.dispatch" in result.stdout


@pytest.mark.parametrize("code", ["from ... import dispatch\n", "from ...x import y\n"])
def test_a_relative_import_past_the_package_fails(tree: Path, code: str) -> None:
    put(tree, "registry/spec.py", code)
    result = run(tree)
    assert result.returncode == 1
    assert f"{SHARED}/registry/spec.py:1: a relative import past goldilocks_workbench" in result.stdout


@pytest.mark.parametrize(
    "code",
    [
        "from goldilocks_workbench import nothing_here\n",
        "import goldilocks_workbench.nothing_here\n",
        "from goldilocks_workbench import *\n",
    ],
)
def test_an_import_of_a_name_that_is_no_unit_fails(tree: Path, code: str) -> None:
    put(tree, "registry/spec.py", code)
    result = run(tree)
    assert result.returncode == 1
    assert "is no unit of goldilocks_workbench" in result.stdout


@pytest.mark.parametrize(
    "code",
    [
        "import importlib\nname = 'x'\nimportlib.import_module(name)\n",
        "import importlib\nname = 'x'\nimportlib.import_module('.call', package=name)\n",
        "name = 'x'\n__import__(name)\n",
    ],
)
def test_a_dynamic_import_that_cannot_be_read_fails_in_the_shared_package(tree: Path, code: str) -> None:
    put(tree, "registry/spec.py", code)
    result = run(tree)
    assert result.returncode == 1
    assert "that is not a literal; the table cannot be checked" in result.stdout


def test_a_dynamic_import_with_a_leading_dot_past_the_package_fails(tree: Path) -> None:
    put(tree, "registry/spec.py", "import importlib\nimportlib.import_module('...x', package='goldilocks_workbench')\n")
    result = run(tree)
    assert result.returncode == 1
    assert "import_module('...x', 'goldilocks_workbench') goes past the top package" in result.stdout


def test_a_dynamic_import_that_cannot_be_read_is_not_a_problem_elsewhere(tree: Path) -> None:
    plant(tree, "chat", "import importlib\nname = 'x'\nimportlib.import_module(name)\n")
    plant(tree, "workbench", "import importlib\nname = 'x'\nimportlib.import_module(name)\n", place="tests")
    assert run(tree).returncode == 0


def test_a_leading_dot_against_a_literal_package_is_resolved_for_every_rule(tree: Path) -> None:
    plant(tree, "chat", "import importlib\nimportlib.import_module('.orm', package='aiida')\n")
    result = run(tree)
    assert result.returncode == 1
    assert "goldilocks_chat imports aiida.orm: AiiDA" in result.stdout


@pytest.mark.parametrize("relative", ["newpart/x.py", "newpart/__init__.py", "extra.py"])
def test_a_unit_without_a_row_fails(tree: Path, relative: str) -> None:
    put(tree, relative, '"""A new unit."""\n')
    result = run(tree)
    assert result.returncode == 1
    unit = relative.split("/")[0].removesuffix(".py")
    assert f"{SHARED}/{unit}: no row in the table of imports between the shared package's units" in result.stdout


@pytest.mark.parametrize("relative", ["__pycache__/x.py", ".hidden/x.py", "data.toml", "store/data.json"])
def test_caches_hidden_folders_and_other_files_are_not_units(tree: Path, relative: str) -> None:
    put(tree, relative, "import goldilocks_workbench.server\n")
    assert run(tree).returncode == 0


def test_a_unit_not_built_yet_has_its_row(tree: Path) -> None:
    put(tree, "dft_client/client.py", "from goldilocks_workbench.contracts import ErrorEnvelope\n")
    assert run(tree).returncode == 0
    put(tree, "dft_client/client.py", "from goldilocks_workbench.registry import Registry\n")
    result = run(tree)
    assert result.returncode == 1
    assert "not in the row of dft_client" in result.stdout


def test_a_tool_module_may_use_the_pause_protocol_and_not_the_server(tree: Path) -> None:
    put(tree, "modules/finder/tools.py", "from goldilocks_workbench.pauses import CHOOSE, pause\n")
    assert run(tree).returncode == 0
    put(tree, "modules/finder/tools.py", "from goldilocks_workbench.server import create_app\n")
    result = run(tree)
    assert result.returncode == 1
    assert (
        "goldilocks_workbench.modules imports goldilocks_workbench.server: not in the row of modules" in result.stdout
    )


def test_the_shared_package_s_tests_are_not_bound_by_the_table(tree: Path) -> None:
    code = "from goldilocks_workbench.dispatch.call import dispatch\nfrom goldilocks_workbench import nothing_here\n"
    plant(tree, "workbench", code, "test_x.py", "tests")
    assert run(tree).returncode == 0


def test_the_package_s_init_may_import_no_unit(tree: Path) -> None:
    put(tree, "__init__.py", "from goldilocks_workbench import registry\n")
    result = run(tree)
    assert result.returncode == 1
    assert "goldilocks_workbench imports goldilocks_workbench.registry: not in the row of __init__" in result.stdout


# --- the forms take only names in a unit's __all__ (decision 6) ------------------------------------------------------


@pytest.fixture
def shared(tree: Path) -> Path:
    """A registry unit that exports Profile and catalogue (also the name of one of its modules), and budgets.py."""
    put(tree, "registry/__init__.py", '_hidden = 1\n__all__ = ["Profile", "catalogue"]\n')
    put(tree, "registry/profile.py", "class Profile: ...\n")
    put(tree, "registry/catalogue.py", "def catalogue() -> None: ...\n")
    put(tree, "budgets.py", "def load_budgets() -> None: ...\n")
    return tree


@pytest.mark.parametrize("folder", ["chat", "ada", "agent"])
@pytest.mark.parametrize(
    ("code", "expected"),
    [
        (
            "from goldilocks_workbench.registry.profile import Profile\n",
            f"imports goldilocks_workbench.registry.profile, {INSIDE}",
        ),
        (
            "import goldilocks_workbench.registry.profile\n",
            f"imports goldilocks_workbench.registry.profile, {INSIDE}",
        ),
        (
            "import goldilocks_workbench.registry.profile as p\n",
            f"imports goldilocks_workbench.registry.profile, {INSIDE}",
        ),
        (
            "from goldilocks_workbench.registry.catalogue import catalogue\n",
            f"imports goldilocks_workbench.registry.catalogue, {INSIDE}",
        ),
        (
            "import importlib\nimportlib.import_module('goldilocks_workbench.registry.profile')\n",
            f"imports goldilocks_workbench.registry.profile, {INSIDE}",
        ),
        (
            "from goldilocks_workbench.registry import profile\n",
            f"from goldilocks_workbench.registry import takes 'profile' {NOT_ALL}",
        ),
        (
            "from goldilocks_workbench.registry import _hidden\n",
            f"from goldilocks_workbench.registry import takes '_hidden' {NOT_ALL}",
        ),
        (
            "from goldilocks_workbench import registry\nregistry.profile.Profile\n",
            f"registry.profile takes 'profile' {NOT_ALL}",
        ),
        (
            "from goldilocks_workbench import registry as reg\nreg.profile.Profile\n",
            f"reg.profile takes 'profile' {NOT_ALL}",
        ),
        (
            "import goldilocks_workbench.registry as r\nr.profile\n",
            f"r.profile takes 'profile' {NOT_ALL}",
        ),
        (
            "import goldilocks_workbench\ngoldilocks_workbench.registry.profile\n",
            f"goldilocks_workbench.registry.profile takes 'profile' {NOT_ALL}",
        ),
        (
            "import goldilocks_workbench.registry\ngoldilocks_workbench.registry.profile.Profile\n",
            f"goldilocks_workbench.registry.profile takes 'profile' {NOT_ALL}",
        ),
    ],
)
def test_a_form_taking_a_name_outside_a_unit_s_all_fails(shared: Path, folder: str, code: str, expected: str) -> None:
    plant(shared, folder, code)
    result = run(shared)
    assert result.returncode == 1
    assert f"packages/{folder}/src/{MODULES[folder]}/planted.py:" in result.stdout
    assert expected in result.stdout, result.stdout


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        (
            "from goldilocks_workbench import nothing_here\n",
            "imports 'nothing_here' from goldilocks_workbench, which is no unit",
        ),
        (
            "import goldilocks_workbench.nothing_here\n",
            "imports goldilocks_workbench.nothing_here: 'nothing_here' is no unit",
        ),
        (
            "import goldilocks_workbench\ngoldilocks_workbench.nothing_here\n",
            "'nothing_here' is no unit of goldilocks_workbench",
        ),
    ],
)
def test_a_form_naming_no_unit_fails(shared: Path, code: str, expected: str) -> None:
    plant(shared, "chat", code)
    result = run(shared)
    assert result.returncode == 1
    assert expected in result.stdout, result.stdout


def test_a_module_inside_a_unit_without_init_is_inside_it(shared: Path) -> None:
    put(shared, "dft_client/client.py", "class Client: ...\n")
    plant(shared, "chat", "from goldilocks_workbench.dft_client.client import Client\n")
    result = run(shared)
    assert result.returncode == 1
    assert (
        "imports goldilocks_workbench.dft_client.client, a module inside goldilocks_workbench.dft_client"
        in result.stdout
    )


@pytest.mark.parametrize(
    "code",
    [
        "from goldilocks_workbench.registry import Profile, catalogue\n",
        "from goldilocks_workbench import registry\nregistry.Profile\nregistry.catalogue()\nregistry.__name__\n",
        "import goldilocks_workbench.registry as r\nr.Profile\n",
        "import goldilocks_workbench\ngoldilocks_workbench.registry.Profile\ngoldilocks_workbench.__path__\n",
        "from goldilocks_workbench.budgets import load_budgets\nimport goldilocks_workbench.budgets\n",
        "from goldilocks_workbench import budgets\nbudgets.load_budgets()\n",
        "import importlib\nimportlib.import_module('goldilocks_workbench.registry')\n",
    ],
)
def test_a_form_taking_names_a_unit_exports_passes(shared: Path, code: str) -> None:
    plant(shared, "chat", code)
    result = run(shared)
    assert result.returncode == 0, result.stdout


def test_an_annotated_all_counts(shared: Path) -> None:
    put(shared, "registry/__init__.py", '__all__: list[str] = ["Profile"]\n')
    plant(shared, "chat", "from goldilocks_workbench.registry import Profile\n")
    assert run(shared).returncode == 0


def test_the_rule_binds_a_form_s_tests_too(shared: Path) -> None:
    plant(shared, "ada", "from goldilocks_workbench.registry.profile import Profile\n", "test_x.py", "tests")
    result = run(shared)
    assert result.returncode == 1
    assert f"packages/ada/tests/test_x.py:1: imports goldilocks_workbench.registry.profile, {INSIDE}" in result.stdout


@pytest.mark.parametrize(
    "exports",
    [
        'sorted(["Profile"])',
        '["Profile"] + []',
        "names",
        '["Profile", names[0]]',
        '["Profile"]\n__all__ += ["Spec"]',
        '["Profile"]\n__all__.append("Spec")',
        '["Spec"]\n__all__ = ["Profile"]',
        '["Profile"]\nif names:\n    __all__ = ["Profile", "Spec"]',
    ],
)
def test_a_unit_whose_all_is_not_one_unchanged_literal_exports_nothing(shared: Path, exports: str) -> None:
    put(shared, "registry/__init__.py", f'names = ["Profile"]\n__all__ = {exports}\n')
    plant(shared, "chat", "from goldilocks_workbench.registry import Profile\n")
    result = run(shared)
    assert result.returncode == 1
    assert f"takes 'Profile' {NOT_ALL}" in result.stdout


@pytest.mark.parametrize("relative", ["budgets.py", "__init__.py"])
def test_a_name_exported_by_a_module_unit_and_a_package_fails(shared: Path, relative: str) -> None:
    put(shared, relative, '__all__ = ["Profile"]\n')
    result = run(shared)
    assert result.returncode == 1
    assert "'Profile' is exported by" in result.stdout and "registry; each name has one home" in result.stdout


def test_a_name_exported_by_two_units_fails(shared: Path) -> None:
    put(shared, "dispatch/__init__.py", '__all__ = ["Profile"]\n')
    result = run(shared)
    assert result.returncode == 1
    assert f"{SHARED}: 'Profile' is exported by dispatch and registry; each name has one home" in result.stdout
