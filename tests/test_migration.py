"""An existing monitor.db from an older version must keep working: new
nullable columns are added automatically on start-up."""
from sqlalchemy import inspect, text

from monitor.db import add_missing_columns, init_db, make_engine


def test_old_database_gets_new_columns(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as conn:  # a monitored_apis table as it looked before alert_emails existed
        conn.execute(text(
            "CREATE TABLE monitored_apis (id INTEGER PRIMARY KEY, name VARCHAR(100), url VARCHAR(500))"
        ))
        conn.execute(text("INSERT INTO monitored_apis (name, url) VALUES ('Payments', 'http://x/api/payments')"))

    init_db(bind=engine)

    columns = {c["name"] for c in inspect(engine).get_columns("monitored_apis")}
    assert "alert_emails" in columns
    with engine.connect() as conn:  # old row still there
        assert conn.execute(text("SELECT name FROM monitored_apis")).scalar() == "Payments"
    assert add_missing_columns(engine) == []  # running again changes nothing
