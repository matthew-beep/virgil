"""Make, list and revoke API tokens. Run from backend/ with the venv active:

    python -m app.scripts.api_tokens create matthew "MacBook Claude Code"
    python -m app.scripts.api_tokens rotate matthew "MacBook Claude Code"
    python -m app.scripts.api_tokens list matthew
    python -m app.scripts.api_tokens revoke vgl_3f9c2a71

`create` prints the token once; copy it straight into Claude Code. Only its
hash is stored, so it can't be shown again: if it's lost, `rotate` revokes the
user's active tokens with that name and makes a new one (the same as
Regenerate on the Settings page; it also works when there's none yet).
See docs/specs/"MCP Server.md" §6.
"""

import argparse
import asyncio
import sys

from app import api_tokens, db


def _when(value) -> str:
    return value.strftime("%b %-d, %Y %H:%M") if value else "never"


async def run(args: argparse.Namespace) -> None:
    sessions = db.get_sessionmaker()
    if args.command in ("create", "rotate"):
        user_id = await api_tokens.user_id_for(sessions, args.username)
        token, row = await api_tokens.create_token(sessions, user_id, args.name, replace=args.command == "rotate")
        if row["replaced"]:
            print(f"Revoked {row['replaced']} active token(s) called {row['name']!r}.")
        print(f"Created {row['prefix']} ({row['name']}) for {args.username}.")
        print("The token, shown this once:")
        print(token)
    elif args.command == "list":
        rows = await api_tokens.list_tokens(sessions, await api_tokens.user_id_for(sessions, args.username))
        if not rows:
            print(f"{args.username} has no tokens.")
        for r in rows:
            state = f"revoked {_when(r['revoked_at'])}" if r["revoked_at"] else f"last used {_when(r['last_used_at'])}"
            print(f"{r['prefix']}  {r['name']}  (made {_when(r['created_at'])}, {state})")
    else:
        row = await api_tokens.revoke_token(sessions, args.prefix)
        print(f"Revoked {row['prefix']} ({row['name']}).")


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.scripts.api_tokens")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create", help="make a token for a user")
    create.add_argument("username")
    create.add_argument("name", help='what it\'s for, e.g. "MacBook Claude Code"')
    rotate = commands.add_parser("rotate", help="revoke a user's tokens with this name and make a new one")
    rotate.add_argument("username")
    rotate.add_argument("name", help='what it\'s for, e.g. "MacBook Claude Code"')
    listing = commands.add_parser("list", help="a user's tokens")
    listing.add_argument("username")
    revoke = commands.add_parser("revoke", help="switch a token off")
    revoke.add_argument("prefix", help="its first characters, as `list` shows them")
    args = parser.parse_args()

    async def go():
        try:
            await run(args)
        finally:
            await db.get_engine().dispose()

    try:
        asyncio.run(go())
    except api_tokens.TokenError as exc:
        sys.exit(str(exc))


if __name__ == "__main__":
    main()
