# Chat Settings Menu Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let the admins of two listed Telegram groups change how often the bot speaks, and switch behaviours on and off, through a `/settings` button menu.

**Architecture:** Choices are saved in SQLite and layered over the environment configuration, so `runtime.bot_config` stays the single thing every handler reads. A new aiogram router holds the menu and is included ahead of the existing one. An allow-list in `config/overrides.py` is the only route from a button to a setting.

**Tech Stack:** Python 3.11+, aiogram 3.30, raw sqlite3, pytest (asyncio auto mode), uv.

**Spec:** `docs/superpowers/specs/2026-12-27-chat-settings-menu-design.md`

## Rules for every task

- Always `uv run --frozen`. Without it, uv rewrites `uv.lock`.
- A single test file needs `--no-cov`, or the 62% coverage floor fails the run.
- Before each commit, all three must pass: `uv run --frozen ruff check app tests`, `uv run --frozen caciarabot-validate`, `uv run --frozen pytest`.
- `git add` by explicit path only. The untracked `CLAUDE.md` is not part of this work.
- No real chat IDs, user IDs or tokens in any file.
- If you run tests inside a sandbox whose `TMPDIR` is the repo, set `TMPDIR` elsewhere first.

## File map

| File | Responsibility |
|---|---|
| `app/caciarabot/config/env.py` | parse the admin chat list |
| `app/caciarabot/config/overrides.py` (new) | the allow-list; apply and save choices |
| `app/caciarabot/storage/migrations/0006_setting_overrides.sql` (new) | the table |
| `app/caciarabot/storage/repositories.py` | SQL for overrides and chat activity |
| `app/caciarabot/telegram/permissions.py` | who may change settings |
| `app/caciarabot/telegram/settings_menu.py` (new) | `/settings`, keyboard, taps |
| `app/caciarabot/telegram/__init__.py` | router order |
| `app/caciarabot/telegram/handlers.py` | `/reload` keeps saved choices |
| `app/caciarabot/runtime.py`, `main.py` | wiring |
| `app/caciarabot/llm/scheduler.py` | daily thought switch checked when the loop wakes |

---

### Task 0: Branch

- [ ] **Step 1: Create the branch and commit the design documents**

```bash
git switch -c chat-settings-menu
git add docs/superpowers/specs/2026-12-27-chat-settings-menu-design.md docs/superpowers/plans/2026-12-27-chat-settings-menu.md
git commit -m "docs: design and plan for the chat settings menu" -m "Co-Authored-By: Claude Sonnet 5.6 <noreply@anthropic.com>"
```

---

### Task 1: The admin chat list

**Files:**
- Modify: `app/caciarabot/config/env.py`, `.env.example`
- Test: `tests/test_bot_config_env.py`

- [ ] **Step 1: Write the failing tests**

**In** `tests/test_bot_config_env.py`, replace:

```python
from caciarabot.config.env import (
    bot_config_from_env,
```

**with:**

```python
from caciarabot.config.env import (
    admin_chat_ids_from_env,
    bot_config_from_env,
```

**Append to** `tests/test_bot_config_env.py`:

```python
def test_admin_chat_ids_are_parsed_from_a_comma_list():
    ids, errors = admin_chat_ids_from_env({"CACIARABOT_ADMIN_CHAT_IDS": " -1001, -22 ,"})

    assert ids == {-1001, -22}
    assert errors == []


def test_unset_admin_chat_ids_means_no_chats():
    assert admin_chat_ids_from_env({}) == (frozenset(), [])


def test_a_bad_admin_chat_id_is_a_configuration_error():
    _, errors = bot_config_from_env({"CACIARABOT_ADMIN_CHAT_IDS": "-1001,my group"})

    assert [error.field for error in errors] == ["CACIARABOT_ADMIN_CHAT_IDS"]
```

- [ ] **Step 2: Run them and watch them fail**

Run: `uv run --frozen pytest tests/test_bot_config_env.py --no-cov -q`
Expected: FAIL, cannot import `admin_chat_ids_from_env`

- [ ] **Step 3: Implement**

**In** `app/caciarabot/config/env.py`, replace:

```python
        "CACIARABOT_OWNER_ID",
    }
)
```

**with:**

```python
        "CACIARABOT_OWNER_ID",
        "CACIARABOT_ADMIN_CHAT_IDS",
    }
)
```

**In** `app/caciarabot/config/env.py`, replace:

```python
def bot_config_from_env(environ: Mapping[str, str]) -> tuple[BotConfig, list[ConfigError]]:
    annotations = typing.get_type_hints(BotConfig)
    errors: list[ConfigError] = []
```

**with:**

```python
def admin_chat_ids_from_env(environ: Mapping[str, str]) -> tuple[frozenset[int], list[ConfigError]]:
    """Chats whose administrators may use /settings. Empty means only the owner.

    Deliberately not a BotConfig field: it decides who may change settings,
    so it must never be one of the things that can be changed.
    """
    variable = "CACIARABOT_ADMIN_CHAT_IDS"
    parts = [part.strip() for part in environ.get(variable, "").split(",") if part.strip()]
    try:
        return frozenset(int(part) for part in parts), []
    except ValueError:
        message = "expected a comma-separated list of chat ids"
        return frozenset(), [ConfigError(file=ENV_SOURCE, field=variable, message=message)]


def bot_config_from_env(environ: Mapping[str, str]) -> tuple[BotConfig, list[ConfigError]]:
    annotations = typing.get_type_hints(BotConfig)
    _, errors = admin_chat_ids_from_env(environ)
```

**In** `.env.example`, replace:

```text
CACIARABOT_OWNER_ID=
```

**with:**

```text
CACIARABOT_OWNER_ID=

# Chats whose administrators may change settings with /settings, as a
# comma-separated list of chat ids (group ids are negative). Leave empty to
# allow only CACIARABOT_OWNER_ID.
CACIARABOT_ADMIN_CHAT_IDS=
```

- [ ] **Step 4: Run the tests**

Run: `uv run --frozen pytest tests/test_bot_config_env.py --no-cov -q`
Expected: PASS

- [ ] **Step 5: Gate and commit**

```bash
git add app/caciarabot/config/env.py .env.example tests/test_bot_config_env.py
git commit -m "feat: read the list of chats allowed to change settings" -m "Co-Authored-By: Claude Sonnet 5.6 <noreply@anthropic.com>"
```

---

### Task 2: Storage

**Files:**
- Create: `app/caciarabot/storage/migrations/0006_setting_overrides.sql`
- Modify: `app/caciarabot/storage/repositories.py`, `app/caciarabot/storage/__init__.py`
- Test: `tests/test_setting_storage.py`

- [ ] **Step 1: Write the failing tests**

**Write** `tests/test_setting_storage.py`:

```python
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
```

- [ ] **Step 2: Run them and watch them fail**

Run: `uv run --frozen pytest tests/test_setting_storage.py --no-cov -q`
Expected: FAIL, cannot import `delete_all_setting_overrides`

- [ ] **Step 3: Implement**

**Write** `app/caciarabot/storage/migrations/0006_setting_overrides.sql`:

```sql
-- Values chosen from the /settings menu, layered over the environment.
-- env_value records what .env said at the time of the choice, so that a
-- later edit to .env wins over an older tap.
CREATE TABLE IF NOT EXISTS setting_overrides (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    env_value TEXT NOT NULL,
    updated_by INTEGER NOT NULL,
    updated_at REAL NOT NULL
);
```

**Append to** `app/caciarabot/storage/repositories.py`:

```python
def set_chat_activity(conn: sqlite3.Connection, chat_id: int, activity: float) -> None:
    # The menu can be the first thing that ever happens in a chat, and
    # chat_settings has a foreign key to chats.
    touch_chat(conn, chat_id)
    conn.execute("UPDATE chat_settings SET activity = ? WHERE chat_id = ?", (activity, chat_id))


def get_setting_overrides(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute("SELECT key, value, env_value FROM setting_overrides").fetchall()


def save_setting_override(
    conn: sqlite3.Connection, key: str, value: str, env_value: str, updated_by: int
) -> None:
    conn.execute(
        """
        INSERT INTO setting_overrides (key, value, env_value, updated_by, updated_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT (key) DO UPDATE SET
            value = excluded.value,
            env_value = excluded.env_value,
            updated_by = excluded.updated_by,
            updated_at = excluded.updated_at
        """,
        (key, value, env_value, updated_by, time.time()),
    )


def delete_setting_override(conn: sqlite3.Connection, key: str) -> None:
    conn.execute("DELETE FROM setting_overrides WHERE key = ?", (key,))


def delete_all_setting_overrides(conn: sqlite3.Connection) -> None:
    conn.execute("DELETE FROM setting_overrides")
```

**In** `app/caciarabot/storage/__init__.py`, replace:

```python
from caciarabot.storage.repositories import (
    disable_category,
```

**with:**

```python
from caciarabot.storage.repositories import (
    delete_all_setting_overrides,
    delete_setting_override,
    disable_category,
```

**In** `app/caciarabot/storage/__init__.py`, replace:

```python
    get_recent_prompt_hashes,
    get_top_counters,
    increment_counter,
    is_chat_awake,
    is_trigger_on_cooldown,
    record_chat_member,
    record_digest_sent,
    record_prompt_use,
    record_trigger_fired,
    set_cached_file_id,
    set_chat_awake,
    touch_chat,
)
```

**with:**

```python
    get_recent_prompt_hashes,
    get_setting_overrides,
    get_top_counters,
    increment_counter,
    is_chat_awake,
    is_trigger_on_cooldown,
    record_chat_member,
    record_digest_sent,
    record_prompt_use,
    record_trigger_fired,
    save_setting_override,
    set_cached_file_id,
    set_chat_activity,
    set_chat_awake,
    touch_chat,
)
```

**In** `app/caciarabot/storage/__init__.py`, replace:

```python
    "connect",
    "disable_category",
```

**with:**

```python
    "connect",
    "delete_all_setting_overrides",
    "delete_setting_override",
    "disable_category",
```

**In** `app/caciarabot/storage/__init__.py`, replace:

```python
    "get_recent_prompt_hashes",
    "get_top_counters",
```

**with:**

```python
    "get_recent_prompt_hashes",
    "get_setting_overrides",
    "get_top_counters",
```

**In** `app/caciarabot/storage/__init__.py`, replace:

```python
    "set_cached_file_id",
    "set_chat_awake",
```

**with:**

```python
    "save_setting_override",
    "set_cached_file_id",
    "set_chat_activity",
    "set_chat_awake",
```

- [ ] **Step 4: Run the tests**

Run: `uv run --frozen pytest tests/test_setting_storage.py --no-cov -q`
Expected: PASS

- [ ] **Step 5: Gate and commit**

```bash
git add app/caciarabot/storage tests/test_setting_storage.py
git commit -m "feat: store menu choices and per-chat activity" -m "Co-Authored-By: Claude Sonnet 5.6 <noreply@anthropic.com>"
```

---

### Task 3: The allow-list and precedence rules

**Files:**
- Create: `app/caciarabot/config/overrides.py`
- Test: `tests/test_setting_overrides.py`

- [ ] **Step 1: Write the failing tests**

**Write** `tests/test_setting_overrides.py`:

```python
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
```

- [ ] **Step 2: Run them and watch them fail**

Run: `uv run --frozen pytest tests/test_setting_overrides.py --no-cov -q`
Expected: FAIL, no module `caciarabot.config.overrides`

- [ ] **Step 3: Implement**

**Write** `app/caciarabot/config/overrides.py`:

```python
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
```

- [ ] **Step 4: Run the tests**

Run: `uv run --frozen pytest tests/test_setting_overrides.py --no-cov -q`
Expected: PASS

- [ ] **Step 5: Gate and commit**

```bash
git add app/caciarabot/config/overrides.py tests/test_setting_overrides.py
git commit -m "feat: allow-list and precedence for menu choices" -m "Co-Authored-By: Claude Sonnet 5.6 <noreply@anthropic.com>"
```

---

### Task 4: Who may change settings

**Files:**
- Modify: `app/caciarabot/telegram/permissions.py`
- Test: `tests/test_permissions.py`

- [ ] **Step 1: Write the failing tests**

**In** `tests/test_permissions.py`, replace:

```python
from caciarabot.telegram.permissions import is_authorized
```

**with:**

```python
import pytest
from caciarabot.telegram.permissions import can_change_settings, is_authorized
```

**Append to** `tests/test_permissions.py`:

```python
@pytest.mark.parametrize(
    ("chat_id", "user_id", "status", "allowed"),
    [
        (-1, 42, "member", True),  # owner, chat not listed
        (-100, 7, "administrator", True),
        (-100, 7, "creator", True),
        (-100, 7, "member", False),
        (-1, 7, "creator", False),  # admin of an unlisted chat
    ],
)
async def test_who_can_change_settings(chat_id, user_id, status, allowed):
    async def get_chat_member(chat_id, user_id):
        return _FakeMember(status=status)

    result = await can_change_settings(
        get_chat_member, chat_id, user_id, owner_id=42, admin_chat_ids=frozenset({-100})
    )

    assert result is allowed


async def test_a_failed_admin_lookup_denies():
    async def get_chat_member(chat_id, user_id):
        raise RuntimeError("telegram is down")

    assert await can_change_settings(get_chat_member, -100, 7, None, frozenset({-100})) is False
```

- [ ] **Step 2: Run them and watch them fail**

Run: `uv run --frozen pytest tests/test_permissions.py --no-cov -q`
Expected: FAIL, cannot import `can_change_settings`

- [ ] **Step 3: Implement**

**Append to** `app/caciarabot/telegram/permissions.py`:

```python
async def can_change_settings(
    get_chat_member: Callable[[int, int], Awaitable[object]],
    chat_id: int,
    user_id: int,
    owner_id: int | None,
    admin_chat_ids: frozenset[int],
) -> bool:
    """The owner anywhere; admins of a listed chat, in that chat only."""
    if owner_id is not None and user_id == owner_id:
        return True
    if chat_id not in admin_chat_ids:
        return False
    return await is_authorized(get_chat_member, chat_id, user_id, owner_id)
```

- [ ] **Step 4: Run the tests**

Run: `uv run --frozen pytest tests/test_permissions.py --no-cov -q`
Expected: PASS

- [ ] **Step 5: Gate and commit**

```bash
git add app/caciarabot/telegram/permissions.py tests/test_permissions.py
git commit -m "feat: limit settings to the owner and listed chats' admins" -m "Co-Authored-By: Claude Sonnet 5.6 <noreply@anthropic.com>"
```

---

### Task 5: Runtime and `/reload`

**Files:**
- Modify: `app/caciarabot/runtime.py`, `app/caciarabot/telegram/handlers.py`
- Test: `tests/test_reload_keeps_settings.py`

- [ ] **Step 1: Write the failing test**

**Write** `tests/test_reload_keeps_settings.py`:

```python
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
```

- [ ] **Step 2: Run it and watch it fail**

Run: `uv run --frozen pytest tests/test_reload_keeps_settings.py --no-cov -q`
Expected: FAIL, `Runtime` has no `env_config`

- [ ] **Step 3: Implement**

**In** `app/caciarabot/runtime.py`, replace:

```python
    bot_id: int | None = None
    bot_username: str | None = None
```

**with:**

```python
    bot_id: int | None = None
    bot_username: str | None = None
    # bot_config is what the bot acts on; env_config is what .env says. They
    # differ only where the /settings menu has changed something.
    env_config: BotConfig | None = None
    admin_chat_ids: frozenset[int] = frozenset()

    def __post_init__(self) -> None:
        if self.env_config is None:
            self.env_config = self.bot_config
```

**In** `app/caciarabot/telegram/handlers.py`, replace:

```python
from caciarabot.bootstrap import load_configuration, load_text_pools
```

**with:**

```python
from caciarabot.bootstrap import load_configuration, load_text_pools
from caciarabot.config.overrides import apply_overrides
```

**In** `app/caciarabot/telegram/handlers.py`, replace:

```python
    runtime.bot_config = bot_config
    runtime.normalization_options = normalization_options
```

**with:**

```python
    runtime.env_config = bot_config
    runtime.bot_config = apply_overrides(runtime.db, bot_config)
    runtime.normalization_options = normalization_options
```

- [ ] **Step 4: Run the test**

Run: `uv run --frozen pytest tests/test_reload_keeps_settings.py --no-cov -q`
Expected: PASS

- [ ] **Step 5: Gate and commit**

```bash
git add app/caciarabot/runtime.py app/caciarabot/telegram/handlers.py tests/test_reload_keeps_settings.py
git commit -m "feat: keep menu choices across /reload" -m "Co-Authored-By: Claude Sonnet 5.6 <noreply@anthropic.com>"
```

---

### Task 6: The menu

**Files:**
- Create: `app/caciarabot/telegram/settings_menu.py`
- Modify: `locales/it.json`, `locales/en.json`
- Test: `tests/test_settings_menu.py`

- [ ] **Step 1: Write the failing tests**

**Write** `tests/test_settings_menu.py`:

```python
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
```

- [ ] **Step 2: Run them and watch them fail**

Run: `uv run --frozen pytest tests/test_settings_menu.py --no-cov -q`
Expected: FAIL, cannot import `settings_menu`

- [ ] **Step 3: Implement the menu**

**Write** `app/caciarabot/telegram/settings_menu.py`:

```python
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
```

- [ ] **Step 4: Add the menu text**

**In** `locales/it.json`, replace:

```text
/reload - ricarica la configurazione (solo admin)"
```

**with:**

```text
/reload - ricarica la configurazione (solo admin)\n/settings - cambia il comportamento del bot (admin autorizzati)"
```

**In** `locales/it.json`, replace:

```text
  "reload.failed": "Ricaricamento fallito:\n{errors}"
```

**with:**

```text
  "reload.failed": "Ricaricamento fallito:\n{errors}",
  "settings.title": "Impostazioni. Valgono per tutte le chat, tranne le reazioni alle parole. * = diverso da .env",
  "settings.on": "sì",
  "settings.off": "no",
  "settings.normal": "normale",
  "settings.back": "« Indietro",
  "settings.reset": "Ripristina da .env",
  "settings.expired": "Menu scaduto: scrivi di nuovo /settings.",
  "settings.name.passive_reactions": "Reazioni passive",
  "settings.name.emoji_reactions_enabled": "Reazioni emoji",
  "settings.name.emoji_reaction_probability": "Probabilità emoji",
  "settings.name.llm_reply_probability": "Probabilità risposta",
  "settings.name.llm_cited_reply_enabled": "Risponde se citato",
  "settings.name.llm_secret_enabled": "Segreto",
  "settings.name.llm_secret_probability": "Probabilità segreto",
  "settings.name.llm_secret_cooldown_seconds": "Pausa tra segreti",
  "settings.name.llm_daily_thought_enabled": "Pensiero del giorno",
  "settings.name.digest_enabled": "Digest quotidiano",
  "settings.name.activity": "Reazioni alle parole (qui)"
```

**In** `locales/en.json`, replace:

```text
/reload - reload configuration (admin only)"
```

**with:**

```text
/reload - reload configuration (admin only)\n/settings - change how the bot behaves (authorised admins)"
```

**In** `locales/en.json`, replace:

```text
  "reload.failed": "Reload failed:\n{errors}"
```

**with:**

```text
  "reload.failed": "Reload failed:\n{errors}",
  "settings.title": "Settings. They apply to every chat, except word reactions. * = differs from .env",
  "settings.on": "on",
  "settings.off": "off",
  "settings.normal": "normal",
  "settings.back": "« Back",
  "settings.reset": "Reset to .env",
  "settings.expired": "This menu has expired: send /settings again.",
  "settings.name.passive_reactions": "Passive reactions",
  "settings.name.emoji_reactions_enabled": "Emoji reactions",
  "settings.name.emoji_reaction_probability": "Emoji chance",
  "settings.name.llm_reply_probability": "Reply chance",
  "settings.name.llm_cited_reply_enabled": "Cited replies",
  "settings.name.llm_secret_enabled": "Secret",
  "settings.name.llm_secret_probability": "Secret chance",
  "settings.name.llm_secret_cooldown_seconds": "Secret cooldown",
  "settings.name.llm_daily_thought_enabled": "Daily thought",
  "settings.name.digest_enabled": "Daily digest",
  "settings.name.activity": "Word reactions (here)"
```

- [ ] **Step 5: Run the tests**

Run: `uv run --frozen pytest tests/test_settings_menu.py --no-cov -q`
Expected: PASS

- [ ] **Step 6: Gate and commit**

```bash
git add app/caciarabot/telegram/settings_menu.py locales tests/test_settings_menu.py
git commit -m "feat: /settings button menu" -m "Co-Authored-By: Claude Sonnet 5.6 <noreply@anthropic.com>"
```

---

### Task 7: Daily thought switch

The loop will soon run even when the switch is off, so it has to check when it wakes. The digest already does, in `post_digest`.

**Files:**
- Modify: `app/caciarabot/llm/scheduler.py`
- Test: `tests/test_scheduler_loops.py`

- [ ] **Step 1: Write the failing test**

**In** `tests/test_scheduler_loops.py`, replace:

```python
import asyncio

import pytest
```

**with:**

```python
import asyncio
import dataclasses

import pytest
```

**Append to** `tests/test_scheduler_loops.py`:

```python
def test_daily_thought_is_posted_only_while_switched_on(make_runtime, monkeypatch):
    runtime = make_runtime(bot_config={"llm_daily_thought_enabled": False})
    ticks = 0
    posted_on = []

    def next_run(*_args):
        nonlocal ticks
        ticks += 1
        if ticks == 3:
            # the switch is flipped from the chat while the loop is running
            runtime.bot_config = dataclasses.replace(
                runtime.bot_config, llm_daily_thought_enabled=True
            )
        if ticks == 5:
            raise asyncio.CancelledError
        return 0

    async def job(_bot, _runtime):
        posted_on.append(ticks)

    monkeypatch.setattr(scheduler, "seconds_until_next", next_run)
    monkeypatch.setattr(scheduler, "post_daily_thought", job)

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(scheduler.run_daily_thought_loop(object(), runtime))

    assert posted_on == [3, 4]
```

- [ ] **Step 2: Run it and watch it fail**

Run: `uv run --frozen pytest tests/test_scheduler_loops.py --no-cov -q`
Expected: FAIL, `posted_on` is `[1, 2, 3, 4]`

- [ ] **Step 3: Implement**

**In** `app/caciarabot/llm/scheduler.py`, replace:

```python
        try:
            await post_daily_thought(bot, runtime)
```

**with:**

```python
        try:
            # Checked on waking, not on starting: the switch can be flipped
            # from the chat while this sleeps.
            if runtime.bot_config.llm_daily_thought_enabled:
                await post_daily_thought(bot, runtime)
```

- [ ] **Step 4: Run the tests**

Run: `uv run --frozen pytest tests/test_scheduler_loops.py --no-cov -q`
Expected: PASS

- [ ] **Step 5: Gate and commit**

```bash
git add app/caciarabot/llm/scheduler.py tests/test_scheduler_loops.py
git commit -m "feat: check the daily thought switch when the loop wakes" -m "Co-Authored-By: Claude Sonnet 5.6 <noreply@anthropic.com>"
```

---

### Task 8: Wiring

**Files:**
- Modify: `app/caciarabot/telegram/__init__.py`, `app/caciarabot/main.py`
- Test: `tests/test_startup.py`

- [ ] **Step 1: Write the failing test**

It runs the real `main()` with Telegram faked, so it proves the router order, the saved choices and the loops together.

**Write** `tests/test_startup.py`:

```python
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
```

- [ ] **Step 2: Run it and watch it fail**

Run: `uv run --frozen pytest tests/test_startup.py --no-cov -q`
Expected: FAIL, `callback_query` is not among the update types

- [ ] **Step 3: Implement**

**Write** `app/caciarabot/telegram/__init__.py`:

```python
from caciarabot.telegram import handlers, settings_menu

# The settings router goes first: the main one ends in a catch-all message
# handler, which would swallow /settings.
routers = (settings_menu.router, handlers.router)

__all__ = ["routers"]
```

**In** `app/caciarabot/main.py`, replace:

```python
from caciarabot.config.env import llm_api_key_from_env
```

**with:**

```python
from caciarabot.config.env import admin_chat_ids_from_env, llm_api_key_from_env
from caciarabot.config.overrides import apply_overrides, changed_values
```

**In** `app/caciarabot/main.py`, replace:

```python
from caciarabot.telegram import router
```

**with:**

```python
from caciarabot.telegram import routers
```

**In** `app/caciarabot/main.py`, replace:

```python
    db = connect(data_dir / "caciarabot.db")
```

**with:**

```python
    db = connect(data_dir / "caciarabot.db")

    # settings_loaded above shows what .env says; this shows what the
    # /settings menu has changed on top of it.
    env_config = bot_config
    bot_config = apply_overrides(db, env_config)
    overridden = changed_values(env_config, bot_config)
    if overridden:
        log_event("setting_overrides_applied", **overridden)
    admin_chat_ids, _ = admin_chat_ids_from_env(os.environ)
```

**In** `app/caciarabot/main.py`, replace:

```python
        bot_id=me.id,
        bot_username=me.username,
    )
```

**with:**

```python
        bot_id=me.id,
        bot_username=me.username,
        env_config=env_config,
        admin_chat_ids=admin_chat_ids,
    )
```

**In** `app/caciarabot/main.py`, replace:

```python
        reaction_packs=len(bot_config.reaction_packs),
        bot_username=me.username,
```

**with:**

```python
        reaction_packs=len(bot_config.reaction_packs),
        bot_username=me.username,
        admin_chats=len(admin_chat_ids),
```

**In** `app/caciarabot/main.py`, replace:

```python
    dp.include_router(router)
```

**with:**

```python
    dp.include_routers(*routers)
```

**In** `app/caciarabot/main.py`, replace:

```python
    if bot_config.llm_enabled and bot_config.llm_daily_thought_enabled:
        background_tasks.append(asyncio.create_task(run_daily_thought_loop(bot, runtime)))

    if bot_config.llm_enabled and bot_config.digest_enabled:
        background_tasks.append(asyncio.create_task(run_digest_loop(bot, runtime)))
```

**with:**

```python
    # Both loops run whenever the LLM is on, whatever their switches say:
    # each checks its own when it wakes, so /settings can flip it live.
    if bot_config.llm_enabled:
        background_tasks.append(asyncio.create_task(run_daily_thought_loop(bot, runtime)))
        background_tasks.append(asyncio.create_task(run_digest_loop(bot, runtime)))
```

- [ ] **Step 4: Run the test**

Run: `uv run --frozen pytest tests/test_startup.py --no-cov -q`
Expected: PASS

- [ ] **Step 5: Gate and commit**

```bash
git add app/caciarabot/telegram/__init__.py app/caciarabot/main.py tests/test_startup.py
git commit -m "feat: wire the settings menu into startup" -m "Co-Authored-By: Claude Sonnet 5.6 <noreply@anthropic.com>"
```

---

### Task 9: Documentation and final check

**Files:**
- Modify: `README.md`

- [ ] **Step 1: Document the menu**

**In** `README.md`, replace:

```markdown
(all of `BotConfig`, no credentials):
```

**with:**

```markdown
(all of `BotConfig`, no credentials). These are the `.env` values; anything
changed through `/settings` follows on a `setting_overrides_applied` line:
```

**In** `README.md`, replace:

```markdown
## Telegram privacy mode (read this first)
```

**with:**

```markdown
## Changing settings from the chat

`/settings` posts a button menu: how often the bot replies and reacts, which
behaviours are on, and how often word triggers fire in that chat.

- **Who:** `CACIARABOT_OWNER_ID` in any chat; administrators of the chats
  listed in `CACIARABOT_ADMIN_CHAT_IDS`, in their own chat.
- **Scope:** every setting applies to all chats, except word reactions, which
  is per chat.
- **Precedence:** a value chosen in the menu overrides `.env` until you reset
  it, or until you change that same setting in `.env` and redeploy.
- **Not in the menu:** credentials, the model, the endpoint URL, dry run,
  times and word lists. Those stay in `.env`.

## Telegram privacy mode (read this first)
```

- [ ] **Step 2: Run the whole gate**

Run: `uv run --frozen ruff check app tests`
Expected: PASS, "All checks passed!"

Run: `uv run --frozen caciarabot-validate`
Expected: PASS, 0 errors

Run: `uv run --frozen pytest -q`
Expected: PASS, total coverage no lower than 64.50%

- [ ] **Step 3: Commit**

```bash
git add README.md
git commit -m "docs: describe the /settings menu" -m "Co-Authored-By: Claude Sonnet 5.6 <noreply@anthropic.com>"
```

- [ ] **Step 4: Stop**

Report the results. Merge and push only when the user asks.

---

## Rollout (done by the user)

1. After the merge is on GitHub, add this line to the production `.env`, with the two real group IDs:
   `CACIARABOT_ADMIN_CHAT_IDS=<first id>,<second id>`
2. Go straight to `./deploy/update.sh`. Do not restart the old image in between: it refuses to start on a name it does not know.
3. Check the log: `podman compose logs | grep startup` should show `admin_chats=2`.
4. In one group, send `/settings`, change a value, find `setting_changed` in the log, then press "Reset to .env".

Optional hardening: in BotFather, `/setjoingroups` → Disable stops anyone adding the bot to new groups. Turn it back on to add or re-add it yourself.

To roll back, remove the `CACIARABOT_ADMIN_CHAT_IDS` line first. The new table can stay; the old code ignores it.
