#requires -Version 5.1
<#
    Inicializador local do sistema Gestao de Telefones (ambiente de testes).
    Salve este arquivo na pasta raiz do projeto, ao lado das pastas backend e frontend.
    Nao altera dados nem executa sincronizacoes/importacoes.
#>

$ErrorActionPreference = 'Stop'
try { $Host.UI.RawUI.WindowTitle = 'Gestao de Telefones - Inicializador' } catch {}

function Write-Step([string]$Message) {
    Write-Host "`n=== $Message ===" -ForegroundColor Cyan
}

function Quote-PowerShellLiteral([string]$Value) {
    return "'" + $Value.Replace("'", "''") + "'"
}

function Test-TcpPort([int]$Port) {
    $connections = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    return [bool]$connections
}

function Test-HttpEndpoint([string]$Url) {
    try {
        $null = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 3 -ErrorAction Stop
        return $true
    }
    catch {
        return $false
    }
}

function Start-PersistentPowerShellWindow([string]$CommandText) {
    $encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($CommandText))
    $powershellExe = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    Start-Process -FilePath $powershellExe -ArgumentList @(
        '-NoExit', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-EncodedCommand', $encoded
    ) | Out-Null
}

$ProjectRoot = $PSScriptRoot
$BackendPath = Join-Path $ProjectRoot 'backend'
$FrontendPath = Join-Path $ProjectRoot 'frontend'
$PythonPath = Join-Path $BackendPath '.venv\Scripts\python.exe'
$BackendUrl = 'http://127.0.0.1:8000'
$FrontendUrl = 'http://127.0.0.1:5173'

try {
    Write-Host 'INICIALIZADOR - GESTAO DE TELEFONES' -ForegroundColor White
    Write-Host "Pasta do projeto: $ProjectRoot" -ForegroundColor Gray
    Write-Host 'Modo: ambiente local de testes; nenhuma importacao ou sincronizacao sera executada.' -ForegroundColor Gray

    Write-Step '1/5 - Verificando arquivos do projeto'
    if (-not (Test-Path -LiteralPath $BackendPath -PathType Container)) {
        throw "Pasta backend nao encontrada: $BackendPath`nSalve este .ps1 na pasta raiz do projeto, ao lado de backend e frontend."
    }
    if (-not (Test-Path -LiteralPath $FrontendPath -PathType Container)) {
        throw "Pasta frontend nao encontrada: $FrontendPath`nSalve este .ps1 na pasta raiz do projeto, ao lado de backend e frontend."
    }
    if (-not (Test-Path -LiteralPath $PythonPath -PathType Leaf)) {
        throw "Python do ambiente virtual nao encontrado: $PythonPath"
    }
    Write-Host 'Estrutura e ambiente virtual encontrados.' -ForegroundColor Green

    Write-Step '2/5 - Verificando PostgreSQL'
    $PostgresService = Get-Service -Name 'postgresql-x64-18' -ErrorAction SilentlyContinue
    if (-not $PostgresService) {
        $PostgresService = Get-Service -Name '*postgres*' -ErrorAction SilentlyContinue |
            Select-Object -First 1
    }
    if (-not $PostgresService) {
        throw 'Nenhum servico PostgreSQL foi encontrado neste computador.'
    }
    if ($PostgresService.Status -ne 'Running') {
        Write-Host "Iniciando servico $($PostgresService.Name)..." -ForegroundColor Yellow
        try {
            Start-Service -Name $PostgresService.Name -ErrorAction Stop
            $PostgresService.WaitForStatus('Running', [TimeSpan]::FromSeconds(30))
        }
        catch {
            throw "Nao foi possivel iniciar o PostgreSQL. Execute o inicializador como Administrador. Detalhe: $($_.Exception.Message)"
        }
    }
    Write-Host "PostgreSQL ativo: $($PostgresService.Name)" -ForegroundColor Green

    Write-Step '3/5 - Testando conexao com o banco'
    Push-Location $BackendPath
    try {
        & $PythonPath -c "from app.db import engine; c=engine.connect(); c.close(); print('Conexao com PostgreSQL realizada com sucesso.')"
        if ($LASTEXITCODE -ne 0) {
            throw 'O teste de conexao com o banco falhou. Verifique backend\.env e PostgreSQL.'
        }
    }
    finally {
        Pop-Location
    }

    Write-Step '4/5 - Iniciando backend e frontend'
    if (Test-HttpEndpoint "$BackendUrl/openapi.json") {
        Write-Host 'Backend ja estava ativo; nenhuma segunda instancia foi iniciada.' -ForegroundColor Green
    }
    else {
        if (Test-TcpPort 8000) {
            throw 'A porta 8000 ja esta ocupada, mas a API nao respondeu em /openapi.json. Verifique o terminal que usa essa porta antes de continuar.'
        }
        $backendCommand = @"
Set-Location -LiteralPath $(Quote-PowerShellLiteral $BackendPath)
Write-Host 'Backend Gestao de Telefones - mantenha esta janela aberta' -ForegroundColor Cyan
& $(Quote-PowerShellLiteral $PythonPath) -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
"@
        Start-PersistentPowerShellWindow $backendCommand
        Write-Host 'Aguardando a API iniciar...' -ForegroundColor Yellow
        $backendReady = $false
        for ($i = 0; $i -lt 45; $i++) {
            Start-Sleep -Seconds 1
            if (Test-HttpEndpoint "$BackendUrl/openapi.json") { $backendReady = $true; break }
        }
        if (-not $backendReady) {
            throw 'A API nao respondeu em ate 45 segundos. Confira a janela do backend para ver a mensagem de erro.'
        }
        Write-Host 'Backend iniciado com sucesso.' -ForegroundColor Green
    }

    if (Test-HttpEndpoint $FrontendUrl) {
        Write-Host 'Frontend ja estava ativo; nenhuma segunda instancia foi iniciada.' -ForegroundColor Green
    }
    else {
        if (Test-TcpPort 5173) {
            throw 'A porta 5173 ja esta ocupada, mas o site nao respondeu. Verifique o terminal que usa essa porta antes de continuar.'
        }
        $npmCommand = Get-Command 'npm.cmd' -ErrorAction Stop
        $npmPath = $npmCommand.Source
        $frontendCommand = @"
Set-Location -LiteralPath $(Quote-PowerShellLiteral $FrontendPath)
Write-Host 'Frontend Gestao de Telefones - mantenha esta janela aberta' -ForegroundColor Cyan
& $(Quote-PowerShellLiteral $npmPath) run dev
"@
        Start-PersistentPowerShellWindow $frontendCommand
        Write-Host 'Aguardando o site iniciar...' -ForegroundColor Yellow
        $frontendReady = $false
        for ($i = 0; $i -lt 45; $i++) {
            Start-Sleep -Seconds 1
            if (Test-HttpEndpoint $FrontendUrl) { $frontendReady = $true; break }
        }
        if (-not $frontendReady) {
            throw 'O site nao respondeu em ate 45 segundos. Confira a janela do frontend para ver a mensagem de erro.'
        }
        Write-Host 'Frontend iniciado com sucesso.' -ForegroundColor Green
    }

    Write-Step '5/5 - Abrindo o sistema'
    Start-Process $FrontendUrl
    Write-Host ''
    Write-Host 'SISTEMA DISPONIVEL PARA TESTES' -ForegroundColor Green
    Write-Host "Site:   $FrontendUrl" -ForegroundColor White
    Write-Host "API:    $BackendUrl/docs" -ForegroundColor White
    Write-Host 'Mantenha abertas as janelas do backend e do frontend.' -ForegroundColor Yellow
    Write-Host 'Este inicializador nao importa planilhas, nao sincroniza chamadas e nao altera registros.' -ForegroundColor Gray
}
catch {
    Write-Host "`nFALHA AO INICIAR: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host 'Nenhuma rotina de importacao ou sincronizacao foi executada.' -ForegroundColor Gray
    exit 1
}
