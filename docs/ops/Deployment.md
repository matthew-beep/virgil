# Deployment

Dec 1, 2026 · @Matthew Herradura

Status: stub, nothing written. Virgil isn't deployed yet: central runs Postgres, Qdrant and llama-server, but the backend and frontend only run on dev machines. This lists what the doc needs to cover before the first deploy.
Related: Phase 0 "Deployment" in the [Virgil Rebuild Roadmap](../planning/Virgil%20Rebuild%20Roadmap.md) (`deploy.sh`, Virgil's own `docker-compose.yml`, CI/CD deferred), [Migration Process and Schema](../specs/Migration%20Process%20and%20Schema.md) §8 (separate dev database), [Security Cleanup](Security%20Cleanup.md), [MCP Server](../specs/MCP%20Server.md) §9 step 6

## To write

- [ ] **First deploy.** Dockerfiles for the backend (and frontend), Virgil's `docker-compose.yml` on central, `deploy.sh`, Tailscale Serve in front. The "Fix now" items from Security Cleanup first; "Before exposing" isn't needed while it stays tailnet-only.
- [ ] **Dev and prod data split, before the first deploy.** A `virgil_dev` database on the same Postgres, `.env.local` pointed at it. Required, not optional: besides migrations reaching prod early (Migration §8), `jobs.fail_orphaned_jobs()` (`backend/app/jobs.py:372`) assumes it's the only backend, so a dev backend on the shared database marks the server's running jobs failed on every start and every `--reload`.
- [ ] **How dev gets its data.** Empty plus `create_user`, a copy of prod (`pg_dump virgil | psql virgil_dev`, refreshed when stale), or a seed script. Rules: copy prod → dev only, never back; after a copy, `alembic upgrade head` on dev.
- [ ] **Migrations across the two.** Write a migration, run it on `virgil_dev`, test, commit; `deploy.sh` runs it on prod. Dev is the same as prod or ahead.
- [ ] **The update loop.** Push → `ssh central` → `./deploy.sh`. What restarts, the few seconds of downtime, running replies ended as "The backend restarted.", deploying when nothing is running.
- [ ] **Qdrant.** A separate dev collection once RAG (Phase 2) writes vectors.
- [ ] **MCP on central.** Add the tailnet hostname to the DNS-rebinding allow-list in `app/mcp/__init__.py`; a token made on central with `app.scripts.api_tokens`; reconnecting Claude Code to the new URL (MCP Server §9 step 6).
