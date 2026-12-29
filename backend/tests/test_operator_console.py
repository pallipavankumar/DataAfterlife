"""Cross-check the static read-only preview with the authoritative DAG."""
import json
from unittest.mock import MagicMock
from fastapi.testclient import TestClient
from app.config import ROOT, STORES, load_settings
from app.dependency import CHECKOUT_GRAPH, GRAPH_VERSION
from app.main import create_app


def test_preview_matches_checkout_definition():
    graph = json.loads((ROOT / "frontend/src/workflow.json").read_text(encoding="utf8"))
    assert graph["graph_version"] == GRAPH_VERSION
    assert graph["nodes"] == [{"id": k, "service": v} for k, v in CHECKOUT_GRAPH.services.items()]
    assert graph["edges"] == [{"source": a, "target": b} for a, b in CHECKOUT_GRAPH.edges]


def test_incident_queue_filters_before_pagination_and_preserves_default():
    engines = {n: MagicMock() for n in STORES}
    conn = engines["control"].connect.return_value.__enter__.return_value
    conn.execute.return_value.mappings.return_value.all.return_value = []
    with TestClient(create_app(load_settings(), engines)) as api:
        for query, expected in [("", False), ("?unresolved_only=true&limit=6", True)]:
            result = api.get("/api/v1/incidents" + query)
            assert result.status_code == 200
            sql, params = conn.execute.call_args.args
            assert params["only_active"] is expected
            assert str(sql).index("status<>'RESOLVED'") < str(sql).index("ORDER BY risk_score")
        assert api.get("/api/v1/incidents?unresolved_only=invalid").status_code == 422
        assert not engines["control"].begin.called
