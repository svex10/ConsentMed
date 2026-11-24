param(
    [string]$SamplesPath = (Join-Path $env:LOCALAPPDATA 'ConsentMed\fabric-samples')
)

$ErrorActionPreference = 'Stop'
$SamplesPath = [System.IO.Path]::GetFullPath($SamplesPath)
$cryptoPath = Join-Path $SamplesPath 'test-network\organizations\peerOrganizations\org1.example.com'
if (-not (Test-Path -LiteralPath (Join-Path $cryptoPath 'users\User1@org1.example.com\msp\signcerts\cert.pem'))) {
    throw "Certificats Fabric introuvables : $cryptoPath. Démarre d'abord le réseau test."
}

$network = docker network inspect fabric_test 2>$null
if ($LASTEXITCODE -ne 0) {
    throw "Réseau Docker fabric_test introuvable. Lance blockchain\start-test-network.ps1."
}

$localDirectory = Join-Path $env:LOCALAPPDATA 'ConsentMed'
New-Item -ItemType Directory -Path $localDirectory -Force | Out-Null
$envFile = Join-Path $localDirectory 'fabric.env'
$apiToken = $null
if (Test-Path -LiteralPath $envFile) {
    foreach ($line in Get-Content -LiteralPath $envFile) {
        if ($line -match '^CONSENTMED_FABRIC_API_TOKEN=(.+)$') {
            $apiToken = $matches[1]
        }
    }
}
if (-not $apiToken) {
    $bytes = New-Object byte[] 32
    $random = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $random.GetBytes($bytes)
    }
    finally {
        $random.Dispose()
    }
    $apiToken = [Convert]::ToBase64String($bytes).TrimEnd('=').Replace('+', '-').Replace('/', '_')
}

@(
    "CONSENTMED_FABRIC_API_TOKEN=$apiToken"
    "FABRIC_ORG1_CRYPTO_PATH=$cryptoPath"
) | Set-Content -LiteralPath $envFile -Encoding Ascii

$env:CONSENTMED_FABRIC_API_TOKEN = $apiToken
$env:FABRIC_ORG1_CRYPTO_PATH = $cryptoPath
$composeFile = Join-Path $PSScriptRoot 'compose.yaml'
docker compose --env-file $envFile --file $composeFile up -d --build
if ($LASTEXITCODE -ne 0) {
    throw 'La passerelle Fabric n’a pas pu démarrer.'
}

$env:CONSENTMED_FABRIC_GATEWAY_URL = 'http://127.0.0.1:8090'
$headers = @{ Authorization = "Bearer $apiToken" }
try {
    $health = Invoke-RestMethod -Uri "$env:CONSENTMED_FABRIC_GATEWAY_URL/healthz" `
        -Headers $headers -TimeoutSec 10
}
catch {
    throw "La passerelle a démarré mais Fabric ne répond pas : $($_.Exception.Message)"
}
if ($health.status -ne 'ready') {
    throw 'La passerelle Fabric a renvoyé un état inattendu.'
}
Write-Host 'Passerelle Hyperledger Fabric opérationnelle sur http://127.0.0.1:8090.'
