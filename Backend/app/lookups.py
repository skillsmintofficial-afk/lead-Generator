import csv
import io
from datetime import UTC, date, datetime, time, timedelta
from ipaddress import ip_address
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import String, cast, func, select
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session as DB

from .db import Company, Lookup, Provider, Usage, User, now, uid
from .dependencies import current_user, db_session
from .provider import IdentificationProvider, ProviderResponse, domain_name

router = APIRouter(prefix="/api")
MAX_BATCH = 20
MAX_CSV = 256 * 1024
LINKEDIN_ORGANIZATION_PAGE_UNAVAILABLE = "organization_page_unavailable"
MESSAGES = {
    "provider_unavailable": "The lookup service is temporarily unavailable.",
    "rate_limited": "The lookup service rate limit was reached. Try again shortly.",
    "credits_exhausted": "The lookup service has no credits available.",
    "credentials_rejected": "The lookup service could not authenticate.",
    "not_configured": "The lookup service is not configured.",
}
Status = Literal["matched", "unmatched", "error"]
Sort = Literal["newest", "oldest", "company", "ip"]


class Single(BaseModel):
    ip_address: str = Field(min_length=1, max_length=120)


class Bulk(BaseModel):
    ip_addresses: list[str] = Field(min_length=1, max_length=MAX_BATCH)


def canonical_ips(values: list[str]) -> list[str]:
    addresses = []
    for index, value in enumerate(values, start=1):
        try:
            ip = ip_address(value.strip())
            mapped = getattr(ip, "ipv4_mapped", None)
            ip = mapped if mapped is not None else ip
            if not ip.is_global or ip.is_multicast or ip.is_reserved or getattr(ip, "scope_id", None):
                raise ValueError()
        except ValueError:
            raise HTTPException(422, f"Entry {index} must be a public IPv4 or IPv6 address.") from None
        addresses.append(str(ip))
    return list(dict.fromkeys(addresses))


def active_provider(request: Request, db: DB) -> tuple[str, IdentificationProvider] | None:
    adapters = request.app.state.providers
    provider_ids = db.scalars(select(Provider.id).where(Provider.active.is_(True), Provider.id.in_(list(adapters)))
                             .order_by(Provider.id))
    for provider_id in provider_ids:
        adapter = adapters[provider_id]
        if adapter.configured:
            return provider_id, adapter
    return None


def row_payload(row: Lookup) -> dict:
    data = row.data.copy()
    # Older misses were recorded before school pages were accepted, so let users retry them.
    status = data.pop("linkedin_status", None)
    if status == LINKEDIN_ORGANIZATION_PAGE_UNAVAILABLE and not data.get("linkedin_url"):
        data["linkedin_status"] = "unavailable"
    return {"id": row.id, "ip_address": row.ip_address, "company_id": row.company_id,
            "created_at": row.created_at, "status": row.status, "error": row.error, "data": data}


def record_usage(db: DB, user_id: str, provider_id: str, result: ProviderResponse):
    if result.sent:
        db.add(Usage(user_id=user_id, provider_id=provider_id, operation=result.operation, status=result.status,
                     credits_used=result.credits_used, credits_remaining=result.credits_remaining))


def company_for(db: DB, data: dict) -> str:
    domain = data.get("domain")
    values = {"id": uid(), "identity": domain, "name": data.get("company"), "domain": domain, "created_at": now()}
    if domain:
        insert = postgres_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
        db.execute(insert(Company).values(**values).on_conflict_do_nothing(index_elements=["identity"]))
        return db.scalar(select(Company.id).where(Company.identity == domain))
    company = Company(**values)
    db.add(company)
    db.flush()
    return company.id


async def lookup_ips(values: list[str], request: Request, db: DB, user: User) -> dict:
    addresses = canonical_ips(values)
    selected = active_provider(request, db)
    if selected is None:
        raise HTTPException(503, MESSAGES["not_configured"])
    user_id = user.id
    await request.app.state.rates.check(f"lookup:{user_id}", 40, len(addresses))
    await request.app.state.rates.check("provider_quota", 100, len(addresses))
    db.commit()

    provider_id, adapter = selected
    results = []
    retry_after = None
    stop_status = None
    enriched_domains = {}
    for ip in addresses:
        if stop_status:
            # Earlier results stay saved. Remaining entries can be resubmitted without repeating paid lookups.
            break
        result = await adapter.identify_ip(ip)
        domain = result.data.get("domain")
        if result.status == "matched" and domain and request.app.state.settings.leadboxer_domain_enrichment:
            if domain not in enriched_domains:
                enrichment = await adapter.enrich_company(domain)
                record_usage(db, user_id, provider_id, enrichment)
                enriched_domains[domain] = enrichment
            enrichment = enriched_domains[domain]
            if enrichment.status == "ok":
                result.data.update(enrichment.data)
        record_usage(db, user_id, provider_id, result)
        company_id = company_for(db, result.data) if result.status == "matched" else None
        row = Lookup(ip_address=ip, user_id=user_id, provider_id=provider_id, company_id=company_id, data=result.data,
                     status=result.status if result.status in {"matched", "unmatched"} else "error",
                     error=MESSAGES.get(result.status))
        db.add(row)
        db.commit()
        results.append(row_payload(row))
        if result.status in {"rate_limited", "credentials_rejected", "credits_exhausted", "provider_unavailable"}:
            stop_status = result.status
            retry_after = result.retry_after
    return {"items": results, "unprocessed": addresses[len(results):], "retry_after": retry_after}


@router.post("/lookups/single")
async def single(body: Single, request: Request, user: User = Depends(current_user), db: DB = Depends(db_session)):
    return await lookup_ips([body.ip_address], request, db, user)


@router.post("/lookups/bulk")
async def bulk(body: Bulk, request: Request, user: User = Depends(current_user), db: DB = Depends(db_session)):
    return await lookup_ips(body.ip_addresses, request, db, user)


@router.post("/lookups/csv")
async def upload(request: Request, file: UploadFile = File(),
                 user: User = Depends(current_user), db: DB = Depends(db_session)):
    content = await file.read(MAX_CSV + 1)
    if len(content) > MAX_CSV:
        raise HTTPException(413, "The CSV file must be 256 KB or smaller.")
    try:
        rows = csv.DictReader(io.StringIO(content.decode("utf-8-sig"), newline=""), strict=True)
        if not rows.fieldnames or rows.fieldnames.count("ip_address") != 1:
            raise HTTPException(422, "The CSV must contain one ip_address column.")
        addresses = []
        for row in rows:
            if None in row or row.get("ip_address") is None:
                raise HTTPException(422, "Each CSV row must contain an IP address.")
            addresses.append(row["ip_address"])
            if len(addresses) > MAX_BATCH:
                raise HTTPException(422, f"Upload no more than {MAX_BATCH} IP addresses at a time.")
        if not addresses:
            raise HTTPException(422, "Add at least one IP address to the CSV.")
        return await lookup_ips(addresses, request, db, user)
    except (UnicodeDecodeError, csv.Error):
        raise HTTPException(422, "Upload a valid UTF-8 CSV file.") from None


def history_query(user_id: str, q: str, status: Status | None, start: date | None, end: date | None, sort: Sort):
    query = select(Lookup).where(Lookup.user_id == user_id)
    if q.strip():
        text = q.strip()
        query = query.where(Lookup.ip_address.icontains(text, autoescape=True)
                            | Lookup.data["company"].as_string().icontains(text, autoescape=True)
                            | Lookup.data["domain"].as_string().icontains(text, autoescape=True))
    if status:
        query = query.where(Lookup.status == status)
    if start and end and start > end:
        raise HTTPException(422, "The end date must be on or after the start date.")
    if start:
        query = query.where(Lookup.created_at >= datetime.combine(start, time.min, UTC))
    if end:
        query = query.where(Lookup.created_at <= datetime.combine(end, time.max, UTC))
    order = {"newest": Lookup.created_at.desc(), "oldest": Lookup.created_at.asc(),
             "company": cast(Lookup.data["company"].as_string(), String).asc().nulls_last(),
             "ip": Lookup.ip_address.asc()}
    return query.order_by(order[sort], Lookup.id)


@router.get("/lookups/history")
def history(q: str = Query("", max_length=120), status: Status | None = None, start: date | None = None,
            end: date | None = None, sort: Sort = "newest", page: int = Query(1, ge=1, le=10000),
            limit: int = Query(20, ge=1, le=100), user: User = Depends(current_user), db: DB = Depends(db_session)):
    query = history_query(user.id, q, status, start, end, sort)
    count = db.scalar(select(func.count()).select_from(query.order_by(None).subquery()))
    items = db.scalars(query.offset((page - 1) * limit).limit(limit))
    return {"items": [row_payload(item) for item in items], "total": count, "page": page, "limit": limit}


def csv_cell(value: object) -> str:
    text = str(value) if value is not None else ""
    if text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(("\t", "\r", "\n")):
        return "'" + text
    return text


@router.get("/lookups/export")
def export(request: Request, q: str = Query("", max_length=120), status: Status | None = None,
           start: date | None = None, end: date | None = None, sort: Sort = "newest",
           user: User = Depends(current_user)):
    query = history_query(user.id, q, status, start, end, sort)
    fields = ("company", "domain", "industry", "ip_city", "ip_region", "ip_country", "employee_range", "revenue_range", "linkedin_url")
    def stream():
        output = io.StringIO(newline="")
        writer = csv.writer(output)

        def line(values):
            output.seek(0)
            output.truncate()
            writer.writerow(map(csv_cell, values))
            return output.getvalue()

        yield line(["ip_address", *fields, "status", "lookup_date", "error"])
        with request.app.state.sessions() as db:
            for row in db.scalars(query.execution_options(yield_per=100)):
                yield line([row.ip_address, *[row.data.get(field) for field in fields],
                            row.status, row.created_at.isoformat(), row.error])

    return StreamingResponse(stream(), media_type="text/csv", headers={
        "Content-Disposition": 'attachment; filename="signalwork-lookups.csv"'
    })


@router.get("/lookups/{lookup_id}")
def lookup_detail(lookup_id: str, user: User = Depends(current_user), db: DB = Depends(db_session)):
    row = db.scalar(select(Lookup).where(Lookup.id == lookup_id, Lookup.user_id == user.id))
    if row is None:
        raise HTTPException(404, "Lookup not found.")
    return row_payload(row)


@router.get("/companies")
def companies(q: str = Query("", max_length=120), page: int = Query(1, ge=1, le=10000),
              user: User = Depends(current_user), db: DB = Depends(db_session)):
    query = history_query(user.id, q, "matched", None, None, "newest").order_by(None)
    ranked = query.with_only_columns(
        Lookup.id, func.row_number().over(partition_by=Lookup.company_id, order_by=(Lookup.created_at.desc(), Lookup.id)).label("position")
    ).subquery()
    latest = select(Lookup).join(ranked, ranked.c.id == Lookup.id).where(ranked.c.position == 1)
    count = db.scalar(select(func.count()).select_from(latest.subquery()))
    rows = db.scalars(latest.order_by(Lookup.created_at.desc(), Lookup.id).offset((page - 1) * 20).limit(20))
    return {"items": [row_payload(row) for row in rows], "page": page, "total": count, "limit": 20}


@router.get("/companies/{company_id}")
def company_detail(company_id: str, page: int = Query(1, ge=1, le=10000),
                   user: User = Depends(current_user), db: DB = Depends(db_session)):
    filters = (Lookup.user_id == user.id, Lookup.company_id == company_id)
    query = select(Lookup).where(*filters).order_by(Lookup.created_at.desc(), Lookup.id)
    last = db.scalar(query.limit(1))
    if last is None:
        raise HTTPException(404, "Company not found.")
    count = db.scalar(select(func.count()).select_from(Lookup).where(*filters))
    rows = db.scalars(query.offset((page - 1) * 20).limit(20))
    return {"company": row_payload(last), "items": [row_payload(row) for row in rows],
            "total": count, "page": page, "limit": 20}


@router.post("/companies/{company_id}/linkedin")
async def fetch_company_linkedin(company_id: str, request: Request,
                                 user: User = Depends(current_user), db: DB = Depends(db_session)):
    user_id = user.id
    filters = (Lookup.user_id == user_id, Lookup.company_id == company_id, Lookup.status == "matched")
    query = select(Lookup).where(*filters).order_by(Lookup.created_at.desc(), Lookup.id)
    db.commit()

    async with request.app.state.company_enrichment_lock:
        rows = list(db.scalars(query))
        if not rows:
            raise HTTPException(404, "Company not found.")
        existing = next((row.data.get("linkedin_url") for row in rows if row.data.get("linkedin_url")), None)
        if existing:
            for row in rows:
                if not row.data.get("linkedin_url"):
                    row.data = {**row.data, "linkedin_url": existing}
            db.commit()
            return {"linkedin_url": existing}
        if rows[0].data.get("linkedin_status") == LINKEDIN_ORGANIZATION_PAGE_UNAVAILABLE:
            return {"linkedin_url": None}

        domain = domain_name(rows[0].data.get("domain"))
        if not domain:
            raise HTTPException(422, "A company domain is required.")
        selected = active_provider(request, db)
        if selected is None:
            raise HTTPException(503, MESSAGES["not_configured"])
        provider_id, adapter = selected
        await request.app.state.rates.check(f"linkedin:{user_id}", 20)
        await request.app.state.rates.check("provider_quota", 100)
        db.commit()
        result = await adapter.enrich_company(domain)

        rows = list(db.scalars(query.execution_options(populate_existing=True)))
        if not rows:
            raise HTTPException(404, "Company not found.")
        record_usage(db, user_id, provider_id, result)
        if result.status not in {"ok", "unmatched"}:
            db.commit()
            headers = {"Retry-After": str(result.retry_after)} if result.retry_after else None
            raise HTTPException(429 if result.retry_after else 503,
                                MESSAGES.get(result.status, MESSAGES["provider_unavailable"]), headers)
        link = result.data.get("linkedin_url")
        for row in rows:
            if link:
                row.data = {**row.data, "linkedin_url": link}
            elif not row.data.get("linkedin_url"):
                row.data = {**row.data, "linkedin_status": LINKEDIN_ORGANIZATION_PAGE_UNAVAILABLE}
        db.commit()
        return {"linkedin_url": link}


@router.get("/dashboard")
def dashboard(request: Request, user: User = Depends(current_user), db: DB = Depends(db_session)):
    counts = dict(db.execute(select(Lookup.status, func.count()).where(Lookup.user_id == user.id)
                             .group_by(Lookup.status)).all())
    distinct = db.scalar(select(func.count(func.distinct(Lookup.company_id))).where(Lookup.user_id == user.id))
    recent = db.scalars(select(Lookup).where(Lookup.user_id == user.id)
                        .order_by(Lookup.created_at.desc(), Lookup.id).limit(5))
    credits = db.scalar(select(func.sum(Usage.credits_used)).where(Usage.user_id == user.id))
    return {"total": sum(counts.values()), "matched": counts.get("matched", 0),
            "unmatched": counts.get("unmatched", 0), "companies": distinct,
            "configured": active_provider(request, db) is not None, "reported_credits": credits, "recent": [row_payload(row) for row in recent]}


@router.get("/providers/status")
def provider_status(request: Request, _user: User = Depends(current_user), db: DB = Depends(db_session)):
    return {"configured": active_provider(request, db) is not None}


@router.get("/providers/usage")
def usage(user: User = Depends(current_user), db: DB = Depends(db_session)):
    count, credits, reported = db.execute(select(func.count(), func.sum(Usage.credits_used), func.count(Usage.credits_used))
                                          .where(Usage.user_id == user.id)).one()
    return {"requests": count, "reported_credits": credits, "requests_with_reported_credits": reported}
