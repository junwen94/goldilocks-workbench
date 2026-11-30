"""The server kit's turns, answers, cards and outage (plan, M2's proof: "a stale pause ID is refused"; "a fake outage
shows the outage card and resumes"; "counters count retries"; the pause and card protocol; hook 17's owner keys)."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from model_fakes import connection_error, reply
from server_fakes import HEADERS, ORIGIN, TOKEN, app_client, events, new_thread, picked, post_events

from goldilocks_workbench.models import ModelLayer
from goldilocks_workbench.server import ServerSettings, create_app
from goldilocks_workbench.server.app import Kit

CHOOSE_CALL = reply("", [("call-1", "choose_structure", '{"formula": "GaAs"}')])


def kinds(frames: list[tuple[str, dict[str, Any]]]) -> list[str]:
    return [name for name, _ in frames]


def test_a_turn_streams_the_reply_as_text_frames_and_ends(tmp_path: Path) -> None:
    with app_client(tmp_path, reply("Hello from Goldilocks.")) as (client, fake, _):
        thread = new_thread(client)
        frames = post_events(client, f"/api/threads/{thread}/turns", {"text": "hi"})
        assert kinds(frames) == ["text", "end"]
        assert frames[0][1] == {"type": "text", "thread_id": thread, "text": "Hello from Goldilocks."}
        assert frames[-1][1]["status"] == "finished"
        history = client.get(f"/api/threads/{thread}").json()
        assert history["messages"] == [
            {"role": "user", "text": "hi"},
            {"role": "assistant", "text": "Hello from Goldilocks."},
        ]
        assert history["card"] is None
        assert fake.requests[0]["messages"][0] == {"role": "system", "content": "You are Goldilocks."}


def test_a_pause_shows_a_card_and_the_answer_resumes_the_run(tmp_path: Path) -> None:
    with app_client(tmp_path, CHOOSE_CALL, reply("You chose zinc blende.")) as (client, _, _):
        thread = new_thread(client)
        frames = post_events(client, f"/api/threads/{thread}/turns", {"text": "find GaAs"})
        assert kinds(frames) == ["tool_status", "card", "end"]
        assert frames[0][1]["tool"] == "choose_structure" and frames[0][1]["state"] == "started"
        card = frames[1][1]
        assert card["thread_id"] == thread
        [pending] = card["pauses"]
        assert pending["kind"] == "choose"
        assert [o["id"] for o in pending["payload"]["options"]] == ["mp-2534", "mp-8883"]
        assert pending["answer_schema"]["title"] == "ChooseAnswer"
        assert frames[-1][1]["status"] == "paused"
        assert client.get(f"/api/threads/{thread}").json()["card"]["pauses"][0]["pause_id"] == pending["pause_id"]

        answer = {"pause_id": pending["pause_id"], "answer": {"choice": "mp-2534"}}
        frames = post_events(client, f"/api/threads/{thread}/answers", answer)
        assert kinds(frames) == ["tool_status", "text", "end"]
        assert frames[0][1]["state"] == "succeeded"
        assert frames[-1][1]["status"] == "finished"
        assert [a.choice for a in picked] == ["mp-2534"]


def test_a_stale_pause_id_is_refused_and_nothing_runs(tmp_path: Path) -> None:
    with app_client(tmp_path, CHOOSE_CALL, reply("You chose wurtzite.")) as (client, fake, _):
        thread = new_thread(client)
        frames = post_events(client, f"/api/threads/{thread}/turns", {"text": "find GaAs"})
        pause_id = frames[1][1]["pauses"][0]["pause_id"]

        unknown = post_events(
            client, f"/api/threads/{thread}/answers", {"pause_id": "nope", "answer": {"choice": None}}
        )
        assert kinds(unknown) == ["refused", "end"]
        assert unknown[0][1]["reason"] == "not_pending"
        assert unknown[0][1]["pending"] == [pause_id]

        post_events(client, f"/api/threads/{thread}/answers", {"pause_id": pause_id, "answer": {"choice": "mp-8883"}})
        calls = len(fake.requests)
        again = post_events(
            client, f"/api/threads/{thread}/answers", {"pause_id": pause_id, "answer": {"choice": None}}
        )
        assert kinds(again) == ["refused", "end"]
        assert again[0][1] == {
            "type": "refused",
            "thread_id": thread,
            "reason": "not_pending",
            "problems": [],
            "pending": [],
        }
        assert len(fake.requests) == calls
        assert [a.choice for a in picked] == ["mp-8883"]


def test_two_answers_sent_at_once_for_one_pause_pass_only_once(tmp_path: Path) -> None:
    with app_client(tmp_path, CHOOSE_CALL, reply("done")) as (client, _, _):
        thread = new_thread(client)
        frames = post_events(client, f"/api/threads/{thread}/turns", {"text": "find GaAs"})
        pause_id = frames[1][1]["pauses"][0]["pause_id"]
        results: list[str] = []

        def send(choice: str) -> None:
            body = {"pause_id": pause_id, "answer": {"choice": choice}}
            results.append(events(client.post(f"/api/threads/{thread}/answers", json=body).text)[-1][1]["status"])

        workers = [threading.Thread(target=send, args=(choice,)) for choice in ("mp-2534", "mp-8883")]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join()
        assert sorted(results) == ["finished", "refused"]
        assert len(picked) == 1


def test_an_answer_that_does_not_fit_its_pause_is_refused_strictly_and_the_pause_stays(tmp_path: Path) -> None:
    with app_client(tmp_path, CHOOSE_CALL, reply("done")) as (client, fake, _):
        thread = new_thread(client)
        frames = post_events(client, f"/api/threads/{thread}/turns", {"text": "find GaAs"})
        pause_id = frames[1][1]["pauses"][0]["pause_id"]
        calls = len(fake.requests)
        for bad in ({"choice": 1}, {"choice": "mp-2534", "extra": True}, {}, "mp-2534", {"choice": "x", "feedback": 3}):
            refused = post_events(client, f"/api/threads/{thread}/answers", {"pause_id": pause_id, "answer": bad})
            assert kinds(refused) == ["refused", "end"], bad
            assert refused[0][1]["reason"] == "invalid_answer"
            assert refused[0][1]["problems"], bad
            assert refused[0][1]["pending"] == [pause_id]
        both = post_events(
            client, f"/api/threads/{thread}/answers", {"pause_id": pause_id, "answer": {"choice": 1, "other": 2}}
        )
        assert len(both[0][1]["problems"]) == 2  # every problem at once
        assert len(fake.requests) == calls
        assert picked == []
        assert client.get(f"/api/threads/{thread}").json()["card"]["pauses"][0]["pause_id"] == pause_id


def test_text_typed_at_a_pending_card_is_a_rejection_with_feedback(tmp_path: Path) -> None:
    with app_client(tmp_path, CHOOSE_CALL, reply("Understood, no structure.")) as (client, fake, _):
        thread = new_thread(client)
        post_events(client, f"/api/threads/{thread}/turns", {"text": "find GaAs"})
        frames = post_events(client, f"/api/threads/{thread}/turns", {"text": "neither, I want the rocksalt one"})
        assert frames[-1][1]["status"] == "finished"
        assert [(a.choice, a.feedback) for a in picked] == [(None, "neither, I want the rocksalt one")]
        sent = fake.requests[-1]["messages"]
        assert [m["role"] for m in sent] == ["system", "user", "assistant", "tool"]
        assert json.loads(sent[-1]["content"]) == {"declined": True, "feedback": "neither, I want the rocksalt one"}
        state = client.get(f"/api/threads/{thread}").json()["messages"]
        assert [m["text"] for m in state if m["role"] == "user"] == ["find GaAs"]


def test_a_fake_outage_shows_the_outage_card_and_resumes_when_the_model_is_back(tmp_path: Path) -> None:
    script = (connection_error(), connection_error(), connection_error(), reply("Back again."))
    with app_client(tmp_path, *script) as (client, fake, layer):
        back = threading.Event()
        layer.probe = lambda role: back.is_set()  # type: ignore[method-assign]
        thread = new_thread(client)
        received: list[dict[str, Any]] = []
        reader = threading.Thread(target=read_events, args=(client, received), daemon=True)
        reader.start()
        wait_for(lambda: client.app.state.kit.notifier.listeners() == 1)  # type: ignore[attr-defined]

        frames = post_events(client, f"/api/threads/{thread}/turns", {"text": "hi"})
        assert kinds(frames) == ["outage", "end"]
        assert frames[0][1]["role"] == "driver" and frames[0][1]["state"] == "down"
        assert frames[-1][1]["status"] == "waiting_for_model"
        status = client.get("/api/status").json()
        assert status["models"]["driver"]["health"] == "down"
        assert status["waiting_for_model"] == [thread]
        driver = status["models"]["driver"]["usage"]
        assert (driver["calls"], driver["retries"], driver["failures"]) == (3, 2, 3)

        back.set()
        reader.join(timeout=10)
        assert not reader.is_alive(), received
        types = [event["type"] for event in received]
        assert "model_health" in types
        states = [event["state"] for event in received if event["type"] == "run_state"]
        assert states == ["waiting_for_model", "finished"]
        frames_after = [event["frame"] for event in received if event["type"] == "thread_frame"]
        assert [frame["type"] for frame in frames_after][-2:] == ["text", "end"]
        assert frames_after[-1]["status"] == "finished"
        status = client.get("/api/status").json()
        assert status["models"]["driver"]["health"] == "up"
        assert status["waiting_for_model"] == []
        assert status["models"]["driver"]["usage"]["calls"] == 4
        assert client.get(f"/api/threads/{thread}").json()["messages"][-1]["text"] == "Back again."
        assert len(fake.requests) == 4


def read_events(client: TestClient, received: list[dict[str, Any]]) -> None:
    """Read the events stream until a resumed run's frames end."""
    with client.stream("GET", "/api/events") as response:
        buffer = ""
        for chunk in response.iter_text():
            buffer += chunk
            while "\n\n" in buffer:
                block, buffer = buffer.split("\n\n", 1)
                for _, data in events(block + "\n\n"):
                    received.append(data)
                    if data["type"] == "thread_frame" and data["frame"]["type"] == "end":
                        return


def wait_for(condition: Any, seconds: float = 5.0) -> None:
    deadline = time.monotonic() + seconds
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError("timed out")
        time.sleep(0.01)


def test_an_error_that_is_not_an_outage_ends_the_turn_with_its_kind_only(tmp_path: Path) -> None:
    from model_fakes import bad_request

    with app_client(tmp_path, bad_request()) as (client, _, _):
        thread = new_thread(client)
        frames = post_events(client, f"/api/threads/{thread}/turns", {"text": "the secret question"})
        assert kinds(frames) == ["error", "end"]
        assert frames[0][1] == {"type": "error", "thread_id": thread, "kind": "BadRequestError"}
        assert "secret" not in json.dumps(frames)


def test_threads_and_projects_belong_to_the_session_owner(tmp_path: Path) -> None:
    with app_client(tmp_path, reply("hi")) as (client, _, _):
        mine = new_thread(client, "mine")
        project = client.post("/api/projects", json={"name": "Perovskites"}).json()
        assert [p["name"] for p in client.get("/api/projects").json()] == ["Default", "Perovskites"]
        moved = client.post("/api/threads", json={"title": "in project", "project": project["key"]}).json()
        assert [t["thread_id"] for t in client.get("/api/threads", params={"project": project["key"]}).json()] == [
            moved["thread_id"]
        ]
        assert client.delete("/api/projects/default").status_code == 409
        assert client.post("/api/threads", json={"project": "nope"}).status_code == 404
        assert client.post("/api/threads", json={"owner": "someone"}).status_code == 422
        assert client.get("/api/threads/not-a-thread").status_code == 404
        assert client.delete(f"/api/threads/{mine}").status_code == 200
        assert client.get(f"/api/threads/{mine}").status_code == 404


def test_another_owners_thread_is_not_found(tmp_path: Path) -> None:
    """Identity only from the session (hook 17): a session's owner never reaches another owner's thread."""
    owners = {"a": "visitor-a", "b": "visitor-b"}

    async def by_header(request: Request, kit: Kit) -> str:
        owner = owners[request.headers["x-test-visitor"]]
        return await kit.index.ensure_owner(owner)

    with app_client(tmp_path, session=by_header) as (client, _, _):
        theirs = client.post("/api/threads", json={"title": "a's"}, headers={"x-test-visitor": "a"}).json()["thread_id"]
        for method, path in (
            ("GET", f"/api/threads/{theirs}"),
            ("DELETE", f"/api/threads/{theirs}"),
            ("POST", f"/api/threads/{theirs}/turns"),
            ("POST", f"/api/threads/{theirs}/answers"),
        ):
            body = {"text": "x"} if path.endswith("turns") else {"pause_id": "p", "answer": {}}
            response = client.request(method, path, json=body, headers={"x-test-visitor": "b"})
            assert response.status_code == 404, (method, path)
        assert client.get("/api/threads", headers={"x-test-visitor": "b"}).json() == []
        assert len(client.get("/api/threads", headers={"x-test-visitor": "a"}).json()) == 1


def test_a_build_graph_that_returns_no_graph_stops_the_start(tmp_path: Path) -> None:
    app = create_app(
        ServerSettings(form="test", version="0", data_dir=tmp_path / "data", port=8765, token=TOKEN),
        lambda saver: None,
        ModelLayer(),
    )
    with pytest.raises(TypeError, match="compiled graph"), TestClient(app, base_url=ORIGIN, headers=HEADERS):
        pass


def test_an_unexpected_error_still_carries_the_security_headers(tmp_path: Path) -> None:
    with app_client(tmp_path) as (client, _, _):

        async def boom() -> None:
            raise RuntimeError("boom")

        client.app.add_api_route("/api/boom", boom)  # type: ignore[attr-defined]
        client.app.middleware_stack = None  # type: ignore[attr-defined]
        response = TestClient(client.app, base_url=ORIGIN, headers=HEADERS, raise_server_exceptions=False).get(
            "/api/boom"
        )
        assert response.status_code == 500
        assert "content-security-policy" in response.headers
        assert "boom" not in response.text


def test_a_deleted_thread_no_longer_waits_for_the_model(tmp_path: Path) -> None:
    script = (connection_error(), connection_error(), connection_error())
    with app_client(tmp_path, *script) as (client, _, layer):
        layer.probe = lambda role: False  # type: ignore[method-assign]
        thread = new_thread(client)
        post_events(client, f"/api/threads/{thread}/turns", {"text": "hi"})
        assert client.get("/api/status").json()["waiting_for_model"] == [thread]
        assert client.delete(f"/api/threads/{thread}").status_code == 200
        assert client.get("/api/status").json()["waiting_for_model"] == []


def test_a_thread_waits_only_for_its_own_roles_model(tmp_path: Path) -> None:
    script = (connection_error(), connection_error(), connection_error(), reply("Back."))
    with app_client(tmp_path, *script) as (client, _, layer):
        layer.probe = lambda role: role == "driver"  # type: ignore[method-assign]
        layer.health.mark_down("router", "ollama_chat/qwen3.8:27b", "APIConnectionError")
        thread = new_thread(client)
        post_events(client, f"/api/threads/{thread}/turns", {"text": "hi"})
        wait_for(lambda: client.get("/api/status").json()["waiting_for_model"] == [])
        assert client.get(f"/api/threads/{thread}").json()["messages"][-1]["text"] == "Back."
        assert client.get("/api/status").json()["models"]["router"]["health"] == "down"


def test_the_status_counts_every_call_by_role(tmp_path: Path) -> None:
    with app_client(tmp_path, connection_error(), reply("ok", usage=(20, 4))) as (client, _, _):
        thread = new_thread(client)
        post_events(client, f"/api/threads/{thread}/turns", {"text": "hi"})
        status = client.get("/api/status").json()
        assert status["form"] == "test"
        assert status["store_schema_version"] == 1
        driver = status["models"]["driver"]
        assert driver["model"] == "ollama_chat/qwen3.8:27b"
        assert (driver["usage"]["calls"], driver["usage"]["retries"]) == (2, 1)
        assert driver["usage"]["input_tokens"] + driver["usage"]["unknown_usage"] > 0
        assert set(status["models"]) == {"driver", "router", "planner"}


def test_history_is_read_from_the_checkpointer_after_a_restart(tmp_path: Path) -> None:
    with app_client(tmp_path, CHOOSE_CALL) as (client, _, _):
        thread = new_thread(client)
        pause_id = post_events(client, f"/api/threads/{thread}/turns", {"text": "find GaAs"})[1][1]["pauses"][0][
            "pause_id"
        ]
    with app_client(tmp_path, reply("chosen after restart")) as (client, _, _):
        assert client.get(f"/api/threads/{thread}").json()["card"]["pauses"][0]["pause_id"] == pause_id
        frames = post_events(
            client, f"/api/threads/{thread}/answers", {"pause_id": pause_id, "answer": {"choice": "mp-2534"}}
        )
        assert frames[-1][1]["status"] == "finished"
