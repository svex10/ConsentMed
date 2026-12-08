# Développement avec PostgreSQL

PostgreSQL est opt-in pour préserver le comportement SQLite par défaut. Le pilote
est installé avec les dépendances du projet :

```powershell
python -m pip install -r requirements.txt
```

Le serveur de développement local écoute sur `127.0.0.1:5433` dans le conteneur
`consentmed-postgres-dev`. Pour le redémarrer après l’arrêt de Docker Desktop :

```powershell
docker start consentmed-postgres-dev
```

Les identifiants locaux sont conservés hors du dépôt dans
`%LOCALAPPDATA%\ConsentMed\postgres.env`. Pour démarrer le conteneur, charger
les identifiants, appliquer les migrations et lancer Django, exécute depuis le
dossier du projet :

```powershell
.\runserver-postgresql.ps1
```

Le script vérifie la configuration, applique les migrations en attente et
garde le serveur de développement actif jusqu’à `Ctrl+C`. Il sert aussi les
fichiers statiques pour l’aperçu local, même si `DEBUG` est désactivé.
Il génère une clé Django aléatoire la première fois et la conserve dans ce
fichier local, jamais dans le dépôt.

Ne versionne pas les mots de passe. Sans `CONSENTMED_DB_ENGINE=postgresql`,
Django utilise SQLite. La base SQLite d’origine reste disponible comme
sauvegarde locale ; le dossier `private_documents` reste le stockage des
justificatifs et ne doit pas être publié.
