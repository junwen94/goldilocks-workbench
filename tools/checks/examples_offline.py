"""The offline examples gate (plan, M1; D10): every example of every tool in every package's module list runs offline,
and a failure fails check.

D10: "check runs every tool's examples offline, with AiiDA and the MLIPs replaced by stand-ins, and they gate merges".
Each example is called as a model would call it: an AI message with one tool call, into a LangGraph tool node built by
``tool_node`` for the example's form, so it takes the dispatch path with its checks, cap and store. It runs on the
synchronous and on the asynchronous path. A pause is answered with the example's ``answers``, in order. The call must
end in a result, or in the error kind the example names (``Example.error``), such as a form's limit refusing it.

Every module runs inside its own stand-ins (``ToolModule.offline``), with the network blocked and a scratch folder as
the working directory and ``HOME``, so an example can neither reach a service nor write into the repository. A module
whose tools submit, delete or run scripts cannot be registered without stand-ins (``registry.registry``).

Usage: python tools/checks/examples_offline.py [--module NAME]   (prints "examples-offline: ok (...)", or each problem
and exits 1). With ``--module`` it runs one module's examples, the one-command check of a new module (hook 14).
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import sys
import tempfile
from collections.abc import Iterator, Sequence
from contextlib import contextmanager, nullcontext
from typing import Any

BLOCKED = "the network is blocked in the offline examples gate"


def all_modules() -> tuple[Any, ...]:
    """Every package's modules: the shared package's, the agent's and Ada's."""
    from goldilocks_ada.modules import MODULES as ada
    from goldilocks_agent.modules import MODULES as agent
    from goldilocks_workbench.modules import MODULES as shared

    return (*shared, *agent, *ada)


@contextmanager
def no_network() -> Iterator[None]:
    """Refuse every name lookup and every connection to an internet address, as long as the block lasts."""
    real = (socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo, socket.create_connection)

    def refuse(*args: object, **kwargs: object) -> Any:
        raise OSError(BLOCKED)

    def connect(self: Any, address: Any) -> None:
        if self.family in (socket.AF_INET, socket.AF_INET6):
            raise OSError(BLOCKED)
        real[0](self, address)

    def connect_ex(self: Any, address: Any) -> int:
        if self.family in (socket.AF_INET, socket.AF_INET6):
            raise OSError(BLOCKED)
        return real[1](self, address)

    socket.socket.connect, socket.socket.connect_ex = connect, connect_ex  # type: ignore[method-assign]
    socket.getaddrinfo, socket.create_connection = refuse, refuse
    try:
        yield
    finally:
        socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo, socket.create_connection = real  # type: ignore[method-assign]


@contextmanager
def scratch_folder() -> Iterator[str]:
    """A temporary folder as the working directory and ``HOME``, both put back afterwards."""
    cwd, home = os.getcwd(), os.environ.get("HOME")
    with tempfile.TemporaryDirectory(prefix="goldilocks-examples-") as folder:
        os.chdir(folder)
        os.environ["HOME"] = folder
        try:
            yield folder
        finally:
            os.chdir(cwd)
            if home is None:
                os.environ.pop("HOME", None)
            else:
                os.environ["HOME"] = home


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
        while state.get("__interrupt__"):
            if not answers:
                return f"pauses more often than its {len(example.answers)} answers"
            state = step(Command(resume=answers.pop(0)))
    except Exception as error:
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


def check(modules: Sequence[Any]) -> tuple[list[str], int]:
    """Every problem, and the number of examples run."""
    problems: list[str] = []
    examples = 0
    with scratch_folder(), no_network():
        for module in modules:
            try:
                stand_ins = module.offline() if module.offline is not None else nullcontext()
                with stand_ins:
                    for tool in module.tools:
                        for number, example in enumerate(tool.examples, start=1):
                            examples += 1
                            for asynchronous in (False, True):
                                problem = run_example(module, tool, example, asynchronous=asynchronous)
                                if problem:
                                    path = "async" if asynchronous else "sync"
                                    problems.append(f"{tool.id}, example {number} ({example.shows}; {path}): {problem}")
            except Exception as error:
                problems.append(f"module {module.name}: its stand-ins failed ({type(error).__name__}: {error})")
    return problems, examples


def main(argv: list[str]) -> int:
    try:
        modules = all_modules()
    except Exception as error:
        print(f"examples-offline: the module lists do not load: {type(error).__name__}: {error}")
        print("examples-offline: FAILED")
        return 1
    if len(argv) > 2 and argv[1] == "--module":
        modules = tuple(module for module in modules if module.name == argv[2])
        if not modules:
            print(f"examples-offline: no module is called {argv[2]!r}")
            return 1
    problems, examples = check(modules)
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
