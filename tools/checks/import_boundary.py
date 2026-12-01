"""Import boundaries: between the shared part and the forms (D1; AGENTS.md, rules 4 and 7), and between the shared
package's units (AGENTS.md, rule 11; changes/2026-11-30-layering/plan.md, decisions 4 to 6).

Reads every Python file under packages/<package>/ (src, tests, conftest.py, scripts, ...) without running it, skipping
hidden folders and __pycache__ at every level (packages/.mypy_cache is not a package), and fails on:
- goldilocks_workbench, goldilocks_chat or goldilocks_ada importing goldilocks_agent, Deep Agents, AiiDA (or an AiiDA
  plugin) or an MLIP package; the two light forms depend on goldilocks_workbench, so all three must stay light
  (ada D8);
- a package importing a form it does not depend on: goldilocks_chat or goldilocks_ada from any other package, so the
  light forms never import each other (ada D8);
- any package importing goldilocks-dft, which is reached over HTTP only (rule 7);
- a package folder that has no rule here, so that a new package cannot pass unchecked.

Inside the shared package, packages/workbench/src/goldilocks_workbench (its tests are not bound: they reach across
units on purpose), a unit is the first part of a file's path: a folder (with or without __init__.py), a top-level
module such as budgets.py, or the package's own __init__.py. It fails on:
- an import of another unit that the importing unit's row in LAYERS does not allow; relative imports are resolved as
  Python resolves them, and each name of `from goldilocks_workbench import a, b` counts as an import of that unit;
- a relative import past goldilocks_workbench, an import of a name that is no unit, and an __import__ or
  import_module whose name or package is not a literal, since the table could not be checked;
- a unit with no row in LAYERS, and a table that has a cycle, an edge to a unit with no row or no row for the
  package's __init__.py (table_problems, run on every check; nothing replaces the table from outside).

In every other package with a rule, a form takes from a unit of the shared package only the names in that unit's
literal __all__: `from goldilocks_workbench.registry import Profile`, not `goldilocks_workbench.registry.profile` by
any import, nor an attribute chain on a name bound to a unit (`registry.profile.Profile`; bindings are read from all
the file's imports, without following scopes or reassignments, so a parameter that shares a bound name is read as the
unit). A package unit whose __all__ is not one literal list or tuple of strings, assigned once and never changed,
exports nothing; a top-level module unit, such as goldilocks_workbench.budgets, is taken as it is. A name in the
literal __all__ of two units (packages, top-level modules or the package's own __init__.py) fails too: each name has
one home.

Imports by name in `__import__("x")` and `importlib.import_module("x")` count too, also under another name
(`from importlib import import_module as im`), with the name as a keyword (`import_module(name="x")`), and with a
leading dot against a literal package (`import_module(".orm", package="aiida")`). Not seen: a name built at run time
outside the shared package, code run by exec, importlib.util.find_spec, pkgutil.resolve_name, sys.modules, and
__import__ with a fromlist or a level; nor an edge in LAYERS that no code uses (kept by review).
tools/checks/light_env.py checks what the chat and Ada environments can import.
Usage: python tools/checks/import_boundary.py [repo-root]
"""

import ast
import importlib.util
import os
import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

HEAVY = {
    "goldilocks_agent": "agent code (AGENTS.md, rule 4)",
    "deepagents": "Deep Agents (AGENTS.md, rule 4)",
    "aiida": "AiiDA (AGENTS.md, rule 4)",
    "janus_core": "an MLIP package (AGENTS.md, rule 4)",
    "mace": "an MLIP package (AGENTS.md, rule 4)",
    "torch": "an MLIP package (AGENTS.md, rule 4)",
}
NOT_A_DEPENDENCY = "a form this package does not depend on (D1)"
EVERYWHERE = {
    "goldilocks_dft": "goldilocks-dft, reached over HTTP only (AGENTS.md, rule 7)",
    "goldilocks_core": "goldilocks-dft, reached over HTTP only (AGENTS.md, rule 7)",
}
# packages/<folder> -> (module name, forbidden top-level modules with the reason)
FORMS = {"goldilocks_chat": NOT_A_DEPENDENCY, "goldilocks_ada": NOT_A_DEPENDENCY}
RULES: dict[str, tuple[str, dict[str, str]]] = {
    "workbench": ("goldilocks_workbench", {**HEAVY, **FORMS, **EVERYWHERE}),
    "chat": ("goldilocks_chat", {**HEAVY, "goldilocks_ada": NOT_A_DEPENDENCY, **EVERYWHERE}),
    "ada": ("goldilocks_ada", {**HEAVY, "goldilocks_chat": NOT_A_DEPENDENCY, **EVERYWHERE}),
    "agent": ("goldilocks_agent", {**FORMS, **EVERYWHERE}),
}
LIGHT = {"workbench", "chat", "ada"}

SHARED = "goldilocks_workbench"
SHARED_SOURCE = Path("packages/workbench/src/goldilocks_workbench")
ROOT = "__init__"
"""The unit of the shared package's own __init__.py."""

# The imports each unit of the shared package may make (changes/2026-11-30-layering/plan.md, decision 4). A unit may
# import itself and the units in its row, and nothing else of the shared package. A row holds an edge the code has, or
# one an accepted record names with its place; a need whose place is open is left to its milestone, which adds the
# edge here. Rows for units that do not exist yet are marked "not yet".
LAYERS: dict[str, frozenset[str]] = {
    ROOT: frozenset(),  # D1
    "budgets": frozenset(),  # M1
    "contracts": frozenset(),  # M1
    "pauses": frozenset(),  # M2; the layering plan, decision 2
    "store": frozenset(),  # M2
    "validation": frozenset({"contracts", "budgets"}),  # the layering plan, decision 1
    "registry": frozenset({"contracts", "budgets", "validation"}),  # M1
    "dispatch": frozenset({"contracts", "validation", "registry"}),  # M1
    "models": frozenset({"budgets"}),  # M2
    "middleware": frozenset({"contracts", "validation"}),  # M2; the layering plan, decision 3
    "server": frozenset({"models", "store", "pauses"}),  # M2
    "dft_client": frozenset({"contracts"}),  # not yet: M3
    "post_analysis": frozenset({"contracts"}),  # not yet: A3 (ada D11.1)
    # M1, D3, M3 (the DFT module and Structure Builder use the client), ada D11.2 (Post Analysis's tools)
    "modules": frozenset({"contracts", "registry", "pauses", "dft_client", "post_analysis"}),
    "light_agent": frozenset({"models", "middleware", "dispatch", "registry", "pauses"}),  # not yet: A1 (ada D3)
}
TABLE = "LAYERS in tools/checks/import_boundary.py; changes/2026-11-30-layering/plan.md, decision 4"

DYNAMIC = ("__import__", "import_module")


@dataclass(frozen=True)
class Imported:
    """One import: its line, the absolute name of the module, and for `from ... import` the names with their `as`
    names. ``module`` is empty when the import cannot be read, and ``problem`` says why."""

    line: int
    module: str
    names: tuple[tuple[str, str | None], ...] | None = None
    alias: str | None = None
    problem: str | None = None
    dynamic: bool = False


def dynamic_import_names(tree: ast.AST) -> dict[str, str]:
    """Names that call __import__ or importlib.import_module in this tree, including names given with `as`, mapped to
    the function they stand for."""
    names = {name: name for name in DYNAMIC}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module in ("importlib", "builtins"):
            names |= {alias.asname or alias.name: alias.name for alias in node.names if alias.name in DYNAMIC}
    return names


def literal(node: ast.expr | None) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def argument(call: ast.Call, position: int, keyword: str) -> ast.expr | None:
    """The call's argument at ``position`` or given as ``keyword``, or None."""
    if len(call.args) > position:
        return call.args[position]
    return next((k.value for k in call.keywords if k.arg == keyword), None)


def resolve(module: str | None, level: int, package: str) -> str | None:
    """The absolute name of `from <level dots><module> import ...` in ``package``, or None if it goes past the top."""
    parts = package.split(".")
    if level > len(parts):
        return None
    base = parts[: len(parts) - level + 1]
    return ".".join([*base, module] if module else base)


def dynamic_import(call: ast.Call, function: str, strict: bool) -> Imported | None:
    """The import an __import__ or import_module call makes, if its name can be read; with ``strict``, a call whose
    name or package is not a literal is an import that cannot be read."""
    name_node = argument(call, 0, "name")
    name = literal(name_node)
    if name is None:
        return (
            Imported(call.lineno, "", problem=f"{function} with a name that is not a literal", dynamic=True)
            if strict
            else None
        )
    if function == "import_module" and name.startswith("."):
        package_node = argument(call, 1, "package")
        package = literal(package_node)
        if package is None:
            problem = f"{function} with a package that is not a literal"
            return Imported(call.lineno, "", problem=problem, dynamic=True) if strict else None
        try:
            return Imported(call.lineno, importlib.util.resolve_name(name, package), dynamic=True)
        except (ImportError, ValueError):
            problem = f"{function}({name!r}, {package!r}) goes past the top package"
            return Imported(call.lineno, "", problem=problem, dynamic=True)
    return Imported(call.lineno, name, dynamic=True)


def read_imports(tree: ast.AST, package: str | None = None, strict: bool = False) -> list[Imported]:
    """Every import in the tree. Relative imports are resolved in ``package`` when it is given, and skipped when it is
    not; ``strict`` reports dynamic imports that cannot be read (the shared package's own code)."""
    found: list[Imported] = []
    dynamic = dynamic_import_names(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [Imported(node.lineno, alias.name, alias=alias.asname) for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = tuple((alias.name, alias.asname) for alias in node.names)
            if node.level == 0 and node.module:
                found.append(Imported(node.lineno, node.module, names))
            elif node.level > 0 and package is not None:
                module = resolve(node.module, node.level, package)
                if module is None:
                    found.append(Imported(node.lineno, "", names, problem=f"a relative import past {SHARED}"))
                else:
                    found.append(Imported(node.lineno, module, names))
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id in dynamic:
                function = dynamic[func.id]
            elif isinstance(func, ast.Attribute) and func.attr in DYNAMIC:
                function = func.attr
            else:
                continue
            imported = dynamic_import(node, function, strict)
            if imported is not None:
                found.append(imported)
    return found


def skipped(folder: str) -> bool:
    """Hidden folders (.venv, .mypy_cache, ...) and __pycache__, inside a package or directly under packages/."""
    return folder.startswith(".") or folder == "__pycache__"


def python_files(package: Path) -> list[Path]:
    """Every Python file in the package folder, except those in skipped folders."""
    files = []
    for folder, subfolders, names in os.walk(package):
        subfolders[:] = [d for d in subfolders if not skipped(d)]
        files += [Path(folder) / name for name in names if name.endswith(".py")]
    return sorted(files)


def reason(folder: str, top: str) -> str | None:
    forbidden = RULES[folder][1]
    if top in forbidden:
        return forbidden[top]
    if folder in LIGHT and top.startswith("aiida_"):
        return "an AiiDA plugin (AGENTS.md, rule 4)"
    return None


def table_problems(layers: Mapping[str, Iterable[str]]) -> list[str]:
    """What is wrong with a table of imports between units: no row for the package's __init__.py, an edge to a unit
    with no row, or a cycle."""
    found = [] if ROOT in layers else [f"LAYERS: no row for the package's own __init__.py ({ROOT!r})"]
    for unit in sorted(layers):
        found += [
            f"LAYERS: {unit} may import {target}, which has no row"
            for target in sorted(layers[unit])
            if target not in layers
        ]
    state: dict[str, int] = {}  # 1 while on the path, 2 when done

    def visit(unit: str, path: list[str]) -> list[str] | None:
        state[unit] = 1
        for target in sorted(layers.get(unit, ())):
            if target not in layers or target == unit:
                continue
            if state.get(target) == 1:
                return [*path[path.index(target) :], target]
            if target not in state:
                cycle = visit(target, [*path, target])
                if cycle:
                    return cycle
        state[unit] = 2
        return None

    for unit in sorted(layers):
        if unit not in state:
            cycle = visit(unit, [unit])
            if cycle:
                found.append(f"LAYERS: the table allows a cycle: {' -> '.join(cycle)}")
                break
    return found


def shown(unit: str) -> str:
    return SHARED if unit == ROOT else f"{SHARED}.{unit}"


@dataclass(frozen=True)
class SharedTree:
    """What the checks need to know about the shared package: its units, which of them are packages, and the
    literal __all__ of each unit (None when it has none, or not one literal list it never changes)."""

    units: frozenset[str]
    packages: frozenset[str]
    exports: Mapping[str, frozenset[str] | None]

    def known(self, name: str) -> bool:
        return name in self.units or name in LAYERS


def unit_of(relative: Path) -> str:
    """A shared file's unit, from its path under goldilocks_workbench/."""
    return relative.parts[0] if len(relative.parts) > 1 else relative.stem


def mentions_all(node: ast.AST) -> bool:
    return isinstance(node, ast.Name) and node.id == "__all__"


def literal_all(path: Path) -> frozenset[str] | None:
    """The strings of a module's `__all__`, if it is assigned once, at the top level, as a literal list or tuple of
    strings, and never changed (no second assignment, `+=`, `append`, `extend` or `del`); otherwise None."""
    try:
        tree = ast.parse(path.read_bytes())
    except (OSError, SyntaxError):
        return None
    changes = [
        node
        for node in ast.walk(tree)
        if (isinstance(node, ast.Assign) and any(mentions_all(t) for t in node.targets))
        or (isinstance(node, ast.AnnAssign | ast.AugAssign) and mentions_all(node.target))
        or (isinstance(node, ast.Delete) and any(mentions_all(t) for t in node.targets))
        or (isinstance(node, ast.Attribute) and mentions_all(node.value))
    ]
    if len(changes) != 1 or changes[0] not in tree.body or not isinstance(changes[0], ast.Assign | ast.AnnAssign):
        return None
    value = changes[0].value
    if isinstance(value, ast.List | ast.Tuple) and all(literal(e) is not None for e in value.elts):
        return frozenset(literal(e) or "" for e in value.elts)
    return None


def shared_tree(root: Path) -> SharedTree:
    source = root / SHARED_SOURCE
    files = python_files(source) if source.is_dir() else []
    units = {unit_of(path.relative_to(source)) for path in files}
    packages = {path.relative_to(source).parts[0] for path in files if len(path.relative_to(source).parts) > 1}
    exports = {
        unit: literal_all(source / "__init__.py" if unit == ROOT else source / unit / "__init__.py")
        if unit in packages or unit == ROOT
        else literal_all(source / f"{unit}.py")
        for unit in sorted(units)
    }
    return SharedTree(frozenset(units), frozenset(packages), exports)


def layer_problems(where: str, unit: str, imports: list[Imported], tree: SharedTree) -> list[str]:
    """The imports of one file of the shared package that its unit's row does not allow."""
    found = []
    allowed = LAYERS.get(unit)
    for imported in imports:
        if imported.problem:
            found.append(f"{where}:{imported.line}: {imported.problem}; the table cannot be checked ({TABLE})")
            continue
        parts = imported.module.split(".")
        if parts[0] != SHARED:
            continue
        if len(parts) > 1:
            targets = [(parts[1], imported.module)]
        else:
            targets = [(name, f"{SHARED}.{name}") for name, _ in imported.names or ()]
        for target, name in targets:
            if not tree.known(target):
                found.append(
                    f"{where}:{imported.line}: {shown(unit)} imports {name}: {target!r} is no unit of {SHARED}"
                )
            elif allowed is not None and target != unit and target not in allowed:
                found.append(
                    f"{where}:{imported.line}: {shown(unit)} imports {name}: not in the row of {unit} ({TABLE})"
                )
    return found


def form_problems(where: str, tree_ast: ast.AST, imports: list[Imported], tree: SharedTree) -> list[str]:
    """A form's uses of the shared package that take a name outside a unit's __all__ (decision 6)."""
    found = []
    bound: dict[str, str] = {}  # a name in this file -> ROOT or the unit it is bound to

    def exported(unit: str, name: str) -> bool:
        return unit not in tree.packages or name in (tree.exports.get(unit) or frozenset())

    def take(line: int, unit: str, name: str, how: str) -> None:
        if not exported(unit, name):
            found.append(
                f"{where}:{line}: {how} takes {name!r} from {shown(unit)}, which is not in its __all__; a form takes "
                f"only the names a unit exports (AGENTS.md, rule 11)"
            )

    for imported in imports:
        parts = imported.module.split(".")
        if not imported.module or parts[0] != SHARED:
            continue
        if len(parts) > 1 and not tree.known(parts[1]):
            found.append(f"{where}:{imported.line}: imports {imported.module}: {parts[1]!r} is no unit of {SHARED}")
            continue
        if len(parts) > 2 and parts[1] in tree.packages:
            found.append(
                f"{where}:{imported.line}: imports {imported.module}, a module inside {shown(parts[1])}; a form takes "
                f"only the names in {shown(parts[1])}'s __all__ (AGENTS.md, rule 11)"
            )
            continue
        if imported.dynamic:
            continue
        if imported.names is None:  # `import goldilocks_workbench[.unit] [as alias]`
            if imported.alias:
                bound[imported.alias] = parts[1] if len(parts) > 1 else ROOT
            else:
                bound[SHARED] = ROOT
            continue
        for name, asname in imported.names:
            if len(parts) == 1:
                if tree.known(name):
                    bound[asname or name] = name
                else:
                    found.append(f"{where}:{imported.line}: imports {name!r} from {SHARED}, which is no unit")
            else:
                take(imported.line, parts[1], name, f"from {imported.module} import")
    for node in ast.walk(tree_ast):
        if not isinstance(node, ast.Attribute) or node.attr.startswith("__"):
            continue
        chain: list[str] = []
        value: ast.expr = node.value
        while isinstance(value, ast.Attribute):
            chain.insert(0, value.attr)
            value = value.value
        if not isinstance(value, ast.Name) or value.id not in bound:
            continue
        unit = bound[value.id]
        text = ".".join([value.id, *chain, node.attr])
        if unit == ROOT and not chain:
            if not tree.known(node.attr):
                found.append(f"{where}:{node.lineno}: {text}: {node.attr!r} is no unit of {SHARED}")
        elif unit == ROOT and len(chain) == 1 and tree.known(chain[0]):
            take(node.lineno, chain[0], node.attr, text)
        elif unit != ROOT and not chain:
            take(node.lineno, unit, node.attr, text)
    return found


def export_problems(tree: SharedTree) -> list[str]:
    """Names in the literal __all__ of two units: each name has one home (decision 6)."""
    homes: dict[str, list[str]] = {}
    for unit, names in sorted(tree.exports.items()):
        for name in names or ():
            homes.setdefault(name, []).append(unit)
    return [
        f"{SHARED_SOURCE.as_posix()}: {name!r} is exported by {' and '.join(units)}; each name has one home"
        for name, units in sorted(homes.items())
        if len(units) > 1
    ]


def problems(root: Path) -> tuple[list[str], int]:
    found = table_problems(LAYERS)
    count = 0
    tree = shared_tree(root)
    source = root / SHARED_SOURCE
    found += [
        f"{SHARED_SOURCE.as_posix()}/{unit}: no row in the table of imports between the shared package's units "
        f"({TABLE}); add one"
        for unit in sorted(tree.units - set(LAYERS))
    ]
    found += export_problems(tree)
    for package in sorted(p for p in (root / "packages").glob("*") if p.is_dir() and not skipped(p.name)):
        folder = package.name
        if folder not in RULES:
            found.append(f"packages/{folder}: no import rule in tools/checks/import_boundary.py; add one")
            continue
        module = RULES[folder][0]
        for path in python_files(package):
            count += 1
            where = path.relative_to(root).as_posix()
            try:
                tree_ast = ast.parse(path.read_bytes(), filename=where)
            except SyntaxError as error:
                found.append(f"{where}:{error.lineno}: cannot be parsed")
                continue
            in_shared = path.is_relative_to(source)
            if in_shared:
                relative = path.relative_to(source)
                package_name = ".".join([SHARED, *relative.parts[:-1]])
                imports = read_imports(tree_ast, package_name, strict=True)
                found += layer_problems(where, unit_of(relative), imports, tree)
            else:
                imports = read_imports(tree_ast)
                if folder != "workbench":
                    found += form_problems(where, tree_ast, imports, tree)
            for imported in imports:
                if not imported.module:
                    continue
                why = reason(folder, imported.module.split(".")[0])
                if why:
                    found.append(f"{where}:{imported.line}: {module} imports {imported.module}: {why}")
    return found, count


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parents[2]
    found, count = problems(root)
    for line in found:
        print(f"  {line}")
    if found:
        print("import-boundary: imports above cross a boundary between packages, or between the shared package's units")
        return 1
    print(f"import-boundary: ok ({count} files)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
