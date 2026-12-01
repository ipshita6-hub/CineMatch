"""Background cold-start fold-in.

Fitting a new user's embedding used to happen inline, inside the onboarding
request and inside every single star click. That is wrong for three reasons on
a small instance:

* it holds the request open for the whole optimisation,
* the first fit in a process allocates ~86 MB for PyTorch's autograd machinery,
  which on a 512 MB box with a 442 MB baseline is enough to get the worker
  OOM-killed mid-request, and
* a user rating five films in a row triggered five full fits.

So the work moves to a single background worker thread. The request saves the
ratings, marks the embedding pending and returns; the browser polls
`/users/me/status` and the page switches itself over when the fit lands. If the
fit fails the account simply keeps serving popularity results - nobody is ever
stranded on a spinner.

Why a thread rather than FastAPI's BackgroundTasks: Starlette keeps the request
task, and therefore the client's keep-alive connection, open until background
tasks finish - which is the very connection the status poll wants to reuse. A
thread also makes "exactly one fit at a time" structural, so three simultaneous
onboardings cannot mean three autograd arenas at once.
"""

from __future__ import annotations

import gc
import logging
import queue
import threading
import time
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.core import memory
from app.core.config import settings
from app.db.session import SessionLocal
from app.models.entities import Rating, User, UserEmbedding
from app.services.recommender import MIN_RATINGS_FOR_FOLD_IN

logger = logging.getLogger("movierec")

_QUEUE_MAX = 64
_queue: queue.Queue[int] = queue.Queue(maxsize=_QUEUE_MAX)
_pending: set[int] = set()
_pending_lock = threading.Lock()
_worker: threading.Thread | None = None
_shutdown = threading.Event()
_idle = threading.Event()
_idle.set()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# --------------------------------------------------------------------- marking

def mark_pending(db: Session, user: User, n_ratings: int) -> UserEmbedding | None:
    """Flag a user's embedding as needing a refit. Does NOT commit.

    Called inside the caller's transaction so the mark lands atomically with the
    ratings that caused it. Existing vectors are left alone: they keep serving
    until better ones replace them.
    """
    if n_ratings < MIN_RATINGS_FOR_FOLD_IN:
        return None
    row = db.query(UserEmbedding).filter(UserEmbedding.user_id == user.id).one_or_none()
    if row is None:
        row = UserEmbedding(user_id=user.id, vectors=None, n_ratings=n_ratings)
        db.add(row)
    row.is_stale = True
    row.fit_status = "pending"
    row.fit_error = None
    row.fit_requested_at = _utcnow()
    row.fit_started_at = None
    return row


def _set_status(user_id: int, status: str, *, error: str | None = None,
                started: bool = False) -> None:
    """Record a transition on its own short transaction."""
    try:
        with SessionLocal() as db:
            row = db.query(UserEmbedding).filter(
                UserEmbedding.user_id == user_id).one_or_none()
            if row is None:
                return
            row.fit_status = status
            row.fit_error = error
            if started:
                row.fit_started_at = _utcnow()
            if status == "ready":
                row.is_stale = False
            db.commit()
    except Exception:
        logger.exception("could not record fit status %s for user %s", status, user_id)


# ---------------------------------------------------------------------- the fit

def _short(exc: Exception, limit: int = 300) -> str:
    text = f"{type(exc).__name__}: {exc}"
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _fit_one(user_id: int) -> None:
    """Fit one user's vectors. Owns its own Session; never raises."""
    headroom = memory.headroom_bytes()
    if headroom is not None and headroom < settings.fit_memory_headroom_mb * 1024 * 1024:
        logger.warning("fold-in deferred user=%s %s", user_id, memory.report())
        _set_status(user_id, "deferred",
                    error="The server is low on memory right now; we will retry shortly.")
        return

    started = time.perf_counter()
    rss_before = memory.rss_bytes()
    try:
        # A request-scoped Session is closed by get_db when the response ends,
        # and Session is not thread-safe, so the worker opens its own.
        with SessionLocal() as db:
            user = db.get(User, user_id)
            if user is None:
                return
            _set_status(user_id, "running", started=True)

            from app.services.recommender import get_recommendation_service
            try:
                fitted, detail = get_recommendation_service().fit_and_store_vectors(db, user)
            except Exception as exc:
                db.rollback()          # the transaction is poisoned
                logger.exception("fold-in failed for user %s", user_id)
                _set_status(user_id, "failed", error=_short(exc))
                return

            if not fitted:
                _set_status(user_id, "failed", error=detail)
                return
    except Exception as exc:
        logger.exception("fold-in crashed for user %s", user_id)
        _set_status(user_id, "failed", error=_short(exc))
        return
    finally:
        gc.collect()
        memory.trim()

    logger.info(
        "fold-in user=%s took=%.0fms rss_before=%s rss_after=%s limit=%s",
        user_id, (time.perf_counter() - started) * 1000,
        round(rss_before / 1048576, 1), round(memory.rss_bytes() / 1048576, 1),
        memory.report()["limit_mb"],
    )


# -------------------------------------------------------------------- the queue

def enqueue_fit(user_id: int) -> str:
    """Request a fit. Returns queued | already_pending | inline | full."""
    if settings.fit_inline:
        _fit_one(user_id)
        return "inline"
    with _pending_lock:
        if user_id in _pending:
            # Rating five films in a row should cost one fit, not five.
            return "already_pending"
        _pending.add(user_id)
    try:
        _queue.put_nowait(user_id)
    except queue.Full:
        with _pending_lock:
            _pending.discard(user_id)
        logger.warning("fit queue full; deferring user %s", user_id)
        _set_status(user_id, "deferred",
                    error="The server is busy right now; we will retry shortly.")
        return "full"
    _idle.clear()
    return "queued"


def _loop() -> None:
    while not _shutdown.is_set():
        try:
            user_id = _queue.get(timeout=1.0)
        except queue.Empty:
            if _queue.empty():
                _idle.set()
            continue
        try:
            _fit_one(user_id)
        finally:
            with _pending_lock:
                _pending.discard(user_id)
            _queue.task_done()
            if _queue.empty():
                _idle.set()


def start_worker() -> None:
    global _worker
    if settings.fit_inline or (_worker is not None and _worker.is_alive()):
        return
    _shutdown.clear()
    _worker = threading.Thread(target=_loop, name="fold-in-worker", daemon=True)
    _worker.start()
    logger.info("fold-in worker started")


def stop_worker(timeout: float = 5.0) -> None:
    global _worker
    if _worker is None:
        return
    _shutdown.set()
    _worker.join(timeout=timeout)
    # Anything still in flight dies with the process. Put it back to pending so
    # the startup sweep or the user's own next status poll picks it up, rather
    # than leaving a row stuck on "running" forever.
    with _pending_lock:
        stranded = list(_pending)
        _pending.clear()
    for user_id in stranded:
        _set_status(user_id, "pending")
    _worker = None


def queue_depth() -> int:
    return _queue.qsize()


def is_pending(user_id: int) -> bool:
    with _pending_lock:
        return user_id in _pending


def wait_for_idle(timeout: float = 30.0) -> bool:
    """Block until the queue drains. Tests only."""
    return _idle.wait(timeout=timeout)


def sweep_orphans(limit: int = 5) -> int:
    """Re-queue fits abandoned by a previous process.

    A row marked `running` is owned by a process that no longer exists, because
    only one worker ever runs and it is starting now.
    """
    if settings.fit_inline:
        return 0
    try:
        with SessionLocal() as db:
            orphans = db.query(UserEmbedding).filter(
                UserEmbedding.fit_status == "running").all()
            for row in orphans:
                row.fit_status = "pending"
                row.fit_started_at = None
            db.commit()
            waiting = (db.query(UserEmbedding.user_id)
                       .filter(UserEmbedding.fit_status.in_(("pending", "deferred")))
                       .order_by(UserEmbedding.fit_requested_at)
                       .limit(limit).all())
            user_ids = [u for (u,) in waiting]
    except Exception:
        logger.exception("could not sweep orphaned fold-ins")
        return 0
    for user_id in user_ids:
        enqueue_fit(user_id)
    if user_ids:
        logger.info("re-queued %s pending fold-in(s) after restart", len(user_ids))
    return len(user_ids)


def count_ratings(db: Session, user_id: int) -> int:
    return db.query(Rating).filter(Rating.user_id == user_id).count()
