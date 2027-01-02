"""Reproducible, synthetic 12,000-record uploaded-dataset recovery check."""
from pathlib import Path
import sys
import json
import time
from tempfile import TemporaryDirectory

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"backend"))
from fastapi.testclient import TestClient
from app.main import create_app

def main():
    accounts=[{"account_id":f"A{i:05}","segment":"test" if i<1000 else "control"} for i in range(4000)]
    transactions=[{"transaction_id":i,"account_id":f"A{i//2:05}","amount":str(i%500)+".50"} for i in range(8000)]
    plan=dict(label="Synthetic finance scale check",tables=[
        dict(name="accounts",names=list(accounts[0]),rows=accounts),
        dict(name="transactions",names=list(transactions[0]),rows=transactions)],
        target="accounts",operation="DELETE",filters=[dict(name="segment",op="=",value="test")],
        positions=list(range(1000)),patch={},keys={"accounts":"account_id","transactions":"transaction_id"},
        links=[dict(source="transactions",target="accounts",columns=["account_id"],target_columns=["account_id"])])
    base="/api/v1/workspaces"; headers={"X-Workspace-Key":"c"*64}
    times={}
    def measure(label,call):
        start=time.perf_counter()
        result=call()
        times[label]=round((time.perf_counter()-start)*1000,2)
        assert result.is_success,result.text
        return result.json()
    with TemporaryDirectory(prefix="scale-",dir=ROOT/"artifacts") as folder:
        with TestClient(create_app(workspace_dir=folder)) as client:
            ident=measure("create_snapshot_ms",lambda:client.post(base,headers=headers,json=plan))["id"]
            url=base+"/"+ident
            ready=measure("read_snapshot_ms",lambda:client.get(url,headers=headers))
            measure("incident_ms",lambda:client.post(url+"/incident",headers=headers))
            incident=measure("read_incident_ms",lambda:client.get(url,headers=headers))
            measure("recovery_ms",lambda:client.post(url+"/recover",headers=headers))
            final=measure("read_verified_ms",lambda:client.get(url,headers=headers))
            assert incident["diff"]["missing"]==1000
            assert incident["references"][0]["broken"]==2000
            assert final["diff"]["exact"] and final["meta"]["snapshotHash"]==final["meta"]["recoveryHash"]
            assert final["records"]==ready["snapshot"] and final["references"][0]["broken"]==0
            result=dict(dataset="Synthetic finance; not real customer data",original=ready["diff"]["original"],
                        after_incident=incident["diff"]["current"],missing=incident["diff"]["missing"],
                        linked=ready["meta"]["linked"],broken_during=incident["references"][0]["broken"],
                        restored=final["diff"]["current"],broken_after=final["references"][0]["broken"],
                        exact=final["diff"]["exact"],snapshot_hash=final["meta"]["snapshotHash"],
                        recovered_hash=final["meta"]["recoveryHash"],timings_ms=times,
                        note="Single local TestClient run; timings include API serialization, not browser rendering or network latency.")
            print(json.dumps(result,indent=2))

if __name__=="__main__":
    main()
