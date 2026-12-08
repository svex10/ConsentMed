param(
    [string]$SamplesPath = (Join-Path $env:LOCALAPPDATA 'ConsentMed\fabric-samples')
)

$ErrorActionPreference = 'Stop'
$SamplesPath = [System.IO.Path]::GetFullPath($SamplesPath)
$network = docker network inspect fabric_test 2>$null
if ($LASTEXITCODE -ne 0) {
    throw 'Réseau Fabric fabric_test introuvable. Lance start-test-network.ps1.'
}

$organizationsPath = Join-Path $SamplesPath 'test-network\organizations'
$adminCert = Join-Path $organizationsPath 'peerOrganizations\org1.example.com\users\Admin@org1.example.com\msp\signcerts\cert.pem'
$adminKeyDir = Join-Path $organizationsPath 'peerOrganizations\org1.example.com\users\Admin@org1.example.com\msp\keystore'
if (-not (Test-Path -LiteralPath $adminCert) -or -not (Test-Path -LiteralPath $adminKeyDir)) {
    throw 'Identité administrateur Org1 introuvable. Démarre et initialise le réseau Fabric.'
}

$adminKey = Get-ChildItem -LiteralPath $adminKeyDir -File | Select-Object -First 1
if ($null -eq $adminKey) {
    throw 'Clé privée administrateur Org1 introuvable.'
}

$explorerDataPath = Join-Path $env:LOCALAPPDATA 'ConsentMed\explorer'
$profileDirectory = Join-Path $explorerDataPath 'connection-profile'
$credentialPath = Join-Path $explorerDataPath 'explorer-password.txt'
New-Item -ItemType Directory -Path $profileDirectory -Force | Out-Null
if (-not (Test-Path -LiteralPath $credentialPath)) {
    $password = [guid]::NewGuid().ToString('N')
    [System.IO.File]::WriteAllText(
        $credentialPath,
        $password,
        (New-Object System.Text.UTF8Encoding($false))
    )
}
$password = (Get-Content -LiteralPath $credentialPath -Raw).Trim()
$profileSource = Join-Path $PSScriptRoot 'explorer\connection-profile\consentmed.json'
$profile = Get-Content -LiteralPath $profileSource -Raw | ConvertFrom-Json
$profile.client.adminCredential.id = 'exploreradmin'
$profile.client.adminCredential.password = $password
$profile.organizations.Org1MSP.adminPrivateKey.path =
    "/tmp/crypto/peerOrganizations/org1.example.com/users/Admin@org1.example.com/msp/keystore/$($adminKey.Name)"
$profilePath = Join-Path $profileDirectory 'consentmed.json'
$profileContent = $profile | ConvertTo-Json -Depth 20
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText($profilePath, $profileContent, $utf8NoBom)

$explorerDirectory = Join-Path $PSScriptRoot 'explorer'
$env:CONSENTMED_EXPLORER_CONFIG_FILE = (Join-Path $explorerDirectory 'config.json')
$env:CONSENTMED_EXPLORER_PROFILE_DIR = $profileDirectory
$env:FABRIC_ORGANIZATIONS_PATH = $organizationsPath

docker compose --file (Join-Path $explorerDirectory 'compose.yaml') up -d --force-recreate explorer
if ($LASTEXITCODE -ne 0) {
    throw 'Hyperledger Explorer n’a pas pu démarrer.'
}
Write-Host "Identifiant Explorer : exploreradmin"
Write-Host "Mot de passe Explorer : $password"
Write-Host "Conservé localement dans : $credentialPath"

$deadline = (Get-Date).AddSeconds(60)
do {
    try {
        $response = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8092/' -TimeoutSec 5
        if ($response.StatusCode -ge 200 -and $response.StatusCode -lt 500) {
            Write-Host 'Hyperledger Explorer opérationnel sur http://127.0.0.1:8092.'
            return
        }
    }
    catch {
        Start-Sleep -Seconds 2
    }
} while ((Get-Date) -lt $deadline)

throw 'Hyperledger Explorer a démarré mais n’est pas devenu accessible sur http://127.0.0.1:8092.'
