"""Independent advisory monitor; start with python -m app.monitor."""
import argparse
import time
import json
from sqlalchemy.exc import SQLAlchemyError
from app.config import load_settings
from app.db import make_engines,dispose_engines
from app.seed import require_demo
from app.services.commands import DomainRejected
from app.prediction.monitoring import collect


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once",action="store_true")
    parser.add_argument("--interval",type=float,default=10)
    args=parser.parse_args()
    if not 5<=args.interval<=60:
        parser.error("--interval must be between 5 and 60 seconds")
    settings=load_settings()
    require_demo(settings)
    engines=make_engines(settings)
    try:
        while True:
            try:
                rows=collect(settings,engines)
                summary=[{k:r[k] for k in ("service","mode","warning","observed_warning","probability","reason")} for r in rows]
                print(json.dumps(summary,default=str),flush=True)
            except (SQLAlchemyError,DomainRejected):
                print("Advisory sampling unavailable; no probability generated.",flush=True)
                if args.once:
                    return 1
            if args.once:
                return 0
            time.sleep(args.interval)
    except KeyboardInterrupt:
        return 0
    finally:
        dispose_engines(engines)


if __name__=="__main__":
    raise SystemExit(main())
