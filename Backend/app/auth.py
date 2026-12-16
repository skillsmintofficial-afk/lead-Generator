import hmac
import logging
from datetime import timedelta
from secrets import token_urlsafe

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pwdlib import PasswordHash
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session as DB
from starlette.concurrency import run_in_threadpool

from .db import Audit, Session, User, now
from .dependencies import AUDIENCE, COOKIE, admin_user, db_session, optional_identity, user_payload
from .limits import limit_ip

router = APIRouter(prefix="/api")
passwords = PasswordHash.recommended()
dummy_hash = passwords.hash(token_urlsafe(32))
SESSION_TIME = timedelta(hours=8)
logger = logging.getLogger("signalwork.auth")


class Login(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class Profile(BaseModel):
    full_name: str = Field(min_length=1, max_length=120)
    email_notifications: bool


def open_session(request: Request, response: Response, db: DB, user: User) -> dict:
    settings = request.app.state.settings
    expires = now() + SESSION_TIME
    session = Session(user_id=user.id, expires_at=expires)
    db.execute(delete(Session).where(Session.user_id == user.id, Session.expires_at <= now()))
    db.add(session)
    db.commit()
    token = jwt.encode(
        {"sub": user.id, "sid": session.id, "aud": AUDIENCE, "exp": expires},
        settings.jwt_secret.get_secret_value(), algorithm="HS256",
    )
    response.set_cookie(COOKIE, token, max_age=int(SESSION_TIME.total_seconds()),
                        httponly=True, secure=settings.app_env == "production", samesite="lax")
    return user_payload(user)


@router.post("/auth/login")
async def login(body: Login, request: Request, response: Response, db: DB = Depends(db_session)):
    await limit_ip(request, "login", 12)
    settings = request.app.state.settings
    admin_email = settings.admin_email
    admin_hash = settings.admin_password_hash.get_secret_value().strip()
    if not admin_email or not admin_hash:
        raise HTTPException(503, "Administrator credentials are not configured.")

    email_matches = hmac.compare_digest(body.email.strip().lower(), admin_email)
    try:
        password_matches = await run_in_threadpool(
            passwords.verify, body.password, admin_hash if email_matches else dummy_hash
        )
    except Exception:
        logger.error("invalid_admin_password_hash")
        raise HTTPException(503, "Administrator credentials are not configured.") from None

    if not email_matches or not password_matches:
        raise HTTPException(401, "The email or password is incorrect.")

    user = db.scalar(select(User).where(User.email == admin_email))
    if user is None:
        user = User(
            full_name=(settings.admin_name.strip()[:120] or "Signalwork Admin"),
            email=admin_email,
            password_hash=admin_hash,
            active=True,
            is_admin=True,
        )
        db.add(user)
        db.flush()
    else:
        user.is_admin = True
        user.active = True
        user.password_hash = admin_hash

    db.add(Audit(user_id=user.id, action="admin_login"))
    return open_session(request, response, db, user)


@router.post("/auth/logout", status_code=204)
def logout(request: Request, response: Response, db: DB = Depends(db_session)):
    identity = optional_identity(request, db)
    if identity:
        db.delete(identity[1])
        db.commit()
    response.delete_cookie(COOKIE)


@router.get("/auth/me")
def me(user: User = Depends(admin_user)):
    return user_payload(user)


@router.get("/settings/profile")
def profile(user: User = Depends(admin_user)):
    return user_payload(user)


@router.put("/settings/profile")
def update_profile(body: Profile, user: User = Depends(admin_user), db: DB = Depends(db_session)):
    if not body.full_name.strip():
        raise HTTPException(422, "Enter your full name.")
    user.full_name = body.full_name.strip()
    user.email_notifications = body.email_notifications
    db.commit()
    return user_payload(user)
