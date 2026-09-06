# English-Ukrainian Quiz Bot

An aiogram 3 Telegram bot that will host English-Ukrainian quizzes for a university group.

## Run & Operate

- `uv sync` — install Python dependencies
- `uv run python -m telegram_bot` — run the bot
- `uv run quiz-bot` — run the bot through the project script
- Replit Run workflow: `PS-12 English Trainer` (`uv run python -m telegram_bot`)
- Required secrets: `BOT_TOKEN` — Telegram Bot API token; `ADMIN_ID` — numeric Telegram
  user ID allowed to use `/admin`

## Stack

- Python 3.13+
- aiogram 3
- aiosqlite + SQLite
- Long polling

## Where things live

- `telegram_bot/main.py` — application entrypoint
- `telegram_bot/config.py` — environment-based configuration
- `telegram_bot/database.py` — persistent SQLite schema and repository
- `telegram_bot/importer.py` — bulk vocabulary parsing and duplicate detection
- `telegram_bot/handlers/admin.py` — admin FSM flows
- `telegram_bot/handlers/sets.py` — user and admin word-set browsing
- `telegram_bot/handlers/start.py` — `/start` command handler
- `pyproject.toml` — Python project metadata and dependencies

## Architecture decisions

- The Telegram token is read only from the `BOT_TOKEN` environment variable.
- The administrator ID is read only from the `ADMIN_ID` environment variable.
- SQLite data lives in `data/quiz_bot.db` by default for local development. Production uses
  only the explicit `DB_PATH` environment variable; Railway requires exactly
  `/data/quiz_bot.db` and refuses to start without it. Existing databases are never copied,
  reset, seeded, or replaced during initialization.
- Handlers are organized with aiogram routers so quiz features can be added without
  putting all commands in the entrypoint.
- Long polling is used for the starter project because it requires no public webhook URL.

## Product

- The `/start` command welcomes users bilingually.
- Users can browse word sets and view their words.
- Admins can manage word sets and import vocabulary in bulk.
- Individual quizzes support set selection, mixed or directional modes, multiple-choice and
  text answers, alternative answers, and streak tracking.
- XP rewards, rankings, and scheduled group quizzes will be added in future iterations.

## User preferences

- Do not hardcode the Telegram bot token or administrator ID.

## Gotchas

- The bot exits with a clear error if `BOT_TOKEN` is missing.
- The bot exits with a clear error if `ADMIN_ID` is missing or not numeric.
- Long polling requires the process to stay running.
- Quiz answers are held in FSM state for the running process; a user can safely restart with
  `/start` to cancel an active quiz.

## Pointers

- See `README.md` for setup and run commands.
