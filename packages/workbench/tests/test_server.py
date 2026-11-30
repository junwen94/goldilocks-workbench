"""The server kit's turns, answers, cards and outage (plan, M2's proof: "a stale pause ID is refused"; "a fake outage
shows the outage card and resumes"; "counters count retries"; the pause and card protocol; hook 17's owner keys)."""

from __future__ import annotations

import asyncio
import gc
import json
import socket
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
from goldilocks_workbench.server import ServerSettings, TextFrame, create_app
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


def test_a_model_that_answers_the_probe_but_fails_again_is_not_announced_again(tmp_path: Path) -> None:
    """Ollama up but unable to load the model: the probe answers, the resumed call fails. Nothing is said again, and
    the resumes back off."""
    script = [connection_error()] * 30
    with app_client(tmp_path, *script) as (client, fake, layer):
        layer.probe = lambda role: True  # type: ignore[method-assign]
        thread = new_thread(client)
        received: list[dict[str, Any]] = []
        kit = client.app.state.kit  # type: ignore[attr-defined]

        async def collect() -> None:
            async with kit.notifier.listen("local") as queue:
                while True:
                    received.append((await queue.get()).model_dump(mode="json"))

        portal_task = client.portal.start_task_soon(collect)  # type: ignore[union-attr]
        post_events(client, f"/api/threads/{thread}/turns", {"text": "hi"})
        time.sleep(0.5)  # 50 probe intervals of 0.01 s
        portal_task.cancel()
        states = [event["state"] for event in received if event["type"] == "run_state"]
        health = [event["health"] for event in received if event["type"] == "model_health"]
        assert states == ["waiting_for_model"]
        assert health == ["down"]
        attempts = len(fake.requests)
        assert 3 < attempts <= 3 * 7, attempts  # backed off: at most a few resumes in half a second
        assert client.get("/api/status").json()["waiting_for_model"] == [thread]


def test_the_server_opens_the_event_log_in_its_data_folder(tmp_path: Path) -> None:
    with app_client(tmp_path, reply("hi")) as (client, _, _):
        thread = new_thread(client)
        post_events(client, f"/api/threads/{thread}/turns", {"text": "hi"})
    log = tmp_path / "data" / "model-calls.jsonl"
    assert [json.loads(line)["outcome"] for line in log.read_text().splitlines()] == ["ok"]


def test_a_second_server_on_the_same_data_folder_is_refused(tmp_path: Path) -> None:
    with app_client(tmp_path):
        with pytest.raises(RuntimeError, match="another server"), app_client(tmp_path):
            pass


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
        return port


def launch_settings(tmp_path: Path, port: int, token: str = TOKEN) -> ServerSettings:
    return ServerSettings(form="test", version="0", data_dir=tmp_path / "data", port=port, token=token)


def test_the_launch_file_names_a_bound_port_and_goes_when_the_server_stops(tmp_path: Path) -> None:
    from goldilocks_workbench.server.app import launched

    port = free_port()
    path = tmp_path / "data" / "server.json"
    with launched(launch_settings(tmp_path, port)) as listening:
        assert listening.getsockname() == ("127.0.0.1", port)
        assert json.loads(path.read_text())["port"] == port
        assert json.loads(path.read_text())["token"] == TOKEN
    assert not path.exists()
    taken = socket.socket()
    taken.bind(("127.0.0.1", 0))
    try:
        with pytest.raises(OSError), launched(launch_settings(tmp_path, taken.getsockname()[1])):
            pass
        assert not path.exists()
    finally:
        taken.close()


def test_a_second_launch_on_the_same_data_folder_leaves_the_first_ones_launch_file(tmp_path: Path) -> None:
    """The server lock comes before the launch file: a second server, on another port, is refused before it writes
    or removes anything, and the first server's shell and status command still find it."""
    from goldilocks_workbench.server.app import launched, serve

    first = launch_settings(tmp_path, free_port(), "first-token-0123456789")
    second = launch_settings(tmp_path, free_port(), "second-token-0123456789")
    path = tmp_path / "data" / "server.json"
    with launched(first):
        with pytest.raises(RuntimeError, match="another server"):
            serve(create_app(second, lambda saver: None, ModelLayer()), second)
        assert json.loads(path.read_text())["token"] == first.token
        assert json.loads(path.read_text())["port"] == first.port
    assert not path.exists()


def test_a_launched_app_starts_under_its_launchs_lock_and_another_app_does_not(tmp_path: Path) -> None:
    from langchain.agents import create_agent

    from goldilocks_workbench.models import Role
    from goldilocks_workbench.server.app import launched

    port = free_port()
    settings = launch_settings(tmp_path, port)
    layer = ModelLayer()

    def build(saver: Any) -> Any:
        return create_agent(layer.model(Role.DRIVER), [], checkpointer=saver)

    served, other = create_app(settings, build, layer), create_app(settings, build, layer)
    origin = f"http://127.0.0.1:{port}"
    headers = {"Authorization": f"Bearer {TOKEN}", "Host": f"127.0.0.1:{port}"}
    with launched(settings, served):
        with TestClient(served, base_url=origin, headers=headers) as client:
            assert client.get("/api/status").status_code == 200
        with pytest.raises(RuntimeError, match="another server"), TestClient(other, base_url=origin, headers=headers):
            pass


def test_the_server_needs_a_fixed_port(tmp_path: Path) -> None:
    for port in (0, -1, 65536):
        with pytest.raises(ValueError, match="fixed port"):
            launch_settings(tmp_path, port)


def test_only_the_reply_nodes_text_reaches_the_chat(tmp_path: Path) -> None:
    from langchain_core.messages import AIMessage

    from goldilocks_workbench.models import ModelHealth
    from goldilocks_workbench.server.conversations import Conversations
    from goldilocks_workbench.server.notify import Notifier
    from goldilocks_workbench.server.pauses import PauseKinds

    class Graph:
        async def astream(self, *args: Any, **kwargs: Any) -> Any:
            yield "messages", (AIMessage("the router's JSON"), {"langgraph_node": "tools"})
            yield "messages", (AIMessage("the reply"), {"langgraph_node": "model"})

        async def aget_state(self, config: Any) -> Any:
            class State:
                interrupts: tuple[Any, ...] = ()

            return State()

    talk = Conversations(Graph(), kinds=PauseKinds(), notifier=Notifier(), health=ModelHealth(), probe=lambda r: True)

    async def go() -> list[str]:
        return [frame.text async for frame in talk.turn("me", "t", "hi") if isinstance(frame, TextFrame)]

    assert asyncio.run(go()) == ["the reply"]


class OutageOnce:
    """A graph whose first run of each thread meets an outage of that thread's role, and whose later runs finish."""

    def __init__(self, roles: dict[str, str]) -> None:
        self.roles = roles
        self.runs: list[str] = []

    async def astream(self, given: Any, config: Any, **kwargs: Any) -> Any:
        from goldilocks_workbench.models import ModelOutage

        thread = config["configurable"]["thread_id"]
        self.runs.append(thread)
        if self.runs.count(thread) == 1:
            raise ModelOutage(self.roles[thread], "ollama_chat/qwen3.8:27b", "APIConnectionError")
        return
        yield  # pragma: no cover

    async def aget_state(self, config: Any) -> Any:
        class State:
            interrupts: tuple[Any, ...] = ()

        return State()


def conversations_on(graph: Any, probe: Any) -> Any:
    from goldilocks_workbench.models import ModelHealth
    from goldilocks_workbench.server.conversations import Conversations
    from goldilocks_workbench.server.notify import Notifier
    from goldilocks_workbench.server.pauses import PauseKinds

    return Conversations(
        graph, kinds=PauseKinds(), notifier=Notifier(), health=ModelHealth(), probe=probe, probe_every=0.01
    )


def test_a_thread_that_starts_waiting_while_the_probes_run_is_resumed_too() -> None:
    """A probe may take seconds, and meanwhile another thread may start waiting for a role the round did not probe:
    the waiter probes it at its next round, rather than stopping and leaving every waiting thread waiting."""
    graph = OutageOnce({"first": "driver", "second": "router"})
    probing, release = threading.Event(), threading.Event()

    def probe(role: str) -> bool:
        probing.set()
        release.wait(5)
        return True

    talk = conversations_on(graph, probe)

    async def go() -> None:
        _ = [frame async for frame in talk.turn("me", "first", "hi")]
        while not probing.is_set():
            await asyncio.sleep(0.01)
        _ = [frame async for frame in talk.turn("me", "second", "hi")]
        assert talk.waiting() == ("first", "second")
        release.set()
        for _ in range(500):
            if not talk.waiting():
                break
            await asyncio.sleep(0.01)
        await talk.close()  # raises the waiter's error, if it stopped on one

    asyncio.run(go())
    assert talk.waiting() == ()
    assert graph.runs == ["first", "second", "first", "second"]


def test_a_threads_lock_is_one_while_in_use_and_goes_when_nothing_holds_it() -> None:
    talk = conversations_on(OutageOnce({"t": "driver"}), lambda role: False)

    async def go() -> None:
        lock = talk.lock("t")
        async with lock:
            assert talk.lock("t") is lock
        del lock
        gc.collect()
        assert "t" not in talk._locks
        _ = [frame async for frame in talk.turn("me", "t", "hi")]
        talk.forget("t")
        await talk.close()

    asyncio.run(go())
    gc.collect()
    assert len(talk._locks) == 0


def test_the_status_command_prints_each_role_and_what_waits() -> None:
    from datetime import UTC, datetime

    from goldilocks_workbench.models import RoleUsage
    from goldilocks_workbench.server.status import RoleStatus, Status, render

    status = Status(
        form="goldilocks-agent",
        version="0.1.0",
        store_schema_version=1,
        waiting_for_model=("t1",),
        models={
            "driver": RoleStatus(
                model="ollama_chat/qwen3.8:27b",
                health="down",
                since=datetime(2026, 11, 30, 9, 5, tzinfo=UTC),
                reason="APIConnectionError",
                usage=RoleUsage(calls=4, retries=2, failures=3, input_tokens=12, output_tokens=3, unknown_usage=1),
            ),
            "router": RoleStatus(model="ollama_chat/qwen3.8:27b", health="up", usage=RoleUsage()),
        },
    )
    assert render(status).splitlines() == [
        "goldilocks-agent 0.1.0",
        "store schema version 1",
        "driver: ollama_chat/qwen3.8:27b, NOT ANSWERING since 2026-11-30 09:05 (APIConnectionError); 4 calls "
        "(2 retries, 3 failed), 12 tokens in, 3 out, 1 with no count",
        "router: ollama_chat/qwen3.8:27b, answering; 0 calls (0 retries, 0 failed), 0 tokens in, 0 out",
        "1 conversation(s) wait for a model",
    ]
