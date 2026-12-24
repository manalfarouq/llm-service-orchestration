# Guide d'utilisation

- [Installation détaillée](#installation-détaillée)
- [Choix du LLM](#choix-du-llm)
- [Exemples de questions](#exemples-de-questions)
- [Tests](#tests)

## Installation détaillée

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
   Détails : [frontend-react/README.md](../frontend-react/README.md).

**Conflit de port** : si un port est déjà utilisé sur la machine, le changer dans `.env` avec
`LSO_POSTGRES_PORT` (5433 par défaut), `LSO_ORCHESTRATOR_PORT` (8000), `LSO_SALES_PORT` (8001),
`LSO_INVENTORY_PORT` (8002), `LSO_CATALOG_PORT` (8003), `LSO_FRONTEND_PORT` (8501), `LSO_RABBITMQ_PORT` (5672)
ou `LSO_RABBITMQ_MANAGEMENT_PORT` (15672). Les ports ne sont ouverts que sur la machine locale (127.0.0.1).

Pour redémarrer un seul service sans arrêter les autres, ajouter `--no-deps`
(ex. `docker compose up -d --build --no-deps orchestrator`).
Guide détaillé : [docs/guide-demarrage-docker.md](guide-demarrage-docker.md).

## Choix du LLM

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

## Tests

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
