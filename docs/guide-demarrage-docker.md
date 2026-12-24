# Guide de démarrage Docker

## Prérequis

- Docker Engine ou Docker Desktop
- Docker Compose V2
- Ports locaux disponibles

## Configuration

Pour une installation neuve, copier .env.example vers .env.
Ne pas écraser un fichier .env existant.

Renseigner six mots de passe distincts :
- LSO_POSTGRES_PASSWORD
- LSO_MIGRATE_PASSWORD
- LSO_SALES_PASSWORD
- LSO_INVENTORY_PASSWORD
- LSO_CATALOG_PASSWORD
- LSO_ANALYSIS_PASSWORD

Utiliser openssl rand -hex 24 pour générer chaque mot de passe.

Configurer également :
- CATALOG_TOKEN : jeton de service
- CATALOG_SERVICE_TOKENS : orchestrator:<même jeton>
- DECIDER_TOKENS : <nom>:<code>, un code d'accès par responsable (openssl rand -hex 16)
- LLM_PROVIDER=fake pour les tests sans API externe

Ne jamais versionner le fichier .env.

Sur des volumes existants, conserver les identifiants
administrateur PostgreSQL et RabbitMQ déjà configurés.

## Démarrage

docker compose config --quiet
docker compose up --build -d --wait
docker compose ps -a

Les services provision et migrate doivent terminer avec
le code 0. Les autres services doivent être healthy.

## Accès par défaut

- Streamlit : http://localhost:8501
- Orchestrateur : http://localhost:8000/docs
- Sales : http://localhost:8001/docs
- Inventory : http://localhost:8002/docs
- Catalog : http://localhost:8003/docs
- RabbitMQ : http://localhost:15672

Les ports peuvent être personnalisés dans .env.
Ils sont accessibles uniquement depuis la machine locale.

## Vérification

docker compose run --rm --no-deps migrate python -m data.verify
docker compose exec rabbitmq rabbitmqctl list_queues name consumers

## Scalabilité

docker compose up -d --scale analysis=3

## Arrêt

docker compose stop

Les volumes et les données sont conservés.
Ne pas utiliser docker compose down -v.

## Rapports techniques

- phase-3-fiabilite-docker.md
- phase-4-isolation-postgresql.md

L'intégration RPC orchestrateur ↔ workers est validée sur la version finale de
`develop` : scénario « retirer / remplacer » de bout en bout avec 2 workers, puis
validation et refus enregistrés dans le catalogue.
