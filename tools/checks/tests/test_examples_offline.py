"""Tests of tools/checks/examples_offline.py, the offline examples gate (plan, M1; D10)."""

import importlib.util
import os
import socket
import sys
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType
from typing import Annotated, Any

import pytest
from langgraph.types import interrupt
from pydantic import BaseModel, ConfigDict

from goldilocks_workbench.contracts import DIMENSIONLESS, ErrorEnvelope, Unit
from goldilocks_workbench.registry import Example, Form, SideEffect, ToolContext, ToolModule, ToolSpec

SCRIPT = Path(__file__).resolve().parents[1] / "examples_offline.py"
REPO = Path(__file__).resolve().parents[3]


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("examples_offline_check", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


GATE = load()
STAND_INS: list[str] = []


class Query(BaseModel):
    model_config = ConfigDict(extra="forbid")
    formula: str


class Found(BaseModel):
    count: Annotated[int, Unit(DIMENSIONLESS)]


def count(args: Query, context: ToolContext) -> Found:
    return Found(count=len(args.formula))


def limited(args: Query, context: ToolContext) -> Found | ErrorEnvelope:
    most = context.limits.get("max_atoms")
    if isinstance(most, int) and len(args.formula) > most:
        return ErrorEnvelope(kind="over_limit", retriable=False, message=f"at most {most}", next_steps="Ask for less.")
    return Found(count=len(args.formula))


def online(args: Query, context: ToolContext) -> Found:
    with urllib.request.urlopen("http://example.com", timeout=1):
        return Found(count=1)


def asks(args: Query, context: ToolContext) -> Found:
    answer = interrupt({"question": "which?"})
    return Found(count=len(str(answer)))


def needs_stand_ins(args: Query, context: ToolContext) -> Found:
    if not STAND_INS:
        raise RuntimeError("no scheduler")
    return Found(count=len(STAND_INS))


def writes(args: Query, context: ToolContext) -> Found:
    Path("draft.txt").write_text(os.environ["HOME"])
    return Found(count=1)


def wrong(args: Query, context: ToolContext) -> object:
    return {"count": "many"}


def tool(name: str, run: Any, *examples: Example, **changes: Any) -> ToolSpec:
    fields: dict[str, Any] = {
        "id": f"demo:{name}",
        "version": "1.0.0",
        "summary": "A tool for the tests.",
        "input_model": Query,
        "return_model": Found,
        "run": run,
        "examples": examples or (Example(args={"formula": "Si"}, shows="a formula"),),
        "side_effect": SideEffect.READ_ONLY,
    } | changes
    return ToolSpec(**fields)


def module(*tools: ToolSpec, **changes: Any) -> ToolModule:
    return ToolModule("demo", "Demo", "goldilocks-workbench", frozenset(Form), tools, **changes)


def problems(*tools: ToolSpec, **changes: Any) -> list[str]:
    found, _ = GATE.check([module(*tools, **changes)])
    return list(found)


def test_an_example_that_ends_in_its_result_passes_on_both_paths() -> None:
    found, examples = GATE.check([module(tool("count", count))])
    assert found == [] and examples == 1


def test_an_example_may_expect_a_refusal_by_its_form_s_limit_or_its_arguments() -> None:
    over = Example(args={"formula": "SiO2"}, shows="too large for chat", error="over_limit", form=Form.CHAT)
    fits = Example(args={"formula": "SiO2"}, shows="fine in the agent", form=Form.AGENT)
    refused = Example(args={"formula": 3}, shows="a number is refused", error="invalid_arguments")
    limits = {Form.CHAT: {"max_atoms": 2}}
    assert problems(tool("limited", limited, over, fits, refused), limits=limits) == []


def test_an_example_that_ends_otherwise_fails_and_says_how() -> None:
    expects = Example(args={"formula": "Si"}, shows="expects a refusal", error="over_limit")
    assert problems(tool("count", count, expects)) == [
        "demo:count, example 1 (expects a refusal; sync): ends in a result, not the over_limit it expects",
        "demo:count, example 1 (expects a refusal; async): ends in a result, not the over_limit it expects",
    ]
    found = problems(tool("wrong", wrong))
    assert len(found) == 2 and "ends in an error, invalid_result" in found[0]


def test_the_network_is_blocked_so_a_tool_that_reaches_a_service_fails() -> None:
    found = problems(tool("online", online))
    assert found and "ends in an error, tool_error: The tool failed with URLError." in found[0]
    with GATE.no_network():
        with pytest.raises(OSError, match="blocked"):
            socket.create_connection(("example.com", 80))
        with pytest.raises(OSError, match="blocked"):
            socket.getaddrinfo("example.com", 80)
        left, right = socket.socketpair()
        left.close()
        right.close()
    assert socket.getaddrinfo("localhost", 80)


def test_a_pause_is_answered_from_the_example_s_answers_in_order() -> None:
    answered = Example(args={"formula": "Si"}, shows="a choice", answers=("mp-149",))
    assert problems(tool("asks", asks, answered)) == []
    unanswered = problems(tool("asks", asks))
    assert unanswered and unanswered[0].endswith("pauses more often than its 0 answers")
    extra = Example(args={"formula": "Si"}, shows="two answers", answers=("a", "b"))
    assert problems(tool("asks", asks, extra))[0].endswith("pauses less often than its 2 answers")
    assert problems(tool("count", count, extra))[0].endswith("pauses less often than its 2 answers")


def test_examples_run_inside_the_module_s_stand_ins() -> None:
    @contextmanager
    def scheduler() -> Iterator[None]:
        STAND_INS.append("fake scheduler")
        try:
            yield
        finally:
            STAND_INS.clear()

    submits = tool("submit", needs_stand_ins, side_effect=SideEffect.SUBMITS_TO_CLUSTER)
    assert problems(submits, offline=scheduler) == []
    assert STAND_INS == []

    @contextmanager
    def broken() -> Iterator[None]:
        raise RuntimeError("no recording")
        yield

    assert problems(submits, offline=broken) == ["module demo: its stand-ins failed (RuntimeError: no recording)"]


def test_an_example_writes_into_a_scratch_folder_never_the_repository(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(REPO)
    home = os.environ.get("HOME")
    assert problems(tool("writes", writes)) == []
    assert not (REPO / "draft.txt").exists()
    assert os.getcwd() == str(REPO) and os.environ.get("HOME") == home


def test_main_runs_every_package_s_modules_or_one(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(GATE, "all_modules", lambda: (module(tool("count", count)),))
    assert GATE.main(["examples_offline.py"]) == 0
    assert capsys.readouterr().out == "examples-offline: ok (1 examples of 1 tools, sync and async, network blocked)\n"
    assert GATE.main(["examples_offline.py", "--module", "demo"]) == 0
    capsys.readouterr()
    assert GATE.main(["examples_offline.py", "--module", "nope"]) == 1
    assert "no module is called 'nope'" in capsys.readouterr().out
    monkeypatch.setattr(GATE, "all_modules", lambda: (module(tool("wrong", wrong)),))
    assert GATE.main(["examples_offline.py"]) == 1
    assert capsys.readouterr().out.endswith("examples-offline: FAILED (2 problems)\n")


def test_main_fails_when_a_module_list_does_not_load(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def broken() -> tuple[Any, ...]:
        raise ValueError("bad entry")

    monkeypatch.setattr(GATE, "all_modules", broken)
    assert GATE.main(["examples_offline.py"]) == 1
    assert "the module lists do not load: ValueError: bad entry" in capsys.readouterr().out


def test_the_repository_s_lists_pass() -> None:
    found, _ = GATE.check(GATE.all_modules())
    assert found == []
