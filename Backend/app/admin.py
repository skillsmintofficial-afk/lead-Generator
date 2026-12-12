from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session as DB

from .db import Audit, Lookup, Provider, Session, Usage, User
from .dependencies import admin_user, db_session, user_payload
from .lookups import Single, canonical_ips, record_usage
from .provider import PROVIDER_ID

router = APIRouter(prefix="/api/admin", dependencies=[Depends(admin_user)])


class Enabled(BaseModel):
    active: bool


@router.get("/users")
def users(q: str = Query("", max_length=120), page: int = Query(1, ge=1, le=10000),
          db: DB = Depends(db_session)):
    query = select(User)
    if q.strip():
        query = query.where(User.email.icontains(q.strip(), autoescape=True)
                            | User.full_name.icontains(q.strip(), autoescape=True))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    records = db.scalars(query.order_by(User.created_at.desc(), User.id).offset((page - 1) * 25).limit(25))
    return {"items": [{**user_payload(user), "active": user.active} for user in records],
            "total": total, "page": page, "limit": 25}


@router.put("/users/{user_id}")
def user_status(user_id: str, body: Enabled, admin: User = Depends(admin_user), db: DB = Depends(db_session)):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(404, "User not found.")
    if user.is_admin:
        raise HTTPException(400, "Administrator accounts are managed outside this dashboard.")
    user.active = body.active
    if not user.active:
        db.execute(delete(Session).where(Session.user_id == user.id))
    db.add(Audit(user_id=admin.id, action="user_access_changed", details={"target": user.id, "active": user.active}))
    db.commit()
    return {**user_payload(user), "active": user.active}


@router.get("/providers")
def providers(request: Request, db: DB = Depends(db_session)):
    settings = request.app.state.settings
    return {"items": [{"id": item.id, "name": item.name, "active": item.active,
                       "key_configured": item.id == PROVIDER_ID and bool(settings.leadboxer_api_key.get_secret_value().strip()),
                       "domain_enrichment": item.id == PROVIDER_ID and settings.leadboxer_domain_enrichment}
                      for item in db.scalars(select(Provider).order_by(Provider.name))]}


@router.put("/providers/{provider_id}")
def provider_status(provider_id: str, body: Enabled, request: Request, admin: User = Depends(admin_user),
                    db: DB = Depends(db_session)):
    provider = db.get(Provider, provider_id)
    if not provider or provider.id not in request.app.state.providers:
        raise HTTPException(404, "Provider integration not found.")
    if body.active and not request.app.state.settings.leadboxer_api_key.get_secret_value().strip():
        raise HTTPException(422, "Add the provider API key in the backend environment first.")
    for item in db.scalars(select(Provider).order_by(Provider.id).with_for_update()):
        if item.id == provider_id:
            item.active = body.active
        elif body.active:
            item.active = False
    db.add(Audit(user_id=admin.id, action="provider_access_changed", details={"provider": provider_id, "active": body.active}))
    db.commit()
    return {"active": body.active}


@router.post("/providers/{provider_id}/validate")
async def validate_provider(provider_id: str, body: Single, request: Request,
                            admin: User = Depends(admin_user), db: DB = Depends(db_session)):
    adapter = request.app.state.providers.get(provider_id)
    if adapter is None or db.get(Provider, provider_id) is None:
        raise HTTPException(404, "Provider integration not found.")
    ip = canonical_ips([body.ip_address])[0]
    await request.app.state.rates.check(f"validate:{admin.id}", 3)
    await request.app.state.rates.check("provider_quota", 100)
    admin_id = admin.id
    db.commit()
    result = await adapter.identify_ip(ip)
    record_usage(db, admin_id, provider_id, result)
    db.add(Audit(user_id=admin_id, action="provider_validation", details={
        "provider": provider_id, "status": result.status
    }))
    db.commit()
    return {
        "status": result.status, "accepted": result.status in {"matched", "unmatched"},
        "credits_used": result.credits_used, "retry_after": result.retry_after,
    }


@router.get("/usage")
def usage(db: DB = Depends(db_session)):
    latest_balance = db.scalar(select(Usage.credits_remaining)
                               .where(Usage.credits_remaining.is_not(None), Usage.provider_id == PROVIDER_ID)
                               .order_by(Usage.created_at.desc()).limit(1))
    counts = db.execute(select(func.count(), func.sum(Usage.credits_used))).one()
    recent = db.scalars(select(Usage).order_by(Usage.created_at.desc()).limit(25))
    errors = db.scalars(select(Lookup).where(Lookup.status == "error").order_by(Lookup.created_at.desc()).limit(25))
    audits = db.scalars(select(Audit).order_by(Audit.created_at.desc()).limit(25))
    return {
        "requests": counts[0], "reported_credits": counts[1], "last_reported_balance": latest_balance,
        "recent": [{"id": item.id, "provider_id": item.provider_id, "operation": item.operation, "status": item.status,
                    "credits_used": item.credits_used, "created_at": item.created_at} for item in recent],
        "errors": [{"id": item.id, "error": item.error, "created_at": item.created_at} for item in errors],
        "audit": [{"id": item.id, "action": item.action, "created_at": item.created_at} for item in audits],
    }
