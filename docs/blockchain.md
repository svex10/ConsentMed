# Hyperledger Fabric local prototype

ConsentMed keeps consent details in PostgreSQL. Fabric receives only an opaque
consent UUID, a SHA-256 digest, an event type, and its timestamp. Patient names,
professional identities, consent terms, and medical records are not sent to
the ledger.

The Go chaincode records creation, modification, and revocation events. Django
stores pending events in a transactional outbox and publishes them after the
database transaction commits. If Fabric is unavailable, the event remains
pending and can be retried with `python manage.py publish_blockchain_events`.
The consent remains in PostgreSQL; the UI identifies that its ledger proof is
pending instead of claiming that it has been confirmed.

This local network is for development and demonstration only. It uses the
Fabric sample network and its development identities; it is not a production
consortium or a production key-management setup.
Use fictitious demonstration data only. See [the local FHIR prototype guide](fhir.md)
for the HAPI FHIR service and its limitations.

## Prerequisites

- Docker Desktop with the WSL 2 engine and WSL integration enabled.
- An Ubuntu WSL distribution.
- Git and the Hyperledger Fabric binaries and Docker images installed in WSL,
  following the [official Fabric installation guide](https://hyperledger-fabric.readthedocs.io/en/latest/install.html).

From CMD, clone the official sample network outside the repository:

```cmd
git clone --depth 1 https://github.com/hyperledger/fabric-samples.git "%LOCALAPPDATA%\ConsentMed\fabric-samples"
```

Install the Fabric binaries and images in WSL using the official guide, then
start the sample network and deploy the ConsentMed chaincode from the project
root:

```cmd
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\blockchain\start-test-network.ps1" -DeployChaincode
```

For later starts, omit `-DeployChaincode`; deploy the chaincode again only when
you intentionally upgrade it. When Docker has stopped the existing Fabric
containers, the script restarts the existing network and preserves its channel
and ledger instead of trying to create the channel again. For an upgrade,
increment the version and sequence, for example:

```cmd
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\blockchain\start-test-network.ps1" -DeployChaincode -ChaincodeVersion "1.1" -ChaincodeSequence 2
```

The WSL installation must include `jq` (for channel anchor peers) and Go (to
package chaincode).

Start the authenticated gateway container:

```cmd
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\blockchain\start-fabric-gateway.ps1"
```

The script creates a random API token in
`%LOCALAPPDATA%\ConsentMed\fabric.env`, starts the gateway on
`http://127.0.0.1:8090`, and checks that the chaincode responds. The token and
Fabric certificates are kept outside the Git repository.

For a real Django-to-Fabric lifecycle check, load the PostgreSQL and Fabric
environment variables, then run:

```cmd
python manage.py test patients.test_fabric_integration
```

This test writes synthetic consent proofs to the development ledger; those
proofs remain in its history even after Django destroys the temporary test
database.

Start Django and PostgreSQL as usual:

```cmd
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\runserver-postgresql.ps1"
```

Newly created, edited, and revoked consents enqueue a proof event. The consent
detail page shows whether its latest proof is pending or confirmed. The
integrity page compares the stored digest and status with the current ledger
state. To retry pending writes after a temporary outage:

```cmd
python manage.py publish_blockchain_events
```

Stop the sample network from WSL with `network.sh down`. Keep the gateway token
file and the generated Fabric identities private.

## Hyperledger Explorer

The local project includes a Hyperledger Explorer configuration for the
`mychannel` test network. Start it after the Fabric peers and orderer:

```cmd
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\blockchain\start-explorer.ps1"
```

Explorer is available at `http://127.0.0.1:8092/`. The startup script generates
and prints a local Explorer password; it is retained under
`%LOCALAPPDATA%\ConsentMed\explorer` and is not stored in Git. The ConsentMed
patient integrity page displays the history read from Fabric separately from
the local publication status, including hashes and transaction IDs. Explorer
is a separate technical interface and is not linked from the patient page; it
requires its own Explorer credentials.
