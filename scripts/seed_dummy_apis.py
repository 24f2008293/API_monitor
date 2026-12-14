"""Register the five dummy APIs in one go (optional shortcut - in the demo you
can register them through the "Add API" page instead).

    python scripts/seed_dummy_apis.py              # 5-minute interval
    python scripts/seed_dummy_apis.py --interval 30
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from monitor.db import SessionLocal, init_db  # noqa: E402
from monitor.models import MonitoredApi  # noqa: E402

DUMMY = ["login", "products", "orders", "payments", "customers"]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8001")
    parser.add_argument("--interval", type=int, default=300)
    parser.add_argument("--timeout", type=float, default=5)
    parser.add_argument("--slow-ms", type=int, default=1000)
    args = parser.parse_args()

    init_db()
    with SessionLocal() as session:
        for name in DUMMY:
            url = f"{args.base.rstrip('/')}/api/{name}"
            if session.scalars(select(MonitoredApi).where(MonitoredApi.url == url)).first():
                print(f"skip  {url} (already registered)")
                continue
            session.add(MonitoredApi(
                name=name.capitalize(), url=url, method="GET", expected_status=200,
                timeout_seconds=args.timeout, interval_seconds=args.interval, slow_threshold_ms=args.slow_ms,
            ))
            print(f"added {url}")
        session.commit()
    print("Done. Restart the monitor (or it picks them up on next start) to schedule them.")


if __name__ == "__main__":
    main()
