"""Phase 8 route, protection and static bundle contracts."""
import re
from unittest.mock import MagicMock
from sqlalchemy.exc import OperationalError
from fastapi.testclient import TestClient
from app.config import load_settings, STORES, ROOT
from app.main import create_app


def client(monkeypatch):
    settings = load_settings({"DEMO_MODE": "true", "DB_HOST": "127.0.0.1",
                              "DEMO_ADMIN_TOKEN": "test-dashboard",
                              **{f"{n.upper()}_DB_PASSWORD": f"test-{n}" for n in STORES}})
    engines = {n: MagicMock() for n in STORES}
    return TestClient(create_app(settings, engines)), engines


def test_protected_dashboard_routes(monkeypatch):
    api, engines = client(monkeypatch)
    with api:
        for url in ("/api/v1/admin/session", "/api/v1/admin/audit"):
            assert api.get(url).status_code == 403
            assert api.get(url, headers={"X-Admin-Token": "wrong"}).status_code == 403
        assert api.get("/api/v1/admin/session", headers={"X-Admin-Token": "test-dashboard"}).json()["authorized"]
        assert not engines["control"].connect.called


def test_dashboard_routes_validate_and_project(monkeypatch):
    api, engines = client(monkeypatch)
    metrics, register, audit = MagicMock(return_value={"total_sagas": 2}), MagicMock(return_value={"items": []}), MagicMock(return_value={"total": 5})
    monkeypatch.setattr("app.main.overview", metrics)
    monkeypatch.setattr("app.main.sagas", register)
    monkeypatch.setattr("app.main.audit_history", audit)
    with api:
        assert api.get("/api/v1/dashboard?hours=0").status_code == 422
        assert api.get("/api/v1/dashboard?hours=721").status_code == 422
        assert api.get("/api/v1/dashboard?hours=168").json()["total_sagas"] == 2
        assert metrics.call_args.args[1] == 168
        assert api.get("/api/v1/sagas?state=DOES_NOT_EXIST").status_code == 422
        assert api.get("/api/v1/sagas?state=WAITING&search=%20SKU%20&limit=20&offset=20").status_code == 200
        assert register.call_args.args[1:] == ("WAITING", "SKU", 20, 20)
        assert api.get("/api/v1/admin/audit?limit=10&offset=20", headers={"X-Admin-Token": "test-dashboard"}).json()["total"] == 5
        assert audit.call_args.args[1:] == (10, 20)


def test_dashboard_unavailable_is_not_fabricated(monkeypatch):
    api, engines = client(monkeypatch)
    engines["control"].connect.side_effect = OperationalError("SELECT", {}, Exception("secret"))
    with api:
        for path in ("/api/v1/dashboard", "/api/v1/sagas", "/api/v1/admin/audit"):
            r = api.get(path, headers={"X-Admin-Token": "test-dashboard"})
            assert r.status_code == 503
            assert r.json()["detail"]["code"] == "DATABASE_UNAVAILABLE"
            assert "secret" not in r.text


def test_dashboard_static_contract(monkeypatch):
    api, _ = client(monkeypatch)
    with api:
        assert api.get("/").json()["dashboard"] == "/dashboard/"
        r = api.get("/dashboard/")
        if (ROOT / "frontend/dist/index.html").exists():
            assert r.status_code == 200
            assert "DataAfterlife" in r.text
            assets = re.findall(r'(?:src|href)="(/dashboard/assets/[^"]+)"', r.text)
            assert len(assets) >= 2
            assert all(api.get(asset).status_code == 200 for asset in assets)
        else:
            assert r.status_code == 503
            assert "Dashboard not built" in r.text
