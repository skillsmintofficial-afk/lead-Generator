import os
from dataclasses import dataclass
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.schema import CreateSchema, DropSchema

from app import auth
from app.config import Settings
from app.db import Base, Company, Lookup, Provider, Session, User
from app.main import create_app

PASSWORD = "workspace-example-123"
ADMIN_EMAIL = "admin@example.com"
CLIENT_HEADERS = {"X-Signalwork-Client": "1", "Origin": "http://localhost:5173"}


@dataclass
class Workspace:
    app: object
    client: TestClient
    requests: list
    provider_response: dict


@pytest.fixture
def database_url(tmp_path):
    backend = os.getenv("SIGNALWORK_TEST_POSTGRES_URL")
    if not backend:
        yield "sqlite:///" + (tmp_path / "workspace.sqlite3").as_posix()
        return
    schema = "signalwork_test_" + uuid4().hex
    engine = create_engine(backend)
    try:
        with engine.begin() as connection:
            connection.execute(CreateSchema(schema))
        url = make_url(backend).update_query_dict({"options": "-csearch_path=" + schema})
        yield url.render_as_string(hide_password=False)
    finally:
        with engine.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True, if_exists=True))
        engine.dispose()


@pytest.fixture
def workspace(database_url):
    requests = []
    replies = {}

    def vendor(request):
        requests.append(request)
        assert request.url.host == "api.leadboxer.com"
        assert request.headers["x-api-key"] == "test-key"
        code, fields, headers = replies.get(
            request.url.params.get("ip"),
            (200, {"ipOrganization": "Fixture Business", "ipDomain": "fixture.test",
                   "ipUsageType": "COM", "ipCity": "Fixture City"},
             {"x-credits-consumed": "20", "x-credits-remaining": "120"}),
        )
        return httpx.Response(code, json=fields, headers=headers)

    settings = Settings(
        _env_file=None,
        database_url=database_url,
        app_env="test",
        app_origin="http://localhost:5173,http://127.0.0.1:5173",
        admin_email=ADMIN_EMAIL,
        admin_password_hash=SecretStr(auth.passwords.hash(PASSWORD)),
        admin_name="Signalwork Admin",
        leadboxer_api_key=SecretStr("test-key"),
        leadboxer_domain_enrichment=False,
    )
    app = create_app(settings, httpx.MockTransport(vendor))
    Base.metadata.create_all(app.state.engine)
    with app.state.sessions.begin() as db:
        db.add(Provider(id="leadboxer", name="LeadBoxer", active=True))
    with TestClient(app, headers=CLIENT_HEADERS) as client:
        yield Workspace(app, client, requests, replies)


def sign_in_admin(client, email=ADMIN_EMAIL, password=PASSWORD):
    response = client.post("/api/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return response.json()


def lookup(client, ip):
    return client.post("/api/lookups/single", json={"ip_address": ip})


def test_single_admin_authentication_and_endpoint_protection(workspace):
    client = workspace.client
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/dashboard").status_code == 401
    assert client.get("/api/lookups/history").status_code == 401
    assert client.get("/api/companies").status_code == 401
    assert client.get("/api/admin/providers").status_code == 401
    assert client.post("/api/lookups/single", json={"ip_address": "8.8.8.8"}).status_code == 401

    # Public registration and password reset endpoints are removed.
    assert client.post("/api/auth/register", json={"email": "x@example.com", "password": PASSWORD, "full_name": "X"}).status_code == 404
    assert client.post("/api/auth/forgot-password", json={"email": ADMIN_EMAIL}).status_code == 404

    # Origin guard still blocks cross-origin mutations, while allowing localhost and 127.0.0.1 in non-production.
    assert client.post("/api/auth/login", headers={"Origin": "https://other.example"},
                       json={"email": ADMIN_EMAIL, "password": PASSWORD}).status_code == 403
    assert client.post("/api/auth/login", headers={"Origin": "http://127.0.0.1:5173"},
                       json={"email": ADMIN_EMAIL, "password": PASSWORD}).status_code == 200
    assert client.post("/api/auth/logout").status_code == 204

    # Wrong credentials are rejected.
    assert client.post("/api/auth/login", json={"email": "other@example.com", "password": PASSWORD}).status_code == 401
    assert client.post("/api/auth/login", json={"email": ADMIN_EMAIL, "password": "wrong"}).status_code == 401

    user = sign_in_admin(client)
    assert user["is_admin"] is True
    assert user["email"] == ADMIN_EMAIL
    assert client.get("/api/auth/me").json()["id"] == user["id"]
    assert client.get("/api/admin/providers").status_code == 200

    assert client.post("/api/auth/logout").status_code == 204
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/dashboard").status_code == 401


def test_non_admin_session_cannot_access_workspace(workspace):
    with workspace.app.state.sessions.begin() as db:
        legacy_user = User(full_name="Legacy User", email="legacy@example.com",
                           password_hash=auth.passwords.hash(PASSWORD), is_admin=False, active=True)
        db.add(legacy_user)
        db.flush()
        session = Session(user_id=legacy_user.id, expires_at=auth.now() + auth.SESSION_TIME)
        db.add(session)
        db.flush()
        token = auth.jwt.encode(
            {"sub": legacy_user.id, "sid": session.id, "aud": auth.AUDIENCE, "exp": session.expires_at},
            workspace.app.state.settings.jwt_secret.get_secret_value(),
            algorithm="HS256",
        )
    workspace.client.cookies.set(auth.COOKIE, token)
    assert workspace.client.get("/api/auth/me").status_code == 401
    assert workspace.client.get("/api/dashboard").status_code == 401
    assert workspace.client.get("/api/lookups/history").status_code == 401


def test_match_persistence_search_export_and_existing_records_access(workspace):
    client = workspace.client
    # Seed a pre-existing record owned by an earlier user to verify admin sees all Phase 1 records.
    with workspace.app.state.sessions.begin() as db:
        prior_user = User(full_name="Prior User", email="prior@example.com",
                          password_hash=auth.passwords.hash(PASSWORD), is_admin=False, active=True)
        db.add(prior_user)
        db.flush()
        prior_company = Company(identity="prior.test", name="Prior Co", domain="prior.test")
        db.add(prior_company)
        db.flush()
        db.add(Lookup(user_id=prior_user.id, company_id=prior_company.id, provider_id="leadboxer",
                      ip_address="4.4.4.4", status="matched", data={"company": "Prior Co", "domain": "prior.test"}))

    sign_in_admin(client)
    result = lookup(client, "8.8.8.8")
    assert result.status_code == 200, result.text
    row = result.json()["items"][0]
    assert workspace.requests[0].url.path == "/v1/ip-lookup"
    assert workspace.requests[0].url.params["ip"] == "8.8.8.8"
    assert row["data"]["company"] == "Fixture Business"
    assert row["status"] == "matched"
    assert client.get("/api/dashboard").json()["matched"] == 2
    assert client.get("/api/lookups/history", params={"status": "matched", "q": "fixture"}).json()["total"] == 1
    assert client.get("/api/lookups/history", params={"q": "prior"}).json()["total"] == 1
    assert client.get("/api/lookups/history", params={"q": "%"}).json()["total"] == 0
    assert client.get("/api/lookups/export", params={"q": "fixture"}).text.count("8.8.8.8") == 1
    assert client.get("/api/providers/usage").json()["reported_credits"] == 20
    assert client.get("/api/companies").json()["total"] == 2
    assert client.get("/api/companies/" + row["company_id"]).status_code == 200
    assert client.get("/api/lookups/" + row["id"]).status_code == 200


@pytest.mark.parametrize("ip", ["192.0.2.10", "2001:db8::10", "127.0.0.1", "ff02::1", "100.64.0.1", "::ffff:10.0.0.3"])
def test_rejects_nonpublic_ips_without_provider_requests(workspace, ip):
    sign_in_admin(workspace.client)
    assert lookup(workspace.client, ip).status_code == 422
    assert not workspace.requests


def test_csv_and_unmatched_status(workspace):
    client = workspace.client
    sign_in_admin(client)
    workspace.provider_response["1.1.1.1"] = (200, {"ipOrganization": "Home Network", "ipUsageType": "RES"}, {})
    workspace.provider_response["9.9.9.9"] = (404, {}, {})
    response = client.post("/api/lookups/csv", files={"file": ("ips.csv", b'ip_address,notes\r\n"1.1.1.1","from report"\r\n9.9.9.9,\r\n1.1.1.1,\r\n', "text/csv")})
    assert response.status_code == 200, response.text
    assert len(workspace.requests) == 2
    assert [row["status"] for row in response.json()["items"]] == ["unmatched", "unmatched"]
    assert "company" not in response.json()["items"][0]["data"]
    malformed = client.post("/api/lookups/csv", files={"file": ("ips.csv", b'wrong_column\n1.1.1.1', "text/csv")})
    assert malformed.status_code == 422
    assert client.get("/api/dashboard").json()["unmatched"] == 2


def test_provider_rate_limit_preserves_partial_batch(workspace):
    client = workspace.client
    sign_in_admin(client)
    workspace.provider_response["1.1.1.1"] = (429, {}, {"Retry-After": "30"})
    response = client.post("/api/lookups/bulk", json={"ip_addresses": ["8.8.8.8", "1.1.1.1", "9.9.9.9"]})
    assert response.status_code == 200, response.text
    batch = response.json()
    assert [row["status"] for row in batch["items"]] == ["matched", "error"]
    assert batch["unprocessed"] == ["9.9.9.9"]
    assert batch["retry_after"] == 30
    assert len(workspace.requests) == 2
    assert client.get("/api/lookups/history").json()["total"] == 2


def test_admin_provider_toggle_and_validation(workspace):
    client = workspace.client
    sign_in_admin(client)
    provider = client.get("/api/admin/providers").json()["items"][0]
    assert provider["key_configured"] and "test-key" not in str(provider)
    validation = client.post("/api/admin/providers/leadboxer/validate", json={"ip_address": "8.8.8.8"})
    assert validation.status_code == 200 and validation.json()["accepted"]
    assert client.get("/api/admin/usage").json()["last_reported_balance"] == 120
    assert client.put("/api/admin/providers/leadboxer", json={"active": False}).status_code == 200
    assert lookup(client, "8.8.8.8").status_code == 503
    assert client.put("/api/admin/providers/leadboxer", json={"active": True}).status_code == 200


def test_formula_escape_body_limit_and_enrichment_opt_in(workspace):
    client = workspace.client
    sign_in_admin(client)
    workspace.app.state.settings.leadboxer_domain_enrichment = True
    workspace.provider_response["8.8.8.8"] = (200, {"ipOrganization": "=formula", "ipDomain": "fixture.test", "ipUsageType": "COM"}, {})
    workspace.provider_response[None] = (200, {"organizationIndustryName": "Software", "organizationEmployeeCountRangeName": "1–10",
                                               "organizationSocialLinks": {"organizationLinkedinUrl": "javascript:bad"}}, {})
    response = lookup(client, "8.8.8.8")
    assert response.json()["items"][0]["data"]["industry"] == "Software"
    assert "linkedin_url" not in response.json()["items"][0]["data"]
    assert workspace.requests[1].url.path == "/v1/domain-lookup"
    assert workspace.requests[1].url.params["domain"] == "fixture.test"
    assert "'=formula" in client.get("/api/lookups/export").text
    oversized = client.post("/api/lookups/single", content=b"x" * (301 * 1024))
    assert oversized.status_code == 413


@pytest.mark.parametrize(("provider_link", "accepted", "legacy_miss"), [
    ("https://www.linkedin.com/company/fixture-business/", True, False),
    ("https://www.linkedin.com/school/fixture-university/", True, True),
    ("https://www.linkedin.com/in/individual/", False, False),
    ("https://example.test/school/fixture-university/", False, False),
    (None, False, False),
])
def test_saved_company_linkedin_reuses_result(workspace, provider_link, accepted, legacy_miss):
    client = workspace.client
    sign_in_admin(client)
    lookup_row = lookup(client, "8.8.8.8").json()["items"][0]
    company_url = "/api/companies/" + lookup_row["company_id"]
    endpoint = company_url + "/linkedin"
    if legacy_miss:
        with workspace.app.state.sessions.begin() as db:
            saved = db.get(Lookup, lookup_row["id"])
            saved.data = {**saved.data, "linkedin_status": "unavailable"}
        assert "linkedin_status" not in client.get(company_url).json()["company"]["data"]
    workspace.provider_response[None] = (200, {"organizationSocialLinks": {"organizationLinkedinUrl": provider_link}},
                                         {"x-credits-consumed": "10"})

    result = client.post(endpoint)
    expected = provider_link if accepted else None
    assert result.status_code == 200, result.text
    assert result.json()["linkedin_url"] == expected
    assert client.post(endpoint).json()["linkedin_url"] == expected
    assert [req.url.path for req in workspace.requests] == ["/v1/ip-lookup", "/v1/domain-lookup"]
    assert workspace.requests[-1].url.params["domain"] == "fixture.test"
    assert client.get("/api/providers/usage").json()["reported_credits"] == 30
    details = client.get(company_url).json()["company"]["data"]
    export = client.get("/api/lookups/export").text
    if expected:
        assert expected == details["linkedin_url"]
        assert expected in export
    else:
        assert details["linkedin_status"] == "unavailable"
    assert "linkedin_url" in export.splitlines()[0]


@pytest.mark.parametrize("link", [
    "https://www.linkedin.com/company/fixture-business/",
    "https://www.linkedin.com/school/fixture-university/",
])
def test_automatic_company_enrichment_queries_shared_domain_once_in_batch(workspace, link):
    client = workspace.client
    sign_in_admin(client)
    workspace.app.state.settings.leadboxer_domain_enrichment = True
    workspace.provider_response[None] = (200, {"organizationSocialLinks": {"organizationLinkedinUrl": link}}, {})
    response = client.post("/api/lookups/bulk", json={"ip_addresses": ["8.8.8.8", "9.9.9.9"]})
    assert response.status_code == 200, response.text
    assert [row["data"]["linkedin_url"] for row in response.json()["items"]] == [link, link]
    assert [req.url.path for req in workspace.requests].count("/v1/domain-lookup") == 1
