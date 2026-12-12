"""通过真实 PostgreSQL 验收认证接口，写入在测试结束时回滚。"""

import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from uuid import uuid4

import httpx
import jwt
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import settings
from app.infra.database import engine, get_session
from app.modules.auth.models import User
from app.modules.auth.security import create_access_token, create_refresh_token, decode_token, verify_pwd
from app.modules.auth.service import DEMO_DEFAULT_PASSWORD, DEMO_PLACEHOLDER_HASH


AUTH = "/api/v1/auth"
POLICIES = "/api/v1/policies"


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@unittest.skipUnless(os.environ.get("RUN_POSTGRES_TESTS") == "1", "Set RUN_POSTGRES_TESTS=1")
class AuthPostgresAcceptance(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from app.main import app

        self.addAsyncCleanup(engine.dispose)
        self.conn = await self.enterAsyncContext(engine.connect())
        outer = await self.conn.begin()
        self.addAsyncCleanup(outer.rollback)
        # 接口提交的是保存点，外层事务负责还原注册数据和演示账号。
        factory = async_sessionmaker(
            self.conn, expire_on_commit=False, join_transaction_mode="create_savepoint"
        )

        async def test_session():
            async with factory() as session:
                yield session

        self.enterContext(patch.dict(app.dependency_overrides, {get_session: test_session}))
        self.client = await self.enterAsyncContext(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://test"
        ))
        self.registration = {
            "username": f"auth_test_{uuid4().hex}",
            "email": f"{uuid4().hex}@example.com",
            "password": "test-password-123",
        }

    def assert_error(self, response, status, code):
        self.assertEqual(response.status_code, status, response.text)
        self.assertEqual(response.json()["code"], code)

    async def password_hash(self, username):
        return await self.conn.scalar(
            select(User.password_hash).where(User.username == username)
        )

    async def test_register_and_login_by_account(self):
        invalid = await self.client.post(f"{AUTH}/register", json={})
        self.assert_error(invalid, 400, "INVALID_REGISTER_REQUEST")
        registered = await self.client.post(f"{AUTH}/register", json=self.registration)
        self.assertEqual(registered.status_code, 200, registered.text)
        session = registered.json()
        self.assertEqual(session["token_type"], "Bearer")
        self.assertEqual(set(session["user"]), {"id", "username", "email", "display_name"})
        self.assertEqual(session["user"]["email"], self.registration["email"])
        self.assertEqual(session["user"]["display_name"], self.registration["username"])
        self.assertEqual(decode_token(session["access_token"], "access")["user_id"], session["user"]["id"])
        password_hash = await self.password_hash(self.registration["username"])
        self.assertTrue(password_hash.startswith("$argon2id$"))
        self.assertTrue(verify_pwd(self.registration["password"], password_hash))

        duplicate = await self.client.post(f"{AUTH}/register", json=self.registration)
        self.assert_error(duplicate, 409, "USER_EXISTS")
        for account in (self.registration["username"], self.registration["email"]):
            with self.subTest(account=account):
                response = await self.client.post(f"{AUTH}/login", json={
                    "account": account, "password": self.registration["password"]
                })
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()["user"], session["user"])
        wrong = await self.client.post(f"{AUTH}/login", json={
            "account": self.registration["username"], "password": "wrong-password"
        })
        self.assert_error(wrong, 400, "INVALID_CREDENTIALS")
        self.assert_error(await self.client.post(f"{AUTH}/login", json={}), 400, "INVALID_CREDENTIALS")

    async def test_demo_first_login_upgrades_password_hash(self):
        # 在当前测试事务中恢复演示账号的初始状态。
        await self.conn.execute(
            update(User).where(User.id == 1).values(status="active", password_hash=DEMO_PLACEHOLDER_HASH)
        )
        self.assertEqual(await self.password_hash("demo"), DEMO_PLACEHOLDER_HASH)
        credentials = {"account": "demo", "password": DEMO_DEFAULT_PASSWORD}
        logged_in = await self.client.post(f"{AUTH}/login", json=credentials)
        self.assertEqual(logged_in.status_code, 200, logged_in.text)
        self.assertEqual(logged_in.json()["user"]["id"], 1)
        upgraded = await self.password_hash("demo")
        self.assertTrue(upgraded.startswith("$argon2id$"))
        self.assertTrue(verify_pwd(DEMO_DEFAULT_PASSWORD, upgraded))
        second = await self.client.post(f"{AUTH}/login", json=credentials)
        self.assertEqual(second.status_code, 200, second.text)
        self.assertEqual(await self.password_hash("demo"), upgraded)

    async def test_refresh_rotates_cookie_and_logout_clears_it(self):
        registered = await self.client.post(f"{AUTH}/register", json=self.registration)
        self.assertEqual(registered.status_code, 200, registered.text)
        self.assertNotIn("refresh_token", registered.json())
        cookie = registered.headers["set-cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn(f"Path={AUTH}", cookie)
        self.assertIn("SameSite=lax", cookie)
        self.assertIn(f"Max-Age={settings.auth.refresh_token_expire_days * 86400}", cookie)
        old_refresh = self.client.cookies["refresh_token"]

        refreshed = await self.client.post(f"{AUTH}/refresh")
        self.assertEqual(refreshed.status_code, 200, refreshed.text)
        self.assertEqual(refreshed.json()["user"], registered.json()["user"])
        self.assertNotEqual(refreshed.json()["access_token"], registered.json()["access_token"])
        new_refresh = self.client.cookies["refresh_token"]
        self.assertNotEqual(new_refresh, old_refresh)
        self.assertEqual(decode_token(new_refresh, "refresh")["user_id"], registered.json()["user"]["id"])

        logged_out = await self.client.post(f"{AUTH}/logout")
        self.assertEqual(logged_out.json(), {"ok": True})
        self.assertNotIn("refresh_token", self.client.cookies)
        self.assert_error(await self.client.post(f"{AUTH}/refresh"), 401, "INVALID_REFRESH_TOKEN")

    async def test_protected_routes_require_valid_access_token(self):
        now = datetime.now(timezone.utc)
        auth = settings.auth
        claims = {"sub": "1", "user_id": 1, "type": "access", "iat": now, "exp": now + timedelta(minutes=5)}
        expired = jwt.encode(
            {**claims, "exp": now - timedelta(seconds=1)},
            auth.jwt_secret.get_secret_value(), algorithm=auth.jwt_algorithm,
        )
        invalid_user = jwt.encode(
            {**claims, "user_id": "1"},
            auth.jwt_secret.get_secret_value(), algorithm=auth.jwt_algorithm,
        )
        for headers in (
            {},
            {"x-user-id": "1"},  # 旧请求头不能作为身份凭据。
            bearer("invalid-token"),
            bearer(expired),
            bearer(invalid_user),
            bearer(create_refresh_token(1, "demo")),
        ):
            response = await self.client.get(POLICIES, headers=headers)
            self.assert_error(response, 401, "UNAUTHORIZED")

        valid = await self.client.get(POLICIES, headers=bearer(create_access_token(1, "demo")))
        self.assertEqual(valid.status_code, 200, valid.text)

        # 公开试算允许匿名，但提供凭据时必须通过校验。
        response = await self.client.post(
            "/api/v1/premium/calculate", json={}, headers={"Authorization": ""}
        )
        self.assert_error(response, 401, "UNAUTHORIZED")
