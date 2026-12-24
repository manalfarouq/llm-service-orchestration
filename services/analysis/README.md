# Service Analyse (Analysis Service)

## Description

Le service Analyse est un microservice chargé d'identifier les produits peu performants et de proposer des produits de remplacement.

Il communique avec les autres microservices à travers leurs API REST et utilise RabbitMQ pour recevoir les demandes d'analyse et retourner les résultats via RPC.

Il utilise l'instance PostgreSQL partagée du projet (base `lso`) avec son propre rôle `lso_analysis` : ses tables (`analysis_results`, `analysis_rpc_results`) stockent l'historique des résultats d'analyse et les réponses RPC pour l'idempotence. Il ne lit pas les tables des autres services : il passe par leurs API REST.

## Fonctionnalités

- Détection des produits peu performants.
- Analyse de l'évolution des ventes et du chiffre d'affaires.
- Récupération des niveaux de stock.
- Sauvegarde des résultats d'analyse dans PostgreSQL.
- Préparation de la recherche de produits de remplacement via le service Catalogue.
- Communication asynchrone avec l'Orchestrateur à travers RabbitMQ RPC.

## Architecture

Le service Analyse utilise les composants suivants :

- **RabbitMQ :** réception et traitement des demandes RPC.
- **PostgreSQL :** stockage de l'historique des résultats d'analyse.
- **SQLAlchemy :** gestion de la connexion et des opérations sur la base de données.
- **Sales API :** récupération des données de ventes.
- **Inventory API :** récupération des niveaux de stock.
- **Catalog API :** récupération des produits candidats au remplacement.

Les données des autres microservices sont récupérées via leurs API REST. Le service Analyse ne consulte pas directement leurs bases de données.

## Structure du projet

```text
services/analysis/
├── analysis_worker.py
├── analyzer.py
├── clients.py
├── database.py
├── test_analyzer.py
├── requirements.txt
├── Dockerfile
├── README.md
└── migrations/
    └── 001_init.sql
```

## APIs des autres microservices

Le service Analyse communique avec les trois microservices suivants :

| Service | Endpoint | Utilisation |
|---|---|---|
| Sales | `GET /sales/summary?period_months=N` | Récupération des indicateurs de ventes |
| Inventory | `GET /stocks?product_ids=P001&product_ids=P002` | Récupération des niveaux de stock |
| Catalog | `GET /catalog/candidates/{product_id}?available_only=true&limit=N` | Récupération des produits candidats au remplacement |

Les URLs de ces services sont configurées à travers les variables d'environnement `SALES_URL`, `INVENTORY_URL` et `CATALOG_URL`.

**Note :** La disponibilité et l'intégration réelle de ces APIs dépendent de l'état des microservices concernés.

## RabbitMQ Queues

Le Worker écoute deux files :

| Queue | Description |
|---|---|
| `analysis.underperforming` | Détection des produits peu performants |
| `analysis.replacements` | Recherche de produits de remplacement |

### 1. Analyse des produits peu performants

Paramètres :

- `period_months` : période d'analyse, entre 1 et 24 mois.
- `top_n` : nombre maximal de produits retournés, entre 1 et 50.

Le service récupère les données de ventes, les niveaux de stock, identifie les produits peu performants et enregistre les résultats dans PostgreSQL.

- `score` : baisse moyenne du produit en %, de 0 (stable) à 100 (plus aucune vente). C'est la moyenne de
  `trend_6m` et de `revenue_change`, deux ratios fournis par le service Sales (-0.5 = -50 %).
- `stock_available` : `false` si le service Inventory est en panne ou ne répond pas en 1,5 s. L'analyse
  continue alors sans le stock (champs `null`).

### 2. Recherche de produits de remplacement

Paramètres :

- `product_id` : identifiant du produit, format `P` suivi de 3 à 5 chiffres.
- `max_results` : nombre maximal de résultats, entre 1 et 10.

Le Worker interroge le catalogue fournisseurs (`/catalog/candidates/{id}`) et renvoie les candidats dans `candidates`.

## Configuration

Variables d'environnement :

| Variable | Description | Valeur par défaut |
|---|---|---|
| `ANALYSIS_DATABASE_URL` | URL de connexion PostgreSQL. Dans Docker Compose : rôle `lso_analysis` sur la base `lso` | `postgresql+psycopg2://analysis_user:analysis_pass@localhost:5432/analysis_db` (exécution locale seulement) |
| `RABBITMQ_URL` | Adresse de RabbitMQ | `amqp://guest:guest@localhost:5672/` |
| `SALES_URL` | URL du service Sales | `http://localhost:8001` |
| `INVENTORY_URL` | URL du service Inventory | `http://localhost:8002` |
| `CATALOG_URL` | URL du service Catalog | `http://localhost:8003` |
| `HTTP_TIMEOUT` | Timeout des requêtes HTTP | `5` secondes |

Les valeurs peuvent être adaptées selon l'environnement d'exécution.

## Base de données

Dans Docker Compose, le service Analyse utilise la base commune `lso` avec son propre rôle
(`lso_analysis`, décision D-6). Les migrations `001` à `003` créent `analysis_results` et
`analysis_rpc_results` (résultats des requêtes RPC, pour l'idempotence par `correlation_id`).

La migration initiale `migrations/001_init.sql` crée la table suivante :

### Table `analysis_results`

| Colonne | Type | Description |
|---|---|---|
| `id` | BIGSERIAL | Identifiant unique |
| `product_id` | VARCHAR(6) | Identifiant du produit |
| `metric` | VARCHAR(100) | Indicateur analysé |
| `value` | NUMERIC(14,4) | Valeur de l'indicateur |
| `recommendation` | TEXT | Recommandation générée |
| `created_at` | TIMESTAMPTZ | Date de création |

Des index sont créés sur `product_id`, `created_at` et `metric` afin d'améliorer les recherches.

## Installation locale

Installer les dépendances :

```bash
pip install -r services/analysis/requirements.txt -r data/requirements.txt
```

Configurer `DATABASE_URL` (psycopg) et `ANALYSIS_DATABASE_URL` (SQLAlchemy) pour la même base, puis appliquer les migrations versionnées et vérifier la connexion. Dans Compose, le service `migrate` termine cette étape avant le lancement des workers.

```bash
python -m data.migrate
python -m services.analysis.database
```

Démarrer le Worker :

```bash
python -m services.analysis.analysis_worker
```

## Exécution avec Docker

Depuis la racine du projet :

Construire l'image :

```bash
docker compose build analysis
```

Démarrer le service :

```bash
docker compose up -d analysis
```

Consulter les logs :

```bash
docker compose logs -f analysis
```

Arrêter le service :

```bash
docker compose stop analysis
```

## Tests

Le fichier `test_analyzer.py` permet de tester la logique d'analyse avec des données simulées (Sales et Inventory).

Exécuter le test depuis la racine du projet :

```bash
python -m pytest services/analysis
```

### Résultat du test

Le test réalisé a permis de vérifier les éléments suivants :

- Détection du produit `P001` comme produit peu performant.
- Récupération des informations de stock simulées.
- Retour d'un résultat avec `status: success`.
- Enregistrement du résultat dans PostgreSQL.

Exemple du résultat obtenu :

```json
{
  "status": "success",
  "operation": "find_underperforming_products",
  "period_months": 6,
  "total_found": 1,
  "stock_available": true,
  "items": [
    {
      "product_id": "P001",
      "name": "Test Product",
      "category": "Electronics",
      "revenue_change": -0.6,
      "score": 50.0,
      "stock": {
        "quantity": 20,
        "available": 15,
        "coverage_days": 30,
        "coverage_status": "normal"
      }
    }
  ]
}
```

## Communication RPC

Le Worker utilise le mécanisme RabbitMQ RPC :

1. Le client RPC envoie une demande dans la file correspondante.
2. Le Worker reçoit et traite la demande.
3. Le Worker retourne le résultat dans la queue de réponse indiquée par `reply_to`.
4. Le `correlation_id` permet d'associer la réponse à la demande initiale.
5. Après confirmation de publication par RabbitMQ, le worker acquitte la demande. Si la file de réponse a disparu, il journalise le retour et acquitte la demande.

Utiliser un identifiant de corrélation unique par requête logique et conserver cet identifiant lors des reprises. Pour `analysis.underperforming`, la réponse et les écritures métier partagent une transaction PostgreSQL. Une redelivery rejoue la réponse enregistrée. Une panne après publication peut donner deux réponses portant le même identifiant. Le client doit accepter la première et ignorer la suivante.

Le worker vérifie `correlation_id` et `reply_to` avant le traitement. Il rejette sans remise en file une demande dont l’une de ces propriétés est absente ou invalide. Pour les nouvelles réponses persistées, il associe l’identifiant à l’empreinte SHA-256 des arguments effectifs (`period_months` et `top_n`, valeur par défaut comprise). Un conflit renvoie une erreur RPC et préserve la première réponse, y compris entre deux workers concurrents.

La migration additive 003 conserve les réponses antérieures. Leur `top_n` initial ne peut pas toujours être déduit du résultat : leur empreinte reste inconnue et toute réutilisation de leur identifiant renvoie une erreur. Pour ces lignes, `created_at` indique la date de migration. Pour les nouvelles lignes, il indique la date de la transaction. Aucune purge automatique n’est configurée. Lors de la mise à niveau, arrêter les anciens workers avant la migration puis démarrer ceux qui fournissent l’empreinte.

**Intégration, PR #16.** L’orchestrateur génère un nouveau `correlation_id` à chaque tentative. Une reprise applicative peut donc encore créer une seconde écriture. La correction côté orchestrateur, prévue après intégration RPC, devra générer l’identifiant une seule fois par demande logique et le réutiliser à chaque tentative.

Chaque réplique renouvelle sa sonde locale lorsque ses deux consommateurs sont inscrits. En cas de coupure, elle rétablit sa session avec un délai de reprise plafonné à 5 s. À la réception de SIGTERM, elle retire sa disponibilité et laisse le canal terminer les livraisons acceptées pendant 25 s au maximum. Compose accorde 45 s à l’arrêt.

## État actuel et limitations

### Fonctionnalités testées

- Connexion PostgreSQL et migration : testées.
- Création de la table `analysis_results` : vérifiée.
- Logique d'analyse avec données simulées : testée avec succès.
- Récupération des données de stock simulées : testée.
- Enregistrement des résultats dans PostgreSQL : testé.
- Communication RabbitMQ RPC : testée.
- Construction de l'image Docker : réussie.
- Démarrage du conteneur Analysis : réussi.

### Intégration finale

- Intégration réelle avec les services Sales, Inventory et Catalog : validée.
- Recherche de produits de remplacement : implémentée et validée avec le catalogue réel.
- Scénario complet avec l'orchestrateur (RPC, 2 workers, validation humaine) : validé sur la version
  finale de `develop`. Résultats de fiabilité et de charge : [docs/phase-3-fiabilite-docker.md](../../docs/phase-3-fiabilite-docker.md).