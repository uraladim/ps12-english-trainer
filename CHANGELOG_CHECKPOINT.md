# Checkpoint Changelog

## 2026-09-05 12:00 UTC

- **Requested:** Prepare the existing bot for portable 24/7 hosting without changing quiz
  behavior, XP, progression, UI, users, or stored data.
- **Changed:**
  - Added `DB_PATH` configuration with the unchanged default `data/quiz_bot.db`.
  - Kept `BOT_DATABASE_PATH` as a compatibility fallback for existing environments.
  - Confirmed `Database.connect()` creates missing parent directories for mounted paths.
  - Documented `/data/quiz_bot.db` on a persistent volume for production hosting.
  - Kept the existing production command: `uv run python -m telegram_bot`.
  - Added focused configuration and persistent-path tests.
- **Not changed:** SQLite schema/data, long polling, quiz behavior, XP, levels, ranks, UI,
  Replit secrets, or deployment settings. No Docker files were added and nothing was deployed.
- **Tested:**
  - `uv run python -m compileall -q telegram_bot tests` — passed.
  - Focused startup/database/progression/UI/leaderboard tests — 60 passed.
  - `data/quiz_bot.db` was checked read-only before and after testing.

## 2026-09-05 11:56 UTC

- **Requested:** Verify the progression rebalance did not break persisted XP accounting,
  leaderboard ordering, shared level/rank displays, or duplicate-answer protection.
- **Audit result:** Passed. `get_ranking()` orders persisted `users.total_xp` descending,
  refresh handlers query the database again, and leaderboard rows plus the `👤 Ви` block
  use the same central `level_for_xp()` and `rank_for_level()` helpers as Profile and
  Quiz Completion.
- **Changed:** Leaderboard rows now show the exact persisted XP, derived level, and rank.
  Removed display-side XP clamping so leaderboard text cannot replace a persisted value.
  Added a per-user answer lock and a second `current_status == "awaiting"` check so
  concurrent duplicate callbacks cannot award or deduct XP twice.
- **Verified:** Correct `+10`, almost `+5`, wrong `−3`, XP floor `0`, sequential duplicate
  callbacks, concurrent duplicate callbacks, 258/298 XP → Level 3 / `🌱 Новачок`, and
  leaderboard order/position consistency.
- **Tested:**
  - `uv run python -m compileall -q telegram_bot tests` — passed.
  - Focused quiz/database/UI/achievement/leaderboard tests — **57 passed**.
  - Legacy fixed-100-XP and old-rank search — no matches.
  - Live `data/quiz_bot.db` was not used by tests; all database tests use temporary
    in-memory databases.

## 2026-09-05 11:41 UTC

- **Requested:** Rebalance only the derived level/rank progression without changing stored XP, quiz scoring, database schema, or existing user data.
- **Changed:**
  - Added one deterministic 50-level threshold table: levels 1–5 are `0/100/250/450/700` XP, level 10 is `2700`, level 20 is `13200`, level 30 is `33700`, level 40 is `64200`, and level 50 is `105000`.
  - Capped derived levels at 50 while allowing XP above `105000` to remain unchanged.
  - Updated ranks to the requested level bands and icons, including `🏆 Легенда` at level 50.
  - Changed progress percentage, ten-segment bar, and XP remaining to use the actual interval between adjacent thresholds.
  - Added `🏆 Максимальний рівень!` to shared max-level displays and level-up feedback.
  - Kept the combined level/rank notification behavior without duplicate rank blocks.
  - Preserved `+10`, `+5`, `−3`, the XP floor of zero, streaks, achievements, quiz behavior, and database schema.
- **Files changed:**
  - `telegram_bot/progress.py`
  - `telegram_bot/handlers/menu.py`
  - `telegram_bot/handlers/quiz.py`
  - `tests/test_quiz.py`
  - `tests/test_achievements.py`
  - `tests/test_ui_copy.py`
  - `CHANGELOG_CHECKPOINT.md`
  - `RESTORE_INSTRUCTIONS.txt`
  - `ps12_bot_CHECKPOINT.zip`
- **Tested:**
  - `uv run python -m compileall -q telegram_bot tests` — passed.
  - `uv run --with pytest pytest -q tests/test_quiz.py tests/test_ui_copy.py tests/test_achievements.py` — 46 passed.
  - No full audit, E2E, dispatcher replay, or exhaustive suite was run.
- **Database status:** `data/quiz_bot.db` was not reset, migrated, converted, or overwritten. The current file was retained as found, including newer user progress than the prior archive; final backup snapshot SHA-256: `df500fa2d99049a9c759b6f5611c039de0b250282561691b72ee35fada55665e`.
- **Polling status:** The configured `PS-12 English Trainer` workflow was restarted after backup verification and logs `Start polling` plus `Run polling for bot`. The log also contains a few rejected pre-existing stale callback queries; polling remains running.

## 2026-09-05 11:19 UTC

- **Requested:** Finish the interrupted Phase 4.3.3 notification fix, clean up live quiz UI wording/message lifecycle, and preserve the existing scoring, streak, achievements, schema, and user data.
- **Completed:**
  - Combined simultaneous level/rank changes into one `🎉 НОВИЙ РІВЕНЬ!` block with the new rank, threshold XP, and next-level target.
  - Suppressed rank text when a level changes without a rank change; removed the former duplicate `🎖 НОВИЙ РАНГ!` block.
  - Standardized both typed and multiple-choice question directions to `Переклади українською` / `Переклади англійською`.
  - Shortened active-question finish buttons to `❌ Завершити` while preserving `quiz:cancel`.
  - Routed feedback and next-question rendering through the existing safe single-screen presenter and preserved replacement message IDs after edit failures.
  - Kept typed-answer and multiple-choice handling, XP deltas, floor, streaks, achievements, rank thresholds, and database schema unchanged.
- **Files changed:**
  - `telegram_bot/handlers/quiz.py`
  - `telegram_bot/quiz.py`
  - `tests/test_quiz.py`
  - `tests/test_ui_copy.py`
  - `CHANGELOG_CHECKPOINT.md`
  - `RESTORE_INSTRUCTIONS.txt`
  - `ps12_bot_CHECKPOINT.zip`
- **Tested:**
  - `uv run python -m compileall -q telegram_bot tests` — passed.
  - `uv run --with pytest pytest -q tests/test_quiz.py tests/test_ui.py tests/test_ui_copy.py` — 43 passed.
  - No full audit, dispatcher replay, heavy end-to-end test, or exhaustive suite was run.
- **Current database status:** `data/quiz_bot.db` was preserved without reset, recreation, migration, or writes; SHA-256 before polling restart: `a007540b941161a43f96e1f7529a111ff6c5214744fc97cc49cae2b00a9be3eb`.
- **Polling status:** The configured `PS-12 English Trainer` workflow is running and logs both `Start polling` and `Run polling for bot`.

## 2026-09-05 10:53 UTC

- **Requested:** Implement Phase 4.3.2 XP penalties and focused profile, completion, and level-up presentation polish without changing the SQLite schema or existing user data.
- **Changed:**
  - Centralized answer deltas at `+10 XP`, `+5 XP`, and `−3 XP` for incorrect answers.
  - Clamped persisted total XP at zero while preserving existing duplicate/stale/inactive answer protections and streak rules.
  - Added per-session earned XP, lost XP, and net XP tracking for the completion screen.
  - Updated incorrect feedback to show the penalty, lost streak, and correct answer.
  - Polished completion output with earned, lost, net, total XP, rank, and next-level progress.
  - Updated the level-up notification to a distinct celebratory presentation that only appears on upward threshold crossings.
  - Compactly combined profile level/rank terminology and updated streak/next-level labels.
  - Updated focused XP, progress, feedback, completion, and UI expectations.
  - Rebuilt `ps12_bot_CHECKPOINT.zip` with the current source, tests, configs, and preserved database.
- **Level behavior:** Levels and ranks remain purely derived from current XP. Because preserving a highest-ever level would require a new persistent field and migration, an XP penalty can lower the displayed level/rank in this phase; no risky schema change was introduced.
- **Files changed:**
  - `telegram_bot/database.py`
  - `telegram_bot/handlers/menu.py`
  - `telegram_bot/handlers/quiz.py`
  - `tests/test_database.py`
  - `tests/test_handlers.py`
  - `tests/test_quiz.py`
  - `tests/test_ui_copy.py`
  - `CHANGELOG_CHECKPOINT.md`
  - `RESTORE_INSTRUCTIONS.txt`
  - `ps12_bot_CHECKPOINT.zip`
- **Tested:**
  - `uv run python -m compileall -q telegram_bot tests` — passed.
  - Focused Phase 4.3.2 tests — 27 passed, 28 deselected.
  - No full suite, dispatcher replay, audit, or heavy end-to-end test was run.
- **Current database status:** `data/quiz_bot.db` was preserved and not reset, recreated, migrated, or modified.
- **Next recommended step:** Perform the updated XP and level smoke test from `RESTORE_INSTRUCTIONS.txt`.

## 2026-09-05 10:45 Europe/Kyiv

- **Requested:** Apply Phase 4.3.1 small UI polish only while preserving quiz behavior, XP, streaks, levels, achievements, callbacks, database schema, and user data.
- **Changed:**
  - Simplified the Ranking screen to medal positions, user, XP, useful rank labels, and a compact current-user summary.
  - Kept zero-XP leaderboard rows minimal and preserved ranking order/calculation.
  - Refined the quiz setup recommendation text without changing its three-step flow, buttons, or callback data.
  - Polished directional question copy and kept answer buttons/validation unchanged.
  - Made Profile and quiz completion level/rank terminology consistent.
  - Updated focused UI/text expectations only.
  - Rebuilt `ps12_bot_CHECKPOINT.zip` with the current source, tests, configs, and preserved database.
- **Files changed:**
  - `telegram_bot/handlers/menu.py`
  - `telegram_bot/handlers/quiz.py`
  - `tests/test_ui_copy.py`
  - `tests/test_handlers.py`
  - `tests/test_quiz.py`
  - `CHANGELOG_CHECKPOINT.md`
  - `RESTORE_INSTRUCTIONS.txt`
  - `ps12_bot_CHECKPOINT.zip`
- **Tested:**
  - `uv run python -m compileall -q telegram_bot tests` — passed.
  - Focused UI/text tests — 8 passed, 39 deselected.
  - No full suite, dispatcher replay, audit, or heavy end-to-end test was run.
- **Current database status:** `data/quiz_bot.db` was preserved and not reset, recreated, migrated, or modified.
- **Next recommended step:** Perform the updated UI smoke test from `RESTORE_INSTRUCTIONS.txt`.

## 2026-09-05 10:30 Europe/Kyiv

- **Requested:** Implement Phase 4.3 levels, ranks, level-up notifications, and updated achievements while preserving existing quiz, XP, streak, ranking, UI navigation, database, and user data behavior.
- **Changed:**
  - Added derived rank mapping for levels 1–51+ without adding database columns.
  - Added rank display to Profile and Ranking.
  - Added one-time level-up and rank-up feedback when XP crosses a boundary.
  - Updated achievements to the requested 10 XP, best-streak, and learned-word thresholds.
  - Preserved existing streak milestone messages without duplicating them as achievement notifications.
  - Updated focused coverage for rank boundaries, profile/ranking output, level/rank transitions, achievement thresholds, and notification de-duplication.
  - Rebuilt `ps12_bot_CHECKPOINT.zip` with current source, tests, configs, and the preserved database.
- **Files changed:**
  - `telegram_bot/progress.py`
  - `telegram_bot/achievements.py`
  - `telegram_bot/handlers/menu.py`
  - `telegram_bot/handlers/quiz.py`
  - `tests/test_achievements.py`
  - `tests/test_quiz.py`
  - `CHANGELOG_CHECKPOINT.md`
  - `RESTORE_INSTRUCTIONS.txt`
  - `ps12_bot_CHECKPOINT.zip`
- **Tested:**
  - `uv run python -m compileall -q telegram_bot tests` — passed.
  - Focused Phase 4.3 tests — 8 passed.
  - No full audit, dispatcher replay, full suite, or heavy end-to-end test was run.
- **Current database status:** `data/quiz_bot.db` was preserved and not reset, recreated, migrated, or modified.
- **Next recommended step:** Perform the Phase 4.3 smoke test from `RESTORE_INSTRUCTIONS.txt`.

## 2026-09-05 10:20 Europe/Kyiv

- **Requested:** Diagnose Telegram startup/runtime only without changing features, schema, or user data.
- **Checked:**
  - `BOT_TOKEN` and `ADMIN_ID` exist in Replit Secrets and load with the expected types.
  - `pyproject.toml` exposes `quiz-bot = "telegram_bot.main:run"`.
  - `python -m telegram_bot` imports and reaches the same `telegram_bot.main:run` entry point.
  - The configured production workflow uses the exact command `uv run python -m telegram_bot`.
  - `uv sync --locked` completed successfully.
  - No duplicate polling process was running.
- **Issue and fix:**
  - The `PS-12 English Trainer` workflow was stopped/not started; no source or database fix was required.
  - Restarted the existing polling workflow.
- **Runtime confirmation:**
  - `INFO:aiogram.dispatcher:Start polling`
  - `INFO:aiogram.dispatcher:Run polling for bot @ps12_trainer_bot id=8888673773 - 'PS-12 English Trainer'`
- **Files changed:**
  - `CHANGELOG_CHECKPOINT.md`
  - `ps12_bot_CHECKPOINT.zip`
- **Current database status:** `data/quiz_bot.db` was preserved and its checksum remained unchanged.
- **Next recommended step:** Keep only the configured `PS-12 English Trainer` workflow running for this bot token.

## 2026-09-05 09:15 Europe/Kyiv

- **Requested:** Add a lightweight, backward-compatible Achievements system while preserving quiz rules and user data.
- **Changed:**
  - Derived achievements from existing XP, correct-answer, best-streak, and learned-word statistics; no database schema change was made.
  - Added compact unlocked-achievement display to `👤 Мій профіль`.
  - Added one-time transition-based achievement notifications after an answer, without storing duplicate notification state.
  - Added focused achievement and profile coverage.
  - Rebuilt `ps12_bot_CHECKPOINT.zip` with the preserved database and current source.
- **Files changed:**
  - `telegram_bot/achievements.py`
  - `telegram_bot/handlers/menu.py`
  - `telegram_bot/handlers/quiz.py`
  - `tests/test_achievements.py`
  - `tests/test_quiz.py`
  - `CHANGELOG_CHECKPOINT.md`
  - `RESTORE_INSTRUCTIONS.txt`
  - `ps12_bot_CHECKPOINT.zip`
- **Tested:**
  - `uv run python -m compileall -q telegram_bot tests` — passed.
  - Focused achievement/profile/quiz tests — 4 passed.
  - No full audit, dispatcher replay, full suite, or heavy end-to-end test was run.
- **Current database status:** `data/quiz_bot.db` was preserved and not reset, recreated, migrated, or modified.
- **Next recommended step:** Perform the basic Telegram smoke test from `RESTORE_INSTRUCTIONS.txt`.

## 2026-09-05 09:00 Europe/Kyiv

- **Requested:** Complete the unfinished XP feedback fix without changing XP awarding or user data.
- **Changed:**
  - Added `✨ XP: +10` feedback for correct quiz answers.
  - Added `✨ XP: +5` feedback for almost-correct quiz answers.
  - Rebuilt `ps12_bot_CHECKPOINT.zip` with the preserved project database and current source.
- **Files changed:**
  - `telegram_bot/handlers/quiz.py`
  - `tests/test_quiz.py`
  - `CHANGELOG_CHECKPOINT.md`
  - `RESTORE_INSTRUCTIONS.txt`
  - `ps12_bot_CHECKPOINT.zip`
- **Tested:**
  - `uv run python -m compileall -q telegram_bot tests` — passed.
  - Focused quiz feedback tests — passed.
  - No full audit, full suite, or heavy end-to-end test was run.
- **Current database status:** `data/quiz_bot.db` was preserved and not reset, recreated, migrated, or modified.
- **Next recommended step:** Perform the basic Telegram smoke test from `RESTORE_INSTRUCTIONS.txt`.

## 2026-09-05 08:50 Europe/Kyiv

- **Requested:** Polish only the visual UI and Ukrainian text of the current PS-12 English Trainer.
- **Changed:**
  - Tightened Profile spacing and labels while keeping the 10-segment progress bar and all requested statistics.
  - Simplified Ranking heading and out-of-Top-10 position text while preserving Top 10 and `(Ви)` behavior.
  - Shortened quiz setup mode, question-count, set-selection, and completion buttons.
  - Refined Word Sets navigation and count text.
  - Improved Admin panel wording and the new-set button label.
  - Replaced `RESTORE_INSTRUCTIONS.txt` with concise secret-free restore, verification, startup, smoke-test, and troubleshooting steps.
- **Files changed:**
  - `telegram_bot/handlers/menu.py`
  - `telegram_bot/handlers/quiz.py`
  - `telegram_bot/handlers/sets.py`
  - `telegram_bot/keyboards.py`
  - `telegram_bot/quiz.py`
  - `tests/test_ui_copy.py`
  - `CHANGELOG_CHECKPOINT.md`
  - `RESTORE_INSTRUCTIONS.txt`
  - `ps12_bot_CHECKPOINT.zip`
- **Tested:**
  - `uv run python -m compileall -q telegram_bot tests` — passed.
  - `uv run --with pytest pytest -q tests/test_ui.py tests/test_ui_copy.py` — 6 passed.
  - No full dispatcher replay, full audit, or heavy end-to-end test was run.
- **Known unfinished items:** Manual Telegram visual smoke testing remains recommended.
- **Current test status:** Focused UI tests pass.
- **Current database status:** `data/quiz_bot.db` was preserved and not reset, recreated, migrated, or modified.
- **Next recommended step:** Perform the basic Telegram smoke test from `RESTORE_INSTRUCTIONS.txt`.

## 2026-09-05 08:40 Europe/Kyiv

- **Requested:** Fix only the Telegram single-screen UI behavior without changing quiz scoring, XP, streaks, database schema, or user data.
- **Changed:**
  - Made the shared UI presenter reuse the remembered bot message, delete the triggering reply-keyboard message best-effort, and fall back to a new remembered message when Telegram rejects an edit.
  - Made `TelegramBadRequest` during UI send/edit/delete operations non-fatal.
  - Routed Profile, Ranking, Sets, Quiz setup, Main Menu, and Admin message flows through the Bot-aware replacement path.
  - Replaced quiz transitions that previously edited one message and sent a second Main Menu message with a single-screen update.
  - Added focused tests for reuse, fallback, and best-effort deletion.
- **Files changed:**
  - `telegram_bot/ui.py`
  - `telegram_bot/handlers/menu.py`
  - `telegram_bot/handlers/sets.py`
  - `telegram_bot/handlers/quiz.py`
  - `tests/test_ui.py`
  - `CHANGELOG_CHECKPOINT.md`
- **Tested:**
  - `uv run python -m compileall -q telegram_bot tests` — passed.
  - `uv run --with pytest pytest -q tests/test_ui.py` — 3 passed.
  - Replit workflow restart — passed; logs report `Start polling` and `Run polling`.
  - No full dispatcher replay, end-to-end test, or full audit was run.
- **Known unfinished items:** Manual Telegram verification is still required for the five-step flow below.
- **Current test status:** Focused UI tests pass; the broader suite was intentionally not rerun.
- **Current database status:** `data/quiz_bot.db` was not opened for writes and was not reset, recreated, migrated, or modified.
- **Next recommended step:** Run the five manual Telegram checks listed in the task report.

## 2026-09-05 08:35 Europe/Kyiv

- **Requested:** Set up the imported PS-12 English Trainer project in Replit using small, safe steps while preserving the existing database and source structure.
- **Changed:**
  - Installed the locked Python dependencies with `uv sync`.
  - Fixed one unmatched parenthesis in `telegram_bot/handlers/sets.py`, which prevented Python compilation and bot startup.
  - Confirmed the existing `PS-12 English Trainer` workflow starts the bot and logs `Start polling`.
  - Updated the backup filename reference in `RESTORE_INSTRUCTIONS.txt`.
- **Files changed:**
  - `telegram_bot/handlers/sets.py`
  - `RESTORE_INSTRUCTIONS.txt`
  - `CHANGELOG_CHECKPOINT.md`
  - `ps12_bot_CHECKPOINT.zip`
- **Tested:**
  - `uv run python -m compileall -q telegram_bot tests` — passed.
  - `uv run --with pytest pytest -q` — 45 passed, 6 failed due to existing profile/ranking expectation mismatches; no test changes were made.
  - Replit workflow startup — passed; workflow is running and reports `Start polling`.
  - `ps12_bot_CHECKPOINT.zip` — recreated without secrets, caches, generated files, internal `.local` state, or older ZIPs; `unzip -t` passed.
- **Known unfinished items:**
  - Reconcile the six existing unit-test expectation mismatches in profile/ranking and dispatcher smoke coverage.
  - No end-to-end Telegram interaction test was run.
- **Current test status:** Syntax compilation passes. Unit suite is partially passing: 45 passed, 6 failed.
- **Current database status:** `data/quiz_bot.db` was preserved and not reset, recreated, migrated, or modified.
- **Next recommended step:** Review the six failing unit tests and decide whether the current UI behavior or the older test expectations are authoritative before making any further code changes.