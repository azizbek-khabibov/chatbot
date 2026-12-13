# Install Ollama (if needed), download the model, and start the AI Chat app.
$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Push-Location $root
try {
    $model = if ($env:CHAT_MODEL) { $env:CHAT_MODEL } else { "llama3.2:1b" }

    function Test-OllamaServer {
        try {
            $null = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:11434" -TimeoutSec 2
            return $true
        } catch {
            return $false
        }
    }

    if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) {
        Write-Host "Ollama is not installed. Installing it with winget..." -ForegroundColor Yellow
        if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
            Write-Host "winget was not found. Install Ollama manually from https://ollama.com/download and run this script again." -ForegroundColor Red
            exit 1
        }
        winget install -e --id Ollama.Ollama --accept-package-agreements --accept-source-agreements
        $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
    }

    $ollama = $null
    $cmd = Get-Command ollama -ErrorAction SilentlyContinue
    if ($cmd) {
        $ollama = $cmd.Source
    } else {
        $candidate = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama.exe"
        if (Test-Path $candidate) { $ollama = $candidate }
    }

    if (-not $ollama) {
        Write-Host "Ollama was installed but could not be found. Open a new terminal and run this script again, or install it manually from https://ollama.com/download." -ForegroundColor Red
        exit 1
    }

    if (-not (Test-OllamaServer)) {
        Write-Host "Starting the Ollama server..." -ForegroundColor Yellow
        Start-Process -FilePath $ollama -ArgumentList "serve" -WindowStyle Hidden
        for ($i = 0; $i -lt 60; $i++) {
            Start-Sleep -Milliseconds 500
            if (Test-OllamaServer) { break }
        }
    }

    $installed = & $ollama list 2>$null
    if (-not ($installed -match [regex]::Escape($model))) {
        Write-Host "Downloading model '$model' (first run only, this can take a few minutes)..." -ForegroundColor Yellow
        & $ollama pull $model
    }

    Write-Host ""
    Write-Host "Starting AI Chat at http://127.0.0.1:8000" -ForegroundColor Green
    Write-Host "Press Ctrl+C in this window to stop the app."
    Write-Host ""

    # Use the local Ollama model even if config.json points at a hosted API.
    $env:CHAT_PROVIDER = "ollama"

    if (Get-Command python -ErrorAction SilentlyContinue) {
        & python main.py
    } elseif (Get-Command py -ErrorAction SilentlyContinue) {
        & py main.py
    } else {
        Write-Host "Python 3 was not found. Install it from https://www.python.org/downloads/" -ForegroundColor Red
        exit 1
    }
} finally {
    Pop-Location
}
