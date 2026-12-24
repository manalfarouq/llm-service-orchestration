# Diagramme de déploiement – LLM Service Orchestration

## 1. Vue d'ensemble

Le projet est déployé à l'aide de Docker Compose. Il repose sur une architecture microservices composée d'un frontend, d'un orchestrateur, de services métier (Sales, Inventory et Catalog), d'un service d'analyse, d'un broker RabbitMQ et d'une base de données PostgreSQL.

## 2. Diagramme de déploiement

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="architecture/deployment-dark.svg">
  <img src="architecture/deployment-light.svg" alt="Dans Docker Compose, le frontend est sur api_network, RabbitMQ sur broker_network et PostgreSQL sur db_network. L'orchestrateur, les services métier et les workers sont reliés à deux ou trois réseaux.">
</picture>

L'interface React (`frontend-react/`) se lance hors de Docker Compose, avec `npm run dev`.

## 3. Description des composants

| Composant | Rôle |
|---|---|
| Frontend | Interface utilisateur de l'application et consultation des données du tableau de bord. |
| Orchestrator | Expose les endpoints HTTP, coordonne les opérations et communique directement avec les services métier. |
| RabbitMQ | Assure le transport asynchrone des messages entre l'orchestrateur et le worker d'analyse. |
| Analysis Worker | Traite les demandes d'analyse et produit les résultats. |
| Sales Service | Fournit les informations relatives aux ventes. |
| Inventory Service | Fournit les informations relatives aux stocks. |
| Catalog Service | Fournit les informations du catalogue et les candidats de remplacement. Enregistre les décisions validées ou refusées avec contrôle du jeton d'autorisation et mécanisme d'idempotence. |
| PostgreSQL | Stocke les données métier et les résultats d'analyse. |
| Groq API | Fournit l'accès au modèle LLM utilisé par l'orchestrateur. |
| Provision / Migrate | Préparent les rôles, les permissions et les schémas de la base de données. |


## 4. Communication entre les composants

L'orchestrateur communique directement avec les services Sales, Inventory et Catalog via leurs API REST. Ces communications permettent notamment de récupérer les informations relatives aux ventes et aux stocks, de rechercher des produits candidats et d'enregistrer les décisions validées.

Le frontend communique avec l'orchestrateur via REST et interroge également directement les services Sales, Inventory et Catalog à travers des requêtes GET pour alimenter le tableau de bord.

L'orchestrateur communique avec le worker d'analyse à travers RabbitMQ selon un modèle requête/réponse asynchrone. Chaque requête utilise un identifiant de corrélation (`correlation_id`) permettant d'associer la réponse à la demande correspondante.

Le worker d'analyse interroge les services Sales, Inventory et Catalog via leurs API REST et enregistre les résultats nécessaires dans PostgreSQL.


## 5. Réseaux et déploiement

Docker Compose définit trois réseaux pour isoler les communications entre les composants :

- `api_network` : frontend, orchestrateur, Sales, Inventory, Catalog et Analysis Worker.
- `broker_network` : orchestrateur, Analysis Worker et RabbitMQ.
- `db_network` : Sales, Inventory, Catalog, Analysis Worker et PostgreSQL.

Les services sont connectés uniquement aux réseaux nécessaires à leur fonctionnement :

- Frontend : `api_network` uniquement.
- Orchestrator : `api_network` et `broker_network`.
- Sales, Inventory et Catalog : `api_network` et `db_network`.
- Analysis Worker : `api_network`, `broker_network` et `db_network`.
- RabbitMQ : `broker_network`.
- PostgreSQL : `db_network`.

Les ports exposés par Docker Compose sont liés à l'adresse `127.0.0.1`, ce qui limite leur accessibilité à la machine hôte.

PostgreSQL et RabbitMQ utilisent des volumes persistants afin de conserver leurs données. Les workers d'analyse peuvent être répliqués pour augmenter la capacité de traitement.
