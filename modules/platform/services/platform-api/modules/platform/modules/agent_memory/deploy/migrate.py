"""Explicitly migrate the Agent memory schema; never print a database credential."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys


SERVICE = next(parent for parent in Path(__file__).resolve().parents
               if (parent / "app/main.py").is_file() and (parent / "modules/_shared").is_dir())
if str(SERVICE) not in sys.path:
    sys.path.insert(0, str(SERVICE))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsn-file", type=Path, help="Private file containing a PostgreSQL DSN")
    args = parser.parse_args()
    path = args.dsn_file or (Path(os.environ["AW_HIL_MEMORY_DSN_FILE"])
                             if os.environ.get("AW_HIL_MEMORY_DSN_FILE") else None)
    if path is None:
        parser.error("--dsn-file or AW_HIL_MEMORY_DSN_FILE is required")
    try:
        dsn = path.read_text(encoding="utf8").strip()
        if not dsn:
            parser.error("The database credential file is empty")
        from modules.platform.modules.agent_memory.infrastructure.postgres import PostgresStore
        PostgresStore(dsn).migrate()
    except Exception:
        # Driver and filesystem errors can contain the DSN or its private path.
        print("Agent memory migration failed; check database access, role and schema version.", file=sys.stderr)
        return 1
    print("Agent memory PostgreSQL schema migration completed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
