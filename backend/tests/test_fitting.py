"""The background fold-in path.

The rest of the suite runs with FIT_INLINE=1 so that assertions about the
embedding can be made immediately after onboarding. These tests turn that off
and exercise what production actually does: the request returns straight away,
a worker thread does the fitting, and the client finds out by polling
/users/me/status.
"""

from __future__ import annotations

import pytest

from app.core.config import settings
from app.db.session import SessionLocal
from app.models.entities import UserEmbedding
from app.services import fitting


@pytest.fixture
def background_fits():
    """Run fits on the worker thread rather than inline, for one test."""
    original = settings.fit_inline
    settings.fit_inline = False
    fitting.start_worker()
    try:
        yield
    finally:
        fitting.stop_worker(timeout=30)
        settings.fit_inline = original


def _onboard(auth_client, movie_ids, n=5):
    return auth_client.post("/users/me/onboarding", json={
        "preferred_genres": ["Action"],
        "ratings": [{"movie_id": m, "rating": 5.0} for m in movie_ids[:n]],
    })


def test_onboarding_returns_before_the_fit_and_then_completes(
        background_fits, auth_client, seeded_movie_ids):
    r = _onboard(auth_client, seeded_movie_ids)
    assert r.status_code == 200
    body = r.json()

    # The save is done; the fit is not. The user is already free to move on.
    assert body["onboarded"] is True
    assert body["ratings_recorded"] == 5
    assert body["fit_status"] in ("pending", "running")
    assert body["fit_queued"] is True

    assert fitting.wait_for_idle(60) is True

    status = auth_client.get("/users/me/status").json()
    assert status["fit_status"] == "ready"
    assert status["fit_pending"] is False
    assert status["embedding_fitted"] is True
    assert status["is_stale"] is False

    recs = auth_client.get("/recommendations/me",
                           params={"limit": 5, "model": "neumf"}).json()
    assert recs["personalised"] is True


def test_a_pending_fit_is_not_queued_twice(background_fits, auth_client, seeded_movie_ids):
    """Rating several films quickly should cost one fit, not one each."""
    _onboard(auth_client, seeded_movie_ids)
    first = fitting.enqueue_fit(auth_client.user["id"])
    second = fitting.enqueue_fit(auth_client.user["id"])
    assert "already_pending" in (first, second)
    fitting.wait_for_idle(60)


def test_a_failed_fit_is_recorded_and_keeps_the_old_vectors(
        background_fits, auth_client, seeded_movie_ids, monkeypatch):
    # Succeed once so there is something to preserve.
    _onboard(auth_client, seeded_movie_ids)
    assert fitting.wait_for_idle(60)
    user_id = auth_client.user["id"]
    with SessionLocal() as db:
        before = db.query(UserEmbedding).filter(
            UserEmbedding.user_id == user_id).one().vectors
    assert before

    def explode(self, db, user):
        raise RuntimeError("simulated torch failure")

    monkeypatch.setattr(
        "app.services.recommender.RecommendationService.fit_and_store_vectors", explode)
    fitting.enqueue_fit(user_id)
    assert fitting.wait_for_idle(60)

    status = auth_client.get("/users/me/status").json()
    assert status["fit_status"] == "failed"
    assert "simulated torch failure" in status["fit_error"]
    # A failure must not destroy what was already working.
    with SessionLocal() as db:
        assert db.query(UserEmbedding).filter(
            UserEmbedding.user_id == user_id).one().vectors == before


def test_an_orphaned_fit_is_re_queued_by_a_status_poll(
        background_fits, auth_client, seeded_movie_ids):
    """A worker killed mid-fit must not leave a row pending forever."""
    _onboard(auth_client, seeded_movie_ids)
    assert fitting.wait_for_idle(60)
    user_id = auth_client.user["id"]

    # Simulate a process that died while fitting: stuck on `running`, with a
    # start time far enough in the past to be considered abandoned.
    from datetime import datetime, timedelta, timezone
    with SessionLocal() as db:
        row = db.query(UserEmbedding).filter(UserEmbedding.user_id == user_id).one()
        row.fit_status = "running"
        row.is_stale = True
        row.fit_started_at = datetime.now(timezone.utc) - timedelta(
            seconds=settings.fit_stale_after_seconds + 60)
        db.commit()

    auth_client.get("/users/me/status")          # the poll repairs it
    assert fitting.wait_for_idle(60)

    after = auth_client.get("/users/me/status").json()
    assert after["fit_status"] == "ready"
    assert after["fit_pending"] is False


def test_the_refit_endpoint_requires_enough_ratings(auth_client):
    r = auth_client.post("/users/me/embedding/refit")
    assert r.status_code == 422
    assert "at least 3" in r.json()["detail"]
