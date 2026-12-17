from fastapi.testclient import TestClient

from app import main as main_module


def test_health_endpoint_reports_api_liveness(monkeypatch) -> None:
    # Liveness should be testable without starting PostgreSQL or other services.
    monkeypatch.setattr(main_module, "initialize_auth_storage", lambda settings: None)
    with TestClient(main_module.app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
