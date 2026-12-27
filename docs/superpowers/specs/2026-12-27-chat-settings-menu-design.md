# Chat settings menu

Date: 2026-12-27. Status: approved.

## Goal

Let the admins of chosen groups change how often the bot speaks, and switch its
behaviours on and off, from inside Telegram. Today that takes an edit to `.env`
and a redeploy.

The settings are global: a change made in one group applies to every chat. The
one exception is the word reaction rate, which is per chat.

## The menu

`/settings` posts one message with an inline keyboard. The main view has one
button per setting, showing its current value. Tapping a switch changes it.
Tapping a setting with several values opens them, with a Back button.

| Menu entry | `BotConfig` field | Choices | Needs the LLM |
|---|---|---|---|
| Passive reactions | `passive_reactions` | on, off | no |
| Emoji reactions | `emoji_reactions_enabled` | on, off | no |
| Emoji chance | `emoji_reaction_probability` | 0, 10, 20, 35, 50% | no |
| Reply chance | `llm_reply_probability` | 0, 2, 5, 10, 20% | yes |
| Cited replies | `llm_cited_reply_enabled` | on, off | yes |
| Secret | `llm_secret_enabled` | on, off | yes |
| Secret chance | `llm_secret_probability` | 5, 10, 25, 50, 100% | yes |
| Secret cooldown | `llm_secret_cooldown_seconds` | 10 min, 1 h, 6 h, 24 h | yes |
| Daily thought | `llm_daily_thought_enabled` | on, off | yes |
| Digest | `digest_enabled` | on, off | yes |
| Word reactions (this chat) | `chat_settings.activity` | off, ¼, ½, normal | no |

- Entries that need the LLM are hidden when `CACIARABOT_LLM_ENABLED` is false.
- Reply chance stops at 20%. `.env` can still go higher, and the menu shows
  that value as it is.
- A `*` marks a value that differs from `.env`.
- "Reset to .env" removes every saved global value. It leaves the word reaction
  rate alone.
- Word reactions multiplies each rule's `probability`. Cooldowns do not change.
  The entry is hidden in private chats.
- Menu text lives in `locales/it.json` and `locales/en.json`.

## Who can change settings

- The owner (`CACIARABOT_OWNER_ID`), in any chat, including private.
- Administrators and the creator of a chat listed in
  `CACIARABOT_ADMIN_CHAT_IDS`, in that chat.

`CACIARABOT_ADMIN_CHAT_IDS` is a new comma-separated list of chat IDs. Empty or
unset means only the owner. A value that is not an integer stops startup and
fails `caciarabot-validate`.

The same check runs for `/settings` and for every button tap. Anyone in the
group can see the posted menu, but an unauthorised tap only gets a "not
allowed" popup.

`/settings` also opens for an anonymous admin (`sender_chat` equals the chat) in
a listed chat. Their taps carry their user ID and are checked like any other.

Button data is untrusted. The handler accepts only the fields and values in the
table above, and rejects LLM fields while the LLM is off. A button carries the
value it sets, not "toggle", so an old menu cannot flip something the wrong way.

## Which value wins

A new table, migration `0006_setting_overrides.sql`:

| Column | Meaning |
|---|---|
| `key` | `BotConfig` field name, primary key |
| `value` | chosen value, JSON |
| `env_value` | the `.env` value at the time of the tap, JSON |
| `updated_by` | Telegram user ID |
| `updated_at` | Unix time |

The effective configuration is the environment configuration with the saved
values applied on top. It is rebuilt at startup, on `/reload`, and after a tap.

- Choosing the value that `.env` already has deletes the row.
- At startup, a row whose `env_value` no longer matches the environment is
  deleted: the operator has edited `.env` since, so `.env` wins.
- A row with an unknown field or a value not in the table is deleted and logged.

## Behaviour changes

- The daily thought and digest loops start whenever the LLM is enabled, whatever
  their switches say. The digest already checks its switch when it runs. The
  daily thought check goes in `run_daily_thought_loop`, not in
  `post_daily_thought`, which tests call directly.
- With passive reactions off, commands still work, so the menu can turn them
  back on.
- `/status` already shows the chat's activity, so it reflects the word reaction
  rate without changes.

## Code

| File | Change |
|---|---|
| `config/env.py` | parse `CACIARABOT_ADMIN_CHAT_IDS` |
| `config/overrides.py` (new) | the field and value list; apply, set, reset |
| `storage/migrations/0006_setting_overrides.sql` (new) | the table |
| `storage/repositories.py` | read, write, delete overrides; set chat activity |
| `telegram/permissions.py` | `can_change_settings` |
| `telegram/settings_menu.py` (new) | `/settings`, the keyboard, the tap handler |
| `telegram/handlers.py` | `/reload` reapplies saved values; `/help` lists the command |
| `runtime.py` | keep `env_config` beside `bot_config`; add `admin_chat_ids` |
| `main.py` | apply saved values after opening the database; include the new router; start both loops |
| `llm/scheduler.py` | the daily thought switch check |
| `locales/*.json`, `.env.example`, `README.md` | text and documentation |

Two traps:

- The new router must be included before the existing one. `on_group_message`
  matches every message and would swallow `/settings`.
- A chat with no ordinary message yet has no `chats` row. Setting its activity
  calls `touch_chat` first, or the foreign key fails.

aiogram 3.30 subscribes to `callback_query` by itself once a handler for it is
registered.

## Errors

- A menu message Telegram no longer makes accessible: answer "open /settings
  again".
- "Message is not modified", when two admins tap the same value: ignore.
- Every callback query is answered, so the client's spinner stops.

## Logging

- `setting_changed` with field, old value, new value and chat ID.
- `setting_override_dropped` with field and reason.
- `setting_overrides_applied` at startup, listing what differs from `.env`.
  `settings_loaded` keeps showing the `.env` values.

User IDs stay in the database and out of the logs.

## Tests

- Saved values: applied, dropped after an `.env` edit, dropped when invalid,
  removed when equal to `.env`, kept across `/reload`.
- Permissions: owner in an unlisted chat, admin and non-admin of a listed chat,
  admin of an unlisted chat, failed Telegram lookup, anonymous admin.
- Taps: a forged field such as `llm_base_url`, a value outside the list, an LLM
  field with the LLM off, an inaccessible message.
- Routing: `/settings` reaches the new handler.
- Loops: a job switched off posts nothing and posts again once switched on.
- Both locale files have every new key.

Ruff, `caciarabot-validate` and pytest must pass, and total coverage must not
drop.

## Rollout

1. Build on a branch `chat-settings-menu`; merge when the checks pass.
2. In production, add `CACIARABOT_ADMIN_CHAT_IDS` to `.env`, then run
   `./deploy/update.sh`. Do not restart the old image in between: it refuses to
   start on a name it does not know. Remove the line before rolling back.
3. In one group, open `/settings`, change a value, check the log, then reset.

## Limits

- Upgrading a group to a supergroup changes its ID. It must be listed again.
- The other group gets no notice of a change.

## Not included

Times, trigger words, the emoji set, digest sources,
`max_reactions_per_message`, the daily link chance, editing rule files, and the
unused `CACIARABOT_COMMANDS_ENABLED` setting.
