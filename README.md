# CaciaraBot

<img src="docs/CaciaraBot.png" alt="CaciaraBot logo" width="200">

Italian-first, self-hosted, reactive Telegram group bot. It mostly stays
silent, watches ordinary group conversation, and occasionally reacts to
configured words/phrases with a text or local image response. No LLM,
no cloud dependencies — everything runs from local JSONC/JSONL
configuration and a local SQLite database.

This is the **Phase 1** vertical slice: Telegram connectivity, Italian
normalization, word/phrase triggers, probability, one cooldown
mechanism, weighted text/photo responses, SQLite persistence, Podman
deployment, `/help`, `/status`. See [PROMPT.md](PROMPT.md) for the full
multi-phase design spec this project is built from.

## Quick start

```bash
git clone <this repo>
cd caciarabot
cp .env.example .env
$EDITOR .env   # set TELEGRAM_BOT_TOKEN; everything else has a working default
chmod 777 data && chmod -R o+rX config media # see "Bind mount permissions" below
podman compose up -d
```

`.env` is the **only** per-deployment file, and git has never tracked
it. Every setting has a default in code and a `CACIARABOT_*` override
documented in `.env.example`, so a `git pull` has nothing of yours to
collide with. There is deliberately no config file for bot settings:
there used to be a `config/bot.jsonc`, and because it was per-deployment
*and* tracked, every upstream edit to it aborted the pull on the live
box. Untracking it didn't help — git still refuses to merge a commit
that touches a locally-modified file.

A misspelled `CACIARABOT_*` variable is a startup error naming the
variable, not a silent no-op. Check a deployment without connecting to
Telegram with `uv run caciarabot-validate`.

Upgrading from a version that had `config/bot.jsonc`:

```bash
python3 deploy/bot_jsonc_to_env.py config/bot.jsonc >> .env
```

then delete `config/bot.jsonc`. `deploy/update.sh` stops and prints this
for you if it finds a leftover copy.

Then add the bot to an Italian Telegram group — but read
[Telegram privacy mode](#telegram-privacy-mode-read-this-first) below
first, or passive triggers silently won't work.

### Bind mount permissions

The production container runs as Distroless `nonroot` (UID **65532**), which under
rootless Podman's default user-namespace shift does **not** map 1:1 to
your host user's UID — so every bind-mounted directory needs its
permissions opened up for that shifted UID to read (`config`, `media`)
or write (`data`) it. Skip this and you'll hit either
`sqlite3.OperationalError: unable to open database file` (data) or
`PermissionError: [Errno 13] Permission denied: '/config/...'`
(config) at startup.

- **`./data`** (read-write — SQLite needs to create its file there):
  - **Native Linux host (rootless Podman):** `podman unshare chown 65532:65532 ./data`
    — sets ownership as seen from inside the container's user
    namespace, no world-writable permissions needed.
  - **macOS / Podman machine (remote client):** `podman unshare` doesn't
    work against a remote client. Use `chmod 777 ./data` instead — it's
    local dev-machine data, not a shared multi-user system, so the
    broader permission bit is an acceptable trade for not fighting the
    VM's UID mapping.
- **`./config` and `./media`** (read-only — just need to be readable):
  `chmod -R o+rX config media` on either platform. Neither directory
  holds secrets (those live in `.env`, never bind-mounted), so making
  them world-readable is safe.

This shows up repeatedly on a host with a strict `umask` (e.g. `0027`,
which masks all "other" access), since every file `git pull` rewrites
comes out unreadable again. Check with `umask`; if it's not `0022`,
fix it permanently with `echo 'umask 022' >> ~/.bashrc` (or the rc
file for your actual shell), then start a new shell session. Until
that's fixed, or as a general convenience, use
[`deploy/update.sh`](deploy/update.sh) to do the whole
pull-fix-rebuild-recreate sequence in one command:
```bash
./deploy/update.sh            # or --no-cache if a build seems stale
```

It always runs `podman compose down` then `up -d` after the build, so
the `caciarabot` container is torn down and recreated from the current
image (not merely restarted in place). `down` does not pass `-v`: bind
mounts (`config/`, `media/`, `data/`) stay on disk. Config is read once
at startup, so recreating the container is what picks up JSONL, prompt,
and media changes without relying on `/reload` in the chat.

### Checking what the running bot actually loaded

The production image is distroless: no shell, no `printenv`. So the bot
tells you instead. On every start it logs every setting it really read
(all of `BotConfig`, no credentials). These are the `.env` values; anything
changed through `/settings` follows on a `setting_overrides_applied` line:

```bash
podman compose logs | grep settings_loaded
```

```text
settings_loaded llm_enabled=True llm_dry_run=False llm_reply_probability=0.05 ...
```

That is the quickest way to catch a `.env` edit that never reached the
process: a plain `podman compose restart` does not re-read `env_file`,
only `down` then `up -d` does (which `deploy/update.sh` does). And
`/stats` reports how often each ambient behaviour *actually* fired as a
percentage of observed messages, so "it replies too often" can be
answered with a number: spontaneous replies should sit near
`CACIARABOT_LLM_REPLY_PROBABILITY`.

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

By default, Telegram bots only receive messages that are commands
(`/help`, `/status`, ...) or that directly mention/reply to them. This
is BotFather's **group privacy mode**, and it is **on by default**.

CaciaraBot's whole purpose is to react to ordinary conversation it was
never directly addressed to — so group privacy mode must be turned
**off** for the bot, or it will silently never see `buongiorno` while
`/help` keeps working fine. This is the single most common setup
mistake with this kind of bot.

To disable it:

1. Talk to [@BotFather](https://t.me/BotFather).
2. `/mybots` → select your bot → **Bot Settings** → **Group Privacy** → **Turn off**.
3. Remove the bot from the group and re-add it (privacy mode changes
   only take effect for chats the bot joins after the change).

The bot also needs to actually be a member of the group (not just have
been sent a `/start` in DM) and, for supergroups, does not need admin
rights for passive reactions.

## Configuration

```text
config/
├── normalization.jsonc  # global text-normalization defaults
├── limits.jsonc          # reserved anti-spam knobs (see note below)
├── packs/
│   └── core-it/
│       ├── manifest.jsonc
│       ├── greetings.jsonl
│       └── reactions.jsonl
├── fallback/            # the bot's own words, used when a generation fails
│   ├── daily.txt        # one thought per line
│   ├── daily_tail.txt   # optional closing line, appended about half the time
│   └── digest.txt       # canned digest comment, used when the model call fails
└── prompts/              # only used if CACIARABOT_LLM_ENABLED is true
    ├── replies/*.txt      # picked at random for ambient LLM replies
    ├── daily/*.txt        # the daily thought's mood (what it's like)
    ├── daily_depth/*.txt  # the daily thought's length/depth, picked independently
    ├── daily_style/*.txt  # the daily thought's diction/register, picked independently
    ├── daily_link/*.txt   # used when the daily thought links a random Wikipedia article
    ├── digest/*.txt       # used for the daily CS-link digest
    ├── secret/*.txt       # used by the "segreto" trigger
    └── cited/*.txt        # picked at random when the bot is directly addressed
```

- **Environment variables** (`.env`) hold every bot setting — see
  `.env.example` for the annotated list. They are simply the one place
  git will never fight you over.
- **JSONC** (`normalization.jsonc`, `limits.jsonc`, `manifest.jsonc`) is
  used for shipped behaviour that's the same on every deployment, with
  `//` and `/* */` comments allowed.
- **JSONL** (`greetings.jsonl`, `reactions.jsonl`, ...) holds reaction
  rules, one compact JSON object per line. No comments inside JSONL —
  each line must be valid standalone JSON.

`limits.jsonc` currently only reserves `minimumChatIntervalSeconds` and
`maximumPassiveReactionsPer10Minutes` for later phases. Phase 1's only
active anti-spam control is each reaction rule's own `cooldownSeconds`.

### Adding a reaction

Append one line to any `.jsonl` file under a pack directory:

```json
{"id":"boh","category":"general","match":{"type":"word","values":["boh"]},"probability":0.1,"cooldownSeconds":600,"responses":[{"type":"text","value":"Boh anche a me.","weight":1}]}
```

Fields:

- `match.type`: `"word"` (whole-word match) or `"phrase"` (multi-word,
  matched as a unit). `regex` and `emoji` match types are accepted by
  later phases, not Phase 1.
- `probability` (0–1): chance the trigger fires once eligible.
- `cooldownSeconds`: minimum time between this trigger firing again in
  the same chat.
- `priority` (integer, default `0`): when several rules fire on the same message and
  `maxReactionsPerMessage` can't fit them all, higher priority wins; rules sharing a
  priority are chosen at random. It orders rules that *fired*, so a high-priority rule
  that loses its `probability` roll steps aside instead of silencing the others.
- `normalization`: optional per-rule override of the global
  normalization options (e.g. `{"ignoreAccents": true}`).
- `responses`: weighted list of `text`, `media` (single file, `path`
  relative to `media/`), or `randomMedia` (`directory` relative to
  `media/`, one file picked at random per send). `photo` and
  `randomPhoto` are accepted as synonyms — they predate video support
  and existing packs are full of them.

Run the validator after editing (see below) — a bad line is reported
with its exact file and line number and won't silently break the bot.

## Local media

```text
media/
└── images/
    ├── buongiorno/    # .jpg, .png, .mp4, .gif ... all in one folder
    └── disastro/
```

Drop files into the directory a `randomMedia` response points at.
Images and videos live side by side in the same folder and are picked
from the same draw — nothing separates them.

| Extension | Sent as | Size limit |
|---|---|---|
| `.jpg` `.jpeg` `.png` `.webp` | photo | 10 MB |
| `.mp4` `.mov` `.m4v` `.webm` | video | 50 MB |
| `.gif` | animation | 50 MB |

The kind follows the file extension, because Telegram has a separate
API method per kind and a `file_id` minted by one cannot be replayed
through another. `.gif` goes out as an *animation* rather than a photo
— `sendPhoto` on a GIF delivers a single still frame.

Anything else in the folder is skipped, silently at runtime and
explicitly by `caciarabot-validate`, which lists both the unsendable
files and any that exceed Telegram's upload ceiling. `.avif` is a
common surprise here: Telegram does not accept it.

Photos have a second limit that has nothing to do with size: width +
height may not exceed 10000 px and the longer side may not be more than
20x the shorter, or Telegram answers `PHOTO_INVALID_DIMENSIONS` even for
a file of a few hundred KB (a long panorama or a tall screenshot). The
validator reads the dimensions from the file header, using the standard
library only (no Pillow), and reports these as errors too. A header it
cannot parse is never reported: refusing a good file over an odd header
would be worse than the failure being prevented.

No CDN or external host is used — local files are the source of truth.
After the first successful upload, CaciaraBot caches Telegram's
`file_id` (keyed by path + size + modification time) so it never
re-uploads the same file; replacing the file on disk invalidates the
cache automatically.

## Validating configuration

Check the whole configuration (JSONC/JSONL syntax, schema, referenced
media files) without connecting to Telegram at all:

```bash
uv run caciarabot-validate
```

```text
Configuration valid.
6 files
5 reaction rules
0 local media files
0 errors
```

Run this after every configuration change, and definitely before
`podman compose up -d`.

## Running

Podman is the primary, supported deployment path and works rootless
with no host networking:

```bash
podman compose up -d
podman compose ps
podman compose logs -f
podman compose restart
podman compose down
```

`docker compose` works too if you'd rather use Docker, but Podman is
what this project is built and tested against.

### Production image (Distroless)

The default `runtime` target is a [Distroless](https://github.com/GoogleContainerTools/distroless) image (`gcr.io/distroless/python3-debian12:nonroot`): no shell, package manager, or extra utilities. The bot starts with `python -m caciarabot.main` only. [Docker Hardened Images](https://dhi.io/) publish Distroless-compatible Python bases when your registry provides them without extra authentication; this project uses the public Google image so CI and anonymous pulls work without registry login.

#### Debugging the production container

Distroless images cannot be shelled into with `podman exec … sh`. To inspect a running container, use ephemeral debug tooling instead:

```sh
# Podman 5+ (attach a toolbox with shell and common tools)
podman debug caciarabot-caciarabot-1

# Docker Desktop / Docker Engine 23+ (temporary debug sidecar)
docker debug caciarabot-caciarabot-1
```

From the host you can still read logs and validate configuration outside the container (`uv run caciarabot-validate`).

### Native Linux: enable the Podman socket first

`podman compose` delegates to a Docker-API-compatible compose provider
(`docker-compose` or `podman-compose`), which needs Podman's REST API
socket running. On **macOS**, `podman machine` starts this
automatically — nothing to do. On **native Linux** (e.g. Ubuntu), it's
a systemd user service that isn't always enabled by default, and its
absence is exactly this error:

```text
failed to connect to the docker API at unix:///run/user/1000/podman/podman.sock
```

Fix, once per machine:

```bash
systemctl --user enable --now podman.socket
```

Then `podman compose up -d` works as above. This isn't a project
config issue — it's the same compose files on both platforms, just a
one-time host prerequisite that macOS's `podman machine` happens to
handle for you automatically.

Volumes:

- `./config` → `/config` (read-only)
- `./media` → `/media` (read-only)
- `./data` → `/data` (read-write — SQLite database lives here)

### Surviving a host reboot

`compose.yaml`'s `restart: unless-stopped` only restarts the container
if Podman's own tracking process is already up — it does **not**, by
itself, guarantee the container comes back after a full host reboot.
Rootless Podman has no persistent system daemon like Docker's; that
requires two more things to be true:

```bash
loginctl show-user $USER | grep Linger              # should say Linger=yes
systemctl --user is-enabled podman-restart.service   # should say "enabled"
```

If either isn't set: `sudo loginctl enable-linger $USER` and
`systemctl --user enable podman-restart.service`.

For a setup that doesn't depend on getting both of those right, use
the **Quadlet** unit at [`deploy/caciarabot.container`](deploy/caciarabot.container)
instead — systemd manages the container directly (no linger/
podman-restart dependency at all). Install instructions are in the
file's header comment.

### Fast local iteration

For active development, use the `dev` overlay instead of rebuilding
the image on every code change. It builds the `dev` target (an
editable install) and bind-mounts `./app` and `./locales` over the
same paths inside the container, so a plain restart — no rebuild —
picks up source edits:

```bash
podman compose -f compose.yaml -f compose.dev.yaml up -d --build
# edit app/caciarabot/...
podman compose -f compose.yaml -f compose.dev.yaml restart
podman compose -f compose.yaml -f compose.dev.yaml logs -f
```

The default `podman compose up -d` (no overlay) always uses the
production target: a non-editable wheel install with no source bind
mount, closer to what you'd actually run in the group. This is pinned
explicitly via `build.target: runtime` in `compose.yaml` — without it,
an unpinned build defaults to the *last* stage in `Containerfile`
(`dev`), which some compose providers pick up differently than others.
If you ever see `No module named caciarabot.main` in the logs, rebuild
with `podman compose build --no-cache` — that's a stale image built
from the wrong stage, not a code bug.

The `dev` overlay still runs as UID **1000** (`caciarabot` user); only
the production `runtime` target uses Distroless UID 65532.

## Ambient behaviors (optional, off by default)

Two mechanisms independent of the word/phrase trigger system, both
configured in `.env`:

### Emoji reactions

```bash
CACIARABOT_EMOJI_REACTIONS_ENABLED=true
CACIARABOT_EMOJI_REACTION_PROBABILITY=0.33
CACIARABOT_EMOJI_REACTION_POOL=😁,😢,😡,🤣,👍,👎,🤡
```

On any ordinary group message, roll this probability to tap a random
emoji from the pool onto it — Telegram's native tap-to-react badge
(`setMessageReaction`), not a reply message. Telegram only accepts a
fixed set of emoji here; the pool is validated against that
set at config load time (`app/caciarabot/config/allowed_reactions.py`),
so a typo fails `caciarabot-validate` instead of erroring against the
live API.

### LLM replies, daily thought, and cited replies (requires an LLM API key)

```bash
CACIARABOT_LLM_ENABLED=true
CACIARABOT_LLM_MODEL=gemini-3.1-flash-lite
CACIARABOT_LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai
CACIARABOT_LLM_DRY_RUN=false
CACIARABOT_LLM_REPLY_PROBABILITY=0.1
CACIARABOT_LLM_DAILY_THOUGHT_ENABLED=true
CACIARABOT_LLM_DAILY_THOUGHT_TIME=09:00
CACIARABOT_LLM_CITED_REPLY_ENABLED=true
```

Set `LLM_API_KEY` in `.env` (`GEMINI_API_KEY`, the older name, still works
while the base URL is Gemini's). For Gemini, get a key free at
[aistudio.google.com](https://aistudio.google.com/apikey) — a couple
of calls a day comfortably fits inside the free tier, though free
quota is best-effort and can change. The bot fails to start if
`CACIARABOT_LLM_ENABLED` is true and the key is missing.

The bot talks to the model through the OpenAI chat-completions format
(`/chat/completions`, a system message plus one user message), which
Gemini, OpenAI, OpenRouter, Ollama and Anthropic's compatibility layer
all accept. Gemini is the default only because its endpoint is the
default `CACIARABOT_LLM_BASE_URL`. To move to another provider, change
the base URL, `LLM_API_KEY` and `CACIARABOT_LLM_MODEL`, then
`./deploy/update.sh`, and watch a `CACIARABOT_LLM_DRY_RUN=true` run
first. Known limits: the request sends `max_tokens`, which OpenAI's
newest reasoning models reject in favour of `max_completion_tokens`, and
Gemini's OpenAI endpoint is documented by Google as beta.

- **Reply**: on any group message that didn't already get a word-trigger
  reaction, roll `CACIARABOT_LLM_REPLY_PROBABILITY`; if it hits, a random prompt is
  picked from `config/prompts/replies/*.txt` and sent to Gemini
  along with *only that one message's text* — no stored conversation
  history — and the response is sent back as a normal text reply.
- **Daily thought**: an in-process scheduler (not a host cron job —
  this is one long-running container/process, so a background asyncio
  loop needs no extra infrastructure) wakes up once a day at
  `CACIARABOT_LLM_DAILY_THOUGHT_TIME` (in `CACIARABOT_TIMEZONE`), picks a random
  prompt from `config/prompts/daily/*.txt`, generates a short
  unprompted message, and posts it to every chat the bot has seen.
  The pool covers a deliberately wide mood range — deadpan, warm,
  enthusiastic, grandiose, bewildered, conspiratorial, plus fabricated
  "what happened to me last night" stories. Mood and *depth* are picked
  independently: `config/prompts/daily_depth/*.txt` controls length and
  development (a blunt one-liner, an unfinished fragment, the normal two
  or three sentences, or a longer thought that actually goes somewhere),
  and `config/prompts/daily_style/*.txt` controls *diction* — literal and
  image-free, colloquial chat Italian, flat technical register, or plain
  prose. Diction is its own dimension because mood instructions alone did
  not stop the model sliding into the same lyrical register every
  morning; the style pool also carries the shared ban on its favourite
  crutch imagery. The three pools multiply — 14 moods x 4 depths x
  4 dictions.
  Selection is not plain random: each pick is recorded in
  `prompt_history` and recent ones are excluded, so the same mood can't
  come round again for several days.
- **Fallback when the model is unavailable**: the daily thought is a
  single API call, so a 429 on a free-tier key (or a timeout, or an
  empty candidate) would otherwise cost the whole day's post. Rather
  than retry — which spends more quota against a key that has most
  likely just run out of it — the bot falls back to
  `config/fallback/daily.txt`, a hand-written Italian corpus of its own
  lines, optionally closed with one from `daily_tail.txt`. No network
  call, no cost, and the same no-repeat rotation as the prompt pools, so
  a run of bad days doesn't repeat itself either. Logged as
  `daily_thought_fallback_used`.
- **Wikipedia rabbit hole**: `CACIARABOT_LLM_DAILY_LINK_PROBABILITY` (default
  `0.2`) of daily posts instead comment on a genuinely random Wikipedia
  article and link it, using `config/prompts/daily_link/*.txt`.
  Language is picked at random from `CACIARABOT_LLM_DAILY_LINK_LANGUAGES`
  (default `["it","en"]`); English articles still get Italian
  commentary. Very short stub articles are skipped (up to 3 attempts),
  and any failure — lost roll, fetch error, empty generation — falls
  back to a normal daily thought, so a bad Wikipedia day never costs
  the post. No dedup table: with millions of articles a repeat is
  vanishingly unlikely, so tracking them would be complexity for
  nothing.
- **Daily link digest**: at `CACIARABOT_DIGEST_TIME` the bot fetches
  candidates from Hacker News and GitHub trending, picks one it hasn't
  sent before, and posts it with a comment from
  `config/prompts/digest/*.txt`.
- **Digest fallback**: if the comment generation fails after a link was
  already picked, deduplicated and language-checked, the link is still
  posted with a line from `config/fallback/digest.txt` instead of the
  whole day being skipped. Those lines say nothing about the link's
  content (the bot never read it), so they work for a tech repo and a
  Wikipedia article alike. No retry, same reasoning as the daily
  thought. Logged as `digest_fallback_used`.
- **Weekend digest**: on Saturday and Sunday (bot timezone) the digest
  posts a random non-technical Wikipedia article instead, and uses its
  own prompt pool, `config/prompts/digest_weekend/*.txt`, rather than
  the tech one. The tech prompts tell the model it reads CS feeds and
  must state something technically true and non-obvious; handed a
  150-character Wikipedia stub, that produced invented facts and
  `package.json` jokes about a county sheriff. The weekend prompts
  instead confine the model to the excerpt and forbid implying outcomes
  or quality the excerpt doesn't state. The pool is chosen by the
  candidate's source, not the weekday, so a prompt always matches its
  content; an empty pool falls back to the tech one rather than losing
  the day.
- **English-only targets** (`CACIARABOT_DIGEST_ENGLISH_ONLY`, default
  `true`): the group reads Italian and English, so a Chinese README or a
  French blog post is noise. Two stages, cheapest first. The whole pool
  is filtered on the title and description the source already supplied —
  free, no extra request, and on a normal day it removes two or three
  GitHub-trending repos whose description is entirely Chinese. Only the
  *picked* link is then fetched and checked, because verifying fifty
  candidates to post one would be fifty requests a day; a rejection
  drops that link and draws again, up to 5 times.
  For a GitHub repo the check reads its raw README rather than the repo
  page: github.com serves `<html lang="en">` on every page it renders,
  including repos written entirely in Chinese, so checking the rendered
  page would wave through precisely what this is for. Elsewhere the
  page's declared `lang` decides, falling back to an English-stopword
  ratio over the visible text. A page that gives no usable evidence (a
  JavaScript shell, a three-line README) is *accepted* — rejecting on
  missing evidence would quietly thin the pool for no gain. Logged as
  `digest_language_filtered` and `digest_language_rejected`.
- **Cited reply**: when someone directly addresses the bot — types its
  `@username` in text, or uses Telegram's native reply feature on one
  of the bot's own earlier messages — it *always* replies (no
  probability roll; a direct address going unanswered reads as broken,
  not restrained). Detection uses Telegram's message entities (exact
  `@mention` spans), not a raw text search, so it can't be fooled by
  the username appearing as a substring of something else. A random
  prompt is picked from `config/prompts/cited/*.txt`; if the citation
  was a reply to the bot's own message, that earlier message is
  included as context so the reply can actually address it. This
  takes priority over word triggers and the ambient reply for that
  message — no double-reply.
- Add more variety by dropping additional `.txt` files into any
  `prompts/` subfolder — one prompt per file, picked at random each
  time. No JSON structure needed, it's just prose.
- **`dryRun: true`**: still makes the real Gemini call (so you can
  iterate on prompts/probability and see actual output), but logs the
  generated text (`llm_reply_dry_run` / `daily_thought_dry_run` /
  `llm_cited_reply_dry_run` events) instead of sending it to Telegram.
  Use this to test the feature without spamming a real group.
- Model default is `gemini-3.1-flash-lite`; free-tier quota varies by
  model and can be `0` for some (confirmed live against a real key:
  `gemini-2.0-flash` was quota-0, `gemini-2.5-flash-lite` is retired
  for new users, `gemini-3.1-flash-lite` and `gemini-flash-lite-latest`
  both worked) — if you hit `429 RESOURCE_EXHAUSTED` with a real
  quota-exceeded message, try a different model name here.

## Commands

```text
/help                          - list available commands
/status                        - show sleep state, passive reactions, activity, category count
/stats                         - message/trigger/reaction counters, top 3 triggers, and the
                                 measured rate of spontaneous replies, replies when addressed
                                 and emoji reactions as a percentage of messages
/categories                    - list categories and their per-chat enabled/disabled state
/categories enable <name>      - re-enable a category in this chat (admin only)
/categories disable <name>     - disable a category in this chat (admin only)
/sleep                         - stop all passive/ambient reactions in this chat (admin only)
/wake                          - resume them (admin only)
/reload                        - hot-reload JSONC/JSONL config + prompt pools (admin only)
```

Command names stay in English regardless of locale; only their text
output is localized (Italian by default).

**Admin-only commands**: authorized if the sender is a Telegram admin/
creator of that group, *or* matches `CACIARABOT_OWNER_ID` in `.env`
(bypasses the per-chat admin check everywhere — set it to your own
numeric Telegram user ID, never a username). A non-admin gets
`permission.denied`; the check is a live `getChatMember` call, no
local cache, so a promotion/demotion in Telegram takes effect on the
sender's very next command.

**Sleep is per-chat and total**: while asleep, word triggers, emoji
reactions, the ambient LLM reply, cited-reply, and "segreto" all stop
firing, and that chat is excluded from the daily-thought and digest
broadcasts too — commands (including `/wake`) always keep working
regardless. State persists in SQLite (`chat_settings.awake`), survives
a restart.

**Categories** only gate word/phrase triggers from your JSONL packs
(the only thing with a `category` field) — they don't affect emoji
reactions, the LLM features, or the digest.

**`/reload`** re-parses `normalization.jsonc`, `limits.jsonc`, every
reaction pack, every prompt pool, and the fallback corpus, and swaps
them in only
if the whole set validates — a bad JSONL line reports the same
`file:line` diagnostic as `caciarabot-validate` and leaves the running
config untouched, no restart needed either way.

## Privacy

CaciaraBot does not archive conversation content. Messages are
normalized and evaluated against triggers in memory, aggregate
counters are updated, and the message body is discarded. No full
message text is logged or persisted by default.

The `segreto` feature keeps a roster of who has posted (display names
only, no message content) because the Bot API cannot list a group's
membership. Those names are never written to the log: the events say
how many people a secret was about, not which ones.

**Exception**: if `CACIARABOT_LLM_ENABLED` is true, the LLM reply feature sends
the *single message text that triggered a reply roll* to Google's
Gemini API over the network — this is the one place message content
leaves the machine. It is not stored locally either way, and no
conversation history is sent, only that one message. If this is a
concern, leave `CACIARABOT_LLM_ENABLED` unset (the default).

## Development

```bash
uv sync
uv run pytest          # includes coverage for app/caciarabot
uv run caciarabot-validate
uv run caciarabot   # requires TELEGRAM_BOT_TOKEN in the environment
```

Repository layout: `app/caciarabot/` (Telegram transport, matching
engine, normalization, storage, config loading — kept as separate
layers per the clean-interfaces design in PROMPT.md §43), `config/`
(JSONC/JSONL content), `locales/`, `media/`, `tests/`.

Contributing and agent-oriented notes: [CONTRIBUTING.md](CONTRIBUTING.md),
[AGENT.md](AGENT.md). Report security vulnerabilities privately per
[SECURITY.md](SECURITY.md) (not via public issues).
