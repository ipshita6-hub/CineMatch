"""Account preferences, ratings, history and onboarding."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import settings
from app.db.session import get_db
from app.models.entities import (
    Movie, Rating, RecommendationHistory, User, UserEmbedding, UserPreference,
)
from app.schemas.models import (
    OnboardingRequest, OnboardingResponse, PreferenceRequest, PreferenceResponse,
    RatingRequest, RatingResponse,
)
from app.services import fitting
from app.services.catalog import build_responses, display_title
from app.services.recommender import get_recommendation_service, invalidate_user

router = APIRouter(prefix="/users/me", tags=["users"])


def _prefs(db: Session, user: User, *, commit: bool = True) -> UserPreference:
    row = db.query(UserPreference).filter(UserPreference.user_id == user.id).one_or_none()
    if row is None:
        row = UserPreference(user_id=user.id, preferred_genres="", default_model="neumf")
        db.add(row)
        if commit:
            db.commit()
            db.refresh(row)
        else:
            # Caller is batching; flush to get the id without ending its transaction.
            db.flush()
    return row


def _fetch_movies(db: Session, movie_ids: list[int]) -> dict[int, Movie]:
    """One query for every movie referenced, 404ing if any is unknown."""
    if not movie_ids:
        return {}
    rows = db.query(Movie).filter(Movie.movie_id.in_(set(movie_ids))).all()
    found = {m.movie_id: m for m in rows}
    missing = sorted(set(movie_ids) - found.keys())
    if missing:
        raise HTTPException(404, f"Movie {missing[0]} not found" if len(missing) == 1
                            else f"Movies not found: {missing}")
    return found


def _apply_ratings(db: Session, user: User, pairs: list[tuple[int, float]]) -> dict[int, Rating]:
    """Upsert many ratings in memory. No commit - the caller owns the transaction.

    Onboarding used to call a commit-per-rating helper in a loop, which meant up
    to ~120 sequential round trips to a remote database for one submission. This
    does two queries regardless of how many ratings arrive.
    """
    if not pairs:
        return {}
    ids = [m for m, _ in pairs]
    existing = {r.movie_id: r for r in db.query(Rating).filter(
        Rating.user_id == user.id, Rating.movie_id.in_(set(ids))).all()}
    out: dict[int, Rating] = {}
    for movie_id, value in pairs:
        row = existing.get(movie_id)
        if row is None:
            row = Rating(user_id=user.id, movie_id=movie_id, rating=value)
            db.add(row)
            existing[movie_id] = row
        else:
            row.rating = value
        out[movie_id] = row
    return out


def _upsert_rating(db: Session, user: User, movie_id: int, value: float) -> tuple[Rating, Movie]:
    """Single-rating path: still its own transaction, now without the extra reads."""
    movies = _fetch_movies(db, [movie_id])
    row = _apply_ratings(db, user, [(movie_id, value)])[movie_id]
    db.commit()
    db.refresh(row)
    return row, movies[movie_id]


@router.get("/preferences", response_model=PreferenceResponse)
def get_preferences(db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)) -> PreferenceResponse:
    row = _prefs(db, user)
    return PreferenceResponse(
        preferred_genres=[g for g in row.preferred_genres.split(",") if g],
        default_model=row.default_model, updated_at=row.updated_at)


@router.put("/preferences", response_model=PreferenceResponse)
def put_preferences(payload: PreferenceRequest, db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)) -> PreferenceResponse:
    known = set(get_recommendation_service().ml.genre_columns)
    unknown = [g for g in payload.preferred_genres if g not in known]
    if unknown:
        raise HTTPException(422, f"Unknown genres: {unknown}")
    row = _prefs(db, user)
    row.preferred_genres = ",".join(payload.preferred_genres)
    row.default_model = payload.default_model
    db.commit()
    db.refresh(row)
    invalidate_user(user.id)
    return PreferenceResponse(
        preferred_genres=[g for g in row.preferred_genres.split(",") if g],
        default_model=row.default_model, updated_at=row.updated_at)


@router.post("/ratings", response_model=RatingResponse, status_code=201)
def submit_rating(payload: RatingRequest, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)) -> RatingResponse:
    row, movie = _upsert_rating(db, user, payload.movie_id, payload.rating)
    invalidate_user(user.id)
    # Queue the refit rather than running it here: a star click should cost an
    # insert, not 220 optimiser steps on a shared tenth of a CPU.
    n_ratings = fitting.count_ratings(db, user.id)
    if fitting.mark_pending(db, user, n_ratings) is not None:
        db.commit()
        fitting.enqueue_fit(user.id)
    return RatingResponse(movie_id=row.movie_id,
                          title=display_title(movie.title) if movie else None,
                          rating=row.rating, created_at=row.created_at,
                          updated_at=row.updated_at)


@router.delete("/ratings/{movie_id}", status_code=204)
def delete_rating(movie_id: int, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)) -> None:
    row = db.query(Rating).filter(Rating.user_id == user.id,
                                  Rating.movie_id == movie_id).one_or_none()
    if row is None:
        raise HTTPException(404, "You have not rated that movie")
    db.delete(row)
    db.commit()
    invalidate_user(user.id)
    n_ratings = fitting.count_ratings(db, user.id)
    if n_ratings < fitting.MIN_RATINGS_FOR_FOLD_IN:
        # Below the threshold there is nothing honest to personalise from, so
        # drop the embedding rather than keep serving one fitted on more data.
        stale = db.query(UserEmbedding).filter(UserEmbedding.user_id == user.id).one_or_none()
        if stale is not None:
            db.delete(stale)
            db.commit()
    elif fitting.mark_pending(db, user, n_ratings) is not None:
        db.commit()
        fitting.enqueue_fit(user.id)


@router.get("/ratings")
def my_ratings(db: Session = Depends(get_db), user: User = Depends(get_current_user),
               limit: int = Query(100, ge=1, le=500)) -> dict:
    rows = (db.query(Rating).filter(Rating.user_id == user.id)
            .order_by(Rating.updated_at.desc()).limit(limit).all())
    movies = {m.movie_id: m for m in db.query(Movie).filter(
        Movie.movie_id.in_([r.movie_id for r in rows])).all()} if rows else {}
    ordered = [movies[r.movie_id] for r in rows if r.movie_id in movies]
    responses = build_responses(db, ordered, {r.movie_id: r.rating for r in rows})
    return {"count": len(responses), "items": [r.model_dump() for r in responses]}


@router.get("/history")
def my_history(db: Session = Depends(get_db), user: User = Depends(get_current_user),
               limit: int = Query(50, ge=1, le=200)) -> dict:
    rows = (db.query(RecommendationHistory)
            .filter(RecommendationHistory.user_id == user.id)
            .order_by(RecommendationHistory.created_at.desc()).limit(limit).all())
    movies = {m.movie_id: m for m in db.query(Movie).filter(
        Movie.movie_id.in_([r.movie_id for r in rows])).all()} if rows else {}
    return {
        "count": len(rows),
        "items": [{
            "movie_id": r.movie_id,
            "title": (display_title(movies[r.movie_id].title)
                      if r.movie_id in movies else None),
            "score": r.recommendation_score, "rank": r.rank,
            "model_name": r.model_name, "created_at": r.created_at,
        } for r in rows],
    }


@router.get("/status")
def personalisation_status(db: Session = Depends(get_db),
                           user: User = Depends(get_current_user)) -> dict:
    emb = db.query(UserEmbedding).filter(UserEmbedding.user_id == user.id).one_or_none()
    n_ratings = db.query(Rating).filter(Rating.user_id == user.id).count()
    fitted = emb is not None and bool(emb.vectors)
    if emb is not None:
        fit_status = emb.fit_status
    elif n_ratings < fitting.MIN_RATINGS_FOR_FOLD_IN:
        fit_status = "not_enough_ratings"
    else:
        fit_status = "ready"
    fit_pending = fit_status in ("pending", "running", "deferred")

    # Self-heal. A fit can be orphaned by a restart or a worker that was killed
    # mid-flight; the user polling this endpoint is the one who notices, so they
    # repair their own row. Without this a row could sit "pending" forever.
    if fit_pending and emb is not None and not fitting.is_pending(user.id):
        marker = emb.fit_started_at or emb.fit_requested_at
        age = (datetime.now(timezone.utc) - marker).total_seconds() if marker else None
        if age is None or age > settings.fit_stale_after_seconds:
            fitting.enqueue_fit(user.id)

    return {
        "onboarded": user.onboarded,
        "ratings_submitted": n_ratings,
        "movielens_user_id": user.movielens_user_id,
        "embedding_fitted": fitted,
        "embedding_ratings": emb.n_ratings if emb else 0,
        "embedding_updated_at": emb.updated_at if emb else None,
        "personalisation_available": fitted or user.movielens_user_id is not None,
        "is_stale": bool(emb.is_stale) if emb else False,
        "fit_status": fit_status,
        "fit_pending": fit_pending,
        "fit_error": emb.fit_error if emb else None,
        "fit_requested_at": emb.fit_requested_at if emb else None,
        "fit_started_at": emb.fit_started_at if emb else None,
        "queue_depth": fitting.queue_depth(),
        "method": ("dataset profile" if user.movielens_user_id
                   else "fitting your embedding now" if fit_pending and not fitted
                   else "fold-in user embedding" if fitted else "popularity fallback"),
    }


@router.post("/embedding/refit", status_code=202)
def refit_embedding(db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)) -> dict:
    """Ask for the embedding to be fitted again. Powers the UI's retry button."""
    n_ratings = fitting.count_ratings(db, user.id)
    if n_ratings < fitting.MIN_RATINGS_FOR_FOLD_IN:
        raise HTTPException(
            422, f"Rate at least {fitting.MIN_RATINGS_FOR_FOLD_IN} movies first; "
                 f"you have rated {n_ratings}.")
    fitting.mark_pending(db, user, n_ratings)
    db.commit()
    outcome = fitting.enqueue_fit(user.id)
    return {"fit_status": "ready" if outcome == "inline" else "pending",
            "queued": outcome, "detail": "Refitting your NeuMF embedding."}


@router.post("/onboarding", response_model=OnboardingResponse)
def onboarding(payload: OnboardingRequest, db: Session = Depends(get_db),
               user: User = Depends(get_current_user)) -> OnboardingResponse:
    known = set(get_recommendation_service().ml.genre_columns)
    unknown = [g for g in payload.preferred_genres if g not in known]
    if unknown:
        raise HTTPException(422, f"Unknown genres: {unknown}")

    row = _prefs(db, user, commit=False)
    row.preferred_genres = ",".join(payload.preferred_genres)

    # Collapse duplicate movie_ids first: two entries for one film would violate
    # the (user, movie) unique constraint on flush.
    pairs = list({r.movie_id: r.rating for r in payload.ratings}.items())
    _fetch_movies(db, [m for m, _ in pairs])
    _apply_ratings(db, user, pairs)
    recorded = len(pairs)

    user.onboarded = True

    # Mark the fit pending in the SAME transaction as the ratings that justify
    # it, so the two can never disagree.
    # Flush first: the session is autoflush=False, so without this the COUNT
    # would not see the rows _apply_ratings just added.
    db.flush()
    n_ratings = fitting.count_ratings(db, user.id)
    marked = fitting.mark_pending(db, user, n_ratings)

    # One commit for preferences, every rating, the onboarded flag and the
    # pending mark, so a half-saved onboarding is not possible.
    db.commit()
    invalidate_user(user.id)

    # Fitting happens on the background worker; the request returns now. The
    # browser polls /users/me/status and the page switches itself over.
    queued = False
    if marked is not None:
        queued = fitting.enqueue_fit(user.id) in ("queued", "inline", "already_pending")

    row = db.query(UserEmbedding).filter(UserEmbedding.user_id == user.id).one_or_none()
    fitted = row is not None and bool(row.vectors)
    if row is None:
        fit_status = "not_enough_ratings"
        detail = (f"Rate at least {fitting.MIN_RATINGS_FOR_FOLD_IN} movies to unlock "
                  "personalised recommendations. Showing popular films until then.")
    elif fitted:
        fit_status = row.fit_status
        detail = "Your NeuMF embedding is ready."
    else:
        fit_status = row.fit_status
        detail = ("Saved. We are fitting your NeuMF embedding in the background - "
                  "popular films until it lands, then the page updates itself.")

    return OnboardingResponse(
        onboarded=True, ratings_recorded=recorded, embedding_fitted=fitted,
        embedding_detail=detail,
        personalisation_available=fitted or user.movielens_user_id is not None,
        fit_status=fit_status, fit_queued=queued)
