"""Tests of tools/checks/examples_offline.py, the offline examples gate (plan, M1; D10)."""

import importlib.util
import os
import socket
import subprocess
import sys
import urllib.request
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType
from typing import Annotated, Any

import pytest
from langgraph.types import interrupt
from pydantic import BaseModel, ConfigDict, JsonValue

from goldilocks_workbench.contracts import DIMENSIONLESS, ErrorEnvelope, Unit
from goldilocks_workbench.registry import Example, Form, SideEffect, StandIns, ToolContext, ToolModule, ToolSpec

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
    works = Example(args={"formula": "Si"}, shows="a formula")
    expects = Example(args={"formula": "Si"}, shows="expects a refusal", error="over_limit")
    assert problems(tool("count", count, works, expects)) == [
        "demo:count, example 2 (expects a refusal; sync): ends in a result, not the over_limit it expects",
        "demo:count, example 2 (expects a refusal; async): ends in a result, not the over_limit it expects",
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

    assert problems(submits, offline=broken) == [
        f"demo:submit, example 1 (a formula; {path}): the module's stand-ins failed (RuntimeError: no recording)"
        for path in ("sync", "async")
    ]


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


def starts_a_program(args: Query, context: ToolContext) -> Found:
    subprocess.run(["true"], check=True)
    return Found(count=1)


def looks_up(args: Query, context: ToolContext) -> Found:
    socket.gethostbyname("example.com")
    return Found(count=1)


def sends_a_datagram(args: Query, context: ToolContext) -> Found:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
        udp.sendto(b"x", ("1.1.1.1", 53))
    return Found(count=1)


def test_programs_name_lookups_and_datagrams_are_blocked_too() -> None:
    for name, run in (("program", starts_a_program), ("lookup", looks_up), ("datagram", sends_a_datagram)):
        found = problems(tool(name, run))
        assert len(found) == 2 and "ends in an error, tool_error" in found[0], (name, found)
    with GATE.no_programs(set()):
        with pytest.raises(OSError, match="starting a program is blocked"):
            subprocess.run(["true"], check=False)
        with pytest.raises(OSError, match="starting a program is blocked"):
            os.system("true")
    assert subprocess.run(["true"], check=False).returncode == 0


def fresh_folder(args: Query, context: ToolContext) -> Found:
    seen = Path("left_behind.txt").exists() or Path(os.environ["TMPDIR"], "left_behind.txt").exists()
    Path("left_behind.txt").write_text("x")
    return Found(count=int(seen))


def test_every_run_gets_a_scratch_folder_of_its_own() -> None:
    found, _ = GATE.check([module(tool("fresh", fresh_folder))])
    assert found == []

    @contextmanager
    def capture() -> Iterator[None]:
        yield

    for name in GATE.LOCATIONS:
        with GATE.scratch_folder() as folder:
            assert os.environ[name] == folder


ANSWERS: list[Any] = []


def records(args: Query, context: ToolContext) -> Found:
    ANSWERS.append(interrupt({"question": "which?"}))
    return Found(count=1)


def test_any_json_answer_reaches_the_tool_unchanged() -> None:
    options: list[JsonValue] = [{}, None, {"pick": 2}, "x", 0]
    for answer in options:
        ANSWERS.clear()
        example = Example(args={"formula": "Si"}, shows="an answer", answers=(answer,))
        assert problems(tool("records", records, example)) == []
        assert ANSWERS[-1] == answer


PROBE = REPO / "zz_examples_offline_probe.txt"


def writes_into_the_repository(args: Query, context: ToolContext) -> Found:
    PROBE.write_text("x")
    return Found(count=1)


def test_a_write_into_the_repository_by_an_absolute_path_is_reported() -> None:
    try:
        found = problems(tool("writes", writes_into_the_repository))
    finally:
        PROBE.unlink(missing_ok=True)
    assert found == ["the examples changed the repository: zz_examples_offline_probe.txt"]


def test_a_second_change_to_a_file_already_changed_or_untracked_is_reported(tmp_path: Path) -> None:
    def git(*args: str) -> None:
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True)

    git("init", "-q")
    (tmp_path / "tracked.txt").write_text("first")
    git("add", "tracked.txt")
    git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "first")
    (tmp_path / "tracked.txt").write_text("changed before the gate")
    (tmp_path / "untracked.txt").write_text("there before the gate")
    (tmp_path / "kept.txt").write_text("left alone")

    def rewrites(args: Query, context: ToolContext) -> Found:
        (tmp_path / "tracked.txt").write_text("changed again")
        (tmp_path / "untracked.txt").write_text("changed again")
        return Found(count=1)

    found, _ = GATE.check([module(tool("rewrites", rewrites))], tmp_path)
    assert found == ["the examples changed the repository: tracked.txt; untracked.txt"]
    assert GATE.check([module(tool("count", count))], tmp_path)[0] == []


def leaves(args: Query, context: ToolContext) -> Found:
    sys.exit(0)


def test_a_tool_that_exits_is_a_failure_not_the_end_of_the_gate(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    found = problems(tool("leaves", leaves))
    assert len(found) == 2 and "raised SystemExit" in found[0]
    monkeypatch.setattr(GATE, "all_modules", lambda: (module(tool("leaves", leaves)),))
    assert GATE.main(["examples_offline.py"]) == 1
    capsys.readouterr()


def test_a_module_flag_without_a_name_is_an_error_not_every_module() -> None:
    with pytest.raises(SystemExit) as stopped:
        GATE.main(["examples_offline.py", "--module"])
    assert stopped.value.code == 2


def runs_fake_sbatch(args: Query, context: ToolContext) -> Found:
    done = subprocess.run(["sbatch", args.formula], capture_output=True, text=True, check=True)
    return Found(count=len(done.stdout.strip()))


def test_stand_ins_may_provide_programs_and_only_those_start() -> None:
    @contextmanager
    def fake_scheduler() -> Iterator[StandIns]:
        folder = Path(os.environ["HOME"]) / "bin"
        folder.mkdir()
        program = folder / "sbatch"
        program.write_text("#!/bin/sh\necho 123\n")
        program.chmod(0o755)
        path = os.environ["PATH"]
        os.environ["PATH"] = f"{folder}{os.pathsep}{path}"
        try:
            yield StandIns(programs=(str(program),))
        finally:
            os.environ["PATH"] = path

    submit = tool("submit", runs_fake_sbatch, side_effect=SideEffect.SUBMITS_TO_CLUSTER)
    assert problems(submit, offline=fake_scheduler) == []
    other = tool("submit", starts_a_program, side_effect=SideEffect.SUBMITS_TO_CLUSTER)
    found = problems(other, offline=fake_scheduler)
    assert found and found[0].endswith("(the gate blocked a program (true))")


SEEN: list[tuple[str, str]] = []


def sees_home(args: Query, context: ToolContext) -> Found:
    SEEN.append(("tool", os.environ["HOME"]))
    return Found(count=1)


def test_stand_ins_and_the_tool_see_the_same_scratch_folder() -> None:
    @contextmanager
    def records_home() -> Iterator[None]:
        SEEN.append(("stand-ins", os.environ["HOME"]))
        yield

    SEEN.clear()
    real_home = os.environ.get("HOME")
    assert problems(tool("home", sees_home), offline=records_home) == []
    assert len(SEEN) == 4 and SEEN[0][1] == SEEN[1][1] != real_home and SEEN[2][1] == SEEN[3][1] != SEEN[0][1]


def test_a_failure_names_what_the_gate_blocked() -> None:
    found = problems(tool("lookup", looks_up))
    assert found[0].endswith("(the gate blocked the network (gethostbyname))")


def test_the_allowance_finds_programs_as_the_child_will(tmp_path: Path) -> None:
    folder = tmp_path / "bin"
    folder.mkdir()
    fake = folder / "ls"
    fake.write_text("#!/bin/sh\necho fake\n")
    fake.chmod(0o755)
    path = os.environ["PATH"]
    os.environ["PATH"] = f"{folder}{os.pathsep}{path}"
    try:
        with GATE.no_programs({fake.resolve()}):
            assert subprocess.run(["ls"], capture_output=True, text=True, check=True).stdout == "fake\n"
            calls: list[Callable[[], object]] = [
                lambda: subprocess.run(["ls", "/"], env={}, capture_output=True, check=False),
                lambda: subprocess.run(["ls", "/"], env={"LANG": "C"}, capture_output=True, check=False),
                lambda: subprocess.run(["./ls"], cwd="/bin", capture_output=True, check=False),
                lambda: subprocess.run(["bin/ls"], cwd="/", capture_output=True, check=False),
            ]
            for call in calls:
                with pytest.raises(OSError, match="starting a program is blocked"):
                    call()
    finally:
        os.environ["PATH"] = path


def test_a_named_program_starts_by_posix_spawn_too_and_no_other_does(tmp_path: Path) -> None:
    fake = tmp_path / "fake"
    fake.write_text("#!/bin/sh\necho fake\n")
    fake.chmod(0o755)
    other = tmp_path / "other"
    other.write_text("#!/bin/sh\necho other\n")
    other.chmod(0o755)
    with GATE.no_programs({fake.resolve()}):
        for close_fds in (True, False):
            done = subprocess.run([str(fake)], close_fds=close_fds, capture_output=True, text=True, check=True)
            assert done.stdout == "fake\n"
        pid = os.posix_spawn(
            str(fake),
            [str(fake)],
            dict(os.environ),
            file_actions=[(os.POSIX_SPAWN_OPEN, 1, os.devnull, os.O_WRONLY, 0)],
        )
        assert os.waitpid(pid, 0)[1] == 0
        for close_fds in (True, False):
            with pytest.raises(OSError, match="starting a program is blocked"):
                subprocess.run([str(other)], close_fds=close_fds, capture_output=True, check=False)
        with pytest.raises(OSError, match="starting a program is blocked"):
            os.posix_spawn(str(other), [str(other)], dict(os.environ))


def doubled(number: int) -> int:
    return number * 2


def test_multiprocessing_s_spawn_is_blocked_too() -> None:
    import _posixsubprocess
    import multiprocessing

    real = _posixsubprocess.fork_exec
    with GATE.no_programs(set()), pytest.raises(OSError, match="starting a program is blocked"):
        multiprocessing.get_context("spawn").Process(target=doubled, args=(1,)).start()
    assert _posixsubprocess.fork_exec is real
