"""Change a dummy API's behaviour from the command line.

Examples:
    python scripts/simulate.py payments error500
    python scripts/simulate.py payments normal
    python scripts/simulate.py reset
    python scripts/simulate.py status
"""
import json
import os
import sys

import httpx

BASE = os.getenv("DUMMY_BASE_URL", "http://127.0.0.1:8001")
USAGE = "usage: simulate.py <api> <normal|error500|slow|timeout|offline> | reset | status"


def main(argv: list[str]) -> int:
    try:
        if argv == ["status"]:
            r = httpx.get(f"{BASE}/admin/state")
        elif argv == ["reset"]:
            r = httpx.post(f"{BASE}/admin/reset")
        elif len(argv) == 2:
            r = httpx.post(f"{BASE}/admin/mode", json={"api": argv[0], "mode": argv[1]})
        else:
            print(USAGE)
            return 2
    except httpx.HTTPError as exc:
        print(f"Could not reach dummy APIs at {BASE}: {exc}")
        return 1
    if r.status_code != 200:
        print(f"Error {r.status_code}: {r.text}")
        return 1
    print(json.dumps(r.json(), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
