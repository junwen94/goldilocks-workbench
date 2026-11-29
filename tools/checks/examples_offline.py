"""The offline examples gate (plan, M1; D10): every example of every tool in every package's module list runs offline,
and a failure fails check.

D10: "check runs every tool's examples offline, with AiiDA and the MLIPs replaced by stand-ins, and they gate merges".
Each example is called as a model would call it: an AI message with one tool call, into a LangGraph tool node built by
``tool_node`` for the example's form, so it takes the dispatch path with its checks, cap and store. It runs on the
synchronous and on the asynchronous path. A pause is answered with the example's ``answers``, in order. The call must
end in a result, or in the error kind the example names (``Example.error``), such as a form's limit refusing it.

Every module runs inside its own stand-ins (``ToolModule.offline``). Each run gets a scratch folder of its own as the
working directory, ``HOME``, the temporary folder and the XDG, AiiDA, Hugging Face and torch locations. In Python the
network is blocked (name lookups, connections and datagrams to internet addresses) and so is starting a program, and
the repository's files are compared before and after (``git status``). A C extension that opens its own sockets is
not caught; the stand-ins keep a module's tools off real services. A module whose tools submit, delete or run scripts
cannot be registered without stand-ins (``registry.registry``).

Usage: python tools/checks/examples_offline.py [--module NAME]   (prints "examples-offline: ok (...)", or each problem
and exits 1). With ``--module`` it runs one module's examples, the one-command check of a new module (hook 14).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import socket
import subprocess
import sys
import tempfile
from collections.abc import Iterator, Sequence
from contextlib import contextmanager, nullcontext
from pathlib import Path
from typing import Any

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


def all_modules() -> tuple[Any, ...]:
    """Every package's modules: the shared package's, the agent's and Ada's."""
    from goldilocks_ada.modules import MODULES as ada
    from goldilocks_agent.modules import MODULES as agent
    from goldilocks_workbench.modules import MODULES as shared

    return (*shared, *agent, *ada)


@contextmanager
def no_network() -> Iterator[None]:
    """In Python, refuse every name lookup, and every connection and datagram to an internet address, as long as the
    block lasts. Local sockets (``socketpair``, Unix sockets), which asyncio uses, still work."""
    names = ("getaddrinfo", "gethostbyname", "gethostbyname_ex", "gethostbyaddr", "getnameinfo", "create_connection")
    real_functions = {name: getattr(socket, name) for name in names}
    methods = ("connect", "connect_ex", "sendto", "sendmsg")
    real_methods = {name: getattr(socket.socket, name) for name in methods}

    def refuse(*args: object, **kwargs: object) -> Any:
        raise OSError(BLOCKED)

    def guarded(name: str) -> Any:
        real = real_methods[name]

        def method(self: Any, *args: Any, **kwargs: Any) -> Any:
            if self.family in (socket.AF_INET, socket.AF_INET6):
                raise OSError(BLOCKED)
            return real(self, *args, **kwargs)

        return method

    for name in names:
        setattr(socket, name, refuse)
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
def no_programs() -> Iterator[None]:
    """Refuse to start a program, by subprocess (asyncio's included), ``os.system``, the spawn and exec functions, as
    long as the block lasts."""
    targets: list[tuple[Any, str]] = [(subprocess.Popen, "_execute_child")]
    targets += [
        (os, name)
        for name in (
            "system",
            "posix_spawn",
            "posix_spawnp",
            "spawnv",
            "spawnve",
            "spawnvp",
            "spawnvpe",
            "execv",
            "execve",
        )
        if hasattr(os, name)
    ]
    real = [(owner, name, getattr(owner, name)) for owner, name in targets]

    def refuse(*args: object, **kwargs: object) -> Any:
        raise OSError(NO_PROGRAMS)

    for owner, name, _ in real:
        setattr(owner, name, refuse)
    try:
        yield
    finally:
        for owner, name, function in real:
            setattr(owner, name, function)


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


def repository_state(root: Path = REPOSITORY) -> str | None:
    """``git status`` of the repository, untracked files included, or None where git cannot say."""
    try:
        done = subprocess.run(
            ["git", "-C", str(root), "status", "--porcelain", "--untracked-files=all"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return None
    return done.stdout if done.returncode == 0 else None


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
    before = repository_state(root)
    with no_network(), no_programs():
        for module in modules:
            try:
                stand_ins = module.offline() if module.offline is not None else nullcontext()
                with stand_ins:
                    for tool in module.tools:
                        for number, example in enumerate(tool.examples, start=1):
                            examples += 1
                            for asynchronous in (False, True):
                                with scratch_folder():
                                    problem = run_example(module, tool, example, asynchronous=asynchronous)
                                if problem:
                                    path = "async" if asynchronous else "sync"
                                    problems.append(f"{tool.id}, example {number} ({example.shows}; {path}): {problem}")
            except KeyboardInterrupt:
                raise
            except BaseException as error:
                problems.append(f"module {module.name}: its stand-ins failed ({type(error).__name__}: {error})")
    after = repository_state(root)
    if before is not None and after is not None and before != after:
        changed = sorted(set(after.splitlines()) ^ set(before.splitlines()))
        problems.append(f"the examples changed the repository: {'; '.join(changed)}")
    return problems, examples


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
