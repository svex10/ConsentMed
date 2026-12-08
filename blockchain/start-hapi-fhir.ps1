$ErrorActionPreference = 'Stop'
$composeFile = Join-Path $PSScriptRoot 'hapi-compose.yaml'

docker compose --file $composeFile up -d
if ($LASTEXITCODE -ne 0) {
    throw 'Le serveur HAPI FHIR n’a pas pu démarrer.'
}

$metadataUrl = 'http://127.0.0.1:8081/fhir/metadata'
$deadline = (Get-Date).AddMinutes(5)
do {
    try {
        $metadata = Invoke-RestMethod -Uri $metadataUrl -TimeoutSec 5
        if ($metadata.resourceType -eq 'CapabilityStatement') {
            Write-Host "HAPI FHIR opérationnel (FHIR $($metadata.fhirVersion)) sur http://127.0.0.1:8081/fhir."
            return
        }
        Start-Sleep -Seconds 3
    }
    catch {
        Start-Sleep -Seconds 3
    }
} while ((Get-Date) -lt $deadline)

throw "HAPI FHIR a démarré mais ne répond pas sur $metadataUrl."
