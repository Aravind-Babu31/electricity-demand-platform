from datetime import date, datetime, timezone

from demand_platform.storage import RawStore

DAY = date(2026, 12, 23)


def save(store, text, hour):
    return store.save("psp", DAY, text.encode(), ".xls", datetime(2026, 12, 24, hour, tzinfo=timezone.utc))


def test_same_data_twice_makes_one_file(tmp_path):
    store = RawStore(tmp_path)
    assert save(store, "a", hour=1) is not None
    assert save(store, "a", hour=2) is None
    assert len(store.versions("psp", DAY)) == 1


def test_correction_adds_a_file_and_keeps_the_old_one(tmp_path):
    store = RawStore(tmp_path)
    first, second = save(store, "a", hour=1), save(store, "b", hour=2)
    assert [version.path for version in store.versions("psp", DAY)] == [first, second]
    assert first.read_text() == "a"


def test_value_that_changes_back_is_kept_as_history(tmp_path):
    store = RawStore(tmp_path)
    for hour, text in enumerate("aba"):
        save(store, text, hour)
    assert len(store.versions("psp", DAY)) == 3


def test_unfinished_file_is_ignored(tmp_path):
    folder = tmp_path / "psp" / "day=2026-12-23"
    folder.mkdir(parents=True)
    (folder / "20261224T000000000000Z_aaaa.xls.tmp").write_text("half")
    assert RawStore(tmp_path).saved_days("psp") == set()
