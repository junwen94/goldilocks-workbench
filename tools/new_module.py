"""Writes a new tool module from the template, adds it to its package's module list, and runs its examples offline
(plan, M1: "a module scaffold command"; hook 14: "the module template and offline check runnable as one command").

Usage: python tools/new_module.py PACKAGE NAME "Title" [--forms chat,agent,ada] [--no-check]

PACKAGE is ``workbench`` (the shared package, offered to every form unless ``--forms`` says less), ``agent`` or
``ada``. The module is written where the plan puts that package's modules: ``goldilocks_workbench/modules/NAME/`` for
the shared package, ``goldilocks_agent/NAME/`` and ``goldilocks_ada/NAME/`` for the forms. It holds one read-only tool,
``NAME:describe``, with an input model, a return model with units, an example and a test, so that it passes the
registry's rules and the offline gate as written; ``docs/developer/adding-a-tool.md`` says what to change. Adding the
module changes only its folder, its test and one entry in the package's list: no dispatcher or form (D6, D10).
"""

from __future__ import annotations

import keyword
import re
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

NAME = re.compile(r"[a-z][a-z0-9_]*")
LIST_LINE = re.compile(r"^MODULES: tuple\[ToolModule, \.\.\.\] = \((?P<entries>[^)]*)\)$", re.MULTILINE)
"""The package's list, on one line or wrapped by ruff, entries separated by commas."""
WIDTH = 120
FORMS = ("chat", "agent", "ada")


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

TOOLS = '''"""{title}'s tools (plan, M1's module template; D10). Replace the template tool with the module's own."""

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
    """The tool itself: no LLM call (D11); an error is returned or raised as an ErrorEnvelope."""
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

INIT = '''"""{title} (plan, M1's module template; D6, D10). Listed in ``{list_import}.MODULES``."""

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

TEST = '''"""{title}: the module registers, and its examples end as they say (plan, M1; D10)."""

from goldilocks_workbench.dispatch import MemoryStore, dispatch
from goldilocks_workbench.registry import Registry, ToolContext

from {package_import} import MODULE


def test_the_module_registers_and_its_examples_end_as_they_say() -> None:
    Registry([MODULE])
    for tool in MODULE.tools:
        for example in tool.examples:
            outcome = dispatch(tool, example.args, ToolContext("example"), store=MemoryStore())
            kind = outcome.error.kind if outcome.error is not None else None
            assert kind == example.error, outcome.content
'''


def plan(root: Path, package_key: str, name: str, title: str, forms: Sequence[str]) -> dict[Path, str]:
    """The files to write, by path; raises ValueError for a name, title or form that would not register."""
    if package_key not in PACKAGES:
        raise ValueError(f"the package is one of {', '.join(PACKAGES)}, not {package_key!r}")
    package = PACKAGES[package_key]
    if not NAME.fullmatch(name) or keyword.iskeyword(name):
        raise ValueError(f"the name is lower-case letters, digits and underscores, and not a Python keyword: {name!r}")
    if not title.strip() or "\n" in title or '"' in title:
        raise ValueError("the title is one line with no double quote")
    unknown = sorted(set(forms) - set(package.forms))
    if unknown or not forms:
        raise ValueError(f"{package.distribution} can be offered by {', '.join(package.forms)} only, not {unknown}")
    source = root / "packages" / package.folder / "src" / package.import_name
    folder = source / package.modules_folder / name if package.modules_folder else source / name
    if folder.exists():
        raise ValueError(f"{folder.relative_to(root)} already exists")
    module_import = ".".join(part for part in (package.import_name, package.modules_folder, name) if part)
    list_import = f"{package.import_name}.modules"
    values = {
        "name": name,
        "title": title,
        "distribution": package.distribution,
        "forms": ", ".join(f"Form.{form.upper()}" for form in FORMS if form in forms),
        "package_import": module_import,
        "list_import": list_import,
    }
    test = root / "packages" / package.folder / "tests" / f"test_module_{name}.py"
    if test.exists():
        raise ValueError(f"{test.relative_to(root)} already exists")
    list_file = source / package.list_module
    return {
        folder / "__init__.py": INIT.format(**values),
        folder / "tools.py": TOOLS.format(**values),
        test: TEST.format(**values),
        list_file: with_entry(list_file.read_text(encoding="utf-8"), module_import, name),
    }


def with_entry(text: str, module_import: str, name: str) -> str:
    """The module list's text with the new module imported and appended to ``MODULES``."""
    found = LIST_LINE.search(text)
    if found is None:
        raise ValueError("the module list has no 'MODULES: tuple[ToolModule, ...] = (...)' to add to")
    alias = f"{name.upper()}_MODULE"
    entries = [entry.strip() for entry in found.group("entries").split(",") if entry.strip()]
    if alias in entries:
        raise ValueError(f"{alias} is already listed")
    entries.append(alias)
    one_line = "MODULES: tuple[ToolModule, ...] = (" + (f"{alias}," if len(entries) == 1 else ", ".join(entries)) + ")"
    wrapped = "MODULES: tuple[ToolModule, ...] = (\n" + "".join(f"    {entry},\n" for entry in entries) + ")"
    line = one_line if len(one_line) <= WIDTH else wrapped
    import_line = f"from {module_import} import MODULE as {alias}\n"
    head, tail = text[: found.start()], text[found.end() :]
    return head.rstrip("\n") + "\n" + import_line + "\n" + line + tail


def tidy(paths: Sequence[Path]) -> None:
    """Sort the imports and format the written files with the repository's ruff, when it is installed beside Python."""
    ruff = Path(sys.executable).parent / "ruff"
    if ruff.exists():
        files = [str(path) for path in paths]
        subprocess.call([str(ruff), "check", "--fix", "--select", "I", "--quiet", *files])
        subprocess.call([str(ruff), "format", "--quiet", *files])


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
    try:
        files = plan(
            root, package_key, name, title, forms or list(PACKAGES.get(package_key, PACKAGES["workbench"]).forms)
        )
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
    return subprocess.call([sys.executable, str(root / "tools" / "checks" / "examples_offline.py"), "--module", name])


if __name__ == "__main__":
    sys.exit(main(sys.argv))
