"""Índices precomputados: similitud por contenido + filtrado colaborativo."""

from __future__ import annotations

import math
import re
import time
from collections import defaultdict

import numpy as np
from scipy import sparse
from sklearn.feature_extraction.text import TfidfVectorizer

USER_RE = re.compile(r"^usr_[0-9]{4}$")
GENRE_REPEATS = 3
PERSON_REPEATS = 2


def _text(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def _list(value) -> list:
    if not isinstance(value, list):
        return []
    return [item.strip() for item in value if isinstance(item, str) and item.strip()]


def _soup(movie: dict, max_plot_chars: int) -> str:
    parts = []
    for genre in _list(movie.get("genres")):
        parts.extend([genre.lower()] * GENRE_REPEATS)
    for director in _list(movie.get("directors"))[:6]:
        parts.extend([director.lower()] * PERSON_REPEATS)
    for actor in _list(movie.get("cast"))[:10]:
        parts.extend([actor.lower()] * PERSON_REPEATS)
    parts.extend(_text(movie.get("title")).lower().split())
    plot = _text(movie.get("fullplot")) or _text(movie.get("plot"))
    parts.append(plot[:max_plot_chars].lower())
    return " ".join(parts)


def _top_from_dense(row: np.ndarray, ids: list, k: int, exclude: int | None = None) -> list:
    row = row.copy()
    if exclude is not None:
        row[exclude] = -np.inf
    available = len(row) - (1 if exclude is not None else 0)
    k = min(k, available)
    if k <= 0:
        return []
    candidates = np.argpartition(-row, k - 1)[:k]
    candidates = candidates[np.argsort(-row[candidates])]
    return [(ids[i], float(row[i])) for i in candidates if row[i] > 0]


def _content_neighbors(movies: dict, ordered_ids: list, settings) -> dict:
    documents = [_soup(movies[movie_id], settings.max_plot_chars) for movie_id in ordered_ids]
    vectorizer = TfidfVectorizer(
        max_features=40000,
        min_df=2,
        sublinear_tf=True,
        stop_words="english",
        token_pattern=r"(?u)\b[a-z0-9]+\b",
    )
    matrix = vectorizer.fit_transform(documents)
    result = {}
    batch_size = 256
    for start in range(0, len(ordered_ids), batch_size):
        stop = min(start + batch_size, len(ordered_ids))
        scores = (matrix[start:stop] @ matrix.T).toarray()
        for offset, row in enumerate(scores):
            index = start + offset
            result[ordered_ids[index]] = _top_from_dense(
                row, ordered_ids, settings.neighbors, exclude=index
            )
    return result


def _collaborative_neighbors(user_ratings: dict, settings) -> dict:
    if not user_ratings:
        return {}
    users = sorted(user_ratings)
    items = sorted({movie_id for ratings in user_ratings.values() for movie_id in ratings})
    user_index = {user: i for i, user in enumerate(users)}
    item_index = {movie_id: i for i, movie_id in enumerate(items)}

    rows, cols, values = [], [], []
    for user in users:
        ratings = user_ratings[user]
        mean = sum(ratings.values()) / len(ratings)
        for movie_id, rating in ratings.items():
            rows.append(item_index[movie_id])
            cols.append(user_index[user])
            values.append(rating - mean)

    ratings = sparse.csr_matrix(
        (np.asarray(values, dtype=np.float32), (rows, cols)),
        shape=(len(items), len(users)),
    )
    norms = np.sqrt(np.asarray(ratings.power(2).sum(axis=1)).ravel())
    normalized = sparse.diags(1.0 / np.maximum(norms, 1e-6)) @ ratings
    counts = ratings.copy()
    counts.data = np.ones(len(counts.data), dtype=np.float32)
    co_counts = counts @ counts.T

    result = {}
    batch_size = 256
    for start in range(0, len(items), batch_size):
        stop = min(start + batch_size, len(items))
        scores = (normalized[start:stop] @ normalized.T).toarray()
        co = co_counts[start:stop].toarray()
        scores *= co / (co + 5.0)
        for offset, row in enumerate(scores):
            index = start + offset
            result[items[index]] = _top_from_dense(row, items, settings.neighbors, exclude=index)
    return result


def _merge_neighbors(content: dict, collaborative: dict, k: int) -> dict:
    merged = {}
    for movie_id in set(content) | set(collaborative):
        scores = defaultdict(float)
        for neighbor, score in content.get(movie_id, []):
            scores[neighbor] += 0.55 * score
        for neighbor, score in collaborative.get(movie_id, []):
            scores[neighbor] += 0.45 * score
        ranked = sorted(
            ((neighbor, score) for neighbor, score in scores.items() if score > 0),
            key=lambda item: (-item[1], item[0]),
        )[:k]
        merged[movie_id] = ranked
    return merged


class Index:
    """Todo lo que se consulta en una petición vive en memoria."""

    def __init__(self, catalog: list, reviews: list, settings):
        started = time.perf_counter()
        self.settings = settings
        self.movies = {}
        for movie in catalog:
            movie_id = str(movie.get("_id"))
            imdb = movie.get("imdb") if isinstance(movie.get("imdb"), dict) else {}
            self.movies[movie_id] = {
                "id": movie_id,
                "title": _text(movie.get("title")) or "Sin título",
                "year": movie.get("year") if isinstance(movie.get("year"), int) else None,
                "genres": _list(movie.get("genres")),
                "poster": _text(movie.get("poster")),
                "imdb": {
                    "rating": imdb.get("rating"),
                    "votes": imdb.get("votes"),
                },
            }

        self.user_ratings = defaultdict(dict)
        self.review_stats = defaultdict(lambda: [0, 0.0])
        valid_reviews = 0
        for review in reviews:
            movie_id = str(review.get("movie_id"))
            user_id = review.get("user_id")
            rating = review.get("rating")
            if movie_id not in self.movies or not isinstance(user_id, str):
                continue
            if not USER_RE.fullmatch(user_id) or type(rating) is not int or not 1 <= rating <= 5:
                continue
            self.user_ratings[user_id][movie_id] = rating
            stats = self.review_stats[movie_id]
            stats[0] += 1
            stats[1] += rating
            valid_reviews += 1

        self.quality = {}
        for movie_id, movie in self.movies.items():
            imdb = movie["imdb"]
            imdb_rating = imdb.get("rating")
            imdb_rating = float(imdb_rating) if isinstance(imdb_rating, (int, float)) and imdb_rating > 0 else 6.0
            votes = imdb.get("votes")
            votes = int(votes) if isinstance(votes, int) and votes > 0 else 0
            count, total = self.review_stats.get(movie_id, (0, 0.0))
            bayes = (total + 20 * (imdb_rating / 2)) / (count + 20)
            self.quality[movie_id] = bayes + math.log1p(votes) / 50

        ordered_ids = sorted(self.movies)
        content = _content_neighbors(self.movies, ordered_ids, settings)
        collaborative = _collaborative_neighbors(self.user_ratings, settings)
        self.neighbors = _merge_neighbors(content, collaborative, settings.neighbors)
        self.similar = {
            movie_id: [neighbor for neighbor, _ in pairs[:12]]
            for movie_id, pairs in self.neighbors.items()
        }

        genre_pools = defaultdict(list)
        for movie_id, movie in self.movies.items():
            for genre in movie["genres"]:
                genre_pools[genre].append((self.quality[movie_id], movie_id))
        self.genre_top = {
            genre: [movie_id for _, movie_id in sorted(pairs, key=lambda item: (-item[0], item[1]))[:120]]
            for genre, pairs in genre_pools.items()
        }
        self.genre_pools = {
            genre: [movie_id for _, movie_id in sorted(pairs, key=lambda item: (-item[0], item[1]))]
            for genre, pairs in genre_pools.items()
        }

        fallback = []
        pools = [list(pairs) for _, pairs in sorted(self.genre_pools.items())]
        seen_fallback = set()
        while len(fallback) < 200 and any(pools):
            for pool in pools:
                while pool:
                    movie_id = pool.pop(0)
                    if movie_id not in seen_fallback:
                        seen_fallback.add(movie_id)
                        fallback.append(movie_id)
                        break
                if len(fallback) >= 200:
                    break
        self.fallback = [(movie_id, 0.0) for movie_id in fallback]

        self.user_recs = {}
        for number in range(1, 2001):
            user_id = f"usr_{number:04d}"
            ratings = self.user_ratings.get(user_id)
            if not ratings:
                self.user_recs[user_id] = list(self.fallback)
                continue
            scores = defaultdict(float)
            liked = sorted(ratings.items(), key=lambda item: (-item[1], item[0]))[:12]
            for movie_id, rating in liked:
                weight = rating - 2.5
                if weight <= 0:
                    continue
                for neighbor, similarity in self.neighbors.get(movie_id, [])[:40]:
                    if neighbor not in ratings:
                        scores[neighbor] += weight * similarity

            affinity = defaultdict(lambda: [0.0, 0.0])
            for movie_id, rating in ratings.items():
                for genre in self.movies[movie_id]["genres"]:
                    affinity[genre][0] += rating - 3
                    affinity[genre][1] += 1
            for genre, (total, count) in affinity.items():
                value = total / (count + 3)
                if value == 0:
                    continue
                for movie_id in self.genre_top.get(genre, [])[:80]:
                    if movie_id not in ratings:
                        scores[movie_id] += 0.5 * value

            for movie_id, _ in self.fallback[:200]:
                scores.setdefault(movie_id, 0.0)
            for movie_id in ratings:
                scores.pop(movie_id, None)
            ranked = sorted(
                scores.items(),
                key=lambda item: (-(item[1] + 0.15 * (self.quality[item[0]] - 6)), item[0]),
            )[: settings.user_recommendations]
            self.user_recs[user_id] = ranked

        self.stats = {
            "movies": len(self.movies),
            "reviews": valid_reviews,
            "users": len(self.user_ratings),
            "neighbors_per_movie": settings.neighbors,
            "build_seconds": round(time.perf_counter() - started, 3),
            "method": "hybrid_content_collaborative",
        }

    def to_snapshot(self) -> dict:
        return {
            "movies": self.movies,
            "neighbors": self.neighbors,
            "user_recs": self.user_recs,
            "fallback": self.fallback,
            "stats": self.stats,
        }

    @classmethod
    def from_snapshot(cls, snapshot: dict) -> "Index":
        if not isinstance(snapshot, dict):
            raise ValueError("el snapshot del índice debe ser un objeto")

        movies = snapshot.get("movies")
        neighbors = snapshot.get("neighbors")
        user_recs = snapshot.get("user_recs")
        fallback = snapshot.get("fallback")
        stats = snapshot.get("stats")
        if not all(isinstance(value, dict) for value in (movies, neighbors, user_recs, stats)):
            raise ValueError("el snapshot del índice no tiene mapas válidos")
        if not isinstance(fallback, list):
            raise ValueError("el snapshot del índice no tiene una lista de fallback válida")
        if not all(isinstance(movie_id, str) and isinstance(movie, dict) for movie_id, movie in movies.items()):
            raise ValueError("el snapshot del índice contiene películas inválidas")

        def restore_pairs(pairs: list) -> list:
            if not isinstance(pairs, (list, tuple)):
                raise ValueError("el snapshot del índice contiene listas de rankings inválidas")
            restored = []
            for pair in pairs:
                if (
                    not isinstance(pair, (list, tuple))
                    or len(pair) != 2
                    or pair[0] not in movies
                    or not isinstance(pair[1], (int, float))
                    or isinstance(pair[1], bool)
                    or not math.isfinite(pair[1])
                ):
                    raise ValueError("el snapshot del índice contiene un ranking inválido")
                restored.append((pair[0], float(pair[1])))
            return restored

        def restore_rankings(rankings: dict, movie_keys: bool) -> dict:
            if not isinstance(rankings, dict):
                raise ValueError("el snapshot del índice contiene rankings inválidos")
            restored = {}
            for movie_id, pairs in rankings.items():
                if not isinstance(movie_id, str) or (movie_keys and movie_id not in movies):
                    raise ValueError("el snapshot del índice contiene una clave de ranking inválida")
                restored[movie_id] = restore_pairs(pairs)
            return restored

        neighbors = restore_rankings(neighbors, movie_keys=True)
        user_recs = restore_rankings(user_recs, movie_keys=False)
        fallback = restore_pairs(fallback)

        index = cls.__new__(cls)
        index.movies = movies
        index.neighbors = neighbors
        index.user_recs = user_recs
        index.fallback = fallback
        index.stats = stats
        return index

    def _public(self, movie_id: str, score: float) -> dict:
        item = dict(self.movies[movie_id])
        item["score"] = round(float(score), 3)
        return item

    def recommend(self, user_id: str, limit: int) -> list:
        pairs = self.user_recs.get(user_id, self.fallback)
        return [self._public(movie_id, score) for movie_id, score in pairs[:limit]]

    def similar_movies(self, movie_id: str, limit: int) -> list | None:
        pairs = self.neighbors.get(movie_id)
        if pairs is None:
            return None
        return [self._public(neighbor, score) for neighbor, score in pairs[:limit]]
