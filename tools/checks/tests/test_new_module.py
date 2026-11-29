"""Tests of tools/new_module.py, the module scaffold (plan, M1; hook 14). Files are written under a temporary root
that copies the three module lists; the repository is never touched."""

import importlib.util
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


STUB = '''"""A package's module list."""

from goldilocks_workbench.registry import ToolModule

MODULES: tuple[ToolModule, ...] = ()
'''


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """A root with each package's module list as it is before any module, whatever the repository holds now."""
    for relative in LISTS:
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(STUB)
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
    assert files[list_file] == STUB.replace(
        "ToolModule\n\nMODULES: tuple[ToolModule, ...] = ()",
        "ToolModule\nfrom goldilocks_agent.aiida import MODULE as AIIDA_MODULE\n\n"
        "MODULES: tuple[ToolModule, ...] = (AIIDA_MODULE,)",
    )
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
    commented = "MODULES: tuple[ToolModule, ...] = (  # the list (in order)\n    A_MODULE,\n)\nX = 1\n"
    updated = SCAFFOLD.with_entry(commented, "pkg.b", "b")
    assert "MODULES: tuple[ToolModule, ...] = (A_MODULE, B_MODULE)\nX = 1\n" in updated


@pytest.mark.parametrize(
    ("package", "name", "title", "forms", "problem"),
    [
        ("tools", "finder", "Finder", ["chat"], "the package is one of"),
        ("workbench", "Finder", "Finder", ["chat"], "lower-case letters"),
        ("workbench", "class", "Finder", ["chat"], "not a Python keyword"),
        ("workbench", "finder", 'Say "hi"', ["chat"], "printable line"),
        ("workbench", "finder", "Back\\slash", ["chat"], "printable line"),
        ("workbench", "finder", "Tab\there", ["chat"], "printable line"),
        ("workbench", "finder", "{name}", ["chat"], "printable line"),
        ("workbench", "finder", "x" * 61, ["chat"], "printable line"),
        ("workbench", "n" * 29, "Finder", ["chat"], "too long"),
        ("agent", "finder", "Finder", ["chat"], "goldilocks-agent can be offered by agent only"),
        ("workbench", "finder", "Finder", [], "can be offered by"),
    ],
)
def test_a_module_that_would_not_register_is_refused_before_anything_is_written(
    root: Path, package: str, name: str, title: str, forms: list[str], problem: str
) -> None:
    with pytest.raises(ValueError, match=problem):
        SCAFFOLD.plan(root, package, name, title, forms)


@pytest.mark.parametrize(
    ("package", "name", "existing"),
    [
        ("agent", "aiida", "packages/agent/src/goldilocks_agent/aiida/"),
        ("ada", "cli", "packages/ada/src/goldilocks_ada/cli.py"),
        ("agent", "modules", "packages/agent/src/goldilocks_agent/modules.py"),
        ("ada", "finder", "packages/workbench/src/goldilocks_workbench/modules/finder/"),
    ],
)
def test_a_name_already_used_where_modules_live_is_never_overwritten(
    root: Path, package: str, name: str, existing: str
) -> None:
    target = root / existing
    if existing.endswith("/"):
        target.mkdir(parents=True)
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("")
    with pytest.raises(ValueError, match="already used"):
        SCAFFOLD.plan(root, package, name, "Title", list(SCAFFOLD.PACKAGES[package].forms))


def test_a_chat_only_shared_module_names_only_chat(root: Path) -> None:
    files = SCAFFOLD.plan(root, "workbench", "bundle", "Bundle", ["chat"])
    assert built(files, "bundle", "goldilocks_workbench.modules.bundle").forms == {Form.CHAT}


def test_main_prints_its_usage_without_its_arguments(capsys: pytest.CaptureFixture[str]) -> None:
    assert SCAFFOLD.main(["new_module.py"]) == 2
    assert "Usage: uv run python tools/new_module.py PACKAGE NAME" in capsys.readouterr().out


def test_an_empty_forms_option_is_refused_not_read_as_every_form(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    given: list[object] = []

    def plan(root: Path, package: str, name: str, title: str, forms: list[str]) -> dict[Path, str]:
        given.append(forms)
        raise ValueError("stop")

    monkeypatch.setattr(SCAFFOLD, "plan", plan)
    for options in (["--forms", ""], ["--forms", ","], ["--forms"]):
        SCAFFOLD.main(["new_module.py", "workbench", "finder", "Finder", *options])
    SCAFFOLD.main(["new_module.py", "workbench", "finder", "Finder"])
    assert given == [[], [], [], ["chat", "agent", "ada"]]
    capsys.readouterr()


def test_every_written_line_fits_even_with_the_longest_title_and_name(root: Path) -> None:
    for package in ("workbench", "agent", "ada"):
        forms = list(SCAFFOLD.PACKAGES[package].forms)
        files = SCAFFOLD.plan(root, package, "n" * SCAFFOLD.NAME_LIMIT, "T" * SCAFFOLD.TITLE_LIMIT, forms)
        assert all(len(line) <= SCAFFOLD.WIDTH for text in files.values() for line in text.splitlines())
