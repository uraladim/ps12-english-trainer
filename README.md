# English-Ukrainian Quiz Bot

A Telegram bot for a university group. It uses [aiogram 3](https://docs.aiogram.dev/),
stores vocabulary and user profiles in SQLite through `aiosqlite`, and currently provides
the bilingual menu, profiles, and administrator vocabulary management.

## Setup

1. Install the Python dependencies:

   ```bash
   uv sync
   ```

2. Set both values in Replit Secrets (or your local environment). Copy `.env.example` as a
   reference, but never commit the real values:

   ```bash
   export BOT_TOKEN="your-token-from-botfather"
   export ADMIN_ID="your-numeric-telegram-user-id"
   ```

3. Start the bot:

   ```bash
   uv run python -m telegram_bot
   ```

   Or use the project command:

   ```bash
   uv run quiz-bot
   ```

The bot uses long polling, so it must remain running to receive Telegram updates.

## Phase 2 features

- Every interacting user is registered or refreshed in SQLite.
- `/start` displays the Ukrainian main menu.
- `/id` returns the current user's numeric Telegram ID.
- `/admin` is restricted to `ADMIN_ID`.
- Admins can create vocabulary sets, paste bulk word pairs, preview parsing problems and
  duplicates, add words, rename sets, browse words, delete individual words, and delete
  complete sets after confirmation.
- Users can browse available sets and view their words.
- Profiles read real persisted values for XP, answers, accuracy, and streaks. Quiz scoring,
  rankings, and XP rewards remain intentionally deferred to Phase 3.
- Individual quizzes support set selection, 5/10/15/20 questions, mixed or directional modes,
  multiple choice, text answers, alternative answers, near-spelling feedback, and streak
  updates.

SQLite is stored at `data/quiz_bot.db` by default for local development. Production must
provide `DB_PATH` explicitly; on Railway it must be `/data/quiz_bot.db` on a persistent
`/data` volume. Railway startup is rejected when `DB_PATH` is missing or points elsewhere.
The bot never copies a database from another path, resets an existing database, or seeds
backup files. Initialization only creates missing tables/indexes and applies migrations for
missing columns.

## Project structure

```text
telegram_bot/
├── config.py              # Environment-based settings and admin access
├── database.py             # SQLite schema and persistence
├── importer.py             # Bulk vocabulary parsing
├── keyboards.py            # Reply and inline keyboards
├── middleware.py            # Automatic user registration
├── quiz.py                 # Question generation and answer evaluation
├── main.py                # Bot and dispatcher entrypoint
└── handlers/
    ├── admin.py            # Admin FSM and management actions
    ├── common.py           # /id
    ├── menu.py             # Profile and non-quiz menu actions
    ├── quiz.py             # Quiz FSM and answer flow
    ├── sets.py             # User/admin set browsing
    └── start.py            # /start command
```

The `BOT_TOKEN` and `ADMIN_ID` values are never stored in source code. XP is intentionally
not awarded yet; the existing XP column remains available for a later phase.
