# Orchestration intelligente de services par un LLM

[![CI](https://github.com/manalfarouq/llm-service-orchestration/actions/workflows/ci.yml/badge.svg)](https://github.com/manalfarouq/llm-service-orchestration/actions/workflows/ci.yml)
[![Python 3.11](https://img.shields.io/badge/Python-3.11-3776AB)](https://www.python.org/)
[![Licence MIT](https://img.shields.io/badge/licence-MIT-4F5B6B)](LICENSE)

**Retirer un produit d'un catalogue demande de croiser ventes, stocks et remplaçants. Cet assistant prépare la décision, une personne la prend.**

[English version](README.en.md) · [Vidéo de démonstration](https://drive.google.com/file/d/1uj1bVmmRvaTZRT3cYw0Q8qAJhDo_Xy_T/view) · [Rapport (PDF)](docs/rapport.pdf)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/workflow-dark.svg">
  <img src="docs/assets/workflow-light.svg" alt="Animation : le responsable pose une question, le LLM demande un outil, l'orchestrateur le contrôle, les workers analysent, les services répondent, puis le responsable valide ou refuse la proposition.">
</picture>

## Vue d'ensemble

Assistant de gestion de stock et de catalogue pour un site d'accessoires informatiques. Le principe : **le LLM planifie, l'orchestrateur contrôle et exécute, un humain valide.**

- **Le LLM choisit parmi 8 outils.** Il n'accède jamais à la base de données et n'écrit jamais de SQL.
- **L'orchestrateur vérifie chaque appel** : outil autorisé, arguments valides, nombre d'appels limité.
- **Rien n'est décidé sans une personne.** Chaque choix, validé ou refusé, est enregistré avec son auteur et sa date. La fiche du produit n'est pas modifiée automatiquement.
- **Français, anglais ou arabe** : la réponse suit la langue de la question.

Projet d'équipe du Master 1 Analytique des Données et IA, 2026 : [qui a fait quoi](#équipe).

## Démonstration

![L'assistant propose de remplacer un produit et attend un clic sur Valider ou Refuser](docs/partie3/captures/demo/05-simule-proposition.png)

*« Quels produits dois-je retirer ce mois-ci ? »*, avec des données fictives. [Voir la vidéo](https://drive.google.com/file/d/1uj1bVmmRvaTZRT3cYw0Q8qAJhDo_Xy_T/view) ou [d'autres exemples de questions](docs/utilisation.md#exemples-de-questions).

## Architecture

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/architecture/container-dark.svg">
  <img src="docs/architecture/container-light.svg" alt="Le responsable utilise les interfaces React ou Streamlit. L'orchestrateur échange avec le LLM en HTTPS, appelle les services ventes, stocks et catalogue en HTTP et confie les analyses aux workers par RabbitMQ. Les services et les workers lisent PostgreSQL.">
</picture>

| Composant | Rôle |
|---|---|
| **Interfaces** ([React](frontend-react/README.md), Streamlit) | Chat, cartes Valider et Refuser, tableau de bord |
| **[Orchestrateur](orchestrator/README.md)** | Boucle LLM, contrôle, exécution, reprises |
| **Ventes, stocks, catalogue** | API REST ; le catalogue garde les décisions |
| **[Workers d'analyse](services/analysis/README.md)** | Produits peu performants et remplaçants, par RabbitMQ |
| **PostgreSQL** | Un rôle aux droits minimaux par service |

[Toutes les vues](docs/architecture/README.md) : déploiement, séquence d'une demande, états d'une décision.

## Démarrage rapide

Il faut Docker avec Compose V2.

```bash
git clone https://github.com/manalfarouq/llm-service-orchestration.git
cd llm-service-orchestration
cp .env.example .env        # puis remplir les mots de passe et les jetons
docker compose up -d --build --wait --scale analysis=2
```

L'interface répond sur http://localhost:8501 et l'API sur http://localhost:8000/docs. `LLM_PROVIDER=fake` suffit pour essayer sans clé.

Le [guide d'utilisation](docs/utilisation.md) détaille chaque variable, l'interface React, les ports et le choix du LLM.

## Résultats

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/charge-dark.svg">
  <img src="docs/assets/charge-light.svg" alt="Test de charge : le débit passe de 8,2 à 15,5 puis 21,9 requêtes par seconde avec un, deux et trois workers. La latence p95 passe de 569 à 272 puis 250 millisecondes.">
</picture>

| Mesure | Résultat |
|---|---|
| Tests automatiques | **721 réussis**, 0 échec, 2 ignorés (ils demandent `rabbitmqctl`) |
| Bon outil choisi par le LLM, 30 questions | Groq **25/30**, faux LLM 12/30 ([détail](tests/evaluation/results/summary.md)) |
| Question de retrait complète avec Groq | 3 à 4 s, 4 appels au LLM |
| Scénarios de panne Docker | Tous réussis ([compte rendu](docs/phase-3-fiabilite-docker.md)) |

Le choix des outils a été mesuré avant l'ajout d'une règle au prompt et du contrôle des propositions. [Méthode du test de charge](docs/load-test-results.md).

## Décisions techniques

| Décision | Pourquoi |
|---|---|
| [Le LLM planifie, un humain valide](docs/adr/0001-le-llm-planifie-l-humain-valide.md) | Une erreur du LLM donne au pire une mauvaise proposition |
| [RabbitMQ pour l'analyse, REST pour le reste](docs/adr/0002-file-d-attente-pour-l-analyse.md) | La capacité augmente en ajoutant des workers |

### En cas de panne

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

## Tests et qualité

À chaque push, [GitHub Actions](.github/workflows/ci.yml) lance les tests Python avec PostgreSQL et RabbitMQ, ceux de React, puis l'application complète : proposition, redémarrage de l'orchestrateur, validation, arrêt du service stocks.

[Lancer les tests en local](docs/utilisation.md#tests).

## Limites

- Le LLM ne choisit pas toujours le bon outil : 5 erreurs sur 30 questions.
- Le test de charge mesure la file d'analyse seule, sans orchestrateur ni LLM.
- L'interface et les messages de l'orchestrateur restent en français.
- Les données fournies sont fictives.

## Documentation

[Rapport](docs/rapport.pdf) · [Présentation](docs/soutenance/Orchestration%20intelligente%20de%20services%20par%20un%20LLM.pdf) · [API](docs/api.md) · [Données et interface](docs/partie3/README.md) · [Fiabilité Docker](docs/phase-3-fiabilite-docker.md) · [Isolation PostgreSQL](docs/phase-4-isolation-postgresql.md) · [Évaluation du LLM](tests/evaluation/README.md) · [Tous les documents](docs/README.md) · [Changements de ce fork](CHANGELOG.md) · [Contribuer](CONTRIBUTING.md) · [Sécurité](SECURITY.md)

## Équipe

| Membre | GitHub | Partie |
|---|---|---|
| Doha Mounazil (cheffe d'équipe) | [@Doha-Mnzl](https://github.com/Doha-Mnzl) | **Partie 2 — Orchestrateur et LLM** : boucle LLM → contrôle → exécution, outils autorisés, validation humaine, client RabbitMQ, gestion des pannes, évaluation du LLM, diagramme de séquence, rapport |
| Manal Farouqi | [@manalfarouq](https://github.com/manalfarouq) | **Partie 3 — Données, services et interface** : base de données, générateur de données, services ventes, stocks et catalogue, interfaces Streamlit et React ; renforcement Docker, tests de fiabilité et vidéo de démonstration |
| Zakaria Maghouri | [@ZakariaMaghouri](https://github.com/ZakariaMaghouri) | **Partie 1 — Infrastructure, analyse et fiabilité** : workers d'analyse RabbitMQ, Docker Compose, scénarios de panne, tests de charge, diagramme de déploiement et présentation |

Chaque fonctionnalité a été développée sur sa propre branche et fusionnée dans `develop` par une
pull request relue par un autre membre de l'équipe.

## Licence

[MIT](LICENSE) © 2026 Doha Mounazil, Zakaria Maghouri et Manal Farouqi.
