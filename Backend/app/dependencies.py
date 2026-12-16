import jwt
from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session as DB

from .db import Session, User, now

COOKIE = "signalwork_session"
AUDIENCE = "signalwork-web"


def db_session(request: Request):
    with request.app.state.sessions() as db:
        yield db


def optional_identity(request: Request, db: DB):
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    try:
        settings = request.app.state.settings
        claims = jwt.decode(token, settings.jwt_secret.get_secret_value(), algorithms=["HS256"],
                            audience=AUDIENCE, options={"require": ["sub", "sid", "exp"]})
    except jwt.InvalidTokenError:
        return None
    conditions = [
        User.id == claims["sub"],
        User.active.is_(True),
        User.is_admin.is_(True),
        Session.id == claims["sid"],
        Session.expires_at > now(),
    ]
    if settings.admin_email:
        conditions.append(User.email == settings.admin_email)
    query = select(User, Session).join(Session, Session.user_id == User.id).where(*conditions)
    return db.execute(query).first()


def current_user(request: Request, db: DB = Depends(db_session)) -> User:
    identity = optional_identity(request, db)
    if identity is None:
        raise HTTPException(401, "Please sign in to continue.")
    return identity[0]


def admin_user(user: User = Depends(current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(403, "Administrator access is required.")
    return user


def user_payload(user: User) -> dict:
    return {
        "id": user.id, "full_name": user.full_name, "email": user.email,
        "is_admin": user.is_admin,
        "email_notifications": user.email_notifications, "created_at": user.created_at,
    }
