"""Writes a new tool module from the template, adds it to its package's module list, and runs its examples offline
(plan, M1: "a module scaffold command"; hook 14: "the module template and offline check runnable as one command").

Usage: uv run python tools/new_module.py PACKAGE NAME "Title" [--forms chat,agent,ada] [--no-check]

PACKAGE is ``workbench`` (the shared package, offered to every form unless ``--forms`` says less), ``agent`` or
``ada``. The module is written where the plan puts that package's modules: ``goldilocks_workbench/modules/NAME/`` for
the shared package, ``goldilocks_agent/NAME/`` and ``goldilocks_ada/NAME/`` for the forms. It holds one read-only tool,
``NAME:describe``, with an input model, a return model with units, an example and a test that runs the module's
examples through the offline gate, so that it passes the check as written; ``docs/developer/adding-a-tool.md`` says
what to change. Adding the module changes only its folder, its test and one entry in the package's list: no
dispatcher or form (D6, D10).
"""

from __future__ import annotations

import ast
import keyword
import re
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

NAME = re.compile(r"[a-z][a-z0-9_]*")
FORMS = ("chat", "agent", "ada")
WIDTH = 120
TITLE_LIMIT = 60
NAME_LIMIT = 28
"""The longest module name: the package list's import of the module stays within one line."""


@dataclass(frozen=True)
class Package:
    distribution: str
    import_name: str
    folder: str
    """The package's folder under ``packages/``."""
    list_module: str
    """The file, under the package's source, that holds its ``MODULES`` list."""
    modules_folder: str
    """Where its modules go, under the package's source."""
    forms: tuple[str, ...]


PACKAGES = {
    "workbench": Package(
        "goldilocks-workbench", "goldilocks_workbench", "workbench", "modules/__init__.py", "modules", FORMS
    ),
    "agent": Package("goldilocks-agent", "goldilocks_agent", "agent", "modules.py", "", ("agent",)),
    "ada": Package("goldilocks-ada", "goldilocks_ada", "ada", "modules.py", "", ("ada",)),
}

TOOLS = '''"""{title}: its tools.

Written from the module template (plan, M1; D10): replace the template tool with the module's own.
"""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from goldilocks_workbench.contracts import DIMENSIONLESS, Unit
from goldilocks_workbench.registry import Example, SideEffect, ToolContext, ToolSpec


class DescribeInput(BaseModel):
    """What the model passes: every field typed and described; unknown keys refused (D10)."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, description="The text to describe.")


class DescribeResult(BaseModel):
    """What the tool returns: every number with its unit; a physical quantity as a Value with its evidence (D10)."""

    characters: Annotated[int, Unit(DIMENSIONLESS)] = Field(description="How many characters the text has.")


def describe(args: DescribeInput, context: ToolContext) -> DescribeResult:
    """The tool itself: no LLM call (D11). An error is returned as an ErrorEnvelope, or raised as
    ToolFailure(envelope); a form's limits are in context.limits."""
    return DescribeResult(characters=len(args.text))


DESCRIBE = ToolSpec(
    id="{name}:describe",
    version="0.1.0",
    summary="Count the characters of a text.",
    input_model=DescribeInput,
    return_model=DescribeResult,
    run=describe,
    examples=(Example(args={{"text": "GaAs"}}, shows="a short text"),),
    side_effect=SideEffect.READ_ONLY,
)
'''

INIT = '''"""{title}: the module.

Written from the module template (plan, M1; D6, D10); listed in ``{list_import}.MODULES``.
"""

from goldilocks_workbench.registry import Form, ToolModule

from {package_import}.tools import DESCRIBE

MODULE = ToolModule(
    name="{name}",
    title="{title}",
    package="{distribution}",
    forms=frozenset({{{forms}}}),
    tools=(DESCRIBE,),
)
'''

TEST = '''"""{title}: the module's test.

The module registers, and its examples pass the offline gate (plan, M1; D10), which runs each example as the check
does: through a tool node, in its form with its limits, its pauses answered, inside the module's stand-ins, with the
network and programs blocked.
"""

import importlib.util
import sys
from pathlib import Path

from goldilocks_workbench.registry import Registry

from {package_import} import MODULE


def test_the_module_registers_and_its_examples_pass_the_offline_gate() -> None:
    Registry([MODULE])
    script = Path(__file__).resolve().parents[3] / "tools" / "checks" / "examples_offline.py"
    spec = importlib.util.spec_from_file_location("examples_offline_for_{name}", script)
    assert spec is not None and spec.loader is not None
    gate = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = gate
    spec.loader.exec_module(gate)
    problems, examples = gate.check([MODULE])
    assert problems == [] and examples >= 1
'''


def taken_names(root: Path) -> set[str]:
    """The module and file names already used where any package keeps its modules."""
    names: set[str] = set()
    for package in PACKAGES.values():
        source = root / "packages" / package.folder / "src" / package.import_name
        folder = source / package.modules_folder if package.modules_folder else source
        if folder.is_dir():
            names |= {entry.stem for entry in folder.iterdir() if entry.is_dir() or entry.suffix == ".py"}
    return names


def plan(root: Path, package_key: str, name: str, title: str, forms: Sequence[str]) -> dict[Path, str]:
    """The files to write, by path; raises ValueError for a name, title or form that would not register."""
    if package_key not in PACKAGES:
        raise ValueError(f"the package is one of {', '.join(PACKAGES)}, not {package_key!r}")
    package = PACKAGES[package_key]
    if not NAME.fullmatch(name) or keyword.iskeyword(name):
        raise ValueError(f"the name is lower-case letters, digits and underscores, and not a Python keyword: {name!r}")
    if len(name) > NAME_LIMIT:
        raise ValueError(f"the name is too long: at most {NAME_LIMIT} characters")
    if name in taken_names(root):
        raise ValueError(f"{name!r} is already used by a module or a file where a package keeps its modules")
    printable = title.isprintable() and title.strip() == title
    if not title or not printable or any(mark in title for mark in ('"', "\\", "{", "}")) or len(title) > TITLE_LIMIT:
        raise ValueError(f'the title is one printable line of at most {TITLE_LIMIT} characters, with no " \\ {{ }}')
    unknown = sorted(set(forms) - set(package.forms))
    if unknown or not forms:
        raise ValueError(f"{package.distribution} can be offered by {', '.join(package.forms)} only, not {unknown}")
    source = root / "packages" / package.folder / "src" / package.import_name
    folder = source / package.modules_folder / name if package.modules_folder else source / name
    test = root / "packages" / package.folder / "tests" / f"test_module_{name}.py"
    if test.exists():
        raise ValueError(f"{test.relative_to(root)} already exists")
    module_import = ".".join(part for part in (package.import_name, package.modules_folder, name) if part)
    values = {
        "name": name,
        "title": title,
        "distribution": package.distribution,
        "forms": ", ".join(f"Form.{form.upper()}" for form in FORMS if form in forms),
        "package_import": module_import,
        "list_import": f"{package.import_name}.modules",
    }
    list_file = source / package.list_module
    files = {
        folder / "__init__.py": INIT.format(**values),
        folder / "tools.py": TOOLS.format(**values),
        test: TEST.format(**values),
        list_file: with_entry(list_file.read_text(encoding="utf-8"), module_import, name),
    }
    long_lines = [path.name for path, text in files.items() if any(len(line) > WIDTH for line in text.splitlines())]
    if long_lines:
        raise ValueError(f"the name or title makes a line of {', '.join(long_lines)} longer than {WIDTH} characters")
    return files


def with_entry(text: str, module_import: str, name: str) -> str:
    """The module list's text with the new module imported and appended to ``MODULES``, found by parsing the file."""
    assignment = next(
        (
            node
            for node in ast.parse(text).body
            if isinstance(node, ast.AnnAssign | ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == "MODULES" for t in _targets(node))
            and isinstance(node.value, ast.Tuple)
        ),
        None,
    )
    if assignment is None or assignment.end_lineno is None:
        raise ValueError("the module list has no 'MODULES: tuple[ToolModule, ...] = (...)' to add to")
    value = assignment.value
    assert isinstance(value, ast.Tuple)
    entries = [ast.unparse(element) for element in value.elts]
    alias = f"{name.upper()}_MODULE"
    if alias in entries:
        raise ValueError(f"{alias} is already listed")
    entries.append(alias)
    one_line = "MODULES: tuple[ToolModule, ...] = (" + (f"{alias}," if len(entries) == 1 else ", ".join(entries)) + ")"
    wrapped = "MODULES: tuple[ToolModule, ...] = (\n" + "".join(f"    {entry},\n" for entry in entries) + ")"
    lines = text.splitlines(keepends=True)
    head = "".join(lines[: assignment.lineno - 1]).rstrip("\n")
    tail = "".join(lines[assignment.end_lineno :])
    import_line = f"from {module_import} import MODULE as {alias}"
    line = one_line if len(one_line) <= WIDTH else wrapped
    return f"{head}\n{import_line}\n\n{line}\n{tail}"


def _targets(node: ast.AnnAssign | ast.Assign) -> list[ast.expr]:
    return [node.target] if isinstance(node, ast.AnnAssign) else list(node.targets)


def tidy(paths: Sequence[Path]) -> None:
    """Sort the imports and format the written files with the repository's ruff; says so if ruff cannot run."""
    files = [str(path) for path in paths]
    for arguments in (["check", "--fix", "--select", "I", "--quiet"], ["format", "--quiet"]):
        if subprocess.call([sys.executable, "-m", "ruff", *arguments, *files]) != 0:
            print("new-module: ruff did not run cleanly on the written files; run 'uv run ruff format' yourself")
            return


def main(argv: list[str]) -> int:
    root = Path(__file__).resolve().parents[1]
    arguments = argv[1:]
    check = "--no-check" not in arguments
    arguments = [a for a in arguments if a != "--no-check"]
    forms: list[str] | None = None
    if "--forms" in arguments:
        at = arguments.index("--forms")
        forms = [form for form in arguments[at + 1].split(",") if form] if at + 1 < len(arguments) else []
        del arguments[at : at + 2]
    if len(arguments) != 3:
        print(__doc__.split("\n\n")[1])
        return 2
    package_key, name, title = arguments
    default = list(PACKAGES[package_key].forms) if package_key in PACKAGES else []
    try:
        files = plan(root, package_key, name, title, default if forms is None else forms)
    except ValueError as error:
        print(f"new-module: {error}")
        return 1
    for path, text in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        print(f"new-module: wrote {path.relative_to(root)}")
    tidy(list(files))
    if not check:
        return 0
    sys.stdout.flush()
    return subprocess.call([sys.executable, str(root / "tools" / "checks" / "examples_offline.py"), "--module", name])


if __name__ == "__main__":
    sys.exit(main(sys.argv))
