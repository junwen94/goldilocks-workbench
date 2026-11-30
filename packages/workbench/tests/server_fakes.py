"""A form's app for the server's tests: create_agent on the model layer with a scripted litellm, tools that pause, and
helpers that read server-sent events."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from langchain.agents import create_agent
from langchain_core.tools import tool
from model_fakes import FakeLitellm

from goldilocks_workbench.middleware import RepairOrphanedToolCalls, SingleSystemMessage
from goldilocks_workbench.models import ModelLayer, RetryPolicy, Role
from goldilocks_workbench.server import CHOOSE, ServerSettings, create_app
from goldilocks_workbench.server.app import Session, local_session
from goldilocks_workbench.server.pauses import ChooseAnswer, ChoosePayload, Option, pause

TOKEN = "test-token-0123456789"
PORT = 8765
ORIGIN = f"http://127.0.0.1:{PORT}"
HEADERS = {"Authorization": f"Bearer {TOKEN}", "Host": f"127.0.0.1:{PORT}"}

picked: list[ChooseAnswer] = []


@tool
def choose_structure(formula: str) -> str:
    """Asks the user to choose one of the structures found for a formula."""
    payload = ChoosePayload(
        question=f"Which {formula} structure?",
        options=(Option(id="mp-2534", label="zinc blende"), Option(id="mp-8883", label="wurtzite")),
    )
    answer = pause(CHOOSE, payload)
    picked.append(answer)
    if answer.choice is None:
        return json.dumps({"declined": True, "feedback": answer.feedback})
    return json.dumps({"chosen": answer.choice})


@contextmanager
def app_client(
    tmp_path: Path, *script: Any, session: Session = local_session, **settings: Any
) -> Iterator[tuple[TestClient, FakeLitellm, ModelLayer]]:
    """A running app whose driver answers from the script, and its test client with the token and host set."""
    layer = ModelLayer(retry=RetryPolicy(waits=(0.0, 0.0)))
    fake = FakeLitellm(*script)
    layer.model(Role.DRIVER).client = fake

    def build(saver: Any) -> Any:
        return create_agent(
            layer.model(Role.DRIVER),
            [choose_structure],
            system_prompt="You are Goldilocks.",
            middleware=[SingleSystemMessage(), RepairOrphanedToolCalls()],
            checkpointer=saver,
        )

    options = {"probe_every": 0.01, **settings}
    app = create_app(
        ServerSettings(form="test", version="0.0.0", data_dir=tmp_path / "data", port=PORT, token=TOKEN, **options),
        build,
        layer,
        session=session,
    )
    picked.clear()
    with TestClient(app, base_url=ORIGIN, headers=HEADERS) as client:
        yield client, fake, layer


def events(text: str) -> list[tuple[str, dict[str, Any]]]:
    """The server-sent events in a response body, as (event, data) pairs."""
    found = []
    for block in text.replace("\r\n", "\n").split("\n\n"):
        name, data = "message", []
        for line in block.splitlines():
            if line.startswith("event:"):
                name = line[len("event:") :].strip()
            elif line.startswith("data:"):
                data.append(line[len("data:") :].strip())
        if data:
            found.append((name, json.loads("\n".join(data))))
    return found


def post_events(client: TestClient, path: str, body: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    response = client.post(path, json=body)
    assert response.status_code == 200, response.text
    return events(response.text)


def new_thread(client: TestClient, title: str = "test") -> str:
    response = client.post("/api/threads", json={"title": title})
    assert response.status_code == 200, response.text
    thread_id: str = response.json()["thread_id"]
    return thread_id
