$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..\..\backend")
if (-not (Test-Path ".venv\Scripts\python.exe")) {
    py -3.11 -m venv .venv
}
& ".\.venv\Scripts\python.exe" -m pip install -r requirements.txt
if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Arquivo .env criado. Edite-o antes de iniciar." -ForegroundColor Yellow
    exit 1
}
& ".\.venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
