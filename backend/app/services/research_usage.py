from datetime import date, datetime, timezone

from sqlalchemy import Engine
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session, sessionmaker

from app.models.research_usage import ResearchUsageMonth


class ResearchCreditLimitReached(RuntimeError):
    pass


def reserve_tavily_credit(
    session_factory: sessionmaker[Session],
    monthly_limit: int,
    *,
    now: datetime | None = None,
) -> int:
    if not 1 <= monthly_limit <= 1000:
        raise ValueError("The Tavily monthly credit limit must be between 1 and 1000.")
    usage_month = _month_start(now or datetime.now(timezone.utc))
    with session_factory() as session:
        engine: Engine = session.get_bind()
        table = ResearchUsageMonth.__table__
        values = {
            "provider": "tavily",
            "usage_month": usage_month,
            "credits_used": 1,
        }
        if engine.dialect.name == "postgresql":
            statement = postgresql_insert(ResearchUsageMonth).values(**values)
        elif engine.dialect.name == "sqlite":
            statement = sqlite_insert(ResearchUsageMonth).values(**values)
        else:
            raise RuntimeError(
                "Tavily monthly credit tracking requires PostgreSQL or SQLite."
            )
        statement = statement.on_conflict_do_update(
            index_elements=[table.c.provider, table.c.usage_month],
            set_={"credits_used": table.c.credits_used + 1},
            where=table.c.credits_used < monthly_limit,
        ).returning(table.c.credits_used)
        credits_used = session.execute(statement).scalar_one_or_none()
        session.commit()
        if credits_used is None:
            raise ResearchCreditLimitReached(
                "The configured monthly Tavily credit allowance has been reached."
            )
        return int(credits_used)


def _month_start(value: datetime) -> date:
    normalized = value.astimezone(timezone.utc) if value.tzinfo else value.replace(
        tzinfo=timezone.utc
    )
    return date(normalized.year, normalized.month, 1)
