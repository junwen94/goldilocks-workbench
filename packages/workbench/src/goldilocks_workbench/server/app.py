"""The server kit: the FastAPI app every form serves its agent with (plan, M2: "server kit"; D21.6; D3; hooks 17 and
18; the carry-over list's row "SSE protocol and chat routes").

A form gives ``create_app`` its settings, a function that builds its compiled agent graph on the checkpointer, and its
model layer; ``serve`` runs the app on localhost. The kit holds the data folder's server lock, opens the store and the
checkpointer on the server's loop (``store``), opens the model layer's event log in the data folder unless the form
gave one (``model-calls.jsonl``), wires the model layer's health to the notifier, and serves:

- ``GET /api/status``: the one status (``server.status``);
- ``GET /api/events``: the session owner's events and everyone's, as server-sent events (``server.notify``);
- ``GET``, ``POST /api/projects`` and ``DELETE /api/projects/{key}``: the owner's projects;
- ``GET``, ``POST /api/threads``, ``GET`` and ``DELETE /api/threads/{thread_id}``: the owner's conversations, with a
  conversation's messages and pending card;
- ``POST /api/threads/{thread_id}/turns`` and ``.../answers``: a turn or an answer, streamed as frames
  (``server.conversations``);
- the page's bundled assets, if the form gives their folder, at ``/``.

**Identity only from the session** (hook 17): the owner of every request comes from ``session``, never from the
request's body or path; a local form's session is its one user, the store's default owner. Chat (M18) gives its own
session for its anonymous visitors. A thread or project of another owner is not found (404). Thread IDs are made by
the store, never chosen by the client.
"""

from __future__ import annotations

import contextlib
import fcntl
import os
import socket
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.sse import EventSourceResponse, ServerSentEvent
from fastapi.staticfiles import StaticFiles
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from pydantic import BaseModel, ConfigDict, Field
from starlette.types import ASGIApp

from goldilocks_workbench.models.layer import ModelLayer
from goldilocks_workbench.models.outage import HealthChange
from goldilocks_workbench.models.settings import Role
from goldilocks_workbench.models.usage import EventLog
from goldilocks_workbench.pauses.protocol import FEEDBACK_LENGTH, PauseKinds, UntypedPause
from goldilocks_workbench.server.conversations import Conversations
from goldilocks_workbench.server.frames import CardFrame, to_event
from goldilocks_workbench.server.notify import ClosingEvent, ModelHealthEvent, Notifier
from goldilocks_workbench.server.security import LocalSecurity, check_bind, write_launch_file
from goldilocks_workbench.server.status import Status, collect
from goldilocks_workbench.store.checkpointer import open_checkpointer
from goldilocks_workbench.store.database import open_database
from goldilocks_workbench.store.index import Conversation, Index, NotFound, Project, Refused

GRACEFUL_SHUTDOWN_S = 3
DB_NAME = "goldilocks.db"
EVENT_LOG = "model-calls.jsonl"
LOCK_FILE = "server.lock"
LAUNCH_FILE = "server.json"
TEXT_LENGTH = FEEDBACK_LENGTH

_BODY = ConfigDict(extra="forbid", frozen=True)


@dataclass(frozen=True)
class ServerSettings:
    form: str
    version: str
    data_dir: Path
    """The form's data folder: the store's file and the launch file go here, 0700."""
    port: int
    """A fixed port, 1 to 65535. 0 is refused: the Host and Origin checks and the launch file need the port before the
    socket is bound, and with 0 the system would pick another."""
    token: str
    host: str = "127.0.0.1"
    static_dir: Path | None = None
    reply_nodes: tuple[str, ...] = ("model",)
    probe_every: float = 5.0

    def __post_init__(self) -> None:
        if not 0 < self.port < 65536:
            raise ValueError(f"the server needs a fixed port from 1 to 65535, not {self.port}")


class LocalApp(FastAPI):
    """FastAPI with the local security outermost, outside even the handler of unexpected errors, so that every
    response, a 500 included, passes its checks and carries its headers."""

    def __init__(self, *, token: str, port: int, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._token = token
        self._port = port

    def build_middleware_stack(self) -> ASGIApp:
        return LocalSecurity(super().build_middleware_stack(), token=self._token, port=self._port)


class Kit:
    """What the routes use, made in the lifespan on the server's loop."""

    def __init__(self, settings: ServerSettings, index: Index, conversations: Conversations, layer: ModelLayer) -> None:
        self.settings = settings
        self.index = index
        self.conversations = conversations
        self.layer = layer
        self.notifier = conversations.notifier


Session = Callable[[Request, Kit], Awaitable[str]]


@dataclass(frozen=True)
class Owned:
    """A conversation and the session owner it belongs to."""

    owner: str
    conversation: Conversation


async def local_session(request: Request, kit: Kit) -> str:
    """A local form's session: its one user, the store's default owner."""
    return await kit.index.default_owner()


class TurnIn(BaseModel):
    model_config = _BODY
    text: str = Field(min_length=1, max_length=TEXT_LENGTH)


class AnswerIn(BaseModel):
    model_config = _BODY
    pause_id: str = Field(min_length=1, max_length=200)
    answer: Any


class ThreadIn(BaseModel):
    model_config = _BODY
    title: str = Field(default="New chat", max_length=TEXT_LENGTH)
    project: str | None = Field(default=None, max_length=128)


class ProjectIn(BaseModel):
    model_config = _BODY
    name: str = Field(min_length=1, max_length=200)
    color: str = Field(default="", max_length=32)
    description: str = Field(default="", max_length=2000)


class HistoryEntry(BaseModel):
    model_config = _BODY
    role: str
    text: str


class ThreadOut(BaseModel):
    model_config = _BODY
    conversation: Conversation
    messages: tuple[HistoryEntry, ...]
    card: CardFrame | None = None


def create_app(
    settings: ServerSettings,
    build_graph: Callable[[BaseCheckpointSaver[Any]], Any],
    layer: ModelLayer,
    *,
    kinds: PauseKinds | None = None,
    session: Session = local_session,
) -> FastAPI:
    """The form's app. ``build_graph`` gets the checkpointer and returns the compiled agent graph."""
    database = settings.data_dir / DB_NAME

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if layer.meter.log is None:
            layer.meter.log = EventLog(settings.data_dir / EVENT_LOG)
        # serve() takes the data folder's lock before it writes the launch file; an app run otherwise takes it here.
        held = getattr(app.state, "server_lock", None) == settings.data_dir
        with contextlib.nullcontext() if held else only_server(settings.data_dir):
            async with open_database(database) as db, open_checkpointer(database) as saver:
                index = Index(db)
                await index.default_owner()
                notifier = Notifier()

                def on_health(change: HealthChange) -> None:
                    notifier.publish(ModelHealthEvent(**change.__dict__))

                conversations = Conversations(
                    build_graph(saver),
                    kinds=kinds or PauseKinds(),
                    notifier=notifier,
                    health=layer.health,
                    probe=lambda role: layer.probe(Role(role)),
                    reply_nodes=settings.reply_nodes,
                    probe_every=settings.probe_every,
                )
                layer.health.subscribe(on_health)
                app.state.kit = Kit(settings, index, conversations, layer)
                try:
                    yield
                finally:
                    layer.health.unsubscribe(on_health)
                    notifier.close()
                    await conversations.close()

    app = LocalApp(
        token=settings.token, port=settings.port, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None
    )

    def kit_of(request: Request) -> Kit:
        kit: Kit = request.app.state.kit
        return kit

    async def owner_of(request: Request, kit: Kit = Depends(kit_of)) -> str:
        return await session(request, kit)

    async def owned(thread_id: str, kit: Kit = Depends(kit_of), owner: str = Depends(owner_of)) -> Owned:
        """The session owner's conversation, checked before any response starts; 404 for another owner's."""
        try:
            return Owned(owner, await kit.index.conversation(owner, thread_id))
        except NotFound as error:
            raise HTTPException(404, "no such conversation") from error

    @app.get("/api/status")
    async def status(kit: Kit = Depends(kit_of), owner: str = Depends(owner_of)) -> Status:
        version = await kit.index.schema_version()
        return collect(settings.form, settings.version, kit.layer, version, kit.conversations.waiting(owner))

    @app.get("/api/events", response_class=EventSourceResponse)
    async def events(kit: Kit = Depends(kit_of), owner: str = Depends(owner_of)) -> AsyncIterator[ServerSentEvent]:
        async with kit.notifier.listen(owner) as queue:
            while True:
                event = await queue.get()
                if isinstance(event, ClosingEvent):
                    return
                yield to_event(event)

    @app.get("/api/projects")
    async def projects(kit: Kit = Depends(kit_of), owner: str = Depends(owner_of)) -> list[Project]:
        return await kit.index.projects(owner)

    @app.post("/api/projects")
    async def create_project(body: ProjectIn, kit: Kit = Depends(kit_of), owner: str = Depends(owner_of)) -> Project:
        return await kit.index.create_project(owner, body.name, body.color, body.description)

    @app.delete("/api/projects/{key}")
    async def delete_project(key: str, kit: Kit = Depends(kit_of), owner: str = Depends(owner_of)) -> dict[str, str]:
        try:
            await kit.index.delete_project(owner, key)
        except NotFound as error:
            raise HTTPException(404, "no such project") from error
        except Refused as error:
            raise HTTPException(409, str(error)) from error
        return {"deleted": key}

    @app.get("/api/threads")
    async def threads(
        project: str | None = None, kit: Kit = Depends(kit_of), owner: str = Depends(owner_of)
    ) -> list[Conversation]:
        return await kit.index.conversations(owner, project)

    @app.post("/api/threads")
    async def start_thread(body: ThreadIn, kit: Kit = Depends(kit_of), owner: str = Depends(owner_of)) -> Conversation:
        try:
            return await kit.index.start_conversation(owner, body.title, body.project)
        except NotFound as error:
            raise HTTPException(404, "no such project") from error

    @app.get("/api/threads/{thread_id}")
    async def thread(thread_id: str, kit: Kit = Depends(kit_of), mine: Owned = Depends(owned)) -> ThreadOut:
        state = await kit.conversations.graph.aget_state({"configurable": {"thread_id": thread_id}})
        messages = (state.values or {}).get("messages", [])
        try:
            card = await kit.conversations.pending_cards(thread_id)
        except UntypedPause:
            card = None
        return ThreadOut(conversation=mine.conversation, messages=tuple(_history(messages)), card=card)

    @app.delete("/api/threads/{thread_id}")
    async def delete_thread(thread_id: str, kit: Kit = Depends(kit_of), mine: Owned = Depends(owned)) -> dict[str, str]:
        async with kit.conversations.lock(thread_id):
            kit.conversations.forget(thread_id)
            await kit.conversations.graph.checkpointer.adelete_thread(thread_id)
            await kit.index.delete_conversation(mine.owner, thread_id)
        return {"deleted": thread_id}

    @app.post("/api/threads/{thread_id}/turns", response_class=EventSourceResponse)
    async def turn(
        thread_id: str, body: TurnIn, kit: Kit = Depends(kit_of), mine: Owned = Depends(owned)
    ) -> AsyncIterator[ServerSentEvent]:
        await kit.index.touch_conversation(mine.owner, thread_id)
        async for frame in kit.conversations.turn(mine.owner, thread_id, body.text):
            yield to_event(frame)

    @app.post("/api/threads/{thread_id}/answers", response_class=EventSourceResponse)
    async def answer(
        thread_id: str, body: AnswerIn, kit: Kit = Depends(kit_of), mine: Owned = Depends(owned)
    ) -> AsyncIterator[ServerSentEvent]:
        async for frame in kit.conversations.answer(mine.owner, thread_id, body.pause_id, body.answer):
            yield to_event(frame)

    if settings.static_dir is not None:
        app.mount("/", StaticFiles(directory=settings.static_dir, html=True), name="page")
    return app


def serve(app: FastAPI, settings: ServerSettings) -> None:
    """Run the app on localhost; refuses any other address (D21.6). The launch file is written once the data folder's
    server lock is held and the port is bound, so that it never names a port another program holds and a second server
    refused on the same folder leaves it alone, and removed when the server stops."""
    with launched(settings, app) as listening:
        config = uvicorn.Config(
            app,
            log_level="warning",
            proxy_headers=False,
            # An open events stream would otherwise hold the shutdown, and a second signal would skip closing the store.
            timeout_graceful_shutdown=GRACEFUL_SHUTDOWN_S,
        )
        uvicorn.Server(config).run(sockets=[listening])


@contextmanager
def launched(settings: ServerSettings, app: FastAPI | None = None) -> Iterator[socket.socket]:
    """The data folder's server lock, a socket bound to the loopback address and port, and the launch file naming them,
    while it is open, in that order: a server refused the lock neither writes nor removes the launch file of the
    server that holds it. The app given is told that the lock is held, so that its start does not take it again."""
    check_bind(settings.host)
    with only_server(settings.data_dir):
        family = socket.AF_INET6 if ":" in settings.host.strip("[]") else socket.AF_INET
        listening = socket.socket(family, socket.SOCK_STREAM)
        try:
            listening.bind((settings.host.strip("[]"), settings.port))
            listening.listen()
            path = settings.data_dir / LAUNCH_FILE
            write_launch_file(path, settings.port, settings.token)
            if app is not None:
                app.state.server_lock = settings.data_dir
            try:
                yield listening
            finally:
                if app is not None:
                    app.state.server_lock = None
                path.unlink(missing_ok=True)
        finally:
            listening.close()


@contextmanager
def only_server(data_dir: Path) -> Iterator[None]:
    """Hold the data folder's server lock while the server runs: a second server on the same folder would keep thread
    locks of its own, and two answers for one pause could both pass."""
    data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor = os.open(data_dir / LOCK_FILE, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RuntimeError(f"another server is using {data_dir}") from error
        yield
    finally:
        os.close(descriptor)


def _history(messages: list[Any]) -> list[HistoryEntry]:
    """The conversation as the page shows it: the user's and the model's words, never tool results."""
    entries = []
    for message in messages:
        if isinstance(message, HumanMessage):
            entries.append(HistoryEntry(role="user", text=str(message.text)))
        elif isinstance(message, AIMessage) and message.text:
            entries.append(HistoryEntry(role="assistant", text=str(message.text)))
    return entries
