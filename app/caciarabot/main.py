"""Composition root: loads configuration, wires up storage and Telegram, starts polling."""

from __future__ import annotations

import asyncio
import logging
import os
import sys
from pathlib import Path

from aiogram import Bot, Dispatcher
from dotenv import load_dotenv

from caciarabot.bootstrap import load_configuration, load_text_pools
from caciarabot.config.env import admin_chat_ids_from_env, llm_api_key_from_env
from caciarabot.config.overrides import apply_overrides, changed_values
from caciarabot.digest import run_digest_loop
from caciarabot.llm import run_daily_thought_loop
from caciarabot.localization import load_locales
from caciarabot.logging_utils import log_event, log_loaded_settings
from caciarabot.runtime import Runtime
from caciarabot.storage import connect
from caciarabot.telegram import routers


def _env_path(name: str, default: str) -> Path:
    return Path(os.environ.get(name, default))


async def _main() -> None:
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        print(
            "TELEGRAM_BOT_TOKEN is not set. Copy .env.example to .env and fill it in.",
            file=sys.stderr,
        )
        sys.exit(1)

    config_dir = _env_path("CACIARABOT_CONFIG_DIR", "config")
    media_dir = _env_path("CACIARABOT_MEDIA_DIR", "media")
    data_dir = _env_path("CACIARABOT_DATA_DIR", "data")

    owner_id_raw = os.environ.get("CACIARABOT_OWNER_ID")
    owner_id = int(owner_id_raw) if owner_id_raw else None

    bot_config, normalization_options, limits_config, rules, errors = load_configuration(config_dir)
    if errors:
        print("Configuration is invalid:", file=sys.stderr)
        for error in errors:
            print(f"  {error}", file=sys.stderr)
        sys.exit(1)

    # What the running process actually loaded. A setting edited in .env but
    # never picked up (a restart does not re-read env_file) is otherwise
    # invisible, and the distroless image has no shell to inspect it with.
    log_loaded_settings(bot_config)

    llm_api_key = llm_api_key_from_env(os.environ, bot_config.llm_base_url)
    if bot_config.llm_enabled and not llm_api_key:
        print(
            "CACIARABOT_LLM_ENABLED is true but no API key is set. Add LLM_API_KEY to .env "
            "(GEMINI_API_KEY also works while CACIARABOT_LLM_BASE_URL points at Gemini).",
            file=sys.stderr,
        )
        sys.exit(1)

    prompt_pools = load_text_pools(config_dir)

    locales = load_locales(Path("locales"), bot_config.default_locale)
    db = connect(data_dir / "caciarabot.db")

    # settings_loaded above shows what .env says; this shows what the
    # /settings menu has changed on top of it.
    env_config = bot_config
    bot_config = apply_overrides(db, env_config)
    overridden = changed_values(env_config, bot_config)
    if overridden:
        log_event("setting_overrides_applied", **overridden)
    admin_chat_ids, _ = admin_chat_ids_from_env(os.environ)

    bot = Bot(token=token)
    me = await bot.get_me()

    runtime = Runtime(
        bot_config=bot_config,
        normalization_options=normalization_options,
        limits_config=limits_config,
        rules=rules,
        locales=locales,
        db=db,
        media_dir=media_dir,
        config_dir=config_dir,
        owner_id=owner_id,
        llm_api_key=llm_api_key,
        llm_reply_prompts=prompt_pools["replies"],
        llm_daily_prompts=prompt_pools["daily"],
        llm_daily_depth_prompts=prompt_pools["daily_depth"],
        llm_daily_style_prompts=prompt_pools["daily_style"],
        llm_daily_link_prompts=prompt_pools["daily_link"],
        llm_cited_prompts=prompt_pools["cited"],
        llm_digest_prompts=prompt_pools["digest"],
        llm_digest_weekend_prompts=prompt_pools["digest_weekend"],
        llm_secret_prompts=prompt_pools["secret"],
        daily_fallback_messages=prompt_pools["daily_fallback"],
        daily_fallback_tails=prompt_pools["daily_fallback_tail"],
        digest_fallback_comments=prompt_pools["digest_fallback"],
        bot_id=me.id,
        bot_username=me.username,
        env_config=env_config,
        admin_chat_ids=admin_chat_ids,
    )

    log_event(
        "startup",
        reaction_rules=len(rules),
        reaction_packs=len(bot_config.reaction_packs),
        bot_username=me.username,
        admin_chats=len(admin_chat_ids),
    )

    dp = Dispatcher()
    dp.include_routers(*routers)

    # asyncio keeps only weak references to tasks, so a fire-and-forget
    # create_task can be garbage-collected mid-run. Holding them here for the
    # lifetime of polling keeps the scheduled loops alive.
    background_tasks: list[asyncio.Task] = []

    # Both loops run whenever the LLM is on, whatever their switches say:
    # each checks its own when it wakes, so /settings can flip it live.
    if bot_config.llm_enabled:
        background_tasks.append(asyncio.create_task(run_daily_thought_loop(bot, runtime)))
        background_tasks.append(asyncio.create_task(run_digest_loop(bot, runtime)))

    await dp.start_polling(bot, runtime=runtime)


def run() -> None:
    asyncio.run(_main())


if __name__ == "__main__":
    run()
