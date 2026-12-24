# Partie 3 — Données, services et interface

Responsable : Manal Farouqi · Epic Jira LSO-3 · Projet 6 « Orchestration intelligente de services par un LLM »

La Partie 3 fournit les **données** fictives, les **trois services métier** (ventes, stocks, catalogue
avec décisions) et l'**interface Streamlit**. L'orchestrateur (Partie 2) et les workers Analysis
(Partie 1) la consomment.

État de ce document : version finale de `develop` (12/12/2026), après intégration des parties 1 et 2.
Les commandes et réponses citées ont été exécutées (voir [tests.md](tests.md)). Le démarrage complet se
fait avec Docker Compose : voir le [README principal](../../README.md).

| Document | Contenu |
|---|---|
| [api.md](api.md) | Routes, paramètres, réponses, erreurs, règles de calcul et de devise |
| [data-model.md](data-model.md) | Schémas PostgreSQL, diagramme ER, contraintes, jeu de données |
| [decisions-equipe.md](decisions-equipe.md) | Sécurité des décisions, décisions D-1 à D-6, limites, corrections à transmettre |
| [guide-demo.md](guide-demo.md) | Démonstration reproductible, pas à pas |
| [tests.md](tests.md) | Commandes de test et résultats de la validation |
| [compose-proposition.yml](compose-proposition.yml) | Historique : première proposition Compose, remplacée par le [`docker-compose.yml`](../../docker-compose.yml) final |

README par composant : [ventes](../../services/sales/README.md) ·
[stocks](../../services/inventory/README.md) · [catalogue](../../services/catalog/README.md) ·
[données](../../data/README.md) · [interface](../../frontend/README.md).

## Architecture

```mermaid
flowchart TB
    U([Responsable du magasin]) --> UI

    subgraph P3["Partie 3"]
        UI["Interface Streamlit<br/>:8501"]
        subgraph SVC["Services Partie 3"]
            direction LR
            S["Ventes<br/>:8001"]
            I["Stocks<br/>:8002"]
            C["Catalogue et décisions<br/>:8003"]
        end
        G[["data.migrate<br/>data.generate<br/>data.verify"]]
    end

    subgraph P2["Partie 2"]
        O["Orchestrateur FastAPI<br/>:8000"]
        L["LLM<br/>fake, Groq ou Ollama"]
    end

    subgraph P1["Partie 1"]
        Q[("RabbitMQ")]
        A["Worker Analysis"]
    end

    DB[("PostgreSQL")]

    UI -- "POST /chat, POST /actions/id/decision<br/>GET /health, /services/health" --> O
    UI -. "GET seulement, tableaux de bord (D-5)" .-> SVC
    O <--> L
    O -- "GET /sales, /stocks, /catalog/search<br/>POST /decisions avec jeton et Idempotency-Key" --> SVC
    O -- "RPC : reply_to + correlation_id" --> Q
    Q -- "files analysis.underperforming<br/>et analysis.replacements" --> A
    A -- "lecture REST (D-2)" --> SVC
    SVC -- "un schéma par service :<br/>sales, inventory, catalog" --> DB
    G -- "migrations, seed reproductible" --> DB
```

Les traits pleins existent dans le code et sont testés. Les pointillés sont les lectures directes de
l'interface pour ses tableaux de bord. Les outils `find_underperforming_products` et `find_replacements`
passent par RabbitMQ jusqu'aux workers Analysis (1 à 3 répliques), qui lisent les services par REST.

Règles appliquées dans le code :

- **Un schéma par service**, aucune clé étrangère entre schémas, aucun accès croisé : les autres
  composants passent par REST.
- **Toute écriture passe par l'orchestrateur.** L'interface appelle `POST /actions/{id}/decision` et
  ne touche jamais `POST /decisions`. Elle ne lit les services qu'en `GET`.
- **Aucune modification commerciale automatique** : une décision validée est enregistrée et auditée ;
  aucun produit n'est modifié ni supprimé.
- **Aucun résultat inventé** : un service indisponible produit une erreur visible (`partial`,
  « Indisponible ») et jamais un chiffre de remplacement.
- **Pannes** : base injoignable ⇒ HTTP 503 ; objet inconnu ⇒ 404 ; paramètre invalide ⇒ 422.

## Interactions avec les autres parties

| Avec | Ce que la Partie 3 fournit | État vérifié |
|---|---|---|
| Orchestrateur (Partie 2) | Routes de [api.md](api.md) ; les 4 outils de lecture et `record_decision` fonctionnent sur les vrais services | Intégré : démonstration du [guide](guide-demo.md) |
| Analysis (Partie 1) | Tendances, marges, stocks, candidats (`/catalog/candidates/{id}`) | Intégré (PR #11, #20) : scénario « retirer / remplacer » de bout en bout, validation et refus enregistrés dans le catalogue |
| Docker Compose (Partie 1) | Première proposition [compose-proposition.yml](compose-proposition.yml) | Intégré : [`docker-compose.yml`](../../docker-compose.yml) final (PR #18 à #20), un rôle PostgreSQL par service |

## Installation

Prérequis : Python 3.11, Docker (pour PostgreSQL). Le dépôt n'a pas de fichier `requirements` à la
racine : chaque composant a le sien.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r data/requirements.txt -r services/sales/requirements.txt \
  -r services/inventory/requirements.txt -r services/catalog/requirements.txt \
  -r orchestrator/requirements.txt -r frontend/requirements.txt pytest
```

## Données : migrations, génération, vérification

PostgreSQL local (le port 5433 évite un conflit avec une base existante) :

```bash
docker run -d --name lso-p3-postgres -e POSTGRES_USER=lso -e POSTGRES_PASSWORD=lso \
  -e POSTGRES_DB=lso -p 127.0.0.1:5433:5432 postgres:16-alpine
docker exec lso-p3-postgres psql -U lso -d postgres -c "create database lso_test"   # base des tests
export DATABASE_URL=postgresql://lso:lso@localhost:5433/lso

python -m data.migrate                          # schémas et migrations (rejouable)
python -m data.generate --seed 42 --if-empty    # graine 42, date de référence 2026-10-31
python -m data.verify                           # 0 anomalie sur 11 vérifications
```

Résultat attendu : `0 anomalie(s) sur 11 vérifications — empreinte afb34e260f7a9ec3` sur une base
neuve (l'empreinte inclut les décisions : elle change dès qu'une décision est enregistrée).

`--if-empty` ne touche jamais une base déjà remplie. Les réinitialisations sont protégées :

| Commande | Sur une base remplie |
|---|---|
| `python -m data.generate --reset` | Refusée : `--allow-data-loss` requis |
| `python -m data.migrate --reset` | Refusée s'il existe des décisions humaines (`--allow-decision-loss`), puis s'il existe des lignes (`--allow-data-loss`) |
| `migrate --reset --allow-data-loss` | Supprime les trois schémas puis les recrée |
| `generate --reset --allow-data-loss` | Vide les tables listées (`TRUNCATE … RESTART IDENTITY`) puis régénère |
| `--allow-decision-loss` en plus | Requis seulement s'il existe des décisions hors `seed`. À réserver à une base de test, après sauvegarde |

### Extension « ventes réelles » (REES46, schéma `rees46`)

Option indépendante du mode synthétique : import des achats d'une vraie boutique d'électronique dans un schéma dédié,
hors contrats des services (ni coût, ni stock, ni fournisseur, ni devise : la source n'en contient pas). Les services
ne lisent pas ce schéma. Provenance, licence, rejets, reproduction et limites :
[donnees-reelles-rees46.md](donnees-reelles-rees46.md).

## Services et interface

Un terminal par commande, depuis la racine du dépôt :

```bash
uvicorn services.sales.main:app --port 8001
uvicorn services.inventory.main:app --port 8002
export T=$(openssl rand -hex 24)    # jeton de l'orchestrateur, à réutiliser ci-dessous
CATALOG_SERVICE_TOKENS="orchestrator:$T" uvicorn services.catalog.main:app --port 8003
USE_MOCK_SERVICES=false LLM_PROVIDER=fake CATALOG_TOKEN="$T" uvicorn orchestrator.main:app --port 8000
cd frontend && streamlit run app.py
```

Documentation interactive : `http://localhost:8001/docs`, `:8002/docs`, `:8003/docs`. Pour une pile
isolée prête à l'emploi, voir le [guide de démonstration](guide-demo.md).

### Variables d'environnement

| Variable | Composant | Défaut | Rôle |
|---|---|---|---|
| `DATABASE_URL`, ou `SALES_DATABASE_URL` / `INVENTORY_DATABASE_URL` / `CATALOG_DATABASE_URL` | services, données | `postgresql://lso:lso@localhost:5432/lso` | Connexion PostgreSQL |
| `DB_CONNECT_TIMEOUT` | ventes, stocks, catalogue | `3` | Délai de connexion en secondes (≥ 1 vérifié pour ventes et stocks) |
| `AS_OF_DATE` | ventes, stocks | dernière date en base | Date d'analyse `AAAA-MM-JJ`. Ventes : entre 1900 et 2100, vérifiée au démarrage |
| `DEMAND_WINDOW_DAYS`, `OVERSTOCK_DAYS` | stocks | `30`, `180` | Règles de couverture (D-4) |
| `CATALOG_SERVICE_TOKENS` | catalogue | vide : toute écriture refusée | Clients autorisés à écrire : `client:jeton,…`. Nom en minuscules (`^[a-z0-9][a-z0-9_-]{0,49}$`) ; `seed`, `avant-002` et `legacy-unauthenticated` réservés ; jeton de 16 caractères minimum ; un jeton partagé par deux clients annule les deux entrées. Une entrée invalide est ignorée (avertissement dans le journal) et provoque un `401` |
| `DECISIONS_LEGACY_ORCHESTRATOR` | catalogue | `false` | `true` : accepte la forme exacte de l'ancien appel sans jeton. **Non sûr** ; inutilisable avec l'orchestrateur actuel (voir [decisions-equipe.md](decisions-equipe.md)) |
| `LEGACY_DECIDED_BY`, `LEGACY_DEDUP_SECONDS` | catalogue | `inconnu (orchestrateur non authentifié)`, `60` | Réglages du mode legacy |
| `ORCHESTRATOR_URL` | interface | `http://localhost:8000` | Seul point d'action de l'interface |
| `SALES_URL`, `INVENTORY_URL`, `CATALOG_URL` | interface | `:8001`, `:8002`, `:8003` | Lectures des tableaux de bord |
| `DASHBOARD_DIRECT_READ` | interface | `true` | `false` : aucun appel direct aux services (D-5) |
| `STORE_NAME` | interface | `SmartRetail — accessoires informatiques` | Titre |
| `DECIDER_TOKENS` | orchestrateur | vide : aucune décision possible | Codes d'accès des responsables, `nom:code` séparés par des virgules |
| `UI_HTTP_TIMEOUT`, `UI_CHAT_TIMEOUT`, `UI_DECISION_TIMEOUT` | interface | `5`, `90`, `30` | Délais en secondes |
| `USE_MOCK_SERVICES`, `LLM_PROVIDER`, `CATALOG_TOKEN`, `SALES_URL`… | orchestrateur | `true`, `fake`, vide | Réglages de la Partie 2, cités pour la démonstration |

La devise n'est **pas** un réglage : elle est stockée par ligne (colonne `currency`, défaut `MAD`).

## Tests

```bash
TEST_DATABASE_URL=postgresql://lso:lso@localhost:5433/lso_test python -m pytest -rs
```

`TEST_DATABASE_URL` peut aussi venir du fichier `.env` (modèle : `.env.example`) ; le shell reste prioritaire.
Détails, garde du nom de base et résultats : [tests.md](tests.md).
