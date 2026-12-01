import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

JUNK_COMMENTS = {
    "",
    "...",
    "n/a",
    "???",
    "1234",
    "none",
    "ok",
    "no comment",
    "idk",
    "asdf",
    "nice",
    "good",
    "movie",
    "asdfghjkl",
    "test",
    "update: changed my mind after rewatching. ...",
    "update: changed my mind after rewatching. nice",
    "update: changed my mind after rewatching. movie",
    "update: changed my mind after rewatching. asdf",
}


@dataclass
class RatingResult:
    value: int | None
    reason: str | None
    changed: bool
    needs_llm: bool


def normalize_comment(value) -> str:
    if not isinstance(value, str):
        return ""
    return re.sub(r"\s+", " ", value.strip())


def is_junk_comment(value) -> bool:
    normalized = normalize_comment(value).casefold()
    if normalized in JUNK_COMMENTS:
        return True
    if re.fullmatch(r"[\W_]+", normalized):
        return True
    if re.fullmatch(r"\d+", normalized):
        return True
    return False


def is_anonymous_user(value) -> bool:
    return value is None or value == "" or value == "usr_0000"


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _clamp_future(value: datetime, run_started_at: datetime, reason: str | None, changed: bool):
    if value > run_started_at:
        return run_started_at, "date_future", True
    return value, reason, changed


def parse_review_date(value, run_started_at: datetime) -> tuple[datetime | None, str | None, bool]:
    run_started_at = _as_utc(run_started_at)

    if value is None:
        return None, None, False

    if isinstance(value, bool):
        return None, "date_invalid", True

    if isinstance(value, datetime):
        changed = value.tzinfo is not None and value.utcoffset() != timedelta(0)
        parsed = _as_utc(value)
        return _clamp_future(parsed, run_started_at, "date_timezone" if changed else None, changed)

    if isinstance(value, dict):
        inner = value.get("$date")
        if inner is not None and inner is not value:
            return parse_review_date(inner, run_started_at)
        return None, "date_invalid", True

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = float(value)
        if number > 100_000_000_000:
            number = number / 1000.0
        try:
            parsed = datetime.fromtimestamp(number, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None, "date_invalid", True
        return _clamp_future(parsed, run_started_at, "date_epoch", True)

    if not isinstance(value, str):
        return None, "date_invalid", True

    text = value.strip()
    lowered = text.casefold()
    if not text:
        return None, "date_invalid", True

    if lowered == "yesterday":
        day = run_started_at.date() - timedelta(days=1)
        parsed = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
        return _clamp_future(parsed, run_started_at, "date_yesterday", True)

    circa = re.fullmatch(r"circa\s+(\d{4})", lowered)
    if circa:
        parsed = datetime(int(circa.group(1)), 7, 1, tzinfo=timezone.utc)
        return _clamp_future(parsed, run_started_at, "date_circa", True)

    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        try:
            parsed = datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            return None, "date_invalid", True
        return _clamp_future(parsed, run_started_at, "date_parse", True)

    if re.fullmatch(r"\d{2}/\d{2}/\d{4}", text):
        try:
            parsed = datetime.strptime(text, "%d/%m/%Y").replace(tzinfo=timezone.utc)
        except ValueError:
            return None, "date_invalid", True
        return _clamp_future(parsed, run_started_at, "date_parse", True)

    if re.fullmatch(r"\d{4}", text):
        parsed = datetime(int(text), 1, 1, tzinfo=timezone.utc)
        return _clamp_future(parsed, run_started_at, "date_parse", True)

    iso_text = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    try:
        parsed = datetime.fromisoformat(iso_text)
    except ValueError:
        return None, "date_invalid", True
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    else:
        parsed = parsed.astimezone(timezone.utc)
    return _clamp_future(parsed, run_started_at, "date_parse", True)


def coerce_rating(value) -> RatingResult:
    if isinstance(value, bool):
        return RatingResult(None, "rating_invalid", False, True)
    if isinstance(value, int):
        if 1 <= value <= 5:
            return RatingResult(value, None, False, False)
        return RatingResult(None, "rating_out_of_range", False, True)
    if isinstance(value, float) and value.is_integer():
        rating = int(value)
        if 1 <= rating <= 5:
            return RatingResult(rating, "rating_float", True, False)
        return RatingResult(None, "rating_out_of_range", False, True)
    if isinstance(value, str):
        text = value.strip()
        if re.fullmatch(r"[1-5]", text):
            return RatingResult(int(text), "rating_text", True, False)
        try:
            number = float(text)
        except ValueError:
            return RatingResult(None, "rating_invalid", False, True)
        if number.is_integer() and 1 <= int(number) <= 5:
            return RatingResult(int(number), "rating_text", True, False)
        return RatingResult(None, "rating_out_of_range" if number else "rating_missing", False, True)
    if value is None:
        return RatingResult(None, "rating_missing", False, True)
    return RatingResult(None, "rating_invalid", False, True)


def rating_is_valid(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 5


def duplicate_vote_key(review: dict) -> tuple[str, str]:
    return str(review.get("user_id") or ""), str(review.get("movie_id") or "")


def _date_timestamp(value) -> float:
    if isinstance(value, datetime):
        return _as_utc(value).timestamp()
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = float(value)
        if number > 100_000_000_000:
            number = number / 1000.0
        return number
    return float("-inf")


def choose_duplicate_vote(reviews: list[dict]) -> dict:
    return sorted(
        reviews,
        key=lambda review: (
            -_date_timestamp(review.get("date")),
            -len(review.get("comment") or ""),
            -int(rating_is_valid(review.get("rating"))),
            str(review.get("_id")),
        ),
    )[0]
