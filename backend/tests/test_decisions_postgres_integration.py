import os
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.db.session import get_db_session
from app.dependencies.request import get_app_settings
from app.main import app
from app.models.auth import User
from app.models.decision import Decision


@pytest.mark.integration
@pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"),
    reason="TEST_DATABASE_URL is not configured",
)
def test_decision_crud_against_postgres() -> None:
    engine = create_engine(os.environ["TEST_DATABASE_URL"], pool_pre_ping=True)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    settings = Settings(
        _env_file=None,
        environment="test",
        postgres_url=os.environ["TEST_DATABASE_URL"],
        jwt_secret="live-postgres-integration-secret-32-chars",
    )
    previous_overrides = app.dependency_overrides.copy()
    created_user_ids: set[UUID] = set()
    created_decision_ids: set[UUID] = set()
    unique_id = uuid4().hex

    def override_session():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_session
    app.dependency_overrides[get_app_settings] = lambda: settings

    def register(client: TestClient, label: str) -> tuple[str, UUID, str]:
        email = f"decisionmind-live-{unique_id}-{label}@example.invalid"
        password = f"{uuid4().hex}Aa!"
        response = client.post(
            "/api/v1/auth/register",
            json={
                "full_name": f"Live PostgreSQL {label}",
                "email": email,
                "password": password,
                "confirm_password": password,
            },
        )
        assert response.status_code == 201
        access_token = response.json()["access_token"]
        user_id = UUID(response.json()["user"]["id"])
        created_user_ids.add(user_id)
        return email, user_id, password

    try:
        with TestClient(app) as client:
            email_a, user_a_id, password_a = register(client, "A")
            email_b, user_b_id, password_b = register(client, "B")

            login_a = client.post(
                "/api/v1/auth/login",
                json={"email": email_a, "password": password_a},
            )
            login_b = client.post(
                "/api/v1/auth/login",
                json={"email": email_b, "password": password_b},
            )
            assert login_a.status_code == login_b.status_code == 200
            token_a = login_a.json()["access_token"]
            token_b = login_b.json()["access_token"]
            headers_a = {"Authorization": f"Bearer {token_a}"}
            headers_b = {"Authorization": f"Bearer {token_b}"}

            me_a = client.get("/api/v1/auth/me", headers=headers_a)
            me_b = client.get("/api/v1/auth/me", headers=headers_b)
            assert UUID(me_a.json()["id"]) == user_a_id
            assert UUID(me_b.json()["id"]) == user_b_id

            created = client.post(
                "/api/v1/decisions",
                headers=headers_a,
                json={
                    "title": f"LIVE-PG {unique_id}: supplier launch",
                    "problem_statement": "Select a supplier before the launch window.",
                    "desired_outcome": "Meet launch demand within the approved budget.",
                    "context": "Constraints: delivery in six weeks and no more than 8% cost variance.",
                    "alternatives": ["Supplier North", "Supplier South"],
                },
            )
            assert created.status_code == 201
            decision_id = UUID(created.json()["id"])
            created_decision_ids.add(decision_id)
            assert created.json()["status"] == "DRAFT"
            assert "user_id" not in created.json()

            with factory() as session:
                stored = session.get(Decision, decision_id)
                assert stored is not None
                assert stored.user_id == user_a_id
                assert stored.title == f"LIVE-PG {unique_id}: supplier launch"
                assert stored.status == "DRAFT"

            updated_title = f"LIVE-PG {unique_id}: revised supplier decision"
            updated_context = "Revised constraints: delivery in five weeks and cost variance under 6%."
            updated = client.patch(
                f"/api/v1/decisions/{decision_id}",
                headers=headers_a,
                json={"title": updated_title, "context": updated_context},
            )
            assert updated.status_code == 200
            reloaded = client.get(
                f"/api/v1/decisions/{decision_id}",
                headers=headers_a,
            )
            assert reloaded.json()["title"] == updated_title
            assert reloaded.json()["context"] == updated_context

            search = client.get(
                "/api/v1/decisions",
                headers=headers_a,
                params={
                    "q": unique_id,
                    "status": "DRAFT",
                    "sort_by": "title",
                    "sort_order": "asc",
                    "page": 1,
                    "page_size": 1,
                },
            )
            assert search.status_code == 200
            assert search.json()["total"] == 1
            assert search.json()["items"][0]["id"] == str(decision_id)
            assert client.get(
                "/api/v1/decisions",
                headers=headers_a,
                params={"q": "no-live-record-matches-this"},
            ).json()["items"] == []
            assert client.get(
                "/api/v1/decisions",
                headers=headers_a,
                params={"page": 0},
            ).status_code == 422
            assert client.get(
                "/api/v1/decisions",
                headers=headers_a,
                params={"status": "UNKNOWN"},
            ).status_code == 422

            summary_a = client.get("/api/v1/decisions/summary", headers=headers_a)
            summary_b = client.get("/api/v1/decisions/summary", headers=headers_b)
            assert summary_a.json()["total"] == 1
            assert summary_a.json()["drafts"] == 1
            assert summary_a.json()["submitted"] == 0
            assert summary_a.json()["recent_decisions"][0]["id"] == str(decision_id)
            assert summary_b.json()["total"] == 0

            disposable = client.post(
                "/api/v1/decisions",
                headers=headers_a,
                json={
                    "title": f"LIVE-PG {unique_id}: deletion check",
                    "problem_statement": "Verify owner-only draft deletion.",
                },
            )
            assert disposable.status_code == 201
            disposable_id = UUID(disposable.json()["id"])
            created_decision_ids.add(disposable_id)
            assert client.delete(
                f"/api/v1/decisions/{disposable_id}",
                headers=headers_a,
            ).status_code == 204
            with factory() as session:
                assert session.get(Decision, disposable_id) is None

            submitted = client.post(
                f"/api/v1/decisions/{decision_id}/submit",
                headers=headers_a,
            )
            assert submitted.status_code == 200
            assert submitted.json()["status"] == "SUBMITTED"
            assert submitted.json()["submitted_at"] is not None
            assert client.patch(
                f"/api/v1/decisions/{decision_id}",
                headers=headers_a,
                json={"title": "Submitted records must not change"},
            ).status_code == 409
            assert client.delete(
                f"/api/v1/decisions/{decision_id}",
                headers=headers_a,
            ).status_code == 409

            assert client.get(
                f"/api/v1/decisions/{decision_id}",
                headers=headers_b,
            ).status_code == 404
            assert client.patch(
                f"/api/v1/decisions/{decision_id}",
                headers=headers_b,
                json={"title": "Cross-account edit"},
            ).status_code == 404
            assert client.delete(
                f"/api/v1/decisions/{decision_id}",
                headers=headers_b,
            ).status_code == 404

            unchanged = client.get(
                f"/api/v1/decisions/{decision_id}",
                headers=headers_a,
            )
            assert unchanged.status_code == 200
            assert unchanged.json()["title"] == updated_title
            assert unchanged.json()["context"] == updated_context
            assert unchanged.json()["status"] == "SUBMITTED"
    finally:
        try:
            with factory() as cleanup_session:
                for user_id in created_user_ids:
                    user = cleanup_session.get(User, user_id)
                    if user is not None:
                        cleanup_session.delete(user)
                cleanup_session.commit()

                remaining_users = cleanup_session.scalars(
                    select(User.id).where(User.id.in_(created_user_ids))
                ).all()
                remaining_decisions = cleanup_session.scalars(
                    select(Decision.id).where(Decision.id.in_(created_decision_ids))
                ).all()
                assert not remaining_users
                assert not remaining_decisions
        finally:
            app.dependency_overrides.clear()
            app.dependency_overrides.update(previous_overrides)
            engine.dispose()
