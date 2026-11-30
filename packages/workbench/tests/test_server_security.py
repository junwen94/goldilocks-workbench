"""The local server's security (D21.6; plan, M2's proof: "requests without token or with foreign Host/Origin refused";
risk 6)."""

from __future__ import annotations

import json
import stat
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from server_fakes import HEADERS, ORIGIN, PORT, TOKEN, app_client

from goldilocks_workbench.server import NotLoopback, check_bind, launch_url, new_token
from goldilocks_workbench.server.security import CONTENT_SECURITY_POLICY, write_launch_file


def bare(client: TestClient) -> dict[str, str]:
    """The client's headers without the token."""
    return {"Host": HEADERS["Host"]}


def test_a_request_without_the_token_is_refused(tmp_path: Path) -> None:
    with app_client(tmp_path) as (client, _, _):
        for path in ("/api/status", "/api/threads", "/api/events", "/api/projects"):
            response = client.get(path, headers={"Authorization": ""})
            assert response.status_code == 401, path
        assert client.post("/api/threads", json={}, headers={"Authorization": ""}).status_code == 401


def test_a_wrong_or_malformed_token_is_refused(tmp_path: Path) -> None:
    with app_client(tmp_path) as (client, _, _):
        for value in (f"Bearer {TOKEN}x", f"Basic {TOKEN}", TOKEN, "Bearer ", f"bearer {TOKEN[:-1]}"):
            assert client.get("/api/status", headers={"Authorization": value}).status_code == 401, value


def test_the_right_token_is_let_in(tmp_path: Path) -> None:
    with app_client(tmp_path) as (client, _, _):
        assert client.get("/api/status").status_code == 200
        assert client.get("/api/status", headers={"Authorization": f"bearer {TOKEN}"}).status_code == 200


def test_a_foreign_host_is_refused_even_with_the_token(tmp_path: Path) -> None:
    with app_client(tmp_path) as (client, _, _):
        for host in ("evil.example", f"evil.example:{PORT}", f"127.0.0.1:{PORT + 1}", "127.0.0.1", "0.0.0.0:8765"):
            assert client.get("/api/status", headers={"Host": host}).status_code == 421, host
        for host in (f"localhost:{PORT}", f"[::1]:{PORT}", f"LOCALHOST:{PORT}"):
            assert client.get("/api/status", headers={"Host": host}).status_code == 200, host


def test_a_foreign_origin_is_refused_even_with_the_token(tmp_path: Path) -> None:
    with app_client(tmp_path) as (client, _, _):
        for origin in ("http://evil.example", f"http://127.0.0.1:{PORT + 1}", "null", f"https://127.0.0.1:{PORT}"):
            assert client.get("/api/status", headers={"Origin": origin}).status_code == 403, origin
            assert client.post("/api/threads", json={}, headers={"Origin": origin}).status_code == 403, origin
        assert client.get("/api/status", headers={"Origin": ORIGIN}).status_code == 200
        assert client.get("/api/status", headers={"Origin": f"http://localhost:{PORT}"}).status_code == 200


def test_a_cross_site_request_is_refused(tmp_path: Path) -> None:
    with app_client(tmp_path) as (client, _, _):
        assert client.get("/api/status", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
        assert client.get("/api/status", headers={"Sec-Fetch-Site": "same-origin"}).status_code == 200


def test_every_response_carries_the_security_headers(tmp_path: Path) -> None:
    with app_client(tmp_path) as (client, _, _):
        for response in (
            client.get("/api/status"),
            client.get("/api/status", headers={"Authorization": ""}),
            client.get("/api/status", headers={"Host": "evil.example"}),
        ):
            assert response.headers["content-security-policy"] == CONTENT_SECURITY_POLICY
            assert response.headers["x-content-type-options"] == "nosniff"
            assert response.headers["referrer-policy"] == "no-referrer"
            assert response.headers["x-frame-options"] == "DENY"
        assert client.get("/api/status").headers["cache-control"] == "no-store"


def test_the_policy_allows_only_this_servers_own_assets() -> None:
    directives = dict(part.split(" ", 1) for part in CONTENT_SECURITY_POLICY.split("; "))
    assert directives["script-src"] == "'self'"
    assert directives["default-src"] == "'self'"
    assert directives["object-src"] == "'none'"
    assert directives["frame-ancestors"] == "'none'"
    assert "unsafe-inline" not in CONTENT_SECURITY_POLICY
    assert "unsafe-eval" not in CONTENT_SECURITY_POLICY
    assert "http" not in CONTENT_SECURITY_POLICY


def test_the_bundled_page_is_served_without_the_token_and_with_the_policy(tmp_path: Path) -> None:
    page = tmp_path / "page"
    page.mkdir()
    (page / "index.html").write_text("<!doctype html><title>Goldilocks</title>")
    with app_client(tmp_path, static_dir=page) as (client, _, _):
        response = client.get("/", headers={"Authorization": ""})
        assert response.status_code == 200
        assert "Goldilocks" in response.text
        assert response.headers["content-security-policy"] == CONTENT_SECURITY_POLICY
        assert client.get("/", headers={"Host": "evil.example"}).status_code == 421


def test_no_api_documentation_is_served(tmp_path: Path) -> None:
    with app_client(tmp_path) as (client, _, _):
        for path in ("/docs", "/redoc", "/openapi.json"):
            assert client.get(path).status_code == 404


def test_the_server_listens_on_loopback_only() -> None:
    for host in ("127.0.0.1", "::1", "[::1]", "localhost", "127.0.0.2"):
        assert check_bind(host) == host
    for host in ("0.0.0.0", "::", "192.168.1.10", "10.0.0.1", "example.org", ""):
        with pytest.raises(NotLoopback):
            check_bind(host)


def test_each_launch_has_its_own_token_and_the_url_keeps_it_in_the_fragment() -> None:
    tokens = {new_token() for _ in range(20)}
    assert len(tokens) == 20
    assert all(len(token) >= 43 for token in tokens)
    token = new_token()
    url = launch_url(8000, token)
    assert url.startswith("http://127.0.0.1:8000/#token=")
    assert url.split("#", 1)[1] == f"token={token}"


def test_the_launch_url_names_the_host_the_server_listens_on() -> None:
    assert launch_url(8000, "t", "::1") == "http://[::1]:8000/#token=t"
    assert launch_url(8000, "t", "[::1]") == "http://[::1]:8000/#token=t"
    assert launch_url(8000, "t", "localhost") == "http://localhost:8000/#token=t"
    with pytest.raises(NotLoopback):
        launch_url(8000, "t", "0.0.0.0")


def test_the_launch_file_is_readable_only_by_its_owner(tmp_path: Path) -> None:
    path = tmp_path / "data" / "server.json"
    write_launch_file(path, 8000, "secret-token")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert json.loads(path.read_text())["token"] == "secret-token"
