"""Integration checks explicitly run against the real four demo stores."""
import os
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from app.config import load_settings
from app.db import make_engines, dispose_engines
from app.health import readiness
from app.main import create_app
from app.seed import CATALOG, seed

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(os.getenv("DA_INTEGRATION") != "1", reason="Requires running local PostgreSQL stores."),
]


@pytest.fixture
def environment():
    settings = load_settings()
    engines = make_engines(settings)
    yield settings, engines
    dispose_engines(engines)


def test_real_store_readiness(environment):
    settings, engines = environment
    result = readiness(settings, engines)
    assert result["ready"], result
    assert result["ready_count"] == 4


def test_real_seed_idempotence(environment):
    settings, engines = environment
    seed(settings, engines)
    with engines["inventory"].connect() as conn:
        before = conn.execute(text("SELECT * FROM stock ORDER BY sku")).all()
    seed(settings, engines)
    with engines["inventory"].connect() as conn:
        after = conn.execute(text("SELECT * FROM stock ORDER BY sku")).all()
    assert before == after
    with engines["order"].connect() as conn:
        for item in CATALOG:
            assert conn.execute(text("SELECT price_minor FROM products WHERE sku=:sku"), item).scalar_one() == item["price_minor"]
    with engines["control"].connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM policies WHERE policy_version='v1'")).scalar_one() == 1
        assert conn.execute(text("SELECT count(*) FROM demo_actors")).scalar_one() >= 3


def test_real_stock_constraint_rejects_negative(environment):
    _, engines = environment
    with pytest.raises(IntegrityError):
        with engines["inventory"].begin() as conn:
            conn.execute(text("UPDATE stock SET available = -1 WHERE sku = 'PHONE-01'"))


def test_real_catalog_api(environment):
    settings, engines = environment
    with TestClient(create_app(settings, engines)) as client:
        response = client.get("/api/v1/catalog")
        assert response.status_code == 200
        phone = next(item for item in response.json()["items"] if item["sku"] == "PHONE-01")
        assert phone["price_minor"] == 1500000
        assert phone["currency"] == "INR"
        assert phone["available"] >= 0
