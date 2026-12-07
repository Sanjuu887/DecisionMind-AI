from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect


def test_initial_migration_upgrades_and_downgrades(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'migration-test.db'}")
    config = Config(str(Path(__file__).parents[1] / "alembic.ini"))

    with engine.connect() as connection:
        config.attributes["connection"] = connection

        command.upgrade(config, "head")
        inspector = inspect(connection)
        table_names = set(inspector.get_table_names())
        assert {
            "alembic_version",
            "users",
            "refresh_sessions",
            "password_reset_tokens",
            "decisions",
            "decision_understandings",
            "understanding_revisions",
            "information_gaps",
            "follow_up_questions",
            "follow_up_answers",
            "knowledge_documents",
            "decision_documents",
            "workflow_runs",
            "general_tasks",
            "workflow_tasks",
            "workflow_events",
            "decision_results",
            "research_usage_months",
        } <= table_names
        assert connection.exec_driver_sql(
            "SELECT version_num FROM alembic_version"
        ).scalar_one() == "0011_tavily_monthly_usage"
        workflow_columns = {
            column["name"] for column in inspector.get_columns("workflow_runs")
        }
        assert {"decision_id", "general_task_id"} <= workflow_columns
        assert "conversation" in {
            column["name"] for column in inspector.get_columns("general_tasks")
        }

        command.downgrade(config, "base")
        assert connection.exec_driver_sql(
            "SELECT version_num FROM alembic_version"
        ).scalar_one_or_none() is None

        command.upgrade(config, "head")
        assert connection.exec_driver_sql(
            "SELECT version_num FROM alembic_version"
        ).scalar_one() == "0011_tavily_monthly_usage"
        assert "decisions" in inspect(connection).get_table_names()
        assert "knowledge_documents" in inspect(connection).get_table_names()

    engine.dispose()
