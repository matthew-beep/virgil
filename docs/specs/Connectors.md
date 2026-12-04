# Connectors

Nov 8, 2026 · @Matthew Herradura

Status: `get_credential` built (`app/connectors.py`, Nov 8, 2026), reading `.env.local`; the per-user `connectors` table, encryption and the Settings flow aren't. Not a blocker: the [GitHub Agent](agents/GitHub%20Agent.md) starts on `GITHUB_TOKEN` in `.env.local`, behind the same `get_credential` this spec fills in.
Related: [Agent Loop](Agent%20Loop.md), [Paper and Key](Paper%20and%20Key.md) (the Settings page), Phase 6 in the [Virgil Rebuild Roadmap](../planning/Virgil%20Rebuild%20Roadmap.md) (real accounts)

A connector is one user's link to an outside service: "this user connected GitHub as `matthew-beep`, with this token". Agents' tools use it to act as that user. It replaces tokens in env files, which belong to the server rather than to a user and can only be changed by editing a file and restarting.

## 1. What it covers

- **Per user.** Every connector belongs to a `user_id`, like conversations do. One user per provider for now: one GitHub account each.
- **Set up in Settings.** A Connectors section, with no file edits or restarts.
- **Secrets stay secret.** Stored encrypted; never returned by the API, logged, or put in an event, a `decision_log` row or an error message.
- **Status you can see.** Who it's connected as, what it can do, when it was last used, and whether it's failing or expired.

Not covered yet: signing in with the service (OAuth, §6), more than one account per provider, and sharing a connector between users.

## 2. Storage

A `connectors` table, in its own migration.

| Column | |
|---|---|
| `id` | UUID |
| `user_id` | FK `users.id`, on delete cascade: a removed user's tokens go with them |
| `provider` | `"github"`; later others. Unique together with `user_id` |
| `account` | Who the token is, read from the service when it's saved (GitHub's `/user` → `login`) |
| `secret` | The token, encrypted (§3). `bytea` |
| `details` | JSONB, what the service reports about the token: GitHub's permissions and repository access, as far as its API shows them |
| `expires_at` | If the service says (GitHub sends `github-authentication-token-expiration` on responses) |
| `created_at`, `updated_at`, `last_used_at` | |
| `last_error` | The last failure a tool hit with it ("Bad credentials", "expired"), cleared on the next success |

`last_used_at` and `last_error` are written by tools at most once a minute per connector, so a busy turn doesn't write a row per request.

## 3. Encryption

The token is encrypted in the app with Fernet (`cryptography` package; AES-128-CBC with an HMAC, so tampering is detected). The key is `CONNECTOR_KEY` in `.env.local`, never in the database. A database dump, backup or `SELECT` shows only ciphertext, and leaking one needs both the database and the server's env.

- **Generating the key:** `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`, once per deployment.
- **Rotating it:** `CONNECTOR_KEY` takes a comma-separated list, newest first, read as a `MultiFernet`: it decrypts with any and encrypts with the first. A small script re-encrypts every row, then the old key is dropped.
- **Losing it** makes every stored token unreadable. Users reconnect; nothing else is lost. So the key is backed up alongside the other secrets in central's `.env`.
- **Not pgcrypto:** encrypting in Postgres would send the key to the database with every query, where it can end up in logs.

## 4. API

All under the current user, like the other endpoints. A connector that isn't yours is 404.

| Endpoint | Does |
|---|---|
| `GET /api/connectors` | Every provider Virgil knows, each with its status: not connected, or `account`, `details`, `expires_at`, `last_used_at`, `last_error`. Never the secret |
| `PUT /api/connectors/{provider}` | Body `{"token": "..."}`. Checks it with the service first (GitHub: `GET /user`); a token that doesn't work is 422 with the service's reason, and nothing is saved. Then saves or replaces it |
| `DELETE /api/connectors/{provider}` | Removes it. 204 |

Each change records an event (`connector.connected`, `connector.replaced`, `connector.removed`) with the provider and account, never the token. Phase 6 adds these to the audit table.

## 5. How tools get a token

```python
# app/connectors.py
async def get_credential(provider: str) -> str | None:
    """The current user's token for `provider`, or None if they haven't
    connected it."""
```

- **Who "the current user" is** comes from `request_context.user_id`, which a reply's job copies from the request that started it. Tools never take a user id as an argument, so a model can't ask for someone else's token.
- **Until this is built**, `get_credential("github")` returns `GITHUB_TOKEN` from the settings. The GitHub tools call only `get_credential`, so building connectors changes that one function.
- **After**, the env fallback stays for one user only during development, behind a setting (`CONNECTOR_ENV_FALLBACK`), and is off on central.
- **Decrypted tokens** live only in memory for the tool call. A small cache (one minute) avoids a database read per GitHub request in a busy turn.

**No connector.** The tool returns `ok: false` with "GitHub isn't connected. Connect it in Settings → Connectors." The agent passes that on, and the reply says it. Hiding the agent from the orchestrator instead would mean building the agent list per user on every turn, rather than once at startup. Worth doing when there are several users with different connectors; not before.

## 6. Settings

A **Connectors** section on the Settings page, after Appearance, in the same card and row style (`SettingsView.tsx`). One row per provider:

```
GitHub
  Read your repos so Virgil can look at code and changes.
  ● Connected as matthew-beep · Contents: read · expires Nov 8, 2027        [Replace] [Disconnect]
```

- **Not connected:** a button opens an inline form: a password-type field for the token, a link to GitHub's new-token page, and the permissions to pick (from the agent's spec). Saving shows the check's result.
- **Failing or expired:** the row shows `last_error` in the attention color, with Replace.
- **The token is write-only**: once saved it's never shown again, not even masked.

**Sign in with the service (later).** For GitHub this means registering an OAuth app or GitHub App, with a callback to Virgil. The browser does the redirect, so it works on the tailnet without exposing Virgil to the internet. It's worth it for several users or providers. Pasting a fine-grained token is simpler and lets the user choose exactly which repos and permissions it has.

## 7. Build order

| # | Step | How to check it |
|---|---|---|
| 1 | `get_credential` reading `GITHUB_TOKEN`, used by the GitHub tools | Done as part of the GitHub agent's step 1 |
| 2 | `cryptography` dependency, `CONNECTOR_KEY`, `connectors` table and migration | Round-trip a token through encrypt and decrypt; the row holds only ciphertext |
| 3 | The API, with the check against GitHub | A good token saves with `account` filled in; a bad one is 422 and saves nothing; `GET` never contains the token |
| 4 | `get_credential` reads the table, with the env fallback behind its setting | The GitHub agent works with the env token removed |
| 5 | The Settings section | Connect, replace and disconnect from the page |

## 8. Open questions

- **Which other providers come next:** Immich and Seafile (the [Library Service](Library%20Service.md), Q13), and anything the design's errands need. Each adds a check function and a Settings row.
- **Expiry warnings:** a status line in Settings is enough for now. A notification a week before would need a scheduled job, and there are none yet.
- **Server-wide connectors:** something like a homelab monitoring token that belongs to Virgil rather than to a user. Stays in env until a case comes up.
