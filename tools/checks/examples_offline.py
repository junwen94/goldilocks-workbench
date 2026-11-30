"""The offline examples gate (plan, M1; D10): every example of every tool in every package's module list runs offline,
and a failure fails check.

D10: "check runs every tool's examples offline, with AiiDA and the MLIPs replaced by stand-ins, and they gate merges".
Each example is called as a model would call it: an AI message with one tool call, into a LangGraph tool node built by
``tool_node`` for the example's form, so it takes the dispatch path with its checks, cap and store. It runs on the
synchronous and on the asynchronous path. A pause is answered with the example's ``answers``, in order. The call must
end in a result, or in the error kind the example names (``Example.error``), such as a form's limit refusing it.

Each run gets a scratch folder of its own as the working directory, ``HOME``, the temporary folder and the XDG,
AiiDA, Hugging Face and torch locations, and the module's stand-ins (``ToolModule.offline``) are set up inside it, so
that they and the tool see the same places. In Python the network is blocked (name lookups, and connections and
datagrams to internet addresses, loopback included) and so is starting a program, except the programs the stand-ins
name (``StandIns``); the content of every path ``git status`` lists is compared before and after, so a change shows
on a tree that was not clean too; a failure names what the gate blocked. A C extension that opens its own sockets is
not caught: stand-ins keep a module's tools off real services. A module whose tools submit, delete or run scripts
cannot be registered without stand-ins.

Usage: python tools/checks/examples_offline.py [--module NAME]   (prints "examples-offline: ok (...)", or each problem
and exits 1). With ``--module`` it runs one module's examples, the one-command check of a new module (hook 14).
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import importlib
import inspect
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
from collections.abc import Iterator, Sequence
from contextlib import contextmanager, nullcontext
from pathlib import Path
from typing import Any

try:
    _posixsubprocess: Any = importlib.import_module("_posixsubprocess")
except ImportError:  # not on Windows
    _posixsubprocess = None

BLOCKED = "the network is blocked in the offline examples gate"
NO_PROGRAMS = "starting a program is blocked in the offline examples gate"
REPOSITORY = Path(__file__).resolve().parents[2]
LOCATIONS = (
    "HOME",
    "TMPDIR",
    "XDG_CONFIG_HOME",
    "XDG_CACHE_HOME",
    "XDG_DATA_HOME",
    "XDG_STATE_HOME",
    "AIIDA_PATH",
    "HF_HOME",
    "TORCH_HOME",
)
"""Environment variables that point where a tool may write, each sent into the scratch folder."""
SPAWNS = frozenset({"posix_spawn", "posix_spawnp"})
"""The ``os`` functions that start a program the stand-ins named, as subprocess does; the others are refused."""


def all_modules() -> tuple[Any, ...]:
    """Every package's modules: the shared package's, the agent's and Ada's."""
    from goldilocks_ada.modules import MODULES as ada
    from goldilocks_agent.modules import MODULES as agent
    from goldilocks_workbench.modules import MODULES as shared

    return (*shared, *agent, *ada)


BLOCKED_ATTEMPTS: list[str] = []
"""What the gate refused during the current run, for the problem it reports."""


@contextmanager
def no_network() -> Iterator[None]:
    """In Python, refuse every name lookup, and every connection and datagram to an internet address, loopback
    included, as long as the block lasts. Local sockets (``socketpair``, Unix sockets), which asyncio uses, still
    work."""
    names = ("getaddrinfo", "gethostbyname", "gethostbyname_ex", "gethostbyaddr", "getnameinfo", "create_connection")
    real_functions = {name: getattr(socket, name) for name in names}
    methods = ("connect", "connect_ex", "sendto", "sendmsg")
    real_methods = {name: getattr(socket.socket, name) for name in methods}

    def refusing(name: str) -> Any:
        def refuse(*args: object, **kwargs: object) -> Any:
            BLOCKED_ATTEMPTS.append(f"the network ({name})")
            raise OSError(BLOCKED)

        return refuse

    def guarded(name: str) -> Any:
        real = real_methods[name]

        def method(self: Any, *args: Any, **kwargs: Any) -> Any:
            if self.family in (socket.AF_INET, socket.AF_INET6):
                BLOCKED_ATTEMPTS.append(f"the network ({name} {args[-1] if args else ''})".rstrip())
                raise OSError(BLOCKED)
            return real(self, *args, **kwargs)

        return method

    for name in names:
        setattr(socket, name, refusing(name))
    for name in methods:
        setattr(socket.socket, name, guarded(name))
    try:
        yield
    finally:
        for name, real in real_functions.items():
            setattr(socket, name, real)
        for name, real in real_methods.items():
            setattr(socket.socket, name, real)


@contextmanager
def no_programs(allowed: set[Path]) -> Iterator[None]:
    """Refuse to start a program, by subprocess (asyncio's included), ``os.system``, the spawn and exec functions and
    multiprocessing's spawn, as long as the block lasts; a subprocess or ``os.posix_spawn`` whose program resolves, as
    the child would find it, to a path in ``allowed``, which the stand-ins named, without a shell, still starts."""
    real_child = subprocess.Popen._execute_child  # type: ignore[attr-defined]
    signature = inspect.signature(real_child)
    names = ("system", "posix_spawn", "posix_spawnp", "spawnv", "spawnve", "spawnvp", "spawnvpe", "execv", "execve")
    real = [(name, getattr(os, name)) for name in names if hasattr(os, name)]

    def child(self: Any, *args: Any, **kwargs: Any) -> Any:
        bound = signature.bind(self, *args, **kwargs)
        command, executable = bound.arguments["args"], bound.arguments.get("executable")
        shell, env, cwd = bound.arguments.get("shell", False), bound.arguments.get("env"), bound.arguments.get("cwd")
        program = executable or (command if isinstance(command, str | bytes | os.PathLike) else command[0])
        program = os.fsdecode(program)
        found = _as_the_child_finds(program, env, cwd)
        if not shell and found is not None and found.resolve() in allowed:
            return real_child(self, *args, **kwargs)
        BLOCKED_ATTEMPTS.append(f"a program ({program})")
        raise OSError(NO_PROGRAMS)

    def refusing(name: str) -> Any:
        def refuse(*args: object, **kwargs: object) -> Any:
            BLOCKED_ATTEMPTS.append(f"a program (os.{name})")
            raise OSError(NO_PROGRAMS)

        return refuse

    def spawning(name: str, function: Any) -> Any:
        """``os.posix_spawn``, which subprocess uses for some calls (``close_fds=False``, say), or ``posix_spawnp``:
        the program starts if the path resolves, as the call finds it, to a path in ``allowed``."""

        def spawn(path: Any, *args: Any, **kwargs: Any) -> Any:
            program = os.fsdecode(path)
            found = Path.cwd() / program if name == "posix_spawn" else _as_the_child_finds(program, None, None)
            if found is not None and found.resolve() in allowed:
                return function(path, *args, **kwargs)
            BLOCKED_ATTEMPTS.append(f"a program (os.{name})")
            raise OSError(NO_PROGRAMS)

        return spawn

    subprocess.Popen._execute_child = child  # type: ignore[attr-defined]
    for name, function in real:
        setattr(os, name, spawning(name, function) if name in SPAWNS else refusing(name))
    # multiprocessing's spawn and forkserver start Python through _posixsubprocess directly; subprocess keeps its own
    # reference, taken at import, so the stand-ins' programs still start.
    real_fork_exec = getattr(_posixsubprocess, "fork_exec", None) if _posixsubprocess is not None else None
    if real_fork_exec is not None:
        _posixsubprocess.fork_exec = refusing("_posixsubprocess.fork_exec")
    try:
        yield
    finally:
        subprocess.Popen._execute_child = real_child  # type: ignore[attr-defined]
        for name, function in real:
            setattr(os, name, function)
        if real_fork_exec is not None:
            _posixsubprocess.fork_exec = real_fork_exec


def _as_the_child_finds(program: str, env: Any, cwd: Any) -> Path | None:
    """The file a child process started with these arguments runs: a path with a separator is taken from its working
    directory, a bare name searched on the PATH of its environment (``os.get_exec_path``), as subprocess does."""
    base = Path(os.fsdecode(cwd)) if cwd is not None else Path.cwd()
    if os.sep in program:
        return base / program
    folders = [base / os.fsdecode(folder) for folder in os.get_exec_path(env)]
    found = shutil.which(program, path=os.pathsep.join(str(folder) for folder in folders))
    return Path(found) if found is not None else None


@contextmanager
def scratch_folder() -> Iterator[str]:
    """A temporary folder as the working directory and every location in ``LOCATIONS``, all put back afterwards."""
    cwd = os.getcwd()
    saved = {name: os.environ.get(name) for name in LOCATIONS}
    saved_tempdir = tempfile.tempdir
    with tempfile.TemporaryDirectory(prefix="goldilocks-examples-") as folder:
        os.chdir(folder)
        for name in LOCATIONS:
            os.environ[name] = folder
        tempfile.tempdir = folder
        try:
            yield folder
        finally:
            os.chdir(cwd)
            tempfile.tempdir = saved_tempdir
            for name, value in saved.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value


def repository_state(root: Path = REPOSITORY) -> dict[str, str] | None:
    """Each path ``git status`` lists, untracked files included, with its status and a hash of its content, or None
    where git cannot say. A second change to a file already changed or untracked so shows, on a tree that was not
    clean. Ignored paths are left out: the environments and caches, where importing writes bytecode."""
    try:
        done = subprocess.run(
            ["git", "-C", str(root), "status", "--porcelain=v1", "-z", "--untracked-files=all"],
            capture_output=True,
            check=False,
        )
    except OSError:
        return None
    if done.returncode != 0:
        return None
    state: dict[str, str] = {}
    entries = iter(done.stdout.split(b"\0"))
    for entry in entries:
        if not entry:
            continue
        status, path = entry[:2].decode(), os.fsdecode(entry[3:])
        if status[0] in "RC":
            next(entries, None)  # the path it was renamed or copied from
        state[path] = f"{status} {_content(root / path)}"
    return state


def _content(path: Path) -> str:
    """A hash of what is at the path: a file's bytes, a link's target, or that it is a folder or absent."""
    if path.is_symlink():
        return "link " + hashlib.sha256(os.fsencode(os.readlink(path))).hexdigest()
    if path.is_dir():
        return "folder"
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return "absent"


def run_example(module: Any, tool: Any, example: Any, *, asynchronous: bool) -> str | None:
    """None if the example ends as it expects, otherwise what went wrong."""
    from langchain_core.messages import AIMessage, ToolMessage
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.graph import START, MessagesState, StateGraph
    from langgraph.types import Command

    from goldilocks_workbench.dispatch import MemoryStore
    from goldilocks_workbench.dispatch.langchain import tool_node
    from goldilocks_workbench.registry import Registry

    builder = StateGraph(MessagesState)
    builder.add_node("tools", tool_node(Registry([module]), MemoryStore(), form=example.form))
    builder.add_edge(START, "tools")
    graph = builder.compile(checkpointer=InMemorySaver())
    config: Any = {"configurable": {"thread_id": "example"}}

    def step(value: Any) -> Any:
        return asyncio.run(graph.ainvoke(value, config)) if asynchronous else graph.invoke(value, config)

    call = {"name": tool.model_name, "args": dict(example.args), "id": "example"}
    answers = list(example.answers)
    try:
        state = step({"messages": [AIMessage("", tool_calls=[call])]})
        while pending := state.get("__interrupt__"):
            if len(pending) > 1:
                return f"pauses with {len(pending)} questions at once"
            if not answers:
                return f"pauses more often than its {len(example.answers)} answers"
            state = step(Command(resume={pending[0].id: answers.pop(0)}))
    except KeyboardInterrupt:
        raise
    except BaseException as error:
        return f"raised {type(error).__name__}: {str(error)[:200]}"
    if answers:
        return f"pauses less often than its {len(example.answers)} answers"
    replies = [message for message in state["messages"] if isinstance(message, ToolMessage)]
    if not replies:
        return "got no answer"
    message = json.loads(str(replies[-1].content))
    kind = message["error"]["kind"] if "error" in message else None
    if example.error is None and kind is not None:
        detail = message["error"].get("message") or message["error"].get("problems")
        return f"ends in an error, {kind}: {detail}"
    if example.error is not None and kind != example.error:
        return f"ends in {kind or 'a result'}, not the {example.error} it expects"
    return None


def check(modules: Sequence[Any], root: Path = REPOSITORY) -> tuple[list[str], int]:
    """Every problem, and the number of examples run."""
    problems: list[str] = []
    examples = 0
    allowed: set[Path] = set()
    before = repository_state(root)
    with no_network(), no_programs(allowed):
        for module in modules:
            for tool in module.tools:
                for number, example in enumerate(tool.examples, start=1):
                    examples += 1
                    for asynchronous in (False, True):
                        label = f"{tool.id}, example {number} ({example.shows}; {'async' if asynchronous else 'sync'})"
                        problem = run_inside(module, tool, example, asynchronous, allowed)
                        if problem:
                            problems.append(f"{label}: {problem}")
    after = repository_state(root)
    if before is not None and after is not None and before != after:
        changed = sorted(path for path in before.keys() | after.keys() if before.get(path) != after.get(path))
        problems.append(f"the examples changed the repository: {'; '.join(changed)}")
    return problems, examples


def run_inside(module: Any, tool: Any, example: Any, asynchronous: bool, allowed: set[Path]) -> str | None:
    """One run in its own scratch folder, inside the module's stand-ins set up there; what went wrong, with what the
    gate blocked, or None."""
    BLOCKED_ATTEMPTS.clear()
    problem: str | None
    with scratch_folder():
        try:
            stand_ins = module.offline() if module.offline is not None else nullcontext()
            with stand_ins as given:
                allowed.clear()
                allowed |= {Path(program).resolve() for program in getattr(given, "programs", ())}
                problem = run_example(module, tool, example, asynchronous=asynchronous)
        except KeyboardInterrupt:
            raise
        except BaseException as error:
            problem = f"the module's stand-ins failed ({type(error).__name__}: {error})"
        finally:
            allowed.clear()
    if problem and BLOCKED_ATTEMPTS:
        problem += f" (the gate blocked {', '.join(dict.fromkeys(BLOCKED_ATTEMPTS))})"
    return problem


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="examples_offline.py", description="Run every tool's examples offline.")
    parser.add_argument("--module", metavar="NAME", help="run only this module's examples")
    options = parser.parse_args(argv[1:])
    try:
        modules = all_modules()
    except Exception as error:
        print(f"examples-offline: the module lists do not load: {type(error).__name__}: {error}")
        print("examples-offline: FAILED")
        return 1
    if options.module is not None:
        modules = tuple(module for module in modules if module.name == options.module)
        if not modules:
            print(f"examples-offline: no module is called {options.module!r}")
            return 1
    try:
        problems, examples = check(modules)
    except KeyboardInterrupt:
        raise
    except BaseException as error:
        problems, examples = [f"the gate itself stopped: {type(error).__name__}: {error}"], 0
    for problem in problems:
        print(f"examples-offline: {problem}")
    if problems:
        print(f"examples-offline: FAILED ({len(problems)} problems)")
        return 1
    tools = sum(len(module.tools) for module in modules)
    print(f"examples-offline: ok ({examples} examples of {tools} tools, sync and async, network blocked)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
