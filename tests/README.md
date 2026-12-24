# Tests

> *English summary: functional, integration and contract tests (pytest), LLM tool-choice evaluation, RabbitMQ load test and failure scenarios. Commands below.*

Résultat de référence : **672 tests réussis, 0 échec, 0 ignoré** (13/12/2026, Python 3.13, PostgreSQL 16, RabbitMQ 3.12 en local).

## Contenu

| Dossier / fichier | Ce qui est testé |
|---|---|
| `test_orchestrator.py`, `test_tool_args.py`, `test_llm.py`, `test_language.py`, `test_sales_totals.py` | Boucle LLM → contrôle → exécution, contrôle des arguments, fournisseurs LLM, choix de la langue, totaux déterministes |
| `test_rpc*.py`, `analysis/` | Client RabbitMQ (requête/réponse, reprises, course entre reprises), worker d'analyse, redistribution des tâches |
| `sales/`, `inventory/`, `catalog/` | Routes REST et contrats des services métier |
| `decisions/` | Décisions sécurisées : jeton, idempotence, audit, transactions, contrat avec l'orchestrateur |
| `data/` | Générateur de données, migrations, garde-fous de réinitialisation, import REES46 |
| `frontend/`, `scripts/` | Interface Streamlit et script de démonstration |
| `evaluation/` | Évaluation du choix des outils par le LLM sur 30 questions — [README](evaluation/README.md) |
| `load_test.py` | Test de charge des workers d'analyse via RabbitMQ |

## Lancer la suite pytest

Depuis la racine du dépôt (dépendances installées comme indiqué dans le [README principal](../README.md#tests-et-qualité)) :

```bash
TEST_DATABASE_URL=postgresql://lso:lso@localhost:5433/lso_test \
RABBITMQ_URL=amqp://guest:guest@localhost:5672/ \
python -m pytest -q
```

La base de `TEST_DATABASE_URL` doit être **dédiée aux tests** (son nom contient `test`, elle est réinitialisée). Sans PostgreSQL ou sans RabbitMQ, les tests concernés sont ignorés, pas en échec.

## Test de charge

Le script publie directement dans la file `analysis.underperforming` : il sollicite les workers sans passer par l'orchestrateur ni par un LLM. Il ne démarre ni ne met à l'échelle aucun conteneur, et refuse de tourner sans confirmation explicite d'un environnement isolé.

**Environnement isolé.** Le test écrit des résultats d'analyse dans la base du worker : ne le lancez jamais sur une pile contenant des données à conserver. Utilisez un projet Docker Compose séparé, avec ses propres volumes, et arrêtez d'abord la pile de démonstration (ou changez les ports `LSO_*` dans le `.env`) pour éviter les conflits de ports. Les variables `LOAD_TEST_ISOLATED` et `LOAD_TEST_WORKER_DB_ISOLATED` sont des confirmations de l'opérateur : le script ne peut pas vérifier lui-même l'isolation.

```bash
docker compose down                                          # arrêter la pile de démonstration
docker compose -p lso-bench up -d --build --wait --scale analysis=2   # pile isolée, 1, 2 ou 3 workers
LOAD_TEST_ISOLATED=YES LOAD_TEST_WORKER_DB_ISOLATED=YES \
LOAD_TEST_RABBITMQ_URL='amqp://<utilisateur>:<mot de passe>@localhost:5672/' \
LOAD_TEST_ALLOWED_HOST=localhost \
python tests/load_test.py --workers 2
docker compose -p lso-bench down -v                         # supprimer la pile isolée et ses volumes
```

Par défaut : 4 requêtes de préchauffage, 3 séries de 24 requêtes, 4 en parallèle. Résultats et graphique : [docs/load-test-results.md](../docs/load-test-results.md).

## Scénarios de panne

Les pannes (worker tué, RabbitMQ redémarré, catalogue suspendu, service stocks arrêté) et leurs résultats mesurés sont décrits dans [docs/phase-3-fiabilite-docker.md](../docs/phase-3-fiabilite-docker.md) et dans la section 6.2 du [rapport](../docs/rapport.pdf). Démonstration rapide :

```bash
docker compose stop inventory     # puis poser une question sur les ventes et le stock d'un produit
docker compose start inventory
```
