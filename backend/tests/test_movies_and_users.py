"""Catalog search/filtering and the account-scoped endpoints."""


def test_search_by_title(client):
    body = client.get("/movies", params={"search": "Matrix"}).json()
    assert body["total"] >= 1
    assert any("Matrix" in m["title"] for m in body["items"])


def test_pagination_is_consistent(client):
    p1 = client.get("/movies", params={"page": 1, "page_size": 5}).json()
    p2 = client.get("/movies", params={"page": 2, "page_size": 5}).json()
    assert len(p1["items"]) == 5
    assert p1["total"] == p2["total"]
    assert {m["movie_id"] for m in p1["items"]} & {m["movie_id"] for m in p2["items"]} == set()


def test_year_filtering(client):
    body = client.get("/movies", params={"min_year": 2000, "max_year": 2005}).json()
    for m in body["items"]:
        assert 2000 <= m["release_year"] <= 2005


def test_sorting_by_popularity_is_descending(client):
    body = client.get("/movies", params={"sort": "popularity", "page_size": 10}).json()
    counts = [m["dataset_rating_count"] for m in body["items"]]
    assert counts == sorted(counts, reverse=True)


def test_invalid_sort_is_rejected(client):
    assert client.get("/movies", params={"sort": "vibes"}).status_code == 422


def test_genres_endpoint(client):
    genres = client.get("/movies/genres").json()
    assert "Action" in genres and "Sci-Fi" in genres


def test_movie_detail_includes_similar_titles(client, seeded_movie_ids):
    body = client.get(f"/movies/{seeded_movie_ids[0]}").json()
    assert body["movie_id"] == seeded_movie_ids[0]
    assert len(body["similar_movies"]) > 0
    assert body["predicted_rating_status"] in ("ok", "unavailable")


def test_unknown_movie_returns_404(client):
    assert client.get("/movies/99999999").status_code == 404


def test_preferences_round_trip(auth_client):
    r = auth_client.put("/users/me/preferences",
                        json={"preferred_genres": ["Action", "Drama"], "default_model": "neumf"})
    assert r.status_code == 200
    assert auth_client.get("/users/me/preferences").json()["preferred_genres"] == ["Action", "Drama"]


def test_unknown_genre_preference_rejected(auth_client):
    r = auth_client.put("/users/me/preferences",
                        json={"preferred_genres": ["Telenovela"], "default_model": "neumf"})
    assert r.status_code == 422


def test_rating_validation_and_history(auth_client, seeded_movie_ids):
    movie_id = seeded_movie_ids[0]
    assert auth_client.post("/users/me/ratings",
                            json={"movie_id": movie_id, "rating": 7.0}).status_code == 422
    assert auth_client.post("/users/me/ratings",
                            json={"movie_id": movie_id, "rating": 3.3}).status_code == 422
    assert auth_client.post("/users/me/ratings",
                            json={"movie_id": movie_id, "rating": 3.5}).status_code == 201

    ratings = auth_client.get("/users/me/ratings").json()
    assert ratings["count"] == 1
    assert ratings["items"][0]["user_rating"] == 3.5

    # re-rating updates rather than duplicating
    assert auth_client.post("/users/me/ratings",
                            json={"movie_id": movie_id, "rating": 4.5}).status_code == 201
    assert auth_client.get("/users/me/ratings").json()["count"] == 1

    assert auth_client.delete(f"/users/me/ratings/{movie_id}").status_code == 204
    assert auth_client.get("/users/me/ratings").json()["count"] == 0


def test_rating_an_unknown_movie_404s(auth_client):
    assert auth_client.post("/users/me/ratings",
                            json={"movie_id": 99999999, "rating": 4.0}).status_code == 404


def test_status_reports_the_personalisation_method(auth_client, seeded_movie_ids):
    before = auth_client.get("/users/me/status").json()
    assert before["method"] == "popularity fallback"

    for m in seeded_movie_ids[:4]:
        auth_client.post("/users/me/ratings", json={"movie_id": m, "rating": 4.5})

    after = auth_client.get("/users/me/status").json()
    assert after["embedding_fitted"] is True
    assert after["method"] == "fold-in user embedding"


def test_recommendation_history_is_recorded(auth_client):
    auth_client.get("/recommendations/me", params={"limit": 5})
    body = auth_client.get("/users/me/history").json()
    assert body["count"] > 0
    assert body["items"][0]["model_name"] in ("neumf", "mf", "popularity", "hybrid")


def test_account_endpoints_require_authentication(client):
    for path in ["/users/me/preferences", "/users/me/ratings",
                 "/users/me/history", "/users/me/status", "/recommendations/me"]:
        assert client.get(path).status_code == 401


def test_onboarding_is_one_batched_transaction(auth_client, client):
    """24 ratings must not mean ~120 sequential round trips.

    Onboarding used to call a commit-per-rating helper in a loop. Against a
    managed database that scales to zero, that was most of the time the request
    took, and it meant a half-saved onboarding was possible.
    """
    from sqlalchemy import event
    from app.db.session import engine

    statements: list[str] = []

    def count(conn, cursor, statement, params, context, executemany):
        statements.append(statement)

    movie_ids = [m["movie_id"] for m in client.get(
        "/movies", params={"page_size": 24, "sort": "popularity"}).json()["items"]]
    payload = {"preferred_genres": ["Action"],
               "ratings": [{"movie_id": m, "rating": 4.5} for m in movie_ids]}

    event.listen(engine, "before_cursor_execute", count)
    try:
        r = auth_client.post("/users/me/onboarding", json=payload)
    finally:
        event.remove(engine, "before_cursor_execute", count)

    assert r.status_code == 200
    assert r.json()["ratings_recorded"] == len(movie_ids)
    inserts = [s for s in statements if s.lstrip().upper().startswith("INSERT INTO RATINGS")]
    assert len(inserts) <= 2, f"ratings were not batched: {len(inserts)} INSERT statements"

    status = auth_client.get("/users/me/status").json()
    assert status["ratings_submitted"] == len(movie_ids)


def test_titles_read_naturally_not_in_sort_order():
    """MovieLens stores "Shawshank Redemption, The"; a page should not."""
    from app.services.catalog import display_title

    assert display_title("Shawshank Redemption, The (1994)") == "The Shawshank Redemption (1994)"
    assert display_title("Matrix, The (1999)") == "The Matrix (1999)"
    assert display_title("Misérables, Les (1995)") == "Les Misérables (1995)"
    # The apostrophe article attaches directly.
    assert display_title("Auberge espagnole, L' (2002)") == "L'Auberge espagnole (2002)"
    # Alternate-language titles in parentheses follow the same convention.
    assert display_title("Postman, The (Postino, Il) (1994)") == "The Postman (Il Postino) (1994)"
    # Titles that are already natural must be left exactly alone.
    assert display_title("Pulp Fiction (1994)") == "Pulp Fiction (1994)"
    assert display_title("Star Wars: Episode IV - A New Hope (1977)") == \
        "Star Wars: Episode IV - A New Hope (1977)"
    assert display_title("Seven (a.k.a. Se7en) (1995)") == "Seven (a.k.a. Se7en) (1995)"
    assert display_title(None) is None


def test_search_finds_a_film_by_the_title_as_displayed(client):
    """Typing what the page shows must work, even though the column differs."""
    natural = client.get("/movies", params={"search": "The Shawshank Redemption"}).json()
    titles = [m["title"] for m in natural["items"]]
    assert any("Shawshank" in t for t in titles), titles
    # And the displayed title is the natural one.
    assert any(t.startswith("The Shawshank Redemption") for t in titles), titles

    # The bare form still works, and finds the same film.
    bare = client.get("/movies", params={"search": "Shawshank"}).json()
    assert {m["movie_id"] for m in natural["items"]} & {m["movie_id"] for m in bare["items"]}
