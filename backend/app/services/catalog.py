"""Movie catalog helpers: DB rows + TMDB cache -> API schema objects."""

from __future__ import annotations

import re

from sqlalchemy.orm import Session

from app.models.entities import Movie, MovieMetadataCache
from app.schemas.models import MovieResponse
from app.services.tmdb import tmdb_service

# MovieLens stores titles in sort order, with the leading article moved to the
# end: "Shawshank Redemption, The (1994)". That is deliberate - it makes an
# alphabetical sort ignore articles - but it reads badly on a page, and it
# affects 5,810 of the 27,278 titles in this catalog. Alternate-language titles
# in parentheses follow the same convention: "Postman, The (Postino, Il) (1994)".
#
# The stored value is left untouched; this only changes what is displayed.
ARTICLES = ("The", "A", "An", "Le", "La", "Les", "L'", "Il", "Lo", "Gli", "I",
            "El", "Los", "Las", "Der", "Die", "Das", "Ein", "Eine", "De", "Het",
            "Een", "Os", "As", "Um", "Uma", "Den", "Det")
_ARTICLE_ALT = "|".join(sorted((re.escape(a) for a in ARTICLES), key=len, reverse=True))
# "<main>, <article>" optionally followed by parenthesised groups (alternate
# title, year) which stay where they are.
_SORTED_TITLE = re.compile(
    rf"^(?P<main>.+?),\s+(?P<article>{_ARTICLE_ALT})(?P<tail>(?:\s+\([^()]*\))*)\s*$")
_LEADING_ARTICLE = re.compile(rf"^(?:{_ARTICLE_ALT})\s+", re.IGNORECASE)
_PAREN_GROUP = re.compile(r"\(([^()]*)\)")


def _unsort(text: str) -> str:
    match = _SORTED_TITLE.match(text.strip())
    if not match:
        return text
    article, main = match["article"], match["main"]
    # "L'" and friends attach directly; everything else takes a space.
    joined = f"{article}{main}" if article.endswith("'") else f"{article} {main}"
    return joined + match["tail"]


def display_title(title: str | None) -> str | None:
    """Move a trailing article back to the front, for display only."""
    if not title:
        return title

    def fix_group(match: re.Match) -> str:
        body = match.group(1)
        # Leave the year alone.
        return "(" + (body if re.fullmatch(r"\d{4}", body) else _unsort(body)) + ")"

    return _unsort(_PAREN_GROUP.sub(fix_group, title))


def search_terms(query: str) -> list[str]:
    """Patterns to match a query against the stored, sort-order titles.

    Someone reading "The Matrix" on the page will type "The Matrix", but the
    column holds "Matrix, The", so the raw query alone would find nothing.
    Dropping a leading article gives a pattern that matches either form.
    """
    query = query.strip()
    terms = [query]
    stripped = _LEADING_ARTICLE.sub("", query).strip()
    if stripped and stripped.lower() != query.lower():
        terms.append(stripped)
    return terms


def split_genres(raw: str | None) -> list[str]:
    if not raw or raw == "(no genres listed)":
        return []
    return [g for g in raw.split("|") if g]


def to_movie_response(
    movie: Movie, meta: MovieMetadataCache | None = None,
    user_rating: float | None = None,
) -> MovieResponse:
    poster = meta.poster_url if meta else None
    return MovieResponse(
        movie_id=movie.movie_id,
        title=display_title(movie.title),
        genres=split_genres(movie.genres),
        release_year=movie.release_year,
        dataset_rating_count=movie.train_rating_count or 0,
        dataset_avg_rating=(round(movie.train_avg_rating, 3)
                            if movie.train_avg_rating is not None else None),
        poster_url=poster,
        backdrop_url=meta.backdrop_url if meta else None,
        overview=meta.overview if meta else None,
        tmdb_rating=meta.tmdb_rating if meta else None,
        poster_source="tmdb" if poster else "placeholder",
        user_rating=user_rating,
    )


def build_responses(
    db: Session, movies: list[Movie], user_ratings: dict[int, float] | None = None,
) -> list[MovieResponse]:
    meta = tmdb_service.enrich(db, movies)
    user_ratings = user_ratings or {}
    return [
        to_movie_response(m, meta.get(m.movie_id), user_ratings.get(m.movie_id))
        for m in movies
    ]


def movies_by_ids(db: Session, movie_ids: list[int]) -> dict[int, Movie]:
    if not movie_ids:
        return {}
    rows = db.query(Movie).filter(Movie.movie_id.in_(movie_ids)).all()
    return {m.movie_id: m for m in rows}
