from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.db.base import Base
from app.models.research_usage import ResearchUsageMonth
from app.services.research_usage import (
    ResearchCreditLimitReached,
    reserve_tavily_credit,
)


def test_tavily_credit_reservation_enforces_monthly_limit_and_resets(
    tmp_path,
) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'research-usage.db'}")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, class_=Session)
    now = datetime(2026, 12, 6, tzinfo=timezone.utc)

    assert reserve_tavily_credit(session_factory, 2, now=now) == 1
    assert reserve_tavily_credit(session_factory, 2, now=now) == 2
    with pytest.raises(ResearchCreditLimitReached):
        reserve_tavily_credit(session_factory, 2, now=now)

    assert reserve_tavily_credit(
        session_factory,
        2,
        now=datetime(2027, 1, 1, tzinfo=timezone.utc),
    ) == 1
    with session_factory() as session:
        rows = session.scalars(
            select(ResearchUsageMonth).order_by(ResearchUsageMonth.usage_month)
        ).all()
    assert [(row.usage_month.isoformat(), row.credits_used) for row in rows] == [
        ("2026-12-01", 2),
        ("2027-01-01", 1),
    ]
    engine.dispose()
