"""Tests of tools/checks/registry_sync.py (plan, M1; D6, D10, D11): module lists in step with their packages, one
registry across packages, no tool reaching the model layer, and a dispatch path that names no module."""

import functools
import importlib
import importlib.util
import re
import sys
from collections.abc import Iterator
from contextlib import nullcontext
from pathlib import Path
from types import ModuleType
from typing import Annotated, Any

import pytest
from pydantic import BaseModel, ConfigDict

from goldilocks_workbench.contracts import DIMENSIONLESS, Unit
from goldilocks_workbench.registry import Example, Form, SideEffect, ToolContext, ToolModule, ToolSpec

SCRIPT = Path(__file__).resolve().parents[1] / "registry_sync.py"
REPO = Path(__file__).resolve().parents[3]


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("registry_sync_check", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


SYNC = load()


class Query(BaseModel):
    model_config = ConfigDict(extra="forbid")
    formula: str


class Found(BaseModel):
    count: Annotated[int, Unit(DIMENSIONLESS)]


def look(args: Query, context: ToolContext) -> Found:
    return Found(count=1)


def module(name: str, package: str = "goldilocks-workbench", run: Any = look, **changes: Any) -> ToolModule:
    spec = ToolSpec(
        id=f"{name}:look",
        version="1.0.0",
        summary="A tool for the tests.",
        input_model=Query,
        return_model=Found,
        run=run,
        examples=(Example(args={"formula": "Si"}, shows="a formula"),),
        side_effect=SideEffect.READ_ONLY,
    )
    forms = {"goldilocks-workbench": frozenset(Form), "goldilocks-agent": frozenset({Form.AGENT})}
    return ToolModule(name, name.title(), package, forms.get(package, frozenset({Form.ADA})), (spec,), **changes)


@pytest.fixture
def fixture_package(tmp_path: Path) -> Iterator[Path]:
    """A first-party-looking package, ``goldilocks_fixture``, importable from a temporary folder."""
    package = tmp_path / "goldilocks_fixture"
    package.mkdir()
    (package / "__init__.py").write_text("")
    sys.path.insert(0, str(tmp_path))
    importlib.invalidate_caches()
    try:
        yield package
    finally:
        sys.path.remove(str(tmp_path))
        for name in [name for name in sys.modules if name.startswith("goldilocks_fixture")]:
            del sys.modules[name]


TEST_PREFIXES = {"goldilocks-workbench": __name__, "goldilocks-agent": __name__, "goldilocks-ada": __name__}


def test_a_module_listed_in_another_package_s_list_is_reported() -> None:
    lists = {"goldilocks_agent.modules": (module("aiida", "goldilocks-workbench"),)}
    assert SYNC.list_problems(lists, import_names=TEST_PREFIXES) == [
        "goldilocks_agent.modules: module aiida names goldilocks-workbench, not goldilocks-agent"
    ]


def test_a_tool_whose_run_function_lives_outside_its_package_is_reported() -> None:
    lists = {"goldilocks_workbench.modules": (module("finder"),)}
    assert SYNC.list_problems(lists, import_names=TEST_PREFIXES) == []
    assert SYNC.list_problems(lists) == [
        f"finder:look: its run function is defined in {__name__}, outside goldilocks_workbench"
    ]


def test_modules_of_all_packages_build_one_registry() -> None:
    clash = {
        "goldilocks_workbench.modules": (module("post_analysis"),),
        "goldilocks_agent.modules": (module("post_analysis", "goldilocks-agent"),),
    }
    assert SYNC.registry_problems(clash) == [
        "the modules of all packages do not build one registry: two modules are named 'post_analysis'"
    ]
    assert SYNC.registry_problems({"goldilocks_workbench.modules": (module("finder"),)}) == []


def write(package: Path, name: str, text: str) -> None:
    (package / f"{name}.py").write_text(text)


def test_a_tool_that_imports_the_model_layer_fails_through_any_chain_of_imports(fixture_package: Path) -> None:
    write(
        fixture_package, "tools", "from goldilocks_fixture import helper\n\ndef run(args, context):\n    return None\n"
    )
    write(fixture_package, "helper", "from . import deeper\n")
    write(fixture_package, "deeper", "def ask():\n    from langchain_ollama import ChatOllama\n    return ChatOllama\n")
    run = importlib.import_module("goldilocks_fixture.tools").run
    lists = {"goldilocks_workbench.modules": (module("finder", run=run),)}
    assert SYNC.model_layer_problems(lists, first_party=("goldilocks_fixture",)) == [
        "finder:look reaches the model layer: goldilocks_fixture.tools -> goldilocks_fixture.helper -> "
        "goldilocks_fixture.deeper -> langchain_ollama"
    ]


def test_a_tool_may_pause_through_the_protocol_without_reaching_the_model_layer(fixture_package: Path) -> None:
    """The pause protocol is a unit of its own, below the server (changes/2026-11-30-layering/plan.md, decision 2)."""
    write(
        fixture_package,
        "tools",
        "from goldilocks_workbench.pauses import CHOOSE, pause\n\ndef run(args, context):\n    return None\n",
    )
    run = importlib.import_module("goldilocks_fixture.tools").run
    lists = {"goldilocks_workbench.modules": (module("finder", run=run),)}
    assert SYNC.model_layer_problems(lists, first_party=("goldilocks_fixture", "goldilocks_workbench")) == []


def test_a_tool_that_imports_the_server_kit_reaches_the_model_layer(fixture_package: Path) -> None:
    """Why the protocol left the server: importing any module of the server runs its __init__.py."""
    write(
        fixture_package,
        "tools",
        "from goldilocks_workbench.server.frames import CardFrame\n\ndef run(args, context):\n    return None\n",
    )
    run = importlib.import_module("goldilocks_fixture.tools").run
    lists = {"goldilocks_workbench.modules": (module("finder", run=run),)}
    assert SYNC.model_layer_problems(lists, first_party=("goldilocks_fixture", "goldilocks_workbench")) == [
        "finder:look reaches the model layer: goldilocks_fixture.tools -> goldilocks_workbench.server -> "
        "goldilocks_workbench.server.app -> goldilocks_workbench.models.layer"
    ]


@pytest.mark.parametrize(
    "source",
    [
        "import litellm\n",
        "from langchain_core.language_models import BaseChatModel\n",
        "from langchain_core import language_models\n",
        "import importlib\nimportlib.import_module('openai')\n",
        "from goldilocks_workbench.models import chat\n",
        "from importlib import import_module as load\nload('litellm')\n",
        "import importlib as il\nil.import_module(name='anthropic')\n",
        "from langchain.agents import create_agent\n",
        "from langgraph.prebuilt import create_react_agent\n",
        "import deepagents\n",
        "from google import genai\n",
    ],
)
def test_every_way_of_importing_the_model_layer_is_seen(fixture_package: Path, source: str) -> None:
    write(fixture_package, "tools", source)
    assert SYNC.reaches(["goldilocks_fixture.tools"], ("goldilocks_fixture",), SYNC.MODEL_LAYER)[0]


def test_langchain_core_s_tools_and_messages_are_not_the_model_layer(fixture_package: Path) -> None:
    write(
        fixture_package,
        "tools",
        "from langchain_core.tools import BaseTool\nfrom langchain_core.messages import AIMessage\n",
    )
    assert SYNC.reaches(["goldilocks_fixture.tools"], ("goldilocks_fixture",), SYNC.MODEL_LAYER) == ((), [])


def test_the_dispatch_path_names_no_module(tmp_path: Path) -> None:
    assert SYNC.dispatch_problems(REPO) == []
    folder = tmp_path / "packages" / "workbench" / "src" / "goldilocks_workbench" / "dispatch"
    folder.mkdir(parents=True)
    (folder / "call.py").write_text("from goldilocks_workbench.modules import MODULES\n")
    assert SYNC.dispatch_problems(tmp_path) == [
        "packages/workbench/src/goldilocks_workbench/dispatch/call.py imports goldilocks_workbench.modules, "
        "a module list: the dispatch path names no module"
    ]


def test_a_module_list_that_does_not_load_is_reported() -> None:
    lists, problems = SYNC.load_lists(["goldilocks_workbench.modules", "goldilocks_nowhere.modules"])
    assert list(lists) == ["goldilocks_workbench.modules"]
    assert problems[0].startswith("goldilocks_nowhere.modules: the module list does not load: ModuleNotFoundError")


def test_main_passes_on_the_repository(capsys: pytest.CaptureFixture[str]) -> None:
    assert SYNC.main(["registry_sync.py", str(REPO)]) == 0
    assert re.fullmatch(
        r"registry-sync: ok \(\d+ modules, \d+ tools; no tool reaches the model layer\)\n", capsys.readouterr().out
    )


def test_main_reports_each_problem(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    import goldilocks_ada.modules
    import goldilocks_agent.modules
    import goldilocks_workbench.modules

    monkeypatch.setattr(goldilocks_workbench.modules, "MODULES", ())
    monkeypatch.setattr(goldilocks_ada.modules, "MODULES", ())
    monkeypatch.setattr(goldilocks_agent.modules, "MODULES", (module("aiida", offline=nullcontext),))
    assert SYNC.main(["registry_sync.py", str(REPO)]) == 1
    out = capsys.readouterr().out
    assert "module aiida names goldilocks-workbench, not goldilocks-agent" in out
    assert out.endswith("registry-sync: FAILED (2 problems)\n")


def test_the_walk_starts_from_everything_the_run_object_touches(fixture_package: Path) -> None:
    (fixture_package / "finder").mkdir()
    write(fixture_package / "finder", "__init__", "")
    write(fixture_package / "finder", "tools", "from goldilocks_fixture.shared import runner\n")
    write(fixture_package / "finder", "llm", "def ask():\n    import litellm\n")
    shared_source = (
        "def runner(args, context):\n    return None\n\n"
        "class Base:\n    def go(self):\n        import openai\n\n"
        "class Runner:\n    def __call__(self, args, context):\n        return None\n"
    )
    write(fixture_package, "shared", shared_source)
    tools = importlib.import_module("goldilocks_fixture.finder.tools")
    shared = importlib.import_module("goldilocks_fixture.shared")
    ask = importlib.import_module("goldilocks_fixture.finder.llm").ask
    first = ("goldilocks_fixture",)
    assert "goldilocks_fixture.finder.llm" not in SYNC.code_modules(tools.runner, first)  # a top-level module
    starts = SYNC.code_modules(functools.partial(shared.runner, ask), first)
    assert "goldilocks_fixture.finder.llm" in starts and "goldilocks_fixture.finder.tools" in starts
    assert SYNC.reaches(starts, first, SYNC.MODEL_LAYER)[0][-1] == "litellm"
    method = SYNC.code_modules(shared.Base().go, first)
    assert SYNC.reaches(method, first, SYNC.MODEL_LAYER)[0][-1] == "openai"
    assert SYNC.code_modules(shared.Runner(), first) == ("goldilocks_fixture.shared",)


def test_the_packages_above_an_imported_module_are_followed_since_importing_it_runs_them(fixture_package: Path) -> None:
    (fixture_package / "deep" / "inner").mkdir(parents=True)
    write(fixture_package / "deep", "__init__", "import litellm\n")
    write(fixture_package / "deep" / "inner", "__init__", "")
    write(fixture_package / "deep" / "inner", "helper", "def help():\n    return None\n")
    write(fixture_package, "tools", "from goldilocks_fixture.deep.inner.helper import help\n")
    first = ("goldilocks_fixture",)
    chain, _ = SYNC.reaches(["goldilocks_fixture.tools"], first, SYNC.MODEL_LAYER)
    assert chain == ("goldilocks_fixture.tools", "goldilocks_fixture.deep", "litellm")
    write(fixture_package / "deep", "__init__", "")
    write(fixture_package, "__init__", "from langchain_ollama import ChatOllama\n")
    chain, _ = SYNC.reaches(["goldilocks_fixture.tools"], first, SYNC.MODEL_LAYER)
    assert chain == ("goldilocks_fixture", "langchain_ollama")


def test_a_first_party_name_that_resolves_to_no_file_is_reported(fixture_package: Path) -> None:
    write(fixture_package, "tools", "from goldilocks_fixture.gone import helper\n")
    chain, missing = SYNC.reaches(["goldilocks_fixture.tools"], ("goldilocks_fixture",), SYNC.MODEL_LAYER)
    assert chain == () and missing == ["goldilocks_fixture.gone.helper"]


def test_files_are_found_without_running_them(fixture_package: Path) -> None:
    write(fixture_package, "__init__", "raise RuntimeError('imported')\n")
    write(fixture_package, "tools", "import litellm\n")
    assert SYNC.locate("goldilocks_fixture.tools") == fixture_package / "tools.py"
    assert SYNC.reaches(["goldilocks_fixture.tools"], ("goldilocks_fixture",), SYNC.MODEL_LAYER)[0]
    assert "goldilocks_fixture" not in sys.modules


def test_a_dispatch_file_in_a_subfolder_is_read_with_its_own_name(tmp_path: Path) -> None:
    folder = tmp_path / "packages" / "workbench" / "src" / "goldilocks_workbench" / "dispatch" / "inner"
    folder.mkdir(parents=True)
    (folder / "x.py").write_text("from ...modules import MODULES\n")
    assert SYNC.dispatch_problems(tmp_path) == [
        "packages/workbench/src/goldilocks_workbench/dispatch/inner/x.py imports goldilocks_workbench.modules, "
        "a module list: the dispatch path names no module"
    ]
