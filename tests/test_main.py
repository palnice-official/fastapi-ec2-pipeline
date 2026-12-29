from fastapi.testclient import TestClient

from app import main

client = TestClient(main.app)


def test_health_reports_ok_and_running_version(monkeypatch):
    monkeypatch.setattr(main, "APP_VERSION", "abc123")

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": "abc123"}


def test_root_identifies_the_service():
    response = client.get("/")

    assert response.status_code == 200
    assert response.json()["service"] == "fastapi-ec2-pipeline"


def test_greet_uses_the_name_from_the_path():
    response = client.get("/greet/Asha")

    assert response.status_code == 200
    assert response.json() == {"message": "Hello, Asha!"}


def test_unknown_route_returns_404():
    assert client.get("/nope").status_code == 404
