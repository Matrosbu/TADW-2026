import asyncio
from types import SimpleNamespace

from cache import cache_key, load_index, save_index
from index import Index
from main import _build_index


def settings(cache_path):
    return SimpleNamespace(
        cache_path=str(cache_path),
        version=1,
        neighbors=10,
        user_recommendations=10,
        max_plot_chars=500,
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
    ]


class FakeStorage:
    def __init__(self, revision):
        self.revision = revision
        self.catalog_loads = 0
        self.review_loads = 0
        self.recsys_state = {}

    async def state(self):
        return {"cleaning": {"status": "done", "run_id": "clean-run-1"}}

    async def interaction_revision(self):
        return self.revision

    async def set_recsys(self, **fields):
        self.recsys_state = fields

    async def load_catalog(self):
        self.catalog_loads += 1
        return catalog()

    async def load_reviews(self):
        self.review_loads += 1
        return []


def make_app(cache_path, storage):
    return SimpleNamespace(
        state=SimpleNamespace(
            settings=settings(cache_path),
            storage=storage,
            index=None,
            indexed_run_id=None,
        )
    )


def test_snapshot_load_skips_full_index_build(tmp_path):
    path = tmp_path / "index.json.gz"
    config = settings(path)
    index = Index(catalog(), [], config)
    key = cache_key(config, "clean-run-1", "revision-1")
    save_index(str(path), key, index)
    storage = FakeStorage("revision-1")
    app = make_app(path, storage)

    assert asyncio.run(_build_index(app))

    assert storage.catalog_loads == 0
    assert storage.review_loads == 0
    assert app.state.index.recommend("usr_0001", 10) == index.recommend("usr_0001", 10)
    assert storage.recsys_state["status"] == "ready"
    assert storage.recsys_state["stats"]["cache_hit"] is True


def test_changed_interactions_rebuild_and_replace_snapshot(tmp_path):
    path = tmp_path / "index.json.gz"
    config = settings(path)
    original = Index(catalog(), [], config)
    save_index(
        str(path),
        cache_key(config, "clean-run-1", "revision-1"),
        original,
    )
    storage = FakeStorage("revision-2")
    app = make_app(path, storage)

    assert asyncio.run(_build_index(app))

    assert storage.catalog_loads == 1
    assert storage.review_loads == 1
    assert storage.recsys_state["stats"]["cache_hit"] is False
    assert load_index(
        str(path),
        cache_key(config, "clean-run-1", "revision-2"),
    ) is not None


def test_corrupt_snapshot_is_treated_as_cache_miss(tmp_path):
    path = tmp_path / "index.json.gz"
    path.write_bytes(b"not a gzip file")

    assert load_index(str(path), {"run_id": "clean-run-1"}) is None
