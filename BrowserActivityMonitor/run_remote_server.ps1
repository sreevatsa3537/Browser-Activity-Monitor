$ErrorActionPreference = 'Stop'
Write-Host 'Browser Activity Monitor - remote dashboard server' -ForegroundColor Cyan
$dashboard = Read-Host 'Dashboard hostname (for example monitor.example.com)'
$ingest = Read-Host 'Device ingest hostname (for example ingest.example.com)'
if ([string]::IsNullOrWhiteSpace($dashboard) -or [string]::IsNullOrWhiteSpace($ingest)) { throw 'Both hostnames are required.' }
if ($dashboard -eq $ingest) { throw 'Use separate hostnames for dashboard and device ingestion.' }
$user = Read-Host 'Dashboard username'
if ([string]::IsNullOrWhiteSpace($user)) { throw 'Username is required.' }
$secure = Read-Host 'Dashboard password (minimum 14 characters)' -AsSecureString
$bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try { $plain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr) }
finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
if ($plain.Length -lt 14) { throw 'Password must contain at least 14 characters.' }
$env:REMOTE_DASHBOARD_HOST = $dashboard.ToLowerInvariant()
$env:REMOTE_INGEST_HOST = $ingest.ToLowerInvariant()
$env:REMOTE_ADMIN_USER = $user
$env:REMOTE_ADMIN_PASSWORD = $plain
Write-Host 'Starting local API on 127.0.0.1:8766. Configure Cloudflare Tunnel to route both hostnames here.' -ForegroundColor Green
try { py (Join-Path $PSScriptRoot 'remote_server.py') }
finally {
    Remove-Item Env:REMOTE_ADMIN_PASSWORD -ErrorAction SilentlyContinue
    Remove-Item Env:REMOTE_ADMIN_USER -ErrorAction SilentlyContinue
    Remove-Item Env:REMOTE_DASHBOARD_HOST -ErrorAction SilentlyContinue
    Remove-Item Env:REMOTE_INGEST_HOST -ErrorAction SilentlyContinue
    $plain = $null
}
