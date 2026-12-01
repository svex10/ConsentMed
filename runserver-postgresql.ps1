$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot

$envFile = Join-Path $env:LOCALAPPDATA 'ConsentMed\postgres.env'
if (-not (Test-Path -LiteralPath $envFile)) {
    throw "Fichier d'identifiants PostgreSQL introuvable : $envFile"
}

$containerName = 'consentmed-postgres-dev'
$container = docker inspect --format '{{.State.Running}}' $containerName 2>$null
if ($LASTEXITCODE -ne 0) {
    throw "Conteneur Docker '$containerName' introuvable. Vérifie que Docker Desktop est démarré."
}
if ($container -ne 'true') {
    docker start $containerName
    if ($LASTEXITCODE -ne 0) {
        throw "Impossible de démarrer le conteneur '$containerName'."
    }
}

foreach ($line in Get-Content -LiteralPath $envFile) {
    if ($line -match '^([^=]+)=(.*)$') {
        [Environment]::SetEnvironmentVariable($matches[1], $matches[2], 'Process')
    }
}
$fabricEnvFile = Join-Path $env:LOCALAPPDATA 'ConsentMed\fabric.env'
if (Test-Path -LiteralPath $fabricEnvFile) {
    foreach ($line in Get-Content -LiteralPath $fabricEnvFile) {
        if ($line -match '^([^=]+)=(.*)$') {
            [Environment]::SetEnvironmentVariable($matches[1], $matches[2], 'Process')
        }
    }
    $env:CONSENTMED_FABRIC_GATEWAY_URL = 'http://127.0.0.1:8090'
}
$env:CONSENTMED_DB_ENGINE = 'postgresql'
$env:POSTGRES_HOST = '127.0.0.1'
$env:POSTGRES_PORT = '5433'
$env:DJANGO_DEBUG = 'false'

python manage.py check
if ($LASTEXITCODE -ne 0) {
    throw 'La vérification Django a échoué.'
}

python manage.py migrate --noinput
if ($LASTEXITCODE -ne 0) {
    throw 'Les migrations PostgreSQL ont échoué.'
}

python manage.py runserver --insecure
