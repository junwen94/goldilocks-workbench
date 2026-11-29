"""Checks that the tool registry stays in step with the code (plan, M1; D6, D10, D11; hook 14).

What it checks:
- every package's module list loads, and every module in it names that package;
- every tool's run function is defined in the package that lists its module;
- the modules of all three packages build one registry, so module names, tool IDs and model names are unique across
  them, and every form's profile builds;
- no tool reaches the model layer (D11: no tool calls an LLM on its own; AGENTS.md, rule 3; plan, M1: "a tool
  importing the model layer fails"): the file that defines each tool's run function, and every first-party module it
  imports, followed to the end, import nothing in ``MODEL_LAYER``. Imports inside functions count too;
- the dispatch path names no module (plan, M1: "adding a module changes no dispatcher"): nothing under
  ``goldilocks_workbench/dispatch`` imports a module list.

The frontend's registry and types (M4), and prompts and skills that name only registered tools (M2, M6, M12), join as
they are built.

Usage: python tools/checks/registry_sync.py   (prints "registry-sync: ok (...)", or each problem and exits 1)
"""

from __future__ import annotations

import ast
import functools
import importlib
import importlib.util
import sys
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

LISTS: Mapping[str, str] = {
    "goldilocks_workbench.modules": "goldilocks-workbench",
    "goldilocks_agent.modules": "goldilocks-agent",
    "goldilocks_ada.modules": "goldilocks-ada",
}
"""Each package's module list, by the import name of the module that holds it, and the package it belongs to."""
IMPORT_NAME: Mapping[str, str] = {
    "goldilocks-workbench": "goldilocks_workbench",
    "goldilocks-agent": "goldilocks_agent",
    "goldilocks-ada": "goldilocks_ada",
}
FIRST_PARTY: tuple[str, ...] = ("goldilocks_workbench", "goldilocks_agent", "goldilocks_ada", "goldilocks_chat")
MODEL_LAYER: tuple[str, ...] = (
    "goldilocks_workbench.models",
    "litellm",
    "langchain_litellm",
    "langchain_ollama",
    "langchain_openai",
    "langchain_anthropic",
    "langchain_google_genai",
    "langchain_core.language_models",
    "langchain.chat_models",
    "openai",
    "anthropic",
    "ollama",
)
"""The model layer (D11: LangChain chat models, with litellm underneath through langchain-litellm, built in M2 as
``goldilocks_workbench.models``) and the clients under it. ``langchain_core`` as a whole is not in it: tools are
LangChain tools (D10)."""


def load_lists(names: Iterable[str] = LISTS) -> tuple[dict[str, tuple[Any, ...]], list[str]]:
    """Each module list by its holder's import name, and a problem for each one that does not load."""
    lists: dict[str, tuple[Any, ...]] = {}
    problems: list[str] = []
    for name in names:
        try:
            lists[name] = tuple(importlib.import_module(name).MODULES)
        except Exception as error:
            problems.append(f"{name}: the module list does not load: {type(error).__name__}: {error}")
    return lists, problems


def list_problems(
    lists: Mapping[str, Sequence[Any]],
    packages: Mapping[str, str] = LISTS,
    import_names: Mapping[str, str] = IMPORT_NAME,
) -> list[str]:
    """A module listed in another package's list, and a tool whose run function lives outside its module's package."""
    problems: list[str] = []
    for holder, modules in lists.items():
        package = packages[holder]
        for module in modules:
            if module.package != package:
                problems.append(f"{holder}: module {module.name} names {module.package}, not {package}")
            prefix = import_names.get(package, package)
            for tool in module.tools:
                defined = _run_module(tool)
                if defined is None or not (defined == prefix or defined.startswith(prefix + ".")):
                    problems.append(f"{tool.id}: its run function is defined in {defined}, outside {prefix}")
    return problems


def registry_problems(lists: Mapping[str, Sequence[Any]]) -> list[str]:
    """One registry of every package's modules, and every form's profile, built without a problem."""
    from goldilocks_workbench.registry import Form, Registry, RegistryError
    from goldilocks_workbench.registry.profile import Profile

    try:
        everything = Registry(module for modules in lists.values() for module in modules)
    except RegistryError as error:
        return [f"the modules of all packages do not build one registry: {problem}" for problem in error.problems]
    problems: list[str] = []
    for form in Form:
        try:
            Profile(form, everything).catalogue  # noqa: B018 - built for the check
        except Exception as error:
            problems.append(f"the {form} profile does not build: {type(error).__name__}: {error}")
    return problems


def model_layer_problems(
    lists: Mapping[str, Sequence[Any]],
    first_party: Sequence[str] = FIRST_PARTY,
    model_layer: Sequence[str] = MODEL_LAYER,
) -> list[str]:
    """Each tool whose code imports the model layer, with the chain of imports that reaches it."""
    problems: list[str] = []
    for modules in lists.values():
        for module in modules:
            for tool in module.tools:
                start = _run_module(tool)
                if start is None:
                    continue
                chain = reaches(start, tuple(first_party), tuple(model_layer))
                if chain:
                    problems.append(f"{tool.id} reaches the model layer: {' -> '.join(chain)}")
    return problems


def dispatch_problems(root: Path) -> list[str]:
    """Any file of the dispatch path that imports a module list."""
    problems: list[str] = []
    folder = root / "packages" / "workbench" / "src" / "goldilocks_workbench" / "dispatch"
    for path in sorted(folder.rglob("*.py")):
        names = imports_of(path, "goldilocks_workbench.dispatch." + path.stem)
        listed = sorted({held for name in names if (held := _module_list(name))})
        problems += [
            f"{path.relative_to(root)} imports {name}, a module list: the dispatch path names no module"
            for name in listed
        ]
    return problems


@functools.cache
def reaches(module: str, first_party: tuple[str, ...], model_layer: tuple[str, ...]) -> tuple[str, ...]:
    """The chain of imports from ``module`` to the model layer, through first-party modules, or () if none."""
    seen = {module}
    queue: list[tuple[str, ...]] = [(module,)]
    while queue:
        chain = queue.pop(0)
        path = _source(chain[-1])
        if path is None:
            continue
        for name in imports_of(path, chain[-1]):
            if any(name == banned or name.startswith(banned + ".") for banned in model_layer):
                return (*chain, name)
            if name.split(".")[0] in first_party and name not in seen:
                seen.add(name)
                queue.append((*chain, name))
    return ()


def imports_of(path: Path, module: str) -> list[str]:
    """Every name the file imports, at any depth: ``import a.b``, ``from a import b`` as ``a`` and ``a.b``, relative
    imports resolved against ``module``, and ``importlib.import_module("a")`` with a literal name."""
    is_package = path.name == "__init__.py"
    package = module if is_package else module.rpartition(".")[0]
    names: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), filename=str(path))):
        if isinstance(node, ast.Import):
            names += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                parts = package.split(".")
                parent = parts[: len(parts) - node.level + 1] if node.level > 1 else parts
                base = ".".join([*parent, base] if base else parent)
            names.append(base)
            names += [f"{base}.{alias.name}" for alias in node.names if alias.name != "*"]
        elif isinstance(node, ast.Call) and _is_import_call(node) and node.args:
            argument = node.args[0]
            if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
                names.append(argument.value)
    return names


def _module_list(name: str) -> str | None:
    """The module list an imported name belongs to (``a.modules`` for ``a.modules`` or ``a.modules.X``), or None."""
    head, found, rest = name.partition(".modules")
    if found and (not rest or rest.startswith(".")):
        return head + ".modules"
    return None


def _is_import_call(node: ast.Call) -> bool:
    function = node.func
    name = (
        function.attr if isinstance(function, ast.Attribute) else function.id if isinstance(function, ast.Name) else ""
    )
    return name in ("import_module", "__import__")


def _source(module: str) -> Path | None:
    """The source file of an importable module, or None."""
    try:
        spec = importlib.util.find_spec(module)
    except (ImportError, ValueError):
        return None
    if spec is None or not spec.origin or not spec.origin.endswith(".py"):
        return None
    return Path(spec.origin)


def _run_module(tool: Any) -> str | None:
    function = tool.run
    while isinstance(function, functools.partial):
        function = function.func
    function = getattr(function, "__func__", function)
    name = getattr(function, "__module__", None)
    return name if isinstance(name, str) else None


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parents[2]
    lists, problems = load_lists()
    if not problems:
        problems += list_problems(lists)
        problems += registry_problems(lists)
        problems += model_layer_problems(lists)
    problems += dispatch_problems(root)
    for problem in problems:
        print(f"registry-sync: {problem}")
    if problems:
        print(f"registry-sync: FAILED ({len(problems)} problems)")
        return 1
    modules = [module for listed in lists.values() for module in listed]
    tools = sum(len(module.tools) for module in modules)
    print(f"registry-sync: ok ({len(modules)} modules, {tools} tools; no tool reaches the model layer)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
