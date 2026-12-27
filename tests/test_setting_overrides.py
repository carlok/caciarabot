import dataclasses

import pytest
from caciarabot.config.models import BotConfig
from caciarabot.config.overrides import (
    SETTINGS,
    apply_overrides,
    changed_values,
    decode,
    encode,
    find_setting,
    save_override,
)
from caciarabot.storage import connect, get_setting_overrides, save_setting_override

ENV = BotConfig(llm_reply_probability=0.05)


@pytest.fixture
def db(tmp_path):
    return connect(tmp_path / "t.db")


def test_a_saved_choice_wins_over_env(db):
    save_override(db, ENV, "llm_reply_probability", 0.1, user_id=1)

    effective = apply_overrides(db, ENV)

    assert effective.llm_reply_probability == 0.1
    assert changed_values(ENV, effective) == {"llm_reply_probability": 0.1}


def test_choosing_the_env_value_forgets_the_saved_one(db):
    save_override(db, ENV, "llm_reply_probability", 0.1, user_id=1)
    save_override(db, ENV, "llm_reply_probability", 0.05, user_id=1)

    assert get_setting_overrides(db) == []


def test_editing_env_after_a_tap_gives_control_back_to_env(db):
    save_override(db, ENV, "llm_reply_probability", 0.1, user_id=1)
    edited = dataclasses.replace(ENV, llm_reply_probability=0.02)

    assert apply_overrides(db, edited).llm_reply_probability == 0.02
    assert get_setting_overrides(db) == []


@pytest.mark.parametrize(
    ("field", "token"),
    [
        ("llm_base_url", '"https://elsewhere.example"'),
        ("llm_reply_probability", "1.0"),
        ("llm_secret_probability", "true"),
    ],
)
def test_rows_the_menu_could_not_have_written_are_dropped(db, field, token):
    save_setting_override(db, field, token, encode(getattr(ENV, field)), 1)

    assert apply_overrides(db, ENV) == ENV
    assert get_setting_overrides(db) == []


def test_only_offered_choices_decode():
    choices = find_setting("llm_reply_probability").choices

    assert decode(choices, "0.0") == 0.0
    assert decode(choices, "0.3") is None


def test_every_setting_is_a_config_field_with_choices_of_its_type():
    for setting in SETTINGS:
        kind = type(getattr(BotConfig(), setting.field))
        assert all(type(choice) is kind for choice in setting.choices), setting.field
