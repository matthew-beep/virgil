# Security Cleanup

Sep 28, 2026 · @Matthew Herradura

Known security gaps in Virgil and the central setup, and what to clean up before anything is reachable beyond the tailnet. Today everything sits behind Tailscale, so none of this is an active leak. It turns into one the moment a port is exposed via Funnel, Cloudflare Tunnel, or router forwarding. **Rule: nothing goes public until the "Fix now" and "Before exposing" sections are done.**

Status key: **Confirmed** = tested. **Likely** = read from docs/config, not verified on central.

## Fix now

### 1. llama-server accepts requests with no API key — Fixed

Tested from the Mac over Tailscale against `100.91.166.111:8081`:

| Request | Result |
|---|---|
| `GET /v1/models`, no key | 200 |
| `GET /props`, no key | 200 |
| `POST /v1/chat/completions`, no key | 200, generated a reply |
| `POST /v1/chat/completions`, `Bearer definitely-wrong` | 200 |

A wrong key being accepted means `--api-key` isn't set on the running server. `LLM Server Baseline.md` recommends it, but it hasn't been applied.

**Re-tested Dec 1, 2026, still open.** With no key and with `Bearer wrong`: `/health`, `/v1/models` and `/props` all 200, and a chat completion with the wrong key 200. After the fix, check with `/props` or a chat completion: llama-server likely leaves `/health` and `/v1/models` open even with a key set, so a 200 there doesn't mean the fix failed.

**Fixed Dec 6, 2026.** The key is `LLAMA_API_KEY` in `~/homelab/llama-server/.env` on central (mode 600), loaded through `env_file: .env` in that compose file; llama-server reads `LLAMA_API_KEY` the same as `--api-key`, so the key isn't in the compose file or the container's command line. Results after: `/props`, `/v1/models` and chat with no key or `Bearer wrong` all 401; with the real key 200; `/health` still 200 without a key (expected). The backend's own client (`app.llm.get_client`) completed a chat with the new key.

- [x] Generate a real key: `python3 -c "import secrets; print(secrets.token_urlsafe(32))"`
- [x] Add the key to llama-server's launch on central, with the value in a mode-`600` `.env` next to it; restart
- [x] Put the same value in `LLM_API_KEY` in each dev machine's `.env.local` (done on the Mac; any other dev machine still on `changeme` will get 401s)
- [x] Verify: the wrong-key `/props` and chat requests return 401. `/api/health` now checks `/props` with the key too, so a wrong key shows as `rejected` (it used llama-server's `/health`, which is open without one)
- [x] Add llama-server to the "Where secrets live" and "Rotating secrets" sections of `Dev Machine Setup.md`

### 2. llama-server binds `0.0.0.0` — Likely

`LLM Server Baseline.md` and `llama-server Tuning Tests.md` both launch it with `--host 0.0.0.0`. Unlike Postgres/Qdrant (bound to `100.91.166.111` in compose), that listens on **every** interface, including the home LAN. Anything on the LAN (guests, IoT devices) can use the model, and with #1 open, without a key.

**Probably already fine (Dec 1, 2026):** llama-server runs in Docker, and `LLM Server Baseline.md` says its published port is bound to the Tailscale IP. Inside a container `0.0.0.0` only means the container's own interfaces; the compose `ports:` line decides who can reach it. Confirm that line starts with `100.91.166.111`, then do the LAN check below.

- [ ] Change to `--host 100.91.166.111` (or, if containerized, bind the published port to the Tailscale IP like the other services)
- [ ] Verify from a LAN-only device (phone with Tailscale off, on home Wi-Fi) that `http://<central LAN IP>:8081/health` does **not** answer
- [ ] Same check for the embed server on 8083 when it lands

### 3. Frontend ships the LLM key to the browser — Fixed

`frontend/app/page.tsx` called llama-server directly with `NEXT_PUBLIC_LLM_API_KEY`. Every `NEXT_PUBLIC_*` value is compiled into the client JS, so anyone who can load the page can read the key and use llama-server directly, skipping the backend. `LLM Server Baseline.md` told you to put the key there.

- [x] Route chat through the backend's `POST /chat` (it already exists, streams NDJSON, owns the system prompt)
- [x] Drop `NEXT_PUBLIC_LLM_URL` / `NEXT_PUBLIC_LLM_API_KEY` from `page.tsx` and `frontend/.env.local.example`; move the `/props` fetch (model name, `n_ctx`) behind a backend endpoint (`GET /model`)
- [x] Remove the `frontend/.env.local` line from `LLM Server Baseline.md`
- [x] Result: only the backend holds `LLM_API_KEY`; the browser only ever talks to the backend

## Before exposing anything outside the tailnet

### 4. Backend has no authentication

`POST /chat` and `GET /health` are open to anyone who can reach port 8000. That's fine for local dev, but it's a free LLM proxy once public, and it gets worse once Phase 4/5 adds homelab tools and mutating actions. Real auth is scheduled for Phase 6.

- [ ] Until Phase 6: access **only** via Tailscale (Tailscale Serve for HTTPS on the tailnet). No Funnel, Cloudflare Tunnel, or port forwarding
- [ ] Phase 6: real auth on every route except a minimal liveness check
- [ ] If an interim public link is ever needed: put it behind Cloudflare Access or Tailscale Funnel + an auth proxy, not the bare app

### 5. `/health` reveals internal details

It reports per-dependency status and exception class names (`unreachable: ConnectError`, `rejected: InvalidPasswordError`). Useful for debugging, but it tells an unauthenticated caller what's behind the backend and which credentials are wrong.

- [ ] Once auth exists: public `/health` returns only up/down; the detailed breakdown moves behind auth

### 6. CORS is hardcoded to the dev origin

`backend/app/main.py` (`CORSMiddleware`) allows `http://localhost:3000` only. It's safe, but deploying to central will break it, and the tempting fix (`["*"]`) is the wrong one.

- [ ] Serve frontend and backend from one origin behind a reverse proxy (`/` → Next, `/api` → FastAPI) and remove CORS entirely, or read allowed origins from config. Never `*`. Every backend route moves under `/api` in 1a to make this possible ([Conversations and Chat](../specs/Conversations%20and%20Chat.md) §2)

### 7. No request limits on `/chat`

Nothing caps message count, message length, or concurrent requests. One client can pin the GPU or send a payload that's huge relative to the context window.

- [ ] Cap total request size / message count in `ChatRequest`
- [ ] Rate-limit per client once there's a notion of a client (Phase 6)

### 8. Model error text passed straight to the client

`backend/app/api/chat.py` (the `APIStatusError` handler) forwards llama-server's error message verbatim in the `error` event. That's handy now, and low risk while the model server is ours, but it's worth trimming to a generic message plus a server-side log once it's public.

## Hygiene

### 9. Postgres superuser used by the app

`DATABASE_URL` connects as `postgres`, the superuser. A SQL injection or a bad tool call would get full control of the database server.

- [ ] Phase 1a: create a `virgil` role owning only the `virgil` database; migrations can use a separate role if needed

### 10. UFW not verified for the Virgil ports — open roadmap item

The Phase 0 roadmap still has "Verify UFW isn't blocking the new ports on `tailscale0`" unchecked. Also verify the reverse: nothing on 5432 / 6333 / 8081 / 8083 / 8084 is reachable from the LAN. Note that Docker-published ports bypass UFW, so the Tailscale-IP binding is what actually protects Postgres/Qdrant/SearXNG.

- [ ] From a LAN-only device: 5432, 6333, 8081, 8083, 8084 on central's LAN IP all refuse
- [ ] From a tailnet device: all five answer (8084, SearXNG, confirmed from the Mac Nov 9, 2026)

### 11. Default `changeme` values in templates — Fixed

`.env.example` uses `changeme` for every secret. That's fine as a template, but `LLM_API_KEY=changeme` survived into this Mac's real `.env.local` until #1 was fixed on Dec 6, 2026.

- [x] Change the templates to empty values (`LLM_API_KEY=`) so a missed copy fails loudly instead of running with a guessable secret
- [x] Have the backend refuse to start if any secret equals `changeme`: `Settings` in `backend/app/config.py` rejects a blank or `changeme` `LLM_API_KEY`, `QDRANT_API_KEY` or `DATABASE_URL` password, and `changeme` in any other setting, naming each one without printing values (Dec 6, 2026; `tests/test_config.py`). On central, compose's `${…:?}` guards already refuse a blank `POSTGRES_PASSWORD` / `QDRANT_API_KEY`

### 12. Unpinned dependencies — Fixed

`backend/requirements.txt` had no versions, so a rebuild on central could pull a different (or compromised) release than the one tested. The frontend is pinned via `package-lock.json`.

- [x] Pin backend deps: `requirements.txt` pinned to what's installed and tested (Nov 30, 2026, `ac26333`)
- [ ] Run `npm audit` / `pip-audit` occasionally

### 13. SSH host key for central not trusted on the Mac

`ssh matt@100.91.166.111` fails from this Mac with "Host key verification failed." Accept the key once, by hand, after checking its fingerprint against central (`ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` on central). Don't disable `StrictHostKeyChecking` to work around it.

- [ ] Verify the fingerprint and add central to `known_hosts`

## Checked and fine

- **No secrets in git history.** Only `.env.example` / `.env.local.example` templates are tracked; `.env` / `.env.local` are gitignored (the root `.gitignore` covers `frontend/` too)
- **Postgres and Qdrant** bind to the Tailscale IP only; Qdrant requires an API key and `/health` makes an authenticated call
- **Backend owns the system prompt.** `ChatMessage.role` only allows `user` / `assistant`, so clients can't inject a `system` message
- **Markdown rendering.** `react-markdown` without `rehype-raw` escapes raw HTML in model output, so no XSS through replies
- **Secrets on central** live in a mode-`600` `.env`; the rotation steps are documented in `Dev Machine Setup.md`
