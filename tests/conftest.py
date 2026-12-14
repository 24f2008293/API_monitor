import os
import sys
from pathlib import Path

import pytest

# make "monitor" importable and keep tests away from the real database / scheduler
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ["SCHEDULER_ENABLED"] = "false"
os.environ["ADMIN_USERNAME"] = "admin"
os.environ["ADMIN_PASSWORD"] = "admin123"
os.environ["EMAIL_MODE"] = "file"

from sqlalchemy.orm import sessionmaker  # noqa: E402

from monitor.config import Settings  # noqa: E402
from monitor.db import init_db, make_engine  # noqa: E402


@pytest.fixture
def session_factory(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'test.db'}")
    init_db(bind=engine)
    yield sessionmaker(bind=engine, expire_on_commit=False)
    engine.dispose()


@pytest.fixture
def cfg(tmp_path):
    return Settings(
        failure_threshold=3, retry_delay_seconds=0, email_mode="file",
        outbox_dir=str(tmp_path / "outbox"), alert_to=["dev@example.com"],
    )
