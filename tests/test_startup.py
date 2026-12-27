"""Drives main() with Telegram faked, to prove the settings menu is wired in."""

import asyncio
import os
from datetime import UTC, datetime
from pathlib import Path

from aiogram import Bot, Dispatcher
from aiogram.methods import SendMessage
from aiogram.types import CallbackQuery, Chat, Message, Update, User
from caciarabot import main
from caciarabot.config.models import BotConfig
from caciarabot.config.overrides import save_override
from caciarabot.storage import connect
from caciarabot.telegram.settings_menu import SettingsData

_ROOT = Path(__file__).resolve().parents[1]
_CHAT = Chat(id=-100123, type="supergroup")
_OWNER = User(id=7, is_bot=False, first_name="owner")


async def test_startup_wires_the_settings_menu(tmp_path, monkeypatch):
    db = connect(tmp_path / "caciarabot.db")
    save_override(db, BotConfig(), "emoji_reaction_probability", 0.5, user_id=7)
    db.close()

    for name in list(os.environ):
        if name.startswith("CACIARABOT_"):
            monkeypatch.delenv(name)
    settings = {
        "TELEGRAM_BOT_TOKEN": "42:TEST",
        "LLM_API_KEY": "test-key",
        "CACIARABOT_CONFIG_DIR": str(_ROOT / "config"),
        "CACIARABOT_DATA_DIR": str(tmp_path),
        "CACIARABOT_OWNER_ID": "7",
        "CACIARABOT_ADMIN_CHAT_IDS": "-100123",
        "CACIARABOT_LLM_ENABLED": "true",
        # only the tracked pack: a developer's local custom pack must not matter
        "CACIARABOT_REACTION_PACKS": "core-it",
    }
    for name, value in settings.items():
        monkeypatch.setenv(name, value)
    monkeypatch.chdir(_ROOT)
    # load_dotenv would find the developer's real .env
    monkeypatch.setattr(main, "load_dotenv", lambda: None)

    sent, started, seen = [], [], {}

    async def call_api(_bot, method, request_timeout=None):
        sent.append(method)

    async def get_me(_bot):
        return User(id=42, is_bot=True, first_name="bot", username="caciara_test_bot")

    async def daily(_bot, _runtime):
        started.append("daily")

    async def digest(_bot, _runtime):
        started.append("digest")

    async def start_polling(dispatcher, bot, **kwargs):
        seen["runtime"] = kwargs["runtime"]
        seen["update_types"] = dispatcher.resolve_used_update_types()
        command = Message(
            message_id=1, date=datetime.now(UTC), chat=_CHAT, from_user=_OWNER, text="/settings"
        )
        await dispatcher.feed_update(bot, Update(update_id=1, message=command), **kwargs)
        data = SettingsData(action="set", field="passive_reactions", value="false").pack()
        tap = CallbackQuery(
            id="1", from_user=_OWNER, chat_instance="x", message=command, data=data
        )
        await dispatcher.feed_update(bot, Update(update_id=2, callback_query=tap), **kwargs)
        await asyncio.sleep(0)  # let the background loops start

    monkeypatch.setattr(Bot, "__call__", call_api)
    monkeypatch.setattr(Bot, "get_me", get_me)
    monkeypatch.setattr(main, "run_daily_thought_loop", daily)
    monkeypatch.setattr(main, "run_digest_loop", digest)
    monkeypatch.setattr(Dispatcher, "start_polling", start_polling)

    await main._main()

    runtime = seen["runtime"]
    assert "callback_query" in seen["update_types"]
    menu = next(method for method in sent if isinstance(method, SendMessage))
    labels = [button.text for row in menu.reply_markup.inline_keyboard for button in row]
    assert any("50% *" in label for label in labels)  # the choice survived the restart
    assert runtime.admin_chat_ids == {-100123}
    assert runtime.env_config.passive_reactions is True
    assert runtime.bot_config.passive_reactions is False
    assert started == ["daily", "digest"]
