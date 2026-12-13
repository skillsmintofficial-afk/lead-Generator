import asyncio
import logging
import re
from dataclasses import dataclass
from time import monotonic
from typing import Protocol
from urllib.parse import urlsplit

import httpx

logger = logging.getLogger("signalwork.provider")
BASE_URL = "https://api.leadboxer.com"
PROVIDER_ID = "leadboxer"


@dataclass
class ProviderResponse:
    operation: str
    status: str
    data: dict
    credits_used: int | None = None
    credits_remaining: int | None = None
    retry_after: int | None = None
    sent: bool = True


class IdentificationProvider(Protocol):
    @property
    def configured(self) -> bool: ...

    async def identify_ip(self, ip: str) -> ProviderResponse: ...

    async def enrich_company(self, domain: str) -> ProviderResponse: ...


def value(data: dict, field: str) -> str | None:
    item = data.get(field)
    return (item.strip()[:500] or None) if isinstance(item, str) else None


def domain_name(value: str | None) -> str | None:
    if not value:
        return None
    domain = value.rstrip(".").lower().removeprefix("www.")
    if len(domain) > 253 or "." not in domain:
        return None
    if all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", item) for item in domain.split(".")):
        return domain if not domain.rsplit(".", 1)[-1].isdigit() else None
    return None


def linkedin_url(value: str | None) -> str | None:
    if not value:
        return None
    try:
        url = urlsplit(value)
        if (url.scheme == "https" and url.netloc.lower() in {"linkedin.com", "www.linkedin.com"}
                and re.fullmatch(r"/(?:company|school)/[^/]+(?:/.*)?", url.path)):
            return value
    except ValueError:
        pass
    return None


def number(value: str | None) -> int | None:
    if value and value.isascii() and value.isdigit() and len(value) < 10:
        return int(value)
    return None


def fields(data: dict) -> dict:
    return {name: item for name, item in data.items() if item is not None}


class LeadBoxer:
    def __init__(self, client: httpx.AsyncClient, key: str):
        self.client = client
        self.key = key.strip()
        self._lock = asyncio.Lock()
        self._paused_until = 0.0

    @property
    def configured(self) -> bool:
        return bool(self.key)

    async def identify_ip(self, ip: str) -> ProviderResponse:
        result = await self._get("ip_lookup", "/v1/ip-lookup", {"ip": ip})
        if result.status != "ok":
            return result
        raw = result.data
        name = value(raw, "ipOrganization")
        isp = value(raw, "ipIsp")
        domain = domain_name(value(raw, "ipDomain"))
        usage_type = value(raw, "ipUsageType")
        # The endpoint may have network and geolocation even without a business match.
        company_evidence = bool(name or domain)
        if usage_type in {"RES", "MOB"} or (name and isp and name.casefold() == isp.casefold()
                                           and usage_type not in {"COM", "EDU", "GOV"}):
            company_evidence = False
        result.status = "matched" if company_evidence else "unmatched"
        result.data = fields({
            "company": name[:300] if name and company_evidence else None,
            "domain": domain if company_evidence else None,
            "ip_country": value(raw, "ipCountryName"),
            "ip_region": value(raw, "ipRegionName"), "ip_city": value(raw, "ipCity"),
            "isp": isp, "classification": usage_type, "ip_range": value(raw, "ipRange"),
        })
        return result

    async def enrich_company(self, domain: str) -> ProviderResponse:
        result = await self._get("domain_lookup", "/v1/domain-lookup", {"domain": domain})
        if result.status != "ok":
            return result
        raw = result.data
        address = raw.get("organizationAddress")
        address = address if isinstance(address, dict) else {}
        social = raw.get("organizationSocialLinks")
        social = social if isinstance(social, dict) else {}
        result.data = fields({
            "industry": value(raw, "organizationIndustryName") or value(raw, "organizationIndustryGroup"),
            "employee_range": value(raw, "organizationEmployeeCountRangeName"),
            "street": value(address, "organizationStreetName"), "city": value(address, "organizationCity"),
            "region": value(address, "organizationState"), "country": value(address, "organizationCountry"),
            "postal_code": value(address, "organizationPostalCode"),
            "linkedin_url": linkedin_url(value(social, "organizationLinkedinUrl")),
        })
        return result

    async def _get(self, operation: str, path: str, params: dict[str, str]) -> ProviderResponse:
        if not self.key:
            return ProviderResponse(operation, "not_configured", {}, sent=False)
        async with self._lock:
            remaining = self._paused_until - monotonic()
            if remaining > 0:
                return ProviderResponse(operation, "rate_limited", {}, retry_after=int(remaining) + 1, sent=False)
            try:
                async with asyncio.timeout(6):
                    response = await self.client.get(
                        BASE_URL + path, params=params, headers={"x-api-key": self.key, "Accept": "application/json"},
                    )
            except (httpx.HTTPError, TimeoutError) as error:
                logger.warning("provider_request_failed operation=%s type=%s", operation, type(error).__name__)
                return ProviderResponse(operation, "provider_unavailable", {})

            status = response.status_code
            credits_used = number(response.headers.get("x-credits-consumed"))
            credits_remaining = number(response.headers.get("x-credits-remaining"))
            result = ProviderResponse(operation, "provider_unavailable", {}, credits_used, credits_remaining)
            if status == 200:
                try:
                    data = response.json()
                    if isinstance(data, dict) and not data.get("error"):
                        result.status, result.data = "ok", data
                except ValueError:
                    pass
            elif status == 404:
                result.status = "unmatched"
            elif status == 429:
                delay = number(response.headers.get("retry-after")) or number(response.headers.get("x-ratelimit-reset")) or 60
                self._paused_until = monotonic() + delay
                result.status, result.retry_after = "rate_limited", delay
            elif status == 402:
                result.status = "credits_exhausted"
            elif status in {401, 403}:
                result.status = "credentials_rejected"
            logger.info("provider_response operation=%s http_status=%d result=%s", operation, status, result.status)
            return result
