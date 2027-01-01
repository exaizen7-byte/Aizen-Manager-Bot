# Aizen Bot € (Phase 1)
1. In @BotFather: /newbot, then /setprivacy -> Disable (needed to learn usernames).
2. `cp .env.example .env`, fill both values (password: letters and digits only).
3. `docker compose up -d --build` (Linux, or Windows with Docker Desktop).
4. Add the bot to a group as admin: ban, delete, pin rights.

Tests: `python -m unittest discover -s tests`
Run one instance only. Tables are created at startup; there are no migrations yet.
