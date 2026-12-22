# Check database readiness and privacy-conscious server request logging.
import logging
from uuid import UUID


def test_health_reports_migrated_postgres(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ready"}


def test_http_log_uses_server_request_id_and_route_template(client, caplog):
    canary = "synthetic-private-input"
    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        response = client.get(
            "/staff/reports/12345",
            params={"description": canary},
            headers={"X-Request-ID": canary},
            follow_redirects=False,
        )
        missing = client.get(f"/{canary}", follow_redirects=False)

    assert response.status_code == 303
    assert missing.status_code == 404
    request_id = response.headers["X-Request-ID"]
    assert UUID(hex=request_id).version == 4
    assert f"request_id={request_id} method=GET route=/staff/reports/{{report_id}} status=303" in caplog.text
    assert f"request_id={missing.headers['X-Request-ID']} method=GET route=unmatched status=404" in caplog.text
    assert "/staff/reports/12345" not in caplog.text
    assert canary not in caplog.text
