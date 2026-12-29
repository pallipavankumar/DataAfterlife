from contextlib import closing
import json
import os
import sqlite3
from unittest.mock import MagicMock

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.exc import OperationalError

from app import discovery
from app.config import ROOT, STORES, load_settings
from app.main import create_app
from app.schema_example import example

BASE = "/api/v1/admin/schema-sources"
HEADERS = {"X-Admin-Token": "study-token"}


@pytest.fixture
def source(tmp_path, monkeypatch):
    path = tmp_path / "schema-sources.json"
    monkeypatch.setattr(discovery,"PROFILE_PATH",path)
    settings = load_settings({"DEMO_MODE":"true","DEMO_ADMIN_TOKEN":"study-token",
                              **{n.upper()+"_DB_PASSWORD": "test-"+n for n in STORES}})
    engines = {n:MagicMock() for n in STORES}
    with TestClient(create_app(settings,engines)) as client:
        yield client,path,engines


def test_external_sqlite_end_to_end_and_no_data_exposure(source,tmp_path):
    api,path,engines = source
    target = tmp_path / "External sales #1.sqlite"
    with closing(sqlite3.connect(target)) as db:
        db.executescript("""
        CREATE TABLE "order data" (a TEXT,b INTEGER,secret TEXT,PRIMARY KEY(b,a));
        CREATE TABLE "children" (x INTEGER,y TEXT,FOREIGN KEY(x,y) REFERENCES "order data");
        CREATE TABLE tree (id INTEGER PRIMARY KEY, parent INTEGER REFERENCES tree(id));
        CREATE VIEW only_view AS SELECT * FROM tree;
        INSERT INTO "order data" VALUES ('A',42,'secret-customer-value');
        """)
    before = target.read_bytes()
    path.write_text(json.dumps({"shop":{"engine":"sqlite","file":str(target)}}))
    assert api.get(BASE).status_code == 403
    assert api.get(BASE+"/shop/schema").status_code == 403
    items = api.get(BASE,headers=HEADERS)
    assert items.status_code == 200 and len(items.json()["items"]) == 5
    assert "External sales" not in items.text
    response = api.get(BASE+"/shop/schema",headers=HEADERS)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"]=="no-store"
    data = response.json()
    assert len(data["tables"])==3 and len(data["edges"])==2
    assert data["edges"][0]["columns"]==["x","y"]
    assert data["edges"][0]["target_columns"]==["b","a"]
    assert data["edges"][1]["target"]=="tree"
    assert "secret-customer-value" not in response.text and "External sales" not in response.text
    assert target.read_bytes()==before and not any(e.connect.called for e in engines.values())


def test_missing_source_no_creation(source,tmp_path):
    api,path,_ = source
    file = tmp_path / "absent.db"
    path.write_text(json.dumps({"absent":{"engine":"sqlite","file":str(file)}}))
    assert api.get(BASE+"/absent/schema",headers=HEADERS).status_code==503
    assert api.get(BASE+"/missing/schema",headers=HEADERS).status_code==422
    assert not file.exists()


@pytest.mark.parametrize("invalid",[
    {"order":{"engine":"sqlite","file":"local.db"}},
    {"other":{"engine":"sqlite","file":"local.db","password":"never-share"}},
    {"bad":{"engine":"mysql","host":"outside.example","user":"reader","database":"db","password_env":"DA_SOURCE_KEY"}},
    {"bad":{"engine":"postgresql","host":"localhost","user":"reader","database":"db","password_env":"DEMO_ADMIN_TOKEN"}},
    {"other":{"engine":"custom","query":"select 1"}},
])
def test_invalid_config_never_disclosed(source,invalid):
    api,path,_=source
    path.write_text(json.dumps(invalid))
    result=api.get(BASE,headers=HEADERS)
    assert result.status_code==422 and "never-share" not in result.text


def test_discovery_errors_are_generic(source):
    api,_,engines=source
    engines["order"].connect.side_effect=OperationalError("secret-host",{},Exception("sensitive"))
    response=api.get(BASE+"/order/schema",headers=HEADERS)
    assert response.status_code==503 and "sensitive" not in response.text and "secret-host" not in response.text


@pytest.mark.parametrize("kind,sql",[("postgresql","SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"),
                                     ("mysql","START TRANSACTION READ ONLY")])
def test_read_only_before_reflection(monkeypatch,kind,sql):
    engine=MagicMock()
    conn=engine.connect.return_value.__enter__.return_value
    def reflect(c):
        assert c is conn
        c.exec_driver_sql.assert_called_once_with(sql)
        catalog=MagicMock()
        catalog.get_table_names.return_value=["children"]
        catalog.get_multi_columns.return_value={("demo","children"):[dict(name="k",type="INT",nullable=False)]}
        catalog.get_multi_pk_constraint.return_value={("demo","children"):dict(constrained_columns=["k"])}
        catalog.get_multi_foreign_keys.return_value={("demo","children"):[
            dict(referred_schema="other",referred_table="parent",constrained_columns=["k"],referred_columns=["id"])]}
        return catalog
    monkeypatch.setattr(discovery,"inspect",reflect)
    data=discovery.sql_catalog(engine,kind,"demo")
    assert data["edges"][0]["external"] and data["tables"][0]["primary_key"]==["k"]
    conn.rollback.assert_called_once()
    conn.commit.assert_not_called()


def test_offline_schema_matches_catalog():
    assert json.loads((ROOT/"frontend/src/schema-example.json").read_text(encoding="utf8"))==example()


def test_sqlite_query_only_and_limit():
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript("".join(f"CREATE TABLE t{i}(id INTEGER);" for i in range(201)))
        with pytest.raises(discovery.DiscoveryError):
            discovery.sqlite_catalog(db)
        with pytest.raises(sqlite3.OperationalError):
            db.execute("DELETE FROM t1")


@pytest.mark.integration
@pytest.mark.skipif(os.environ.get("DA_INTEGRATION")!="1",reason="Project PostgreSQL stores required")
def test_project_stores_have_visible_keys():
    settings=load_settings()
    with TestClient(create_app(settings)) as api:
        for name in STORES:
            response=api.get(BASE+"/"+name+"/schema",headers={"X-Admin-Token":settings.admin_token})
            assert response.status_code==200, response.text
            result=response.json()
            assert any(t["name"]=="alembic_version" for t in result["tables"])
            assert result["edges"]

