# Guide de démonstration reproductible

Ce guide fait tourner la Partie 3 sur une pile **isolée** : base `lso_demo_p25_test` créée pour
l'occasion, ports `28xxx`, tout en `127.0.0.1`. Les sorties citées ont été relevées pendant la
validation du 08/12/2026 (graine 42, date de référence 2026-10-31). Rien n'est simulé sauf quand c'est
écrit : la section 7 utilise volontairement l'orchestrateur simulé.

## 0. Prérequis

- Installation : voir le [README](README.md#installation). Utiliser l'interpréteur du `.venv`
  (il contient Streamlit).
- PostgreSQL 16 sur `127.0.0.1:5433` (utilisateur et mot de passe `lso`), comme dans le
  [README](README.md#données--migrations-génération-vérification).
- Ports `28001`, `28002`, `28003`, `28010`, `28011`, `28501`, `28502` libres. Le lanceur refuse de
  démarrer si l'un est occupé, ou s'il chevauche `8000`–`8003`, `8010`, `8011`, `8501`, `8502`.

Garde-fous du lanceur `scripts/partie3_demo.py` : le nom de la base doit contenir `test` ; la base est
créée, migrée et remplie avec `--if-empty` (**aucune donnée existante n'est effacée**, jamais de `--reset`) ;
le catalogue est toujours en mode sûr ; le jeton de démonstration est aléatoire, écrit en mode 600 dans
`$XDG_RUNTIME_DIR/lso-partie3-demo/28000/catalog_token` (ou `~/.cache/…` sans `XDG_RUNTIME_DIR`) ; les
enfants n'héritent d'aucune des 34 variables de réglage listées dans `SHELL_SETTINGS` (`AS_OF_DATE`,
jetons, URL, délais, réglages du LLM…). `pids.json`, aussi en mode 600, contient les jetons ; `stop` le
supprime, mais le fichier `catalog_token` reste en place.

## 1. Démarrer la pile et générer les données fictives

```bash
source .venv/bin/activate
python scripts/partie3_demo.py start --orchestrator-src . --database lso_demo_p25_test
```

Sortie attendue (extrait) :

```text
Données générées (graine 42, référence 2026-10-31) : products=60, supplier_products=200, sale_lines=27084, stock_movements=28479, stockouts=123
0 anomalie(s) sur 11 vérifications — empreinte afb34e260f7a9ec3
  sales              http://127.0.0.1:28001  pid <n>  OK
  inventory          http://127.0.0.1:28002  pid <n>  OK
  catalog            http://127.0.0.1:28003  pid <n>  OK
  orchestrator       http://127.0.0.1:28010  pid <n>  OK
  orchestrator_mock  http://127.0.0.1:28011  pid <n>  OK
  ui                 http://127.0.0.1:28501  pid <n>  OK
  ui_mock            http://127.0.0.1:28502  pid <n>  OK
```

`python scripts/partie3_demo.py status` relit l'état à tout moment. L'interface réelle est sur
http://127.0.0.1:28501 (vrais services), l'interface simulée sur http://127.0.0.1:28502.

## 2. Ventes

```bash
curl -s "http://127.0.0.1:28001/sales/summary?product_id=P003"
```

P003 « Souris filaire basique », octobre 2026 : 18 unités, CA 1 260 MAD, marge brute 151,2 MAD, taux de
marge 0,12, tendance 6 mois −0,5068, CA du mois précédent 3 290 MAD, évolution du CA −0,617.
À recalculer à la main : 151,2 / 1 260 = 0,12 ; (1 260 − 3 290) / 3 290 = −0,617.

Les ventes de plusieurs produits : `curl -s -G http://127.0.0.1:28001/sales/summary --data-urlencode
"category=câbles" -d "period_months=3&sort=revenue&limit=2"` renvoie P009 (88 218 MAD) puis P008
(73 098 MAD).

## 3. Stocks

```bash
curl -s http://127.0.0.1:28002/stocks/P005
curl -s "http://127.0.0.1:28002/stocks/alerts?kind=stockout"
```

P005 « Écouteurs filaires jack » : physique 418, réservé 14, **disponible 404**, demande 0,8 par jour,
couverture **505 jours**, statut `overstock`. Vérification : 404 × 30 / 24 sorties sur 30 jours = 505.
Les ruptures en cours sont P006 (depuis le 2026-08-07, 85 jours) et P050 (depuis le 2026-09-02, 59 jours).

## 4. L'assistant sur les vrais services

Dans http://127.0.0.1:28501, page **Assistant** (ou `POST /chat` sur `:28010`). Le LLM est le faux LLM
de l'orchestrateur : ses phrases sont simples, c'est attendu.

| Question | Résultat observé |
|---|---|
| « Quels produits sont en rupture ou en surstock ? » | `get_stock_alerts : 10 élément(s) trouvé(s).` ; trace : `get_stock_alerts`, `ok`, 1 tentative |
| « Quelles sont les ventes et la marge du mois ? » | `get_sales_summary : 60 élément(s) trouvé(s).` |
| « Cherche dans le catalogue fournisseur » | `search_supplier_catalog : 20 élément(s) trouvé(s).` |
| « Quels produits dois-je retirer ce mois-ci ? » | `Analyse impossible : le service « analysis » ne répond pas (après 3 tentatives). Aucune donnée n'a été inventée.` |

La dernière ligne est **le comportement attendu dans ce guide**, qui ne démarre que la Partie 3 (ni
RabbitMQ ni worker Analysis) : l'assistant s'arrête proprement et n'invente rien. Le scénario complet
« retirer / remplacer », avec propositions, validation et refus, se lance avec Docker Compose
(voir le [README principal](../../README.md)). Capture : `captures/demo/01-assistant.png`.

![Assistant](captures/demo/01-assistant.png)

## 5. Propositions, validation et refus sur le vrai catalogue

Sans Analysis (cas de ce guide), l'orchestrateur ne produit aucune proposition. Pour tester le
catalogue réel ici, on écrit directement avec le jeton du client `demo`, en respectant le contrat :

```bash
C=http://127.0.0.1:28003
TOKEN=$(cat "${XDG_RUNTIME_DIR:-$HOME/.cache}/lso-partie3-demo/28000/catalog_token")   # chemin affiché à la fin de « start »
H=(-H "Content-Type: application/json" -H "Authorization: Bearer $TOKEN")

# refus sans jeton : 401
curl -s -w '\n→ HTTP %{http_code}\n' -X POST $C/decisions -H "Content-Type: application/json" -d '{}'
# jeton mais sans clé d'idempotence : 400
curl -s -w '\n→ HTTP %{http_code}\n' -X POST $C/decisions "${H[@]}" \
  -d '{"product_id":"P003","action":"remove","reason":"Ventes en baisse","decision":"pending"}'
# proposition en attente : 201
curl -s -w '\n→ HTTP %{http_code}\n' -X POST $C/decisions "${H[@]}" -H "Idempotency-Key: p25-prop-1" \
  -d '{"product_id":"P003","action":"remove","reason":"Ventes en baisse et surstock","decision":"pending"}'
# la même commande, relancée : 200 avec "idempotent_replay": true
# la même clé avec un autre "reason" : 409
```

| Étape | Code observé | Message ou champ |
|---|---|---|
| Sans jeton | `401` | `authentification de service requise (Authorization: Bearer <jeton>)` |
| Sans `Idempotency-Key` | `400` | `clé d'idempotence obligatoire …` |
| Création | `201` | `decision_status: pending`, `recorded_by_client: demo`, `decision_id: 3` |
| Rejeu identique | `200` | `idempotent_replay: true` |
| Même clé, raison modifiée | `409` | `Clé d'idempotence déjà utilisée pour une requête différente` |

Valider, rejouer, puis tenter une transition contraire :

```bash
curl -s -X POST $C/decisions/3/approve "${H[@]}" -d '{"decided_by":"manal","note":"Validé en démo"}'   # 200
# même commande : 200 idempotent_replay=true
curl -s -X POST $C/decisions/3/refuse  "${H[@]}" -d '{"decided_by":"manal"}'   # 409 « Transition interdite : approved → refused »
```

Refus : créer une seconde proposition (`P005` remplacé par `S104`, clé `p25-prop-2`) puis
`POST /decisions/<id>/refuse`. **Utiliser l'`id` renvoyé** : il vaut 6 dans cette exécution, pas 4, car
PostgreSQL consomme un numéro à chaque rejeu. Erreurs de contrat observées : `404 Produit inconnu : P999`,
`422 replacement_id est obligatoire pour « replace » et interdit sinon`.

## 6. Historique et audit

Page **Décisions** (http://127.0.0.1:28501) : l'historique montre les décisions 6, 3, 2 et 1, avec le
**décideur déclaré** (`manal`) et le **client authentifié** (`demo` pour les essais, `seed` pour le jeu
de données). Les deux décisions du seed ont le client `seed`.

![Décisions](captures/demo/03-decisions.png)

Journal d'audit en ligne de commande, et vérification que le produit n'a pas changé :

```bash
curl -s http://127.0.0.1:28003/decisions/3
curl -s http://127.0.0.1:28003/catalog/products/P003   # status: active, unit_price: 70.0, currency: MAD
```

Événements observés pour la décision 3 : `None → pending` (acteur `demo`, client `demo`), puis
`pending → approved` (acteur `manal`, client `demo`, note « Validé en démo »). Le journal est en ajout
seul : `UPDATE catalog.decision_events …` renvoie `ERROR:  decision_events est en ajout seul (audit)`.

Autres pages : [tableau de bord](captures/demo/02-tableau-de-bord.png)
(1 583 979 DH, marge 32,0 %, 4 883 unités pour octobre 2026).

## 7. Valider et refuser dans l'interface (orchestrateur simulé)

Ouvrir http://127.0.0.1:28502. Un bandeau « Mode simulé » prévient que les données sont fictives.

1. Poser : « Quels produits dois-je retirer ce mois-ci ? ». L'orchestrateur simulé propose de
   remplacer P005 par S104. La carte affiche « Provenance : simulée (données fictives) ».
2. Cliquer **Valider**, saisir le code d'accès du responsable (fichier indiqué au lancement), appuyer sur Entrée, puis **Confirmer**. Sans code, le bouton
   reste désactivé.
3. Résultat : « Décision validée, mais l'orchestrateur utilise des services simulés : rien n'a été écrit
   dans le catalogue réel (n° fictif 1). »
4. Poser de nouveau la question, **Refuser**, code d'accès, **Confirmer** : « Proposition refusée en mode simulé :
   rien n'a été écrit dans le catalogue réel. »

Contrôle réalisé : la table `catalog.decisions` contenait 4 décisions (dernier numéro 6) avant et
après ce parcours. Captures : [proposition](captures/demo/05-simule-proposition.png),
[validation](captures/demo/06-simule-validation.png), [refus](captures/demo/07-simule-refus.png).

Remarque : le texte simulé affiche « 24.0 € » (mocks de la Partie 2, voir
[decisions-equipe.md](decisions-equipe.md)) alors que les données réelles sont en MAD.

## 8. État du système et panne simulée

```bash
python scripts/partie3_demo.py stop-service inventory     # panne simulée
python scripts/partie3_demo.py status                      # inventory ... INDISPONIBLE
curl -s http://127.0.0.1:28010/services/health
```

Observé : `{"sales":"up","inventory":"down","catalog":"up","analysis":"unknown (RabbitMQ)"}`. Dans
**État du système**, après « Actualiser », le service stocks est « Indisponible » des deux côtés
(vue de l'orchestrateur et vue directe) ; les ventes et le catalogue restent disponibles.

![État du système](captures/demo/08-etat-panne-stocks.png)

L'assistant ne fabrique pas de chiffres : la question sur les ruptures renvoie `status: partial` et
`⚠ get_stock_alerts : service inventory indisponible` après 3 tentatives (détail : `ConnectError : All connection attempts failed`).

```bash
python scripts/partie3_demo.py start-service inventory    # rétablissement
```

Après rétablissement, `/services/health` repasse à `inventory: up` et la même question redonne
`get_stock_alerts : 10 élément(s) trouvé(s).`.

## 9. Garde-fous du reset

Sur la base peuplée de la démonstration :

```bash
export DATABASE_URL=postgresql://lso:lso@localhost:5433/lso_demo_p25_test
python -m data.generate --reset
# ÉCHEC : la base contient des données : régénération refusée (option --allow-data-loss pour forcer, après sauvegarde)
python -m data.migrate --reset
# ÉCHEC : 2 décision(s) humaine(s) seraient effacées : réinitialisation refusée (option --allow-decision-loss pour forcer, après sauvegarde)
python -m data.generate --seed 42 --if-empty
# Base déjà remplie : aucune donnée modifiée (--if-empty).
python -m data.verify
# 0 anomalie(s) sur 11 vérifications — empreinte c90c86977b78b0f4
```

Les 2 décisions humaines sont les décisions 3 et 6 de la section 5 (celles du seed sont exclues). L'empreinte
n'est plus `afb34e260f7a9ec3` parce que ces décisions en font partie.

Pour régénérer **avec** consentement, utiliser une base jetable :

```bash
docker exec lso-p3-postgres psql -U lso -d postgres -c "create database lso_p25_reset_test"
export DATABASE_URL=postgresql://lso:lso@localhost:5433/lso_p25_reset_test
python -m data.migrate && python -m data.generate --seed 42
python -m data.generate --seed 42 --reset                      # ÉCHEC, base remplie
python -m data.generate --seed 42 --reset --allow-data-loss     # OK
python -m data.verify                                           # 0 anomalie(s) sur 11 vérifications — empreinte afb34e260f7a9ec3
docker exec lso-p3-postgres psql -U lso -d postgres -c "drop database lso_p25_reset_test"
```

Même graine, même empreinte : le jeu de données est reproductible.

## 10. Arrêter

```bash
python scripts/partie3_demo.py stop       # arrête tout ; la base est conservée
```

Pour repartir de zéro, supprimer la base de test (`drop database lso_demo_p25_test`) ou en choisir une
autre avec `--database`.

## Ce qui n'est pas démontrable aujourd'hui

- Le scénario « retirer / remplacer » de bout en bout : il attend le worker Analysis et RabbitMQ.
- Valider une proposition issue de l'orchestrateur **réel** : sans Analysis il n'en produit pas.
  Le contrat est exercé par `curl` (section 5) et par les tests de `tests/decisions/`.
- Un vrai LLM (Groq, Ollama) : hors de la Partie 3.
- Le `409` « devises mélangées » du service des ventes : toutes les données sont en MAD ; il est
  vérifié par les tests de `tests/sales/`, pas par cette démonstration.
