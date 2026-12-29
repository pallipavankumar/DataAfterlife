"""Create fresh isolated PostgreSQL containers and run the measured experiment.

Never reads or changes the normal demo database. No hidden reset or live API
mutation. The unique Docker project is removed after exporting its synthetic data.
"""
import argparse
from dataclasses import asdict
import json
from hashlib import sha256
import os
import platform
import secrets
import subprocess
import sys
from uuid import uuid4
from sqlalchemy import text
from app.config import ROOT, STORES, load_settings
from app.db import make_engines, dispose_engines
from app.migrate import upgrade
from app.seed import seed, require_ready, POLICY
from app.risk_store import active_policy
from app.prediction.infer import load_model
from app.experiments.design import STRATEGIES, SCENARIOS, PORTS, workload, workload_hash, strategy_order
from app.experiments.runner import run_batch, LEASE_SECONDS, BATCH_TIMEOUT_SECONDS
from app.experiments.metrics import summarize
from app.experiments.reports import build_report, write_report, now_iso


def compose_command(project,*args):
    if not project.startswith("dataafterlife-bench-") or len(project)!=len("dataafterlife-bench-")+32 or any(c not in "0123456789abcdef" for c in project[-32:]):
        raise ValueError("Refusing non-generated Docker project")
    return ["docker","compose","--project-name",project,"--file",str(ROOT/"docker-compose.yml"),*args]


def isolated_env(project):
    normal=load_settings()
    if set(PORTS.values()) & {s.port for s in normal.stores.values()}:
        raise RuntimeError("Benchmark ports overlap configured demo ports. Stop and review configuration.")
    overrides={"DEMO_MODE":"true","DB_HOST":"127.0.0.1","DEMO_ADMIN_TOKEN":secrets.token_hex(24)}
    for name in STORES:
        overrides[name.upper()+"_DB_PASSWORD"]=secrets.token_hex(24)
        overrides[name.upper()+"_DB_PORT"]=str(PORTS[name])
    env={**os.environ,**overrides}
    # Pin compose selection; no inherited COMPOSE_FILE/project or env-file path.
    for key in ("COMPOSE_FILE","COMPOSE_PROJECT_NAME","COMPOSE_ENV_FILES","COMPOSE_PROFILES"):
        env.pop(key,None)
    return overrides,env


def local_docker_version(env):
    host=env.get("DOCKER_HOST")
    if env.get("DOCKER_CONTEXT") or not host:
        result=subprocess.run(["docker","context","inspect","--format","{{.Endpoints.docker.Host}}"],
                              env=env,cwd=ROOT,capture_output=True,text=True,check=True)
        host=result.stdout.strip()
    if not host or not (host.startswith("npipe:////./pipe/") or host.startswith("unix:///")):
        raise RuntimeError("Only a local Docker Desktop/Unix socket is allowed for the benchmark.")
    result=subprocess.run(["docker","info","--format","{{.ServerVersion}}"],env=env,cwd=ROOT,capture_output=True,text=True)
    if result.returncode:
        raise RuntimeError("Docker daemon unavailable. Open Docker Desktop and run the command in your local terminal.")
    return result.stdout.strip()


def persist_start(control,run_id,seed_value,config,strategy,digest):
    with control.begin() as conn:
        conn.execute(text("INSERT INTO experiment_runs(run_id,seed,configuration,strategy,dataset_hash) VALUES (:id,:seed,CAST(:cfg AS jsonb),:strategy,:hash)"),
                     {"id":run_id,"seed":seed_value,"cfg":json.dumps(config),"strategy":strategy,"hash":digest})


def persist_end(control,run_id,rows,observation):
    with control.begin() as conn:
        conn.execute(text("INSERT INTO experiment_results(run_id,metrics) VALUES (:id,CAST(:metrics AS jsonb))"),
                     {"id":run_id,"metrics":json.dumps({"summary":summarize(rows),"cases":rows,"observation":observation})})
        conn.execute(text("UPDATE experiment_runs SET finished_at=clock_timestamp() WHERE run_id=:id"),{"id":run_id})


def source_hash():
    hash=sha256()
    for path in sorted((ROOT/"backend"/"app").rglob("*.py")):
        hash.update(path.relative_to(ROOT).as_posix().encode())
        hash.update(path.read_bytes())
    return hash.hexdigest()


def run(args):
    scenarios=tuple(args.scenarios); strategies=tuple(args.strategies)
    if not strategies or len(set(strategies))!=len(strategies):
        raise ValueError("Strategies must be distinct.")
    batches=workload(args.seed,args.repeats,scenarios)
    experiment_id=uuid4()
    project="dataafterlife-bench-"+experiment_id.hex
    overrides,env=isolated_env(project)
    settings=load_settings(overrides)
    docker_version=local_docker_version(env)
    package,model_meta,model_reason=load_model()
    manifest={"experiment_id":str(experiment_id),"started_at":now_iso(),"seed":args.seed,
              "repeats":args.repeats,"strategies":list(strategies),"scenarios":list(scenarios),
              "workload_hash":workload_hash(batches),"workload":[[asdict(c) for c in b] for b in batches],
              "strategy_order":[strategy_order(args.seed,i,strategies) for i in range(args.repeats)],
              "policy":POLICY,"policy_version":"v1","plan_estimates":"fixed conservative defaults",
              "lease_seconds":LEASE_SECONDS,"batch_timeout_seconds":BATCH_TIMEOUT_SECONDS,"warmup_seconds":args.warmup,
              "model_available":package is not None,"model_version":model_meta.get("model_version") if model_meta else None,
              "model_sha256":model_meta.get("model_sha256") if model_meta else None,"model_unavailable_reason":model_reason,
              "ports":PORTS,"source_hash":source_hash(),"platform":platform.platform(),"python":platform.python_version(),
              "logical_cpu_count":os.cpu_count(),"database_image":"postgres:17-alpine","docker_version":docker_version,
              "not_live_demo":True,"methodology":"Paired seeded workloads; one synthetic SKU per trial; sequential batches; actual bounded leases; shared authoritative safety gates.",
              "pilot":args.repeats<30}
    results=[]; observations=[]; engines={}; started=False
    try:
        print(f"Starting separate benchmark project {project}; normal demo untouched.",flush=True)
        subprocess.run(compose_command(project,"config","--quiet"),cwd=ROOT,env=env,check=True)
        started=True
        subprocess.run(compose_command(project,"up","-d","--wait","--wait-timeout","120"),cwd=ROOT,env=env,check=True)
        engines=make_engines(settings)
        for name in STORES:
            upgrade(settings.stores[name])
        seed(settings,engines)
        require_ready(settings,engines)
        with engines["control"].connect() as conn:
            if conn.execute(text("SELECT count(*) FROM sagas")).scalar_one()!=0 or active_policy(conn)["settings"]!=POLICY:
                raise RuntimeError("Benchmark expects fresh sagas and the fixed seed policy; refusing to run.")
        write_report(build_report(manifest,results,observations,"RUNNING"))
        total=args.repeats*len(strategies)
        for i,cases in enumerate(batches):
            for strategy in manifest["strategy_order"][i]:
                run_id=uuid4()
                config={"experiment_id":str(experiment_id),"repeat":i,"strategy":strategy,"cases":[asdict(c) for c in cases],
                        "policy":POLICY,"warmup_seconds":args.warmup,"lease_seconds":LEASE_SECONDS}
                persist_start(engines["control"],run_id,args.seed,config,strategy,manifest["workload_hash"])
                rows,obs=run_batch(settings,engines,cases,strategy,package,model_reason,args.warmup)
                persist_end(engines["control"],run_id,rows,obs)
                results.extend(rows)
                observations.append({"repeat":i,"strategy":strategy,"run_id":str(run_id),**obs})
                directory=write_report(build_report(manifest,results,observations,"RUNNING"))
                summary=summarize(rows)
                print(f"[{len(observations)}/{total}] {strategy}, repeat {i+1}: verified {summary['verified']}/{summary['n']}, unresolved {summary['unresolved']}; report exported",flush=True)
        manifest["finished_at"]=now_iso()
        directory=write_report(build_report(manifest,results,observations,"COMPLETED"))
        print(f"Measured report: {directory}",flush=True)
        return 0
    except (Exception,KeyboardInterrupt) as exc:
        # Partial batches are not fabricated: only fully measured exported rows count.
        manifest["finished_at"]=now_iso()
        manifest["interruption_type"]=type(exc).__name__
        if started:
            write_report(build_report(manifest,results,observations,"INTERRUPTED"))
        print(f"Benchmark stopped ({type(exc).__name__}). Completed batches retained; verify Docker and local logs.",file=sys.stderr)
        return 1
    finally:
        dispose_engines(engines)
        if started:
            # Only the unique project that this invocation created; no global
            # prune, no normal dataafterlife project, no deletion of user files.
            cleanup_args=["down","--remove-orphans"] if args.keep_volumes else ["down","--volumes","--remove-orphans"]
            try:
                cleanup=subprocess.run(compose_command(project,*cleanup_args),cwd=ROOT,env=env,check=False)
                if cleanup.returncode:
                    print(f"Warning: cleanup incomplete for isolated project {project}.",file=sys.stderr)
            except (OSError,KeyboardInterrupt):
                print(f"Warning: cleanup interrupted for isolated project {project}.",file=sys.stderr)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed",type=int,default=42)
    parser.add_argument("--repeats",type=int,default=2,choices=range(1,31),metavar="1..30")
    parser.add_argument("--strategies",nargs="+",choices=tuple(STRATEGIES),default=list(STRATEGIES))
    parser.add_argument("--scenarios",nargs="+",choices=SCENARIOS,default=list(SCENARIOS))
    parser.add_argument("--warmup",type=int,choices=(0,40),default=0,help="40 seconds allows real trailing-window observations; 0 is a fast pilot.")
    parser.add_argument("--keep-volumes",action="store_true",help="Retain isolated synthetic PostgreSQL volumes after exporting.")
    args=parser.parse_args()
    try:
        return run(args)
    except (ValueError,RuntimeError,OSError,subprocess.CalledProcessError) as exc:
        print(f"Benchmark configuration failed: {exc}",file=sys.stderr)
        return 1

if __name__=="__main__":
    sys.exit(main())
