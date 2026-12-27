from caciarabot.storage import (
    connect,
    delete_all_setting_overrides,
    delete_setting_override,
    get_chat_activity,
    get_setting_overrides,
    save_setting_override,
    set_chat_activity,
)


def test_saving_a_setting_twice_keeps_one_row(tmp_path):
    db = connect(tmp_path / "t.db")
    save_setting_override(db, "digest_enabled", "true", "false", 1)
    save_setting_override(db, "digest_enabled", "false", "true", 2)

    rows = [tuple(row) for row in get_setting_overrides(db)]

    assert rows == [("digest_enabled", "false", "true")]


def test_settings_can_be_deleted_one_by_one_or_all_at_once(tmp_path):
    db = connect(tmp_path / "t.db")
    for key in ("a", "b", "c"):
        save_setting_override(db, key, "1", "0", 1)

    delete_setting_override(db, "a")
    assert sorted(row["key"] for row in get_setting_overrides(db)) == ["b", "c"]

    delete_all_setting_overrides(db)
    assert get_setting_overrides(db) == []


def test_activity_can_be_set_for_a_chat_never_seen_before(tmp_path):
    db = connect(tmp_path / "t.db")

    set_chat_activity(db, -100, 0.25)

    assert get_chat_activity(db, -100) == 0.25
