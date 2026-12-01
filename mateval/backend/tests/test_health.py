"""健康检查与基本装配。"""


def test_health(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["service"] == "mateval-backend"
    assert body["database"] is True


def test_ping(client):
    resp = client.get("/api/v1/ping")
    assert resp.status_code == 200
    assert resp.json()["pong"] is True


def test_openapi_available_when_enabled(client):
    resp = client.get("/api/v1/openapi.json")
    assert resp.status_code == 200
