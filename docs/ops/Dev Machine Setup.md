# Dev Machine Setup

Sep 28, 2026 · @Matthew Herradura

Checklist for getting a new dev machine (or the other one) running against central, plus where the secrets live and how to rotate them. All state lives on central; a dev machine only needs the code, the secrets, and Tailscale.

## Where secrets live

| Secret | Source of truth | Also in |
|---|---|---|
| Postgres password | central: `~/homelab/virgil/.env` → `POSTGRES_PASSWORD` | each dev machine's `.env.local` → inside `DATABASE_URL` |
| Qdrant API key | central: `~/homelab/virgil/.env` → `QDRANT_API_KEY` | each dev machine's `.env.local` → `QDRANT_API_KEY` |
| llama-server key | central: `~/homelab/llama-server/.env` → `LLAMA_API_KEY` (loaded by `env_file:`; enforced since Dec 6, 2026) | each dev machine's `.env.local` → `LLM_API_KEY` |

- Neither `.env` nor `.env.local` is committed (`.gitignore`). The committed `.env.example` / `.env.local.example` leave every secret blank, and the backend refuses to start while a required one is blank or `changeme` (`backend/app/config.py`).
- **Never commit a real value.** If one leaks into git, rotate it (below) — removing it from history isn't enough.
- Postgres ignores `POSTGRES_PASSWORD` after the data volume is first created. It only seeds the password on first init; changing it in `.env` alone does nothing. Rotating means `ALTER`ing it inside Postgres (see "Rotating secrets").

## New dev machine

1. **Tailscale** — installed, logged in, and central reachable:
   ```
   curl -s http://100.91.166.111:6333/        # Qdrant version JSON
   curl -s http://100.91.166.111:8081/health  # {"status":"ok"}
   curl -s "http://100.91.166.111:8084/search?q=test&format=json" | head -c 200   # SearXNG results JSON
   ```
2. **Clone** — `git clone <virgil repo> && cd virgil`
3. **`.env.local`** — copy the template, then fill in the real values from central:
   ```
   cp .env.local.example .env.local
   chmod 600 .env.local
   ssh matt@100.91.166.111 cat ~/homelab/virgil/.env   # read POSTGRES_PASSWORD and QDRANT_API_KEY
   ssh matt@100.91.166.111 cat ~/homelab/llama-server/.env   # read LLAMA_API_KEY
   ```
   Put `POSTGRES_PASSWORD` into `DATABASE_URL` (after `postgres:`), set `QDRANT_API_KEY`, and set `LLM_API_KEY` to the `LLAMA_API_KEY` value. Leave `DEV_USERNAME=matthew` as is (see "Dev user" below).
4. **Backend**, on Python 3.14 (pinned in `backend/.python-version`; the event log needs `uuid.uuid7`, new in 3.14):
   ```
   cd backend
   python3.14 -m venv .venv           # Windows: py -3.14 -m venv .venv
   source .venv/bin/activate          # Windows: .venv\Scripts\activate
   pip install -r requirements.txt
   fastapi dev app/main.py
   ```
5. **Verify** — in another terminal:
   ```
   curl -s localhost:8000/api/health
   # {"llm":"ok","postgres":"ok","qdrant":"ok"}
   ```
   | Status | Meaning |
   |---|---|
   | `unreachable: …` | Network — Tailscale down, or the container isn't running on central |
   | `rejected: InvalidPasswordError` | Password in `DATABASE_URL` doesn't match central |
   | qdrant `HTTP 401`/`403` | `QDRANT_API_KEY` doesn't match central |
   | llm `rejected: LLM_API_KEY doesn't match central` | `LLM_API_KEY` doesn't match `LLAMA_API_KEY` in `~/homelab/llama-server/.env` |
   | Backend won't start: `Fix .env.local before starting: …` | A required secret is blank or still `changeme`; the message names which |
   | Backend won't start: `No user 'matthew' in the database` | The dev user row doesn't exist yet — run `create_user` (see "Dev user") |
   | Backend won't start: connection error | It now needs Postgres at startup to look up the dev user — check Tailscale and central |
6. **Frontend**:
   ```
   cd frontend
   cp .env.local.example .env.local
   npm install
   npm run dev
   ```

## Dev user

There's no login until Phase 6. Instead the backend treats every request as one user, named by `DEV_USERNAME` in the repo-root `.env.local`:

```
DEV_USERNAME=matthew
```

- It's declared in `backend/app/config.py` (`dev_username`) with no default, so the backend refuses to start if it's missing from `.env.local`.
- The name must match a row in the `users` table on central. That row is created **once**, not per machine — the database is shared, so the second machine just uses it. From `backend/` with the venv active:
  ```
  python -m app.scripts.create_user matthew
  ```
- The frontend never sends a user. Who you are is decided on the server, so Phase 6 can replace this with real login without touching the frontend.
- Safe only because Tailscale limits who can reach the backend. Revisit before exposing Virgil beyond the tailnet.

## Running day to day

Two terminals, both from the repo root. Start the backend first — the frontend's health indicator shows it as down until it's up.

**Backend** (http://localhost:8000, check `/api/health`):
```
cd backend
source .venv/bin/activate          # Windows: .venv\Scripts\Activate.ps1
fastapi dev app/main.py
```
Windows, if PowerShell blocks `Activate.ps1` with an execution-policy error: either run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, or skip activating and run `.venv\Scripts\fastapi.exe dev app/main.py`.

**Frontend** (http://localhost:3000):
```
cd frontend
npm run dev
```

- Both reload on save; Ctrl+C stops them.
- The backend reads the repo-root `.env.local`; the frontend reads `frontend/.env.local` (only `NEXT_PUBLIC_*` values, baked in at startup — restart `npm run dev` after changing it). Every frontend value has a matching default in code, so that file only matters if you're pointing somewhere non-default.

## Switching between machines

State is server-side, so there's no database to sync — only uncommitted code. Commit and push (a `wip` branch is fine) before switching, then `git pull` on the other machine. If `requirements.txt` or `package.json` changed, re-run `pip install -r requirements.txt` / `npm install`.

Migrations are applied once, from whichever machine wrote them — the database is shared, so the other machine only needs the files. If new ones came in with the pull, `alembic current` (from `backend/`, venv active) should already show the newest; if it doesn't, `alembic upgrade head`. A "Can't locate revision" error means the database is ahead of this checkout: the migration wasn't pushed from the other machine. See [Migration Process and Schema](../specs/Migration%20Process%20and%20Schema.md) §6.

## Central: compose + `.env`

`~/homelab/virgil/docker-compose.yml` (lives on central only for now; the roadmap moves a compose file into the repo for the containerized deploy):

```yaml
services:
  postgres:
    image: postgres:16
    restart: unless-stopped
    environment:
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:?set POSTGRES_PASSWORD in .env}
      POSTGRES_DB: virgil
    ports:
      - "100.91.166.111:5432:5432"
    volumes:
      - pgdata:/var/lib/postgresql/data
  qdrant:
    image: qdrant/qdrant
    restart: unless-stopped
    environment:
      QDRANT__SERVICE__API_KEY: ${QDRANT_API_KEY:?set QDRANT_API_KEY in .env}
    volumes:
      - qdrant_data:/qdrant/storage
    ports:
      - "100.91.166.111:6333:6333"

volumes:
  pgdata:
  qdrant_data:
```

`~/homelab/virgil/.env` (mode `600`):

```
POSTGRES_PASSWORD=<real value>
QDRANT_API_KEY=<real value>
```

- Ports bind to the Tailscale IP only — not reachable from the LAN or internet.
- Named volumes mean `docker compose down` / `up` keeps data. `docker compose down -v` **deletes it**.
- Port 8082 is Seafile's; the embed llama-server goes on 8083; SearXNG is on 8084.

## Central: SearXNG

Web search for `web_search_agent` ([Web Search Agent](../specs/agents/Web%20Search%20Agent.md) §3). Its own folder, like llama-server, since it's a shared service rather than part of Virgil's stack. Set up Nov 9, 2026.

`~/homelab/searxng/docker-compose.yml`:

```yaml
services:
  searxng:
    image: searxng/searxng:2026.11.9-57ff753ad
    restart: unless-stopped
    environment:
      SEARXNG_SECRET: ${SEARXNG_SECRET:?set SEARXNG_SECRET in .env}
    volumes:
      - ./settings.yml:/etc/searxng/settings.yml:ro
    ports:
      - "100.91.166.111:8084:8080"
```

`~/homelab/searxng/settings.yml`:

```yaml
use_default_settings: true   # SearXNG's defaults, overriding only what's below
server:
  limiter: false             # bot protection for public instances; also the only thing that needs Valkey/Redis
  public_instance: false
search:
  formats: [html, json]      # JSON is off by default: a fresh install answers 403 to format=json
```

`~/homelab/searxng/.env` (mode `600`): `SEARXNG_SECRET=<value>`, generated as in "Rotating secrets". It signs SearXNG's own cookies; Virgil never sends it, and SearXNG refuses to start on the default.

- Check: `curl -s "http://100.91.166.111:8084/search?q=postgres&format=json"` returns 200 with `results`. `unresponsive_engines` lists engines that were blocked or timed out (DuckDuckGo CAPTCHAs now and then).
- Upgrade: change the pinned tag (newest at hub.docker.com/r/searxng/searxng/tags), then `docker compose up -d`.

## SSH into central: garbled pastes

If pasted commands redraw over themselves, with `<` at the start of the line and `^J` for newlines, bash doesn't know the terminal type the Mac sent (newer terminals like Ghostty send their own) and falls back to sideways scrolling. Check with `echo $TERM` on central. For the session: `export TERM=xterm-256color`. Or skip the interactive shell: `ssh matt@100.91.166.111 "cd ~/homelab/searxng && <command>"`.

## Rotating secrets

Generate a value: `python3 -c "import secrets; print(secrets.token_urlsafe(32))"`

**Postgres** (on central, in `~/homelab/virgil`):
1. `docker compose exec postgres psql -U postgres -c '\password postgres'` — prompts for the new password, so it stays out of shell history. (`exec` connects over the container's local socket, which doesn't need the old password.)
2. Update `POSTGRES_PASSWORD` in `.env` so it matches (only used if the volume is ever recreated, but keep them in sync).
3. Update `DATABASE_URL` in `.env.local` on **every** dev machine.

**Qdrant** (on central):
1. Update `QDRANT_API_KEY` in `.env`, then `docker compose up -d` (recreates the container with the new key; data is on the volume).
2. Update `QDRANT_API_KEY` in `.env.local` on **every** dev machine.

**llama-server** (on central, in `~/homelab/llama-server`):
1. Update `LLAMA_API_KEY` in `.env` (mode 600), then `docker compose up -d` (recreates the container; the model is cached on the `llama_models` volume, so it doesn't re-download). Check the GPU is healthy first (`nvidia-smi`).
2. Update `LLM_API_KEY` in `.env.local` on **every** dev machine and restart the backend.
3. Check: `/props` with the old or a wrong key returns 401, with the new key 200 (`/health` stays open, so it proves nothing).

After any of these: `curl localhost:8000/api/health` on each dev machine should be all `ok`.
