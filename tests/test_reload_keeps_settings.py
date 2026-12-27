from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from caciarabot.config.models import LimitsConfig
from caciarabot.config.overrides import save_override
from caciarabot.localization import load_locales
from caciarabot.normalization import NormalizationOptions
from caciarabot.telegram import handlers

_LOCALES = Path(__file__).resolve().parents[1] / "locales"


async def test_reload_keeps_what_the_menu_changed(make_runtime, monkeypatch):
    runtime = make_runtime()
    runtime.locales = load_locales(_LOCALES, "it")
    env_config = runtime.env_config
    save_override(runtime.db, env_config, "emoji_reaction_probability", 0.5, user_id=1)
    monkeypatch.setattr(
        handlers,
        "load_configuration",
        lambda _dir: (env_config, NormalizationOptions(), LimitsConfig(), [], []),
    )
    monkeypatch.setattr(handlers, "load_text_pools", lambda _dir: defaultdict(tuple))
    monkeypatch.setattr(handlers, "load_locales", lambda *_args: runtime.locales)
    message = SimpleNamespace(
        chat=SimpleNamespace(id=-100), from_user=SimpleNamespace(id=7), answer=AsyncMock()
    )
    bot = SimpleNamespace(get_chat_member=AsyncMock(return_value=SimpleNamespace(status="creator")))

    await handlers.cmd_reload(message, runtime, bot)

    assert runtime.bot_config.emoji_reaction_probability == 0.5
    assert runtime.env_config == env_config
