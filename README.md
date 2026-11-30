# clash_app

Web dashboard for the clash bot. The bot reports out to this site, and the site never connects to the bot's PC.

- **Stage 1 (done):** the bot POSTs status to `/api/status/`, and the dashboard at `/` shows the latest report. You need to log in to see it.
- **Stage 2 (next):** you queue actions on the site, and the bot polls for them.
- **Stage 3:** the bot uploads screenshots for display.

## Run locally

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
$env:DEBUG="1"; $env:BOT_TOKEN="local-test-token"
.venv\Scripts\python manage.py migrate
.venv\Scripts\python manage.py createsuperuser
.venv\Scripts\python manage.py runserver
```

Tests: `$env:DEBUG="1"; .venv\Scripts\python manage.py test monitor`

## Deploy on Railway

1. Push this folder to its own GitHub repo.
2. In Railway, create a **New Project → Deploy from GitHub repo** and pick it.
3. Add the **PostgreSQL** database to the project. Railway sets `DATABASE_URL` on the app.
4. On the app service, open **Variables** and set:
   - `SECRET_KEY`: a long random string
   - `BOT_TOKEN`: another long random string that the bot will send
   - `DJANGO_ADMIN_USER` / `DJANGO_ADMIN_PASSWORD`: your login, created on deploy
   - `TIME_ZONE` (optional): for example `Australia/Sydney`
   - Postgres variable reference: `DATABASE_URL=${{Postgres.DATABASE_URL}}`, if Railway didn't add it
5. Under **Settings → Networking**, click **Generate Domain**.

`railway.json`'s start command runs the migrations, `ensure_admin` and `collectstatic`, then starts gunicorn.

Random string helper: `python -c "import secrets; print(secrets.token_urlsafe(40))"`

## Connect the bot

In the `clash` folder, create `remote.json` (this file is gitignored):

```json
{"url": "https://<your-app>.up.railway.app", "token": "<BOT_TOKEN>"}
```

While it waits, the bot reports about once a minute. It also reports after each control panel action and each time the main loop picks its next job.
