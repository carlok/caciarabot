"""The /settings menu: an inline keyboard over the settings admins may change.

Button data arrives from the client, so every tap is authorised again and
checked against the allow-list in config/overrides.py before anything changes.
"""

from __future__ import annotations

from aiogram import Bot, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.filters.callback_data import CallbackData
from aiogram.types import (
    CallbackQuery,
    InaccessibleMessage,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from caciarabot.config.overrides import (
    SETTINGS,
    apply_overrides,
    changed_values,
    decode,
    encode,
    find_setting,
    save_override,
)
from caciarabot.logging_utils import log_event
from caciarabot.runtime import Runtime
from caciarabot.storage import (
    delete_all_setting_overrides,
    get_chat_activity,
    get_chat_locale,
    set_chat_activity,
)
from caciarabot.telegram.permissions import can_change_settings

router = Router(name="caciarabot-settings")

# Not a BotConfig field: the per-chat multiplier on every word rule's
# probability, stored in chat_settings.
ACTIVITY = "activity"
ACTIVITY_CHOICES = (0.0, 0.25, 0.5, 1.0)
_GROUP_TYPES = ("group", "supergroup")


class SettingsData(CallbackData, prefix="cfg"):
    action: str  # open, set, back or reset
    field: str = ""
    value: str = ""


def _label(runtime: Runtime, locale: str, field: str, value: bool | int | float) -> str:
    if isinstance(value, bool):
        return runtime.locales.text(locale, "settings.on" if value else "settings.off")
    if field == "llm_secret_cooldown_seconds":
        if value % 3600 == 0:
            return f"{value // 3600} h"
        return f"{value // 60} min" if value % 60 == 0 else f"{value} s"
    if field == ACTIVITY:
        if value in (0.0, 1.0):
            return runtime.locales.text(locale, "settings.normal" if value else "settings.off")
        return {0.25: "¼", 0.5: "½"}.get(value, f"{value:g}×")
    return f"{value * 100:g}%"


def _named(runtime: Runtime, locale: str, field: str, value: bool | int | float) -> str:
    name = runtime.locales.text(locale, f"settings.name.{field}")
    return f"{name}: {_label(runtime, locale, field, value)}"


def _button(text: str, action: str, field: str = "", value: str = "") -> InlineKeyboardButton:
    data = SettingsData(action=action, field=field, value=value).pack()
    return InlineKeyboardButton(text=text, callback_data=data)


def main_keyboard(
    runtime: Runtime, chat_id: int, chat_type: str, locale: str
) -> InlineKeyboardMarkup:
    changed = changed_values(runtime.env_config, runtime.bot_config)
    rows = []
    for setting in SETTINGS:
        if setting.needs_llm and not runtime.bot_config.llm_enabled:
            continue
        value = getattr(runtime.bot_config, setting.field)
        text = _named(runtime, locale, setting.field, value)
        if setting.field in changed:
            text += " *"
        if setting.is_switch:
            # The value to set, not "toggle": an old menu cannot flip it back.
            rows.append([_button(text, "set", setting.field, encode(not value))])
        else:
            rows.append([_button(text, "open", setting.field)])
    if chat_type in _GROUP_TYPES:
        activity = get_chat_activity(runtime.db, chat_id)
        rows.append([_button(_named(runtime, locale, ACTIVITY, activity), "open", ACTIVITY)])
    rows.append([_button(runtime.locales.text(locale, "settings.reset"), "reset")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _choices_keyboard(
    runtime: Runtime, chat_id: int, field: str, choices: tuple, locale: str
) -> InlineKeyboardMarkup:
    if field == ACTIVITY:
        current = get_chat_activity(runtime.db, chat_id)
    else:
        current = getattr(runtime.bot_config, field)
    row = []
    for choice in choices:
        mark = "• " if choice == current else ""
        text = mark + _label(runtime, locale, field, choice)
        row.append(_button(text, "set", field, encode(choice)))
    back = _button(runtime.locales.text(locale, "settings.back"), "back")
    return InlineKeyboardMarkup(inline_keyboard=[row, [back]])


def _choices_for(runtime: Runtime, chat_type: str, field: str) -> tuple | None:
    if field == ACTIVITY:
        return ACTIVITY_CHOICES if chat_type in _GROUP_TYPES else None
    setting = find_setting(field)
    if setting is None or (setting.needs_llm and not runtime.bot_config.llm_enabled):
        return None
    return setting.choices


def _reset(runtime: Runtime, chat_id: int) -> None:
    before = changed_values(runtime.env_config, runtime.bot_config)
    delete_all_setting_overrides(runtime.db)
    runtime.bot_config = apply_overrides(runtime.db, runtime.env_config)
    for field, old in before.items():
        new = getattr(runtime.bot_config, field)
        log_event("setting_changed", field=field, old=old, new=new, chat_id=chat_id)


def _change(runtime: Runtime, chat_id: int, user_id: int, field: str, value: object) -> None:
    if field == ACTIVITY:
        old = get_chat_activity(runtime.db, chat_id)
        set_chat_activity(runtime.db, chat_id, value)
    else:
        old = getattr(runtime.bot_config, field)
        save_override(runtime.db, runtime.env_config, field, value, user_id)
        runtime.bot_config = apply_overrides(runtime.db, runtime.env_config)
    if value != old:
        log_event("setting_changed", field=field, old=old, new=value, chat_id=chat_id)


def _apply_tap(
    runtime: Runtime,
    chat_id: int,
    chat_type: str,
    user_id: int,
    data: SettingsData,
    locale: str,
) -> InlineKeyboardMarkup | None:
    """Carry out one button press. Returns the keyboard to show next, or None
    if the data asks for something this menu does not offer."""
    if data.action == "reset":
        _reset(runtime, chat_id)
    elif data.action != "back":
        choices = _choices_for(runtime, chat_type, data.field)
        if choices is None:
            return None
        if data.action == "open":
            return _choices_keyboard(runtime, chat_id, data.field, choices, locale)
        value = decode(choices, data.value)
        if data.action != "set" or value is None:
            return None
        _change(runtime, chat_id, user_id, data.field, value)
    return main_keyboard(runtime, chat_id, chat_type, locale)


def _locale(runtime: Runtime, chat_id: int) -> str:
    return get_chat_locale(runtime.db, chat_id, runtime.bot_config.default_locale)


async def _allowed(runtime: Runtime, bot: Bot, chat_id: int, user_id: int) -> bool:
    return await can_change_settings(
        bot.get_chat_member, chat_id, user_id, runtime.owner_id, runtime.admin_chat_ids
    )


async def _expired(callback: CallbackQuery, runtime: Runtime) -> None:
    text = runtime.locales.text(runtime.bot_config.default_locale, "settings.expired")
    await callback.answer(text, show_alert=True)


@router.message(Command("settings"))
async def cmd_settings(message: Message, runtime: Runtime, bot: Bot) -> None:
    chat_id = message.chat.id
    locale = _locale(runtime, chat_id)
    # An anonymous admin posts as the group itself, so from_user says nothing.
    # Opening the menu is harmless: each tap carries the real user and is checked.
    anonymous_admin = (
        chat_id in runtime.admin_chat_ids
        and message.sender_chat is not None
        and message.sender_chat.id == chat_id
    )
    if not anonymous_admin and (
        message.from_user is None
        or not await _allowed(runtime, bot, chat_id, message.from_user.id)
    ):
        await message.answer(runtime.locales.text(locale, "permission.denied"))
        return
    await message.answer(
        runtime.locales.text(locale, "settings.title"),
        reply_markup=main_keyboard(runtime, chat_id, message.chat.type, locale),
    )


@router.callback_query(SettingsData.filter())
async def on_settings_tap(
    callback: CallbackQuery, callback_data: SettingsData, runtime: Runtime, bot: Bot
) -> None:
    message = callback.message
    if message is None or isinstance(message, InaccessibleMessage):
        await _expired(callback, runtime)
        return
    chat_id = message.chat.id
    locale = _locale(runtime, chat_id)
    if not await _allowed(runtime, bot, chat_id, callback.from_user.id):
        await callback.answer(runtime.locales.text(locale, "permission.denied"), show_alert=True)
        return
    keyboard = _apply_tap(
        runtime, chat_id, message.chat.type, callback.from_user.id, callback_data, locale
    )
    if keyboard is None:
        await _expired(callback, runtime)
        return
    await callback.answer()
    try:
        await message.edit_reply_markup(reply_markup=keyboard)
    except TelegramBadRequest as exc:
        # Two taps on the same value leave nothing to redraw.
        if "message is not modified" not in str(exc):
            raise


@router.callback_query()
async def on_unknown_tap(callback: CallbackQuery, runtime: Runtime) -> None:
    await _expired(callback, runtime)
