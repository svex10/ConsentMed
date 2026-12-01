param(
    [string]$SamplesPath = (Join-Path $env:LOCALAPPDATA 'ConsentMed\fabric-samples'),
    [switch]$DeployChaincode,
    [string]$ChaincodeVersion = '1.0',
    [int]$ChaincodeSequence = 1
)

$ErrorActionPreference = 'Stop'
$SamplesPath = [System.IO.Path]::GetFullPath($SamplesPath)
$testNetworkPath = Join-Path $SamplesPath 'test-network'
if (-not (Test-Path -LiteralPath (Join-Path $testNetworkPath 'network.sh'))) {
    throw "Fabric test-network introuvable : $testNetworkPath. Consulte docs\blockchain.md pour l'installation."
}

function ConvertTo-WslPath([string]$Path) {
    $resolvedPath = [System.IO.Path]::GetFullPath($Path)
    if ($resolvedPath -notmatch '^([A-Za-z]):\\(.*)$') {
        throw "Chemin Windows non pris en charge par WSL : $resolvedPath"
    }
    return "/mnt/$($matches[1].ToLower())/$($matches[2].Replace('\', '/'))"
}

function Quote-Bash([string]$Value) {
    return "'" + $Value.Replace("'", "'\''") + "'"
}

$wslSamplesPath = ConvertTo-WslPath $SamplesPath
$wslSamplesDirectory = Quote-Bash $wslSamplesPath
$runningContainers = @(docker ps --format '{{.Names}}')
if ($LASTEXITCODE -ne 0) {
    throw 'Impossible de vérifier l’état des conteneurs Docker.'
}
$networkRunning = ($runningContainers -contains 'peer0.org1.example.com') -and ($runningContainers -contains 'peer0.org2.example.com') -and ($runningContainers -contains 'orderer.example.com')
$existingVolumes = @(docker volume ls --format '{{.Name}}')
if ($LASTEXITCODE -ne 0) {
    throw 'Impossible de vérifier les volumes Docker du réseau Fabric.'
}
$ledgerExists = (
    (Test-Path -LiteralPath (Join-Path $testNetworkPath 'organizations\peerOrganizations')) -and
    ($existingVolumes -contains 'compose_peer0.org1.example.com') -and
    ($existingVolumes -contains 'compose_peer0.org2.example.com') -and
    ($existingVolumes -contains 'compose_orderer.example.com')
)
$command = "cd $wslSamplesDirectory && if ! command -v jq >/dev/null 2>&1; then echo 'jq est requis pour configurer les anchor peers Fabric.' >&2; exit 1; fi && find . -type f \( -name '*.sh' -o -name '*.config' \) -exec sed -i 's/\r$//' {} + && cd test-network"
if (-not $networkRunning) {
    if ($ledgerExists) {
        $command += ' && ./network.sh up'
    }
    else {
        $command += ' && ./network.sh up createChannel -ca'
    }
}
if ($DeployChaincode) {
    $command += " && if ! command -v go >/dev/null 2>&1; then echo 'Go est requis pour déployer le chaincode Fabric.' >&2; exit 1; fi"
    $repositoryPath = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
    $wslRepositoryPath = ConvertTo-WslPath $repositoryPath
    $chaincodePath = Quote-Bash "$wslRepositoryPath/blockchain/chaincode"
    $command += " && ./network.sh deployCC -ccn consent -ccp $chaincodePath -ccl go -ccv $ChaincodeVersion -ccs $ChaincodeSequence"
}

& wsl.exe bash -lc $command
if ($LASTEXITCODE -ne 0) {
    throw 'Le démarrage du réseau Fabric a échoué. Consulte la sortie WSL ci-dessus.'
}
