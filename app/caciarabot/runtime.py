"""Composition root's runtime object: everything a handler needs, assembled once at startup."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from caciarabot.config.models import BotConfig, LimitsConfig, ReactionRule
from caciarabot.localization import Locales
from caciarabot.normalization import NormalizationOptions


@dataclass(slots=True)
class Runtime:
    bot_config: BotConfig
    normalization_options: NormalizationOptions
    limits_config: LimitsConfig
    rules: list[ReactionRule]
    locales: Locales
    db: sqlite3.Connection
    media_dir: Path
    config_dir: Path
    owner_id: int | None
    llm_api_key: str | None = None
    llm_reply_prompts: tuple[str, ...] = ()
    llm_daily_prompts: tuple[str, ...] = ()
    llm_daily_depth_prompts: tuple[str, ...] = ()
    llm_daily_style_prompts: tuple[str, ...] = ()
    llm_daily_link_prompts: tuple[str, ...] = ()
    llm_cited_prompts: tuple[str, ...] = ()
    llm_digest_prompts: tuple[str, ...] = ()
    llm_digest_weekend_prompts: tuple[str, ...] = ()
    llm_secret_prompts: tuple[str, ...] = ()
    daily_fallback_messages: tuple[str, ...] = ()
    daily_fallback_tails: tuple[str, ...] = ()
    digest_fallback_comments: tuple[str, ...] = ()
    bot_id: int | None = None
    bot_username: str | None = None
    # bot_config is what the bot acts on; env_config is what .env says. They
    # differ only where the /settings menu has changed something.
    env_config: BotConfig | None = None
    admin_chat_ids: frozenset[int] = frozenset()

    def __post_init__(self) -> None:
        if self.env_config is None:
            self.env_config = self.bot_config
