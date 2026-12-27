import dataclasses
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import Chat, InaccessibleMessage
from caciarabot.config.overrides import SETTINGS
from caciarabot.localization import load_locales
from caciarabot.storage import get_chat_activity, get_setting_overrides
from caciarabot.telegram import settings_menu
from caciarabot.telegram.settings_menu import SettingsData

_ROOT = Path(__file__).resolve().parents[1]
_GROUP = -100
_OWNER = 1
_ADMIN = 7


@pytest.fixture
def runtime(make_runtime):
    built = make_runtime(
        bot_config={"emoji_reaction_probability": 0.2}, admin_chat_ids=frozenset({_GROUP})
    )
    built.locales = load_locales(_ROOT / "locales", "it")
    built.owner_id = _OWNER
    return built


def _bot(status="administrator"):
    return SimpleNamespace(get_chat_member=AsyncMock(return_value=SimpleNamespace(status=status)))


def _callback(user_id=_ADMIN, chat_id=_GROUP, chat_type="supergroup"):
    message = SimpleNamespace(
        chat=SimpleNamespace(id=chat_id, type=chat_type), edit_reply_markup=AsyncMock()
    )
    return SimpleNamespace(message=message, from_user=SimpleNamespace(id=user_id), answer=AsyncMock())


async def _tap(runtime, action, field="", value="", callback=None, bot=None):
    callback = callback or _callback()
    data = SettingsData(action=action, field=field, value=value)
    await settings_menu.on_settings_tap(callback, data, runtime, bot or _bot())
    return callback


def _buttons(keyboard):
    return [button for row in keyboard.inline_keyboard for button in row]


def _shown(callback):
    return _buttons(callback.message.edit_reply_markup.await_args.kwargs["reply_markup"])


def _fields(keyboard):
    return {SettingsData.unpack(button.callback_data).field for button in _buttons(keyboard)}


def _was_refused(callback):
    return callback.answer.await_args.kwargs == {"show_alert": True}


async def test_an_admin_of_a_listed_chat_changes_a_setting(runtime):
    callback = await _tap(runtime, "set", "emoji_reaction_probability", "0.5")

    assert runtime.bot_config.emoji_reaction_probability == 0.5
    assert any("50% *" in button.text for button in _shown(callback))
    callback.answer.assert_awaited_once_with()


@pytest.mark.parametrize(
    ("chat_id", "status"), [(_GROUP, "member"), (-999, "creator")], ids=["member", "unlisted-chat"]
)
async def test_others_get_a_popup_and_change_nothing(runtime, chat_id, status):
    callback = await _tap(
        runtime,
        "set",
        "emoji_reaction_probability",
        "0.5",
        callback=_callback(chat_id=chat_id),
        bot=_bot(status),
    )

    assert _was_refused(callback)
    assert get_setting_overrides(runtime.db) == []
    callback.message.edit_reply_markup.assert_not_awaited()


async def test_the_owner_can_change_settings_in_any_chat(runtime):
    callback = _callback(_OWNER, chat_id=-999)

    await _tap(runtime, "set", "passive_reactions", "true", callback=callback, bot=_bot("member"))

    assert runtime.bot_config.passive_reactions is True


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("llm_base_url", '"https://elsewhere.example"'),
        ("llm_dry_run", "false"),
        ("llm_reply_probability", "1.0"),
        ("llm_secret_probability", "true"),
    ],
)
async def test_forged_button_data_is_rejected(runtime, field, value):
    before = runtime.bot_config

    callback = await _tap(runtime, "set", field, value)

    assert _was_refused(callback)
    assert runtime.bot_config == before
    assert get_setting_overrides(runtime.db) == []


async def test_llm_settings_are_hidden_and_refused_while_the_llm_is_off(runtime):
    runtime.env_config = dataclasses.replace(runtime.bot_config, llm_enabled=False)
    runtime.bot_config = runtime.env_config

    keyboard = settings_menu.main_keyboard(runtime, _GROUP, "supergroup", "it")
    callback = await _tap(runtime, "set", "llm_reply_probability", "0.2")

    assert not _fields(keyboard) & {setting.field for setting in SETTINGS if setting.needs_llm}
    assert _was_refused(callback)
    assert get_setting_overrides(runtime.db) == []


async def test_opening_a_setting_offers_its_choices_and_a_way_back(runtime):
    callback = await _tap(runtime, "open", "emoji_reaction_probability")

    assert [button.text for button in _shown(callback)][:-1] == ["0%", "10%", "• 20%", "35%", "50%"]
    assert SettingsData.unpack(_shown(callback)[-1].callback_data).action == "back"


@pytest.mark.parametrize(
    ("field", "labels"),
    [
        ("llm_secret_cooldown_seconds", ["10 min", "1 h", "6 h", "24 h"]),
        ("activity", ["no", "¼", "½", "normale"]),
    ],
)
async def test_choices_read_like_words_not_numbers(runtime, field, labels):
    callback = await _tap(runtime, "open", field)

    assert [button.text.removeprefix("• ") for button in _shown(callback)][:-1] == labels


async def test_word_reaction_rate_is_set_for_this_chat_only(runtime):
    await _tap(runtime, "set", "activity", "0.25")

    assert get_chat_activity(runtime.db, _GROUP) == 0.25
    assert get_chat_activity(runtime.db, -999) == 1.0
    assert get_setting_overrides(runtime.db) == []


async def test_a_private_chat_has_no_word_reaction_rate(runtime):
    keyboard = settings_menu.main_keyboard(runtime, _OWNER, "private", "it")
    callback = _callback(_OWNER, chat_id=_OWNER, chat_type="private")

    await _tap(runtime, "set", "activity", "0.0", callback=callback)

    assert "activity" not in _fields(keyboard)
    assert _was_refused(callback)


async def test_reset_returns_to_env_and_leaves_the_chat_rate_alone(runtime):
    await _tap(runtime, "set", "emoji_reaction_probability", "0.5")
    await _tap(runtime, "set", "activity", "0.5")

    await _tap(runtime, "reset")

    assert runtime.bot_config == runtime.env_config
    assert get_setting_overrides(runtime.db) == []
    assert get_chat_activity(runtime.db, _GROUP) == 0.5


async def test_a_menu_telegram_no_longer_exposes_asks_to_reopen(runtime):
    callback = _callback()
    callback.message = InaccessibleMessage(
        chat=Chat(id=_GROUP, type="supergroup"), message_id=1, date=0
    )

    await _tap(runtime, "set", "emoji_reaction_probability", "0.5", callback=callback)

    assert _was_refused(callback)
    assert get_setting_overrides(runtime.db) == []


async def test_redrawing_an_unchanged_menu_is_not_an_error(runtime):
    callback = _callback()
    callback.message.edit_reply_markup.side_effect = TelegramBadRequest(
        method=None, message="Bad Request: message is not modified"
    )

    await _tap(runtime, "back", callback=callback)

    callback.answer.assert_awaited_once_with()


def _command(user_id=_ADMIN, sender_chat_id=None):
    sender_chat = None if sender_chat_id is None else SimpleNamespace(id=sender_chat_id)
    return SimpleNamespace(
        chat=SimpleNamespace(id=_GROUP, type="supergroup"),
        from_user=SimpleNamespace(id=user_id),
        sender_chat=sender_chat,
        answer=AsyncMock(),
    )


@pytest.mark.parametrize(("status", "opens"), [("administrator", True), ("member", False)])
async def test_only_an_admin_opens_the_menu(runtime, status, opens):
    message = _command()

    await settings_menu.cmd_settings(message, runtime, _bot(status))

    assert ("reply_markup" in message.answer.await_args.kwargs) is opens


async def test_an_anonymous_admin_can_open_the_menu(runtime):
    message = _command(user_id=1087968824, sender_chat_id=_GROUP)

    await settings_menu.cmd_settings(message, runtime, _bot("left"))

    assert "reply_markup" in message.answer.await_args.kwargs


@pytest.mark.parametrize("locale", ["it", "en"])
def test_every_locale_names_every_setting(locale):
    entries = json.loads((_ROOT / "locales" / f"{locale}.json").read_text(encoding="utf-8"))

    for field in [setting.field for setting in SETTINGS] + ["activity"]:
        assert f"settings.name.{field}" in entries


def test_the_locales_have_the_same_keys():
    keys = [
        set(json.loads((_ROOT / "locales" / f"{locale}.json").read_text(encoding="utf-8")))
        for locale in ("it", "en")
    ]

    assert keys[0] == keys[1]
