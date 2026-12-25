from datetime import date, datetime, timezone

from demand_platform.storage import RawStore

DAY = date(2026, 12, 23)


def save(store, value, hour):
    return store.save(
        "demand",
        "NYIS",
        DAY,
        payload={"value": value},
        content=[value],
        fetched_at=datetime(2026, 12, 24, hour, tzinfo=timezone.utc),
    )


def test_same_data_twice_makes_one_file(tmp_path):
    store = RawStore(tmp_path)
    assert save(store, 100, hour=1) is not None
    assert save(store, 100, hour=2) is None
    assert len(store.versions("demand", "NYIS", DAY)) == 1


def test_revision_adds_a_file_and_keeps_the_old_one(tmp_path):
    store = RawStore(tmp_path)
    first = save(store, 100, hour=1)
    before = first.read_text(encoding="utf-8")
    second = save(store, 105, hour=2)
    assert store.versions("demand", "NYIS", DAY) == [first, second]
    assert first.read_text(encoding="utf-8") == before


def test_value_that_changes_back_is_kept_as_history(tmp_path):
    store = RawStore(tmp_path)
    for hour, value in enumerate([100, 105, 100]):
        save(store, value, hour)
    assert len(store.versions("demand", "NYIS", DAY)) == 3


def test_unfinished_file_is_ignored(tmp_path):
    store = RawStore(tmp_path)
    folder = tmp_path / "demand" / "region=NYIS" / "day=2026-12-23"
    folder.mkdir(parents=True)
    (folder / "20261224T000000000000Z_aaaaaaaa.tmp").write_text("{half")
    assert store.saved_days("demand", "NYIS") == set()
    assert save(store, 100, hour=1) is not None
