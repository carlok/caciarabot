"""The settings chat admins may change from Telegram, and how a saved
choice combines with the environment.

SETTINGS is the whole allow-list. Anything not in it -- the model, the
endpoint URL that receives the API key, dry run -- can only be changed in
.env.
"""

from __future__ import annotations

import dataclasses
import json
import sqlite3
from collections.abc import Iterable

from caciarabot.config.models import BotConfig
from caciarabot.logging_utils import log_event
from caciarabot.storage import (
    delete_setting_override,
    get_setting_overrides,
    save_setting_override,
)


@dataclasses.dataclass(frozen=True, slots=True)
class Setting:
    field: str
    choices: tuple[bool | int | float, ...]
    needs_llm: bool = False

    @property
    def is_switch(self) -> bool:
        return isinstance(self.choices[0], bool)


_ON_OFF = (True, False)

SETTINGS = (
    Setting("passive_reactions", _ON_OFF),
    Setting("emoji_reactions_enabled", _ON_OFF),
    Setting("emoji_reaction_probability", (0.0, 0.1, 0.2, 0.35, 0.5)),
    # Stops at 20%: a button must not be able to flood the chat or drain
    # the LLM quota. .env can still go higher.
    Setting("llm_reply_probability", (0.0, 0.02, 0.05, 0.1, 0.2), needs_llm=True),
    Setting("llm_cited_reply_enabled", _ON_OFF, needs_llm=True),
    Setting("llm_secret_enabled", _ON_OFF, needs_llm=True),
    Setting("llm_secret_probability", (0.05, 0.1, 0.25, 0.5, 1.0), needs_llm=True),
    Setting("llm_secret_cooldown_seconds", (600, 3600, 21600, 86400), needs_llm=True),
    Setting("llm_daily_thought_enabled", _ON_OFF, needs_llm=True),
    Setting("digest_enabled", _ON_OFF, needs_llm=True),
)

_BY_FIELD = {setting.field: setting for setting in SETTINGS}


def find_setting(field: str) -> Setting | None:
    return _BY_FIELD.get(field)


def encode(value: object) -> str:
    return json.dumps(value)


def decode(choices: Iterable[object], token: str) -> object | None:
    """The offered choice that `token` stands for, or None.

    Matching the encoded text, not the parsed value, keeps types strict:
    in Python True == 1.0, and "true" must not pass as a probability.
    """
    return next((choice for choice in choices if encode(choice) == token), None)


def apply_overrides(conn: sqlite3.Connection, env_config: BotConfig) -> BotConfig:
    """The environment configuration with the saved choices on top.

    Rows that no longer make sense are dropped: an unknown setting or value,
    or one whose .env value has changed since the tap. The operator edited
    .env after that, so .env wins.
    """
    values: dict[str, object] = {}
    for row in get_setting_overrides(conn):
        setting = find_setting(row["key"])
        choice = None if setting is None else decode(setting.choices, row["value"])
        if choice is None:
            reason = "invalid"
        elif json.loads(row["env_value"]) != getattr(env_config, setting.field):
            reason = "env_changed"
        else:
            values[setting.field] = choice
            continue
        delete_setting_override(conn, row["key"])
        log_event("setting_override_dropped", field=row["key"], reason=reason)
    return dataclasses.replace(env_config, **values)


def save_override(
    conn: sqlite3.Connection, env_config: BotConfig, field: str, value: object, user_id: int
) -> None:
    env_value = getattr(env_config, field)
    if value == env_value:
        delete_setting_override(conn, field)
    else:
        save_setting_override(conn, field, encode(value), encode(env_value), user_id)


def changed_values(env_config: BotConfig, bot_config: BotConfig) -> dict[str, object]:
    """Menu settings whose effective value differs from .env."""
    return {
        setting.field: getattr(bot_config, setting.field)
        for setting in SETTINGS
        if getattr(bot_config, setting.field) != getattr(env_config, setting.field)
    }
