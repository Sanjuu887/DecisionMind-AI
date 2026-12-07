from collections.abc import Generator
from functools import lru_cache

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings


class DatabaseError(RuntimeError):
    pass


class DatabaseConfigurationError(DatabaseError):
    pass


class DatabaseUnavailableError(DatabaseError):
    pass


def create_database_engine(database_url: str | URL) -> Engine:
    return create_engine(database_url, pool_pre_ping=True)


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    try:
        database_url = get_settings().sqlalchemy_database_url
    except (ValueError, TypeError) as exc:
        raise DatabaseConfigurationError(str(exc)) from exc
    try:
        return create_database_engine(database_url)
    except (SQLAlchemyError, ValueError) as exc:
        raise DatabaseConfigurationError("PostgreSQL connection configuration is invalid") from exc


@lru_cache(maxsize=1)
def get_session_factory() -> sessionmaker[Session]:
    return create_session_factory(get_engine())


def get_db_session() -> Generator[Session, None, None]:
    with get_session_factory()() as session:
        yield session


def check_database_connection(engine: Engine | None = None) -> None:
    try:
        target_engine = engine if engine is not None else get_engine()
        with target_engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except DatabaseError:
        raise
    except SQLAlchemyError as exc:
        raise DatabaseUnavailableError("PostgreSQL is unavailable") from exc


def dispose_database() -> None:
    if get_engine.cache_info().currsize:
        get_engine().dispose()
    get_session_factory.cache_clear()
    get_engine.cache_clear()
