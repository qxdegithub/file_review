from __future__ import annotations

import base64
import hashlib
import hmac
import os
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Iterable

import jwt
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import Settings
from .models import Membership, User

ROLE_HIERARCHY = {
    "viewer": 0,
    "user": 10,
    "approver": 20,
    "legal_reviewer": 20,
    "admin": 30,
}


@dataclass(frozen=True)
class Principal:
    user_id: str
    email: str
    display_name: str
    tenant_id: str
    roles: tuple[str, ...]
    team: str | None = None

    def has_role(self, *roles: str) -> bool:
        return any(role in self.roles for role in roles)


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 120_000)
    return "pbkdf2_sha256$120000$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(digest).decode()


def verify_password(password: str, encoded: str) -> bool:
    try:
        scheme, rounds, salt_b64, digest_b64 = encoded.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(digest_b64)
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, int(rounds))
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


def issue_token(user: User, memberships: Iterable[Membership], settings: Settings) -> str:
    membership = next(iter(memberships))
    now = datetime.now(UTC)
    payload = {
        "sub": user.id,
        "email": user.email,
        "name": user.display_name,
        "tenant_id": membership.tenant_id,
        "roles": [membership.role],
        "team": membership.team,
        "iss": settings.jwt_issuer,
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_minutes),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def decode_token(token: str, settings: Settings) -> Principal:
    payload: dict[str, Any] = jwt.decode(
        token, settings.jwt_secret, algorithms=["HS256"], issuer=settings.jwt_issuer
    )
    return Principal(
        user_id=payload["sub"],
        email=payload["email"],
        display_name=payload["name"],
        tenant_id=payload["tenant_id"],
        roles=tuple(payload.get("roles", [])),
        team=payload.get("team"),
    )


def authenticate(db: Session, email: str, password: str, settings: Settings) -> tuple[User, list[Membership]]:
    user = db.scalar(select(User).where(User.email == email.lower()))
    if not user or not verify_password(password, user.password_hash):
        raise ValueError("邮箱或密码错误")
    memberships = list(db.scalars(select(Membership).where(Membership.user_id == user.id)))
    if not memberships:
        raise ValueError("用户没有组织成员关系")
    return user, memberships


def can_publish_knowledge(principal: Principal, requested_scope: str) -> bool:
    if requested_scope in {"private", "team"}:
        return True
    return requested_scope == "tenant" and principal.has_role("admin")
