"""Checks that the tool registry stays in step with the code (plan, M1; D6, D10, D11; hook 14).

What it checks:
- every package's module list loads, and every module in it names that package;
- every tool's run function is defined in the package that lists its module;
- the modules of all three packages build one registry, so module names, tool IDs and model names are unique across
  them, and every form's profile builds;
- no tool reaches the model layer (D11: no tool calls an LLM on its own; AGENTS.md, rule 3; plan, M1: "a tool
  importing the model layer fails"): every first-party module the tool's run object touches (through wrappers,
  partials, bound methods and classes), every file in the folder of its module, and every first-party module they
  import, followed to the end with the ``__init__.py`` of every package above each, which importing it runs, import
  nothing in ``MODEL_LAYER``. Imports inside functions count, and so do
  ``import_module`` and ``__import__`` with a literal name. Files are read, never run: names are resolved to files
  without importing anything, and a first-party name that resolves to no file is reported;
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
import importlib.machinery
import inspect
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
    "langchain_community.chat_models",
    "langchain_community.llms",
    "langchain.agents.create_agent",
    "langchain.agents.factory",
    "langgraph.prebuilt.create_react_agent",
    "langgraph.prebuilt.chat_agent_executor",
    "deepagents",
    "goldilocks_workbench.light_agent",
    "openai",
    "anthropic",
    "ollama",
    "google.genai",
    "google.generativeai",
)
"""The model layer (D11: LangChain chat models, with litellm underneath through langchain-litellm, built in M2 as
``goldilocks_workbench.models``), the clients under it, and the agent builders that call a model: LangChain's
``create_agent``, LangGraph's ``create_react_agent``, Deep Agents, and the light agent factory (ada D3).
``langchain_core``, ``langgraph.prebuilt`` and ``langchain.agents`` as a whole are not in it: tools are LangChain
tools, the tool node is LangGraph's, and middleware lives in ``langchain.agents.middleware`` (D10)."""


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
    """Each tool whose code imports the model layer, with the chain of imports that reaches it, and each first-party
    name its code imports that resolves to no file."""
    problems: list[str] = []
    for modules in lists.values():
        for module in modules:
            for tool in module.tools:
                starts = code_modules(tool.run, tuple(first_party))
                chain, missing = reaches(starts, tuple(first_party), tuple(model_layer))
                if chain:
                    problems.append(f"{tool.id} reaches the model layer: {' -> '.join(chain)}")
                problems += [f"{tool.id}: its code imports {name}, which resolves to no file" for name in missing]
    return problems


def code_modules(run: Any, first_party: tuple[str, ...]) -> tuple[str, ...]:
    """The first-party modules a run object touches: its function through wrappers, partials and bound methods, the
    classes of a method or a callable instance, and every module in the folder of each, when that is a module's
    folder and not a package's top level."""
    found: dict[str, None] = {}
    pending: list[Any] = [run]
    seen: set[int] = set()
    while pending:
        item = pending.pop()
        if id(item) in seen:
            continue
        seen.add(id(item))
        if callable(item):
            item = inspect.unwrap(item)
        if isinstance(item, functools.partial):
            pending += [item.func, *item.args, *item.keywords.values()]
            continue
        if inspect.ismethod(item):
            pending += [item.__func__, type(item.__self__)]
            continue
        if inspect.isclass(item):
            holders: list[Any] = list(item.__mro__)
        elif inspect.isfunction(item):
            holders = [item]
        elif callable(item):
            holders = list(type(item).__mro__)
        else:
            continue
        for holder in holders:
            name = getattr(holder, "__module__", None)
            if isinstance(name, str) and name.split(".")[0] in first_party:
                found[name] = None
    for name in list(found):
        found |= dict.fromkeys(folder_modules(name))
    return tuple(found)


def folder_modules(module: str) -> list[str]:
    """Every module in the folder of a module that sits in a module's folder, such as every file of
    ``goldilocks_workbench/modules/finder/``; none for a module at a package's top level."""
    path = locate(module)
    if path is None:
        return []
    package = module if path.name == "__init__.py" else module.rpartition(".")[0]
    if "." not in package:
        return []
    names = []
    for file in sorted(path.parent.rglob("*.py")):
        parts = file.relative_to(path.parent).with_suffix("").parts
        if parts[-1] == "__init__":
            parts = parts[:-1]
        names.append(".".join([package, *parts]))
    return names


def dispatch_problems(root: Path) -> list[str]:
    """Any file of the dispatch path that imports a module list."""
    problems: list[str] = []
    source = root / "packages" / "workbench" / "src"
    for path in sorted((source / "goldilocks_workbench" / "dispatch").rglob("*.py")):
        parts = path.relative_to(source).with_suffix("").parts
        names = imports_of(path, ".".join(parts[:-1] if parts[-1] == "__init__" else parts))
        listed = sorted({held for name in names if (held := _module_list(name))})
        problems += [
            f"{path.relative_to(root)} imports {name}, a module list: the dispatch path names no module"
            for name in listed
        ]
    return problems


def reaches(
    starts: Sequence[str], first_party: tuple[str, ...], model_layer: tuple[str, ...]
) -> tuple[tuple[str, ...], list[str]]:
    """The chain of imports from one of ``starts`` to the model layer, through first-party modules, or (); and the
    first-party names imported on the way that resolve to no file. Importing a module runs the ``__init__.py`` of
    every package above it, so each of those is followed too, as if the importer had imported it."""
    seen: set[str] = set()
    queue: list[tuple[str, ...]] = []
    missing: list[str] = []

    def follow(chain: tuple[str, ...], name: str) -> None:
        parts = name.split(".")
        for depth in range(1, len(parts) + 1):
            held = ".".join(parts[:depth])
            if held not in seen and locate(held) is not None:
                seen.add(held)
                queue.append((*chain, held))

    for start in starts:
        follow((), start)
    while queue:
        chain = queue.pop(0)
        path = locate(chain[-1])
        if path is None:
            continue
        for name in imports_of(path, chain[-1]):
            if any(name == banned or name.startswith(banned + ".") for banned in model_layer):
                return (*chain, name), missing
            if name.split(".")[0] not in first_party or name in seen:
                continue
            if locate(name) is not None:
                follow(chain, name)
            elif locate(name.rpartition(".")[0]) is None:
                missing.append(name)
            seen.add(name)
    return (), missing


def locate(module: str) -> Path | None:
    """The source file of a module, found on ``sys.path`` without importing it or its parents; None if there is
    none."""
    if not module:
        return None
    parts = module.split(".")
    spec = importlib.machinery.PathFinder.find_spec(parts[0])
    for depth in range(1, len(parts)):
        locations = spec.submodule_search_locations if spec is not None else None
        if not locations:
            return None
        spec = importlib.machinery.PathFinder.find_spec(".".join(parts[: depth + 1]), list(locations))
    if spec is None or not spec.origin or not spec.origin.endswith(".py"):
        return None
    return Path(spec.origin)


def imports_of(path: Path, module: str) -> list[str]:
    """Every name the file imports, at any depth: ``import a.b``, ``from a import b`` as ``a`` and ``a.b``, relative
    imports resolved against ``module``, and ``import_module`` or ``__import__`` with a literal name, positionally or
    as ``name=``, under any name ``importlib`` or the function is bound to."""
    is_package = path.name == "__init__.py"
    package = module if is_package else module.rpartition(".")[0]
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    dynamic = ("import_module", "__import__")
    functions = set(dynamic)
    modules = {"importlib", "builtins"}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module in ("importlib", "builtins"):
            functions |= {alias.asname or alias.name for alias in node.names if alias.name in dynamic}
        elif isinstance(node, ast.Import):
            modules |= {alias.asname or alias.name for alias in node.names if alias.name in ("importlib", "builtins")}
    names: list[str] = []
    for node in ast.walk(tree):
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
        elif isinstance(node, ast.Call) and _is_import_call(node, functions, modules):
            argument = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg == "name"), None)
            if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
                names.append(argument.value)
    return names


def _module_list(name: str) -> str | None:
    """The module list an imported name belongs to (``a.modules`` for ``a.modules`` or ``a.modules.X``), or None."""
    head, found, rest = name.partition(".modules")
    if found and (not rest or rest.startswith(".")):
        return head + ".modules"
    return None


def _is_import_call(node: ast.Call, functions: set[str], modules: set[str]) -> bool:
    function = node.func
    if isinstance(function, ast.Name):
        return function.id in functions
    if isinstance(function, ast.Attribute) and isinstance(function.value, ast.Name):
        return function.value.id in modules and function.attr in ("import_module", "__import__")
    return False


def _run_module(tool: Any) -> str | None:
    """The module that defines the tool's run function, through wrappers, partials and bound methods."""
    function = tool.run
    for _ in range(32):
        function = inspect.unwrap(function) if callable(function) else function
        if isinstance(function, functools.partial):
            function = function.func
        elif inspect.ismethod(function):
            function = function.__func__
        else:
            break
    if not (inspect.isfunction(function) or inspect.isclass(function)):
        function = type(function)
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
