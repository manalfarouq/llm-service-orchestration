# SmartRetail · interface React

Interface française pour l’assistant, les ventes, la validation humaine et le monitoring. L’application s’exécute à côté de Streamlit. Les questions et les décisions passent par l’orchestrateur. Les indicateurs, les sondes directes et les preuves de décision utilisent les services métier en lecture seule.

## Démarrer en local

Avec Node 22.12+ et les microservices déjà démarrés, depuis ce dossier :

```sh
npm ci
npm run dev -- --host 127.0.0.1
```

Ouvrir l’adresse indiquée par Vite. Les routes sont `/assistant`, `/dashboard`, `/decisions` et `/monitoring`. La racine ouvre l’Assistant.

Le proxy intégré à Vite et à sa commande de prévisualisation utilise les mêmes variables que Streamlit. Les URL par défaut sont `http://127.0.0.1` sur les ports 8000 (orchestrateur), 8001 (ventes), 8002 (stocks) et 8003 (catalogue). Le proxy accepte aussi les variables de port `LSO_*_PORT` de Compose. Pour la pile locale dont l’orchestrateur écoute sur 8010 :

```sh
ORCHESTRATOR_URL=http://127.0.0.1:8010 npm run dev
```

Les URL explicites `ORCHESTRATOR_URL`, `SALES_URL`, `INVENTORY_URL`, `CATALOG_URL` ont priorité sur les ports. `DASHBOARD_DIRECT_READ=false` bloque les lectures métier au proxy. Les délais `UI_HTTP_TIMEOUT`, `UI_CHAT_TIMEOUT` et `UI_DECISION_TIMEOUT` sont exprimés en secondes (5, 90 et 30 par défaut). Les variables sont lues côté serveur au démarrage.

## Construction et recette

```sh
npm test
npm run build
npm run preview -- --host 127.0.0.1
```

La prévisualisation sert le build et le proxy de même origine. Un hébergement purement statique de `dist/` nécessite un proxy équivalent pour `/api/`. La cible validée est la soutenance locale avec un opérateur. Les propositions en attente sont conservées dans le catalogue. Le responsable confirme avec son code d’accès personnel (`DECIDER_TOKENS`), gardé en mémoire et jamais écrit dans le navigateur.

Les tests Chromium réutilisent les fixtures Streamlit pour les interruptions, les changements de provenance, les refus et les conflits. Ils interceptent les appels API. Avec Playwright Python et Chromium disponibles, ouvrir un deuxième terminal à la racine du dépôt :

```sh
.venv/bin/python frontend-react/tests/browser.py --url http://127.0.0.1:4173
.venv/bin/python -m pytest tests/frontend -q
```

Utiliser `--chrome /chemin/vers/chrome` pour sélectionner un navigateur déjà installé.

## Présentation et recette visuelle

Les deux thèmes partagent les mêmes composants, les polices locales Geist et Geist Mono et les couleurs sémantiques définies dans `src/index.css`. Les rapports et les comparaisons Chromium se trouvent dans [la recette Observatory](qa/observatory/README.md).
