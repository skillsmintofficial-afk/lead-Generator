import hashlib
import logging
import smtplib
from datetime import timedelta
from email.message import EmailMessage
from secrets import token_urlsafe

import jwt
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from pwdlib import PasswordHash
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DB
from starlette.concurrency import run_in_threadpool

from .config import Settings
from .db import Audit, Company, Lookup, PasswordReset, Session, User, now
from .dependencies import AUDIENCE, COOKIE, current_user, db_session, optional_identity, user_payload
from .limits import limit_ip

router = APIRouter(prefix="/api")
passwords = PasswordHash.recommended()
dummy_hash = passwords.hash(token_urlsafe(32))
SESSION_TIME = timedelta(hours=8)
logger = logging.getLogger("signalwork.auth")


class Login(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class Register(Login):
    full_name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=12, max_length=128)


class Forgot(BaseModel):
    email: EmailStr


class Reset(BaseModel):
    token: str = Field(min_length=30, max_length=120)
    password: str = Field(min_length=12, max_length=128)


class Profile(BaseModel):
    full_name: str = Field(min_length=1, max_length=120)
    email_notifications: bool


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=12, max_length=128)


class ConfirmPassword(BaseModel):
    password: str = Field(min_length=1, max_length=128)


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


@router.post("/auth/register", status_code=201)
async def signup(body: Register, request: Request, response: Response, db: DB = Depends(db_session)):
    await limit_ip(request, "register", 5)
    full_name = body.full_name.strip()
    if not full_name:
        raise HTTPException(422, "Enter your full name.")
    user = User(full_name=full_name, email=body.email.lower(),
                password_hash=await run_in_threadpool(passwords.hash, body.password))
    db.add(user)
    try:
        db.flush()
        db.add(Audit(user_id=user.id, action="account_registered"))
        return open_session(request, response, db, user)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "An account already uses this email address.") from None


@router.post("/auth/login")
async def login(body: Login, request: Request, response: Response, db: DB = Depends(db_session)):
    await limit_ip(request, "login", 12)
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    correct = await run_in_threadpool(passwords.verify, body.password, user.password_hash if user else dummy_hash)
    if not correct or not user or not user.active:
        raise HTTPException(401, "The email or password is incorrect.")
    return open_session(request, response, db, user)


@router.post("/auth/logout", status_code=204)
def logout(request: Request, response: Response, db: DB = Depends(db_session)):
    identity = optional_identity(request, db)
    if identity:
        db.delete(identity[1])
        db.commit()
    response.delete_cookie(COOKIE)


@router.get("/auth/me")
def me(user: User = Depends(current_user)):
    return user_payload(user)


def send_reset_email(settings: Settings, email: str, token: str):
    message = EmailMessage()
    message["Subject"] = "Reset your Signalwork password"
    message["From"] = settings.smtp_from
    message["To"] = email
    message.set_content(f"Use this link within 30 minutes to reset your password.\n\n"
                        f"{settings.app_origin}/reset-password#{token}\n\n"
                        "If you did not request this email, you can ignore it.")
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as smtp:
            if settings.smtp_starttls:
                import ssl
                smtp.starttls(context=ssl.create_default_context())
            if settings.smtp_username:
                smtp.login(settings.smtp_username, settings.smtp_password.get_secret_value())
            smtp.send_message(message)
    except (OSError, smtplib.SMTPException):
        logger.error("password_reset_delivery_failed")


@router.post("/auth/forgot-password", status_code=202)
async def forgot(body: Forgot, request: Request, background: BackgroundTasks, db: DB = Depends(db_session)):
    await limit_ip(request, "reset_request", 5)
    settings = request.app.state.settings
    if not settings.smtp_host or not settings.smtp_from:
        raise HTTPException(503, "Password reset email is currently unavailable.")
    user = db.scalar(select(User).where(User.email == body.email.lower(), User.active.is_(True)).with_for_update())
    if user:
        token = token_urlsafe(32)
        db.execute(delete(PasswordReset).where(PasswordReset.user_id == user.id))
        db.add(PasswordReset(digest=hashlib.sha256(token.encode()).hexdigest(), user_id=user.id,
                             expires_at=now() + timedelta(minutes=30)))
        db.commit()
        background.add_task(send_reset_email, settings, user.email, token)
    return {"message": "If the account exists, you’ll receive a password reset link."}


@router.post("/auth/reset-password", status_code=204)
async def reset(body: Reset, request: Request, db: DB = Depends(db_session)):
    await limit_ip(request, "reset", 12)
    digest = hashlib.sha256(body.token.encode()).hexdigest()
    user = db.scalar(select(User).join(PasswordReset, PasswordReset.user_id == User.id)
                     .where(PasswordReset.digest == digest, PasswordReset.expires_at > now(), User.active.is_(True)).with_for_update(of=User))
    if not user:
        raise HTTPException(400, "The reset link is invalid or expired.")
    new_hash = await run_in_threadpool(passwords.hash, body.password)
    taken = db.execute(delete(PasswordReset).where(PasswordReset.digest == digest, PasswordReset.expires_at > now()))
    if taken.rowcount != 1:
        raise HTTPException(400, "The reset link is invalid or expired.")
    user.password_hash = new_hash
    db.execute(delete(Session).where(Session.user_id == user.id))
    db.add(Audit(user_id=user.id, action="password_reset"))
    db.commit()


@router.get("/settings/profile")
def profile(user: User = Depends(current_user)):
    return user_payload(user)


@router.put("/settings/profile")
def update_profile(body: Profile, user: User = Depends(current_user), db: DB = Depends(db_session)):
    if not body.full_name.strip():
        raise HTTPException(422, "Enter your full name.")
    user.full_name = body.full_name.strip()
    user.email_notifications = body.email_notifications
    db.commit()
    return user_payload(user)


@router.put("/settings/password")
async def change_password(body: PasswordChange, request: Request, response: Response,
                          user: User = Depends(current_user), db: DB = Depends(db_session)):
    await limit_ip(request, "password_change", 8)
    if not await run_in_threadpool(passwords.verify, body.current_password, user.password_hash):
        raise HTTPException(400, "The current password is incorrect.")
    user.password_hash = await run_in_threadpool(passwords.hash, body.password)
    db.execute(delete(Session).where(Session.user_id == user.id))
    db.execute(delete(PasswordReset).where(PasswordReset.user_id == user.id))
    db.add(Audit(user_id=user.id, action="password_changed"))
    return open_session(request, response, db, user)


@router.delete("/settings/account", status_code=204)
async def delete_account(body: ConfirmPassword, request: Request, response: Response,
                         user: User = Depends(current_user), db: DB = Depends(db_session)):
    await limit_ip(request, "delete_account", 8)
    if not await run_in_threadpool(passwords.verify, body.password, user.password_hash):
        raise HTTPException(400, "The password is incorrect.")
    db.add(Audit(action="account_deleted"))
    db.delete(user)
    db.flush()
    db.execute(delete(Company).where(~select(Lookup.id).where(Lookup.company_id == Company.id).exists()))
    db.commit()
    response.delete_cookie(COOKIE)
