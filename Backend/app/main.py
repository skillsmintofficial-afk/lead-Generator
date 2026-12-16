import logging
from asyncio import Lock
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.datastructures import Headers, MutableHeaders

from . import admin, auth, lookups
from .config import Settings, get_settings
from .db import database
from .limits import RateLimits
from .provider import PROVIDER_ID, LeadBoxer

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger("signalwork")
MAX_REQUEST = 300 * 1024


class APIGuard:
    def __init__(self, app, settings: Settings):
        self.app = app
        self.settings = settings

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith("/api/"):
            await self.app(scope, receive, send)
            return

        async def secure_headers(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Cache-Control"] = "no-store"
                headers["X-Content-Type-Options"] = "nosniff"
                headers["Referrer-Policy"] = "no-referrer"
            await send(message)

        async def reject(status: int, detail: str):
            await JSONResponse({"detail": detail}, status_code=status)(scope, receive, secure_headers)

        if scope["method"] in {"POST", "PUT", "PATCH", "DELETE"}:
            headers = Headers(scope=scope)
            origin = headers.get("origin")
            if headers.get("x-signalwork-client") != "1" or (origin is not None and origin not in self.settings.allowed_origins):
                await reject(403, "This request must come from the application.")
                return
            length = headers.get("content-length", "0")
            if not length.isascii() or not length.isdigit() or len(length) > 10 or int(length) > MAX_REQUEST:
                await reject(413, "The request is too large.")
                return
            body = bytearray()
            more = True
            while more:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                body.extend(message.get("body", b""))
                if len(body) > MAX_REQUEST:
                    await reject(413, "The request is too large.")
                    return
                more = message.get("more_body", False)
            original_receive = receive
            delivered = False

            async def buffered_receive():
                nonlocal delivered
                if delivered:
                    return await original_receive()
                delivered = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}

            receive = buffered_receive
        await self.app(scope, receive, secure_headers)


def create_app(settings: Settings | None = None, transport: httpx.AsyncBaseTransport | None = None) -> FastAPI:
    settings = settings or get_settings()
    engine, sessions = database(settings.database_url)

    @asynccontextmanager
    async def lifespan(app):
        async with httpx.AsyncClient(transport=transport, follow_redirects=False, trust_env=False) as client:
            app.state.providers = {PROVIDER_ID: LeadBoxer(client, settings.leadboxer_api_key.get_secret_value())}
            yield
        engine.dispose()

    app = FastAPI(title="Signalwork API", version="0.1.0", lifespan=lifespan,
                  docs_url=None if settings.app_env == "production" else "/docs",
                  redoc_url=None, openapi_url=None if settings.app_env == "production" else "/openapi.json")
    app.state.settings = settings
    app.state.sessions = sessions
    app.state.engine = engine
    app.state.rates = RateLimits()
    app.state.company_enrichment_lock = Lock()
    app.add_middleware(APIGuard, settings=settings)
    app.include_router(auth.router)
    app.include_router(lookups.router)
    app.include_router(admin.router)

    @app.get("/api/health")
    def health():
        try:
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
        except SQLAlchemyError:
            return JSONResponse({"status": "unavailable"}, status_code=503)
        return {"status": "ok"}

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, error: RequestValidationError):
        fields = list(dict.fromkeys(str(item["loc"][-1]) for item in error.errors()))
        return JSONResponse({"detail": "Check the highlighted request fields and try again.",
                             "fields": fields}, status_code=422)

    @app.exception_handler(SQLAlchemyError)
    async def database_error(_request: Request, error: SQLAlchemyError):
        logger.error("database_error type=%s", type(error).__name__)
        return JSONResponse({"detail": "The workspace database is temporarily unavailable."}, status_code=503)

    return app


app = create_app()
