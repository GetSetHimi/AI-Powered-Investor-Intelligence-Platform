from types import SimpleNamespace

import pytest
from conftest import issue
from fastapi.testclient import TestClient

from app import create_app
from vectorstore.azure_ai_search import Retriever, predicate


@pytest.mark.parametrize(
    "path",
    ["/", "/api/chat", "/api/upload", "/api/metrics", "/api/v1/metrics", "/docs"],
)
def test_private(client, cfg, path):
    for header in [
        "",
        "Bearer " + issue(cfg, org="other"),
        "Bearer " + issue(cfg, sub="other"),
        "Bearer " + issue(cfg, exp=1),
    ]:
        response = client.get(path, headers={"Authorization": header})
        assert response.status_code == 401
        assert response.json()["request_id"] == response.headers["x-request-id"]


def test_liveness_and_outage(client):
    assert client.get("/health").json() == {"status": "healthy"}
    assert client.get("/live").status_code == 200
    result = client.get("/ready")
    assert result.status_code == 503 and "127.0.0.1" not in result.text


@pytest.mark.parametrize(
    "name,data,status",
    [
        ("../bad.pdf", b"x", 422),
        ("/2024_A.pdf", b"x", 422),
        ("2024_A.pdf", b"x", 415),
        ("2024_A.pdf", b"x" * 1025, 413),
        ("2024_A.pdf", b"x" * 20000, 413),
        ("2024_A.pdf", b"%PDF-", 415),
    ],
)
def test_file_gate(client, name, data, status):
    assert (
        client.post(
            "/api/upload", files={"file": (name, data, "application/pdf")}
        ).status_code
        == status
    )


def test_chat(client):
    assert client.post("/api/chat", json={"question": " "}).status_code == 422
    assert client.post("/api/v1/chat", json={"question": "hi"}).status_code == 503


def test_throttle(cfg):
    cfg.requests_per_minute = 1
    with TestClient(create_app(cfg)) as c:
        auth = (cfg.operator, issue(cfg))
        assert c.post("/api/chat", auth=auth, json={}).status_code == 403
        assert c.get("/api/metrics", auth=auth).status_code == 429


def test_filters():
    assert (
        predicate("team", "O'Neil") == "organization eq 'team' and company eq 'O''Neil'"
    )
    assert predicate("team", year=2024) == "organization eq 'team' and year eq '2024'"
    store = SimpleNamespace(
        organization="team",
        client=SimpleNamespace(
            search=lambda **kw: [{"organization": "other", "content": "secret"}]
        ),
    )
    with pytest.raises(RuntimeError):
        Retriever(store).invoke("test")


def test_redaction(client, cfg, monkeypatch, caplog):
    def fail(*args):
        raise RuntimeError("private provider details")

    monkeypatch.setattr("routes.chat.answer", fail)
    cfg.enable_azure = True
    result = client.post("/api/chat", json={"question": "sensitive question"})
    assert result.status_code == 500
    assert "private provider" not in result.text + caplog.text
    assert "sensitive question" not in caplog.text


def test_production_tls(cfg):
    from database.postgres_sql import make_engine

    cfg.environment = "production"
    with pytest.raises(ValueError, match="TLS"):
        make_engine(cfg)


def test_basic_browser_and_quota(cfg):
    with TestClient(create_app(cfg)) as c:
        auth = (cfg.operator, issue(cfg))
        r = c.post(
            "/api/chat",
            auth=auth,
            headers={"X-Investor-Request": "1"},
            json={"question": "hi"},
        )
        assert r.status_code == 503
        assert (
            c.post(
                "/api/chat",
                auth=auth,
                headers={"X-Investor-Request": "1", "Content-Length": "1"},
                content="{}",
            ).status_code
            == 400
        )


def test_azure_clients_offline(cfg, monkeypatch):
    import secrets

    for key in ("AZURE_SEARCH_API_KEY", "AZURE_OPENAI_API_KEY"):
        monkeypatch.setenv(key, secrets.token_hex(32))
    for key in ("AZURE_SEARCH_ENDPOINT", "AZURE_OPENAI_ENDPOINT"):
        monkeypatch.setenv(key, "https://example.invalid")
    monkeypatch.setenv("AZURE_SEARCH_INDEX_NAME", "scoped")
    monkeypatch.setenv("AZURE_OPENAI_EMBEDDING_DEPLOYMENT", "test")
    monkeypatch.setenv("AZURE_OPENAI_API_VERSION", "2024-02-01")
    cfg.enable_azure = True
    app = create_app(cfg)
    with TestClient(app):
        assert app.state.store.organization == cfg.organization
    assert app.state.client.is_closed()
