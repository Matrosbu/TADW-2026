import copy
import hashlib
import re
from dataclasses import dataclass
from datetime import datetime

MIN_YEAR = 1888
MAX_YEAR = 2100


@dataclass
class FieldChange:
    field: str
    before: object
    after: object
    reason: str


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def normalize_title(value) -> str:
    if not isinstance(value, str):
        return value
    return re.sub(r"\s+", " ", value.strip())


def _year_from_released(value):
    if isinstance(value, datetime):
        return value.year
    if isinstance(value, dict):
        inner = value.get("$date")
        if isinstance(inner, datetime):
            return inner.year
        if isinstance(inner, str):
            match = re.search(r"(\d{4})", inner)
            if match:
                return int(match.group(1))
    if isinstance(value, str):
        match = re.search(r"(\d{4})", value)
        if match:
            return int(match.group(1))
    return None


def parse_year(value, released=None) -> tuple[int | None, str | None]:
    if value is None:
        from_released = _year_from_released(released)
        if from_released is not None:
            return from_released, "year_from_released"
        return None, None
    if isinstance(value, bool):
        return None, "year_invalid"

    year = None
    reason = None
    if isinstance(value, int):
        year = value
    elif isinstance(value, float) and value.is_integer():
        year = int(value)
        reason = "year_float"
    elif isinstance(value, str):
        match = re.search(r"(-?\d{4})", value)
        if match:
            year = int(match.group(1))
            reason = "year_text"
    else:
        return None, "year_invalid"

    if year is None:
        from_released = _year_from_released(released)
        if from_released is not None:
            return from_released, "year_from_released"
        return None, "year_invalid"

    if year < 0:
        year = abs(year)
        reason = "year_negative"

    if MIN_YEAR <= year <= MAX_YEAR:
        return year, reason
    return None, "year_out_of_range"


def _is_series(movie_type) -> bool:
    return isinstance(movie_type, str) and movie_type.strip().lower() == "series"


def parse_runtime(value, movie_type=None) -> tuple[int | None, str | None]:
    if value is None:
        return None, None
    if isinstance(value, bool):
        return None, "runtime_invalid"

    runtime = None
    reason = None
    if isinstance(value, int):
        runtime = value
    elif isinstance(value, float) and value.is_integer():
        runtime = int(value)
        reason = "runtime_float"
    elif isinstance(value, str):
        text = value.strip().lower()
        if not text:
            return None, "runtime_invalid"
        hours = re.search(r"(\d+)\s*h(?:ours?|rs?)?", text)
        minutes = re.search(r"(\d+)\s*m(?:in(?:ute)?s?)?", text)
        if hours or minutes:
            runtime = (int(hours.group(1)) * 60 if hours else 0) + (int(minutes.group(1)) if minutes else 0)
            reason = "runtime_text"
        else:
            match = re.search(r"(\d+)", text)
            if match:
                runtime = int(match.group(1))
                reason = "runtime_text"
    else:
        return None, "runtime_invalid"

    if runtime is None:
        return None, "runtime_invalid"
    if runtime < 0:
        runtime = abs(runtime)
        reason = "runtime_negative"
    if runtime <= 0:
        return None, "runtime_invalid"
    if runtime > 600 and not _is_series(movie_type):
        return None, "runtime_too_large"
    return runtime, reason


def parse_genres(value) -> tuple[list[str], bool]:
    if isinstance(value, list):
        genres = []
        seen = set()
        for item in value:
            if not isinstance(item, str):
                continue
            genre = item.strip()
            if not genre:
                continue
            key = genre.casefold()
            if key in seen:
                continue
            seen.add(key)
            genres.append(genre)
        return genres, genres != value
    if isinstance(value, str):
        genres = []
        seen = set()
        for item in re.split(r"[,|/;]", value):
            genre = item.strip()
            if not genre:
                continue
            key = genre.casefold()
            if key in seen:
                continue
            seen.add(key)
            genres.append(genre)
        return genres, True
    if value is None:
        return [], True
    return [], True


def _rating_from_number(number: float) -> tuple[float | None, str | None]:
    if number == 0 or number == -1:
        return None, "rating_missing"
    if 1 <= number <= 10:
        return round(number, 1), None
    if 10 < number <= 20:
        return round(number / 2, 1), "rating_scaled_half"
    if 20 < number <= 100:
        return round(number / 10, 1), "rating_scaled_tenth"
    return None, "rating_invalid"


def parse_imdb_rating(value) -> tuple[float | None, str | None]:
    if value is None:
        return None, None
    if isinstance(value, bool):
        return None, "rating_invalid"
    if _is_number(value):
        rating, reason = _rating_from_number(float(value))
        if rating is not None and not 1 <= rating <= 10:
            return None, "rating_invalid"
        return rating, reason
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None, "rating_missing"
        try:
            number = float(text)
        except ValueError:
            return None, "rating_invalid"
        rating, reason = _rating_from_number(number)
        if rating is not None and not 1 <= rating <= 10:
            return None, "rating_invalid"
        return rating, reason or "rating_text"
    return None, "rating_invalid"


def parse_imdb_votes(value) -> tuple[int | None, str | None]:
    if value is None:
        return None, None
    if isinstance(value, bool):
        return None, "votes_invalid"
    if isinstance(value, int):
        return (value, None) if value >= 0 else (None, "votes_invalid")
    if isinstance(value, float) and value.is_integer():
        number = int(value)
        return (number, "votes_float") if number >= 0 else (None, "votes_invalid")
    if isinstance(value, str):
        text = value.strip().replace(",", "").replace(" ", "")
        if not text:
            return None, "votes_missing"
        try:
            number = int(float(text))
        except ValueError:
            return None, "votes_invalid"
        return (number, "votes_text") if number >= 0 else (None, "votes_invalid")
    return None, "votes_invalid"


def normalize_movie(document: dict) -> tuple[dict, list[FieldChange]]:
    updates: dict = {}
    changes: list[FieldChange] = []

    title = document.get("title")
    if isinstance(title, str):
        normalized = normalize_title(title)
        if normalized != title:
            updates["title"] = normalized
            changes.append(FieldChange("title", title, normalized, "title_whitespace"))

    year = document.get("year")
    normalized_year, reason = parse_year(year, document.get("released"))
    if normalized_year != year:
        updates["year"] = normalized_year
        changes.append(FieldChange("year", year, normalized_year, reason or "year_normalized"))

    runtime = document.get("runtime")
    if runtime is not None:
        normalized_runtime, reason = parse_runtime(runtime, document.get("type"))
        if normalized_runtime != runtime:
            updates["runtime"] = normalized_runtime
            changes.append(FieldChange("runtime", runtime, normalized_runtime, reason or "runtime_normalized"))

    if "genres" in document:
        normalized_genres, genres_changed = parse_genres(document.get("genres"))
        if genres_changed:
            updates["genres"] = normalized_genres
            changes.append(FieldChange("genres", document.get("genres"), normalized_genres, "genres_normalized"))
    else:
        updates["genres"] = []
        changes.append(FieldChange("genres", None, [], "genres_missing"))

    imdb = document.get("imdb")
    if isinstance(imdb, dict):
        rating = imdb.get("rating")
        if rating is not None:
            normalized_rating, reason = parse_imdb_rating(rating)
            if normalized_rating != rating:
                updates["imdb.rating"] = normalized_rating
                changes.append(FieldChange("imdb.rating", rating, normalized_rating, reason or "rating_normalized"))

        votes = imdb.get("votes")
        if votes is not None:
            normalized_votes, reason = parse_imdb_votes(votes)
            if normalized_votes != votes:
                updates["imdb.votes"] = normalized_votes
                changes.append(FieldChange("imdb.votes", votes, normalized_votes, reason or "votes_normalized"))

    return updates, changes


def movie_key(document: dict) -> str:
    imdb = document.get("imdb")
    imdb_id = imdb.get("id") if isinstance(imdb, dict) else None
    if imdb_id is not None and str(imdb_id).strip():
        return "imdb:" + str(imdb_id).strip()

    title = normalize_title(document.get("title"))
    title = title.casefold() if isinstance(title, str) else ""
    year, _ = parse_year(document.get("year"), document.get("released"))
    plot = document.get("plot")
    if not isinstance(plot, str) or not plot.strip():
        plot = document.get("fullplot")
    plot = plot.strip().casefold() if isinstance(plot, str) else ""
    digest = hashlib.sha1(plot.encode("utf-8")).hexdigest()[:16]
    return f"fallback:{title}:{year or ''}:{digest}"


def _missing(value) -> bool:
    return value is None or value == "" or value == [] or value == {}


def _valid_rating(document: dict):
    imdb = document.get("imdb")
    if not isinstance(imdb, dict):
        return None
    rating, reason = parse_imdb_rating(imdb.get("rating"))
    return rating, reason


def _valid_votes(document: dict):
    imdb = document.get("imdb")
    if not isinstance(imdb, dict):
        return None
    return parse_imdb_votes(imdb.get("votes"))


def movie_quality(document: dict) -> int:
    score = 0
    title = document.get("title")
    if not isinstance(title, str) or normalize_title(title) != title or not title.strip():
        score += 1
    if parse_year(document.get("year"), document.get("released"))[0] is None:
        score += 1
    if parse_runtime(document.get("runtime"), document.get("type"))[0] is None:
        score += 1
    if not isinstance(document.get("genres"), list):
        score += 1
    rating, rating_reason = _valid_rating(document)
    if rating is None or rating_reason is not None:
        score += 1
    votes, votes_reason = _valid_votes(document)
    if votes is None or votes_reason is not None:
        score += 1
    return score


def completeness_score(document: dict) -> int:
    fields = [
        "plot",
        "fullplot",
        "poster",
        "cast",
        "directors",
        "writers",
        "genres",
        "runtime",
        "released",
        "type",
        "rated",
    ]
    score = sum(1 for field in fields if not _missing(document.get(field)))
    imdb = document.get("imdb")
    if isinstance(imdb, dict):
        score += sum(1 for field in ("rating", "votes") if not _missing(imdb.get(field)))
    return score


def choose_canonical(documents: list[dict], review_counts: dict) -> dict:
    return sorted(
        documents,
        key=lambda document: (
            movie_quality(document),
            -review_counts.get(document["_id"], 0),
            -completeness_score(document),
            str(document["_id"]),
        ),
    )[0]


def _first_candidate(documents: list[dict], getter, validator=None):
    if validator is None:
        for document in documents:
            value = getter(document)
            if not _missing(value):
                return value, document
        return None, None

    for document in documents:
        value = getter(document)
        normalized, reason = validator(value)
        if normalized is not None and reason is None:
            return value, document
    for document in documents:
        value = getter(document)
        normalized, reason = validator(value)
        if normalized is not None:
            return value, document
    return None, None


def _longest_string(documents: list[dict], field: str):
    values = [document.get(field) for document in documents if isinstance(document.get(field), str)]
    if not values:
        return None
    return max(values, key=len)


def _longest_list(documents: list[dict], field: str):
    values = [document.get(field) for document in documents if isinstance(document.get(field), list) and document.get(field)]
    if not values:
        return None
    return max(values, key=len)


def merge_movie_documents(documents: list[dict], canonical: dict) -> tuple[dict, list[str]]:
    merged = copy.deepcopy(canonical)
    fields_merged = []

    candidates = [canonical] + [document for document in documents if document["_id"] != canonical["_id"]]

    title, _ = _first_candidate(candidates, lambda document: normalize_title(document.get("title")))
    if title is not None and title != merged.get("title"):
        merged["title"] = title
        fields_merged.append("title")

    year, _ = _first_candidate(candidates, lambda document: document.get("year"), lambda value: parse_year(value))
    if year is not None and year != merged.get("year"):
        merged["year"] = year
        fields_merged.append("year")

    runtime, _ = _first_candidate(
        candidates,
        lambda document: document.get("runtime"),
        lambda value: parse_runtime(value, canonical.get("type")),
    )
    if runtime is not None and runtime != merged.get("runtime"):
        merged["runtime"] = runtime
        fields_merged.append("runtime")

    genres = next(
        (
            document.get("genres")
            for document in candidates
            if isinstance(document.get("genres"), list) and document.get("genres")
        ),
        None,
    )
    if genres is None:
        for document in candidates:
            parsed_genres, _ = parse_genres(document.get("genres"))
            if parsed_genres:
                genres = parsed_genres
                break
    if genres is not None and genres != merged.get("genres"):
        merged["genres"] = genres
        fields_merged.append("genres")

    rating, _ = _first_candidate(
        candidates,
        lambda document: (document.get("imdb") or {}).get("rating") if isinstance(document.get("imdb"), dict) else None,
        lambda value: parse_imdb_rating(value),
    )
    votes, _ = _first_candidate(
        candidates,
        lambda document: (document.get("imdb") or {}).get("votes") if isinstance(document.get("imdb"), dict) else None,
        lambda value: parse_imdb_votes(value),
    )

    imdb = copy.deepcopy(merged.get("imdb") if isinstance(merged.get("imdb"), dict) else {})
    if rating is not None and rating != imdb.get("rating"):
        imdb["rating"] = rating
        fields_merged.append("imdb.rating")
    if votes is not None and votes != imdb.get("votes"):
        imdb["votes"] = votes
        fields_merged.append("imdb.votes")
    if not _missing(imdb):
        merged["imdb"] = imdb

    for field in ("plot", "fullplot"):
        value = _longest_string(candidates, field)
        if value is not None and value != merged.get(field):
            merged[field] = value
            fields_merged.append(field)

    for field in ("poster", "type", "rated"):
        value, _ = _first_candidate(candidates, lambda document, field=field: document.get(field))
        if value is not None and value != merged.get(field):
            merged[field] = value
            fields_merged.append(field)

    for field in ("cast", "directors", "writers", "countries", "languages"):
        value = _longest_list(candidates, field)
        if value is not None and value != merged.get(field):
            merged[field] = value
            fields_merged.append(field)

    for field in ("released", "awards", "tomatoes", "lastupdated"):
        value, _ = _first_candidate(candidates, lambda document, field=field: document.get(field))
        if value is not None and _missing(merged.get(field)):
            merged[field] = value
            fields_merged.append(field)

    counts = [
        document.get("num_mflix_comments")
        for document in candidates
        if isinstance(document.get("num_mflix_comments"), int)
    ]
    if counts and max(counts) != merged.get("num_mflix_comments"):
        merged["num_mflix_comments"] = max(counts)
        fields_merged.append("num_mflix_comments")

    return merged, sorted(set(fields_merged))
