"""app/api_tokens.py against a real Postgres (virgil_test, via tests/task_db.py)."""

from datetime import timedelta

import pytest
from sqlalchemy import select, text, update

from app import api_tokens
from app.api_tokens import TokenError
from app.models import ApiToken, User
from tests.task_db import run_db


async def _username(db, user_id):
    async with db.session() as s:
        return await s.scalar(select(User.username).where(User.id == user_id))


async def _active(db, user_id):
    return [t["name"] for t in await api_tokens.list_tokens(db.session, user_id, include_revoked=False)]


def test_a_new_token_finds_its_user_and_only_its_hash_is_stored():
    async def body(db):
        token, row = await api_tokens.create_token(db.session, db.user_id, "  MacBook   Claude Code ")
        assert token.startswith("vgl_") and len(token) > 40
        assert (row["prefix"], row["name"], row["replaced"]) == (token[:12], "MacBook Claude Code", 0)
        assert row["created_at"] is not None and row["revoked_at"] is None
        assert await api_tokens.user_for_token(db.session, token) == db.user_id
        async with db.session() as s:
            stored = await s.scalar(select(ApiToken))
            dump = await s.scalar(text("SELECT row_to_json(api_tokens)::text FROM api_tokens"))
        assert stored.token_hash == api_tokens.hash_token(token)
        assert token not in dump

    run_db(body)


def test_unknown_and_revoked_tokens_find_no_one():
    async def body(db):
        token, row = await api_tokens.create_token(db.session, db.user_id, "laptop")
        assert await api_tokens.user_for_token(db.session, "vgl_" + "x" * 43) is None
        assert await api_tokens.user_for_token(db.session, "not-a-token") is None
        await api_tokens.revoke_token(db.session, row["prefix"])
        assert await api_tokens.user_for_token(db.session, token) is None
        [listed] = await api_tokens.list_tokens(db.session, db.user_id)
        assert listed["revoked_at"] is not None

    run_db(body)


def test_each_token_finds_its_own_user():
    async def body(db):
        mine, _ = await api_tokens.create_token(db.session, db.user_id, "mine")
        theirs, _ = await api_tokens.create_token(db.session, db.other_user_id, "theirs")
        assert await api_tokens.user_for_token(db.session, mine) == db.user_id
        assert await api_tokens.user_for_token(db.session, theirs) == db.other_user_id
        assert await _active(db, db.user_id) == ["mine"]

    run_db(body)


def test_last_used_is_written_at_most_once_a_minute():
    async def body(db):
        token, _ = await api_tokens.create_token(db.session, db.user_id, "t")

        async def last_used():
            async with db.session() as s:
                return await s.scalar(select(ApiToken.last_used_at))

        assert await last_used() is None
        await api_tokens.user_for_token(db.session, token)
        first = await last_used()
        await api_tokens.user_for_token(db.session, token)
        assert await last_used() == first
        async with db.session() as s, s.begin():
            await s.execute(update(ApiToken).values(last_used_at=first - timedelta(minutes=2)))
        await api_tokens.user_for_token(db.session, token)
        assert await last_used() > first - timedelta(minutes=2)

    run_db(body)


def test_mistakes_are_explained():
    async def body(db):
        with pytest.raises(TokenError, match="No user called 'nobody'"):
            await api_tokens.user_id_for(db.session, "nobody")
        assert await api_tokens.user_id_for(db.session, await _username(db, db.user_id)) == db.user_id
        with pytest.raises(TokenError, match="Give the token a name"):
            await api_tokens.create_token(db.session, db.user_id, "  ")
        with pytest.raises(TokenError, match="at least the first 8"):
            await api_tokens.revoke_token(db.session, "vgl_")
        with pytest.raises(TokenError, match="No active token"):
            await api_tokens.revoke_token(db.session, "vgl_zzzzzzzz")

    run_db(body)


def test_replace_swaps_the_tokens_with_that_name_only():
    async def body(db):
        old, _ = await api_tokens.create_token(db.session, db.user_id, "laptop")
        other, _ = await api_tokens.create_token(db.session, db.user_id, "desktop")
        theirs, _ = await api_tokens.create_token(db.session, db.other_user_id, "laptop")
        new, row = await api_tokens.create_token(db.session, db.user_id, "laptop", replace=True)
        assert row["replaced"] == 1
        assert await api_tokens.user_for_token(db.session, old) is None
        assert await api_tokens.user_for_token(db.session, new) == db.user_id
        assert await api_tokens.user_for_token(db.session, other) == db.user_id
        assert await api_tokens.user_for_token(db.session, theirs) == db.other_user_id
        assert await _active(db, db.user_id) == ["desktop", "laptop"]
        # With nothing to replace, it just makes one.
        _, row = await api_tokens.create_token(db.session, db.user_id, "phone", replace=True)
        assert row["replaced"] == 0

    run_db(body)


def test_revoke_by_id_only_reaches_the_users_own_tokens():
    async def body(db):
        token, row = await api_tokens.create_token(db.session, db.user_id, "laptop")
        assert await api_tokens.revoke_token_by_id(db.session, db.other_user_id, row["id"]) is None
        assert await api_tokens.user_for_token(db.session, token) == db.user_id
        revoked = await api_tokens.revoke_token_by_id(db.session, db.user_id, row["id"])
        assert revoked["revoked_at"] is not None
        assert await api_tokens.user_for_token(db.session, token) is None
        # Again: unchanged, not an error.
        again = await api_tokens.revoke_token_by_id(db.session, db.user_id, row["id"])
        assert again["revoked_at"] == revoked["revoked_at"]
        assert await _active(db, db.user_id) == []

    run_db(body)
