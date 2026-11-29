"""Tests of tools/new_module.py, the module scaffold (plan, M1; hook 14). Files are written under a temporary root
that copies the three module lists; the repository is never touched."""

import importlib.util
import shutil
import sys
from pathlib import Path
from types import ModuleType

import pytest

from goldilocks_workbench.registry import Form, Registry, ToolModule

REPO = Path(__file__).resolve().parents[3]
LISTS = (
    "packages/workbench/src/goldilocks_workbench/modules/__init__.py",
    "packages/agent/src/goldilocks_agent/modules.py",
    "packages/ada/src/goldilocks_ada/modules.py",
)


def load(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


SCAFFOLD = load("new_module_tool", REPO / "tools" / "new_module.py")
GATE = load("examples_offline_for_scaffold", REPO / "tools" / "checks" / "examples_offline.py")


@pytest.fixture
def root(tmp_path: Path) -> Path:
    for relative in LISTS:
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO / relative, target)
    return tmp_path


def built(files: dict[Path, str], name: str, package_import: str) -> ToolModule:
    """The module the scaffold wrote, loaded from its files: tools.py as it is, __init__.py with its import of
    tools.py pointed at the loaded copy."""
    for path, text in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    [tools_path] = [path for path in files if path.name == "tools.py"]
    [init_path] = [path for path in files if path.name == "__init__.py" and path.parent.name == name]
    tools = load(f"scaffolded_{name}_tools", tools_path)
    source = files[init_path].replace(f"from {package_import}.tools import DESCRIBE", "DESCRIBE = TOOLS.DESCRIBE")
    namespace: dict[str, object] = {"TOOLS": tools}
    exec(compile(source, str(init_path), "exec"), namespace)
    module = namespace["MODULE"]
    assert isinstance(module, ToolModule)
    return module


@pytest.mark.parametrize(
    ("package", "folder", "package_import", "forms"),
    [
        ("workbench", "goldilocks_workbench/modules/finder", "goldilocks_workbench.modules.finder", frozenset(Form)),
        ("agent", "goldilocks_agent/finder", "goldilocks_agent.finder", frozenset({Form.AGENT})),
        ("ada", "goldilocks_ada/finder", "goldilocks_ada.finder", frozenset({Form.ADA})),
    ],
)
def test_the_template_registers_and_passes_the_offline_gate(
    root: Path, package: str, folder: str, package_import: str, forms: frozenset[Form]
) -> None:
    default_forms = SCAFFOLD.PACKAGES[package].forms
    files = SCAFFOLD.plan(root, package, "finder", "Finder", default_forms)
    written = {path.relative_to(root).as_posix() for path in files}
    distribution_folder = SCAFFOLD.PACKAGES[package].folder
    assert f"packages/{distribution_folder}/src/{folder}/tools.py" in written
    assert f"packages/{distribution_folder}/tests/test_module_finder.py" in written
    module = built(files, "finder", package_import)
    assert module.forms == forms and [tool.id for tool in module.tools] == ["finder:describe"]
    Registry([module])
    problems, examples = GATE.check([module])
    assert problems == [] and examples == 1
    for path, text in files.items():
        compile(text, str(path), "exec")


def test_the_module_joins_its_package_s_list_and_nothing_else_changes(root: Path) -> None:
    files = SCAFFOLD.plan(root, "agent", "aiida", "AiiDA", ["agent"])
    list_file = root / "packages/agent/src/goldilocks_agent/modules.py"
    original = list_file.read_text()
    updated = files[list_file]
    assert "from goldilocks_agent.aiida import MODULE as AIIDA_MODULE" in updated
    assert "MODULES: tuple[ToolModule, ...] = (AIIDA_MODULE,)" in updated
    assert updated.replace("from goldilocks_agent.aiida import MODULE as AIIDA_MODULE\n\n", "").replace(
        "(AIIDA_MODULE,)", "()"
    ) == original.replace("\n\nMODULES", "\nMODULES")
    assert all("dispatch" not in path.as_posix() for path in files)


def test_entries_are_appended_and_long_lists_wrapped() -> None:
    text = "from x import ToolModule\n\nMODULES: tuple[ToolModule, ...] = (A_MODULE, B_MODULE)\n"
    assert "= (A_MODULE, B_MODULE, C_MODULE)\n" in SCAFFOLD.with_entry(text, "pkg.c", "c")
    many = ", ".join(f"MODULE_NUMBER_{n}" for n in range(8))
    wrapped = SCAFFOLD.with_entry(f"MODULES: tuple[ToolModule, ...] = ({many})\n", "pkg.extra", "extra")
    assert wrapped.splitlines()[-1] == ")" and "    EXTRA_MODULE," in wrapped
    assert SCAFFOLD.with_entry(wrapped, "pkg.more", "more").count("_MODULE,") == 2
    with pytest.raises(ValueError, match="already listed"):
        SCAFFOLD.with_entry(wrapped, "pkg.extra", "extra")
    with pytest.raises(ValueError, match="has no 'MODULES"):
        SCAFFOLD.with_entry("MODULES = []\n", "pkg.x", "x")


@pytest.mark.parametrize(
    ("package", "name", "title", "forms", "problem"),
    [
        ("tools", "finder", "Finder", ["chat"], "the package is one of"),
        ("workbench", "Finder", "Finder", ["chat"], "lower-case letters"),
        ("workbench", "class", "Finder", ["chat"], "not a Python keyword"),
        ("workbench", "finder", 'Say "hi"', ["chat"], "no double quote"),
        ("agent", "finder", "Finder", ["chat"], "goldilocks-agent can be offered by agent only"),
        ("workbench", "finder", "Finder", [], "can be offered by"),
    ],
)
def test_a_module_that_would_not_register_is_refused_before_anything_is_written(
    root: Path, package: str, name: str, title: str, forms: list[str], problem: str
) -> None:
    with pytest.raises(ValueError, match=problem):
        SCAFFOLD.plan(root, package, name, title, forms)


def test_an_existing_module_is_never_overwritten(root: Path) -> None:
    (root / "packages/agent/src/goldilocks_agent/aiida").mkdir(parents=True)
    with pytest.raises(ValueError, match="already exists"):
        SCAFFOLD.plan(root, "agent", "aiida", "AiiDA", ["agent"])


def test_a_chat_only_shared_module_names_only_chat(root: Path) -> None:
    files = SCAFFOLD.plan(root, "workbench", "bundle", "Bundle", ["chat"])
    assert built(files, "bundle", "goldilocks_workbench.modules.bundle").forms == {Form.CHAT}


def test_main_prints_its_usage_without_its_arguments(capsys: pytest.CaptureFixture[str]) -> None:
    assert SCAFFOLD.main(["new_module.py"]) == 2
    assert "Usage: python tools/new_module.py PACKAGE NAME" in capsys.readouterr().out
