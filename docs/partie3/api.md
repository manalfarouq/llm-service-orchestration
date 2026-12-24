# API des services de la Partie 3

Référence des trois services, établie à partir du code. La proposition [`docs/api.md`](../api.md)
(Partie 2) reste le brouillon d'origine : **ses noms de champs sont conservés à l'identique**, tout
le reste est ajouté. Les écarts à corriger dans ce brouillon sont listés dans
[decisions-equipe.md](decisions-equipe.md). OpenAPI complet : `/docs` et `/openapi.json` de chaque
service. Les exemples JSON ont été relevés sur la pile de démonstration (graine 42, date d'analyse
2026-10-31) ; les listes longues sont abrégées.

## Conventions communes

- JSON. Identifiants : `P001` (produit du magasin, `^P\d{3,5}$`), `S101` (produit fournisseur,
  `^S\d{3,5}$`), `F01` (fournisseur).
- Montants : nombres décimaux dans la devise du champ `currency` (`MAD` pour le jeu de données, D-1).
- Les filtres `category` et `query` ignorent la casse et les accents (`cables` trouve `câbles`).
- Période : `N` mois glissants qui se terminent à la date d'analyse `as_of`.
- Codes d'erreur : `404` objet inconnu, `422` paramètre invalide, `409` conflit, `503` base
  injoignable (`{"detail": "base de données indisponible"}`), `500` autre erreur PostgreSQL.

`GET /health` de chaque service :

| Service | Réponse 200 | Base injoignable |
|---|---|---|
| ventes | `{"status":"ok","service":"sales","database":"up"}` | 503 `{"status":"degraded",…,"database":"down"}` |
| stocks | `{"status":"ok","service":"inventory","database":"up"}` | idem |
| catalogue | `{"status":"ok","service":"catalog","database":"up","legacy_mode":false}` | idem |

## Service ventes — port 8001

| Route | Paramètres | Réponse |
|---|---|---|
| `GET /sales/summary` | `period_months` 1–24 (1) · `category` · `product_id` · `sort` = `product_id` (défaut), `revenue`, `units`, `trend`, `margin_rate` · `limit` 1–500 | `period_months, as_of, start, end, previous_start, previous_end, currency, items[]` |
| `GET /sales/trend/{product_id}` | `months` 1–24 (6) | `product_id, months, monthly_units[], monthly_revenue[], periods[], currency` |
| `GET /sales/products/{product_id}` | `period_months` 1–24 (1) | `current`, `previous`, `changes`, `trend_6m`, `currency` |
| `GET /sales/monthly` | `months` 1–24 (12) · `category` · `product_id` | `currency, category, product_id, items[{month, start, end, units, revenue, gross_margin}]` |

`GET /sales/summary?product_id=P003` :

```json
{"period_months": 1, "as_of": "2026-10-31", "start": "2026-10-01", "end": "2026-10-31",
 "previous_start": "2026-09-01", "previous_end": "2026-09-30", "currency": "MAD",
 "items": [{"product_id": "P003", "name": "Souris filaire basique", "category": "souris",
            "units_sold": 18, "revenue": 1260.0, "gross_margin": 151.2, "margin_rate": 0.12,
            "trend_6m": -0.5068, "previous_revenue": 3290.0, "revenue_change": -0.617}]}
```

`GET /sales/trend/P003?months=3` : `monthly_units: [44, 47, 18]`,
`monthly_revenue: [3080.0, 3290.0, 1260.0]`, trois `periods` (`2026-08-01`→`2026-08-31`, …),
`currency: "MAD"`.

Codes particuliers : `404` produit inconnu (chemin ou paramètre) ; `422` hors bornes (`period_months=99` :
« Input should be less than or equal to 24 ») ; **`409` si la portée contient plusieurs devises**
(« Devises mélangées … filtrer par produit ou par catégorie ») ; `currency` vaut `null` s'il n'y a
aucune vente dans la portée. Tris : `product_id`, `trend` et `margin_rate` croissants (valeurs nulles en dernier) ; `revenue` et `units` décroissants.

### Règles de calcul (D-4)

| Indicateur | Définition | Si le dénominateur est nul |
|---|---|---|
| Chiffre d'affaires | Σ quantité × prix unitaire | 0 |
| Marge brute | Σ quantité × (prix − coût) | 0 |
| `margin_rate` | marge brute / CA | `null` |
| `revenue_change` | (CA période − CA période précédente) / CA précédent | `null` |
| `trend_6m` | (unités des 3 derniers mois − 3 mois précédents) / 3 mois précédents | `null` |

Tous les produits sont listés, même sans vente. Toutes les bornes dérivent de `as_of` : au 30/03, la
période précédente d'un mois est le 31/01–28/02. Vérification manuelle faite pendant la démonstration :
151,2 / 1 260 = 0,12 et (1 260 − 3 290) / 3 290 = −0,617.

`as_of` = `AS_OF_DATE` s'il est défini, sinon la dernière date de vente en base, sinon la date du jour.
Il n'est pas plafonné : une date postérieure aux données donne des zéros, sans erreur.

## Service stocks — port 8002

| Route | Paramètres | Réponse |
|---|---|---|
| `GET /stocks` | `product_ids` (répétable, 50 max) · `category` | `as_of, historical, items[], unknown_product_ids[]` |
| `GET /stocks/alerts` | `kind` = `overstock`, `stockout`, `critical`, `all` (défaut) | `as_of, historical` + seulement les listes demandées |
| `GET /stocks/{product_id}` | — | niveau complet + `open_stockout` ; `404` si inconnu |
| `GET /stocks/{product_id}/movements` | `kind` · `start` · `end` · `limit` 1–5000 (1000) | `items[], total_in, total_out, net` ; `422` si `start` > `end` |
| `GET /stockouts` | `product_id` · `open` | `as_of, items[{…, duration_days, open}]` ; produit inconnu ⇒ liste vide |

`GET /stocks/P005` :

```json
{"product_id": "P005", "name": "Écouteurs filaires jack", "category": "écouteurs",
 "quantity": 404, "on_hand": 418, "reserved": 14, "available": 404, "reorder_point": 20,
 "avg_daily_demand": 0.8, "coverage_days": 505, "coverage_status": "overstock",
 "as_of": "2026-10-31", "historical": false, "open_stockout": null}
```

`GET /stocks/alerts?kind=stockout` renvoie, par exemple,
`{"product_id": "P006", "name": "Câble micro-USB 2 m", "category": "câbles", "quantity": 0,
"since": "2026-08-07", "days_out": 85}` (et P050, 59 jours). `GET /stocks/P006/movements?limit=2` :
`total_in: 2908, total_out: 2908, net: 0`, les totaux étant calculés avant `limit`.

`quantity` (champ du contrat) est le stock **disponible** = physique − réservé.

### Couverture et statuts (D-4)

Couverture en jours = disponible × fenêtre / sorties de la fenêtre (`DEMAND_WINDOW_DAYS`, 30 par
défaut), arrondie une seule fois à l'entier le plus proche. Pour P005 : 404 × 30 / 24 sorties = 505.
`avg_daily_demand` est arrondi pour l'affichage seulement.

Statut de couverture, par ordre de priorité :

| Statut | Condition |
|---|---|
| `missing_data` | aucun niveau de stock |
| `stockout` | disponible ≤ 0 (couverture 0) |
| `no_demand` | aucune sortie dans la fenêtre (couverture `null`) |
| `critical` | disponible ≤ `reorder_point` |
| `overstock` | couverture > `OVERSTOCK_DAYS` (180) |
| `ok` | sinon |

L'alerte `overstock` inclut les produits `no_demand`. `/stocks/alerts` a un modèle documenté :
`overstock[]` (avec `coverage_status`), `stockout[]` (`since`, `days_out`), `critical[]`
(`reorder_point`, `coverage_days`).

`as_of` vaut `AS_OF_DATE` **plafonné** à la date du dernier instantané de stock. Si `as_of` précède cet
instantané, `historical` vaut `true` : le stock physique est reconstruit à partir des mouvements,
`reserved` est `null` (non historisé), `available` est `null` (ou 0 si le physique est ≤ 0), et
mouvements et ruptures sont vus tels qu'à cette date. Conséquence : presque tous les produits passent en
`missing_data` avec `coverage_days: null`, et les listes `overstock` et `critical` de `/stocks/alerts` sont
vides ou presque ; seule la liste `stockout` reste significative.

## Service catalogue — port 8003

| Route | Paramètres | Réponse |
|---|---|---|
| `GET /catalog/categories` | — | `[{name, label, product_count, supplier_product_count}]` |
| `GET /catalog/products` | `category` · `query` · `status` = `active`, `discontinued` · `page` ≥ 1 · `size` 1–100 (20) | `{items[], page, size, total}` |
| `GET /catalog/products/{product_id}` | — | fiche avec `attributes` ; `404` si inconnu |
| `GET /catalog/search` | `category` · `query` · `max_price` > 0 · `available_only` (false) · `supplier_id` · `limit` 1–200 (50) | `{items[], total, currency}` |
| `GET /catalog/supplier-products` | `ids` (répétable, 1–100, obligatoire) | `{items[], unknown_ids[]}` |
| `GET /catalog/supplier-products/{id}` | — | référence fournisseur ou `404` |
| `GET /catalog/candidates/{product_id}` | `available_only` (**true**) · `limit` 1–50 (10) | `{product_id, category, candidates[]}` : même catégorie (comparée exactement), triée par prix croissant puis identifiant |

`GET /catalog/search?category=écouteurs&available_only=true&limit=1` :

```json
{"items": [{"supplier_product_id": "S186", "name": "Écouteurs à réduction de bruit S Orbik",
            "category": "écouteurs", "price": 65.0, "cost": 32.94, "currency": "MAD",
            "estimated_margin_rate": 0.4932, "supplier_id": "F04", "supplier_name": "Iberia Components",
            "brand": "Lumen", "attributes": {"anc": "oui", "connexion": "Bluetooth"},
            "availability": "in_stock", "stock_available": 80, "lead_time_days": 3}],
 "total": 16, "currency": "MAD"}
```

Devise de `/catalog/search` : `currency` est la devise commune à **toutes** les correspondances (pas
seulement à la page renvoyée), ou `null` s'il n'y en a aucune ou si elles diffèrent. Contrairement au
service des ventes, il ne répond pas d'erreur en cas de devises mélangées.

## Décisions — service catalogue

Une décision est une proposition humaine enregistrée et auditée. Elle ne modifie jamais le produit.
Le contrat complet de sécurité (pourquoi un jeton, comment rejouer) est dans
[decisions-equipe.md](decisions-equipe.md).

**Écritures (`POST`)** : en-tête `Authorization: Bearer <jeton>` ; les jetons viennent de
`CATALOG_SERVICE_TOKENS="client:jeton,…"` (16 caractères minimum, comparés en temps constant ; règles des noms de client dans le [README](README.md#variables-denvironnement)). L'identité
enregistrée (`recorded_by_client`) est celle du **jeton**, jamais un champ du corps ; `decided_by` est
une **déclaration** de l'appelant. L'en-tête `Idempotency-Key` (ou le champ `idempotency_key`, motif
`^[A-Za-z0-9._:-]{1,100}$`) est **obligatoire** pour un client authentifié. Les lectures `GET` sont
ouvertes au réseau interne.

| Route | Corps | Réponse |
|---|---|---|
| `POST /decisions` | `{product_id, action, replacement_id?, reason, decision, decided_by?}` : `action` = `remove`, `replace`, `keep` ; `decision` **obligatoire** = `approved`, `refused`, `pending` ; `decided_by` obligatoire si `approved` ou `refused`, interdit si `pending` | `201` créée ; `200` rejeu identique (`idempotent_replay: true`) |
| `POST /decisions/{id}/approve`, `/refuse`, `/cancel` | `{decided_by, note?}` + jeton | `200` ; rejeu d'une transition déjà faite (même cible, même décideur, même client) : `200` + `idempotent_replay` ; `404` décision inconnue ; `409` autre décideur, autre client ou état final |
| `GET /decisions` | `status` · `product_id` · `idempotency_key` · `limit` 1–500 (100) | `{items[], total}`, du plus récent au plus ancien |
| `GET /decisions/{id}` | — | décision + `events[]` (`from_status`, `to_status`, `actor` déclaré, `client` authentifié, `at`, `note`) |

Codes d'erreur de `POST /decisions`, tous observés pendant la démonstration sauf indication :

| Code | Cas |
|---|---|
| `400` | jeton valide mais pas de `Idempotency-Key` |
| `401` | pas de jeton, ou jeton invalide (« authentification de service requise ») |
| `404` | produit inconnu (`Produit inconnu : P999`) |
| `409` | même clé avec des champs différents (« Clé d'idempotence déjà utilisée pour une requête différente ») ; transition interdite (`approved → refused`) |
| `422` | `replacement_id` manquant pour `replace` (ou présent sinon) ; `decision` absente ; `decided_by` incohérent ; référence fournisseur inexistante ; en-tête et champ `idempotency_key` différents |
| `500`, `503` | rien n'est enregistré ; reprise sûre avec la même clé (non reproduit en démonstration, couvert par `tests/decisions/test_transactions.py`) |

Réponse de création (extrait réel) :

```json
{"decision_id": 3, "product_id": "P003", "action": "remove", "replacement_id": null,
 "reason": "Ventes en baisse et surstock", "decision_status": "pending", "source": "api",
 "decided_by": null, "recorded_by_client": "demo", "decided_at": null,
 "idempotency_key": "p25-prop-1", "created_at": "2026-12-08T13:33:30.882770Z",
 "idempotent_replay": false, "status": "recorded"}
```

`status` vaut `"recorded"` (contrat de l'orchestrateur) ; l'état de la décision est dans
`decision_status`. `source` vaut `legacy` sans jeton, `orchestrator` si le client s'appelle
`orchestrator`, `api` sinon.

**Idempotence.** La clé est propre à chaque client authentifié. Un rejeu est accepté seulement si
`product_id`, `action`, `replacement_id`, `reason`, `decision` et `decided_by` sont identiques (empreinte
SHA-256) ; sinon `409`. Deux requêtes simultanées avec la même clé ne créent qu'une décision.

**Cycle de vie.** `pending → approved | refused | cancelled` ; les états finaux sont immuables.
Les numéros de décision peuvent sauter : PostgreSQL consomme un numéro même quand un rejeu n'insère rien
(3 puis 6 pendant la démonstration).

**Mode legacy** (`DECISIONS_LEGACY_ORCHESTRATOR=true`, désactivé par défaut, **non sûr**, signalé par
`"legacy_mode": true` dans `/health`). Il n'accepte que la forme exacte de l'ancien appel
`{product_id, action, replacement_id?, reason}` sans jeton ; tout autre champ donne `422`, et un appel
sans jeton qui contient `decision`, `decided_by` ou une clé d'idempotence reçoit `401`. L'orchestrateur
actuel envoie toujours ces trois éléments : **un catalogue legacy rejette donc ses décisions**. Le mode
n'a plus d'usage avec la Partie 2 actuelle.

## Correspondance avec les outils de l'orchestrateur

| Outil (`orchestrator/tools.py`) | Route |
|---|---|
| `get_sales_summary`, `get_sales_trend` | `GET /sales/summary`, `GET /sales/trend/{product_id}` |
| `get_stock_levels`, `get_stock_alerts` | `GET /stocks`, `GET /stocks/alerts` |
| `search_supplier_catalog` | `GET /catalog/search` |
| `record_decision` | `POST /decisions` (validation humaine requise) |
| `find_underperforming_products`, `find_replacements` | files RabbitMQ `analysis.underperforming` et `analysis.replacements` (workers Analysis, Partie 1) |
