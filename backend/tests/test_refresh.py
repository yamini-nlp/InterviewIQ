import asyncio
from datetime import datetime, timedelta, timezone

from fastapi import Response
from starlette.requests import Request

from app.auth import router as auth_router
from app.auth.service import create_refresh_token


class FakeTokens:
    def __init__(self):
        self.docs = []

    def _match(self, query):
        return [d for d in self.docs if all(d.get(k) == v for k, v in query.items())]

    async def insert_one(self, doc):
        self.docs.append(dict(doc))

    async def find_one(self, query):
        await asyncio.sleep(0)
        found = self._match(query)
        return dict(found[0]) if found else None

    async def find_one_and_update(self, query, update):
        await asyncio.sleep(0)
        found = self._match(query)
        if not found:
            return None
        before = dict(found[0])
        found[0].update(update["$set"])
        return before

    async def delete_one(self, query):
        for doc in self._match(query)[:1]:
            self.docs.remove(doc)

    async def delete_many(self, query):
        for doc in self._match(query):
            self.docs.remove(doc)


class FakeDB:
    def __init__(self):
        self.refresh_tokens = FakeTokens()


def make_request(token):
    cookie = f"{auth_router.REFRESH_COOKIE}={token}".encode()
    return Request({"type": "http", "method": "POST", "path": "/", "headers": [(b"cookie", cookie)]})


def setup(monkeypatch):
    db = FakeDB()
    monkeypatch.setattr(auth_router, "get_db", lambda: db)
    token, jti = create_refresh_token("user-1")
    db.refresh_tokens.docs.append({"jti": jti, "user_id": "user-1"})
    return db, token


def status(result):
    return getattr(result, "status_code", 200)


def test_concurrent_refresh_keeps_user_signed_in(monkeypatch):
    db, token = setup(monkeypatch)

    async def run():
        return await asyncio.gather(
            auth_router.refresh(make_request(token), Response()),
            auth_router.refresh(make_request(token), Response()),
        )

    assert [status(r) for r in asyncio.run(run())] == [200, 200]
    assert db.refresh_tokens.docs


def test_reuse_after_grace_revokes_everything(monkeypatch):
    db, token = setup(monkeypatch)
    asyncio.run(auth_router.refresh(make_request(token), Response()))
    db.refresh_tokens.docs[0]["rotated_at"] = datetime.now(timezone.utc) - timedelta(minutes=5)

    result = asyncio.run(auth_router.refresh(make_request(token), Response()))

    assert status(result) == 401
    assert db.refresh_tokens.docs == []
    assert "set-cookie" in result.headers


def test_logout_blocks_the_rotated_token(monkeypatch):
    db, token = setup(monkeypatch)
    asyncio.run(auth_router.refresh(make_request(token), Response()))
    successor = db.refresh_tokens.docs[0]["replaced_by"]
    db.refresh_tokens.docs = [d for d in db.refresh_tokens.docs if d["jti"] != successor]

    result = asyncio.run(auth_router.refresh(make_request(token), Response()))

    assert status(result) == 401
