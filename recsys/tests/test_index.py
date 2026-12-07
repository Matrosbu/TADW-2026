from types import SimpleNamespace

from index import Index


def settings():
    return SimpleNamespace(
        max_plot_chars=500,
        neighbors=10,
        user_recommendations=10,
    )


def catalog():
    return [
        {
            "_id": "000000000000000000000001",
            "title": "Space Journey",
            "genres": ["Science Fiction", "Adventure"],
            "directors": ["A Director"],
            "cast": ["An Actor"],
            "plot": "A crew explores a distant planet.",
        },
        {
            "_id": "000000000000000000000002",
            "title": "Space Rescue",
            "genres": ["Science Fiction", "Adventure"],
            "directors": ["A Director"],
            "cast": ["Another Actor"],
            "plot": "A crew rescues a station in space.",
        },
        {
            "_id": "000000000000000000000003",
            "title": "Mountain Mystery",
            "genres": ["Mystery", "Drama"],
            "directors": ["Different Director"],
            "cast": ["Different Actor"],
            "plot": "An investigator solves a remote mystery.",
        },
    ]


def test_recommendations_exclude_rated_movies():
    movies = catalog()
    reviews = [
        {"movie_id": movies[0]["_id"], "user_id": "usr_0001", "rating": 5},
        {"movie_id": movies[1]["_id"], "user_id": "usr_0001", "rating": 1},
    ]

    index = Index(movies, reviews, settings())
    recommendations = index.recommend("usr_0001", 10)

    assert recommendations
    assert not {movie["id"] for movie in recommendations} & {
        movies[0]["_id"],
        movies[1]["_id"],
    }


def test_user_without_history_gets_diverse_fallback():
    index = Index(catalog(), [], settings())

    recommendations = index.recommend("usr_2000", 10)

    assert recommendations
    assert len({genre for movie in recommendations for genre in movie["genres"]}) > 1


def test_snapshot_round_trip_preserves_recommendations():
    movies = catalog()
    reviews = [
        {"movie_id": movies[0]["_id"], "user_id": "usr_0001", "rating": 5},
        {"movie_id": movies[1]["_id"], "user_id": "usr_0001", "rating": 1},
    ]
    index = Index(movies, reviews, settings())

    restored = Index.from_snapshot(index.to_snapshot())

    assert restored.recommend("usr_0001", 10) == index.recommend("usr_0001", 10)
    assert restored.similar_movies(movies[0]["_id"], 10) == index.similar_movies(movies[0]["_id"], 10)
