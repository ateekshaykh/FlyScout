import pytest

from preferences import Preferences, PreferenceStore


def test_is_empty():
    assert Preferences().is_empty()
    assert not Preferences(max_stops=1).is_empty()
    assert not Preferences(avoided_airlines=["UA"]).is_empty()
    assert not Preferences(notes="aisle seat").is_empty()


class FakeStore(PreferenceStore):
    """PreferenceStore with the two DB touchpoints stubbed out, so merge()'s
    own logic is what's under test."""

    def __init__(self, current: Preferences):
        super().__init__()
        self.current = current
        self.written: dict | None = None

    async def get(self, user_id):
        return self.current

    async def set_fields(self, user_id, **fields):
        self.written = fields
        return Preferences(**fields)


async def test_merge_only_overrides_fields_passed():
    store = FakeStore(Preferences(max_stops=1, preferred_cabin="business", preferred_airlines=["LH"], notes="vegetarian"))
    result = await store.merge("u", max_price=50000)
    assert result.max_price == 50000
    assert (result.max_stops, result.preferred_cabin, result.preferred_airlines, result.notes) == (
        1,
        "business",
        ["LH"],
        "vegetarian",
    )


async def test_merge_writes_all_columns():
    store = FakeStore(Preferences())
    await store.merge("u", max_stops=2)
    assert set(store.written) == {"max_stops", "preferred_cabin", "preferred_airlines", "avoided_airlines", "max_price", "notes"}


async def test_merge_cannot_clear_a_field():
    # None means "not mentioned", so the saved value survives - clearing is the settings dialog's job.
    store = FakeStore(Preferences(max_stops=1))
    result = await store.merge("u", max_stops=None)
    assert result.max_stops == 1


async def test_set_fields_rejects_unknown_column():
    store = PreferenceStore()
    store._pool = object()  # passes the connect() assert; validation fails before any query
    with pytest.raises(ValueError, match="Unknown preference"):
        await store.set_fields("u", bogus=1)
