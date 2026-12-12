# Signalwork · Phase 1

Signalwork is the working brand for a B2B IP-to-company lookup application. Customers can submit public IPv4 or IPv6 addresses individually, in batches, or via CSV. Results are stored in their workspace and can be reviewed, filtered, and exported. Phase 1 contains the public site, account flows, customer workspace, and administration.

## Project layout

| Folder | Contents |
| --- | --- |
| `Frontend/` | React, TypeScript, Vite, Tailwind CSS, React Router, Axios and Lucide |
| `Backend/` | FastAPI, Pydantic, SQLAlchemy, Alembic, PostgreSQL, LeadBoxer adapter and tests |
| `compose.yaml` | Optional local PostgreSQL service |

## Local setup on Windows

Use Python 3.12, Node.js 22.12 or newer, and PostgreSQL 16 or newer. Run the commands from the project root unless a block changes directories.

### 1. PostgreSQL

With a running PostgreSQL server, create a dedicated database and login role, then put your connection string in `Backend/.env` as `DATABASE_URL`. URL-encode special characters in the password. The role needs to own the application database or have permission to create the application schema and tables.

Alternatively, if you have Docker running:

```powershell
docker compose up -d --wait db
```

The Compose service uses the development database URL already shown in `Backend/.env.example`.

### 2. Backend, database migrations, and LeadBoxer key

Open `Backend/.env` and set `LEADBOXER_API_KEY` to the key from your LeadBoxer account. The file is ignored by Git. If the file is missing in a fresh checkout, copy `Backend/.env.example` to `Backend/.env` first. The backend loads this file relative to its source directory. Nothing in the frontend requires the key.

```powershell
Set-Location Backend
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

A database migrated for the first time has LeadBoxer selected. Add the key and restart the backend to use it. Registration and the workspaces are available with the provider unconfigured. For password reset email, set `SMTP_HOST`, `SMTP_PORT`, `SMTP_FROM` and the credentials required by the SMTP server. Align `APP_ORIGIN` with the browser's exact origin so form requests and password reset links work there.

### 3. Frontend

Use a second terminal.

```powershell
Set-Location Frontend
npm ci
npm run dev
```

Open [http://localhost:5173](http://localhost:5173). Vite forwards the same-origin `/api` requests to the backend. The backend health check is at `/api/health`.

If Windows Application Control blocks psycopg’s bundled library, use the PostgreSQL client already installed on Windows. Before starting the backend, set `PSYCOPG_IMPL=python` and put the installed PostgreSQL `bin` directory on the terminal session’s `PATH`.

### 4. Create an administrator when needed

Run the following command from `Backend`.

```powershell
.\.venv\Scripts\python.exe -m app.cli create-admin admin@your-domain.com
```

The CLI prompts for a password and creates a separate administrator account. Sign in with it to manage user access, enable or disable the provider, validate provider credentials with a test lookup, and see usage and audit activity. A test lookup can consume provider credits.

## Lookup behavior

- Single, bulk, and CSV lookup accept public IPv4 and IPv6. The examples in the forms use documentation ranges and are rejected by validation. Batch limits are 20 input rows and 256 KB per CSV. Use one `ip_address` header and UTF-8 encoding.
- The provider returns company and network signals with variable coverage. Signalwork suppresses residential and mobile organization matches, and stores an unmatched status when company evidence is unavailable. IP location is shown separately from the company address.
- By default, only the IP lookup endpoint is called. Set `LEADBOXER_DOMAIN_ENRICHMENT=true` to request available firmographics in a separate credit-consuming call. Some fields, including revenue, can be absent. The application displays returned values and leaves missing table cells empty.
- Upstream errors and unmatched addresses have distinct statuses. A provider limit can stop a batch partway. Completed rows remain saved, and the unprocessed entries can be loaded back into the form. Automatic credit-consuming retries are disabled.
- Credit counts are based on the provider's response headers. Customers see the usage attributable to their own account. Administrators can see the most recently reported shared provider balance.
- Notifications settings save the customer’s email preference. Phase 1 sends password reset email when SMTP is configured.

See the provider references for [IP lookup](https://developers.leadboxer.com/reference/lookupip), [domain lookup](https://developers.leadboxer.com/reference/lookupdomain), [authentication](https://developers.leadboxer.com/docs/authentication-api-keys), [rate limits](https://developers.leadboxer.com/docs/credits-rate-limits).

## Verification

Run the backend checks from `Backend`.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m alembic check
```

By default the test suite uses temporary SQLite files. Set `SIGNALWORK_TEST_POSTGRES_URL` to a test PostgreSQL connection string to run the same API tests in disposable schemas. Each run uses an isolated HTTP transport for vendor responses and does not spend LeadBoxer credits.

Run the frontend checks from `Frontend`.

```powershell
npm test
npm run build
```

## Production setup

1. Set `APP_ENV=production`, the HTTPS `APP_ORIGIN`, a cryptographically random `JWT_SECRET` of at least 32 characters, `DATABASE_URL`, and the provider and SMTP secrets in the hosting environment. Use a least-privilege database login for the running service and a migration role for schema changes.
2. Run `alembic upgrade head`. Serve `Frontend/dist/` after `npm ci` and `npm run build`. Route all `/api/` requests to Uvicorn on the same origin, and return `index.html` for frontend routes that do not correspond to static files. Use HTTPS. Allow the proxy enough time for bounded bulk requests. Avoid logging query strings or bodies containing IP data. Limit proxy trust to your own reverse proxy.
3. Run a single API process while using the in-process rate limiter and provider cooldown. Use shared throttling and provider coordination before running multiple processes. The application does not need a separate public CORS origin.
4. Set an appropriate retention period. Run `python -m app.cli purge-history --days 90` with your chosen number of days to clean up older lookups, usage, and audit entries. Schedule it in the hosting environment if needed.
5. Confirm that your LeadBoxer agreement covers your intended commercial display and export before onboarding paying customers. Insert any required notices in the public site.
