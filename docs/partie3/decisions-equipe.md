# Décisions d'équipe, sécurité des décisions, limites

Ce document recense : la **sécurité des décisions** (comportement actuel du code), les décisions
communes D-1 à D-6 que l'équipe n'a pas validées, les **limites restantes** et les **corrections à
transmettre** à Doha (Partie 2) et à Zakaria (Partie 1).

## 1. Sécurité des décisions

Le catalogue est **sûr par défaut** : une écriture exige un jeton de service, une décision explicite et
une clé d'idempotence. Les routes et codes sont dans [api.md](api.md).

| Garantie | Mécanisme | Vérifié par |
|---|---|---|
| L'appelant est un client connu | `Authorization: Bearer` comparé en temps constant à `CATALOG_SERVICE_TOKENS` ; sans jeton configuré, toute écriture est refusée | 401 en démonstration ; `tests/decisions/test_decisions_security.py` |
| Pas d'approbation implicite | `decision` obligatoire (`approved`, `refused`, `pending`) ; `422` sinon | `tests/decisions/test_decisions_security.py` |
| Identité tracée | `recorded_by_client` vient du jeton, jamais du corps ; `decided_by` reste **déclaratif** | démonstration : décideur `manal`, client `demo` |
| Pas de doublon | `Idempotency-Key` obligatoire (`400` sinon), unique par client, empreinte SHA-256 des champs ; rejeu `200`, champ modifié `409` | démonstration : 201, 200, 409 |
| Tout ou rien | décision et événement d'audit dans **une** transaction, validée avant la réponse de succès ; en cas d'échec, rien n'est écrit | `tests/decisions/test_transactions.py` |
| Audit en ajout seul | déclencheur qui refuse `UPDATE` et `DELETE` sur le journal (il ne bloque ni `TRUNCATE` ni `DROP SCHEMA`, réservés aux réinitialisations consenties) ; chaque événement garde l'acteur déclaré et le client authentifié | démonstration : `UPDATE` refusé |
| États finaux immuables | `approved`, `refused`, `cancelled` n'ont plus de transition (`409`) | démonstration : `approved → refused` refusé |
| Produit jamais modifié | une décision n'écrit que dans `decisions` et `decision_events` | démonstration : P003 et P005 inchangés |

Limite assumée : seul le **client de service** est authentifié. L'auteur humain (`decided_by`) est saisi
dans l'interface et reste une déclaration.

### Parcours d'une validation

```mermaid
sequenceDiagram
    actor H as Responsable
    participant UI as Interface Streamlit
    participant O as Orchestrateur
    participant C as Catalogue
    participant DB as PostgreSQL

    H->>UI: Valider, nom du décideur, Confirmer
    UI->>O: POST /actions/{id}/decision {approved, decided_by}
    O->>C: POST /decisions<br/>Bearer, Idempotency-Key = id de l'action,<br/>decision, decided_by
    C->>DB: BEGIN, décision + événement d'audit, COMMIT
    DB-->>C: validé
    C-->>O: 201 (ou 200 si rejeu)
    O-->>UI: executed ou refused
    UI->>C: GET /decisions/{id} (relecture)
    C-->>UI: decision_status = approved
    UI-->>H: succès annoncé après relecture seulement
```

L'interface n'annonce un succès qu'après avoir relu la décision dans le catalogue, en mode réel et si
`DASHBOARD_DIRECT_READ=true`. Avec `DASHBOARD_DIRECT_READ=false`, la relecture est impossible et le
résultat reste « non vérifié » (classe UNCERTAIN). En mode simulé, elle affiche « rien n'a été écrit dans
le catalogue réel ».

### États de l'interface après un résultat

Définis dans `frontend/views/components.py` (`_decide`, lignes 185-252). Tous les résultats, quelle que
soit leur classe, restent visibles dans « Traitées pendant cette session ».

| Classe | Quand | Ce que voit l'utilisateur |
|---|---|---|
| FINAL | décision ou refus relu dans le catalogue réel ; validation ou refus **simulé** | résultat établi, plus aucune action possible |
| RETRYABLE | l'orchestrateur refuse la requête sans rien exécuter (4xx autre que 404 et 409), ou le catalogue refuse l'écriture (`catalog_status` présent, autre que 409) : la proposition reste en attente | nouvelle tentative possible |
| UNCERTAIN | la décision a pu être enregistrée : délai dépassé, orchestrateur injoignable ou 5xx, `failed` sans réponse du catalogue, succès ou refus **non relu**, proposition absente de la file ou 404 | « Résultat inconnu » : jamais de succès affiché ; bouton **« Vérifier l'état »** avant toute nouvelle tentative |
| BLOCKED | conflit d'idempotence (`409`, direct ou rapporté par l'orchestrateur) : une décision différente existe déjà sous cette clé | aucune nouvelle décision ni vérification |

Hors de ces classes : si le mode de l'orchestrateur est inconnu ou diffère de celui de la proposition,
l'interface désactive les boutons de décision avec un avertissement.

Le mode (réel ou simulé) n'est reconnu que par le booléen `mock_services` de `GET /health` de
l'orchestrateur ; un mode inconnu n'affiche aucune donnée réelle.

## 2. Décisions communes D-1 à D-6

Aucune n'est validée par l'équipe. Le code applique une hypothèse configurable pour chacune.

| # | Question | Hypothèse appliquée | Réversibilité | À obtenir de |
|---|---|---|---|---|
| D-1 | Devise : DH (Jira LSO-25) ou euro (`docs/api.md`) ? | DH : le jeu de données est en `MAD`, la devise est stockée par ligne et renvoyée dans `currency` | Changer la valeur écrite par `data/catalog_spec.py` ; le schéma accepte toute devise ISO | Doha, Zakaria |
| D-2 | Analysis lit-il PostgreSQL ou les API REST ? | REST (LSO-8 : pas d'accès direct à la base) ; route `/catalog/candidates/{id}` prévue | Si SQL direct : publier des vues en lecture seule | Zakaria |
| D-3 | Cycle de vie et sécurité des décisions | Catalogue sûr par défaut (section 1) | Mode legacy : inutilisable avec l'orchestrateur actuel | Doha |
| D-4 | Formules (`trend_6m`, marge, couverture, surstock) | [api.md](api.md) : fenêtre 30 jours, surstock 180 jours | `DEMAND_WINDOW_DAYS`, `OVERSTOCK_DAYS` | Zakaria |
| D-5 | Les tableaux de bord lisent-ils les services en `GET` direct ? | Oui, en lecture seule ; toute action passe par l'orchestrateur | `DASHBOARD_DIRECT_READ=false` | Doha |
| D-6 | Ports, base, variables, Compose | 8001, 8002, 8003, 8501 ; une base, trois schémas ; `DATABASE_URL` | [compose-proposition.yml](compose-proposition.yml) | Zakaria |

## 3. À transmettre à Doha (Partie 2, orchestrateur)

L'orchestrateur et son contrat n'ont **pas** été modifiés par la Partie 3. Corrections proposées :

| # | Constat | Où | Proposition |
|---|---|---|---|
| 1 | Le texte du faux LLM écrit « € » alors que les données sont en `MAD`. Observé : « Écouteurs Bluetooth (S104, 24.0 €) » en mode simulé | `orchestrator/llm.py:149` (le symbole n'apparaît qu'ici ; les prix des mocks sont « en euros » par la convention de `docs/api.md`) | Utiliser le champ `currency` renvoyé par les services (D-1) |
| 2 | Le faux LLM formate `quantity` et `coverage_days` sans gérer `null` : « stock None (None j) » possible ; `trend_6m` nul lève une `TypeError` | `orchestrator/llm.py:142-143` | Afficher « non disponible » quand la valeur est `null` |
| 3 | **Résolu** : les propositions en attente sont créées dans le catalogue avec `decision: pending`, puis `/approve` ou `/refuse` ; elles survivent à un redémarrage | `orchestrator/proposals.py` | — |
| 4 | **Résolu** : `docs/api.md` renvoie désormais à [api.md](api.md) comme référence des routes des services (devise par ligne, codes d'erreur) | `docs/api.md` | — |
| 5 | Le service des ventes répond `409` quand le périmètre mélange des devises | outil `get_sales_summary` | Traiter ce `409` comme une erreur métier lisible, pas comme une panne |
| 6 | Le catalogue en mode legacy rejette (`401`) tout appel de l'orchestrateur actuel, qui envoie toujours `decision`, `decided_by` et `Idempotency-Key` | contrat D-3 | Ne jamais activer le mode legacy ; `CATALOG_TOKEN` doit valoir le jeton `orchestrator:<jeton>` du catalogue |

## 4. À transmettre à Zakaria (Partie 1, infra et Analysis)

| # | Constat | Proposition |
|---|---|---|
| 1 | **Résolu** (PR #11, #20) : workers Analysis branchés par RabbitMQ, lecture des données par REST (D-2) | — |
| 2 | **Résolu** (PR #18 à #20) : `docker-compose.yml` complet | — |
| 3 | **Résolu** (PR #19) : un rôle PostgreSQL par schéma, sans droit DDL, et un rôle propriétaire pour la migration | — |
| 4 | Fenêtre de demande (30 j) et seuil de surstock (180 j) non validés | Valider D-4 avec les règles du worker |
| 5 | **Partiellement résolu** : volume persistant `lso_postgres_data` défini dans `docker-compose.yml`. Pas de politique de sauvegarde (données fictives, régénérables). `--reset` reste refusé sur une base non vide sans `--allow-data-loss` (et `--allow-decision-loss` pour les décisions humaines) | Hors périmètre du projet : faire une sauvegarde avant tout `--reset` sur des données réelles |

## 5. Limites restantes de la Partie 3

Le code validé est gelé pendant cette phase : ces points sont **documentés, non corrigés**.

| Limite | Effet | Contournement |
|---|---|---|
| Scénario « retirer / remplacer » non démontrable sur les vrais services | L'assistant s'arrête avec « Analyse impossible » ; les propositions n'existent qu'en mode simulé ou via `curl` | Dépend d'Analysis |
| Seul le client de service est authentifié ; les `GET` sont ouverts | `decided_by` est déclaratif | Réseau interne supposé |
| Mode legacy conservé dans le code, mais incompatible avec l'orchestrateur actuel | Risque d'activation par erreur ; `/health` le signale par `legacy_mode` | Ne pas l'activer |
| Validation partielle de la configuration | Catalogue : `DB_CONNECT_TIMEOUT` et `LEGACY_DEDUP_SECONDS` non vérifiés ; stocks : `AS_OF_DATE` sans bornes d'année | Fournir des valeurs valides |
| `AS_OF_DATE` postérieur aux données | Ventes : zéros sans erreur, mois courant sous-estimé. Stocks : sans effet, `as_of` est plafonné à l'instantané | Laisser `AS_OF_DATE` vide |
| La demande est « censurée » par les ruptures | Un produit en rupture a peu de sorties, donc une couverture trompeuse | Lire le statut `stockout` en priorité |
| Lectures en autocommit, sans instantané | Une lecture pendant une régénération peut être incohérente | Ne pas régénérer pendant les lectures |
| Normalisation des accents différente en SQL (`translate`) et en Python (NFKD) | Les caractères hors liste (ÿ, œ) peuvent ne pas correspondre | — |
| Interface : colonne « Temps de réponse » affiche `None` pour un service arrêté | Cosmétique, observé en démonstration | — |
| Commentaire obsolète `devise configurée` dans `data/catalog_spec.py` | Documentation interne trompeuse (aucune variable `CURRENCY`) | — |
| `data.generate` et `data.migrate` n'indiquent pas les mêmes consentements dans le même ordre | `generate --reset` réclame `--allow-data-loss` ; `migrate --reset` signale d'abord les décisions humaines | Voir le tableau du [README](README.md#données--migrations-génération-vérification) |
