from datetime import date

from sqlalchemy import Date, Integer, String, CheckConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ResearchUsageMonth(Base):
    __tablename__ = "research_usage_months"

    provider: Mapped[str] = mapped_column(String(32), primary_key=True)
    usage_month: Mapped[date] = mapped_column(Date, primary_key=True)
    credits_used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    __table_args__ = (
        CheckConstraint("credits_used >= 0", name="ck_research_usage_credits_nonnegative"),
    )
