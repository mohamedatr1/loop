# Loop one-command launcher (Windows). From the repo root:  .\start.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path ".env")) {
  Write-Host "First run: creating .env with a generated secret..."
  $secret = python -c "import secrets; print(secrets.token_urlsafe(48))"
  Set-Content .env "LOOP_SECRET_KEY=$secret`nLOOP_ALLOW_REGISTRATION=true`nDATABASE_URL=sqlite:///./loop.db`n"
}

# PostgreSQL keeper (persistent local cluster, no Docker needed)
if (-not (Test-Path "pg_uri_live.txt")) {
  Write-Host "Starting local PostgreSQL (first run initializes the cluster)..."
  Start-Process python -ArgumentList "scripts\run_live_postgres.py" -WindowStyle Hidden
  for ($i=0; $i -lt 40; $i++) { if (Test-Path "pg_uri_live.txt") { break }; Start-Sleep 2 }
  if (Test-Path "pg_uri_live.txt") { python scripts\set_pg_env.py }
}

Write-Host "Starting Loop backend on http://localhost:8000 ..."
Start-Process python -ArgumentList "-m","uvicorn","app.main:app","--app-dir","backend","--host","127.0.0.1","--port","8000" -WindowStyle Hidden
Start-Sleep 6

Write-Host "Starting Loop dashboard on http://localhost:3000 ..."
$env:NEXT_PUBLIC_API_BASE = "http://localhost:8000"
if (-not (Test-Path "frontend\.next\BUILD_ID")) { Push-Location frontend; npm install; npm run build; Pop-Location }
Start-Process npm -ArgumentList "start","--","-p","3000","-H","127.0.0.1" -WindowStyle Hidden

Start-Sleep 4
if (Test-Path ".dev-creds.txt") {
  $key = (Select-String -Path .dev-creds.txt -Pattern "API Key: (\S+)").Matches.Groups[1].Value
  $pid_ = (Select-String -Path .dev-creds.txt -Pattern "Project ID: (\S+)").Matches.Groups[1].Value
  Start-Process "http://localhost:3000/?loop_key=$key&loop_project=$pid_"
  Write-Host "Opened dashboard with your saved project connection."
} else {
  Start-Process "http://localhost:3000/"
  Write-Host "Opened dashboard. Create an account (Overview -> Create account) or bootstrap: POST /v1/auth/bootstrap"
}
Write-Host "Loop is starting. Backend: http://localhost:8000/docs  Dashboard: http://localhost:3000"
