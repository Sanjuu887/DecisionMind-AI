import os
from unittest.mock import MagicMock

import pytest
from sqlalchemy import Engine, event, text
from sqlalchemy.exc import OperationalError

from app.db.session import (
    DatabaseUnavailableError,
    check_database_connection,
    create_database_engine,
    create_session_factory,
    get_db_session,
)


def test_sqlite_connection_and_request_session_lifecycle(tmp_path, monkeypatch) -> None:
    engine = create_database_engine(f"sqlite:///{tmp_path / 'session-test.db'}")
    checkouts: list[bool] = []
    checkins: list[bool] = []
    event.listen(engine, "checkout", lambda *_: checkouts.append(True))
    event.listen(engine, "checkin", lambda *_: checkins.append(True))
    factory = create_session_factory(engine)
    monkeypatch.setattr("app.db.session.get_session_factory", lambda: factory)

    session_dependency = get_db_session()
    session = next(session_dependency)
    assert session.execute(text("SELECT 1")).scalar_one() == 1
    session_dependency.close()

    assert checkouts
    assert len(checkins) == len(checkouts)
    engine.dispose()


def test_connection_failure_is_translated_without_driver_details() -> None:
    engine = MagicMock(spec=Engine)
    engine.connect.side_effect = OperationalError("SELECT 1", {}, OSError("connection refused"))

    with pytest.raises(DatabaseUnavailableError, match="PostgreSQL is unavailable"):
        check_database_connection(engine)


@pytest.mark.integration
@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL is not configured")
def test_postgres_connection_integration() -> None:
    engine = create_database_engine(os.environ["TEST_DATABASE_URL"])
    try:
        check_database_connection(engine)
    finally:
        engine.dispose()
