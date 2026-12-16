# Signalwork — Phase 1 (Admin Edition)

Signalwork is a B2B IP-to-company lookup application designed for a single administrator. It allows the administrator to submit public IPv4 and IPv6 addresses individually, in batches, or through CSV uploads; retrieve company information through LeadBoxer; review lookup history and company details; view available plain-text LinkedIn company and school URLs; and export lookup results to CSV.

## Phase 1 Features

- Single-administrator authentication.
- Protected application workspace and API endpoints.
- Individual IP address lookup.
- Bulk IP lookup.
- CSV-based IP lookup.
- Company information and enrichment through LeadBoxer.
- Automatic LinkedIn company and school URL display when available.
- Lookup history, filtering, and search.
- CSV export.
- Admin dashboard with usage and activity information.

LeadBoxer runs as a backend integration. Its API key is stored in backend environment variables and is never exposed in frontend code.

## Project Layout

| Folder | Contents |
|---|---|
| `Frontend/` | React, TypeScript, Vite, Tailwind CSS, React Router, Axios, and Lucide |
| `Backend/` | FastAPI, Pydantic, SQLAlchemy, Alembic, PostgreSQL, LeadBoxer integration, and tests |
| `compose.yaml` | Optional local PostgreSQL service |

## Technology Stack

- Frontend: React, TypeScript, Vite, Tailwind CSS.
- Backend: Python, FastAPI.
- Database: PostgreSQL.
- ORM and migrations: SQLAlchemy and Alembic.
- Company data provider: LeadBoxer.
- Authentication: Argon2 password hashing and HTTP-only JWT session cookies.

## Local Setup on Windows

Requirements:

- Python 3.12.
- Node.js 22.12 or newer.
- PostgreSQL 16 or newer.

### 1. PostgreSQL

Use a running PostgreSQL server and create a dedicated application database and login role.

Configure the database connection in `Backend/.env` using `DATABASE_URL`. URL-encode special characters in the password.

Docker is optional; a native PostgreSQL installation can be used instead.

### 2. Backend setup

Copy `Backend/.env.example` to `Backend/.env` and configure:

- `DATABASE_URL`: PostgreSQL connection string.
- `LEADBOXER_API_KEY`: LeadBoxer API key.
- `ADMIN_EMAIL`: Administrator email address.
- `ADMIN_PASSWORD_HASH`: Argon2 password hash.
- `JWT_SECRET`: Random secret of at least 32 characters.
- `APP_ENV`: `development` locally and `production` in deployment.
- `APP_ORIGIN`: Exact frontend origin. Multiple exact origins can be comma-separated if supported by the application configuration.

Install dependencies:

```powershell
Set-Location Backend
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Generate an administrator password hash:

```powershell
.\.venv\Scripts\python.exe -m app.cli hash-password
```

Put the generated hash in `ADMIN_PASSWORD_HASH` in `Backend/.env`.

Apply database migrations:

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
```

Start the backend:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

### 3. Frontend setup

Open a second terminal:

```powershell
Set-Location Frontend
npm ci
npm run dev
```

Open:

`http://localhost:5173/login`

Sign in using the configured administrator email and password.

## Verification

Run backend tests from `Backend/`:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m alembic check
```

Run frontend tests and production build from `Frontend/`:

```powershell
npm.cmd test
npm.cmd run build
```

## Production Deployment — Vercel

Signalwork uses two separate Vercel projects connected to the existing GitHub repository.

### Frontend project

- Connect the existing GitHub repository.
- Set the Root Directory to `Frontend`.
- Configure the production backend origin using the environment variable expected by the frontend proxy configuration.
- Verify the production domain and API proxy configuration.

### Backend project

- Connect the same existing GitHub repository.
- Set the Root Directory to `Backend`.
- Configure the required production environment variables:

  - `APP_ENV`
  - `APP_ORIGIN`
  - `DATABASE_URL`
  - `JWT_SECRET`
  - `ADMIN_EMAIL`
  - `ADMIN_PASSWORD_HASH`
  - `LEADBOXER_API_KEY`

Use the actual production database connection and exact frontend domain.

After changing Vercel environment variables, redeploy the relevant project.

### GitHub Updates

The existing GitHub repository is:

https://github.com/skillsmintofficial-afk/lead-Generator

When updating the project:

- Preserve the existing repository and Git history.
- Commit only the intended modified or new files.
- Include the updated README.
- Never commit `.env` files, API keys, passwords, database credentials, virtual environments, `node_modules`, or local database files.

Vercel deployments can run automatically when changes are pushed to the configured production branch.

## Security Notes

- Only the configured administrator should have access to the workspace.
- Protected API endpoints require authentication.
- Password hashes and API credentials must remain on the backend.
- Production secrets must be configured through Vercel environment variables.
- Never commit local or production secrets to GitHub.

## Phase 1 Scope

Phase 1 focuses on administrator access, IP-to-company lookup, company information, LinkedIn URL display, lookup history, and CSV export.

Website visitor tracking, automated visitor identification, individual contact identification, and other Phase 2 capabilities are outside the scope of this release.