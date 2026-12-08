# Prototype FHIR local

Ce prototype utilise HAPI FHIR R4 localement. Le serveur écoute uniquement sur
`127.0.0.1:8081`, conserve ses données dans un volume Docker et n’est pas
authentifié. N’y envoyez que des données fictives de démonstration; il n’est pas
adapté aux dossiers médicaux réels ni à une mise en production.

Après avoir démarré Docker Desktop, lancez le serveur depuis la racine du projet :

```powershell
.\blockchain\start-hapi-fhir.ps1
```

Dans une seconde fenêtre PowerShell, démarrez Django et PostgreSQL :

```powershell
.\runserver-postgresql.ps1
```

Ce script configure la clé Django générée localement et l’URL HAPI
`http://127.0.0.1:8081/fhir`.

La page « Export FHIR » permet de prévisualiser et télécharger un Bundle
FHIR R4, puis de l’envoyer explicitement au serveur local. Les envois sont
effectués comme transactions FHIR avec des requêtes `PUT` idempotentes. L’API
REST authentifiée par session est disponible à
`/patient/api/fhir/export.json?ressources=Patient&ressources=Observation`.

Les ressources produites correspondent aux données structurées disponibles dans
le prototype : `Patient`, `Consent`, `Observation`, `DiagnosticReport` et
`DocumentReference`. `MedicationRequest`, `Encounter` et `AuditEvent` ne sont
pas générés faute de modèles de données correspondants; ils ne doivent pas être
présentés comme pris en charge.

Le serveur peut aussi être interrogé directement à
`http://127.0.0.1:8081/fhir/metadata`. Le volume Docker
`blockchain_consentmed_hapi_data` conserve
les ressources entre les redémarrages. Pour arrêter le serveur sans supprimer
ses données :

```powershell
docker compose --file .\blockchain\hapi-compose.yaml down
```

Les composants Django, PostgreSQL, HAPI FHIR, Fabric et Explorer de ce dépôt
constituent un environnement de démonstration local. Ils ne remplacent pas une
architecture de production avec HTTPS, authentification du serveur FHIR,
gestion de clés, sauvegardes et infrastructure approuvée pour les données de
santé.
