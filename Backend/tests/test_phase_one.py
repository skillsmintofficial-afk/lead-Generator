import os
import re
from dataclasses import dataclass
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine, select
from sqlalchemy.engine import make_url
from sqlalchemy.schema import CreateSchema, DropSchema

from app import auth
from app.config import Settings
from app.db import Base, Lookup, Provider, User
from app.main import create_app

PASSWORD = "workspace-example-123"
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
            request.url.params.get("ip"), (200, {"ipOrganization": "Fixture Business", "ipDomain": "fixture.test",
                                                "ipUsageType": "COM", "ipCity": "Fixture City"},
                                            {"x-credits-consumed": "20", "x-credits-remaining": "120"})
        )
        return httpx.Response(code, json=fields, headers=headers)

    settings = Settings(_env_file=None, database_url=database_url, app_env="test", leadboxer_api_key=SecretStr("test-key"),
                        smtp_host="smtp.example.test", smtp_from="reset@example.test", leadboxer_domain_enrichment=False)
    app = create_app(settings, httpx.MockTransport(vendor))
    Base.metadata.create_all(app.state.engine)
    with app.state.sessions.begin() as db:
        db.add(Provider(id="leadboxer", name="LeadBoxer", active=True))
    with TestClient(app, headers=CLIENT_HEADERS) as client:
        yield Workspace(app, client, requests, replies)


def create_customer(client, email="customer@example.com"):
    response = client.post("/api/auth/register", json={"email": email, "password": PASSWORD, "full_name": "Workspace User"})
    assert response.status_code == 201, response.text
    return response.json()


def lookup(client, ip):
    return client.post("/api/lookups/single", json={"ip_address": ip})


def test_authentication_and_logout(workspace):
    client = workspace.client
    assert client.get("/api/auth/me").status_code == 401
    assert client.post("/api/auth/register", headers={"Origin": "https://other.example"},
                       json={"email": "customer@example.com", "password": PASSWORD, "full_name": "Customer"}).status_code == 403
    user = create_customer(client)
    assert user["is_admin"] is False
    assert client.get("/api/auth/me").json()["id"] == user["id"]
    assert client.get("/api/admin/providers").status_code == 403
    assert client.post("/api/auth/logout").status_code == 204
    assert client.get("/api/auth/me").status_code == 401
    assert client.post("/api/auth/login", json={"email": user["email"], "password": "wrong"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": user["email"], "password": PASSWORD}).status_code == 200


def test_match_persistence_search_export_and_tenant_isolation(workspace):
    client = workspace.client
    create_customer(client)
    result = lookup(client, "8.8.8.8")
    assert result.status_code == 200, result.text
    row = result.json()["items"][0]
    assert workspace.requests[0].url.path == "/v1/ip-lookup"
    assert workspace.requests[0].url.params["ip"] == "8.8.8.8"
    assert row["data"]["company"] == "Fixture Business"
    assert row["status"] == "matched"
    assert client.get("/api/dashboard").json()["matched"] == 1
    assert client.get("/api/lookups/history", params={"status": "matched", "q": "fixture"}).json()["total"] == 1
    assert client.get("/api/lookups/history", params={"q": "%"}).json()["total"] == 0
    assert client.get("/api/lookups/export", params={"q": "fixture"}).text.count("8.8.8.8") == 1
    assert client.get("/api/providers/usage").json()["reported_credits"] == 20
    assert "last_reported_balance" not in client.get("/api/providers/usage").json()
    assert client.get("/api/companies").json()["total"] == 1
    company = "/api/companies/" + row["company_id"]
    lookup_url = "/api/lookups/" + row["id"]
    assert client.get(company).status_code == 200
    assert client.get(lookup_url).status_code == 200
    assert client.post("/api/auth/logout").status_code == 204
    create_customer(client, "second@example.com")
    assert client.get(company).status_code == 404
    assert client.get(lookup_url).status_code == 404
    assert client.get("/api/lookups/history").json()["total"] == 0
    other = lookup(client, "9.9.9.9").json()["items"][0]
    assert other["company_id"] == row["company_id"]
    assert client.get(company).json()["items"][0]["ip_address"] == "9.9.9.9"
    assert client.get(company).json()["total"] == 1
    assert "8.8.8.8" not in client.get("/api/lookups/export").text


@pytest.mark.parametrize("ip", ["192.0.2.10", "2001:db8::10", "127.0.0.1", "ff02::1", "100.64.0.1", "::ffff:10.0.0.3"])
def test_rejects_nonpublic_ips_without_provider_requests(workspace, ip):
    create_customer(workspace.client)
    assert lookup(workspace.client, ip).status_code == 422
    assert not workspace.requests


def test_csv_and_unmatched_status(workspace):
    client = workspace.client
    create_customer(client)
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
    create_customer(client)
    workspace.provider_response["1.1.1.1"] = (429, {}, {"Retry-After": "30"})
    response = client.post("/api/lookups/bulk", json={"ip_addresses": ["8.8.8.8", "1.1.1.1", "9.9.9.9"]})
    assert response.status_code == 200, response.text
    batch = response.json()
    assert [row["status"] for row in batch["items"]] == ["matched", "error"]
    assert batch["unprocessed"] == ["9.9.9.9"]
    assert batch["retry_after"] == 30
    assert len(workspace.requests) == 2
    assert client.get("/api/lookups/history").json()["total"] == 2


def test_admin_toggle_and_suspend(workspace):
    client = workspace.client
    user = create_customer(client)
    with workspace.app.state.sessions.begin() as db:
        db.add(User(full_name="Admin", email="admin@example.com", password_hash=auth.passwords.hash(PASSWORD), is_admin=True))
    with TestClient(workspace.app, headers=CLIENT_HEADERS) as admin:
        assert admin.post("/api/auth/login", json={"email": "admin@example.com", "password": PASSWORD}).json()["is_admin"]
        provider = admin.get("/api/admin/providers").json()["items"][0]
        assert provider["key_configured"] and "test-key" not in str(provider)
        validation = admin.post("/api/admin/providers/leadboxer/validate", json={"ip_address": "8.8.8.8"})
        assert validation.status_code == 200 and validation.json()["accepted"]
        assert admin.get("/api/admin/usage").json()["last_reported_balance"] == 120
        assert admin.put("/api/admin/providers/leadboxer", json={"active": False}).status_code == 200
        assert lookup(client, "8.8.8.8").status_code == 503
        assert admin.put("/api/admin/providers/leadboxer", json={"active": True}).status_code == 200
        assert admin.put("/api/admin/users/" + user["id"], json={"active": False}).status_code == 200
        assert client.get("/api/auth/me").status_code == 401


def test_password_reset_token_one_time_and_account_deletion(workspace, monkeypatch):
    sent = []
    monkeypatch.setattr(auth, "send_reset_email", lambda *args: sent.append(args))
    client = workspace.client
    user = create_customer(client)
    assert client.post("/api/auth/forgot-password", json={"email": user["email"]}).status_code == 202
    assert len(sent) == 1 and re.fullmatch(r"[a-zA-Z0-9_-]+", sent[0][2])
    credentials = {"token": sent[0][2], "password": "updated-password-123"}
    assert client.post("/api/auth/reset-password", json=credentials).status_code == 204
    assert client.get("/api/auth/me").status_code == 401
    assert client.post("/api/auth/reset-password", json=credentials).status_code == 400
    assert client.post("/api/auth/login", json={"email": user["email"], "password": credentials["password"]}).status_code == 200
    assert lookup(client, "8.8.8.8").status_code == 200
    assert client.request("DELETE", "/api/settings/account", json={"password": credentials["password"]}).status_code == 204
    assert client.get("/api/auth/me").status_code == 401
    with workspace.app.state.sessions() as db:
        assert db.scalar(select(User).where(User.id == user["id"])) is None


def test_formula_escape_body_limit_and_enrichment_opt_in(workspace):
    client = workspace.client
    create_customer(client)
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
def test_saved_company_linkedin_is_tenant_scoped_and_reuses_result(workspace, provider_link, accepted, legacy_miss):
    client = workspace.client
    create_customer(client)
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

    assert client.post("/api/auth/logout").status_code == 204
    create_customer(client, "different@example.com")
    assert client.post(endpoint).status_code == 404
    assert len(workspace.requests) == 2


@pytest.mark.parametrize("link", [
    "https://www.linkedin.com/company/fixture-business/",
    "https://www.linkedin.com/school/fixture-university/",
])
def test_automatic_company_enrichment_queries_shared_domain_once_in_batch(workspace, link):
    client = workspace.client
    create_customer(client)
    workspace.app.state.settings.leadboxer_domain_enrichment = True
    workspace.provider_response[None] = (200, {"organizationSocialLinks": {"organizationLinkedinUrl": link}}, {})
    response = client.post("/api/lookups/bulk", json={"ip_addresses": ["8.8.8.8", "9.9.9.9"]})
    assert response.status_code == 200, response.text
    assert [row["data"]["linkedin_url"] for row in response.json()["items"]] == [link, link]
    assert [req.url.path for req in workspace.requests].count("/v1/domain-lookup") == 1
