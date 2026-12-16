    [CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
function Start-SignalworkDatabase {
    $pgBin = 'C:\Program Files\PostgreSQL\18\bin'
    $pgIsReady = Join-Path $pgBin 'pg_isready.exe'
    $pgCtl = Join-Path $pgBin 'pg_ctl.exe'
    if (-not (Test-Path -LiteralPath $pgIsReady -PathType Leaf) -or -not (Test-Path -LiteralPath $pgCtl -PathType Leaf)) {
        throw 'The PostgreSQL 18 utilities could not be found.'
    }

    & $pgIsReady -h 127.0.0.1 -p 55432 -t 3
    $readiness = $LASTEXITCODE
    if ($readiness -eq 0) { return }
    if ($readiness -notin 1, 2) { throw 'Could not check PostgreSQL readiness on port 55432.' }

    $signalworkData = Join-Path $env:LOCALAPPDATA 'Signalwork\postgres-data'
    $versionFile = Join-Path $signalworkData 'PG_VERSION'
    if (-not (Test-Path -LiteralPath $versionFile -PathType Leaf) -or
        -not (Test-Path -LiteralPath (Join-Path $signalworkData 'postgresql.conf') -PathType Leaf)) {
        throw "The existing Signalwork database directory could not be found at $signalworkData."
    }
    if ((Get-Content -LiteralPath $versionFile -Raw).Trim() -ne '18') {
        throw "The existing Signalwork database at $signalworkData requires a different PostgreSQL version."
    }

    & $pgCtl status -D $signalworkData | Out-Null
    $clusterStatus = $LASTEXITCODE
    if ($clusterStatus -eq 3 -and $readiness -eq 2) {
        $serverLog = Join-Path (Split-Path -Parent $signalworkData) 'postgres-server.log'
        Write-Host 'Starting the existing Signalwork PostgreSQL server on port 55432...'
        & $pgCtl start -D $signalworkData -l $serverLog -o '-h 127.0.0.1 -p 55432' -w -t 60
        if ($LASTEXITCODE -ne 0) { throw "PostgreSQL did not finish starting. See $serverLog." }
    }
    elseif ($clusterStatus -eq 0 -or $readiness -eq 1) {
        Write-Host 'Waiting for PostgreSQL to accept connections...'
        $deadline = [DateTime]::UtcNow.AddSeconds(60)
        do {
            & $pgIsReady -q -h 127.0.0.1 -p 55432 -t 1
            if ($LASTEXITCODE -eq 0) { return }
            Start-Sleep -Seconds 1
        } while ([DateTime]::UtcNow -lt $deadline)
        throw 'PostgreSQL did not become ready on port 55432.'
    }
    else {
        throw "Could not determine the status of the Signalwork database at $signalworkData."
    }

    & $pgIsReady -h 127.0.0.1 -p 55432 -t 3
    if ($LASTEXITCODE -ne 0) { throw 'PostgreSQL started but is unavailable on port 55432.' }
}

function Test-RunningSignalwork {
    $client = [System.Net.Sockets.TcpClient]::new()
    try {
        $client.Connect('127.0.0.1', 8000)
    }
    catch [System.Net.Sockets.SocketException] {
        if ($_.Exception.SocketErrorCode -eq [System.Net.Sockets.SocketError]::ConnectionRefused) {
            return $false
        }
        throw
    }
    finally {
        $client.Dispose()
    }

    $root = 'http://127.0.0.1:8000'
    try {
        $identity = Invoke-RestMethod -Uri "$root/openapi.json" -TimeoutSec 3 -MaximumRedirection 0
        if ($identity.info.title -ne 'Signalwork API') {
            throw 'Unrecognized application.'
        }
        $health = Invoke-RestMethod -Uri "$root/api/health" -TimeoutSec 3 -MaximumRedirection 0
        if ($health.status -ne 'ok') {
            throw 'Unhealthy application.'
        }
    }
    catch {
        throw 'Port 8000 is already occupied, and a healthy Signalwork backend could not be verified. Check the existing server before starting another one.'
    }

    Write-Host "Signalwork is already running at $root and the database is healthy."
    return $true
}

function Start-SignalworkBackend {
    $python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
    $envFile = Join-Path $PSScriptRoot '.env'
    $pgBin = 'C:\Program Files\PostgreSQL\18\bin'
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
        throw 'The backend virtual environment is missing. Create .venv and install requirements.txt first.'
    }
    if (-not (Test-Path -LiteralPath (Join-Path $pgBin 'libpq.dll') -PathType Leaf)) {
        throw 'The installed PostgreSQL 18 client library could not be found.'
    }

    Start-SignalworkDatabase

    $previousUrl = $env:DATABASE_URL
    $previousDriver = $env:PSYCOPG_IMPL
    $previousPath = $env:Path
    $env:PSYCOPG_IMPL = 'python'
    $env:Path = "$pgBin;$previousPath"
    Remove-Item Env:DATABASE_URL -ErrorAction SilentlyContinue

    $probe = @'
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

from app.config import Settings
from app.db import database

settings = Settings()
try:
    url = make_url(settings.database_url)
except SQLAlchemyError:
    raise SystemExit(1)
if (url.drivername, url.host, url.port, url.username, url.database) != (
    "postgresql+psycopg", "127.0.0.1", 55432, "signalwork", "signalwork"
):
    raise SystemExit(1)
if not url.password or url.password == "YOUR_DATABASE_PASSWORD":
    raise SystemExit(1)

engine, _ = database(settings.database_url)
try:
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
except SQLAlchemyError:
    raise SystemExit(1)
finally:
    engine.dispose()
'@

    Push-Location -LiteralPath $PSScriptRoot
    try {
        $probe | & $python -
        $needsPassword = $LASTEXITCODE -ne 0
        if ($needsPassword) {
            $secret = Read-Host 'Enter your raw signalwork PostgreSQL password' -AsSecureString
            try {
                if ($secret.Length -eq 0) {
                    throw 'Enter the same password that worked in psql.'
                }
                $encoded = [uri]::EscapeDataString(([System.Net.NetworkCredential]::new('', $secret)).Password)
                $env:DATABASE_URL = "postgresql+psycopg://signalwork:$($encoded)@127.0.0.1:55432/signalwork"
            }
            finally {
                $secret.Dispose()
                Remove-Variable secret, encoded -ErrorAction SilentlyContinue
            }

            $probe | & $python -
            if ($LASTEXITCODE -ne 0) {
                throw 'PostgreSQL rejected the connection. Enter the raw password that worked in psql. The .env file was preserved.'
            }
        }

        & $python -m alembic upgrade head
        if ($LASTEXITCODE -ne 0) {
            throw 'Alembic failed. See the migration error above. The .env file was preserved.'
        }

        if ($needsPassword) {
            $utf8 = [System.Text.UTF8Encoding]::new($false)
            $contents = if ([IO.File]::Exists($envFile)) { [IO.File]::ReadAllText($envFile) } else { '' }
            $contents = [regex]::Replace($contents, '(?m)^[ \t]*(?:export[ \t]+)?DATABASE_URL[ \t]*=[^\r\n]*(?:\r?\n|$)', '')
            if ($contents.Length -gt 0 -and -not $contents.EndsWith([string][char]10)) {
                $contents += [Environment]::NewLine
            }
            $contents += "DATABASE_URL=$env:DATABASE_URL" + [Environment]::NewLine

            $tempEnv = Join-Path $PSScriptRoot ('.env.localsetup.' + [guid]::NewGuid().ToString('N'))
            try {
                [IO.File]::WriteAllText($tempEnv, $contents, $utf8)
                if ([IO.File]::Exists($envFile)) {
                    [IO.File]::Replace($tempEnv, $envFile, [NullString]::Value)
                }
                else {
                    [IO.File]::Move($tempEnv, $envFile)
                }
            }
            finally {
                if ([IO.File]::Exists($tempEnv)) {
                    [IO.File]::Delete($tempEnv)
                }
            }
            Write-Host 'Verified the local database and saved DATABASE_URL in .env.'
        }

        & $python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log
        if ($LASTEXITCODE -ne 0) {
            throw 'Uvicorn failed to start. See the server error above.'
        }
    }
    finally {
        Pop-Location
        $env:DATABASE_URL = $previousUrl
        $env:PSYCOPG_IMPL = $previousDriver
        $env:Path = $previousPath
    }
}

if (Test-RunningSignalwork) {
    return
}

$startupLock = [System.Threading.Mutex]::new($false, 'Local\Signalwork.Backend.8000')
$lockAcquired = $false
try {
    try {
        $lockAcquired = $startupLock.WaitOne(0)
    }
    catch [System.Threading.AbandonedMutexException] {
        $lockAcquired = $true
    }
    if (-not $lockAcquired) {
        Write-Host 'Signalwork is already starting in another window.'
        return
    }
    if (-not (Test-RunningSignalwork)) {
        Start-SignalworkBackend
    }
}
finally {
    if ($lockAcquired) {
        $startupLock.ReleaseMutex()
    }
    $startupLock.Dispose()
}
