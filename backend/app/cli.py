"""Operations: python -m app.cli {migrate,health,seed,reset}."""
import argparse
import json
import sys
from sqlalchemy.exc import SQLAlchemyError
from app.config import load_settings, STORES
from app.db import make_engines, dispose_engines
from app.health import readiness
from app.migrate import upgrade
from app.seed import require_demo, seed, reset


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    migrate = sub.add_parser("migrate", help="Upgrade each independent Alembic history.")
    migrate.add_argument("--store", choices=(*STORES, "all"), default="all")
    migrate.add_argument("--sql", action="store_true", help="Render SQL without connecting.")
    sub.add_parser("health", help="Check connectivity, identity, schema and migration revision.")
    sub.add_parser("seed", help="Insert missing demo products, stock, policy and actors.")
    reset_cmd = sub.add_parser("reset", help="Clear only DataAfterlife demo records, then reseed.")
    reset_cmd.add_argument("--confirm", default="")
    args = parser.parse_args()
    engines = {}
    try:
        settings = load_settings()
        if args.action == "migrate":
            if not args.sql:
                require_demo(settings)
            names = STORES if args.store == "all" else (args.store,)
            for name in names:
                upgrade(settings.stores[name], offline=args.sql)
                if not args.sql:
                    print(f"{name}: migration applied.")
        else:
            engines = make_engines(settings)
            if args.action == "health":
                result = readiness(settings, engines)
                print(json.dumps(result, indent=2))
                return 0 if result["ready"] else 1
            if args.action == "seed":
                seed(settings, engines)
                print("Demo catalogue, stock, policy and actor metadata seeded.")
            if args.action == "reset":
                reset(settings, engines, args.confirm)
                print("Demo records cleared and seed restored.")
        return 0
    except (ValueError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except SQLAlchemyError:
        print("A database operation failed. Check health and local DB configuration.", file=sys.stderr)
        return 1
    finally:
        dispose_engines(engines)


if __name__ == "__main__":
    sys.exit(main())
