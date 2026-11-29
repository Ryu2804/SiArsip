"""Daily job: shred every share grant whose expiry has passed.

The API also checks expiry on every sharing request, so this script is a
backstop for grants nobody touches again. It wipes the wrapped K_share, the
wrapped per-file DEK copies, and the grant file rows, then marks the request
``expired``.

Usage (from apps/api, with the repo-root .env available):
    uv run python scripts/expire_shares.py

Cron example (03:10 every day):
    10 3 * * * cd /srv/siarsip/apps/api && uv run python scripts/expire_shares.py
"""

import logging
import sys
from pathlib import Path

# Running a file inside scripts/ puts that directory, not apps/api, on sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.database import SessionLocal  # noqa: E402
from app.services import share_service  # noqa: E402


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    log = logging.getLogger("siarsip.expire_shares")

    db = SessionLocal()
    try:
        ended = share_service.expire_overdue(db)
    finally:
        db.close()

    log.info("expire_shares selesai: %d grant dihentikan", ended)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
