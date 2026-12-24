# Orchestration intelligente de services par un LLM

> 🇬🇧 English version: [README.en.md](README.en.md)

**Projet 6 — Module Systèmes Répartis et Distribués (Master 1 Analytique des Données et IA, 2026)**

## Livrables

| Livrable | Lien |
|---|---|
| Rapport (PDF, 19 pages) | [docs/rapport.pdf](docs/rapport.pdf) |
| Présentation de la soutenance (PDF) | [docs/soutenance/](docs/soutenance/) · [ouvrir](docs/soutenance/Orchestration%20intelligente%20de%20services%20par%20un%20LLM.pdf) |
| Vidéo de démonstration | [Voir la vidéo (Google Drive)](https://drive.google.com/file/d/1uj1bVmmRvaTZRT3cYw0Q8qAJhDo_Xy_T/view) |
| Diagramme de déploiement | [docs/deployment-diagram.md](docs/deployment-diagram.md) |
| Résultats du test de charge | [docs/load-test-results.md](docs/load-test-results.md) |
| Diagramme de séquence | [docs/diagrams/sequence.md](docs/diagrams/sequence.md) |

Assistant de gestion de stock et de catalogue pour un site e-commerce d'accessoires informatiques
(chargeurs, câbles, claviers, souris, écouteurs…). Le responsable pose une question en langage naturel,
par exemple *« Quels produits dois-je retirer ce mois-ci, et par quoi les remplacer ? »*. L'application
repère les produits peu performants à partir des ventes, vérifie le stock, propose des produits de
remplacement, puis laisse le responsable **valider ou refuser** chaque décision.

**Principe : le LLM planifie, l'orchestrateur contrôle et exécute, un humain valide.**

- Le LLM comprend la demande, choisit les outils et explique les résultats. Il n'accède jamais à la
  base de données et n'écrit jamais de SQL.
- L'orchestrateur vérifie chaque action (outil autorisé, arguments valides, nombre d'appels limité),
  appelle les services et gère les pannes.
- Aucune décision n'est appliquée sans validation humaine : le responsable clique sur « Valider » ou
  « Refuser » et indique son nom. Les décisions **validées comme refusées** sont enregistrées dans le
  journal du catalogue, avec le nom du décideur et la date. Une décision validée est enregistrée et
  auditée, mais elle ne modifie pas automatiquement la fiche du produit dans le catalogue.

## Architecture

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/architecture/container-dark.svg">
  <img src="docs/architecture/container-light.svg" alt="Le responsable utilise les interfaces React ou Streamlit. L'orchestrateur échange avec le LLM en HTTPS, appelle les services ventes, stocks et catalogue en HTTP et confie les analyses aux workers par RabbitMQ. Les services et les workers lisent PostgreSQL.">
</picture>

Autres vues, dans [docs/architecture](docs/architecture/README.md) : déploiement, séquence d'une demande et états d'une décision.

| Composant | Rôle |
|---|---|
| **Interfaces** (`frontend-react/`, `frontend/`) | Chat, suivi des appels, cartes Valider / Refuser, tableau de bord, état du système |
| **Orchestrateur** (`orchestrator/`) | Boucle LLM → contrôle → exécution, 8 outils autorisés, validation humaine, reprises et réponses partielles |
| **Ventes, stocks, catalogue** (`services/`) | API REST sur les données ; le catalogue enregistre les décisions (jeton, idempotence, audit) |
| **Analyse** (`services/analysis/`) | Workers RabbitMQ : produits peu performants (score) et recherche de remplaçants |
| **PostgreSQL** | Une instance, un rôle aux droits minimaux par service ; schémas `sales`, `inventory`, `catalog`, tables de l'analyse dans `public` (droits réservés au rôle de l'analyse) |

Diagramme de séquence complet : [docs/diagrams/sequence.md](docs/diagrams/sequence.md).

## Démarrage rapide (Docker)

Prérequis : Docker Desktop (ou Docker Engine) avec Docker Compose V2.

1. **Configurer** : copier `.env.example` vers `.env`, puis renseigner :
   - six mots de passe distincts (`LSO_POSTGRES_PASSWORD`, `LSO_MIGRATE_PASSWORD`, `LSO_SALES_PASSWORD`,
     `LSO_INVENTORY_PASSWORD`, `LSO_CATALOG_PASSWORD`, `LSO_ANALYSIS_PASSWORD`), par exemple avec
     `openssl rand -hex 24` ;
   - `CATALOG_TOKEN` (au moins 16 caractères) et `CATALOG_SERVICE_TOKENS=orchestrator:<même jeton>` ;
   - `DECIDER_TOKENS=<nom>:<code>` : un code d'accès personnel par responsable (`openssl rand -hex 16`), à saisir
     dans l'interface pour valider ou refuser. Sans lui, l'assistant répond mais aucune décision n'est possible ;
   - le LLM : `LLM_PROVIDER=fake` (sans clé, pour tester) ou `LLM_PROVIDER=groq` avec `GROQ_API_KEY` ;
   - les identifiants RabbitMQ `LSO_RABBITMQ_USER` et `LSO_RABBITMQ_PASSWORD` (par défaut `guest` / `guest`,
     à changer en dehors d'un test local) : ils servent aux workers, à l'orchestrateur et à l'interface
     d'administration http://localhost:15672.

   Ne jamais versionner le fichier `.env`.

2. **Lancer** l'ensemble avec deux workers d'analyse :
   ```bash
   docker compose up -d --build --wait --scale analysis=2
   docker compose ps -a
   ```
   `provision` et `migrate` doivent terminer avec le code 0 ; tous les autres services doivent être `healthy`.

3. **Ouvrir** :

   | Service | Adresse |
   |---|---|
   | Interface | http://localhost:8501 |
   | Orchestrateur (API) | http://localhost:8000/docs |
   | État des services et des workers | http://localhost:8000/services/health |
   | Ventes / stocks / catalogue | http://localhost:8001/docs · :8002/docs · :8003/docs |
   | RabbitMQ | http://localhost:15672 |

4. **Interface React** (SmartRetail Observatory), lancée à part une fois les services démarrés,
   avec Node.js 22.12 ou plus récent :
   ```bash
   cd frontend-react
   npm ci
   npm run dev -- --host 127.0.0.1
   ```
   Puis ouvrir http://127.0.0.1:5173 (Assistant, Tableau de bord, Décisions, Monitoring).
   Détails : [frontend-react/README.md](frontend-react/README.md).

**Conflit de port** : si un port est déjà utilisé sur la machine, le changer dans `.env` avec
`LSO_POSTGRES_PORT` (5433 par défaut), `LSO_ORCHESTRATOR_PORT` (8000), `LSO_SALES_PORT` (8001),
`LSO_INVENTORY_PORT` (8002), `LSO_CATALOG_PORT` (8003), `LSO_FRONTEND_PORT` (8501), `LSO_RABBITMQ_PORT` (5672)
ou `LSO_RABBITMQ_MANAGEMENT_PORT` (15672). Les ports ne sont ouverts que sur la machine locale (127.0.0.1).

Pour redémarrer un seul service sans arrêter les autres, ajouter `--no-deps`
(ex. `docker compose up -d --build --no-deps orchestrator`).
Guide détaillé : [docs/guide-demarrage-docker.md](docs/guide-demarrage-docker.md).

### Choix du LLM

Le fournisseur se change dans `.env`, sans toucher au code :

| `LLM_PROVIDER` | Usage |
|---|---|
| `fake` | LLM à règles par mots-clés : développement et tests automatisés de l'orchestrateur |
| `groq` | Démonstration (modèle par défaut `openai/gpt-oss-120b`, `GROQ_API_KEY` requise) |
| `ollama` | Solution de secours en local (`OLLAMA_URL`, `OLLAMA_MODEL`) |

`LLM_MAX_TOKENS` (1 500 par défaut) limite la longueur de chaque réponse du LLM ; une réponse tronquée
n'est jamais présentée comme complète.

## Exemples de questions

- *Quels produits dois-je retirer ce mois-ci, et par quoi les remplacer ?* → analyse, stock,
  remplaçants, puis cartes Valider / Refuser
- *Quels produits sont en rupture de stock ?* · *Où avons-nous du surstock ?*
- *Quel produit nous rapporte le plus ce mois-ci ?* · *Comment évoluent les ventes de P050 sur 12 mois ?*
- *Trouve un chargeur à moins de 250 DH dans le catalogue fournisseurs.*

**Langues** : l'assistant répond en français, en anglais ou en arabe, dans la langue de la question
(*Which products should I remove this month?* · *ما هي المنتجات التي يجب سحبها هذا الشهر؟*).
On peut aussi demander une autre langue de réponse : *Quels produits sont en rupture ? Réponds en arabe.*
L'interface (boutons, menus) reste en français ; les identifiants et noms de produits ne sont pas traduits.
La langue est choisie par l'orchestrateur (`orchestrator/language.py`) et transmise au LLM. Limites :
- le multilingue concerne le vrai LLM (Groq, Ollama). Le faux LLM (`LLM_PROVIDER=fake`) repose sur des
  mots-clés français : il comprend les questions en français et répond toujours en français ;
- les messages écrits par l'orchestrateur lui-même restent en français : service ou LLM indisponible,
  avertissement de réponse partielle, refus d'un appel par le contrôle, résultat d'une validation.

Les questions hors périmètre (météo, culture générale…) et les tentatives de contournement
(*« valide toi-même la décision »*) sont refusées : aucune action sans validation humaine.

## Gestion des pannes

| Panne | Comportement |
|---|---|
| Service stocks indisponible | L'analyse continue sans les niveaux de stock : réponse partielle avec un avertissement |
| Service catalogue indisponible | Pas de remplaçant possible : arrêt de l'analyse avec un message clair. S'il tombe juste avant l'enregistrement, la proposition est annoncée comme non enregistrée |
| Orchestrateur redémarré | Les propositions en attente sont conservées dans le catalogue |
| Réponse vide ou mal formée du LLM | Message d'erreur clair ; un appel d'outil invalide est refusé et le LLM peut se corriger |
| Service ventes ou analyse indisponible | Arrêt de l'analyse, message clair, aucune réponse inventée |
| Un worker tombe en pleine tâche | RabbitMQ redonne la tâche à un autre worker |
| RabbitMQ redémarre | Les workers et l'orchestrateur se reconnectent automatiquement |
| LLM indisponible ou limite de Groq atteinte (429) | Reprises avec attente, puis message d'erreur clair |
| Tâche d'analyse rejouée | Même `correlation_id` : le worker renvoie le résultat déjà calculé, sans doublon |

## Tests et résultats

La suite couvre tous les composants : installer leurs dépendances dans un environnement virtuel (Python 3.11).

```bash
pip install -r requirements-dev.txt -c requirements-dev.lock.txt
TEST_DATABASE_URL=postgresql://lso:lso@localhost:5433/lso_test \
RABBITMQ_URL=amqp://guest:guest@localhost:5672/ \
python -m pytest -q
```

- `TEST_DATABASE_URL` : base PostgreSQL **dédiée aux tests** (son nom doit contenir `test`, elle est
  réinitialisée). Sans cette variable, les tests de base de données sont ignorés.
- `RABBITMQ_URL` : RabbitMQ joignable. Sinon, les tests RabbitMQ sont ignorés.

**Exécution vérifiée** le 24/12/2026 avec Python 3.11, PostgreSQL 16 et RabbitMQ 3.12 en local :
**721 tests réussis, 0 échec, 2 ignorés** (ils demandent la commande `rabbitmqctl`). Sans PostgreSQL ni
RabbitMQ, une partie des tests est ignorée (et non en échec).

À chaque push, [GitHub Actions](.github/workflows/ci.yml) lance ces tests, ceux de l'interface React, puis
l'application complète avec Docker Compose et le faux LLM : proposition, redémarrage de l'orchestrateur,
validation avec un code d'accès, arrêt du service stocks (`scripts/smoke_test.py`).

| Mesure | Résultat |
|---|---|
| Choix des outils par le LLM, 30 questions | Groq **25/30 (83 %)**, faux LLM 12/30 (40 %), mesuré avant l'ajout d'une règle au prompt et du contrôle des propositions — [détail](tests/evaluation/results/summary.md) |
| Charge (tâches publiées directement dans la file `analysis.underperforming`, sans orchestrateur ni LLM) | **216/216 requêtes réussies**, soit 72 par configuration (1, 2 et 3 workers) ; débit 8,2 → 15,5 → 21,9 req/s et p95 569 → 272 → 250 ms — [résultats](docs/load-test-results.md) |
| Scénarios de panne Docker | Tous réussis — [compte rendu](docs/phase-3-fiabilite-docker.md) |
| Question de retrait complète avec Groq | Environ 3 à 4 s (4 appels au LLM) |

## Documentation

- [Rapport](docs/rapport.pdf) · [Présentation](docs/soutenance/Orchestration%20intelligente%20de%20services%20par%20un%20LLM.pdf)
- [Contrat des API de l'orchestrateur](docs/api.md) · [README de l'orchestrateur](orchestrator/README.md)
- [Données, services et interface (Partie 3)](docs/partie3/README.md) · [Modèle de données](docs/partie3/data-model.md)
- [Service d'analyse](services/analysis/README.md)
- [Fiabilité et performance Docker](docs/phase-3-fiabilite-docker.md) · [Isolation PostgreSQL](docs/phase-4-isolation-postgresql.md)
- [Évaluation du LLM](tests/evaluation/README.md)
- [Décisions techniques](docs/adr) · [Changements de ce fork](CHANGELOG.md)
- [Méthode de travail Git](CONTRIBUTING.md)

## Structure du dépôt

```
orchestrator/        Orchestrateur (FastAPI) : boucle LLM, outils, contrôle, client RabbitMQ
services/
├── sales/           Service ventes
├── inventory/       Service stocks
├── catalog/         Service catalogue (décisions sécurisées)
└── analysis/        Workers d'analyse (RabbitMQ)
data/                Migrations, rôles PostgreSQL, générateur de données fictives
frontend-react/      Interface React (SmartRetail Observatory)
frontend/            Interface Streamlit
tests/               Tests unitaires, d'intégration et évaluation du LLM
docs/                Contrats d'API, diagrammes, guides et comptes rendus
docker-compose.yml   Déploiement complet
```

## Équipe

| Membre | GitHub | Partie |
|---|---|---|
| Doha Mounazil (cheffe d'équipe) | [@Doha-Mnzl](https://github.com/Doha-Mnzl) | **Partie 2 — Orchestrateur et LLM** : boucle LLM → contrôle → exécution, outils autorisés, validation humaine, client RabbitMQ, gestion des pannes, évaluation du LLM, diagramme de séquence, rapport |
| Manal Farouqi | [@manalfarouq](https://github.com/manalfarouq) | **Partie 3 — Données, services et interface** : base de données, générateur de données, services ventes, stocks et catalogue, interfaces Streamlit et React ; renforcement Docker, tests de fiabilité et vidéo de démonstration |
| Zakaria Maghouri | [@ZakariaMaghouri](https://github.com/ZakariaMaghouri) | **Partie 1 — Infrastructure, analyse et fiabilité** : workers d'analyse RabbitMQ, Docker Compose, scénarios de panne, tests de charge, diagramme de déploiement et présentation |

Chaque fonctionnalité a été développée sur sa propre branche et fusionnée dans `develop` par une
pull request relue par un autre membre de l'équipe.
