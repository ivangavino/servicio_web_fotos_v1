from fastapi.testclient import TestClient

from app.main import app


def test_liveness_and_openapi_contract() -> None:
    with TestClient(app) as client:
        response = client.get("/health/live")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}
        assert response.headers["X-Content-Type-Options"] == "nosniff"

        schema = client.get("/openapi.json").json()
        expected_paths = {
            "/api/v1/mildiu/sesiones",
            "/api/v1/mildiu/sesiones/{session_id}/archivos",
            "/api/v1/mildiu/sesiones/{session_id}/estado",
            "/api/v1/mildiu/sesiones/{session_id}/finalizar",
            "/api/v1/mildiu/sesiones/{session_id}/confirmacion",
            "/api/v1/mildiu/prototipos/me/terrenos",
            "/api/v1/mildiu/terrenos/{terrain_id}/estadisticas",
        }
        assert expected_paths <= set(schema["paths"])


def test_platform_query_is_not_public() -> None:
    with TestClient(app) as client:
        response = client.get("/api/v1/mildiu/sesiones")
        assert response.status_code in {401, 503}
        body = response.json()
        assert body["success"] is False
        assert "request_id" in body
